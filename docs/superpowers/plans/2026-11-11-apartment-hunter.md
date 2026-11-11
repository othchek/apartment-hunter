# Apartment Hunter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement your track task-by-task, with superpowers:test-driven-development for every task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local tool that scrapes Avito.ma and Facebook Marketplace for long-term apartment rentals in Sala Al Jadida, hides junk (sales, short-term, colocation, houses/villas, duplicates, stale), and shows the rest in a photo-grid page with filters.

**Architecture:** Python package `hunter` (src layout). Scrapers produce `RawListing`s → storage upserts into SQLite → classifier + dedup annotate rows → FastAPI serves a single-page UI (layout A) and a JSON API. A pipeline module glues scrape→store→classify→dedup and is used by both the CLI and the in-server scheduler.

**Tech Stack:** Python ≥3.12 via `uv`, Playwright (Chromium), httpx, selectolax (HTML parsing), SQLite (stdlib `sqlite3`), FastAPI + uvicorn, Jinja2, vanilla JS, pytest.

**Spec:** `docs/superpowers/specs/2026-11-11-apartment-hunter-design.md`

## Execution model

- **Supervisor** (main session) does Task 0 on `main`, then creates two git worktrees and starts one Claude worker in each, in herdr panes:
  - `../apartment-hunter-scrapers` on branch `track/scrapers` → worker **scrapers** → Tasks S1–S3.
  - `../apartment-hunter-brains` on branch `track/brains` → worker **brains** → Tasks B1–B4.
- Workers must not edit `src/hunter/models.py` or `src/hunter/storage.py`. If an interface change is needed, stop and tell the supervisor (write it in your final message).
- Supervisor reviews each track, merges into `main`, then does Task I (integration + live end-to-end).

## Global Constraints

- Area v1: `sala-al-jadida` only; areas are config entries, not code branches.
- Categories (exact strings): `rental_monthly`, `sale`, `short_term`, `room_or_shared`, `house_villa`, `unknown`.
- Effective rooms = `bedrooms` if known, else `rooms_pieces - 1` if known, else `None`. Default UI filter: effective rooms ≥ 2. Listings with unknown rooms are shown with a "rooms ?" badge, not hidden.
- Price bands (MAD, starting values): sale ≥ 200 000; monthly rent 1 500–20 000; daily rent 150–1 500.
- Facebook: persistent profile dir `browser-profile/` (git-ignored); never store password; ≤ 30 detail pages per run, randomized 2–6 s delays, unseen listings first; login wall/checkpoint → abort run with status `login_required`, never retry in loop. Scheduled FB scrape at most every 12 h; Avito every 3 h.
- Stale: not seen in the last 3 successful runs of its source+area.
- `override_category` is never written by scrape/classify code.
- Data lives in `data/hunter.db` (git-ignored). Tests never touch the network.
- Text handling: French, Arabic script, Darija in Latin script, English; match case-insensitively and accent-insensitively.

## Review Focus

1. **Arabic/Darija listings** (e.g. "شقة للكراء", "kra", "lil kra") — must classify as rental, not `unknown`. Test in B1.
2. **Price written in the text, not the price field** ("5000dh/mois", "350 dh la nuit", "prix: 85 millions" = 850 000 MAD sale). Test in B1 (`millions` = ×10 000 MAD in Moroccan usage).
3. **Ambiguous "location" listings with a sale-sized price** (title says "à louer" but price 950 000) → `sale`. Test in B1.
4. **Facebook login wall mid-run** — partial results kept, status `login_required`, UI banner. Test in S2 + B3.
5. **Re-scrape after user override** — override survives upsert + reclassify. Test in Task 0 + I.

---

### Task 0 (Supervisor): Scaffold, shared models, storage

**Files:**
- Create: `pyproject.toml`, `src/hunter/__init__.py`, `src/hunter/models.py`, `src/hunter/storage.py`, `src/hunter/config.py`, `tests/test_storage.py`, `tests/conftest.py`, `CLAUDE.md`

**Interfaces (Produces — every other task consumes these):**

```python
# models.py
Source = Literal["avito", "facebook"]
Category = Literal["rental_monthly","sale","short_term","room_or_shared","house_villa","unknown"]
CATEGORIES: tuple[str, ...]
HIDDEN_KINDS = ("sale","short_term","room_or_shared","house_villa","duplicate","stale")

@dataclass
class RawListing:
    source: Source; source_id: str; area: str; url: str; title: str
    description: str | None = None
    price_mad: int | None = None
    price_period: Literal["month","day","week","total"] | None = None   # as stated by source
    city: str | None = None; neighbourhood: str | None = None
    rooms_pieces: int | None = None; bedrooms: int | None = None
    surface_m2: int | None = None; furnished: bool | None = None
    property_type: str | None = None          # raw source category text
    photos: list[str] = field(default_factory=list)
    posted_at: datetime | None = None

@dataclass
class Classification: category: Category; reasons: list[str]

@dataclass
class ScrapeResult:
    listings: list[RawListing]
    status: Literal["ok","login_required","error"]
    error: str | None = None

@dataclass
class ListingRow(RawListing):  # what the UI/API reads
    id: int = 0; category: Category = "unknown"; reasons: list[str] = ...
    override_category: Category | None = None; duplicate_of: int | None = None
    stale: bool = False; first_seen: datetime = ...; last_seen: datetime = ...
    @property effective_category -> Category      # override or category
    @property effective_rooms -> int | None
    @property hidden_kind -> str | None           # first of: category∈hidden, "duplicate", "stale"

@dataclass
class ListingFilter:
    area: str | None = None; neighbourhood: str | None = None
    min_price: int | None = None; max_price: int | None = None
    min_rooms: int | None = 2; min_surface: int | None = None
    furnished: bool | None = None; sources: tuple[Source, ...] = ("avito","facebook")
    posted_within_days: int | None = None
    show: str = "visible"     # "visible" or one of HIDDEN_KINDS

# storage.py
def connect(path: str | Path) -> sqlite3.Connection        # creates schema
def upsert_listings(conn, listings: list[RawListing], now: datetime) -> list[int]   # ids of NEW rows
def all_rows(conn, source: Source | None = None) -> list[ListingRow]
def get_row(conn, id: int) -> ListingRow | None
def set_classification(conn, id: int, c: Classification) -> None
def set_duplicate_of(conn, id: int, other: int | None) -> None
def set_override(conn, id: int, category: Category | None) -> None
def record_run(conn, source: Source, area: str, status: str, seen_ids: set[str], now: datetime, error: str | None = None) -> None
    # on status=="ok": recompute `stale` for source+area (not seen in last 3 ok runs)
def last_runs(conn) -> list[dict]          # latest run per source: source, area, status, error, finished_at, count
def query(conn, f: ListingFilter) -> tuple[list[ListingRow], dict[str, int]]
    # rows matching f (newest first_seen first) + counts per HIDDEN_KINDS under the same filters

# config.py
@dataclass
class Area: slug: str; label: str; city: str; avito_url: str; facebook_url: str
AREAS: dict[str, Area]            # "sala-al-jadida" — URLs filled in by S1/S2
DB_PATH = Path("data/hunter.db"); PROFILE_DIR = Path("browser-profile")
```

- [ ] **Step 1:** `uv init --package` style `pyproject.toml` (name `hunter`, script `hunter = "hunter.cli:main"`), deps: playwright, httpx, selectolax, fastapi, uvicorn, jinja2; dev: pytest. `uv sync`.
- [ ] **Step 2: Failing tests** in `tests/test_storage.py`:
  - `test_upsert_returns_only_new_ids` — upsert 2 listings → 2 ids; upsert same 2 (one with changed price) → `[]`, price updated, `first_seen` unchanged, `last_seen` updated.
  - `test_override_survives_upsert_and_reclassify` — set_override(id,"sale"); upsert again; set_classification(id, rental) → `effective_category == "sale"`.
  - `test_stale_after_three_missed_ok_runs` — listing seen in run 1, absent in runs 2,3,4 (ok) → stale; an `error` run does not count.
  - `test_query_filters_and_hidden_counts` — fixtures: rental 2ch 5000, sale, short_term, duplicate, 1-bedroom rental → visible == [rental 2ch]; counts `{"sale":1,"short_term":1,"duplicate":1,...}`; `min_rooms=None` also returns the 1-bedroom; unknown-rooms rental is visible.
  - `test_effective_rooms` — bedrooms=2 → 2; pieces=3 → 2; neither → None.
- [ ] **Step 3:** Run `uv run pytest -q` → FAIL. Implement. Run → PASS.
- [ ] **Step 4:** Write `CLAUDE.md` (run commands, the "don't edit models/storage" rule, TDD rule). Commit `feat: scaffold, shared models and storage`.

---

### Track S — worker "scrapers"

### Task S1: Avito scraper

**Files:** Create `src/hunter/scrapers/__init__.py`, `src/hunter/scrapers/avito.py`, `tests/fixtures/avito/` (saved real pages), `tests/test_avito.py`. Modify `src/hunter/config.py` (`avito_url` for sala-al-jadida only).

**Interfaces:** Consumes `RawListing`, `ScrapeResult`, `Area`. Produces:
- `parse_search_page(html: str, area: str) -> tuple[list[RawListing], str | None]` (listings, next page URL)
- `parse_detail_page(html: str, base: RawListing) -> RawListing`
- `class AvitoScraper: source = "avito"; def __init__(self, client: httpx.Client | None = None, max_pages: int = 5, delay: tuple[float,float] = (1.5, 4.0)); def scrape(self, area: Area) -> ScrapeResult`

- [ ] **Step 1: Recon (no code yet).** Find the Avito.ma rentals-apartments URL for Sala Al Jadida (it's likely a Salé sector). Fetch one search page and two detail pages with httpx (desktop UA), save to `tests/fixtures/avito/`. Check for `__NEXT_DATA__`/embedded JSON — prefer it over CSS selectors. If httpx gets blocked, use Playwright to save the HTML instead and note it.
- [ ] **Step 2: Failing tests:** `test_parse_search_page_extracts_listings` (count > 0; every item has source_id, url, title; at least one has price_mad and photos; next-page URL detected), `test_parse_detail_page_fills_rooms_surface_description`, `test_scrape_uses_client_and_stops_at_max_pages` (httpx `MockTransport` serving fixtures).
- [ ] **Step 3:** Implement. Detail pages fetched only for listings whose description is missing. Network errors → `ScrapeResult(status="error", listings=<partial>)`.
- [ ] **Step 4:** `uv run pytest tests/test_avito.py -q` → PASS. Commit.

### Task S2: Facebook Marketplace scraper

**Files:** Create `src/hunter/scrapers/facebook.py`, `tests/fixtures/facebook/`, `tests/test_facebook.py`. Modify `config.py` (`facebook_url`).

**Interfaces:** Produces:
- `parse_search_html(html: str, area: str) -> list[RawListing]`
- `parse_detail_html(html: str, base: RawListing) -> RawListing`
- `is_login_wall(html: str, url: str) -> bool`
- `def login_interactive(profile_dir: Path) -> None` — headed persistent Chromium on facebook.com/login; returns when the user closes the window or a logged-in marker appears.
- `class FacebookScraper: source = "facebook"; def __init__(self, profile_dir: Path, max_details: int = 30, headless: bool = True, known_ids: set[str] = frozenset()); def scrape(self, area: Area) -> ScrapeResult`

- [ ] **Step 1: Recon.** FB markup can't be fetched without login: the supervisor will ask the user to run `uv run hunter login-facebook` (implement that CLI stub first, see S3) and then save one search page + 2 detail pages + one logged-out page as fixtures. Until then, build parsers against Marketplace's known structure (listing links `/marketplace/item/<id>/`) and keep parsing logic tolerant. Marketplace URL shape: `https://www.facebook.com/marketplace/<city-slug-or-id>/propertyrentals?minPrice=..&maxPrice=..&exact=false` — confirm the city slug for Salé during recon.
- [ ] **Step 2: Failing tests:** `test_parse_search_extracts_item_ids_titles_prices`, `test_detail_adds_description`, `test_login_wall_detected` (on logged-out fixture and on URL containing `/login` or `checkpoint`), `test_scrape_respects_max_details_and_prefers_unknown_ids` (inject a fake page-fetcher callable; the scraper class should accept `fetch: Callable[[str], str] | None` for tests), `test_login_wall_midrun_returns_partial_and_login_required`.
- [ ] **Step 3:** Implement with Playwright persistent context, scroll search page 3–5 times with random delays, random 2–6 s between detail pages.
- [ ] **Step 4:** Tests PASS. Commit.

### Task S3: CLI scrape commands

**Files:** Create `src/hunter/cli.py`, `tests/test_cli.py`.

**Interfaces:** Produces `main(argv: list[str] | None = None) -> int` with subcommands `login-facebook`, `scrape --area sala-al-jadida [--source avito|facebook]`, `serve [--port 8765]`. `scrape` calls `hunter.pipeline.run_scrape` (Task I) — until it exists, call storage directly: scrape → `upsert_listings` → `record_run`, and print `"<source>: <n> listings, <k> new, status=<status>"`. `serve` imports `hunter.web.app:create_app` lazily.

- [ ] Test `test_scrape_command_stores_listings` with a fake scraper registry (`SCRAPERS: dict[str, Callable[[], Scraper]]` monkeypatched). Implement. PASS. Commit.

---

### Track B — worker "brains"

### Task B1: Classifier

**Files:** Create `src/hunter/classify.py`, `tests/test_classify.py`.

**Interfaces:** Produces `classify(l: RawListing) -> Classification`, plus helper `normalize(text: str) -> str` (lowercase, strip accents, collapse spaces; keep Arabic letters) and `extract_price_hint(text: str) -> tuple[int, str | None] | None` (amount MAD, period).

Decision order (first match wins), each appending a human-readable reason:
1. `house_villa`: villa, maison, riad, duplex-villa, "فيلا", "دار" as a property word, `property_type` contains maison/villa.
2. `room_or_shared`: colocation, coloc, chambre à louer/"chambre meublée" (single room), "pour étudiant(e)s" + chambre, "غرفة".
3. `short_term`: par nuit / la nuit / /jour / par jour / journalier / location vacances / courte durée / week-end / "لليلة" / "lil lila"; or `price_period in {"day","week"}`; or price 150–1 500 with no "mois" signal.
4. `sale`: à vendre / vente / "للبيع" / "lil bi3" / titre foncier / prix à négocier with price ≥ 200 000; or price_mad ≥ 200 000 regardless of wording; "millions" in text → ×10 000.
5. `rental_monthly`: à louer / location / "للكراء" / "kra" / "lil kra" / par mois / "/mois", or price 1 500–20 000.
6. else `unknown`.

- [ ] **Step 1: Failing tests** (table-driven `@pytest.mark.parametrize`), at least:
  - "Appartement 2 chambres à louer Sala Al Jadida", 4500 → rental_monthly
  - "شقة للكراء بسلا الجديدة", 3500 → rental_monthly
  - "Appart lil kra 3 bit", None → rental_monthly
  - "Appartement à louer", 950000 → sale (reason mentions price)
  - "Appartement à vendre 85 millions", None → sale
  - "Appartement meublé 350 dh la nuit", 350 → short_term
  - "Location vacances appart", None → short_term
  - "Chambre en colocation pour étudiante", 1200 → room_or_shared
  - "Villa à louer Sala Al Jadida", 12000 → house_villa
  - "Appartement", None → unknown
  - every result has ≥ 1 reason.
- [ ] **Step 2:** FAIL → implement → PASS. Commit.

### Task B2: Dedup

**Files:** Create `src/hunter/dedup.py`, `tests/test_dedup.py`.

**Interfaces:** Produces `find_duplicates(rows: list[ListingRow]) -> dict[int, int]` (id → id of earliest-`first_seen` original). Two rows are duplicates if same price (±2%) AND (same surface when both known, or same effective rooms when both known) AND normalized-title token Jaccard ≥ 0.6 — OR identical first photo URL basename. Cross-source allowed. Never maps a row to itself; chains collapse to the root.

- [ ] Tests: `test_same_flat_on_both_sites_marked_duplicate`, `test_different_price_not_duplicate`, `test_chain_collapses_to_earliest`. FAIL → implement → PASS. Commit.

### Task B3: Web API

**Files:** Create `src/hunter/web/__init__.py`, `src/hunter/web/app.py`, `tests/test_web.py`.

**Interfaces:** Consumes `storage.query`, `storage.set_override`, `storage.last_runs`. Produces `create_app(db_path: Path, scrape_trigger: Callable[[list[str]], None] | None = None) -> FastAPI` with:
- `GET /` → HTML page (B4).
- `GET /api/listings` query params mirror `ListingFilter` (`sources` comma-separated, `furnished` true/false/omitted) → `{"listings":[{id,title,url,price_mad,effective_rooms,surface_m2,neighbourhood,source,photos,first_seen,posted_at,is_new,effective_category,reasons,hidden_kind}], "hidden_counts":{...}}`. `is_new` = first_seen within 24 h.
- `GET /api/neighbourhoods?area=` → distinct non-null neighbourhoods.
- `POST /api/listings/{id}/override` body `{"category": <Category>|null}` → 200 / 404 / 422 on bad category.
- `POST /api/scrape` body `{"sources":["avito"]}` → 202, calls `scrape_trigger` (no-op if None).
- `GET /api/status` → `{"runs": last_runs, "facebook_login_required": bool}` (true if latest FB run status is `login_required`).

- [ ] Tests with `TestClient` on a temp DB seeded via storage: filters, hidden counts, `show=sale`, override round-trip + 422, status flag on login_required. FAIL → implement → PASS. Commit.

### Task B4: Page (layout A)

**Files:** Create `src/hunter/web/templates/index.html`, `src/hunter/web/static/app.js`, `src/hunter/web/static/style.css`.

Layout A: left sidebar (area label, neighbourhood multi-select, price min/max MAD per month, rooms min (default 2), surface min, furnished either/yes/no, sources checkboxes, posted-within, "Refresh now" button, hidden counters as clickable links that switch `show=`), right responsive card grid (photo with lazy loading, price "/mois", rooms + m², neighbourhood, source chip, relative age, NEW badge, "rooms ?" badge when unknown, small "wrong category?" menu → override). Reasons shown on hover of a category chip in hidden views. Banner when `facebook_login_required`: "Facebook needs you to log in again: run `uv run hunter login-facebook`". Filters persist in the URL query string. Dark mode via `prefers-color-scheme`. No build step, no framework.

- [ ] `test_index_serves_html_with_sidebar_and_grid` (asserts ids `filters`, `grid`, `hidden-counts`). Then manual check: run `uv run hunter serve` against a seeded DB (`tests/seed_demo.py` script producing ~20 varied fake rows) and screenshot. Commit.

---

### Task I (Supervisor): Pipeline, scheduler, integration

**Files:** Create `src/hunter/pipeline.py`, `tests/test_pipeline.py`. Modify `cli.py` (use pipeline), `web/app.py` (start scheduler in `serve`).

**Interfaces:** `run_scrape(conn, source: Source, area: Area, scraper=None) -> ScrapeResult` = scrape → upsert → `record_run` → classify all rows of that source whose classification is missing or whose row changed → `find_duplicates` over all rows → `set_duplicate_of`. `class Scheduler(intervals={"avito": 3h, "facebook": 12h})` runs in a background thread inside `serve`, never runs two scrapes at once, skips facebook when profile dir missing.

- [ ] Tests: `test_pipeline_classifies_and_dedups_new_rows`, `test_override_survives_full_pipeline`, `test_login_required_run_keeps_partial_results`.
- [ ] Merge `track/scrapers` and `track/brains` into `main`; full `uv run pytest -q` green.
- [ ] Live e2e: `uv run hunter scrape --source avito`, user runs `login-facebook`, `uv run hunter scrape --source facebook`, `uv run hunter serve`; inspect real results; tune keyword lists on real data (spot-check 20 listings per category). Commit.
