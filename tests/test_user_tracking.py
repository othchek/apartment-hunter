import sqlite3
from datetime import datetime, timedelta

import pytest

from hunter import storage
from hunter.models import Classification, ListingFilter, RawListing

T0 = datetime(2026, 11, 1, 12, 0)


def L(sid, **kw):
    base = dict(source="avito", source_id=sid, area="sala-al-jadida", url=f"https://x/{sid}",
                title=f"Appartement {sid}", bedrooms=2)
    base.update(kw)
    return RawListing(**base)


def seed(conn, *listings):
    ids = storage.upsert_listings(conn, list(listings), T0)
    for i in ids:
        storage.set_classification(conn, i, Classification("rental_monthly", ["t"]))
    return ids


def test_status_and_note_roundtrip_and_survive_rescrape(tmp_path):
    conn = storage.connect(tmp_path / "db")
    (i,) = seed(conn, L("a", price_mad=4000))
    storage.set_user_status(conn, i, "favourite")
    storage.set_note(conn, i, "visite samedi")
    storage.upsert_listings(conn, [L("a", price_mad=4000, description="new text")], T0 + timedelta(hours=3))
    r = storage.get_row(conn, i)
    assert r.user_status == "favourite" and r.note == "visite samedi"
    storage.set_user_status(conn, i, None)
    storage.set_note(conn, i, "")
    r = storage.get_row(conn, i)
    assert r.user_status is None and r.note is None


def test_bad_status_rejected(tmp_path):
    conn = storage.connect(tmp_path / "db")
    (i,) = seed(conn, L("a"))
    with pytest.raises(ValueError):
        storage.set_user_status(conn, i, "maybe")


def test_not_interested_is_hidden_and_counted(tmp_path):
    conn = storage.connect(tmp_path / "db")
    a, b = seed(conn, L("a", price_mad=4000), L("b", price_mad=4100))
    storage.set_user_status(conn, a, "not_interested")
    rows, counts = storage.query(conn, ListingFilter())
    assert [r.id for r in rows] == [b]
    assert counts["not_interested"] == 1
    rows, _ = storage.query(conn, ListingFilter(show="not_interested"))
    assert [r.id for r in rows] == [a]


def test_filter_by_my_status(tmp_path):
    conn = storage.connect(tmp_path / "db")
    a, b, c = seed(conn, L("a"), L("b"), L("c"))
    storage.set_user_status(conn, a, "favourite")
    storage.set_user_status(conn, b, "contacted")
    rows, _ = storage.query(conn, ListingFilter(user_status="favourite"))
    assert [r.id for r in rows] == [a]
    rows, _ = storage.query(conn, ListingFilter(user_status="mine"))  # favourite OR contacted
    assert {r.id for r in rows} == {a, b}


def test_price_drop_tracked(tmp_path):
    conn = storage.connect(tmp_path / "db")
    (i,) = seed(conn, L("a", price_mad=5000))
    assert storage.get_row(conn, i).price_drop is None
    t1 = T0 + timedelta(days=2)
    storage.upsert_listings(conn, [L("a", price_mad=4500)], t1)
    r = storage.get_row(conn, i)
    assert r.prev_price == 5000 and r.price_drop == 500 and r.price_changed_at == t1
    assert storage.price_history(conn, i) == [(5000, T0), (4500, t1)]
    # a missing price on a later scrape does not erase the drop
    storage.upsert_listings(conn, [L("a")], t1 + timedelta(hours=3))
    assert storage.get_row(conn, i).price_drop == 500


def test_price_increase_is_not_a_drop(tmp_path):
    conn = storage.connect(tmp_path / "db")
    (i,) = seed(conn, L("a", price_mad=4000))
    storage.upsert_listings(conn, [L("a", price_mad=4400)], T0 + timedelta(days=1))
    r = storage.get_row(conn, i)
    assert r.prev_price == 4000 and r.price_drop is None


def test_old_database_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript(storage.SCHEMA.split("CREATE TABLE IF NOT EXISTS runs")[0]
                      .replace("    user_status TEXT,\n", "").replace("    note TEXT,\n", "")
                      .replace("    prev_price INTEGER,\n", "").replace("    price_changed_at TEXT,\n", ""))
    old.execute("INSERT INTO listings (source, source_id, area, url, title, first_seen, last_seen) "
                "VALUES ('avito','a','sala-al-jadida','u','t','2026-11-01T12:00:00','2026-11-01T12:00:00')")
    old.commit(); old.close()
    conn = storage.connect(path)
    r = storage.all_rows(conn)[0]
    assert r.user_status is None and r.price_drop is None
    storage.set_user_status(conn, r.id, "contacted")
