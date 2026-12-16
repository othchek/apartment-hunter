from __future__ import annotations

import re
from collections import Counter
from urllib.parse import urlsplit

from .classify import normalize
from .models import ListingRow

PRICE_TOLERANCE = 0.02
PHOTO_PRICE_TOLERANCE = 0.10
DESC_JACCARD_MIN = 0.7
MIN_DESC_TOKENS = 15
TITLE_JACCARD_MIN = 0.8
SURFACE_TOLERANCE_M2 = 3
MIN_PHOTO_KEY_LEN = 12
PLACEHOLDER_PHOTO = re.compile(r"^(?:ad_pl_|no[-_]?image|placeholder|default)", re.I)  # Avito "ad_pl_cat_1010_rent.jpg"
SHORT_DESC_TOKENS = 5
SHORT_DESC_JACCARD_MIN = 0.5


def _tokens(text: str | None) -> set[str]:
    return {t for t in re.split(r"\W+", normalize(text or "")) if len(t) > 1 or t.isdigit()}


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _photo_key(url: str) -> str | None:
    name = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
    if len(name) < MIN_PHOTO_KEY_LEN or PLACEHOLDER_PHOTO.match(name):
        return None
    return name


def _close(a: int | None, b: int | None, tol: float) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= tol * max(a, b)


class _Keys:
    def __init__(self, rows: list[ListingRow]):
        self.title = {r.id: _tokens(r.title) for r in rows}
        self.desc = {r.id: _tokens(r.description) for r in rows}
        photo = {r.id: (_photo_key(r.photos[0]) if r.photos else None) for r in rows}
        freq = Counter(k for k in photo.values() if k)
        self.photo = {i: (k if k and freq[k] <= 2 else None) for i, k in photo.items()}

    def usable_desc(self, id: int) -> bool:
        return len(self.desc[id]) >= MIN_DESC_TOKENS


def _is_dup(a: ListingRow, b: ListingRow, k: _Keys) -> bool:
    if a.effective_category != b.effective_category:
        return False
    if (a.source == b.source and a.neighbourhood and b.neighbourhood
            and normalize(a.neighbourhood) != normalize(b.neighbourhood)):
        return False
    if a.effective_rooms is not None and b.effective_rooms is not None and a.effective_rooms != b.effective_rooms:
        return False
    if k.photo[a.id] and k.photo[a.id] == k.photo[b.id]:
        if a.price_mad is None or b.price_mad is None:
            return True
        return _close(a.price_mad, b.price_mad, PHOTO_PRICE_TOLERANCE)
    if not _close(a.price_mad, b.price_mad, PRICE_TOLERANCE):
        return False
    da, db = k.usable_desc(a.id), k.usable_desc(b.id)
    if da and db:
        return (a.effective_rooms is not None and a.effective_rooms == b.effective_rooms
                and _jaccard(k.desc[a.id], k.desc[b.id]) >= DESC_JACCARD_MIN)
    if da or db:
        return False
    ta, tb = k.desc[a.id], k.desc[b.id]
    if len(ta) >= SHORT_DESC_TOKENS and len(tb) >= SHORT_DESC_TOKENS and _jaccard(ta, tb) < SHORT_DESC_JACCARD_MIN:
        return False
    return (
        _jaccard(k.title[a.id], k.title[b.id]) >= TITLE_JACCARD_MIN
        and a.surface_m2 is not None and b.surface_m2 is not None
        and abs(a.surface_m2 - b.surface_m2) <= SURFACE_TOLERANCE_M2
    )


def find_duplicates(rows: list[ListingRow]) -> dict[int, int]:
    k = _Keys(rows)
    originals: list[ListingRow] = []
    out: dict[int, int] = {}
    for r in sorted(rows, key=lambda r: (r.stale, r.first_seen, r.id)):
        match = next((o for o in originals if _is_dup(r, o, k)), None)
        if match is None:
            originals.append(r)
        else:
            out[r.id] = match.id
    return out
