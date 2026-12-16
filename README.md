# Apartment Hunter

Apartment Hunter collects long-term apartment rentals from Avito.ma and Facebook Marketplace in four
areas: Sala Al Jadida (Salé), Kénitra, Rabat and Témara. It hides sales, daily and holiday rentals,
rooms and colocation, houses and villas, listings from other areas, unrealistic prices, duplicates and
listings that disappeared. The rest appear on one local page at <http://127.0.0.1:8765>. The sidebar
counts the hidden listings by category, so you can open a category and move a misclassified listing
back.

![The listings page](docs/screenshot-demo.png)

Everything runs on your own machine. There is no server, no account to create and no API key.

## Quick start

Run these steps in order on a fresh clone. Each step has a section below.

1. Install `git` and `uv`. The background service also needs Linux with systemd.
2. `git clone ...` and `cd apartment-hunter`
3. `uv sync`
4. `uv run playwright install --with-deps chromium`
5. `uv run pytest -q`
6. `uv run hunter login-facebook`, then log in with your own Facebook account. This step is optional.
7. `uv run hunter scrape`
8. `uv run hunter serve`, then open <http://127.0.0.1:8765>
9. Optional: edit the two paths in `deploy/apartment-hunter.service`, then install the background
   service.

## 1. Prerequisites

| Need | Why | How to get it |
|---|---|---|
| Linux (tested on Arch) or macOS | The app runs anywhere Python and Chromium run | n/a |
| systemd (Linux only) | Only for the background service in step 9 | Present on most Linux distributions |
| git | To clone the repo | Your package manager |
| uv | Installs Python 3.12+ and every dependency | `curl -LsSf https://astral.sh/uv/install.sh \| sh`, then open a new terminal |
| A Facebook account | Facebook Marketplace shows listings only to logged-in users | Your own account, see step 6 |
| A screen for step 6 | The Facebook login opens a browser window once | A normal desktop session |

You don't need to install Python: `uv` downloads Python 3.12 or newer.

## 2. Clone

```bash
git clone https://github.com/<account>/apartment-hunter.git
cd apartment-hunter
```

Run every command below from this folder.

## 3. Install the dependencies

```bash
uv sync
```

This creates `.venv/` with Python and the libraries: Playwright, FastAPI, httpx and the rest.

## 4. Install the browser

```bash
uv run playwright install --with-deps chromium
```

This downloads the Chromium that reads Facebook. `--with-deps` also installs the system libraries
Chromium needs, and may ask for your `sudo` password on Debian and Ubuntu. Some distributions, Arch
for example, don't support `--with-deps`. On those, run `uv run playwright install chromium`.

## 5. Run the tests

```bash
uv run pytest -q
```

All tests must pass. They never use the network, so they run offline.

## 6. Log in to Facebook

The repo contains no Facebook login. Each person uses their own account:

```bash
uv run hunter login-facebook
```

1. A browser window opens on facebook.com.
2. Log in, including any 2-step verification.
3. The window closes 5 seconds after Facebook accepts the login.

What happens to your login:

- The app saves the browser session in `browser-profile/`. It never stores your password.
- Git ignores `browser-profile/`. Never commit or share it: anyone with that folder is logged in as
  you.
- After the login, Facebook is read in a hidden browser. Each run reads one search page per area and
  at most 30 listing pages in total. Facebook runs at most every 12 hours.
- When Facebook logs you out, after a few days or weeks, the page shows a yellow banner. Run
  `uv run hunter login-facebook` again.

You can skip this step. Avito still works, and the app skips Facebook.

> Scraping Facebook breaks Facebook's terms of use. The app keeps the traffic low, but you use your
> own account at your own risk.

## 7. First scrape

```bash
uv run hunter scrape                        # every source, every area
uv run hunter scrape --source avito         # Avito only
uv run hunter scrape --area kenitra         # one area: sala-al-jadida, kenitra, rabat or temara
```

The first full scrape takes a few minutes. The listings go into `data/hunter.db`. The app creates
that file, and git ignores it.

## 8. Open the page

```bash
uv run hunter serve
```

Open <http://127.0.0.1:8765>. While `serve` runs, it scrapes Avito every 3 hours and Facebook every
12 hours. Stop it with `Ctrl+C`.

- `uv run hunter serve --port 9000` uses another port.
- `uv run hunter serve --no-schedule` serves the page without scheduled scrapes.
- `uv run hunter status` prints the last scrape per source and whether the service is running.

The page listens on 127.0.0.1, so only your own computer can open it.

On the page:

- Pick the area at the top of the sidebar.
- The New badge marks listings found in the last 24 hours. A reposted old ad gets no New badge.
- The star adds a listing to Favourites. The Contacted button records that you contacted the owner.
  My list in the sidebar shows both, for every area.
- The ⋯ menu on a card moves a misclassified listing to another category.
- Refresh now starts a scrape without waiting for the schedule.

## 9. Optional: run it in the background (Linux, systemd)

Without the service, scrapes run only while `uv run hunter serve` is open in a terminal. The service
runs the page and the scheduled scrapes whenever you are logged in to your desktop.

First edit `deploy/apartment-hunter.service`. It contains the original author's paths. Change these
two lines:

```ini
WorkingDirectory=/home/<you>/path/to/apartment-hunter
ExecStart=/home/<you>/.local/bin/uv run hunter serve --port 8765
```

- `WorkingDirectory` is the folder you cloned into. `pwd` prints it.
- `ExecStart` needs the full path to `uv`. `which uv` prints it.

Then install it:

```bash
deploy/install.sh       # installs, enables at login and starts the service; safe to run again
deploy/uninstall.sh     # stops and removes the service; keeps your data and Facebook login
```

| When you | Does scraping continue? |
|---|---|
| Close the browser or the terminal | Yes |
| Lock the screen | Yes |
| Log out | No, until your next login. `loginctl enable-linger` keeps it running. |
| Put the PC to sleep or turn it off | No, it resumes when the PC is back on |

Service commands:

- Logs: `journalctl --user -u apartment-hunter -f`
- Status: `systemctl --user status apartment-hunter`
- Restart: `systemctl --user restart apartment-hunter`

After `git pull`, restart the service so it runs the new code.

## Troubleshooting

| Problem | Fix |
|---|---|
| `uv: command not found` | Install uv (step 1) and open a new terminal |
| `Executable doesn't exist ... chromium` | Run step 4 |
| Chromium reports missing libraries | Run `uv run playwright install-deps chromium` on Debian or Ubuntu, or install them with your package manager |
| No Facebook listings, or a yellow banner on the page | Run `uv run hunter login-facebook` again (step 6) |
| The page doesn't open | Check that `uv run hunter serve` or the service is running: `systemctl --user status apartment-hunter` |
| The service fails to start | Fix the paths in `deploy/apartment-hunter.service` (step 9), then read `journalctl --user -u apartment-hunter -n 50` |
| `address already in use` on port 8765 | The service is already running. Stop it, or pass `--port` |
| You want to start from zero | Stop the app, then delete `data/` for the listings, `browser-profile/` for the Facebook login, or both |

## Files git ignores

| Folder | Contents |
|---|---|
| `data/` | The listings database, `hunter.db` |
| `browser-profile/` | Your Facebook session. Keep it private. |
| `.venv/` | Python and the libraries. `uv sync` rebuilds it. |

## Development

```bash
uv run pytest -q
```

- Code is in `src/hunter/`. Scrapers are in `scrapers/`, classification rules in `classify.py`, and
  the web page in `web/`.
- Areas, with their search URLs and aliases, are in `src/hunter/config.py`.
- `uv run hunter avito-anchors` prints the newest Avito listId per day from your database. Copy rows from
  it into `_ID_ANCHORS` in `scrapers/avito.py` when Avito posting dates start to drift.
- The design spec is in `docs/superpowers/specs/` and the plan in `docs/superpowers/plans/`.
