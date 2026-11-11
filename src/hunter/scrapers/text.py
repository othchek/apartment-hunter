"""Pull structured hints (surface, rooms, furnished, neighbourhood) out of free text.

Used where a source has no structured field (Facebook; Avito surface on search pages).
Handles French, English, Arabic script and Darija in Latin script.
"""
from __future__ import annotations

import re
import unicodedata

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _norm(text: str) -> str:
    text = text.translate(_ARABIC_DIGITS)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower())


_SURFACE = re.compile(r"(\d{2,4})\s*(?:m²|m2|metres? carres?|mètres? carrés?|sqm)", re.I)
_BEDROOMS = re.compile(
    r"(?<!\d)([1-9])\s*(?:chambres?\b|ch\b|bedrooms?\b|beds?\b|غرف|غرفة|bit\b|byout\b|biyout\b|byot\b)"
)
_PIECES = re.compile(r"(?<!\d)([1-9])\s*pieces?\b")
_UNFURNISHED = re.compile(
    r"non[\s-]*meubl|sans meubl|\bvide\b|غير مفروش|بدون اثاث|unfurnished|ghir m[ae]?frou|bla (?:l)?ftat|bdoun l?atat"
)
_FURNISHED = re.compile(r"meubl|مفروش|furnished|m[ae]?frou?ch")

# canonical name (Avito's spelling, so filters merge across sources) -> patterns on normalized text
NEIGHBOURHOODS: dict[str, re.Pattern] = {
    "Sala El Jadida": re.compile(r"sal[ae]\s*(?:al|el|e|l)?\s*jadida|سلا الجديدة"),
}


def extract_surface(text: str | None) -> int | None:
    if not text:
        return None
    for m in _SURFACE.finditer(_norm(text)):
        v = int(m.group(1))
        if 15 <= v <= 1000:
            return v
    return None


def extract_bedrooms(text: str | None) -> int | None:
    if not text:
        return None
    m = _BEDROOMS.search(_norm(text))
    return int(m.group(1)) if m else None


def extract_pieces(text: str | None) -> int | None:
    if not text:
        return None
    m = _PIECES.search(_norm(text))
    return int(m.group(1)) if m else None


def extract_furnished(text: str | None) -> bool | None:
    if not text:
        return None
    t = _norm(text)
    if _UNFURNISHED.search(t):
        return False
    if _FURNISHED.search(t):
        return True
    return None


def extract_neighbourhood(text: str | None) -> str | None:
    if not text:
        return None
    t = _norm(text)
    for name, pat in NEIGHBOURHOODS.items():
        if pat.search(t):
            return name
    return None
