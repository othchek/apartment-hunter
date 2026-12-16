# Apartment Hunter

Apartment Hunter scrapes Avito.ma and Facebook Marketplace for long-term apartment rentals in Sala Al Jadida, Kénitra, Rabat and Témara. It hides listings that are not monthly apartment rentals in the area and shows the rest on a local page.

- Spec: `docs/superpowers/specs/2026-11-11-apartment-hunter-design.md`
- Plan: `docs/superpowers/plans/2026-11-11-apartment-hunter.md`. Find your track there: S is scrapers, B is brains.

## Commands

- `uv sync` installs the dependencies.
- `uv run pytest -q` runs the tests. They must pass, and they must never use the network.
- `uv run hunter ...` runs the CLI.

## Rules for workers

- **Do not edit `src/hunter/models.py` or `src/hunter/storage.py`.** The supervisor owns them because every track depends on them. If you need a change, stop and say what and why in your reply.
- TDD: write the failing test, run it and watch it fail, implement, watch it pass, commit. Make small commits on your track branch.
- **All datetimes are naive local time**: `datetime.now()`, no tzinfo. Convert source timestamps before you build a `RawListing`.
- Storage has two helpers the plan doesn't list. `storage.neighbourhoods(conn, area)` returns an area's neighbourhoods. `ListingRow.classified` is False when the row is new or its content changed since the last classification, and the pipeline re-classifies those rows.
- Upsert never overwrites a known field with None. You can upsert search-page results after detail-page results.
- Keep Facebook traffic low: at most 30 detail pages per run, 2 to 6 seconds between requests, a Facebook scrape at most every 12 hours. The plan's Global Constraints section has the full list. Never automate the Facebook login.
- Put fixtures under `tests/fixtures/<source>/`. Don't commit anything from `data/` or `browser-profile/`.
