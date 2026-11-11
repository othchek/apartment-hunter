# Apartment Hunter

Collects long-term apartment rentals in **Sala Al Jadida** (Salé) from Avito.ma and Facebook
Marketplace, hides the noise (sales, daily/holiday rentals, rooms/colocation, houses, other areas,
duplicates, listings that disappeared) and shows the rest on one local page at
<http://127.0.0.1:8765>. Hidden listings are counted in the sidebar and stay one click away, so
misclassifications can be spotted and corrected.

Runs only on this machine. Data lives in `data/hunter.db`; the Facebook session in `browser-profile/`
(both git-ignored).

## Setup

```bash
uv sync                               # install dependencies
uv run playwright install chromium    # browser used for Facebook
```

### Facebook login (once, by hand)

```bash
uv run hunter login-facebook
```

A browser window opens on facebook.com. Log in yourself (including any 2FA step); the window closes
once you are in. Only the browser session is kept, never your password. Facebook is scraped
headless afterwards, gently (one search page, at most 30 listing pages per run, at most every 12 h).
If Facebook ever asks you to log in again, the page shows a banner — run the same command.

## Use

```bash
uv run hunter serve           # page on http://127.0.0.1:8765 + scheduled scrapes while it runs
uv run hunter scrape          # one scrape now (add --source avito|facebook)
uv run hunter status          # last scrape per source, and whether the service is up
```

## Running in the background

A systemd **user** service keeps the page and the scheduled scrapes (Avito every 3 h, Facebook at
most every 12 h) running whenever you are logged in — no terminal needed.

```bash
deploy/install.sh             # install/refresh, enable at login, start now (safe to re-run)
deploy/uninstall.sh           # stop and remove it (data and Facebook profile are kept)
```

- Logs: `journalctl --user -u apartment-hunter -f`
- Status: `uv run hunter status` or `systemctl --user status apartment-hunter`
- After pulling new code: `systemctl --user restart apartment-hunter` (or re-run `deploy/install.sh`)
- The service runs from `/home/othman/Projects/apartment-hunter` with `uv` from
  `~/.local/bin/uv`; edit `deploy/apartment-hunter.service` if either moves.
- Logging in to Facebook stays manual: the service never opens a visible window.

## Development

```bash
uv run pytest -q              # tests (never touch the network)
```

Design: `docs/superpowers/specs/`. Plan: `docs/superpowers/plans/`.
