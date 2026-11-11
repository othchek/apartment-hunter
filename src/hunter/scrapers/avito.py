"""Avito.ma scraper.

Avito is a Next.js site: every page embeds its data as JSON in
`<script id="__NEXT_DATA__">`, so we parse that instead of CSS selectors.

- Search page: `props.pageProps.componentProps.facetedSearchResponse.ads.details`
  (full description, price, bedrooms, photos, location, listTime) plus
  `componentProps.ads.ads` for the listing hrefs. Surface is not in the search
  data, so it is taken from the title/description ("78 m²") when present.
- Detail page: `props.pageProps.componentProps.adInfo.ad` (adds habitable_size).
"""
from __future__ import annotations

import json
import random
import re
import time
from dataclasses import replace
from datetime import datetime, timezone
from urllib.parse import urljoin

import httpx

from ..config import Area
from ..models import RawListing, ScrapeResult
from .text import extract_furnished, extract_surface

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


def _furnished(extra: list[dict] | None, title: str | None = None, description: str | None = None) -> bool | None:
    """Avito's checkbox when ticked; otherwise what the text says ("meublé", "non meublé", "vide")."""
    v = _param(extra, "furnished")
    if v in (True, "1", 1, "true"):
        return True
    return extract_furnished(" ".join(t for t in (title, description) if t))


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
                surface_m2=_surface_from_text(title, description),
                furnished=_furnished(params.get("extra"), title, description),
                property_type=", ".join(x for x in (cat, typ) if x) or None,
                photos=photos,
                posted_at=_local_naive(d.get("listTime")),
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
    return replace(
        base,
        title=title,
        description=description,
        price_mad=_int((ad.get("price") or {}).get("value")) or base.price_mad,
        city=(loc.get("city") or {}).get("name") or base.city,
        neighbourhood=(loc.get("area") or {}).get("name") or base.neighbourhood,
        bedrooms=bedrooms if bedrooms is not None else base.bedrooms,
        surface_m2=surface,
        furnished=(
            f if (f := _furnished(params.get("extra"), title, description)) is not None else base.furnished
        ),
        photos=photos or base.photos,
        posted_at=_local_naive(ad.get("listTime")) or base.posted_at,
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
