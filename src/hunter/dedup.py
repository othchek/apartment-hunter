"""Duplicate detection across and within sources."""
from __future__ import annotations

import re
from collections import Counter
from urllib.parse import urlsplit

from .classify import normalize
from .models import ListingRow

PRICE_TOLERANCE = 0.02
PHOTO_PRICE_TOLERANCE = 0.10  # same photo but a very different price = a different flat (or a stock image)
TITLE_JACCARD_MIN = 0.6
# A photo basename only identifies a picture when it looks like a unique file name/hash,
# not a generic segment like "600" or "image.jpg".
MIN_PHOTO_KEY_LEN = 12


def _tokens(title: str) -> set[str]:
    return {t for t in re.split(r"\W+", normalize(title)) if len(t) > 1 or t.isdigit()}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _photo_key(url: str) -> str | None:
    name = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    return name if len(name) >= MIN_PHOTO_KEY_LEN else None


def _same_size(a: ListingRow, b: ListingRow) -> bool:
    if a.surface_m2 is not None and b.surface_m2 is not None:
        return a.surface_m2 == b.surface_m2
    if a.effective_rooms is not None and b.effective_rooms is not None:
        return a.effective_rooms == b.effective_rooms
    return False


def _close_price(a: int | None, b: int | None) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= PRICE_TOLERANCE * max(a, b)


def _is_dup(a: ListingRow, b: ListingRow, toks: dict[int, set[str]], keys: dict[int, str | None]) -> bool:
    if a.effective_category != b.effective_category:
        return False
    # Within one source neighbourhood names share a vocabulary, so a mismatch means two flats.
    # Across sources they don't (Avito "Sala Al Jadida" vs a Facebook "Secteur 9"), so skip the check.
    if (a.source == b.source and a.neighbourhood and b.neighbourhood
            and normalize(a.neighbourhood) != normalize(b.neighbourhood)):
        return False
    if keys[a.id] and keys[a.id] == keys[b.id]:
        if a.price_mad is None or b.price_mad is None:
            return True
        return abs(a.price_mad - b.price_mad) <= PHOTO_PRICE_TOLERANCE * max(a.price_mad, b.price_mad)
    return (
        _close_price(a.price_mad, b.price_mad)
        and _same_size(a, b)
        and _jaccard(toks[a.id], toks[b.id]) >= TITLE_JACCARD_MIN
    )


def find_duplicates(rows: list[ListingRow]) -> dict[int, int]:
    """Map each duplicate row id → id of its group's original: the earliest-seen live row (roots are absent)."""
    parent = {r.id: r.id for r in rows}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    toks = {r.id: _tokens(r.title) for r in rows}
    keys = {r.id: (_photo_key(r.photos[0]) if r.photos else None) for r in rows}
    # a first photo shared by 3+ listings is a placeholder / agency logo, not evidence
    freq = Counter(k for k in keys.values() if k)
    keys = {i: (k if k and freq[k] <= 2 else None) for i, k in keys.items()}
    for i, a in enumerate(rows):
        for b in rows[i + 1 :]:
            if _is_dup(a, b, toks, keys):
                parent[find(a.id)] = find(b.id)

    groups: dict[int, list[ListingRow]] = {}
    for r in rows:
        groups.setdefault(find(r.id), []).append(r)
    out: dict[int, int] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        # prefer a live row as the original, so a re-post never hides behind a stale ad
        root = min(members, key=lambda r: (r.stale, r.first_seen, r.id))
        out.update({r.id: root.id for r in members if r.id != root.id})
    return out
