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
    assert a.refreshed_at == _local("2026-11-11T11:57:07Z")  # listTime: last bump
    assert a.posted_at < datetime(2026, 9, 1)  # id 58468218 dates from mid-August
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


# ---------------------------------------------------------------- real posting date
# Avito's listTime is reset when an ad is bumped; the listId is assigned once and grows steadily.

from datetime import timedelta

from hunter import storage
from hunter.models import AMENITIES
from hunter.scrapers.avito import estimate_posted_at, posting_dates


def test_estimate_is_monotonic_and_matches_anchors():
    from hunter.scrapers.avito import _ID_ANCHORS

    for day, list_id in _ID_ANCHORS:
        assert estimate_posted_at(list_id).date() == day.date()
    ids = [40_000_000, 56_000_000, 58_111_730, 58_500_000, 58_900_000, 59_062_294]
    dates = [estimate_posted_at(i) for i in ids]
    assert dates == sorted(dates)
    assert estimate_posted_at(58_183_186).date() == datetime(2026, 7, 2).date()  # between June/July anchors


def test_estimate_extrapolates_past_newest_anchor_without_going_wild():
    from hunter.scrapers.avito import _ID_ANCHORS

    last_day, last_id = _ID_ANCHORS[-1]
    e = estimate_posted_at(last_id + 66_000)  # ~10 days of ads at the recent rate
    assert last_day + timedelta(days=8) < e < last_day + timedelta(days=12)


def test_bumped_ad_keeps_original_date_and_listtime_becomes_refreshed_at():
    bumped = datetime(2026, 11, 11, 14, 50)
    posted, refreshed = posting_dates("58183186", bumped)  # posted ~July 2026, bumped in November
    assert refreshed == bumped
    assert posted == estimate_posted_at(58183186)
    assert bumped - posted > timedelta(days=100)


def test_fresh_ad_keeps_exact_listtime():
    t = datetime(2026, 11, 11, 11, 10, 23)
    assert posting_dates("59052514", t) == (t, t)
    # within the estimator's noise (a couple of days): listTime is exact, keep it
    t2 = datetime(2026, 11, 6, 11, 43)
    assert posting_dates("59018502", t2) == (t2, t2)


def test_id_newer_than_every_anchor_never_goes_past_listtime_or_now():
    t = datetime(2026, 11, 11, 9, 0)
    assert posting_dates("99999999", t) == (t, t)
    posted, refreshed = posting_dates("99999999", None)
    assert refreshed is None and posted <= datetime.now()
    assert posting_dates("not-a-number", t) == (t, t)


def test_search_page_separates_posted_and_refreshed():
    listings, _ = parse_search_page(SEARCH, "sala-al-jadida")
    old = next(l for l in listings if l.source_id == "58183186")
    assert old.posted_at < datetime(2026, 7, 10) and old.refreshed_at > datetime(2026, 11, 1)
    fresh = max(listings, key=lambda l: int(l.source_id))
    assert fresh.posted_at == fresh.refreshed_at
    assert all(l.posted_at <= l.refreshed_at for l in listings)


def test_kenitra_bumped_ads_are_flagged_reposted_once_stored(tmp_path):
    listings, _ = parse_search_page((FIX / "search_kenitra.html").read_text(), "kenitra")
    conn = storage.connect(tmp_path / "h.db")
    storage.upsert_listings(conn, listings, datetime(2026, 11, 11, 18, 0))
    rows = {r.source_id: r for r in storage.all_rows(conn)}
    assert rows["43673195"].reposted  # id from years ago, listTime 2026-11-10
    assert not rows[max(rows, key=int)].reposted  # the newest id was really posted at its listTime


def test_detail_page_does_not_overwrite_estimate_with_bumped_listtime():
    est = estimate_posted_at(58468218)
    base = RawListing(source="avito", source_id="58468218", area="sala-al-jadida", url="u", title="t", posted_at=est)
    l = parse_detail_page(DETAIL_A, base)
    assert l.refreshed_at == _local("2026-11-11T11:57:07Z")
    # 58468218 is ~mid-August 2026 by id but listed 2026-11-11: a bumped ad
    assert l.posted_at == est


# ---------------------------------------------------------------- amenities


def _amenity_counts(listings):
    return {a: sum(a in l.amenities for l in listings) for a in AMENITIES}


def test_search_page_amenities_kenitra():
    listings, _ = parse_search_page((FIX / "search_kenitra.html").read_text(), "kenitra")
    assert _amenity_counts(listings) == {
        "parking": 27, "elevator": 30, "airconditioner": 23, "heater": 15, "balcony": 20,
        "terrace": 9, "security": 26, "janitor": 24, "furnished_kitchen": 28,
    }
    for l in listings:
        assert l.amenities == [a for a in AMENITIES if a in l.amenities]  # AMENITIES order, no dupes
        assert "furnished" not in l.amenities


def test_search_page_amenities_sala():
    listings, _ = parse_search_page(SEARCH, "sala-al-jadida")
    assert _amenity_counts(listings) == {
        "parking": 20, "elevator": 20, "airconditioner": 14, "heater": 1, "balcony": 19,
        "terrace": 9, "security": 20, "janitor": 17, "furnished_kitchen": 16,
    }


def test_detail_page_amenities_and_empty_keeps_base():
    base = RawListing(source="avito", source_id="1", area="a", url="u", title="t", amenities=["parking"])
    assert parse_detail_page(DETAIL_A, base).amenities == ["parking", "elevator", "airconditioner", "balcony", "terrace"]
    assert parse_detail_page(DETAIL_B, base).amenities == ["parking"]  # detail page lists none


def test_amenities_ignores_unknown_and_false():
    from hunter.scrapers.avito import _amenities

    extra = [
        {"id": "terrace", "booleanValue": True},
        {"id": "pool", "booleanValue": True},
        {"id": "parking", "booleanValue": False},
        {"key": "elevator", "value": "1"},
        {"id": "furnished", "booleanValue": True},
    ]
    assert _amenities(extra) == ["elevator", "terrace"]
    assert _amenities(None) == []


# ---------------------------------------------------------------- floor


def test_search_page_floor_kenitra():
    from collections import Counter

    listings, _ = parse_search_page((FIX / "search_kenitra.html").read_text(), "kenitra")
    c = Counter(l.floor for l in listings)
    # 34/35 from Avito's "Étage" param (0 = "Rez de chaussée"); the one without it says nothing in text
    assert {k: v for k, v in c.items() if k is not None} == {0: 1, 1: 12, 2: 5, 3: 6, 4: 4, 5: 2, 6: 2, 8: 2}


def test_search_page_floor_sala():
    from collections import Counter

    listings, _ = parse_search_page(SEARCH, "sala-al-jadida")
    c = Counter(l.floor for l in listings)
    assert {k: c[k] for k in (0, 1, 2, 3, 4, 5)} == {0: 4, 1: 9, 2: 9, 3: 6, 4: 4, 5: 1}


def test_detail_page_floor_and_ground_floor_is_zero():
    base = RawListing(source="avito", source_id="1", area="a", url="u", title="t", floor=7)
    assert parse_detail_page(DETAIL_A, base).floor == 2
    assert parse_detail_page(DETAIL_B, base).floor == 0  # "0" = rez-de-chaussée, not "unknown"


def test_detail_page_without_floor_keeps_search_value():
    base = RawListing(source="avito", source_id="1", area="a", url="u", title="t", floor=3)
    html = DETAIL_A.replace('"key": "floor"', '"key": "nofloor"').replace('"key":"floor"', '"key":"nofloor"')
    assert parse_detail_page(html, base).floor == 3


def test_floor_falls_back_to_text_when_param_missing():
    listings, _ = parse_search_page(SEARCH.replace('"id":"floor"', '"id":"nofloor"'), "sala-al-jadida")
    by_id = {l.source_id: l.floor for l in listings}
    assert by_id["58468218"] == 2  # "Situé au 2ᵉ étage"
    assert by_id["59047553"] == 2  # "au deuxième étage"
    assert by_id["59044061"] == 1  # "premier étage"
    assert by_id["59030651"] == 3  # "au 3e étage"
    assert by_id["59035476"] == 1  # "au 1er étage ... en R+5": the building height is not the floor
    k, _ = parse_search_page((FIX / "search_kenitra.html").read_text().replace('"id": "floor"', '"id": "nofloor"'), "kenitra")
    assert {l.source_id: l.floor for l in k}["58281886"] == 0  # "au rez-de-chaussée"


# ---------------------------------------------------------------- Rabat (whole city)

RABAT = AREAS["rabat"]


def test_rabat_has_city_wide_avito_url():
    assert RABAT.avito_url == "https://www.avito.ma/fr/rabat/appartements-%C3%A0_louer"


def test_parse_rabat_search_page():
    from collections import Counter

    listings, next_url = parse_search_page((FIX / "search_rabat.html").read_text(), "rabat")
    assert len(listings) == 37
    assert all(l.area == "rabat" and l.city == "Rabat" for l in listings)  # no Salé/Témara cards
    hoods = Counter(l.neighbourhood for l in listings)
    assert hoods["Hay Riad"] == 16 and hoods["Agdal"] == 11 and hoods["Souissi"] == 3
    assert next_url == "https://www.avito.ma/fr/rabat/appartements-%C3%A0_louer?o=2"
    # page 1 is sorted by listTime, so it is mostly bumped old ads: their real date comes from the id
    assert sum(l.posted_at < l.refreshed_at for l in listings) == 33


# ---------------------------------------------------------------- Témara (whole city)

TEMARA = AREAS["temara"]


def test_temara_has_city_wide_avito_url():
    # ASCII slug: Avito's city slugs have no accents (the Kénitra trap)
    assert TEMARA.avito_url == "https://www.avito.ma/fr/temara/appartements-%C3%A0_louer"


def test_parse_temara_search_page():
    from collections import Counter

    listings, next_url = parse_search_page((FIX / "search_temara.html").read_text(), "temara")
    assert len(listings) == 35
    assert all(l.area == "temara" for l in listings)
    assert Counter(l.city for l in listings) == {"Temara": 35}  # Avito spells it without the accent; no Rabat
    hoods = Counter(l.neighbourhood for l in listings)
    assert hoods["Wifak"] == 13 and hoods["Autre secteur"] == 10 and hoods["Riad Oulad Mtaa"] == 4
    assert hoods["Harhoura"] == 5  # Avito files Harhoura (a separate coastal commune) under Témara
    assert next_url == "https://www.avito.ma/fr/temara/appartements-%C3%A0_louer?o=2"
