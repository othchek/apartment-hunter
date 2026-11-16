"""scrape -> store -> classify -> dedup, plus the in-server scheduler."""
from __future__ import annotations

import logging
import threading
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import config, storage
from .classify import classify
from .dedup import find_duplicates
from .models import ScrapeResult

log = logging.getLogger("hunter.pipeline")


def _make_scraper(source: str):
    from .cli import SCRAPERS

    return SCRAPERS[source]()


def refresh_annotations(conn) -> None:
    """Re-classify every row (cheap, and picks up classifier improvements), then recompute duplicates."""
    rows = storage.all_rows(conn)
    for r in rows:
        c = classify(r)
        if not r.classified or c.category != r.category or c.reasons != r.reasons:
            storage.set_classification(conn, r.id, c)
    dups = find_duplicates(storage.all_rows(conn))
    for r in rows:
        want = dups.get(r.id)
        if r.duplicate_of != want:
            storage.set_duplicate_of(conn, r.id, want)


def run_scrape(conn, source: str, area: config.Area, scraper=None) -> ScrapeResult:
    scraper = scraper or _make_scraper(source)
    if hasattr(scraper, "known_ids"):
        # "known" = we already have its detail-page data; search-only rows still need a visit
        scraper.known_ids = {
            r.source_id for r in storage.all_rows(conn, source) if r.area == area.slug and r.description
        }
    try:
        result = scraper.scrape(area)
    except Exception as e:  # a crashing scraper must still leave a run record
        log.exception("%s scrape crashed", source)
        result = ScrapeResult([], "error", f"{type(e).__name__}: {e}")
    now = datetime.now()
    new_ids = storage.upsert_listings(conn, result.listings, now)
    storage.record_run(conn, source, area.slug, result.status,
                       {l.source_id for l in result.listings}, now, result.error)
    refresh_annotations(conn)
    log.info("%s: %d listings, %d new, status=%s", source, len(result.listings), len(new_ids), result.status)
    result.new_count = len(new_ids)  # type: ignore[attr-defined]
    return result


def areas_for(source: str) -> list[config.Area]:
    """Configured areas that have a search URL for this source."""
    attr = f"{source}_url"
    return [a for a in config.AREAS.values() if getattr(a, attr, "")]


def run_areas(
    conn, source: str, areas: list[config.Area], scraper=None,
    report: Callable[[ScrapeResult], None] | None = None,
) -> list[ScrapeResult]:
    """One run of `source` over `areas` with ONE scraper, so per-run limits hold for the whole run
    (Facebook: <= max_details detail pages in total, not per area). A scraper with a `per_area`
    attribute gets a fair share of what is left before each area; unused pages roll over."""
    scraper = scraper or _make_scraper(source)
    results = []
    for i, area in enumerate(areas):
        if hasattr(scraper, "per_area"):
            left = max(0, scraper.max_details - scraper.details_used)
            scraper.per_area = -(-left // (len(areas) - i))  # ceil
        result = run_scrape(conn, source, area, scraper)
        results.append(result)
        if report:
            report(result)
    return results


def run_all_areas(conn, source: str) -> list[ScrapeResult]:
    """One scheduled job = this source over every configured area, one after the other."""
    return run_areas(conn, source, areas_for(source))


def facebook_profile_ready(profile_dir: Path = config.PROFILE_DIR) -> bool:
    return profile_dir.is_dir() and any(profile_dir.iterdir())


DEFAULT_INTERVALS = {"avito": timedelta(hours=3), "facebook": timedelta(hours=12)}
# Even a manual "Refresh now" never hits Facebook more often than this.
FACEBOOK_MIN_GAP = timedelta(hours=1)


class Scheduler:
    """Runs scrapes one at a time in a background thread: periodic + on demand."""

    def __init__(
        self,
        db_path: Path | None,
        intervals: dict[str, timedelta] | None = None,
        facebook_ready: Callable[[], bool] = facebook_profile_ready,
        runner: Callable | None = None,
        tick_seconds: float = 60,
    ):
        self.db_path = db_path
        self.intervals = DEFAULT_INTERVALS if intervals is None else intervals
        self.facebook_ready = facebook_ready
        self.runner = runner or run_all_areas
        self.tick_seconds = tick_seconds
        self.last_started: dict[str, datetime] = {}
        self.running: str | None = None
        self._queue: deque[str] = deque()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._conn = None
        self._load_last_runs()

    def _load_last_runs(self) -> None:
        """Remember when each source last ran, so a server restart doesn't re-scrape at once."""
        if self.db_path is None or not Path(self.db_path).exists():
            return
        try:
            conn = storage.connect(self.db_path)
            for r in storage.last_runs(conn):
                t = datetime.fromisoformat(r["finished_at"])
                if r["source"] not in self.last_started or t > self.last_started[r["source"]]:
                    self.last_started[r["source"]] = t
            conn.close()
        except Exception:
            log.exception("could not read previous runs")

    def due(self, now: datetime) -> list[str]:
        out = []
        for src, every in self.intervals.items():
            if src == "facebook" and not self.facebook_ready():
                continue
            last = self.last_started.get(src)
            if last is None or now - last >= every:
                out.append(src)
        return out

    def trigger(self, sources: list[str]) -> None:
        with self._lock:
            for s in sources:
                if s == "facebook" and not self.facebook_ready():
                    continue
                last = self.last_started.get(s)
                if s == "facebook" and last is not None and datetime.now() - last < FACEBOOK_MIN_GAP:
                    log.info("skipping facebook: last run %s ago", datetime.now() - last)
                    continue
                if s not in self._queue and s != self.running:
                    self._queue.append(s)
            queued = bool(self._queue)
        if queued:  # only wake the loop when there is work — an unconditional set() made it spin
            self._wake.set()

    def drain(self) -> None:
        """Run everything queued, one by one, in the calling thread."""
        while True:
            with self._lock:
                if not self._queue:
                    self.running = None
                    return
                src = self._queue.popleft()
                self.running = src
            self.last_started[src] = datetime.now()
            try:
                if self._conn is None and self.db_path is not None:
                    self._conn = storage.connect(self.db_path)
                self.runner(self._conn, src)
            except Exception:
                log.exception("scheduled %s scrape failed", src)

    def run_now(self, sources: list[str]) -> None:
        """Manual refresh. With the background loop running it just wakes it;
        otherwise (serve --no-schedule) it runs the queue in a one-off thread."""
        self.trigger(sources)
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self.drain, name="hunter-manual-scrape", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            # clear BEFORE looking at the queue: a run_now() that lands while we drain is
            # either drained in this pass or leaves the event set for the next one
            self._wake.clear()
            try:
                self.trigger(self.due(datetime.now()))
                self.drain()
            except Exception:
                log.exception("scheduler loop error")
            self._wake.wait(self.tick_seconds)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="hunter-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
