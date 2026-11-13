from datetime import datetime, timedelta

from hunter import storage
from hunter.models import Classification, ListingFilter, RawListing

T0 = datetime(2026, 11, 1, 12, 0)


def L(sid, **kw):
    base = dict(source="avito", source_id=sid, area="sala-al-jadida",
                url=f"https://x/{sid}", title=f"Appartement {sid}")
    base.update(kw)
    return RawListing(**base)


def test_upsert_returns_only_new_ids(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    ids = storage.upsert_listings(conn, [L("a", price_mad=5000), L("b")], T0)
    assert len(ids) == 2
    t1 = T0 + timedelta(hours=3)
    again = storage.upsert_listings(conn, [L("a", price_mad=4800), L("b")], t1)
    assert again == []
    row = [r for r in storage.all_rows(conn) if r.source_id == "a"][0]
    assert row.price_mad == 4800
    assert row.first_seen == T0
    assert row.last_seen == t1


def test_upsert_does_not_wipe_known_fields_with_none(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    storage.upsert_listings(conn, [L("a", description="2 chambres", bedrooms=2)], T0)
    storage.upsert_listings(conn, [L("a")], T0 + timedelta(hours=1))
    row = storage.all_rows(conn)[0]
    assert row.description == "2 chambres"
    assert row.bedrooms == 2


def test_override_survives_upsert_and_reclassify(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    (i,) = storage.upsert_listings(conn, [L("a", price_mad=5000)], T0)
    storage.set_override(conn, i, "sale")
    storage.upsert_listings(conn, [L("a", price_mad=5100)], T0 + timedelta(hours=1))
    storage.set_classification(conn, i, Classification("rental_monthly", ["à louer"]))
    row = storage.get_row(conn, i)
    assert row.category == "rental_monthly"
    assert row.override_category == "sale"
    assert row.effective_category == "sale"


def test_stale_after_three_missed_ok_runs(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    (i,) = storage.upsert_listings(conn, [L("a")], T0)
    storage.record_run(conn, "avito", "sala-al-jadida", "ok", {"a"}, T0)
    for h in (1, 2):
        storage.record_run(conn, "avito", "sala-al-jadida", "ok", set(), T0 + timedelta(hours=h))
    storage.record_run(conn, "avito", "sala-al-jadida", "error", set(), T0 + timedelta(hours=3), "boom")
    assert storage.get_row(conn, i).stale is False
    storage.record_run(conn, "avito", "sala-al-jadida", "ok", set(), T0 + timedelta(hours=4))
    assert storage.get_row(conn, i).stale is True
    # seen again -> not stale
    storage.record_run(conn, "avito", "sala-al-jadida", "ok", {"a"}, T0 + timedelta(hours=5))
    assert storage.get_row(conn, i).stale is False


def test_stale_ignores_other_source(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    (i,) = storage.upsert_listings(conn, [L("a", source="facebook")], T0)
    for h in range(4):
        storage.record_run(conn, "avito", "sala-al-jadida", "ok", set(), T0 + timedelta(hours=h))
    assert storage.get_row(conn, i).stale is False


def _seed(conn):
    rows = {
        "good": L("good", bedrooms=2, price_mad=5000),
        "sale": L("sale", bedrooms=2, price_mad=900000),
        "short": L("short", bedrooms=2, price_mad=400),
        "dup": L("dup", bedrooms=2, price_mad=5000),
        "one": L("one", bedrooms=1, price_mad=3000),
        "norooms": L("norooms", price_mad=4000),
    }
    ids = dict(zip(rows, storage.upsert_listings(conn, list(rows.values()), T0)))
    cats = {"good": "rental_monthly", "sale": "sale", "short": "short_term",
            "dup": "rental_monthly", "one": "rental_monthly", "norooms": "rental_monthly"}
    for k, c in cats.items():
        storage.set_classification(conn, ids[k], Classification(c, ["test"]))
    storage.set_duplicate_of(conn, ids["dup"], ids["good"])
    return ids


def test_query_filters_and_hidden_counts(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    ids = _seed(conn)
    rows, counts = storage.query(conn, ListingFilter())
    assert {r.id for r in rows} == {ids["good"], ids["norooms"]}
    assert counts["sale"] == 1
    assert counts["short_term"] == 1
    assert counts["duplicate"] == 1
    assert counts["stale"] == 0
    rows, _ = storage.query(conn, ListingFilter(min_rooms=None))
    assert ids["one"] in {r.id for r in rows}
    rows, _ = storage.query(conn, ListingFilter(show="sale"))
    assert [r.id for r in rows] == [ids["sale"]]
    rows, _ = storage.query(conn, ListingFilter(max_price=4500))
    assert {r.id for r in rows} == {ids["norooms"]}


def test_query_respects_override(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    ids = _seed(conn)
    storage.set_override(conn, ids["sale"], "rental_monthly")
    rows, counts = storage.query(conn, ListingFilter())
    assert ids["sale"] in {r.id for r in rows}
    assert counts["sale"] == 0


def test_effective_rooms():
    from hunter.models import ListingRow
    assert ListingRow(**L("a", bedrooms=2).__dict__).effective_rooms == 2
    assert ListingRow(**L("a", rooms_pieces=3).__dict__).effective_rooms == 2
    assert ListingRow(**L("a").__dict__).effective_rooms is None


def test_last_runs(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    storage.record_run(conn, "facebook", "sala-al-jadida", "ok", {"x"}, T0)
    storage.record_run(conn, "facebook", "sala-al-jadida", "login_required", set(), T0 + timedelta(hours=1), "login wall")
    runs = storage.last_runs(conn)
    fb = [r for r in runs if r["source"] == "facebook"][0]
    assert fb["status"] == "login_required"
    assert fb["error"] == "login wall"


def test_furnished_filter_puts_confirmed_before_not_stated(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    ids = storage.upsert_listings(conn, [
        L("unk_new", bedrooms=2, posted_at=T0 + timedelta(days=2)),
        L("empty_old", bedrooms=2, furnished=False, posted_at=T0),
        L("furn", bedrooms=2, furnished=True, posted_at=T0 + timedelta(days=3)),
    ], T0)
    for i in ids:
        storage.set_classification(conn, i, Classification("rental_monthly", ["t"]))
    rows, _ = storage.query(conn, ListingFilter(furnished=False))
    assert [r.source_id for r in rows] == ["empty_old", "unk_new"]
    rows, _ = storage.query(conn, ListingFilter())
    assert [r.source_id for r in rows] == ["furn", "unk_new", "empty_old"]


def test_amenities_and_refreshed_at_round_trip(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    bumped = T0 + timedelta(days=30)
    storage.upsert_listings(conn, [L("a", amenities=["parking", "elevator"], posted_at=T0, refreshed_at=bumped)], T0)
    row = storage.all_rows(conn)[0]
    assert row.amenities == ["parking", "elevator"]
    assert row.posted_at == T0
    assert row.refreshed_at == bumped


def test_empty_amenities_do_not_wipe_known_ones(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    storage.upsert_listings(conn, [L("a", amenities=["parking"])], T0)
    storage.upsert_listings(conn, [L("a")], T0 + timedelta(hours=1))
    assert storage.all_rows(conn)[0].amenities == ["parking"]


def test_new_listing_without_amenities_reads_back_empty(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    storage.upsert_listings(conn, [L("a")], T0)
    row = storage.all_rows(conn)[0]
    assert row.amenities == [] and row.refreshed_at is None


def test_old_database_gains_amenities_and_refreshed_at(tmp_path):
    import sqlite3
    path = tmp_path / "old.sqlite"
    old = sqlite3.connect(path)
    old.executescript(storage.SCHEMA.replace("    amenities TEXT NOT NULL DEFAULT '[]',\n", "")
                      .replace("    refreshed_at TEXT,\n", ""))
    old.execute("INSERT INTO listings (source, source_id, area, url, title, first_seen, last_seen) "
                "VALUES ('avito','x','sala-al-jadida','https://x','t',?,?)", (T0.isoformat(), T0.isoformat()))
    old.commit()
    old.close()
    conn = storage.connect(path)
    row = storage.all_rows(conn)[0]
    assert row.amenities == [] and row.refreshed_at is None


def test_reposted_when_refreshed_well_after_posting():
    from hunter.models import ListingRow
    base = dict(source="avito", source_id="a", area="x", url="https://x", title="t")
    assert ListingRow(**base, posted_at=T0, refreshed_at=T0 + timedelta(days=30)).reposted
    assert not ListingRow(**base, posted_at=T0, refreshed_at=T0 + timedelta(days=1)).reposted
    assert not ListingRow(**base, posted_at=T0).reposted


def test_floor_round_trip_and_not_wiped(tmp_path):
    conn = storage.connect(tmp_path / "db.sqlite")
    storage.upsert_listings(conn, [L("a", floor=3), L("g", floor=0)], T0)
    storage.upsert_listings(conn, [L("a"), L("g")], T0 + timedelta(hours=1))  # search page without floor
    rows = {r.source_id: r for r in storage.all_rows(conn)}
    assert rows["a"].floor == 3 and rows["g"].floor == 0  # 0 = ground floor, must not read as "unknown"
