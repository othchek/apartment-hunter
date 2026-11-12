# Apartment Hunter

Collects long-term apartment rentals in **Sala Al Jadida** (Salé) and **Kénitra** from Avito.ma and
Facebook Marketplace, hides the noise (sales, daily/holiday rentals, rooms/colocation, houses and
villas, other areas, unrealistic prices, duplicates, listings that disappeared) and shows the rest on
one local page at <http://127.0.0.1:8765>. Hidden listings are counted in the sidebar and stay one
click away, so misclassifications can be spotted and moved back.

![The listings page](docs/screenshot-demo.png)

Everything runs on your own machine: no server, no account to create, no API key.

---

## Quick start (checklist)

Follow these steps in order on a fresh clone. Details for each step are below.

1. [ ] Install the prerequisites: `git`, `uv` (and Linux with systemd if you want the background service)
2. [ ] `git clone ...` and `cd apartment-hunter`
3. [ ] `uv sync`
4. [ ] `uv run playwright install --with-deps chromium`
5. [ ] `uv run pytest -q` (all tests must pass)
6. [ ] `uv run hunter login-facebook` and log in with **your own** Facebook account (optional but recommended)
7. [ ] `uv run hunter scrape` (first scrape)
8. [ ] `uv run hunter serve` and open <http://127.0.0.1:8765>
9. [ ] Optional: install the background service (edit the two paths in `deploy/apartment-hunter.service` first)

---

## 1. Prerequisites

| Need | Why | How to get it |
|---|---|---|
| **Linux** (tested on Arch) or macOS | The app itself runs anywhere Python and Chromium run | n/a |
| **systemd** (Linux only) | Only for the optional background service (step 9) | Present on almost every Linux distribution |
| **git** | To clone the repo | Your package manager |
| **uv** | Installs Python 3.12+ and every dependency for you | `curl -LsSf https://astral.sh/uv/install.sh \| sh` (then open a new terminal) |
| **A Facebook account** | Facebook Marketplace only shows listings to logged-in users | Your own account; see step 6 |
| **A screen** for step 6 | The Facebook login opens a real browser window once | Normal desktop session |

You do **not** need to install Python yourself: `uv` downloads the right version (3.12 or newer).

## 2. Clone

```bash
git clone https://github.com/<account>/apartment-hunter.git
cd apartment-hunter
```

Run every command below **from this folder**.

## 3. Install the dependencies

```bash
uv sync
```

This creates `.venv/` with Python and all the libraries (Playwright, FastAPI, httpx, …).

## 4. Install the browser

```bash
uv run playwright install --with-deps chromium
```

Downloads the Chromium used to read Facebook. `--with-deps` also installs the system libraries it
needs (it may ask for your `sudo` password on Debian/Ubuntu). If your distribution is not supported
by `--with-deps` (Arch, for example), drop the flag: `uv run playwright install chromium`.

## 5. Check that everything works

```bash
uv run pytest -q
```

All tests must pass. They never touch the network, so they work offline.

## 6. Log in to Facebook (once, by hand)

The repo contains **no Facebook login**. Each person uses their own account:

```bash
uv run hunter login-facebook
```

1. A browser window opens on facebook.com.
2. Log in yourself, including any 2-step verification.
3. The window closes on its own once you are logged in.

What happens to your login:

- Only the **browser session** is saved, in the `browser-profile/` folder. Your password is never stored.
- `browser-profile/` is git-ignored: it never leaves your machine. **Never commit it or share it**:
  anyone with that folder is logged in as you.
- Afterwards Facebook is read invisibly (headless) and gently: one search page plus at most 30
  listing pages per area per run, at most every 12 hours.
- If Facebook logs you out (after a few days or weeks), the page shows a yellow banner. Run the same
  command again.

**Skipping this step is fine**: Avito still works, and Facebook is simply skipped.

> Scraping Facebook goes against Facebook's terms of use. The traffic is kept low, but you use your
> own account at your own risk.

## 7. First scrape

```bash
uv run hunter scrape                        # every source, every area
uv run hunter scrape --source avito         # Avito only
uv run hunter scrape --area kenitra         # one area (kenitra or sala-al-jadida)
```

The first full scrape takes a few minutes. Listings are saved in `data/hunter.db` (created
automatically, git-ignored).

## 8. Open the page

```bash
uv run hunter serve
```

Then open <http://127.0.0.1:8765>. While it runs, it also scrapes on its own: **Avito every 3 hours,
Facebook every 12 hours**. Stop it with `Ctrl+C`.

- `uv run hunter serve --port 9000`: use another port
- `uv run hunter serve --no-schedule`: page only, no automatic scrapes
- `uv run hunter status`: last scrape per source, and whether the service is running

The page is only reachable from your own computer (127.0.0.1).

On the page:

- Switch between **Sala Al Jadida** and **Kénitra** at the top of the sidebar.
- **NEW** marks listings found in the last 24 hours.
- Use the **star** button to add a listing to your *Favourites*, and mark the ones you have
  *Contacted*. Both appear under **My list**, across both areas.
- The **⋯** menu moves a listing to another category if it was misclassified.

## 9. Optional: run it in the background (Linux, systemd)

Without this, scraping only happens while `uv run hunter serve` is open in a terminal. The service
keeps the page and the scheduled scrapes running whenever you are logged in, with no terminal.

**First, edit `deploy/apartment-hunter.service`**. It contains the original author's paths. Change
these two lines to your own:

```ini
WorkingDirectory=/home/<you>/path/to/apartment-hunter
ExecStart=/home/<you>/.local/bin/uv run hunter serve --port 8765
```

- `WorkingDirectory`: the folder you cloned into (`pwd` prints it).
- `ExecStart`: the full path to `uv` (`which uv` prints it).

Then:

```bash
deploy/install.sh       # installs, enables at login, starts now (safe to run again)
deploy/uninstall.sh     # stops and removes it (your data and Facebook login are kept)
```

| You… | Does scraping continue? |
|---|---|
| Close the browser or the terminal | Yes |
| Lock the screen | Yes |
| Log out | No, until your next login (unless you run `loginctl enable-linger` once) |
| Put the PC to sleep or turn it off | No, it picks up when the PC is back on |

Useful commands:

- Logs: `journalctl --user -u apartment-hunter -f`
- Status: `systemctl --user status apartment-hunter`
- Restart: `systemctl --user restart apartment-hunter`
- **After `git pull`**: restart the service so it runs the new code.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `uv: command not found` | Install uv (step 1) and open a new terminal |
| `Executable doesn't exist ... chromium` | Run step 4 |
| Chromium complains about missing libraries | `uv run playwright install-deps chromium` (Debian/Ubuntu) or install them with your package manager |
| No Facebook listings / yellow banner on the page | Run `uv run hunter login-facebook` again (step 6) |
| The page doesn't open | Is `uv run hunter serve` running, or the service (`systemctl --user status apartment-hunter`)? |
| The service fails to start | The paths in `deploy/apartment-hunter.service` are wrong (step 9); check `journalctl --user -u apartment-hunter -n 50` |
| `address already in use` on port 8765 | The service is already running, or use `--port` |
| Want to start from zero | Stop the app, then delete `data/` (listings) and/or `browser-profile/` (Facebook login) |

## What is never committed

| Folder | Contains |
|---|---|
| `data/` | The listings database (`hunter.db`) |
| `browser-profile/` | Your Facebook session: **keep it private** |
| `.venv/` | Python and libraries (rebuilt by `uv sync`) |

## Development

```bash
uv run pytest -q              # tests (never touch the network)
```

- Code: `src/hunter/` (scrapers in `scrapers/`, rules in `classify.py`, web page in `web/`)
- Areas (search URLs, district names): `src/hunter/config.py`
- Design: `docs/superpowers/specs/`. Plan: `docs/superpowers/plans/`.
