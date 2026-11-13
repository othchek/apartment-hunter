"""SQLite storage. Owned by the supervisor — workers: do not edit."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import fields
from datetime import datetime, timedelta
from pathlib import Path

from .models import (
    HIDDEN_KINDS,
    Category,
    Classification,
    ListingFilter,
    ListingRow,
    RawListing,
    Source,
    USER_STATUSES,
)

RAW_FIELDS = [f.name for f in fields(RawListing)]
_KEY = ("source", "source_id")
_DT_FIELDS = {"posted_at", "refreshed_at", "first_seen", "last_seen", "price_changed_at"}
_JSON_LIST_FIELDS = {"photos", "amenities"}  # stored as JSON text; an empty list never overwrites a known one

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    area TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    price_mad INTEGER,
    price_period TEXT,
    city TEXT,
    neighbourhood TEXT,
    rooms_pieces INTEGER,
    bedrooms INTEGER,
    surface_m2 INTEGER,
    floor INTEGER,
    furnished INTEGER,
    property_type TEXT,
    photos TEXT NOT NULL DEFAULT '[]',
    posted_at TEXT,
    refreshed_at TEXT,
    amenities TEXT NOT NULL DEFAULT '[]',
    category TEXT NOT NULL DEFAULT 'unknown',
    reasons TEXT NOT NULL DEFAULT '[]',
    classified INTEGER NOT NULL DEFAULT 0,
    override_category TEXT,
    duplicate_of INTEGER,
    stale INTEGER NOT NULL DEFAULT 0,
    user_status TEXT,
    note TEXT,
    prev_price INTEGER,
    price_changed_at TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    UNIQUE(source, source_id)
);
CREATE TABLE IF NOT EXISTS price_history (
    listing_id INTEGER NOT NULL,
    price INTEGER NOT NULL,
    seen_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    area TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    finished_at TEXT NOT NULL,
    count INTEGER NOT NULL,
    seen_ids TEXT NOT NULL
);
"""

STALE_AFTER_RUNS = 3


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")  # page reads/writes don't block on a running scrape
    conn.execute("PRAGMA busy_timeout=10000")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


# Columns added after the first release: (name, SQL type). Old databases get them on connect.
_ADDED_COLUMNS = [("user_status", "TEXT"), ("note", "TEXT"), ("prev_price", "INTEGER"), ("price_changed_at", "TEXT"),
                  ("refreshed_at", "TEXT"), ("amenities", "TEXT NOT NULL DEFAULT '[]'"), ("floor", "INTEGER")]


def _migrate(conn: sqlite3.Connection) -> None:
    have = {r["name"] for r in conn.execute("PRAGMA table_info(listings)")}
    with conn:
        for name, typ in _ADDED_COLUMNS:
            if name not in have:
                conn.execute(f"ALTER TABLE listings ADD COLUMN {name} {typ}")


def _enc(name: str, value):
    if value is None:
        return None
    if name in _JSON_LIST_FIELDS:
        return json.dumps(value)
    if name in _DT_FIELDS:
        return value.isoformat()
    if name == "furnished":
        return int(value)
    return value


def _row(r: sqlite3.Row) -> ListingRow:
    d = dict(r)
    for k in _JSON_LIST_FIELDS:
        d[k] = json.loads(d[k] or "[]")
    d["reasons"] = json.loads(d["reasons"] or "[]")
    for k in _DT_FIELDS:
        if d.get(k):
            d[k] = datetime.fromisoformat(d[k])
    if d["furnished"] is not None:
        d["furnished"] = bool(d["furnished"])
    d["classified"] = bool(d["classified"])
    d["stale"] = bool(d["stale"])
    return ListingRow(**d)


def upsert_listings(conn: sqlite3.Connection, listings: list[RawListing], now: datetime) -> list[int]:
    """Insert or update listings. Returns ids of rows that were NEW.

    On update, fields that come back as None/empty do not overwrite known values
    (search pages carry less data than detail pages). An update that changes
    content resets `classified` so the pipeline re-classifies the row.
    """
    new_ids: list[int] = []
    with conn:
        for l in listings:
            existing = conn.execute(
                "SELECT * FROM listings WHERE source=? AND source_id=?", (l.source, l.source_id)
            ).fetchone()
            if existing is None:
                cols = RAW_FIELDS + ["first_seen", "last_seen"]
                vals = [_enc(n, getattr(l, n)) for n in RAW_FIELDS] + [now.isoformat(), now.isoformat()]
                for k in _JSON_LIST_FIELDS:
                    if vals[cols.index(k)] is None:
                        vals[cols.index(k)] = "[]"
                cur = conn.execute(
                    f"INSERT INTO listings ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals
                )
                new_ids.append(cur.lastrowid)
                if l.price_mad is not None:
                    conn.execute("INSERT INTO price_history VALUES (?,?,?)", (cur.lastrowid, l.price_mad, now.isoformat()))
                continue
            sets, vals, changed = [], [], False
            for n in RAW_FIELDS:
                if n in _KEY:
                    continue
                v = getattr(l, n)
                if v is None or (n in _JSON_LIST_FIELDS and not v):
                    continue
                enc = _enc(n, v)
                if existing[n] != enc:
                    changed = True
                sets.append(f"{n}=?")
                vals.append(enc)
            old_price, new_price = existing["price_mad"], l.price_mad
            if new_price is not None and new_price != old_price:
                conn.execute("INSERT INTO price_history VALUES (?,?,?)", (existing["id"], new_price, now.isoformat()))
                if old_price is not None:
                    sets += ["prev_price=?", "price_changed_at=?"]
                    vals += [old_price, now.isoformat()]
            sets.append("last_seen=?")
            vals.append(now.isoformat())
            if changed:
                sets.append("classified=0")
            conn.execute(f"UPDATE listings SET {','.join(sets)} WHERE id=?", vals + [existing["id"]])
    return new_ids


def all_rows(conn: sqlite3.Connection, source: Source | None = None) -> list[ListingRow]:
    if source:
        cur = conn.execute("SELECT * FROM listings WHERE source=? ORDER BY id", (source,))
    else:
        cur = conn.execute("SELECT * FROM listings ORDER BY id")
    return [_row(r) for r in cur.fetchall()]


def get_row(conn: sqlite3.Connection, id: int) -> ListingRow | None:
    r = conn.execute("SELECT * FROM listings WHERE id=?", (id,)).fetchone()
    return _row(r) if r else None


def set_classification(conn: sqlite3.Connection, id: int, c: Classification) -> None:
    with conn:
        conn.execute(
            "UPDATE listings SET category=?, reasons=?, classified=1 WHERE id=?",
            (c.category, json.dumps(c.reasons, ensure_ascii=False), id),
        )


def set_duplicate_of(conn: sqlite3.Connection, id: int, other: int | None) -> None:
    with conn:
        conn.execute("UPDATE listings SET duplicate_of=? WHERE id=?", (other, id))


def set_user_status(conn: sqlite3.Connection, id: int, status: str | None) -> None:
    if status is not None and status not in USER_STATUSES:
        raise ValueError(f"status must be one of {USER_STATUSES} or None")
    with conn:
        conn.execute("UPDATE listings SET user_status=? WHERE id=?", (status, id))


def set_note(conn: sqlite3.Connection, id: int, note: str | None) -> None:
    note = (note or "").strip() or None
    with conn:
        conn.execute("UPDATE listings SET note=? WHERE id=?", (note, id))


def price_history(conn: sqlite3.Connection, id: int) -> list[tuple[int, datetime]]:
    rows = conn.execute("SELECT price, seen_at FROM price_history WHERE listing_id=? ORDER BY seen_at", (id,))
    return [(r["price"], datetime.fromisoformat(r["seen_at"])) for r in rows]


def set_override(conn: sqlite3.Connection, id: int, category: Category | None) -> None:
    with conn:
        conn.execute("UPDATE listings SET override_category=? WHERE id=?", (category, id))


def record_run(
    conn: sqlite3.Connection,
    source: Source,
    area: str,
    status: str,
    seen_ids: set[str],
    now: datetime,
    error: str | None = None,
) -> None:
    with conn:
        conn.execute(
            "INSERT INTO runs (source, area, status, error, finished_at, count, seen_ids) VALUES (?,?,?,?,?,?,?)",
            (source, area, status, error, now.isoformat(), len(seen_ids), json.dumps(sorted(seen_ids))),
        )
        if status != "ok":
            return
        recent = conn.execute(
            "SELECT seen_ids FROM runs WHERE source=? AND area=? AND status='ok' ORDER BY id DESC LIMIT ?",
            (source, area, STALE_AFTER_RUNS),
        ).fetchall()
        if len(recent) < STALE_AFTER_RUNS:
            return
        seen_any: set[str] = set()
        for r in recent:
            seen_any.update(json.loads(r["seen_ids"]))
        for r in conn.execute("SELECT id, source_id FROM listings WHERE source=? AND area=?", (source, area)).fetchall():
            conn.execute("UPDATE listings SET stale=? WHERE id=?", (int(r["source_id"] not in seen_any), r["id"]))


def last_runs(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM runs WHERE id IN (SELECT MAX(id) FROM runs GROUP BY source, area) ORDER BY source"
    ).fetchall()
    return [
        {k: r[k] for k in ("source", "area", "status", "error", "finished_at", "count")} for r in rows
    ]


def _matches(r: ListingRow, f: ListingFilter, now: datetime) -> bool:
    if f.user_status == "mine":
        if r.user_status not in ("favourite", "contacted"):
            return False
    elif f.user_status and r.user_status != f.user_status:
        return False
    if f.area and r.area != f.area:
        return False
    if f.neighbourhood and (r.neighbourhood or "").lower() != f.neighbourhood.lower():
        return False
    if r.source not in f.sources:
        return False
    if f.min_price is not None and (r.price_mad is None or r.price_mad < f.min_price):
        return False
    if f.max_price is not None and (r.price_mad is None or r.price_mad > f.max_price):
        return False
    if f.min_rooms is not None and r.effective_rooms is not None and r.effective_rooms < f.min_rooms:
        return False
    if f.min_surface is not None and r.surface_m2 is not None and r.surface_m2 < f.min_surface:
        return False
    if f.furnished is not None and r.furnished is not None and r.furnished != f.furnished:
        return False
    if f.posted_within_days is not None:
        ts = r.posted_at or r.first_seen
        if ts < now - timedelta(days=f.posted_within_days):
            return False
    return True


def query(
    conn: sqlite3.Connection, f: ListingFilter, now: datetime | None = None
) -> tuple[list[ListingRow], dict[str, int]]:
    """Rows matching f (newest first) plus counts per hidden kind under the same filters.

    Unknown values (rooms, surface, furnished) never exclude a row — they are shown
    with a badge instead (spec: don't silently drop real rentals).
    """
    now = now or datetime.now()
    counts = {k: 0 for k in HIDDEN_KINDS}
    out: list[ListingRow] = []
    for r in all_rows(conn):
        if not _matches(r, f, now):
            continue
        kind = r.hidden_kind
        if kind:
            counts[kind] += 1
        if (f.show == "visible" and kind is None) or (f.show != "visible" and kind == f.show):
            out.append(r)
    out.sort(key=lambda r: (r.posted_at or r.first_seen, r.id), reverse=True)
    if f.furnished is not None:
        # confirmed matches first, then "furnishing not stated" (stable sort keeps newest-first)
        out.sort(key=lambda r: r.furnished is None)
    return out, counts


def neighbourhoods(conn: sqlite3.Connection, area: str | None = None) -> list[str]:
    sql = "SELECT DISTINCT neighbourhood FROM listings WHERE neighbourhood IS NOT NULL"
    args: tuple = ()
    if area:
        sql += " AND area=?"
        args = (area,)
    return sorted(r[0] for r in conn.execute(sql + " ORDER BY 1", args).fetchall())
