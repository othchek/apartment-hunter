import re
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from hunter import storage
from hunter.models import Classification, RawListing
from hunter.web.app import create_app

NOW = datetime.now()


def raw(sid, title, price, *, source="avito", bedrooms=None, surface=None, furnished=None, hood="Sala Al Jadida",
        photos=("https://img.test/abc-photo-001.jpg",)):
    return RawListing(source=source, source_id=sid, area="sala-al-jadida", url=f"https://ex.test/{sid}", title=title,
                      price_mad=price, bedrooms=bedrooms, surface_m2=surface, furnished=furnished,
                      neighbourhood=hood, photos=list(photos))


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "h.db"
    conn = storage.connect(path)
    rows = [
        (raw("r1", "Appartement 2 chambres à louer", 4500, bedrooms=2, surface=80, furnished=False), "rental_monthly"),
        (raw("r2", "Appart meublé 3 chambres", 7000, bedrooms=3, furnished=True, hood="Hay Karima", source="facebook"), "rental_monthly"),
        (raw("r3", "Studio à louer", 2500, bedrooms=1), "rental_monthly"),
        (raw("r4", "Appartement à louer", 5000), "rental_monthly"),  # rooms unknown → visible
        (raw("s1", "Appartement à vendre", 950000, bedrooms=2), "sale"),
        (raw("d1", "Appartement la nuit", 350, bedrooms=2), "short_term"),
    ]
    ids = {}
    old = NOW - timedelta(days=3)
    for l, cat in rows:
        (i,) = storage.upsert_listings(conn, [l], old if l.source_id != "r1" else NOW)
        storage.set_classification(conn, i, Classification(cat, [f"because {cat}"]))
        ids[l.source_id] = i
    conn.close()
    return path, ids


@pytest.fixture
def client(db):
    path, _ = db
    return TestClient(create_app(path))


def titles(resp):
    return [l["title"] for l in resp.json()["listings"]]


def test_default_view_shows_visible_rentals_with_two_plus_rooms(client):
    r = client.get("/api/listings")
    assert r.status_code == 200
    assert set(titles(r)) == {"Appartement 2 chambres à louer", "Appart meublé 3 chambres", "Appartement à louer"}
    assert r.json()["hidden_counts"]["sale"] == 1
    assert r.json()["hidden_counts"]["short_term"] == 1


def test_listing_payload_shape(client, db):
    _, ids = db
    l = next(x for x in client.get("/api/listings").json()["listings"] if x["id"] == ids["r1"])
    for k in ("id", "title", "url", "price_mad", "effective_rooms", "surface_m2", "neighbourhood", "source",
              "photos", "first_seen", "posted_at", "is_new", "effective_category", "reasons", "hidden_kind"):
        assert k in l
    assert l["effective_rooms"] == 2 and l["is_new"] is True and l["hidden_kind"] is None
    other = next(x for x in client.get("/api/listings").json()["listings"] if x["id"] == ids["r4"])
    assert other["is_new"] is False and other["effective_rooms"] is None


def test_filters(client):
    assert titles(client.get("/api/listings", params={"min_rooms": 0})).count("Studio à louer") == 1
    assert set(titles(client.get("/api/listings", params={"sources": "facebook"}))) == {"Appart meublé 3 chambres"}
    assert set(titles(client.get("/api/listings", params={"max_price": 4600}))) == {"Appartement 2 chambres à louer"}
    assert set(titles(client.get("/api/listings", params={"furnished": "true"}))) == {
        "Appart meublé 3 chambres", "Appartement à louer"}  # unknown furnished never excluded
    assert set(titles(client.get("/api/listings", params={"neighbourhood": "Hay Karima"}))) == {"Appart meublé 3 chambres"}


def test_multiple_neighbourhoods(client):
    r = client.get("/api/listings", params={"neighbourhood": "Hay Karima,Sala Al Jadida"})
    assert len(r.json()["listings"]) == 3
    assert r.json()["hidden_counts"]["sale"] == 1


def test_show_hidden_kind(client):
    r = client.get("/api/listings", params={"show": "sale"})
    ls = r.json()["listings"]
    assert [l["title"] for l in ls] == ["Appartement à vendre"]
    assert ls[0]["hidden_kind"] == "sale" and ls[0]["reasons"] == ["because sale"]


def test_bad_show_is_422(client):
    assert client.get("/api/listings", params={"show": "nope"}).status_code == 422


def test_neighbourhoods(client):
    assert client.get("/api/neighbourhoods", params={"area": "sala-al-jadida"}).json() == ["Hay Karima", "Sala Al Jadida"]


def test_override_round_trip(client, db):
    _, ids = db
    r = client.post(f"/api/listings/{ids['s1']}/override", json={"category": "rental_monthly"})
    assert r.status_code == 200
    assert "Appartement à vendre" in titles(client.get("/api/listings"))
    client.post(f"/api/listings/{ids['s1']}/override", json={"category": None})
    assert "Appartement à vendre" not in titles(client.get("/api/listings"))


def test_override_bad_category_422_and_missing_404(client, db):
    _, ids = db
    assert client.post(f"/api/listings/{ids['s1']}/override", json={"category": "castle"}).status_code == 422
    assert client.post("/api/listings/99999/override", json={"category": "sale"}).status_code == 404


def test_scrape_calls_trigger(db):
    path, _ = db
    calls = []
    c = TestClient(create_app(path, scrape_trigger=calls.append))
    r = c.post("/api/scrape", json={"sources": ["avito"]})
    assert r.status_code == 202
    assert calls == [["avito"]]
    assert c.post("/api/scrape", json={}).status_code == 202
    assert calls[-1] == ["avito", "facebook"]
    assert c.post("/api/scrape", json={"sources": ["mubawab"]}).status_code == 422


def test_scrape_without_trigger_is_noop(client):
    assert client.post("/api/scrape", json={"sources": ["avito"]}).status_code == 202


def test_status_flags_facebook_login_required(db):
    path, _ = db
    conn = storage.connect(path)
    storage.record_run(conn, "avito", "sala-al-jadida", "ok", {"r1"}, NOW)
    storage.record_run(conn, "facebook", "sala-al-jadida", "login_required", set(), NOW, error="checkpoint")
    conn.close()
    s = TestClient(create_app(path)).get("/api/status").json()
    assert s["facebook_login_required"] is True
    assert {r["source"] for r in s["runs"]} == {"avito", "facebook"}


def test_status_ok_when_no_runs(client):
    assert client.get("/api/status").json() == {"runs": [], "facebook_login_required": False}


def test_non_http_listing_url_is_dropped(tmp_path):
    conn = storage.connect(tmp_path / "x.db")
    l = raw("js", "Appartement à louer", 4500, bedrooms=2)
    l.url = "javascript:alert(1)"
    (i,) = storage.upsert_listings(conn, [l], NOW)
    storage.set_classification(conn, i, Classification("rental_monthly", ["x"]))
    conn.close()
    ls = TestClient(create_app(tmp_path / "x.db")).get("/api/listings").json()["listings"]
    assert ls[0]["url"] is None



def test_price_hint_exposed_when_price_missing(tmp_path):
    conn = storage.connect(tmp_path / "h.db")
    l = raw("h1", "Appartement meublé", None, bedrooms=2)
    l.description = "Longue durée : 7 500 DH/mois. Courte durée : 8 500 DH/mois"
    m = raw("h2", "Appartement à louer", 4500, bedrooms=2)
    m.description = "Loyer 4500 dh"
    for i in storage.upsert_listings(conn, [l, m], NOW):
        storage.set_classification(conn, i, Classification("rental_monthly", ["x"]))
    conn.close()
    ls = {x["title"]: x for x in TestClient(create_app(tmp_path / "h.db")).get("/api/listings").json()["listings"]}
    assert ls["Appartement meublé"]["price_hint_mad"] == 7500
    assert ls["Appartement meublé"]["price_hint_period"] == "month"
    assert ls["Appartement à louer"]["price_hint_mad"] is None  # only when price_mad is missing


def test_wanted_is_a_hidden_kind_in_api(tmp_path):
    conn = storage.connect(tmp_path / "w.db")
    (i,) = storage.upsert_listings(conn, [raw("w1", "Je cherche un appartement", 4000, bedrooms=2)], NOW)
    storage.set_classification(conn, i, Classification("wanted", ["Wanted ad"]))
    conn.close()
    c = TestClient(create_app(tmp_path / "w.db"))
    assert c.get("/api/listings").json()["hidden_counts"]["wanted"] == 1
    assert [l["title"] for l in c.get("/api/listings", params={"show": "wanted"}).json()["listings"]] == ["Je cherche un appartement"]
    assert c.post(f"/api/listings/{i}/override", json={"category": "wanted"}).status_code == 200


def test_page_has_wanted_label(tmp_path):
    js = TestClient(create_app(tmp_path / "w.db")).get("/static/app.js").text
    assert "wanted:" in js and "Wanted ads" in js


def test_studio_rooms_hint_used_by_min_rooms_filter(tmp_path):
    conn = storage.connect(tmp_path / "s.db")
    rows = [raw("st", "Studio à louer agdal", 3000), raw("ap", "Appartement à louer", 4000),
            raw("f3", "Appartement F3 à louer", 4200), raw("b2", "Appartement 2 chambres", 5000, bedrooms=2)]
    for i in storage.upsert_listings(conn, rows, NOW):
        storage.set_classification(conn, i, Classification("rental_monthly", ["x"]))
    conn.close()
    c = TestClient(create_app(tmp_path / "s.db"))
    default = {l["title"]: l for l in c.get("/api/listings").json()["listings"]}
    assert set(default) == {"Appartement à louer", "Appartement F3 à louer", "Appartement 2 chambres"}  # studio dropped (0 < 2)
    assert default["Appartement F3 à louer"]["rooms_hint"] == 2
    assert default["Appartement à louer"]["rooms_hint"] is None   # unknown rooms still shown
    assert default["Appartement 2 chambres"]["rooms_hint"] == 2
    anyrooms = {l["title"]: l for l in c.get("/api/listings", params={"min_rooms": 0}).json()["listings"]}
    assert anyrooms["Studio à louer agdal"]["rooms_hint"] == 0
    three = {l["title"] for l in c.get("/api/listings", params={"min_rooms": 3}).json()["listings"]}
    assert three == {"Appartement à louer"}  # F3 (2) dropped, unknown kept


def test_page_has_not_apartment_label(tmp_path):
    js = TestClient(create_app(tmp_path / "w.db")).get("/static/app.js").text
    assert "not_apartment:" in js and "Not an apartment" in js


def _furnish_db(tmp_path):
    conn = storage.connect(tmp_path / "f.db")
    spec = [  # (sid, furnished, hours ago, hood) — newest unknown is newer than every confirmed one
        ("u_new", None, 1, "Hay Karima"), ("y_old", True, 50, "Sala Al Jadida"), ("y_new", True, 5, "Hay Karima"),
        ("n_mid", False, 20, "Sala Al Jadida"), ("u_old", None, 60, "Sala Al Jadida"),
    ]
    for sid, furn, h, hood in spec:
        (i,) = storage.upsert_listings(conn, [raw(sid, f"Appartement {sid}", 4500, bedrooms=2, furnished=furn, hood=hood)],
                                       NOW - timedelta(hours=h))
        storage.set_classification(conn, i, Classification("rental_monthly", ["x"]))
    conn.close()
    return TestClient(create_app(tmp_path / "f.db"))


def test_furnished_filter_confirmed_first_then_not_stated(tmp_path):
    c = _furnish_db(tmp_path)
    ls = c.get("/api/listings", params={"furnished": "true"}).json()["listings"]
    assert [l["title"] for l in ls] == ["Appartement y_new", "Appartement y_old", "Appartement u_new", "Appartement u_old"]
    assert [l["furnished_known"] for l in ls] == [True, True, False, False]


def test_furnished_order_kept_with_several_neighbourhoods(tmp_path):
    c = _furnish_db(tmp_path)
    ls = c.get("/api/listings", params={"furnished": "false", "neighbourhood": "Hay Karima,Sala Al Jadida"}).json()["listings"]
    assert [l["title"] for l in ls] == ["Appartement n_mid", "Appartement u_new", "Appartement u_old"]


def test_without_furnished_filter_plain_newest_first(tmp_path):
    c = _furnish_db(tmp_path)
    ls = c.get("/api/listings").json()["listings"]
    assert [l["title"] for l in ls][:2] == ["Appartement u_new", "Appartement y_new"]
    assert {l["title"]: l["furnished_known"] for l in ls}["Appartement u_new"] is False


def test_page_renders_furnishing_divider(tmp_path):
    js = TestClient(create_app(tmp_path / "w.db")).get("/static/app.js").text
    assert "Furnishing not stated" in js


def test_page_has_out_of_area_label(tmp_path):
    js = TestClient(create_app(tmp_path / "w.db")).get("/static/app.js").text
    assert "out_of_area:" in js and "Outside Sala Al Jadida" in js


# --- user tracking (supervisor fix 6) ---------------------------------------------

@pytest.fixture
def track(tmp_path):
    path = tmp_path / "t.db"
    conn = storage.connect(path)
    spec = [("a", "Appartement A", 5000, 2), ("b", "Appartement B", 6000, 3), ("s", "Studio S", 3000, 0),
            ("x", "Appartement vendu X", 900000, 2)]
    ids = {}
    for sid, title, price, bed in spec:
        (i,) = storage.upsert_listings(conn, [raw(sid, title, price, bedrooms=bed)], NOW - timedelta(days=2))
        storage.set_classification(conn, i, Classification("sale" if sid == "x" else "rental_monthly", ["r"]))
        ids[sid] = i
    # price drop on A: 5000 -> 4500
    storage.upsert_listings(conn, [raw("a", "Appartement A", 4500, bedrooms=2)], NOW - timedelta(days=1))
    conn.close()
    return TestClient(create_app(path)), ids


def _get(c, i, **params):
    return next(l for l in c.get("/api/listings", params=params).json()["listings"] if l["id"] == i)


def test_listing_json_has_tracking_fields(track):
    c, ids = track
    a = _get(c, ids["a"])
    assert a["price_mad"] == 4500 and a["prev_price"] == 5000 and a["price_drop"] == 500
    assert a["price_changed_at"] and a["user_status"] is None and a["note"] is None
    assert _get(c, ids["b"])["price_drop"] is None


def test_status_round_trip_and_errors(track):
    c, ids = track
    r = c.post(f"/api/listings/{ids['b']}/status", json={"status": "favourite"})
    assert r.status_code == 200 and r.json()["user_status"] == "favourite"
    assert c.post(f"/api/listings/{ids['b']}/status", json={"status": "loved"}).status_code == 422
    assert c.post("/api/listings/99999/status", json={"status": "favourite"}).status_code == 404
    assert c.post(f"/api/listings/{ids['b']}/status", json={"status": None}).json()["user_status"] is None


def test_not_interested_is_hidden_and_listed_in_its_view(track):
    c, ids = track
    c.post(f"/api/listings/{ids['a']}/status", json={"status": "not_interested"})
    body = c.get("/api/listings").json()
    assert ids["a"] not in [l["id"] for l in body["listings"]]
    assert body["hidden_counts"]["not_interested"] == 1
    assert [l["id"] for l in c.get("/api/listings", params={"show": "not_interested"}).json()["listings"]] == [ids["a"]]


def test_note_round_trip_limits(track):
    c, ids = track
    r = c.post(f"/api/listings/{ids['a']}/note", json={"note": "  Called Monday, visit Thursday  "})
    assert r.status_code == 200 and r.json()["note"] == "Called Monday, visit Thursday"
    assert c.post(f"/api/listings/{ids['a']}/note", json={"note": "x" * 1001}).status_code == 422
    assert c.post(f"/api/listings/{ids['a']}/note", json={"note": "x" * 1000}).status_code == 200
    assert c.post(f"/api/listings/{ids['a']}/note", json={"note": None}).json()["note"] is None
    assert c.post("/api/listings/99999/note", json={"note": "hi"}).status_code == 404


def test_price_history(track):
    c, ids = track
    h = c.get(f"/api/listings/{ids['a']}/history").json()
    assert [p["price"] for p in h] == [5000, 4500] and all("seen_at" in p for p in h)
    assert c.get("/api/listings/99999/history").status_code == 404


def test_user_status_views_and_my_counts(track):
    c, ids = track
    c.post(f"/api/listings/{ids['s']}/status", json={"status": "favourite"})   # studio: below default 2+ rooms
    c.post(f"/api/listings/{ids['x']}/status", json={"status": "favourite"})   # auto-hidden as sale
    c.post(f"/api/listings/{ids['b']}/status", json={"status": "contacted"})
    body = c.get("/api/listings").json()
    assert body["my_counts"] == {"favourite": 2, "contacted": 1}
    fav = {l["id"] for l in c.get("/api/listings", params={"user_status": "favourite"}).json()["listings"]}
    assert fav == {ids["s"], ids["x"]}   # My list ignores sidebar filters and auto-hiding
    mine = {l["id"] for l in c.get("/api/listings", params={"user_status": "mine"}).json()["listings"]}
    assert mine == {ids["s"], ids["x"], ids["b"]}
    assert c.get("/api/listings", params={"user_status": "nope"}).status_code == 422


def test_my_counts_ignore_filters(track):
    c, ids = track
    c.post(f"/api/listings/{ids['b']}/status", json={"status": "favourite"})
    assert c.get("/api/listings", params={"max_price": 100}).json()["my_counts"] == {"favourite": 1, "contacted": 0}


def test_page_has_tracking_ui(tmp_path):
    js = TestClient(create_app(tmp_path / "w.db")).get("/static/app.js").text
    html = TestClient(create_app(tmp_path / "w.db")).get("/").text
    for s in ("not_interested:", "Not interested", "/status", "/note", "Price drops"):
        assert s in js, s
    assert 'id="my-list"' in html and 'id="drops-chip"' in html


# --- areas (supervisor fix 7) -------------------------------------------------------

def test_api_areas_lists_config_areas(tmp_path):
    from hunter.config import AREAS
    got = TestClient(create_app(tmp_path / "a.db")).get("/api/areas").json()
    assert [a["slug"] for a in got] == list(AREAS)
    assert got[0] == {"slug": "sala-al-jadida", "label": "Sala Al Jadida", "city": "Salé", "scope": "district"}
    assert {"slug": "kenitra", "label": "Kénitra", "city": "Kénitra", "scope": "city"} in got
    assert got[2] == {"slug": "rabat", "label": "Rabat", "city": "Rabat", "scope": "city"}
    assert got[3] == {"slug": "temara", "label": "Témara", "city": "Témara", "scope": "city"}
    assert len(got) == 4


def test_area_switch_renders_four_areas_with_short_labels(tmp_path):
    html = TestClient(create_app(tmp_path / "a.db")).get("/").text
    for slug, short in [("sala-al-jadida", "S"), ("kenitra", "K"), ("rabat", "R"), ("temara", "T")]:
        assert f'data-area="{slug}"' in html
        assert re.search(rf'data-area="{slug}"[^>]*data-short="{short}"', html)


@pytest.fixture
def two_areas(tmp_path):
    path = tmp_path / "two.db"
    conn = storage.connect(path)
    s = raw("s1", "Appartement Sala", 4500, bedrooms=2)
    k = raw("k1", "Appartement Kénitra", 3500, bedrooms=2, hood="Bir Rami")
    k.area = "kenitra"
    ids = {}
    for l in (s, k):
        (i,) = storage.upsert_listings(conn, [l], NOW)
        storage.set_classification(conn, i, Classification("rental_monthly", ["x"]))
        ids[l.source_id] = i
    storage.set_user_status(conn, ids["s1"], "favourite")
    storage.set_user_status(conn, ids["k1"], "favourite")
    conn.close()
    return TestClient(create_app(path)), ids


def test_listings_follow_area_and_carry_area_label(two_areas):
    c, ids = two_areas
    k = c.get("/api/listings", params={"area": "kenitra"}).json()["listings"]
    assert [l["id"] for l in k] == [ids["k1"]]
    assert k[0]["area"] == "kenitra" and k[0]["area_label"] == "Kénitra"
    assert c.get("/api/neighbourhoods", params={"area": "kenitra"}).json() == ["Bir Rami"]


def test_my_list_spans_all_areas(two_areas):
    c, ids = two_areas
    body = c.get("/api/listings", params={"area": "kenitra", "user_status": "favourite"}).json()
    assert {l["id"] for l in body["listings"]} == {ids["s1"], ids["k1"]}
    assert body["my_counts"]["favourite"] == 2


def test_unknown_area_is_422(two_areas):
    c, _ = two_areas
    assert c.get("/api/listings", params={"area": "atlantis"}).status_code == 422


def test_page_has_area_switch(tmp_path):
    html = TestClient(create_app(tmp_path / "w.db")).get("/").text
    assert 'id="area-switch"' in html and 'data-area="kenitra"' in html and 'data-area="sala-al-jadida"' in html


def test_reposted_listing_is_not_new_and_exposes_amenities(tmp_path):
    path = tmp_path / "h.db"
    conn = storage.connect(path)
    bumped = raw("b1", "Appartement 2 chambres", 4000, bedrooms=2)
    bumped.posted_at, bumped.refreshed_at = NOW - timedelta(days=200), NOW - timedelta(hours=2)
    bumped.amenities = ["parking", "elevator"]
    fresh = raw("f1", "Appartement 2 chambres neuf", 4200, bedrooms=2)
    fresh.posted_at = fresh.refreshed_at = NOW - timedelta(hours=1)
    for l in (bumped, fresh):
        (i,) = storage.upsert_listings(conn, [l], NOW)  # both first seen just now
        storage.set_classification(conn, i, Classification("rental_monthly", ["ok"]))
    conn.close()
    got = {l["title"]: l for l in TestClient(create_app(path)).get("/api/listings").json()["listings"]}
    b, f = got["Appartement 2 chambres"], got["Appartement 2 chambres neuf"]
    assert b["reposted"] is True and b["is_new"] is False
    assert b["amenities"] == ["parking", "elevator"] and b["refreshed_at"]
    assert f["reposted"] is False and f["is_new"] is True and f["amenities"] == []
    # newest real posting first: the bump does not lift the old ad to the top
    assert [l["title"] for l in TestClient(create_app(path)).get("/api/listings").json()["listings"]][0] == f["title"]


def test_payload_has_floor(tmp_path):
    path = tmp_path / "h.db"
    conn = storage.connect(path)
    l = raw("fl", "Appartement 2 chambres", 4000, bedrooms=2)
    l.floor = 0
    (i,) = storage.upsert_listings(conn, [l], NOW)
    storage.set_classification(conn, i, Classification("rental_monthly", ["ok"]))
    conn.close()
    (got,) = TestClient(create_app(path)).get("/api/listings").json()["listings"]
    assert got["floor"] == 0
