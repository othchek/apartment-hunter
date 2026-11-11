"""Facebook Marketplace scraper (uses the user's own logged-in browser profile).

Never automates the login itself: `login_interactive` only opens a visible
browser and waits for the user.
"""
from __future__ import annotations

import time
from pathlib import Path

LOGIN_URL = "https://www.facebook.com/login"


def is_logged_in_cookies(cookies: list[dict]) -> bool:
    """Facebook sets `c_user` (the account id) once a session is logged in."""
    return any(c.get("name") == "c_user" and c.get("value") for c in cookies)


_NOT_DONE_URL_PARTS = ("/login", "/checkpoint", "two_step_verification", "two_factor", "/recover")


def login_complete(cookies: list[dict], url: str) -> bool:
    """Logged-in cookie present AND not still on a login / 2FA / checkpoint page."""
    return is_logged_in_cookies(cookies) and not any(p in url for p in _NOT_DONE_URL_PARTS)


def login_interactive(profile_dir: Path, timeout_s: float = 600) -> None:
    """Open a headed persistent Chromium on facebook.com/login.

    Returns when the user closes the window, or a few seconds after the
    logged-in cookie appears, or after `timeout_s`.
    """
    from playwright.sync_api import sync_playwright

    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(str(profile_dir), headless=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(LOGIN_URL)
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                if not ctx.pages:
                    print("Browser closed.")
                    return
                if login_complete(ctx.cookies("https://www.facebook.com"), ctx.pages[-1].url):
                    print("Logged in to Facebook — session saved in the profile. Closing in 5 s.")
                    time.sleep(5)
                    return
                time.sleep(2)
            print("Timed out waiting for login.")
        finally:
            try:
                ctx.close()
            except Exception:
                pass
