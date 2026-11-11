"""Rule-based, explainable listing classifier.

Handles French, English, Arabic script and Darija written in Latin script.
Every decision carries human-readable reasons (shown in the UI).
Decision order (first match wins): house_villa → room_or_shared → short_term
→ sale → rental_monthly → unknown.
"""
from __future__ import annotations

import re
import unicodedata

from .models import Classification, RawListing

SALE_MIN = 200_000
MONTHLY_MIN, MONTHLY_MAX = 1_500, 20_000
DAILY_MIN = 150


# ---------------------------------------------------------------- text utils

_ARABIC_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")


def normalize(text: str) -> str:
    """Lowercase, strip Latin accents and Arabic diacritics/tatweel, unify alef, collapse spaces."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = _ARABIC_DIACRITICS.sub("", t)
    t = unicodedata.normalize("NFC", t)
    t = re.sub("[أإآٱ]", "ا", t)
    t = t.replace("ى", "ي")
    return re.sub(r"\s+", " ", t).strip()


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", " ")


# ------------------------------------------------------------- price hints

_NUM = r"\d{1,3}(?:[ .  ]\d{3})+|\d+"
_CUR = r"(?:dhs?|mad|dirhams?|درهم|دراهم)"
_PERIODS = {
    "month": r"(?:/ ?mois|par mois|le mois|mensuel(?:le)?|/ ?m\b|شهريا|في الشهر|للشهر|f ?chhar|fchher|per month|/ ?month|a month)",
    "day": r"(?:/ ?nuit(?:ee)?|par nuit(?:ee)?|la nuit(?:ee)?|/ ?jour|par jour|la journee|lil ?lila|f ?lila|bel ?youm|لليلة|في الليلة|الليلة|لليوم|per night|/ ?night|a night)",
    "week": r"(?:/ ?semaine|par semaine|la semaine|per week|/ ?week|في الاسبوع|للاسبوع)",
}
_PERIOD_ANY = "|".join(f"(?P<{k}>{v})" for k, v in _PERIODS.items())
_MILLIONS = re.compile(r"(\d+(?:[.,]\d+)?) ?(?:millions?|mlayn|mlyon|mlyoun|مليون|ملايين)")
_AMOUNT_PERIOD = re.compile(rf"(?<![\d])({_NUM}) ?(?:{_CUR})? ?(?:{_PERIOD_ANY})")
_AMOUNT_CUR = re.compile(rf"(?<![\d])({_NUM}) ?{_CUR}(?![a-z])")


def _to_int(s: str) -> int:
    return int(re.sub(r"[ .  ]", "", s))


def extract_price_hint(text: str) -> tuple[int, str | None] | None:
    """Find a price written in free text. Returns (amount MAD, period) or None.

    "N millions" is Moroccan usage for N × 10 000 MAD (millions of centimes) when N ≥ 10;
    "1,2 million (de dirhams)" means real millions.
    """
    t = normalize(text)
    if not t:
        return None
    m = _MILLIONS.search(t)
    if m:
        n = float(m.group(1).replace(",", "."))
        return (round(n * 10_000) if n >= 10 else round(n * 1_000_000)), "total"
    m = _AMOUNT_PERIOD.search(t)
    if m:
        period = next(k for k in _PERIODS if m.group(k))
        return _to_int(m.group(1)), period
    m = _AMOUNT_CUR.search(t)
    if m:
        return _to_int(m.group(1)), None
    return None


# ------------------------------------------------------------ keyword finding

_NEG_BEFORE = re.compile(
    r"\b(?:pas de|pas d'|pas|ni|non|sauf|no|not|jamais|interdit|ماشي|لا|ممنوع)\s*(?:de\s+|d')?(?:location\s+)?(?:a\s+)?$"
)
_NEG_AFTER = re.compile(r"^\s*(?:non|interdit|refuse|exclu|pas accept|not allowed|ممنوع)")


def _find(patterns: list[str], text: str) -> str | None:
    """First non-negated match of any pattern, returned as the matched text."""
    for p in patterns:
        for m in re.finditer(p, text):
            before = text[max(0, m.start() - 20) : m.start()]
            after = text[m.end() : m.end() + 20]
            if _NEG_BEFORE.search(before) or _NEG_AFTER.search(after):
                continue
            return m.group(0).strip()
    return None


APARTMENT = [r"\bappartements?\b", r"\bappart\b", r"\bappt\b", r"\bapartment\b", r"\bflat\b", r"\bstudios?\b",
             r"\bduplex\b", r"شق[ةه]", r"\bchqa\b", r"\bche9a\b", r"\bchka\b", r"\bche?qq?a\b"]

HOUSE = [r"\bvillas?\b", r"\bmaisons?\b", r"(?<!hay )(?<!quartier )\briy?ad\b", r"\bhouse\b", r"فيلا",
         r"منزل", r"(?<![\w])(?:ال)?دار\b(?! ?البيضاء)",
         r"\bdar (?:lil|l|li|lel|lkra|kra|kbira|sghira|mferda|meublee?)\b"]
FLOOR_OF_HOUSE = r"\b(?:etage|niveau|rdc|rez de chaussee|rez-de-chaussee)\b.{0,12}\b(?:villa|maison)\b"

ROOM_ALWAYS = [r"\bcoloc(?:ation|ataires?)?\b", r"\bshared (?:flat|apartment|room)\b",
               r"\bchambres? (?:dans|en) (?:un |une |l')?(?:appartement|appart|colocation)\b",
               r"\bbit f (?:chqa|che9a|chka|appart)", r"غرف[ةه] (?:في|ف) شق[ةه]", r"\broom for rent\b"]
ROOM_WITHOUT_APARTMENT = [r"^(?:une |1 )?chambres?\b", r"\bchambres? (?:a louer|meublee?s?|pour|disponibles?|libres?)\b",
                          r"\bbit (?:lil|l|li|lel)? ?kra\b", r"\bbit l ?talib", r"غرف[ةه]"]

SHORT = [r"\bpar nuit(?:ee)?\b", r"\bla nuit(?:ee)?\b", r"/ ?nuit", r"\bnuitees?\b", r"\bpar jour\b", r"/ ?jour\b",
         r"\bla journee\b", r"\bjournali(?:er|ere)\b", r"\blocations? (?:de )?vacances\b", r"\bvacances\b",
         r"\bcourte duree\b", r"\bweek-?end\b", r"\bsaisonniere?\b", r"\bper night\b", r"\bnightly\b",
         r"\bshort[- ]term\b", r"\bholiday\b", r"\bairbnb\b", r"\blil ?lila\b", r"\bf ?lila\b", r"\bbel ?youm\b",
         r"\bb ?nhar\b", r"لليل[ةه]", r"الليل[ةه]", r"باليوم", r"لليوم", r"يومي", r"عطل[ةه]", r"مصيف"]

SALE = [r"\ba vendre\b", r"\bvente\b", r"\bvendu\b", r"\bfor sale\b", r"للبيع", r"\bبيع\b", r"\blil ?bi3\b",
        r"\bl ?bi3\b", r"\btitre foncier\b", r"\btitree?\b", r"\bprix de vente\b", r"\bcredit\b.{0,20}\bbancaire\b"]

MONTHLY_STRONG = [r"\bpar mois\b", r"/ ?mois\b", r"\ble mois\b", r"\bmensuel(?:le)?\b", r"\blongue duree\b",
                  r"\bper month\b", r"\bmonthly\b", r"شهري", r"في الشهر", r"\bf ?chhar\b"]
RENTAL = [r"\ba louer\b", r"\blocation\b", r"\bloyer\b", r"\bfor rent\b", r"\bto let\b", r"\brent\b",
          r"للكراء", r"كراء", r"للايجار", r"ايجار", r"\blil ?kra\b", r"\bl ?kra\b", r"\blkra\b", r"\bkra\b",
          r"\blil ?kira\b"] + MONTHLY_STRONG


# --------------------------------------------------------------- classifier

def classify(l: RawListing) -> Classification:
    title = normalize(" ".join(filter(None, [l.title, l.property_type])))
    desc = normalize(l.description or "")
    text = f"{title} {desc}".strip()

    hint = extract_price_hint(f"{l.title or ''} {l.description or ''}")
    price, price_src = l.price_mad, "price"
    period = l.price_period
    if hint:
        amount, hint_period = hint
        if price is None or hint_period == "total" and amount >= SALE_MIN and price < SALE_MIN:
            price, price_src = amount, f"text price {_fmt(amount)} MAD"
        if period is None:
            period = hint_period

    has_apartment = _find(APARTMENT, title) is not None

    # 1. house / villa (title + source category only; descriptions often mention nearby villas)
    w = _find(HOUSE, title)
    if w and not has_apartment and not re.search(FLOOR_OF_HOUSE, title):
        return Classification("house_villa", [f'House/villa, not an apartment: title says "{w}"'])

    # 2. single room / colocation
    w = _find(ROOM_ALWAYS, text)
    if w:
        return Classification("room_or_shared", [f'Room or colocation: mentions "{w}"'])
    if not has_apartment:
        w = _find(ROOM_WITHOUT_APARTMENT, title)
        if w:
            return Classification("room_or_shared", [f'Single room, not a whole apartment: title says "{w}"'])

    monthly_word = _find(MONTHLY_STRONG, text) or (period == "month" and "month")

    # 3. short-term / daily
    short_reason = None
    if period in ("day", "week"):
        short_reason = f"Short-term: price is per {period}"
    elif (w := _find(SHORT, text)):
        short_reason = f'Short-term rental: mentions "{w}"'
    elif price is not None and DAILY_MIN <= price < MONTHLY_MIN and not monthly_word:
        short_reason = (f"Short-term: {_fmt(price)} MAD looks like a nightly rate "
                        f"({_fmt(DAILY_MIN)}–{_fmt(MONTHLY_MIN)}) and nothing says per month")
    if short_reason:
        if monthly_word and period not in ("day", "week") and price is not None and MONTHLY_MIN <= price <= MONTHLY_MAX:
            return Classification("rental_monthly", [
                f'Monthly rental: mentions "{monthly_word}" and {_fmt(price)} MAD fits a monthly rent',
                f"Note: also offered short-term ({short_reason.split(': ', 1)[1]})",
            ])
        return Classification("short_term", [short_reason])

    # 4. sale
    if price is not None and price >= SALE_MIN:
        src = "" if price_src == "price" else f" ({price_src.replace('text price', 'written in the text as')})"
        if price_src != "price" and hint and hint[1] == "total":
            m = _MILLIONS.search(text)
            src = f' (text says "{m.group(0)}")' if m else src
        return Classification("sale", [f"Sale: price {_fmt(price)} MAD is sale-sized (≥ {_fmt(SALE_MIN)}){src}"])
    w = _find(SALE, text)
    if w:
        rent_w = _find(RENTAL, text)
        if not (rent_w and price is not None and MONTHLY_MIN <= price <= MONTHLY_MAX):
            return Classification("sale", [f'For sale: mentions "{w}"'])

    # 5. monthly rental
    reasons = []
    w = _find(RENTAL, text)
    if w:
        reasons.append(f'Rental: mentions "{w}"')
    if price is not None and MONTHLY_MIN <= price <= MONTHLY_MAX:
        reasons.append(f"Price {_fmt(price)} MAD fits a monthly rent ({_fmt(MONTHLY_MIN)}–{_fmt(MONTHLY_MAX)})")
    elif period == "month":
        reasons.append("Price is stated per month")
    if reasons:
        if price is not None and not (MONTHLY_MIN <= price <= MONTHLY_MAX) and period != "month":
            # rental wording but a price that is neither monthly nor sale-sized
            if price > MONTHLY_MAX:
                return Classification("unknown", reasons + [f"But {_fmt(price)} MAD is unusual for a monthly rent"])
        return Classification("rental_monthly", reasons)

    # 6. unknown
    if price is not None:
        return Classification("unknown", [f"No rental/sale wording and {_fmt(price)} MAD fits no price band"])
    return Classification("unknown", ["No rental/sale wording and no usable price"])
