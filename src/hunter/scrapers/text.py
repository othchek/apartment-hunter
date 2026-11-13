"""Pull structured hints (surface, rooms, furnished, floor, neighbourhood) out of free text.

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

# Floor ("étage"), matched on _norm()ed text (accents gone, so "أرضي" -> "ارضي", "2ᵉ" -> "2e").
# Only phrases that name the flat's own storey: "immeuble de 5 étages", "R+4", "duplex 2 étages"
# describe the building and must not match, hence the singular-only "etage(?!s)" and the
# "de/sur N étage" exclusion.
_ORDINALS_FR = {
    "premier": 1, "premiere": 1, "deuxieme": 2, "second": 2, "seconde": 2, "troisieme": 3,
    "quatrieme": 4, "cinquieme": 5, "sixieme": 6, "septieme": 7, "huitieme": 8, "neuvieme": 9,
    "dixieme": 10,
}
_ORDINALS_AR = {
    "الاول": 1, "الثاني": 2, "الثالث": 3, "الرابع": 4, "الخامس": 5,
    "السادس": 6, "السابع": 7, "الثامن": 8, "التاسع": 9, "العاشر": 10,
}
_ORDINALS_DARIJA = {"lowl": 1, "lewel": 1, "loul": 1, "lwl": 1, "tani": 2, "tania": 2, "talt": 3, "talet": 3,
                    "rab3": 4, "rabe3": 4, "lkhams": 5, "khames": 5}
_ETAGE = r"etage\b(?!s)"
_FLOOR_PATTERNS: list[tuple[re.Pattern, object]] = [
    (re.compile(r"\brez[\s-]*de[\s-]*chaussee\b|\brdc\b|\bground floor\b|طابق ارضي|الطابق الارضي|\btab[ie]?9 l?ardi\b"), 0),
    # "2e et 3e étage" (a duplex) -> the lower level, as Avito's own form records it
    (re.compile(rf"(?<![\d+])(?<!de )(?<!sur )(\d{{1,2}})\s*(?:er|ere|eme|em|e|°)?"
                rf"(?:\s*(?:et|/|-|&)\s*\d{{1,2}}\s*(?:er|ere|eme|em|e|°)?)?\s*{_ETAGE}"), int),
    (re.compile(rf"\b({'|'.join(_ORDINALS_FR)})\s+{_ETAGE}"), _ORDINALS_FR),
    (re.compile(r"\betage\s*:?\s*(\d{1,2})\b(?!\s*(?:chambres?|ch\b|pieces?|m2|m²|salons?))"), int),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th) floor\b"), int),
    (re.compile(r"\b(first|second|third|fourth|fifth) floor\b"),
     {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}),
    (re.compile(r"(?:ال)?طابق\s*(\d{1,2})(?!\d)"), int),
    (re.compile(rf"(?:ال)?طابق\s*({'|'.join(_ORDINALS_AR)})"), _ORDINALS_AR),
    (re.compile(rf"\b(?:tab[ie]?9|tabaq)\s*(\d{{1,2}}|{'|'.join(_ORDINALS_DARIJA)})\b"), _ORDINALS_DARIJA),
]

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


def extract_floor(text: str | None) -> int | None:
    """Storey of the flat (0 = ground floor) when the text states it; None when unsure."""
    if not text:
        return None
    t = _norm(text)
    best: tuple[int, int] | None = None  # (position, floor): the first mention wins
    for pat, conv in _FLOOR_PATTERNS:
        m = pat.search(t)
        if not m or (best and m.start() >= best[0]):
            continue
        if conv == 0:
            v = 0
        else:
            g = m.group(1)
            v = int(g) if g.isdigit() else conv[g]
        if v <= 60:
            best = (m.start(), v)
    return best[1] if best else None
