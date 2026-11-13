"""Scrub sellers' personal data from saved Avito pages before they become fixtures.

Avito pages carry the seller's name, account/store id, logo, website, address and
profile link, both in `__NEXT_DATA__` (search-card `seller`, detail `seller`,
`userProfile`) and in the rendered HTML ("(23) annonces de <name>", profile links).
Law 09-08: none of that is committed. Listing data the parsers read (listId, title,
description, params, flat photos, listTime, location) is left untouched.

Usage: python -I make_fixtures.py RAW.html OUT.html   (OUT may equal RAW)
Tests import `scrub` and `seller_leaks` from this file.
"""
from __future__ import annotations

import json
import re
import sys

FAKE_NAME = "Vendeur"
FAKE_ID = "1"
PLACEHOLDER_PHONE = "06" + "0" * 8

# keys whose (dict) value describes a person or a shop
SELLER_KEYS = {"seller", "userProfile", "owner", "user", "store", "shop"}
ID_KEYS = {"id", "uuid", "accountId", "storeId", "userId", "sellerId", "ownerId"}
# identifying extras: set to None
DROP_KEYS = {
    "img", "logo", "avatar", "image", "website", "address", "profileUrl", "slug",
    "email", "description", "registrationDay", "regTime", "lastActivityAt",
}

_NEXT_DATA = re.compile(r'(<script id="__NEXT_DATA__"[^>]*>)(.*?)(</script>)', re.S)
_PHONE = re.compile(r"(?<!\d)(?:\+212|00212|0)[\s.-]?[5-7](?:[\s.-]?\d){8}(?!\d)")
_PROFILE_LINK = re.compile(r"/fr/profil/[^\"'?#<>\s]+")
_STORE_LINK = re.compile(r"boutique\?id=\d+")
# flat snake_case fields in tracking blobs, often escaped JSON inside a string: \"seller_id\":9434893
_FLAT_FIELD = re.compile(
    r'(\\?"(?:seller|user|account|store|owner|profile)_(id|name|email)\\?"\s*:\s*)'
    r'(\\?"(?:[^"\\]|\\[^"])*\\?"|\d+)'
)
_ANNONCES_DE = re.compile(r"annonces de ([^<\"]+)")
# Avito UI strings that follow "annonces de" and are not a person
_UI_ANNONCES_DE = ("particuliers", "la boutique", "cette boutique", "{{")


def _fake_flat(m: re.Match) -> str:
    prefix, kind, value = m.groups()
    if not value.strip('\\"').strip() or value.strip('\\"') in (FAKE_ID, FAKE_NAME):
        return m.group(0)
    q = '\\"' if value.startswith("\\") else '"'
    if kind == "id":
        return prefix + (FAKE_ID if value.isdigit() else f"{q}{FAKE_ID}{q}")
    return prefix + f"{q}{FAKE_NAME if kind == 'name' else ''}{q}"


def _scrub_seller(d: dict, names: set[str]) -> dict:
    out = dict(d)
    if isinstance(out.get("name"), str) and out["name"].strip():
        names.add(out["name"])
        out["name"] = FAKE_NAME
    for k in ID_KEYS & out.keys():
        if out[k] is not None:
            out[k] = FAKE_ID
    for k in DROP_KEYS & out.keys():
        if out[k] is not None:
            out[k] = None
    if isinstance(out.get("phone"), dict) and out["phone"].get("number"):
        out["phone"] = {**out["phone"], "number": PLACEHOLDER_PHONE}
    return out


def _walk(o, names: set[str]):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if k in SELLER_KEYS and isinstance(v, dict):
                v = _scrub_seller(v, names)
            out[k] = _walk(v, names)
        return out
    if isinstance(o, list):
        return [_walk(v, names) for v in o]
    return o


def scrub(html: str) -> str:
    m = _NEXT_DATA.search(html)
    names: set[str] = set()
    if m:
        raw = m.group(2)
        data = _walk(json.loads(raw), names)
        sep = (", ", ": ") if '": ' in raw[:2000] else (",", ":")
        body = json.dumps(data, ensure_ascii=False, separators=sep).replace("</", "<\\/")
        html = html[: m.start(2)] + body + html[m.end(2):]
    # the same people in the rendered HTML (and in ad text that signs with the seller's name)
    for n in sorted({n for x in names for n in (x, x.strip())}, key=len, reverse=True):
        if len(n) >= 2 and n != FAKE_NAME:
            html = re.sub(rf"(?<!\w){re.escape(n)}(?!\w)", FAKE_NAME, html)
    html = _FLAT_FIELD.sub(_fake_flat, html)
    html = _PROFILE_LINK.sub("/fr/profil/vendeur-1", html)
    html = _STORE_LINK.sub("boutique?id=1", html)
    return _PHONE.sub(PLACEHOLDER_PHONE, html)


def seller_leaks(html: str) -> list[str]:
    """Personal seller data still present (empty list = clean)."""
    leaks: list[str] = []

    def check(d: dict, path: str):
        name = d.get("name")
        if isinstance(name, str) and name.strip() not in ("", FAKE_NAME):
            leaks.append(f"{path}.name={name!r}")
        for k in ID_KEYS & d.keys():
            if d[k] not in (None, FAKE_ID):
                leaks.append(f"{path}.{k}={d[k]!r}")
        for k in DROP_KEYS & d.keys():
            if d[k] not in (None, ""):
                leaks.append(f"{path}.{k}={str(d[k])[:40]!r}")
        phone = d.get("phone")
        if isinstance(phone, dict) and phone.get("number") not in (None, PLACEHOLDER_PHONE):
            leaks.append(f"{path}.phone")

    def walk(o, path: str):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in SELLER_KEYS and isinstance(v, dict):
                    check(v, f"{path}.{k}")
                walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")

    m = _NEXT_DATA.search(html)
    if m:
        walk(json.loads(m.group(2)), "")
    leaks += [f"tracking {m.group(0)[:60]}" for m in _FLAT_FIELD.finditer(html) if _fake_flat(m) != m.group(0)]
    leaks += [f"link {x}" for x in _PROFILE_LINK.findall(html) if x != "/fr/profil/vendeur-1"]
    leaks += [f"link {x}" for x in _STORE_LINK.findall(html) if x != "boutique?id=1"]
    leaks += [f"annonces de {x!r}" for x in _ANNONCES_DE.findall(html) if x.strip() != FAKE_NAME and not x.startswith(_UI_ANNONCES_DE)]
    return leaks


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    with open(src, encoding="utf-8") as f:
        out = scrub(f.read())
    left = seller_leaks(out)
    if left:
        sys.exit(f"still leaking: {left[:5]}")
    with open(dst, "w", encoding="utf-8") as f:
        f.write(out)
