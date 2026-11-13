"""FastAPI backend: JSON API + the layout-A page."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from .. import storage
from ..classify import extract_price_hint, rooms_hint
from ..config import AREAS
from ..models import AMENITIES, CATEGORIES, HIDDEN_KINDS, SOURCES, USER_STATUSES, ListingFilter, ListingRow

NEW_WITHIN = timedelta(hours=24)
WEB_DIR = Path(__file__).parent


class OverrideBody(BaseModel):
    category: str | None = None


class StatusBody(BaseModel):
    status: str | None = None


NOTE_MAX = 1000


class NoteBody(BaseModel):
    note: str | None = None


MY_LIST = {"favourite": ("favourite",), "contacted": ("contacted",), "mine": ("favourite", "contacted")}


class ScrapeBody(BaseModel):
    sources: list[str] | None = None


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _safe_url(url: str | None) -> str | None:
    """Only http(s) links reach the page — a scraped "javascript:" URL must never become an href."""
    return url if url and urlsplit(url).scheme in ("http", "https") else None


def listing_json(r: ListingRow, now: datetime) -> dict[str, Any]:
    # When the source gives no price, surface the one written in the text ("Longue durée : 7 500 DH/mois").
    hint = extract_price_hint(f"{r.title} {r.description or ''}") if r.price_mad is None else None
    return {
        "id": r.id,
        "title": r.title,
        "url": _safe_url(r.url),
        "price_mad": r.price_mad,
        "price_period": r.price_period,
        "price_hint_mad": hint[0] if hint else None,
        "price_hint_period": hint[1] if hint else None,
        "effective_rooms": r.effective_rooms,
        # bedrooms for filtering/display: known value, else implied by the title (studio = 0, F3 = 2)
        "rooms_hint": r.effective_rooms if r.effective_rooms is not None else rooms_hint(r),
        "rooms_pieces": r.rooms_pieces,
        "bedrooms": r.bedrooms,
        "surface_m2": r.surface_m2,
        "floor": r.floor,
        "furnished": r.furnished,
        "furnished_known": r.furnished is not None,
        "neighbourhood": r.neighbourhood,
        "city": r.city,
        "source": r.source,
        "area": r.area,
        "area_label": AREAS[r.area].label if r.area in AREAS else r.area,
        "photos": [p for p in r.photos if _safe_url(p)],
        "first_seen": _iso(r.first_seen),
        "posted_at": _iso(r.posted_at),
        "refreshed_at": _iso(r.refreshed_at),
        "reposted": r.reposted,
        # new to us AND a genuinely new offer — an old ad bumped back to the top is "reposted", not new
        "is_new": r.first_seen >= now - NEW_WITHIN and not r.reposted,
        "amenities": [a for a in r.amenities if a in AMENITIES],
        "category": r.category,
        "override_category": r.override_category,
        "effective_category": r.effective_category,
        "reasons": r.reasons,
        "hidden_kind": r.hidden_kind,
        "user_status": r.user_status,
        "note": r.note,
        "prev_price": r.prev_price,
        "price_drop": r.price_drop,
        "price_changed_at": _iso(r.price_changed_at),
    }


def _bool(v: str | None) -> bool | None:
    if v is None or v == "" or v.lower() in ("any", "either"):
        return None
    if v.lower() in ("true", "1", "yes"):
        return True
    if v.lower() in ("false", "0", "no"):
        return False
    raise HTTPException(422, f"furnished must be true/false, got {v!r}")


def create_app(db_path: Path, scrape_trigger: Callable[[list[str]], None] | None = None) -> FastAPI:
    """Build the app. `scrape_trigger(sources)` runs as a background task after the 202 is sent."""
    app = FastAPI(title="Apartment Hunter")
    db_path = Path(db_path)

    @contextmanager
    def db() -> Iterator:
        conn = storage.connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=WEB_DIR / "templates")

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        area = next(iter(AREAS.values()))
        version = int(max(p.stat().st_mtime for p in (WEB_DIR / "static").iterdir()))
        return templates.TemplateResponse(
            request, "index.html",
            {"area": area, "areas": list(AREAS.values()), "version": version},
        )

    @app.get("/api/listings")
    def listings(
        area: str | None = None,
        neighbourhood: str | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        min_rooms: int | None = 2,
        min_surface: int | None = None,
        furnished: str | None = None,
        sources: str | None = None,
        posted_within_days: int | None = None,
        show: str = "visible",
        user_status: str | None = None,
    ):
        if show != "visible" and show not in HIDDEN_KINDS:
            raise HTTPException(422, f"show must be 'visible' or one of {HIDDEN_KINDS}")
        if area and area not in AREAS:
            raise HTTPException(422, f"area must be one of {tuple(AREAS)}")
        if user_status and user_status not in MY_LIST:
            raise HTTPException(422, f"user_status must be one of {tuple(MY_LIST)}")
        srcs = tuple(s for s in (sources or ",".join(SOURCES)).split(",") if s)
        if any(s not in SOURCES for s in srcs):
            raise HTTPException(422, f"sources must be among {SOURCES}")
        hoods = [h.strip() for h in (neighbourhood or "").split(",") if h.strip()] or [None]
        now = datetime.now()
        rows: dict[int, ListingRow] = {}
        counts = {k: 0 for k in HIDDEN_KINDS}
        with db() as conn:
            everything = storage.all_rows(conn)
            my_counts = {k: sum(r.user_status == k for r in everything) for k in ("favourite", "contacted")}
            if user_status:
                # "My list" shows everything the user marked — in every area, whatever the sidebar
                # filters or the classifier say (a favourite must never vanish because it became
                # stale, a studio, or because another area is selected)
                wanted = MY_LIST[user_status]
                mine = [r for r in everything if r.user_status in wanted]
                mine.sort(key=lambda r: (r.posted_at or r.first_seen, r.id), reverse=True)
                hidden = storage.query(conn, ListingFilter(area=area or None, min_rooms=None), now)[1]
                return {"listings": [listing_json(r, now) for r in mine], "hidden_counts": hidden,
                        "my_counts": my_counts}
            for hood in hoods:  # neighbourhoods are disjoint, so per-hood counts add up
                f = ListingFilter(
                    area=area or None, neighbourhood=hood, min_price=min_price, max_price=max_price,
                    min_rooms=min_rooms or None, min_surface=min_surface, furnished=_bool(furnished),
                    sources=srcs, posted_within_days=posted_within_days, show=show,
                )
                found, c = storage.query(conn, f, now)
                if f.min_rooms is not None:
                    # storage keeps rows with unknown rooms; drop those whose title implies too few
                    # (a studio is 0 bedrooms). Hidden counts are left as storage computed them.
                    found = [r for r in found if r.effective_rooms is not None
                             or (h := rooms_hint(r)) is None or h >= f.min_rooms]
                rows.update((r.id, r) for r in found)
                for k, v in c.items():
                    counts[k] += v
        ordered = sorted(rows.values(), key=lambda r: (r.posted_at or r.first_seen, r.id), reverse=True)
        if _bool(furnished) is not None:
            # same order as storage.query: confirmed matches first, then "furnishing not stated"
            ordered.sort(key=lambda r: r.furnished is None)
        return {"listings": [listing_json(r, now) for r in ordered], "hidden_counts": counts, "my_counts": my_counts}

    @app.get("/api/areas")
    def areas():
        return [{"slug": a.slug, "label": a.label, "city": a.city, "scope": a.scope} for a in AREAS.values()]

    @app.get("/api/neighbourhoods")
    def neighbourhoods(area: str | None = None):
        with db() as conn:
            return storage.neighbourhoods(conn, area)

    @app.post("/api/listings/{listing_id}/override")
    def override(listing_id: int, body: OverrideBody):
        if body.category is not None and body.category not in CATEGORIES:
            raise HTTPException(422, f"category must be one of {CATEGORIES} or null")
        with db() as conn:
            if storage.get_row(conn, listing_id) is None:
                raise HTTPException(404, "listing not found")
            storage.set_override(conn, listing_id, body.category)  # type: ignore[arg-type]
            return listing_json(storage.get_row(conn, listing_id), datetime.now())

    def _row_or_404(conn, listing_id: int) -> ListingRow:
        row = storage.get_row(conn, listing_id)
        if row is None:
            raise HTTPException(404, "listing not found")
        return row

    @app.post("/api/listings/{listing_id}/status")
    def set_status(listing_id: int, body: StatusBody):
        if body.status is not None and body.status not in USER_STATUSES:
            raise HTTPException(422, f"status must be one of {USER_STATUSES} or null")
        with db() as conn:
            _row_or_404(conn, listing_id)
            storage.set_user_status(conn, listing_id, body.status)
            return listing_json(storage.get_row(conn, listing_id), datetime.now())

    @app.post("/api/listings/{listing_id}/note")
    def set_note(listing_id: int, body: NoteBody):
        if body.note is not None and len(body.note.strip()) > NOTE_MAX:
            raise HTTPException(422, f"note is limited to {NOTE_MAX} characters")
        with db() as conn:
            _row_or_404(conn, listing_id)
            storage.set_note(conn, listing_id, body.note)
            return listing_json(storage.get_row(conn, listing_id), datetime.now())

    @app.get("/api/listings/{listing_id}/history")
    def history(listing_id: int):
        with db() as conn:
            _row_or_404(conn, listing_id)
            return [{"price": p, "seen_at": t.isoformat()} for p, t in storage.price_history(conn, listing_id)]

    @app.post("/api/scrape", status_code=202)
    def scrape(body: ScrapeBody, background: BackgroundTasks):
        srcs = body.sources or list(SOURCES)
        if any(s not in SOURCES for s in srcs):
            raise HTTPException(422, f"sources must be among {SOURCES}")
        if scrape_trigger is not None:
            background.add_task(scrape_trigger, srcs)
        return {"started": srcs}

    @app.get("/api/status")
    def status():
        with db() as conn:
            runs = storage.last_runs(conn)
        fb = [r for r in runs if r["source"] == "facebook"]
        latest_fb = max(fb, key=lambda r: r["finished_at"]) if fb else None
        return {"runs": runs, "facebook_login_required": bool(latest_fb and latest_fb["status"] == "login_required")}

    return app
