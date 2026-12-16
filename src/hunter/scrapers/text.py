from __future__ import annotations

import re
import unicodedata
from typing import Callable, NamedTuple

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
_SINGULAR_ETAGE = r"etage\b(?!s)"
_NOT_R_PLUS_N = r"(?<![\d+])"
_NOT_BUILDING_HEIGHT = r"(?<!de )(?<!sur )"
_ORDINAL_SUFFIX = r"\s*(?:er|ere|eme|em|e|°)?"
_DUPLEX_UPPER_LEVEL = rf"(?:\s*(?:et|/|-|&)\s*\d{{1,2}}{_ORDINAL_SUFFIX})?"
_MAX_FLOOR = 60


class _FloorPattern(NamedTuple):
    regex: re.Pattern
    floor: Callable[[re.Match], int]


def _ground_floor(m: re.Match) -> int:
    return 0


def _number(m: re.Match) -> int:
    return int(m.group(1))


def _number_or_word(words: dict[str, int]) -> Callable[[re.Match], int]:
    return lambda m: int(m.group(1)) if m.group(1).isdigit() else words[m.group(1)]


_FLOOR_PATTERNS: list[_FloorPattern] = [
    _FloorPattern(re.compile(r"\brez[\s-]*de[\s-]*chaussee\b|\brdc\b|\bground floor\b|طابق ارضي|الطابق الارضي|\btab[ie]?9 l?ardi\b"), _ground_floor),
    _FloorPattern(re.compile(rf"{_NOT_R_PLUS_N}{_NOT_BUILDING_HEIGHT}(\d{{1,2}}){_ORDINAL_SUFFIX}{_DUPLEX_UPPER_LEVEL}\s*{_SINGULAR_ETAGE}"), _number),
    _FloorPattern(re.compile(rf"\b({'|'.join(_ORDINALS_FR)})\s+{_SINGULAR_ETAGE}"), _number_or_word(_ORDINALS_FR)),
    _FloorPattern(re.compile(r"\betage\s*:?\s*(\d{1,2})\b(?!\s*(?:chambres?|ch\b|pieces?|m2|m²|salons?))"), _number),
    _FloorPattern(re.compile(r"\b(\d{1,2})(?:st|nd|rd|th) floor\b"), _number),
    _FloorPattern(re.compile(r"\b(first|second|third|fourth|fifth) floor\b"),
                  _number_or_word({"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5})),
    _FloorPattern(re.compile(r"(?:ال)?طابق\s*(\d{1,2})(?!\d)"), _number),
    _FloorPattern(re.compile(rf"(?:ال)?طابق\s*({'|'.join(_ORDINALS_AR)})"), _number_or_word(_ORDINALS_AR)),
    _FloorPattern(re.compile(rf"\b(?:tab[ie]?9|tabaq)\s*(\d{{1,2}}|{'|'.join(_ORDINALS_DARIJA)})\b"), _number_or_word(_ORDINALS_DARIJA)),
]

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
    if not text:
        return None
    t = _norm(text)
    first: tuple[int, int] | None = None
    for p in _FLOOR_PATTERNS:
        m = p.regex.search(t)
        if not m or (first and m.start() >= first[0]):
            continue
        floor = p.floor(m)
        if floor <= _MAX_FLOOR:
            first = (m.start(), floor)
    return first[1] if first else None
