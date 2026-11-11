"""Command line: `hunter login-facebook | scrape | serve`."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Callable, Protocol

from . import config, storage
from .models import ScrapeResult


class Scraper(Protocol):
    source: str

    def scrape(self, area: config.Area) -> ScrapeResult: ...


def _avito() -> Scraper:
    from .scrapers.avito import AvitoScraper

    return AvitoScraper()


def _facebook() -> Scraper:
    from .scrapers.facebook import FacebookScraper

    return FacebookScraper(_profile_dir)


_profile_dir = config.PROFILE_DIR  # overridable with `--profile-dir` on scrape


SCRAPERS: dict[str, Callable[[], Scraper]] = {"avito": _avito, "facebook": _facebook}


def run_one(conn, source: str, area: config.Area) -> ScrapeResult:
    """scrape -> upsert -> record_run. (Task I replaces this with hunter.pipeline.run_scrape.)"""
    scraper = SCRAPERS[source]()
    if hasattr(scraper, "known_ids"):
        # "known" = we already have its detail-page data; search-only rows still need a visit
        scraper.known_ids = {
            r.source_id for r in storage.all_rows(conn, source) if r.area == area.slug and r.description
        }
    try:
        result = scraper.scrape(area)
    except Exception as e:  # a crashing scraper must still leave a run record
        result = ScrapeResult([], "error", f"{type(e).__name__}: {e}")
    now = datetime.now()
    new_ids = storage.upsert_listings(conn, result.listings, now)
    storage.record_run(
        conn, source, area.slug, result.status, {l.source_id for l in result.listings}, now, result.error
    )
    print(f"{source}: {len(result.listings)} listings, {len(new_ids)} new, status={result.status}")
    if result.error:
        print(f"  {result.error}")
    if result.status == "login_required":
        print("  Facebook needs you to log in again: run `uv run hunter login-facebook`")
    return result


def _cmd_scrape(args) -> int:
    global _profile_dir
    _profile_dir = args.profile_dir
    conn = storage.connect(args.db)
    area = config.AREAS[args.area]
    sources = [args.source] if args.source else list(SCRAPERS)
    results = [run_one(conn, s, area) for s in sources]
    return 0 if all(r.status == "ok" for r in results) else 1


def _cmd_login(args) -> int:
    from .scrapers import facebook

    print(f"Opening a browser with profile {args.profile_dir}. Log in to Facebook, then close the window.")
    facebook.login_interactive(args.profile_dir)
    return 0


def _cmd_serve(args) -> int:
    try:
        from .web.app import create_app
    except ImportError as e:
        print(f"web app not available yet: {e}", file=sys.stderr)
        return 1
    import uvicorn

    uvicorn.run(create_app(args.db), host="127.0.0.1", port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="hunter")
    p.add_argument("--db", type=Path, default=config.DB_PATH, help="SQLite database path")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scrape", help="scrape listings into the database")
    s.add_argument("--area", default="sala-al-jadida", choices=sorted(config.AREAS))
    s.add_argument("--source", choices=sorted(SCRAPERS))
    s.add_argument("--profile-dir", type=Path, default=config.PROFILE_DIR, help="Facebook browser profile")
    s.set_defaults(func=_cmd_scrape)

    l = sub.add_parser("login-facebook", help="open a browser to log in to Facebook once")
    l.add_argument("--profile-dir", type=Path, default=config.PROFILE_DIR)
    l.set_defaults(func=_cmd_login)

    v = sub.add_parser("serve", help="run the local web page")
    v.add_argument("--port", type=int, default=8765)
    v.set_defaults(func=_cmd_serve)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
