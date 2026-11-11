# Apartment Hunter

Scrapes Avito.ma + Facebook Marketplace for long-term apartment rentals (Sala Al Jadida first), hides junk, shows the rest on a local page.

- Spec: `docs/superpowers/specs/2026-11-11-apartment-hunter-design.md`
- Plan: `docs/superpowers/plans/2026-11-11-apartment-hunter.md` — find YOUR track (S = scrapers, B = brains).

## Commands

- `uv sync` — install deps
- `uv run pytest -q` — tests (must stay green; never hit the network in tests)
- `uv run hunter ...` — CLI (once Task S3 exists)

## Rules for workers

- **Do not edit `src/hunter/models.py` or `src/hunter/storage.py`.** They are the shared contract, owned by the supervisor. If you need a change, stop and say exactly what and why in your reply.
- TDD: write the failing test, run it and watch it fail, implement, watch it pass, commit. Small commits on your track branch.
- **All datetimes are naive local time** (`datetime.now()`, no tzinfo). Convert source timestamps before building a `RawListing`.
- Extra storage helpers available beyond the plan: `storage.neighbourhoods(conn, area)`; `ListingRow.classified` (False when the row is new or its content changed since last classification — the pipeline re-classifies those).
- Upsert never overwrites a known field with None, so search-page results can be upserted after detail-page results safely.
- Keep Facebook traffic low (see Global Constraints in the plan). Never automate the Facebook login itself.
- Fixtures go under `tests/fixtures/<source>/`. Don't commit anything from `data/` or `browser-profile/`.
