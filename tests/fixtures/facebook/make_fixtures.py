"""Build sanitized Facebook fixtures from raw saved pages.

Raw logged-in pages carry the viewer's session tokens, account id and name, so
they are never committed. This keeps only what the parsers read — the
`<script type="application/json">` blobs holding listing data, the item-card
anchors, and the login-state markers — and scrubs personal data:
viewer id/name, seller names/ids, tracking blobs, phone numbers.

Usage: python -I make_fixtures.py RAW.html OUT.html
"""
from __future__ import annotations

import base64
import json
import re
import sys

from selectolax.lexbor import LexborHTMLParser

FAKE_UID = "100000000000000"
PHONE = re.compile(r"(?<!\d)(?:\+212|00212|0)[\s.-]?[5-7](?:[\s.-]?\d){8}(?!\d)")
KEEP_MARKERS = ("marketplace_listing_title", "redacted_description", "marketplace_product_details_page")
DROP_KEYS = {"tracking", "nfx_story_data", "seller_message_thread", "marketplace_settings"}
ACTOR_TYPES = {"User", "Page", "Actor"}
_B64 = re.compile(r"^[A-Za-z0-9+/]{16,}={0,2}$")


def _hides_id(s: str) -> bool:
    """Relay ids like base64("MarketplaceSettings:<account id>") or base64("S:_I<poster id>:...")."""
    if not _B64.match(s) or not re.search(r"[A-Za-z]", s):
        return False
    try:
        d = base64.b64decode(s + "=" * (-len(s) % 4), validate=True).decode("utf-8")
    except Exception:
        return False
    return bool(re.search(r"\d{9,}", d))


def _scrub(o, uid: str, names: list[str]):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if k in DROP_KEYS:
                continue
            if k == "marketplace_listing_seller" and isinstance(v, dict):
                v = {"__typename": v.get("__typename", "User"), "name": "Seller", "id": "1"}
            out[k] = _scrub(v, uid, names)
        if out.get("__typename") in ACTOR_TYPES:
            for k in ("id", "user_id"):
                if k in out:
                    out[k] = "1"
            if "name" in out:
                out["name"] = "Seller"
        return out
    if isinstance(o, list):
        return [_scrub(v, uid, names) for v in o]
    if isinstance(o, str):
        if _hides_id(o):
            return "REDACTED"
        if uid:
            o = o.replace(uid, FAKE_UID)
        for n in names:
            o = o.replace(n, "Viewer")
        return PHONE.sub("0600000000", o)
    return o


def _text_scrub(s: str, uid: str, names: list[str]) -> str:
    if uid:
        s = s.replace(uid, FAKE_UID)
    for n in names:
        s = s.replace(n, "Viewer")
    return PHONE.sub("0600000000", s)


def sanitize(html: str) -> str:
    m = re.search(r'"CurrentUserInitialData",\[\],(\{[^}]*\})', html)
    user = json.loads(m.group(1)) if m else {}
    uid = user.get("USER_ID") or ""
    uid = "" if uid == "0" else uid
    names = sorted({user.get(k) for k in ("NAME", "SHORT_NAME") if user.get(k)}, key=len, reverse=True)

    parts = ["<!DOCTYPE html><html><head><meta charset='utf-8'>"]
    t = re.search(r"<title>(.*?)</title>", html, re.S)
    if t:
        parts.append(f"<title>{_text_scrub(t.group(1), uid, names)}</title>")
    parts.append("</head><body>")
    marker = re.search(r'"USER_ID":"(\d+)"', html)
    if marker:
        v = "0" if marker.group(1) == "0" else FAKE_UID
        parts.append(f'<script type="application/json">{{"CurrentUserInitialData":{{"USER_ID":"{v}"}}}}</script>')
    for blob in re.findall(r'<script type="application/json"[^>]*>(.*?)</script>', html, re.S):
        if any(k in blob for k in KEEP_MARKERS):
            data = _scrub(json.loads(blob), uid, names)
            js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
            parts.append(f'<script type="application/json" data-sjs>{js}</script>')
    tree = LexborHTMLParser(html)
    if 'name="pass"' in html:
        parts.append('<form id="login_form"><input name="email"><input name="pass" type="password"></form>')
    parts.append('<div role="main">')
    seen = set()
    for a in tree.css('a[href*="/marketplace/item/"]'):
        href = a.attributes.get("href") or ""
        mm = re.search(r"/marketplace/item/(\d+)", href)
        if not mm or mm.group(1) in seen:
            continue
        seen.add(mm.group(1))
        parts.append(_text_scrub(a.html or "", uid, names))
    parts.append("</div></body></html>")
    return "\n".join(parts)


if __name__ == "__main__":
    raw, out = sys.argv[1], sys.argv[2]
    open(out, "w").write(sanitize(open(raw).read()))
