"""Facebook Marketplace scraper (uses the user's own logged-in browser profile).

Never automates the login itself: `login_interactive` only opens a visible
browser and waits for the user.

Data sources inside a page:
- `<script type="application/json">` blobs (Relay preloads). Search results are
  dicts carrying `marketplace_listing_title` under `marketplace_feed_stories`;
  the item page has them under `marketplace_product_details_page.target`.
- Results loaded by scrolling arrive via XHR, so only the DOM has them: item
  cards are `<a href="/marketplace/item/<id>/...">` with text lines
  `[badge] / price / title / location`.

Politeness (Global Constraints): one search page scrolled a few times, at most
`max_details` item pages per run (unseen first), random 2-6 s between pages, a
login wall/checkpoint aborts the run immediately (no retry).
"""
from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

from ..config import Area
from ..models import RawListing, ScrapeResult
from . import text

log = logging.getLogger(__name__)

LOGIN_URL = "https://www.facebook.com/login"
ITEM_URL = "https://www.facebook.com/marketplace/item/{}/"
_ITEM_ID = re.compile(r"/marketplace/item/(\d+)")
_JSON_BLOB = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)
# subtrees that hold listings which are not search results
_SKIP_KEYS = ("marketplace_rentals_map_view_stories", "marketplace_home_feed")
_WALL_URL_PARTS = ("/login", "/checkpoint", "two_step_verification", "/recover")
_BADGES = {"just listed", "annonce récente", "nouveau", "new"}


def is_logged_in_cookies(cookies: list[dict]) -> bool:
    """Facebook sets `c_user` (the account id) once a session is logged in."""
    return any(c.get("name") == "c_user" and c.get("value") for c in cookies)


_NOT_DONE_URL_PARTS = ("/login", "/checkpoint", "two_step_verification", "two_factor", "/recover")


def login_complete(cookies: list[dict], url: str) -> bool:
    """Logged-in cookie present AND not still on a login / 2FA / checkpoint page."""
    return is_logged_in_cookies(cookies) and not any(p in url for p in _NOT_DONE_URL_PARTS)


def login_interactive(profile_dir: Path, timeout_s: float = 600) -> None:
    """Open a headed persistent Chromium on facebook.com/login.

    Returns when the user closes the window, or a few seconds after the
    logged-in cookie appears, or after `timeout_s`.
    """
    from playwright.sync_api import sync_playwright

    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(profile_dir), headless=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(LOGIN_URL)
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                if not ctx.pages:
                    print("Browser closed.")
                    return
                if login_complete(ctx.cookies("https://www.facebook.com"), ctx.pages[-1].url):
                    print("Logged in to Facebook — session saved in the profile. Closing in 5 s.")
                    time.sleep(5)
                    return
                time.sleep(2)
            print("Timed out waiting for login.")
        finally:
            try:
                ctx.close()
            except Exception:
                pass


# ---------------------------------------------------------------- parsing


def _blobs(html: str) -> Iterator[object]:
    import json

    for b in _JSON_BLOB.findall(html):
        if "marketplace" not in b:
            continue
        try:
            yield json.loads(b)
        except ValueError:
            continue


def _listing_dicts(o, skip: tuple[str, ...] = _SKIP_KEYS) -> Iterator[dict]:
    if isinstance(o, dict):
        if "marketplace_listing_title" in o and o.get("id"):
            yield o
            return
        for k, v in o.items():
            if k not in skip:
                yield from _listing_dicts(v, skip)
    elif isinstance(o, list):
        for v in o:
            yield from _listing_dicts(v, skip)


def _price(d: dict) -> int | None:
    amount = (d.get("listing_price") or {}).get("amount")
    if amount is None:
        amount = _price_text((d.get("formatted_price") or {}).get("text"))
    try:
        v = int(float(amount))
    except (TypeError, ValueError):
        return None
    return v or None  # MAD0 = "price on request"


_PRICE_LINE = re.compile(r"^(?:(?:mad|dhs?)\s*)?(\d[\d\s.,\u00a0\u202f]*)(?:\s*(?:mad|dhs?))?$", re.I)
_FREE_LINE = re.compile(r"^(?:free|gratuit|gratuite|مجاني|مجانا)$", re.I)


def _is_price_line(s: str) -> bool:
    s = s.strip()
    return bool(_FREE_LINE.match(s)) or (bool(_PRICE_LINE.match(s)) and bool(re.search(r"mad|dh", s, re.I)))


def _price_text(s: str | None) -> int | None:
    """Amount from a whole price line ("MAD5,000", "3 500 MAD"); "Free" and anything else -> None."""
    if not s or not _is_price_line(s) or _FREE_LINE.match(s.strip()):
        return None
    v = re.sub(r"[.,]\d{2}$", "", _PRICE_LINE.match(s.strip()).group(1).strip())  # drop decimals
    digits = re.sub(r"\D", "", v)
    return int(digits) or None if digits else None


def _city(d: dict) -> str | None:
    rg = (d.get("location") or {}).get("reverse_geocode") or {}
    name = (rg.get("city_page") or {}).get("display_name")
    return name.split(",")[0].strip() if name else None


def _photos(d: dict) -> list[str]:
    out = []
    p = ((d.get("primary_listing_photo") or {}).get("image") or {}).get("uri")
    if p:
        out.append(p)
    for ph in d.get("listing_photos") or []:
        uri = (ph.get("image") or {}).get("uri")
        if uri and uri not in out:
            out.append(uri)
    return out


def _with_text_hints(l: RawListing) -> RawListing:
    blob = "\n".join(x for x in (l.title, l.description) if x)
    return replace(
        l,
        surface_m2=l.surface_m2 or text.extract_surface(blob),
        bedrooms=l.bedrooms if l.bedrooms is not None else text.extract_bedrooms(blob),
        rooms_pieces=l.rooms_pieces if l.rooms_pieces is not None else text.extract_pieces(blob),
        furnished=l.furnished if l.furnished is not None else text.extract_furnished(blob),
        floor=l.floor if l.floor is not None else text.extract_floor(blob),
        neighbourhood=l.neighbourhood or text.extract_neighbourhood(blob),
    )


def _from_json(d: dict, area: str) -> RawListing:
    ts = d.get("creation_time")
    return _with_text_hints(
        RawListing(
            source="facebook",
            source_id=str(d["id"]),
            area=area,
            url=ITEM_URL.format(d["id"]),
            title=(d.get("marketplace_listing_title") or "").strip(),
            price_mad=_price(d),
            city=_city(d),
            photos=_photos(d),
            posted_at=datetime.fromtimestamp(ts) if isinstance(ts, (int, float)) else None,
        )
    )


# a card with no title line: just the price and "Rabat, Morocco"
_LOCATION_LINE = re.compile(r"^[^,]{2,40}, (?:Morocco|Maroc|المغرب)$")


def _from_card(item_id: str, lines: list[str], img: str | None, area: str) -> RawListing | None:
    lines = [x for x in lines if x.strip().lower() not in _BADGES]
    price = None
    # the price is the first or second line (an unknown badge may come first)
    i = next((i for i, x in enumerate(lines[:2]) if _is_price_line(x)), None)
    if i is not None:
        lines = lines[i:]
        price = _price_text(lines.pop(0))
        # a struck-through old price may follow; if the current one is "Free"/0, it's the real figure
        if lines and _is_price_line(lines[0]):
            old = _price_text(lines.pop(0))
            price = price or old
    if not lines:
        return None
    # last line is the location; anything between price and location is the (wrapped) title
    title = " ".join(lines[:-1]) if len(lines) > 1 else lines[0]
    city = lines[-1].split(",")[0].strip() if len(lines) > 1 or _LOCATION_LINE.match(lines[0]) else None
    return _with_text_hints(
        RawListing(
            source="facebook",
            source_id=item_id,
            area=area,
            url=ITEM_URL.format(item_id),
            title=title,
            price_mad=price,
            city=city,
            photos=[img] if img else [],
        )
    )


def parse_search_html(html: str, area: str) -> list[RawListing]:
    out: dict[str, RawListing] = {}
    for blob in _blobs(html):
        for d in _listing_dicts(blob):
            sid = str(d["id"])
            if sid not in out:
                out[sid] = _from_json(d, area)
    from selectolax.lexbor import LexborHTMLParser

    for a in LexborHTMLParser(html).css('a[href*="/marketplace/item/"]'):
        m = _ITEM_ID.search(a.attributes.get("href") or "")
        if not m or m.group(1) in out:
            continue
        img = a.css_first("img")
        lines = [x for x in a.text(separator="\n", strip=True).split("\n") if x.strip()]
        card = _from_card(m.group(1), lines, img.attributes.get("src") if img else None, area)
        if card:
            out[card.source_id] = card
    return list(out.values())


def parse_detail_html(html: str, base: RawListing) -> RawListing:
    merged: dict = {}
    for blob in _blobs(html):
        for d in _listing_dicts(blob, skip=_SKIP_KEYS):
            if str(d.get("id")) == base.source_id:
                merged.update({k: v for k, v in d.items() if v not in (None, [], {})})
    # photos/description may sit in a sibling blob that has no title key
    for blob in _blobs(html):
        for t in _detail_targets(blob):
            if str(t.get("id")) == base.source_id:
                for k, v in t.items():
                    if v not in (None, [], {}) and k not in merged:
                        merged[k] = v
    if not merged:
        return base
    desc = (merged.get("redacted_description") or {}).get("text") or base.description
    photos = []
    for ph in merged.get("listing_photos") or []:
        uri = (ph.get("image") or {}).get("uri")
        if uri:
            photos.append(uri)
    return _with_text_hints(
        replace(
            base,
            title=(merged.get("marketplace_listing_title") or base.title).strip(),
            description=desc,
            price_mad=_price(merged) or base.price_mad,
            property_type=merged.get("marketplace_listing_category_name") or base.property_type,
            photos=photos or base.photos,
        )
    )


def _detail_targets(o) -> Iterator[dict]:
    if isinstance(o, dict):
        pdp = o.get("marketplace_product_details_page")
        if isinstance(pdp, dict) and isinstance(pdp.get("target"), dict):
            yield pdp["target"]
        for v in o.values():
            yield from _detail_targets(v)
    elif isinstance(o, list):
        for v in o:
            yield from _detail_targets(v)


def is_login_wall(html: str, url: str) -> bool:
    if any(p in url for p in _WALL_URL_PARTS):
        return True
    return '"USER_ID":"0"' in html or 'name="pass"' in html


# ---------------------------------------------------------------- scraping


def detail_priority(l: RawListing, area: Area) -> int | None:
    """Rank a card for a detail visit: 0 = text names the area, 1 = card city is the area's city,
    2 = city unknown, None = clearly another city (keep the card, don't spend a visit on it)."""
    blob = text._norm(" ".join(x for x in (l.title, l.description, l.city) if x))
    if any(text._norm(a) in blob for a in area.aliases):
        return 0
    if l.city is None:
        return 2
    return 1 if text._norm(l.city) == text._norm(area.city) else None

Fetch = Callable[[str, int], tuple[str, str]]  # (url, scrolls) -> (final_url, html)


class FacebookScraper:
    source = "facebook"

    def __init__(
        self,
        profile_dir: Path,
        max_details: int = 30,
        headless: bool = True,
        known_ids: set[str] = frozenset(),
        fetch: Fetch | None = None,
        delay: tuple[float, float] = (2.0, 6.0),
        scrolls: int = 4,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.profile_dir = Path(profile_dir)
        # Detail-page budget for this scraper's LIFETIME = one run over every area (plan: <= 30 per
        # run). The run loop (pipeline.run_areas) may set `per_area` to share it fairly between areas.
        self.max_details = max_details
        self.details_used = 0
        self.per_area: int | None = None
        self.headless = headless
        self.known_ids = set(known_ids)
        self.fetch = fetch
        self.delay = delay
        self.scrolls = scrolls
        self.sleep = sleep

    def scrape(self, area: Area) -> ScrapeResult:
        if not area.facebook_url:
            return ScrapeResult([], "error", f"no facebook_url configured for area {area.slug}")
        if self.fetch is not None:
            return self._run(area, self.fetch)
        if not self.profile_dir.exists():
            return ScrapeResult([], "login_required", f"no browser profile at {self.profile_dir}: run `hunter login-facebook`")
        try:
            with _Browser(self.profile_dir, self.headless, self.sleep) as fetch:
                return self._run(area, fetch)
        except Exception as e:  # browser failed to start/crashed
            return ScrapeResult([], "error", f"{type(e).__name__}: {e}")

    def _run(self, area: Area, fetch: Fetch) -> ScrapeResult:
        found: dict[str, RawListing] = {}
        try:
            final, html = fetch(area.facebook_url, self.scrolls)
            if is_login_wall(html, final):
                return ScrapeResult([], "login_required", f"Facebook login wall at {final}")
            for l in parse_search_html(html, area.slug):
                found[l.source_id] = l
            if not found:
                # soft block or layout change: an "ok" run with nothing seen would mark everything stale
                return ScrapeResult([], "error", f"search page had no listings ({final})")
            ranked = [
                (p, i, l)
                for i, l in enumerate(found.values())
                if l.source_id not in self.known_ids and (p := detail_priority(l, area)) is not None
            ]
            cap = max(0, self.max_details - self.details_used)
            if self.per_area is not None:
                cap = min(cap, self.per_area)
            todo = [l for _, _, l in sorted(ranked, key=lambda t: t[:2])][:cap]
            for l in todo:
                self.sleep(random.uniform(*self.delay))
                self.details_used += 1  # counted before loading: a failed load still hit Facebook
                final, html = fetch(l.url, 0)
                if is_login_wall(html, final):
                    return ScrapeResult(list(found.values()), "login_required", f"Facebook login wall at {final}")
                found[l.source_id] = parse_detail_html(html, l)
        except Exception as e:
            return ScrapeResult(list(found.values()), "error", f"{type(e).__name__}: {e}")
        return ScrapeResult(list(found.values()), "ok")


def _start_playwright():
    """Start a fresh Playwright driver (one per scrape run; stopped in `_Browser.__exit__`)."""
    from playwright.sync_api import sync_playwright

    return sync_playwright().start()


class _Browser:
    """Persistent-profile Chromium; `fetch(url, scrolls)` loads a page and scrolls it."""

    def __init__(self, profile_dir: Path, headless: bool, sleep: Callable[[float], None]):
        self.profile_dir = profile_dir
        self.headless = headless
        self.sleep = sleep

    def __enter__(self) -> Fetch:
        self._pw = _start_playwright()
        try:
            self._ctx = self._pw.chromium.launch_persistent_context(
                str(self.profile_dir), headless=self.headless, locale="fr-FR", viewport={"width": 1366, "height": 900}
            )
        except Exception:
            self._pw.stop()
            raise
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        return self._fetch

    def _fetch(self, url: str, scrolls: int) -> tuple[str, str]:
        self._page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        self.sleep(random.uniform(3, 5))
        for _ in range(scrolls):
            self._page.mouse.wheel(0, random.randint(1800, 3000))
            self.sleep(random.uniform(2, 4))
        return self._page.url, self._page.content()

    def __exit__(self, *exc) -> None:
        # Always tear down Chrome *and* the node driver: `hunter serve` runs for days and a
        # leaked headless browser idles at ~1 GB. A failing close must not discard the run's results.
        try:
            self._ctx.close()
        except Exception as e:
            log.warning("closing the Facebook browser failed: %s", e)
        finally:
            try:
                self._pw.stop()
            except Exception as e:
                log.warning("stopping Playwright failed: %s", e)
