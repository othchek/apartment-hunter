from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from hunter.config import AREAS
from hunter.models import RawListing
from hunter.scrapers.avito import AvitoScraper, parse_detail_page, parse_search_page

FIX = Path(__file__).parent / "fixtures" / "avito"
SEARCH = (FIX / "search_page1.html").read_text()
DETAIL_A = (FIX / "detail_58468218.html").read_text()
DETAIL_B = (FIX / "detail_59052514.html").read_text()
AREA = AREAS["sala-al-jadida"]


def _local(iso_z: str) -> datetime:
    return datetime.fromisoformat(iso_z).replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def test_area_has_avito_url():
    assert AREA.avito_url.startswith("https://www.avito.ma/fr/sale/sala_el_jadida/appartements")


def test_parse_search_page_extracts_listings():
    listings, next_url = parse_search_page(SEARCH, "sala-al-jadida")
    assert len(listings) == 35
    for l in listings:
        assert l.source == "avito"
        assert l.source_id and l.url.startswith("https://www.avito.ma/") and l.title
        assert l.area == "sala-al-jadida"
        assert l.posted_at is not None and l.posted_at.tzinfo is None
    assert any(l.price_mad and l.photos for l in listings)
    assert next_url == "https://www.avito.ma/fr/sale/sala_el_jadida/appartements-%C3%A0_louer?o=2"

    a = next(l for l in listings if l.source_id == "58468218")
    assert a.price_mad == 6000
    assert a.bedrooms == 2
    assert a.city == "Salé" and a.neighbourhood == "Sala El Jadida"
    assert a.surface_m2 == 78  # from "78 m²" in the title
    assert a.posted_at == _local("2026-11-11T11:57:07Z")
    assert a.photos[0] == "https://content.avito.ma/classifieds/images/10153644696?t=images"
    assert a.description.startswith("Appartement à louer à Salé.")
    assert a.url.endswith("_58468218.htm")


def test_parse_search_page_furnished_flag():
    listings, _ = parse_search_page(SEARCH, "sala-al-jadida")
    import re
    furnished = [l for l in listings if l.furnished is True]
    assert len(furnished) == 15  # 8 via Avito's flag + 7 that say "meublé" in their text
    # absence of the flag alone is not "unfurnished": only explicit text makes it False
    for l in listings:
        if l.furnished is False:
            assert re.search(r"non[ -]?meubl|\bvide\b|sans meubles", (l.title + " " + (l.description or "")), re.I)


def test_parse_search_page_without_next_link():
    html = SEARCH.replace('rel="next"', 'rel="nope"')
    _, next_url = parse_search_page(html, "sala-al-jadida")
    assert next_url is None


def test_parse_detail_page_fills_rooms_surface_description():
    base = RawListing(source="avito", source_id="59052514", area="sala-al-jadida", url="u", title="t")
    l = parse_detail_page(DETAIL_B, base)
    assert l.description == "Contactez-nous pour plus d'informations"
    assert l.surface_m2 == 80
    assert l.bedrooms == 2
    assert l.price_mad == 4500
    assert l.neighbourhood == "Sala El Jadida"
    assert l.title == "Appartement à louer 80 m² à Salé El Jadida"
    assert l.photos and l.posted_at == _local("2026-11-11T11:10:23Z")
    assert l.url == "u" and l.area == "sala-al-jadida"


def test_parse_detail_page_surface_from_params():
    base = RawListing(source="avito", source_id="58468218", area="sala-al-jadida", url="u", title="t")
    assert parse_detail_page(DETAIL_A, base).surface_m2 == 78


def _paged_search(o: int) -> str:
    return SEARCH.replace("appartements-à_louer?o=2\"/>", f"appartements-à_louer?o={o + 1}\"/>")


class Recorder:
    def __init__(self, fail_on: str | None = None):
        self.urls: list[str] = []
        self.fail_on = fail_on

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.urls.append(url)
        if self.fail_on and self.fail_on in url:
            raise httpx.ConnectError("boom", request=request)
        if "_59052514.htm" in url:
            return httpx.Response(200, text=DETAIL_B)
        if url.endswith(".htm"):
            return httpx.Response(200, text=DETAIL_A)
        o = int(request.url.params.get("o", "1"))
        return httpx.Response(200, text=_paged_search(o))

    @property
    def search_urls(self):
        return [u for u in self.urls if not u.endswith(".htm")]

    @property
    def detail_urls(self):
        return [u for u in self.urls if u.endswith(".htm")]


def test_scrape_uses_client_and_stops_at_max_pages():
    rec = Recorder()
    client = httpx.Client(transport=httpx.MockTransport(rec))
    result = AvitoScraper(client=client, max_pages=2, delay=(0, 0), max_details=3).scrape(AREA)
    assert result.status == "ok"
    assert len(rec.search_urls) == 2
    assert rec.search_urls[1].endswith("?o=2")
    # same fixture served twice -> deduplicated by source_id
    assert len(result.listings) == 35
    # detail pages only for listings missing description or surface, capped
    assert 0 < len(rec.detail_urls) <= 3


def test_scrape_detail_fills_missing_surface():
    rec = Recorder()
    client = httpx.Client(transport=httpx.MockTransport(rec))
    result = AvitoScraper(client=client, max_pages=1, delay=(0, 0), max_details=100).scrape(AREA)
    missing_before = {l.source_id for l in parse_search_page(SEARCH, "x")[0] if l.surface_m2 is None or not l.description}
    assert len(rec.detail_urls) == len(missing_before)
    assert all(l.surface_m2 is not None for l in result.listings if l.source_id in missing_before)


def test_scrape_network_error_returns_partial():
    rec = Recorder(fail_on="o=2")
    client = httpx.Client(transport=httpx.MockTransport(rec))
    result = AvitoScraper(client=client, max_pages=3, delay=(0, 0), max_details=0).scrape(AREA)
    assert result.status == "error"
    assert "boom" in (result.error or "")
    assert len(result.listings) == 35


def test_scrape_http_error_status_returns_error():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503, text="no")))
    result = AvitoScraper(client=client, max_pages=1, delay=(0, 0)).scrape(AREA)
    assert result.status == "error" and result.listings == []


def test_furnished_falls_back_to_text_when_flag_absent():
    from hunter.scrapers.avito import _furnished
    assert _furnished(None, "Appartement meublé à louer", None) is True
    assert _furnished([], "Appartement à louer", "Appartement non meublé, 2 chambres") is False
    assert _furnished(None, "Appartement à louer", "2 chambres, salon") is None
    assert _furnished([{"key": "furnished", "value": True}], "Appartement vide", None) is True


# ---------------------------------------------------------------- Kénitra (whole city)

KENITRA = AREAS["kenitra"]


def test_kenitra_has_city_wide_avito_url():
    assert KENITRA.avito_url == "https://www.avito.ma/fr/kenitra/appartements-%C3%A0_louer"


def test_parse_kenitra_search_page():
    html = (FIX / "search_kenitra.html").read_text()
    listings, next_url = parse_search_page(html, "kenitra")
    assert len(listings) == 35
    assert all(l.city == "Kénitra" and l.area == "kenitra" for l in listings)
    assert sum(1 for l in listings if l.neighbourhood) > 20  # Centre, Maamora, Mimosas...
    assert next_url == "https://www.avito.ma/fr/kenitra/appartements-%C3%A0_louer?o=2"
