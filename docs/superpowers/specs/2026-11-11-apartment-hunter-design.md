# Apartment Hunter — Design

Date: 2026-11-11

## Intent

The user is looking for a **long-term monthly rental** apartment. Searching Avito.ma and Facebook Marketplace by hand is painful mainly because of **noise**:

- apartments **for sale** posted/marketed as rentals,
- **short-term / daily / holiday rentals** ("par nuit", "/jour", "location vacances") mixed in with monthly rentals.

The tool's value is **cleaning that noise out** — collecting listings is only the means. Success = the user opens one page and sees only genuine monthly rentals in their area and price range, newest first, with nothing important silently lost.

## Goals

1. Scrape apartment rental listings from **Avito.ma** and **Facebook Marketplace**.
2. Start with **Sala Al Jadida** (Salé, Rabat-Salé region). City is a parameter so others can be added later (Rabat, Salé, Casablanca…).
3. Classify every listing: `rental_monthly` | `sale` | `short_term` | `unknown`, plus duplicate detection across/within sources.
4. A local web page (layout **A**, chosen by the user): photo-card grid + filter sidebar.
5. Filters: city, neighbourhood, monthly price range (MAD), rooms (min), surface m² (min), furnished (yes/no/either), source (Avito / Marketplace), posted-within.
6. Hidden categories: sale, short-term, room/colocation, house/villa, duplicate, stale. Junk is **hidden but not deleted**: sidebar shows counts ("Hidden: 38 for sale · 21 daily · 9 duplicates"), clicking shows them, so misclassifications can be spotted.
7. "NEW" badge for listings first seen since the user's last visit (or within last 24h — builder's call).
8. A refresh button triggers a scrape; optional scheduled scrape (every few hours) while the server runs.

## Non-goals

- No notifications/phone alerts (user wants to open a page).
- No contacting sellers, no auto-messaging.
- No hosting/deployment — runs locally on the user's Linux laptop.
- No other sites (Mubawab, Sarouty…) in v1, but the source layer should make adding one easy.

## Anti-goals (would make it a failure even if it "works")

- Showing sales or daily rentals in the main grid as if they were monthly rentals.
- **Silently dropping** real monthly rentals because the classifier was overconfident — that's why hidden items stay viewable and `unknown` is shown in the main grid (with a subtle badge) rather than hidden.
- Getting the user's Facebook account restricted through aggressive scraping.

## Constraints

- **Facebook:** user agreed to use **their own Facebook account** via a persistent browser profile on this machine. First run opens a visible browser so they log in manually; the profile (`browser-profile/`, git-ignored) is reused afterwards. Never store the password. Scrape politely: low volume, human-ish delays, cap pages per run, no parallel FB sessions. If FB shows a checkpoint/login wall, stop and surface it in the UI rather than retry.
- **Avito:** public, no login. Respect reasonable delays; prefer any JSON embedded in the page (e.g. `__NEXT_DATA__`) over brittle HTML selectors if available.
- Listings are mostly French, sometimes Arabic/Darija (Latin or Arabic script) and English. Classification must handle all three.
- Prices in MAD; sale prices are typically ≥ ~200 000 MAD, monthly rents typically 1 500–20 000 MAD, daily rents typically 150–1 500 MAD. Price is a strong signal combined with keywords.
- Local only, personal use. Data in `data/` (git-ignored).

## How (decided by Claude — user can override)

- **Language:** Python 3 (3.14 available), managed with `uv`.
- **Scraping:** Playwright (Chromium) for Facebook (persistent context, headed on first login). Avito via `httpx` if the data is in server HTML/JSON; fall back to Playwright otherwise.
- **Storage:** SQLite. One `listings` table keyed by `(source, source_id)` storing raw fields, parsed fields (price, rooms, m², furnished, neighbourhood, photos, url, posted_at, first_seen, last_seen) and classification (`category`, `reasons`, `duplicate_of`).
- **Classifier:** rule-based and explainable (keyword lists FR/AR/Darija/EN + price bands + "per night/day/month" detection). Every decision stores human-readable `reasons` that the UI shows on hover. Designed so an LLM classifier could be swapped in later, not in v1.
- **Dedup:** normalized title + price + surface/rooms + perceptual image hash where cheap; mark later copies `duplicate_of` the earliest.
- **Web:** FastAPI backend + a single server-rendered/HTMX or small vanilla-JS page — layout A: left filter sidebar, right responsive photo-card grid. Card: photo, price/month, rooms, m², neighbourhood, source, age, NEW badge; click opens original listing in a new tab.
- **CLI:** `uv run hunter scrape --city sala-al-jadida [--source avito|facebook]`, `uv run hunter serve`, `uv run hunter login-facebook`.
- **Tests:** pytest. Classifier and parsers tested against saved HTML/JSON fixtures (no live network in tests).

## Team setup

Built by two Claude worker sessions in **herdr** panes, supervised by the main session:

- **Worker 1 — "scrapers":** Avito + Facebook scrapers, parsers, fixtures, storage layer.
- **Worker 2 — "brains+ui":** classifier, dedup, FastAPI app and the layout-A page.
- **Supervisor:** owns the plan, the shared data model/interfaces (defined first so workers don't collide), reviews, integration, end-to-end verification.

## What counts as a wanted listing (user's answer)

- **Apartments only**, **2 rooms minimum**.
- **Not wanted:** colocation / single room ("chambre", "colocation", "coloc"), houses, villas.
- Classifier categories therefore: `rental_monthly` (wanted) | `sale` | `short_term` | `room_or_shared` | `house_villa` | `unknown`. Studios / 1-room flats are kept as `rental_monthly` but excluded by the default "rooms ≥ 2" filter (so they're one click away if wanted). Listings with unknown room count are shown with a "rooms ?" badge rather than hidden.
- Note: in Morocco "2 pièces" can mean 1 bedroom + living room. The builder should parse both "pièces" and "chambres" and store both when available; the rooms filter uses **chambres (bedrooms) when known, else pièces − 1**. Default filter: ≥ 2 rooms by that measure — *Claude's call, flag to user at review*.

## Facebook traffic level (Claude's default — user didn't object, may override)

Cautious middle ground: search results + open **at most ~30 listing detail pages per run**, randomized human-ish delays, prioritising listings not seen before; Facebook scraped at most twice a day.

## Calls made by Claude (from the builder check — user may override)

- **Location model:** `city` + `neighbourhood` are separate fields. Sala Al Jadida is likely a district of Salé on Avito; the builder maps it to whatever Avito/FB actually use, and the search config is a list of `(source, query/url)` per "area" so Rabat/Salé are just more entries.
- **User corrections:** each card has a small "wrong category?" control. Corrections go in a separate `override_category` field that re-scrapes and re-classification never touch.
- **Disappeared listings:** a listing not seen for 3 consecutive scrapes of its source is marked `stale`; stale listings are hidden from the main grid (counted in the sidebar like other hidden items).
- **Scheduled scrapes:** Avito every 3h; Facebook at most every 12h. Facebook runs headless after the first manual (headed) login; any login wall/checkpoint aborts the FB run and shows a banner in the UI.

## Left to the builder

- Exact Avito URL scheme/category for Sala Al Jadida rentals and how neighbourhoods are represented.
- Facebook Marketplace search URL and radius for Sala Al Jadida.
- Exact keyword lists and price thresholds (start from the constraints above, tune on real data).
- Visual styling of the page (clean, modern; works in dark mode).
