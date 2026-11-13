"""Avito.ma scraper.

Avito is a Next.js site: every page embeds its data as JSON in
`<script id="__NEXT_DATA__">`, so we parse that instead of CSS selectors.

- Search page: `props.pageProps.componentProps.facetedSearchResponse.ads.details`
  (full description, price, bedrooms, photos, location, listTime) plus
  `componentProps.ads.ads` for the listing hrefs. Surface is not in the search
  data, so it is taken from the title/description ("78 m²") when present.
- Detail page: `props.pageProps.componentProps.adInfo.ad` (adds habitable_size).
- Dates: `listTime` is reset whenever the advertiser bumps an ad, so it becomes
  `refreshed_at`; `posted_at` is estimated from the listId (see `_ID_ANCHORS`).
"""
from __future__ import annotations

import json
import random
import re
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import httpx

from ..config import Area
from ..models import AMENITIES, RawListing, ScrapeResult
from .text import extract_floor, extract_furnished, extract_surface

BASE = "https://www.avito.ma/"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_NEXT_LINK = re.compile(r'<link rel="next" href="([^"]+)"')


def _next_data(html: str) -> dict:
    m = _NEXT_DATA.search(html)
    if not m:
        raise ValueError("Avito page has no __NEXT_DATA__ (layout changed or blocked?)")
    return json.loads(m.group(1))


def _local_naive(iso: str | None) -> datetime | None:
    if not iso:
        return None
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().replace(tzinfo=None)


def _int(v) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _surface_from_text(*texts: str | None) -> int | None:
    for t in texts:
        v = extract_surface(t)
        if v:
            return v
    return None


def _param(params: list[dict] | None, key: str):
    for p in params or []:
        if p.get("id", p.get("key")) == key:
            for k in ("numericValue", "textValue", "booleanValue", "value"):
                if k in p:
                    return p[k]
    return None


def _floor(params: list[dict] | None, *texts: str | None) -> int | None:
    """Avito's "Étage" param ("0" = rez-de-chaussée); else what the text says."""
    v = _int(_param(params, "floor"))
    return v if v is not None else extract_floor(" ".join(t for t in texts if t))


def _furnished(extra: list[dict] | None, title: str | None = None, description: str | None = None) -> bool | None:
    """Avito's checkbox when ticked; otherwise what the text says ("meublé", "non meublé", "vide")."""
    v = _param(extra, "furnished")
    if v in (True, "1", 1, "true"):
        return True
    return extract_furnished(" ".join(t for t in (title, description) if t))


# listId -> date it was assigned. Avito ids grow steadily (~6.5k ads/day across Morocco), while
# `listTime` is reset by every bump, so the id is the only trace of the real posting date.
# Derived on 2026-11-13 from (listId, listTime) pairs: 379 Avito rows in the local DB plus the
# seller's-other-ads blocks on the detail fixtures (which reach back to June 2026). For each day
# we took the HIGHEST id whose listTime fell on that day: an ad can't be listed before it is
# posted, so the day's top id is a genuine new posting, whereas bumped ads only pull ids down.
# Slopes between anchors are 6.3k–7.0k ids/day. Refresh this table if estimates drift (e.g. new
# ads showing up as "reposted"): rerun the same query on a recent DB and append anchors.
_ID_ANCHORS: tuple[tuple[datetime, int], ...] = tuple(
    (datetime.fromisoformat(d + "T12:00"), i)
    for d, i in (
        ("2026-06-21", 58_111_730),
        ("2026-07-03", 58_189_889),
        ("2026-07-23", 58_318_663),
        ("2026-08-22", 58_512_821),
        ("2026-09-08", 58_620_132),
        ("2026-09-26", 58_745_630),
        ("2026-10-09", 58_832_893),
        ("2026-10-25", 58_943_337),
        ("2026-11-06", 59_023_423),
        ("2026-11-12", 59_062_294),
    )
)
# listTime this close to the id estimate is a first posting: keep it, it's exact.
_ESTIMATE_NOISE = timedelta(days=3)


def _ids_per_day(a: tuple[datetime, int], b: tuple[datetime, int]) -> float:
    return (b[1] - a[1]) / ((b[0] - a[0]).total_seconds() / 86400)


def estimate_posted_at(list_id: int) -> datetime:
    """Approximate posting date of an Avito ad from its listId (linear between anchors).

    Before the oldest anchor / after the newest one, extrapolates at the nearest segment's
    rate, so very old ids get a rough (but clearly old) date.
    """
    a = _ID_ANCHORS
    if list_id <= a[1][1]:
        lo, hi = a[0], a[1]
    elif list_id >= a[-2][1]:
        lo, hi = a[-2], a[-1]
    else:
        lo, hi = next((x, y) for x, y in zip(a, a[1:]) if x[1] <= list_id <= y[1])
    return lo[0] + timedelta(days=(list_id - lo[1]) / _ids_per_day(lo, hi))


def posting_dates(list_id: str, list_time: datetime | None) -> tuple[datetime | None, datetime | None]:
    """(posted_at, refreshed_at) for an Avito ad: refreshed_at is listTime as given; posted_at is
    listTime unless the id says the ad is clearly older (a bump), then the id estimate.
    Never later than listTime, never in the future."""
    try:
        est = estimate_posted_at(int(list_id))
    except ValueError:
        return list_time, list_time
    if list_time is None:
        return min(est, datetime.now()), None
    if list_time - est <= _ESTIMATE_NOISE:
        return list_time, list_time
    return est, list_time


def _amenities(extra: list[dict] | None) -> list[str]:
    """Amenity ids Avito marks as present, in `AMENITIES` order ("furnished" has its own field)."""
    on = {
        p.get("id", p.get("key"))
        for p in extra or []
        if p.get("booleanValue", p.get("value")) in (True, "1", 1, "true")
    }
    return [a for a in AMENITIES if a in on]


def parse_search_page(html: str, area: str) -> tuple[list[RawListing], str | None]:
    cp = _next_data(html)["props"]["pageProps"]["componentProps"]
    hrefs = {a["listId"]: a.get("href") for a in (cp.get("ads") or {}).get("ads") or []}
    details = ((cp.get("facetedSearchResponse") or {}).get("ads") or {}).get("details") or []
    out: list[RawListing] = []
    for d in details:
        list_id = str(d["listId"])
        title = d.get("title") or ""
        description = d.get("description") or None
        params = d.get("params") or {}
        media = d.get("media") or {}
        photos = [
            i["paths"]["standard"]
            for i in (media.get("media") or {}).get("images") or []
            if (i.get("paths") or {}).get("standard")
        ]
        if not photos and ((media.get("defaultImage") or {}).get("paths") or {}).get("standard"):
            photos = [media["defaultImage"]["paths"]["standard"]]
        loc = d.get("location") or {}
        cat = (d.get("category") or {}).get("name")
        posted, refreshed = posting_dates(list_id, _local_naive(d.get("listTime")))
        typ = (d.get("type") or {}).get("name")
        out.append(
            RawListing(
                source="avito",
                source_id=list_id,
                area=area,
                url=str(httpx.URL(urljoin(BASE, hrefs.get(list_id) or f"/fr/{list_id}.htm"))),
                title=title,
                description=description,
                price_mad=_int((d.get("price") or {}).get("withoutCurrency")),
                city=(loc.get("city") or {}).get("name"),
                neighbourhood=(loc.get("area") or {}).get("name"),
                bedrooms=_int(_param(params.get("secondary"), "rooms")),
                floor=_floor(params.get("secondary"), title, description),
                surface_m2=_surface_from_text(title, description),
                furnished=_furnished(params.get("extra"), title, description),
                property_type=", ".join(x for x in (cat, typ) if x) or None,
                photos=photos,
                posted_at=posted,
                refreshed_at=refreshed,
                amenities=_amenities(params.get("extra")),
            )
        )
    m = _NEXT_LINK.search(html)
    next_url = str(httpx.URL(urljoin(BASE, m.group(1)))) if m else None
    return out, next_url


def parse_detail_page(html: str, base: RawListing) -> RawListing:
    ad = _next_data(html)["props"]["pageProps"]["componentProps"]["adInfo"]["ad"]
    params = ad.get("params") or {}
    loc = ad.get("location") or {}
    photos = [
        i["paths"]["standard"] for i in ad.get("images") or [] if (i.get("paths") or {}).get("standard")
    ]
    description = ad.get("description") or base.description
    title = ad.get("subject") or base.title
    surface = _int(_param(params.get("primary"), "habitable_size")) or base.surface_m2 or _surface_from_text(
        title, description
    )
    bedrooms = _int(_param(params.get("secondary"), "rooms"))
    posted, refreshed = posting_dates(base.source_id, _local_naive(ad.get("listTime")))
    floor = _int(_param(params.get("secondary"), "floor"))
    if floor is None:
        floor = base.floor if base.floor is not None else extract_floor(f"{title} {description or ''}")
    return replace(
        base,
        title=title,
        description=description,
        price_mad=_int((ad.get("price") or {}).get("value")) or base.price_mad,
        city=(loc.get("city") or {}).get("name") or base.city,
        neighbourhood=(loc.get("area") or {}).get("name") or base.neighbourhood,
        bedrooms=bedrooms if bedrooms is not None else base.bedrooms,
        floor=floor,
        surface_m2=surface,
        furnished=(
            f if (f := _furnished(params.get("extra"), title, description)) is not None else base.furnished
        ),
        photos=photos or base.photos,
        posted_at=posted or base.posted_at,
        refreshed_at=refreshed or base.refreshed_at,
        amenities=_amenities(params.get("extra")) or base.amenities,
    )


class AvitoScraper:
    source = "avito"

    def __init__(
        self,
        client: httpx.Client | None = None,
        max_pages: int = 5,
        delay: tuple[float, float] = (1.5, 4.0),
        max_details: int = 30,
    ):
        self.client = client or httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9"},
            follow_redirects=True,
            timeout=30,
        )
        self.max_pages = max_pages
        self.delay = delay
        self.max_details = max_details
        self._first = True

    def _get(self, url: str) -> str:
        if not self._first:
            time.sleep(random.uniform(*self.delay))
        self._first = False
        r = self.client.get(url)
        r.raise_for_status()
        return r.text

    def scrape(self, area: Area) -> ScrapeResult:
        if not area.avito_url:
            return ScrapeResult([], "error", f"no avito_url configured for area {area.slug}")
        found: dict[str, RawListing] = {}
        visited: set[str] = set()
        url: str | None = area.avito_url
        try:
            for _ in range(self.max_pages):
                if not url or url in visited:
                    break
                visited.add(url)
                listings, url = parse_search_page(self._get(url), area.slug)
                for l in listings:
                    found.setdefault(l.source_id, l)
            todo = [l for l in found.values() if not l.description or l.surface_m2 is None]
            for l in todo[: self.max_details]:
                found[l.source_id] = parse_detail_page(self._get(l.url), l)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            return ScrapeResult(list(found.values()), "error", f"{type(e).__name__}: {e}")
        return ScrapeResult(list(found.values()), "ok")
