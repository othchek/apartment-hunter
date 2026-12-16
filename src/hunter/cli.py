from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from typing import Callable, Protocol

from . import config, storage
from .models import ScrapeResult


class Scraper(Protocol):
    source: str

    def scrape(self, area: config.Area) -> ScrapeResult: ...


def _avito(profile_dir: Path) -> Scraper:
    from .scrapers.avito import AvitoScraper

    return AvitoScraper()


def _facebook(profile_dir: Path) -> Scraper:
    from .scrapers.facebook import FacebookScraper

    return FacebookScraper(profile_dir)


SCRAPERS: dict[str, Callable[[Path], Scraper]] = {"avito": _avito, "facebook": _facebook}


def _report(result: ScrapeResult, source: str) -> None:
    new = getattr(result, "new_count", 0)
    print(f"{source}: {len(result.listings)} listings, {new} new, status={result.status}")
    if result.error:
        print(f"  {result.error}")
    if result.status == "login_required":
        print("  Facebook needs you to log in again: run `uv run hunter login-facebook`")


def _cmd_scrape(args) -> int:
    conn = storage.connect(args.db)
    areas = [config.AREAS[args.area]] if args.area else list(config.AREAS.values())
    sources = [args.source] if args.source else list(SCRAPERS)
    from .pipeline import run_areas

    results = []
    for s in sources:
        todo = [a for a in areas if getattr(a, f"{s}_url", "")]
        if todo:
            results += run_areas(conn, s, todo, SCRAPERS[s](args.profile_dir), report=lambda r, s=s: _report(r, s))
    return 0 if all(r.status == "ok" for r in results) else 1


def _cmd_login(args) -> int:
    from .scrapers import facebook

    print(f"Opening a browser with profile {args.profile_dir}. Log in to Facebook. The window closes once you are logged in.")
    facebook.login_interactive(args.profile_dir)
    return 0


def _cmd_serve(args) -> int:
    import uvicorn

    from .web.app import create_app

    from .pipeline import Scheduler

    sched = Scheduler(args.db)
    if not args.no_schedule:
        sched.start()
    print(f"Apartment Hunter on http://127.0.0.1:{args.port}")
    uvicorn.run(create_app(args.db, scrape_trigger=sched.run_now), host="127.0.0.1", port=args.port)
    return 0


def _service_reachable(port: int) -> bool:
    import httpx

    try:
        return httpx.get(f"http://127.0.0.1:{port}/api/status", timeout=2).status_code < 500
    except httpx.HTTPError:
        return False


def _cmd_status(args) -> int:
    runs = storage.last_runs(storage.connect(args.db))
    if not runs:
        print("no scrapes yet")
    for r in runs:
        when = datetime.fromisoformat(r["finished_at"]).strftime("%Y-%m-%d %H:%M")
        line = f"{r['source']:<9} {when}  {r['status']:<15} {r['count']} listings  ({r['area']})"
        if r["error"]:
            line += f"  error: {r['error']}"
        print(line)
    if any(r["source"] == "facebook" and r["status"] == "login_required" for r in runs):
        print("Facebook needs you to log in again: run `uv run hunter login-facebook`")
    url = f"http://127.0.0.1:{args.port}"
    if _service_reachable(args.port):
        print(f"service: running on {url}")
    else:
        print(f"service: not reachable on {url} (journalctl --user -u apartment-hunter -n 50)")
    return 0


def _cmd_avito_anchors(args) -> int:
    from .scrapers.avito import newest_id_per_day

    rows = storage.all_rows(storage.connect(args.db), "avito")
    pairs = [(int(r.source_id), r.refreshed_at) for r in rows if r.source_id.isdigit() and r.refreshed_at]
    for day, list_id in newest_id_per_day(pairs):
        print(f'        ("{day.isoformat()}", {list_id:_}),')
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="hunter")
    p.add_argument("--db", type=Path, default=config.DB_PATH, help="SQLite database path")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scrape", help="scrape listings into the database")
    s.add_argument("--area", default=None, choices=sorted(config.AREAS), help="default: every area")
    s.add_argument("--source", choices=sorted(SCRAPERS))
    s.add_argument("--profile-dir", type=Path, default=config.PROFILE_DIR, help="Facebook browser profile")
    s.set_defaults(func=_cmd_scrape)

    l = sub.add_parser("login-facebook", help="open a browser to log in to Facebook once")
    l.add_argument("--profile-dir", type=Path, default=config.PROFILE_DIR)
    l.set_defaults(func=_cmd_login)

    v = sub.add_parser("serve", help="run the local web page")
    v.add_argument("--port", type=int, default=8765)
    v.add_argument("--no-schedule", action="store_true", help="don't scrape automatically in the background")
    v.set_defaults(func=_cmd_serve)

    st = sub.add_parser("status", help="last scrape per source and whether the service is up")
    st.add_argument("--port", type=int, default=8765)
    st.set_defaults(func=_cmd_status)

    a = sub.add_parser("avito-anchors", help="print the newest Avito listId per day, for avito._ID_ANCHORS")
    a.set_defaults(func=_cmd_avito_anchors)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
