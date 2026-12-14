from datetime import datetime
from pathlib import Path

from hunter.config import AREAS
from hunter.models import RawListing
from hunter.scrapers.facebook import (
    FacebookScraper,
    is_logged_in_cookies,
    is_login_wall,
    login_complete,
    parse_detail_html,
    parse_search_html,
)

FIX = Path(__file__).parent / "fixtures" / "facebook"
SEARCH = (FIX / "search.html").read_text()
SCROLLED = (FIX / "search_scrolled.html").read_text()
DETAIL_A = (FIX / "item_1458637889755095.html").read_text()
DETAIL_B = (FIX / "item_1673098407825317.html").read_text()
LOGGED_OUT = (FIX / "logged_out.html").read_text()
AREA = AREAS["sala-al-jadida"]
SEARCH_URL = AREA.facebook_url


def test_logged_in_cookie_detection():
    assert is_logged_in_cookies([{"name": "datr", "value": "x"}, {"name": "c_user", "value": "123"}])
    assert not is_logged_in_cookies([{"name": "datr", "value": "x"}])
    assert not is_logged_in_cookies([{"name": "c_user", "value": ""}])


def test_login_not_complete_while_on_checkpoint_or_login_page():
    ok = [{"name": "c_user", "value": "123"}]
    assert login_complete(ok, "https://www.facebook.com/")
    assert not login_complete(ok, "https://www.facebook.com/checkpoint/?next=x")
    assert not login_complete(ok, "https://www.facebook.com/two_step_verification/two_factor/")
    assert not login_complete(ok, "https://www.facebook.com/login/?next=x")
    assert not login_complete([], "https://www.facebook.com/")


def test_area_has_facebook_url():
    assert SEARCH_URL.startswith("https://www.facebook.com/marketplace/108085075885850/propertyrentals?")
    assert "sortBy=creation_time_descend" in SEARCH_URL
    # centred on Sala Al Jadida (OSM suburb centre 33.999,-6.743), 4 km: whole district, no Rabat
    assert "latitude=33.999&longitude=-6.743&radius=4" in SEARCH_URL


def test_parse_search_extracts_item_ids_titles_prices():
    listings = parse_search_html(SEARCH, "sala-al-jadida")
    assert len(listings) == 24  # feed only; the rentals-map teaser item is not part of the results
    assert len({l.source_id for l in listings}) == 24
    assert "2291426904697390" not in {l.source_id for l in listings}
    for l in listings:
        assert l.source == "facebook" and l.area == "sala-al-jadida" and l.title
        assert l.url == f"https://www.facebook.com/marketplace/item/{l.source_id}/"
        assert l.price_mad is None or l.price_mad > 0
    a = next(l for l in listings if l.source_id == "1458637889755095")
    assert a.price_mad == 5000
    assert a.title.startswith("Superbe Appartement Haute Standing")
    assert a.city == "Salé"
    assert a.posted_at == datetime.fromtimestamp(1794402991)
    assert a.photos and a.photos[0].startswith("https://scontent")


def test_parse_search_scrolled_adds_dom_cards():
    listings = parse_search_html(SCROLLED, "sala-al-jadida")
    ids = {l.source_id for l in listings}
    assert len(listings) >= 60
    dom_only = next(l for l in listings if l.source_id == "2658016954648717")
    assert dom_only.title == "للكراء"
    assert dom_only.price_mad == 3500
    assert dom_only.city == "Salé"
    assert dom_only.photos
    assert "1458637889755095" in ids


def test_detail_adds_description():
    base = parse_search_html(SEARCH, "sala-al-jadida")
    base = next(l for l in base if l.source_id == "1458637889755095")
    l = parse_detail_html(DETAIL_A, base)
    assert l.description.startswith("Loyer mensuel : 5 000 DH")
    assert l.surface_m2 == 85
    assert l.bedrooms == 2
    assert l.price_mad == 5000
    assert l.property_type == "Property to rent"
    assert len(l.photos) == 12
    assert l.city == "Salé" and l.posted_at == base.posted_at


def test_detail_for_other_item_is_ignored():
    base = RawListing(source="facebook", source_id="999", area="a", url="u", title="t")
    assert parse_detail_html(DETAIL_A, base) == base


def test_login_wall_detected():
    assert is_login_wall(LOGGED_OUT, SEARCH_URL)
    assert not is_login_wall(SEARCH, SEARCH_URL)
    assert not is_login_wall(DETAIL_A, "https://www.facebook.com/marketplace/item/1458637889755095/")
    assert is_login_wall("<html></html>", "https://www.facebook.com/login/?next=x")
    assert is_login_wall("<html></html>", "https://www.facebook.com/checkpoint/1501092823525282/")


class FakeBrowser:
    def __init__(self, pages: dict[str, str] | None = None, default_detail: str = DETAIL_A, fail: set[str] = frozenset()):
        self.pages = pages or {}
        self.default_detail = default_detail
        self.fail = fail
        self.calls: list[tuple[str, int]] = []

    def __call__(self, url: str, scrolls: int) -> tuple[str, str]:
        self.calls.append((url, scrolls))
        if url in self.fail:
            raise RuntimeError("net down")
        if url in self.pages:
            return url, self.pages[url]
        if url == SEARCH_URL:
            return url, SEARCH
        return url, self.default_detail

    @property
    def detail_urls(self):
        return [u for u, _ in self.calls if "/marketplace/item/" in u]


def _scraper(fetch, **kw):
    sleeps = []
    s = FacebookScraper(Path("/nonexistent"), fetch=fetch, sleep=sleeps.append, **kw)
    return s, sleeps


def test_scrape_respects_max_details_and_prefers_unknown_ids():
    all_ids = [l.source_id for l in parse_search_html(SEARCH, "x")]
    known = set(all_ids[:20])
    fb = FakeBrowser()
    s, sleeps = _scraper(fb, max_details=3, known_ids=known)
    result = s.scrape(AREA)
    assert result.status == "ok"
    assert len(result.listings) == 24
    assert fb.calls[0] == (SEARCH_URL, s.scrolls) and s.scrolls >= 3
    assert len(fb.detail_urls) == 3
    assert all(u.split("/")[-2] not in known for u in fb.detail_urls)
    assert len(sleeps) == 3 and all(2 <= d <= 6 for d in sleeps)


def test_scrape_skips_known_ids_entirely():
    all_ids = {l.source_id for l in parse_search_html(SEARCH, "x")}
    fb = FakeBrowser()
    s, _ = _scraper(fb, max_details=30, known_ids=all_ids)
    assert s.scrape(AREA).status == "ok"
    assert fb.detail_urls == []


def test_login_wall_midrun_returns_partial_and_login_required():
    fb = FakeBrowser()
    calls = {"n": 0}

    def fetch(url, scrolls):
        if "/marketplace/item/" in url:
            calls["n"] += 1
            if calls["n"] == 2:
                return "https://www.facebook.com/checkpoint/123/", "<html></html>"
        return fb(url, scrolls)

    s, _ = _scraper(fetch, max_details=10)
    result = s.scrape(AREA)
    assert result.status == "login_required"
    assert len(result.listings) == 24
    assert calls["n"] == 2  # stopped right at the wall, no retry
    assert result.error


def test_login_wall_on_search_page():
    s, _ = _scraper(FakeBrowser(pages={SEARCH_URL: LOGGED_OUT}))
    result = s.scrape(AREA)
    assert result.status == "login_required" and result.listings == []


def test_detail_failure_returns_error_with_partial():
    first = [l for l in parse_search_html(SEARCH, "x")][0]
    s, _ = _scraper(FakeBrowser(fail={first.url}), max_details=5)
    result = s.scrape(AREA)
    assert result.status == "error" and "net down" in result.error
    assert len(result.listings) == 24


def test_missing_profile_dir_means_login_required(tmp_path):
    s = FacebookScraper(tmp_path / "nope")
    result = s.scrape(AREA)
    assert result.status == "login_required"
    assert "login-facebook" in result.error


def test_dom_card_multiline_title_keeps_location_last():
    html = (
        '<div role="main"><a href="/marketplace/item/42/?ref=x"><img src="https://scontent/x.jpg">'
        "<span>MAD3,000</span><span>Appartement à louer</span><span>(Bla frach)</span><span>Salé</span></a></div>"
    )
    [l] = parse_search_html(html, "a")
    assert l.title == "Appartement à louer (Bla frach)"
    assert l.city == "Salé" and l.price_mad == 3000


import pytest

from hunter.scrapers.facebook import _from_card


@pytest.mark.parametrize(
    "lines,title,price,city",
    [
        (["MAD4,000", "Appartement 4000dh Sala Jadida", "Salé"], "Appartement 4000dh Sala Jadida", 4000, "Salé"),
        (["MAD3,500", "MAD4,000", "Appartement", "Salé"], "Appartement", 3500, "Salé"),  # struck-through old price
        (["Free", "Appartement en location", "Salé"], "Appartement en location", None, "Salé"),
        (["Free", "MAD340,000", "سيدي علال شقة", "Salé"], "سيدي علال شقة", 340000, "Salé"),
        (["Madinat Al Irfane 2 chambres", "Rabat, Morocco"], "Madinat Al Irfane 2 chambres", None, "Rabat"),
        (["Prix réduit", "MAD3,000", "Appartement", "Salé"], "Appartement", 3000, "Salé"),
        (["3 500 MAD", "Appartement a louer 7000 dhs", "Salé"], "Appartement a louer 7000 dhs", 3500, "Salé"),
    ],
)
def test_dom_card_price_and_title_lines(lines, title, price, city):
    l = _from_card("1", lines, None, "a")
    assert (l.title, l.price_mad, l.city) == (title, price, city)


def test_search_page_with_no_listings_is_an_error_not_ok():
    s, _ = _scraper(FakeBrowser(pages={SEARCH_URL: '<html><script>{"USER_ID":"100000000000000"}</script></html>'}))
    result = s.scrape(AREA)
    assert result.status == "error" and "no listings" in result.error


from hunter.scrapers.facebook import detail_priority


def _card(title: str, city: str | None) -> RawListing:
    return RawListing(source="facebook", source_id="1", area="sala-al-jadida", url="u", title=title, city=city)


def test_detail_priority_orders_alias_then_city_then_unknown_and_skips_other_cities():
    assert detail_priority(_card("شقة للكراء بسلا الجديدة", "Salé"), AREA) == 0
    assert detail_priority(_card("Appartement Sala Al Jadida", None), AREA) == 0
    assert detail_priority(_card("Appartement à Rabat près de Sala El Jadida", "Rabat"), AREA) == 0  # text wins
    assert detail_priority(_card("Appartement à louer", "Salé"), AREA) == 1
    assert detail_priority(_card("Appartement à louer", "Sale"), AREA) == 1
    assert detail_priority(_card("Appartement à louer", None), AREA) == 2
    assert detail_priority(_card("Appartement à louer", "Rabat"), AREA) is None
    assert detail_priority(_card("Appartement à louer", "Sidi Bouqnadel"), AREA) is None


def test_scrape_skips_detail_visits_for_other_cities_but_keeps_their_cards():
    fb = FakeBrowser(pages={SEARCH_URL: SCROLLED})
    s, _ = _scraper(fb, max_details=100)
    result = s.scrape(AREA)
    # Rabat cards whose text doesn't name the area (one Rabat card says "sala El jadida": text wins)
    rabat = {
        l.source_id for l in parse_search_html(SCROLLED, "x") if l.city == "Rabat" and detail_priority(l, AREA) is None
    }
    assert len(rabat) == 15
    assert not any(u.split("/")[-2] in rabat for u in fb.detail_urls)
    assert rabat <= {l.source_id for l in result.listings}
    assert len(fb.detail_urls) == len(result.listings) - len(rabat)


def test_scrape_spends_detail_budget_on_alias_mentions_first():
    fb = FakeBrowser(pages={SEARCH_URL: SCROLLED})
    s, _ = _scraper(fb, max_details=3)
    s.scrape(AREA)
    cards = {l.source_id: l for l in parse_search_html(SCROLLED, "x")}
    visited = [cards[u.split("/")[-2]] for u in fb.detail_urls]
    assert len(visited) == 3 and all(detail_priority(l, AREA) == 0 for l in visited)


# ---------------------------------------------------------------- Kénitra (whole city)

KENITRA = AREAS["kenitra"]
SEARCH_KENITRA = (FIX / "search_kenitra.html").read_text()


def test_kenitra_facebook_url_is_city_wide():
    assert KENITRA.facebook_url.startswith("https://www.facebook.com/marketplace/110671262287922/propertyrentals?")
    assert "latitude=34.256&longitude=-6.582&radius=7" in KENITRA.facebook_url
    assert "sortBy=creation_time_descend" in KENITRA.facebook_url


def test_detail_priority_is_driven_by_the_area_not_hardcoded_to_sale():
    def card(title, city):
        return RawListing(source="facebook", source_id="1", area="kenitra", url="u", title=title, city=city)

    # FB writes the city without the accent: "Kenitra" must still equal area.city "Kénitra"
    assert detail_priority(card("Appartement à louer", "Kenitra"), KENITRA) is not None
    assert detail_priority(card("شقة للكراء القنيطرة", None), KENITRA) == 0
    assert detail_priority(card("Appartement à louer", "Mehdia"), KENITRA) is None
    assert detail_priority(card("Appartement à louer", "Salé"), KENITRA) is None
    # and the other way round: Kénitra cards are off-area for Sala Al Jadida
    assert detail_priority(card("Appartement à louer", "Kenitra"), AREA) is None


def test_kenitra_scrape_visits_kenitra_cards_and_skips_mehdia():
    fb = FakeBrowser(pages={KENITRA.facebook_url: SEARCH_KENITRA})
    s, _ = _scraper(fb, max_details=100)
    result = s.scrape(KENITRA)
    cards = {l.source_id: l for l in parse_search_html(SEARCH_KENITRA, "kenitra")}
    visited = {u.split("/")[-2] for u in fb.detail_urls}
    skipped = {i for i, l in cards.items() if detail_priority(l, KENITRA) is None}
    assert {cards[i].city for i in skipped} == {"Mehdia"}
    assert visited == set(cards) - skipped
    assert {l.source_id for l in result.listings} >= set(cards)  # Mehdia cards still stored


# ---------------------------------------------------------------- browser lifecycle
# `hunter serve` lives for days; every scrape must leave no node driver / Chrome behind.

import hunter.scrapers.facebook as fbmod
from hunter.scrapers.facebook import FacebookScraper as _FS

_SEARCH_HTML = (Path(__file__).parent / "fixtures" / "facebook" / "search.html").read_text()


class _FakePage:
    def __init__(self, log, fail_goto=False):
        self.log, self.fail_goto, self.url = log, fail_goto, ""
        self.mouse = self

    def goto(self, url, **kw):
        if self.fail_goto:
            raise RuntimeError("net::ERR_TIMED_OUT")
        self.url = url

    def wheel(self, *a):
        pass

    def content(self):
        return _SEARCH_HTML


class _FakeCtx:
    def __init__(self, log, page, fail_close=False):
        self.log, self.pages, self.fail_close = log, [page], fail_close

    def close(self):
        self.log.append("ctx.close")
        if self.fail_close:
            raise RuntimeError("Target closed")


class _FakePW:
    def __init__(self, log, fail_launch=False, fail_goto=False, fail_close=False):
        self.log, self.fail_launch = log, fail_launch
        self.ctx = _FakeCtx(log, _FakePage(log, fail_goto), fail_close)
        self.chromium = self

    def launch_persistent_context(self, profile, **kw):
        self.log.append(("launch", profile, kw.get("headless")))
        if self.fail_launch:
            raise RuntimeError("chrome failed to start")
        return self.ctx

    def stop(self):
        self.log.append("pw.stop")


def _scrape_with(monkeypatch, tmp_path, **fails):
    log: list = []
    monkeypatch.setattr(fbmod, "_start_playwright", lambda: (log.append("pw.start"), _FakePW(log, **fails))[1])
    s = _FS(tmp_path, max_details=2, delay=(0, 0), sleep=lambda s: None)
    return s.scrape(AREAS["sala-al-jadida"]), log


def test_browser_is_shut_down_after_successful_run(monkeypatch, tmp_path):
    result, log = _scrape_with(monkeypatch, tmp_path)
    assert result.status == "ok" and result.listings
    assert log.count("pw.start") == 1 and log[-2:] == ["ctx.close", "pw.stop"]


def test_browser_is_shut_down_when_a_page_load_fails(monkeypatch, tmp_path):
    result, log = _scrape_with(monkeypatch, tmp_path, fail_goto=True)
    assert result.status == "error" and "ERR_TIMED_OUT" in result.error
    assert log[-2:] == ["ctx.close", "pw.stop"]


def test_playwright_is_stopped_when_chrome_fails_to_launch(monkeypatch, tmp_path):
    result, log = _scrape_with(monkeypatch, tmp_path, fail_launch=True)
    assert result.status == "error"
    assert log[-1] == "pw.stop" and "ctx.close" not in log


def test_failing_context_close_still_stops_playwright_and_keeps_results(monkeypatch, tmp_path):
    result, log = _scrape_with(monkeypatch, tmp_path, fail_close=True)
    assert log[-2:] == ["ctx.close", "pw.stop"]
    assert result.status == "ok" and result.listings  # a cleanup hiccup must not throw the run away


def test_each_scrape_gets_its_own_browser(monkeypatch, tmp_path):
    log: list = []
    monkeypatch.setattr(fbmod, "_start_playwright", lambda: (log.append("pw.start"), _FakePW(log))[1])
    s = _FS(tmp_path, max_details=0, delay=(0, 0), sleep=lambda s: None)
    s.scrape(AREAS["sala-al-jadida"])
    s.scrape(AREAS["kenitra"])
    assert log.count("pw.start") == 2 and log.count("pw.stop") == 2
    assert log[-1] == "pw.stop"


def test_facebook_floor_comes_from_text():
    from hunter.scrapers.facebook import _with_text_hints

    l = RawListing(source="facebook", source_id="1", area="sala-al-jadida", url="u",
                   title="Appartement à louer", description="Bel appart au 3ème étage, ascenseur")
    assert _with_text_hints(l).floor == 3
    rdc = RawListing(source="facebook", source_id="2", area="sala-al-jadida", url="u", title="Appartement RDC")
    assert _with_text_hints(rdc).floor == 0
    tall = RawListing(source="facebook", source_id="3", area="sala-al-jadida", url="u", title="immeuble R+4")
    assert _with_text_hints(tall).floor is None


# ---------------------------------------------------------------- one detail budget per run
# Global constraint: <= 30 detail pages per Facebook RUN, i.e. across every area of that run.


def _eligible(area=AREA) -> int:
    from hunter.scrapers.facebook import detail_priority

    return sum(detail_priority(l, area) is not None for l in parse_search_html(SEARCH, area.slug))


def test_detail_budget_is_shared_by_every_scrape_of_one_scraper():
    fb = FakeBrowser()
    s, _ = _scraper(fb, max_details=30)
    e = _eligible()
    assert e > 10  # enough cards that 3 areas would blow a per-area budget
    for _ in range(3):
        s.known_ids = set()
        assert s.scrape(AREA).status == "ok"
    assert len(fb.detail_urls) == min(3 * e, 30) <= 30
    assert s.details_used == len(fb.detail_urls)


def test_per_area_share_caps_a_single_scrape():
    fb = FakeBrowser()
    s, _ = _scraper(fb, max_details=30)
    s.per_area = 5
    s.scrape(AREA)
    assert len(fb.detail_urls) == 5 and s.details_used == 5


def test_exhausted_budget_still_scrapes_the_search_page():
    fb = FakeBrowser()
    s, _ = _scraper(fb, max_details=30)
    s.details_used = 30
    result = s.scrape(AREA)
    assert result.status == "ok" and len(result.listings) == 24
    assert fb.detail_urls == [] and len(fb.calls) == 1


def test_card_with_only_price_and_location_gets_its_city():
    # seen on Rabat's search page: no title line, just "MAD800" and "Rabat, Morocco"
    l = _from_card("1664009978689127", ["MAD800", "Rabat, Morocco"], None, "rabat")
    assert l.city == "Rabat" and l.price_mad == 800
    one_line = _from_card("2", ["MAD800", "Bel appartement"], None, "rabat")
    assert one_line.city is None and one_line.title == "Bel appartement"  # a lone title stays a title


# ---------------------------------------------------------------- Rabat (whole city)


def test_rabat_facebook_url_is_city_centred_5km():
    from urllib.parse import parse_qs, urlparse

    u = urlparse(AREAS["rabat"].facebook_url)
    assert u.path == "/marketplace/107930952574950/propertyrentals"  # FB city_page "Rabat, Morocco"
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert (q["latitude"], q["longitude"], q["radius"]) == ("33.985", "-6.85", "5")
    assert q["sortBy"] == "creation_time_descend"


def test_parse_rabat_search_fixture():
    from collections import Counter

    from hunter.scrapers.facebook import detail_priority

    html = (Path(__file__).parent / "fixtures" / "facebook" / "search_rabat.html").read_text()
    listings = parse_search_html(html, "rabat")
    assert len(listings) == 54
    assert Counter(l.city for l in listings) == {"Rabat": 54}  # no Salé/Témara at 5 km
    assert all(l.area == "rabat" and l.url.startswith("https://www.facebook.com/marketplace/item/") for l in listings)
    assert sum(l.price_mad is not None for l in listings) == 39
    rabat = AREAS["rabat"]
    assert all(detail_priority(l, rabat) is not None for l in listings)  # all eligible for a detail visit
    assert not is_login_wall(html, rabat.facebook_url)


# ---------------------------------------------------------------- Témara (whole city)


def test_temara_facebook_url_is_city_centred_4km():
    from urllib.parse import parse_qs, urlparse

    u = urlparse(AREAS["temara"].facebook_url)
    # FB city_page "Temara"; the /marketplace/temara/ slug does NOT resolve (FB falls back to a 65 km default)
    assert u.path == "/marketplace/111916645492261/propertyrentals"
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert (q["latitude"], q["longitude"], q["radius"]) == ("33.92", "-6.905", "4")
    assert q["sortBy"] == "creation_time_descend"


def test_parse_temara_search_fixture():
    from collections import Counter

    from hunter.scrapers.facebook import detail_priority

    html = (Path(__file__).parent / "fixtures" / "facebook" / "search_temara.html").read_text()
    listings = parse_search_html(html, "temara")
    assert len(listings) == 84
    assert Counter(l.city for l in listings) == {"Temara": 84}  # no Rabat/Harhoura/Skhirat cards at 4 km
    assert all(l.area == "temara" and l.url.startswith("https://www.facebook.com/marketplace/item/") for l in listings)
    assert sum(l.price_mad is not None for l in listings) == 76
    temara = AREAS["temara"]
    assert all(detail_priority(l, temara) is not None for l in listings)
    assert not is_login_wall(html, temara.facebook_url)
