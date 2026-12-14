"""Rule-based, explainable listing classifier.

Handles French, English, Arabic script and Darija written in Latin script.
Every decision carries human-readable reasons (shown in the UI).
Decision order (first match wins): house_villa → room_or_shared → short_term
→ sale → rental_monthly → unknown.

Guiding principle (spec anti-goal): never hide a real monthly rental because of an
incidental word in its description. Short-term and sale keywords must be specific
phrases; generic words ("la nuit", "week-end", "vente") are not enough on their own.
"""
from __future__ import annotations

import re
import unicodedata

from . import config
from .models import Classification, RawListing

SALE_MIN = 200_000          # sale-sized price
SALE_LIKELY_MIN = 100_000   # no monthly rent in the area comes close; sale unless stated per month
MONTHLY_MIN, MONTHLY_MAX = 1_500, 20_000
DAILY_MIN = 150
NIGHTLY_MAX = 1_000         # 1 000–1 499 without any period wording is ambiguous → unknown (shown)
PRICE_MATCH = 0.02          # a text amount "is" the listing price when within 2 %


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

_SEP = r"[ .,  ]"
# a number not glued to other digits (rejects slices of phone numbers like "0661 234 567")
_NUM = rf"(?<![\d.,])(?<!\d[ .  ])(?P<num>\d{{1,3}}(?:{_SEP}\d{{3}})+(?!\d)|\d+)(?:[.,]\d{{1,2}}(?!\d))?"
_CUR = r"(?:dhs?|mad|dirhams?|درهم|دراهم)"
_PERIODS = {
    "month": r"(?:/ ?mois|par mois|le mois|mensuel(?:le)?|/ ?m\b|شهريا|في الشهر|للشهر|f ?chhar|fchher|per month|/ ?month|a month)",
    "day": r"(?:/ ?nuit(?:ee?)?|par nuit(?:ee?)?|la nuit(?:ee?)?|/ ?jour|par jour|la journee|lil ?lila|bel ?youm|لليلة|في الليلة|لليوم|per night|/ ?night|a night)",
    "week": r"(?:/ ?semaine|par semaine|la semaine|per week|/ ?week|في الاسبوع|للاسبوع)",
}
_PERIOD_ANY = "|".join(f"(?P<{k}>{v})" for k, v in _PERIODS.items())
_MILLIONS = re.compile(r"(?<![\d.,])(\d+(?:[.,]\d+)?) ?(?:millions?|mlayn|mlyon|mlyoun|مليون|ملايين)")
_AMOUNT = re.compile(rf"{_NUM} ?(?P<cur>{_CUR}(?![a-z]))? ?(?:{_PERIOD_ANY})?")
_TERM_CTX = re.compile(r"(longue duree|long terme|a l'annee|annuel(?:le)?|courte duree|court terme)")
_PRICE_WORD_STRICT = re.compile(r"(?:loyer|prix|price|tamane|taman|الثمن|ثمن|السومه|السومة|الكراء)\s*(?::|=|de|est de)?\s*$")
# deposits, fees and extras quoted next to the rent
_SIDE_COST = re.compile(r"(?:caution|avance|frais|agence|honoraires|charges|syndic|depot|garantie|parking|menage"
                        r"|tsbi9|تسبيق|ضمان|سنديك)\b[^.,;\n]{0,18}$")
_CLAUSE = re.compile(r"[.;\n•]")
_PRICE_WORD = re.compile(r"(?:loyer|prix|price|tamane|taman|الثمن|ثمن|السومه|السومة|kra|a louer|location|rent)\W*$")


def _to_int(s: str) -> int:
    return int(re.sub(_SEP, "", s))


def extract_price_hint(text: str) -> tuple[int, str | None] | None:
    """Find the asking rent written in free text. Returns (amount MAD, period) or None.

    "N millions" is Moroccan usage for N × 10 000 MAD (millions of centimes) when N ≥ 10;
    "1,2 million (de dirhams)" means real millions. Plain amounts need a currency or a period —
    or a price word right before them ("Loyer: 5000"). Ranking, best first: long-term context;
    not a side cost (caution, avance, frais d'agence, charges, ménage 100 dh/jour…); introduced
    by a price word; stated per month; monthly-sized; stated with any period. Ties go to the
    first such amount, or to the largest bare one. Phone-number-like digit runs are ignored.
    """
    t = normalize(text)
    if not t:
        return None
    m = _MILLIONS.search(t)
    if m:
        n = float(m.group(1).replace(",", "."))
        return (round(n * 10_000) if n >= 10 else round(n * 1_000_000)), "total"
    cands: list[tuple[int, str | None, tuple]] = []
    for m in _AMOUNT.finditer(t):
        period = next((k for k in _PERIODS if m.group(k)), None)
        digits = re.sub(_SEP, "", m.group("num"))
        if digits.startswith("0") and len(digits) >= 9:
            continue  # phone number
        amount = int(digits)
        before = t[max(0, m.start() - 30) : m.start()]
        if not (m.group("cur") or period):
            # a bare number counts only right after a price word: "loyer 4000", "Loyer: 5000"
            if not (_PRICE_WORD_STRICT.search(before) and amount >= 100):
                continue
        named = bool(_PRICE_WORD.search(before[-25:]))
        side = bool(_SIDE_COST.search(_CLAUSE.split(before)[-1])) or (period == "day" and amount < DAILY_MIN)
        # "Longue durée : 7 500 DH/mois. Courte durée : 8 500 DH/mois" → the long-term figure
        terms = _TERM_CTX.findall(before)
        term = 0 if not terms else (1 if terms[-1] in ("longue duree", "long terme", "a l'annee", "annuel", "annuelle") else -1)
        monthly_sized = MONTHLY_MIN <= amount <= MONTHLY_MAX and period in (None, "month")
        score = (term, not side, named, period == "month", monthly_sized, period is not None)
        cands.append((amount, period, score))
    if not cands:
        return None
    best_score = max(c[2] for c in cands)
    tied = [c for c in cands if c[2] == best_score]
    best = tied[0] if (best_score[2] or best_score[5]) else max(tied, key=lambda c: c[0])
    return best[0], best[1]


# ------------------------------------------------------------ keyword finding

_NEG_BEFORE = re.compile(
    r"(?:^|\W)(?:pas|ni|non|sauf|no|not|jamais|interdite?|ماشي|لا|ممنوع)"
    r"(?:\s+(?:de|d|pour|la|le|les|a|au|aux|en|du|un|une|location|locations|الكراء|للكراء))*\s*$"
)
_NEG_AFTER = re.compile(
    r"^\s*(?:non (?:autorise|accepte|admis|permis)e?s?|interdite?s?|refusee?s?|exclue?s?"
    r"|pas (?:autorise|accepte|admis)e?s?|not allowed|ممنوع|غير مسموح)"
)


def _find(patterns: list[str], text: str) -> str | None:
    """First non-negated match of any pattern, returned as the matched text."""
    for p in patterns:
        for m in re.finditer(p, text):
            before = text[max(0, m.start() - 40) : m.start()].replace("'", " ")
            after = text[m.end() : m.end() + 25]
            if _NEG_BEFORE.search(before) or _NEG_AFTER.search(after):
                continue
            return m.group(0).strip()
    return None


APARTMENT = [r"\bappartements?\b", r"\bappart\b", r"\bf[1-6]\b", r"\bgarconnieres?\b", r"كارسونير", r"\bappt\b", r"\bapt\b", r"\bapartment\b", r"\bflat\b", r"\bstudios?\b",
             r"\bduplex\b", r"شق[ةه]", r"\bchqa\b", r"\bche9a\b", r"\bchka\b", r"\bche?qq?a\b"]

HOUSE = [r"\bvillas?\b", r"\bmaisons?\b", r"(?<!hay )(?<!quartier )\briy?ad\b", r"\bhouse\b", r"فيلا",
         r"منزل", r"(?<![\w])(?:ال)?دار\b(?! ?البيضاء)",
         r"\bdar (?:lil|l|li|lel|lkra|kra|kbira|sghira|mferda|meublee?)\b"]
FLOOR_OF_HOUSE = r"\b(?:etage|niveau|rdc|rez de chaussee|rez-de-chaussee)\b.{0,12}\b(?:villa|maison)\b"

# Not housing at all. Property words count only in the raw title, and only when the title has
# no apartment word ("Appartement avec garage" stays an apartment); "à usage bureau" wins anyway.
NON_HOUSING_PROPERTY = [r"\bmagasins?\b", r"\blocal (?:commercial|professionnel|a usage)\b", r"\bcommerces?\b",
                        r"\bbureaux?\b", r"\bgarages?\b", r"\bgaraj\b", r"كراج", r"گراج", r"\bcafes?\b", r"مقه[يى]",
                        r"(?<!\w)(?:ال)?محل(?:ات)?\b", r"(?<!\w)محال\b", r"\bdepots?\b", r"مستودع", r"(?<!\w)(?:ال)?مخزن\b",
                        r"\bterrains?\b", r"(?<!\w)(?:ال)?ارض\b", r"بقع[ةه]", r"\bcomptoirs?\b",
                        r"\bentrepots?\b", r"\bhangars?\b", r"\brestaurants?\b", r"مطعم", r"\bcave\b", r"لاكاب",
                        r"\bgerance libre\b", r"\bplateau bureau\b"]
PRO_USAGE = [r"\b(?:a )?usage (?:de )?(?:bureau|professionnel|commercial)\b", r"\bplateau bureau\b"]
# Not real estate: services and furniture posted in the property category.
NOT_REAL_ESTATE = [r"صباغ[ةه]", r"\bpeintres?\b", r"\bpeinture\b", r"\bplombiers?\b", r"\belectriciens?\b",
                   r"\bmenuisiers?\b", r"نجار", r"جبص", r"ترصيص", r"\bbricolage\b", r"\bdemenagements?\b",
                   r"\blits? superposes?\b", r"\bmatelas\b", r"\bcanapes?\b", r"\barmoires?\b"]
RAHN = [r"(?<!\w)(?:لل|ال)?رهن\b", r"\brahn\b", r"\brhen\b"]

_NOT_SALON = r"(?!\s*(?:\+|et|w|,|-|&)?\s*(?:salon|sejour|cuisine))"  # "chambre salon" = 1-bedroom flat
# A single room is what is offered — room_or_shared even when the ad also says "appartement".
ROOM_OFFER = [rf"^chambres?\b{_NOT_SALON}",
              r"\bchambres? (?:dans|en) (?:un |une |l')?(?:appartement|appart|colocation)\b",
              r"\bune chambre (?:dans|a louer dans|libre dans|disponible dans)\b",
              r"\bcherche (?:un |une |des |deux |2 )?colocataires?\b", r"\bplaces? (?:en|dans une?) colocation\b",
              r"\b(?:appartement|appart|logement) (?:a partager )?en colocation\b",
              r"\bbit f (?:chqa|che9a|chka|appart)", r"غرف[ةه] (?:في|ف) شق[ةه]", r"\broom for rent\b",
              r"\bshared (?:flat|apartment|room)\b"]
# Colocation vocabulary: means a room only when the ad does not offer a whole apartment.
COLOC_WORDS = [r"\bcoloc(?:ation|ataires?)?\b"]
_N = r"(?:\d+|deux|trois|quatre|cinq|زوج|جوج|ثلاث)"
WHOLE_FLAT = (r"(?:\bappartements?\b|\bappart\b|\bappt?\b|شق[ةه]|\bchqa\b|\bche9a\b)"
              rf".{{0,40}}?(?:\b{_N} ?(?:chambres|pieces|ch|bit|غرف)\b)")
ROOM_WITHOUT_APARTMENT = [r"\bchambres? (?:a louer|meublee?s?|pour|disponibles?|libres?)\b",
                          r"\bbit (?:lil|l|li|lel)? ?kra\b", r"\bbit l ?talib", r"غرف[ةه]"]

# Wanted ads: someone *looking for* a flat. Anchored on the ad's opening (title, or the first
# words of the description) so "idéal pour qui cherche le calme" never matches; "cherche
# locataire/acheteur" is a landlord looking for a tenant, i.e. an offer.
_GREETING = r"(?:(?:bonjour|bonsoir|salam|salut|slm|hello|hi|السلام عليكم|سلام)\W*)?"
_SEEK = (r"(?:(?:je |on |nous )?(?:re)?cherch(?:e|ons|ent)?\b|looking for\b|searching for\b|كنقلب\w*|ابحث\b|نبحث\b"
         r"|bghit (?:nkri|chi)\b|bghina (?:nkriw|chi)\b|kan9elleb\w*|kanqalab\w*)")
_HOUSING = (r"(?:\bappartements?\b|\bappart\b|\bappt?\b|\bstudios?\b|\blogements?\b|\bchambres?\b|\bflat\b"
            r"|\bapartment\b|\bbedroom\b|\bhouse\b|\bmaison\b|شق[ةه]|غرف[ةه]|\bchqa\b|\bche9a\b|\bdar\b|\bbit\b|\bkra\b|\bnkri\b)")
WANTED = re.compile(rf"^{_GREETING}{_SEEK}(?!\s+(?:un |une |des |le |la )?(?:co)?(?:locataires?|acheteurs?|preneurs?)\b)"
                    rf".{{0,60}}?{_HOUSING}")
# Unambiguous request phrases, anywhere in the text (e.g. an ad pasted with chat filler before it).
WANTED_ANYWHERE = [r"\bdemande de location\b", r"\b(?:j'?\s?ai )?besoin d['\s]?un (?:appartement|appart|studio|logement)\b", r"\bje (?:veux|voudrais|souhaite|cherche a) louer\b",
                   r"\bnous (?:voulons|souhaitons|cherchons a) louer\b", r"\bbudget(?: max(?:imum)?)? ?: ?\d",
                   r"\bproprietaires? de (?:bien vouloir )?me contacter\b", r"\bbghit nkri\b"]

# Phrases that mean short-term on their own, whatever the price.
SHORT_STRONG = [r"\blocations? (?:de )?vacances\b", r"\b(?:appartement|appart|studio)s? (?:de|pour (?:les )?)vacances\b(?! scolaires)",
                r"\bcourte duree\b", r"\blocations? saisonnieres?\b", r"\blocations? journalieres?\b",
                r"\b(?:location|louer|loue|kra|kira) (?:a )?la (?:nuit(?:ee?)?|journee)\b",
                r"\b(?:pour|par|location) (?:le |un |les )?week-?ends?\b", r"\bairbnb\b", r"\bshort[- ]term\b",
                r"\bholiday (?:rental|let|apartment)\b", r"\bvacation rental\b",
                r"(?<!\w)(?:لل|ال)?(?:كراء|ايجار) (?:ال)?(?:يومي|لليل[ةه])"]
# Per-unit wording: short-term only when the price is not a monthly-sized one
# (a monthly rent ad may say "femme de ménage 100 dh par jour").
SHORT_PER_UNIT = [r"\bpar nuit(?:ee?)?\b", r"/ ?nuit", r"\bnuitee?s?\b", r"\bpar jour\b", r"/ ?jour\b",
                  r"\bper night\b", r"\bnightly\b", r"\blil ?lila\b", r"\bbel ?youm\b", r"لليل[ةه]", r"باليوم", r"لليوم"]

SALE = [r"\ba vendre\b", r"\ben vente\b", r"\ba la vente\b", r"^vente\b",
        r"\bvente (?:d ?un |d ?une )?(?:appartement|appart|studio|duplex|immobili\w*)",
        r"\bje vends\b", r"\bvendu\b", r"\bfor sale\b", r"للبيع", r"\bبيع\b", r"\blil ?bi3\b", r"\bl ?bi3\b",
        r"\btitre foncier\b", r"\bprix de vente\b", r"\bcredit\b.{0,20}\bbancaire\b"]

MONTHLY_STRONG = [r"\bpar mois\b", r"/ ?mois\b", r"\ble mois\b", r"\bmensuel(?:le)?\b", r"\blongue duree\b",
                  r"\bper month\b", r"\bmonthly\b", r"شهري", r"في الشهر", r"\bf ?chhar\b"]
RENTAL = [r"\ba louer\b", r"\blocation\b", r"\bloyer\b", r"\bfor rent\b", r"\bto let\b", r"\brent\b",
          r"للكراء", r"كراء", r"للايجار", r"ايجار", r"\blil ?kra\b", r"\bl ?kra\b", r"\blkra\b", r"\bkra\b",
          r"\blil ?kira\b"] + MONTHLY_STRONG


# ------------------------------------------------------------- location

# Other cities and towns (display name, patterns on normalized text). An area's own city is skipped.
OTHER_CITIES = [
    ("Rabat", [r"\brabat\b", r"الرباط", r"\brbat\b"]),
    ("Salé", [r"\bsale\b", r"\bsla\b", r"(?<!\w)ب?سلا\b", r"\bsala (?:al |el )?jadida\b"]),
    ("Temara", [r"\bt(?:e)?mara\b", r"(?<![^\W\d_])(?:ال|بال|فال|[بلف])?تمار[ةه](?!\w)"]),  # not استمارة ("form")
    ("Kénitra", [r"\bkenitra\b", r"\bk?nitra\b", r"القنيطر[ةه]"]),
    ("Mehdia", [r"\bmehd[iy]a\b", r"المهدي[ةه]"]),
    ("Sidi Slimane", [r"\bsidi slimane\b", r"سيدي سليمان"]),
    ("Sidi Kacem", [r"\bsidi (?:kacem|qacem)\b", r"سيدي قاسم"]),
    ("Sidi Yahya Zaer", [r"\bsidi yahya (?:des |el )?zaer\b", r"سيدي يحيى (?:ال)?زعير"]),
    ("Sidi Yahya", [r"\bsidi yahya\b(?! (?:des |el )?zaer\b)", r"سيدي يحيى(?! (?:ال)?زعير)"]),
    ("Bouznika", [r"\bbouznika\b", r"بوزنيق[ةه]"]),
    ("Skhirat", [r"\bskhirat\b", r"الصخيرات"]),
    ("Harhoura", [r"\bharhoura\b", r"الهرهور[ةه]"]),
    ("Casablanca", [r"\bcasablanca\b", r"\bcasa\b", r"الدار البيضاء"]),
    ("Mohammedia", [r"\bmohammedia\b", r"المحمدي[ةه]"]),
    ("Sidi Allal El Bahraoui", [r"\bsidi allal\b", r"سيدي علال"]),
    ("Ain Aouda", [r"\bain aouda\b", r"عين عود[ةه]"]),
    ("Tanger", [r"\btang(?:er|ier)\b", r"\btanja\b", r"(?<!\w)[بلف]?طنج[ةه]"]),
    ("Marrakech", [r"\bmarra?ke?(?:ch|sh)\b", r"(?<!\w)[بلف]?مراكش"]),
    ("Fès", [r"(?<!bab )\bfe[sz]\b", r"(?<!باب )(?<!\w)[بلف]?فاس\b"]),  # not the "Bab Fès" districts
    ("Agadir", [r"\bagadir\b", r"(?<!\w)[بلف]?اكادير"]),
    ("Meknès", [r"\bmeknes\b", r"(?<!\w)[بلف]?مكناس"]),
    ("Tétouan", [r"\btetou?an\b", r"(?<!\w)[بلف]?تطوان"]),
    ("Oujda", [r"\boujda\b", r"(?<!\w)[بلف]?وجد[ةه]\b"]),
    # El Jadida — never the "jadida" of Sala (Al/El) Jadida / سلا الجديدة; in Arabic, الجديدة is also
    # the adjective "new", so only "بالجديدة", "في الجديدة", "مدينة الجديدة" count
    ("El Jadida", [r"(?<!sala )(?<!sale )(?<!sla )\b(?:el|al)[ -]?jadida\b", r"(?<!\w)بالجديد[ةه]\b",
                   r"(?:\bفي|مدين[ةه]) الجديد[ةه]\b"]),
]
# Rabat districts — only used to make the reason precise ("Located in Rabat (Agdal)").
RABAT_DISTRICTS = [("Agdal", r"\bagdal\b|اكدال"), ("Hay Riad", r"\bhay riad\b|حي الرياض"), ("Hassan", r"\bhassan\b|حسان"),
                   ("Océan", r"\bocean\b|المحيط"), ("Souissi", r"\bsouissi\b|السويسي"), ("Médina", r"\bmedina\b|المدين[ةه]"),
                   ("Akkari", r"\bakkari\b|العكاري"), ("Yacoub El Mansour", r"\byacoub el mansour\b|يعقوب المنصور")]

# Salé districts — Sala Al Jadida's neighbours are "outside" for it; all of them are outside Rabat.
# Also used to make the reason precise ("Located in Salé (Tabriquet)").
_SALE_NEIGHBOURS = [
    ("Médina de Salé", r"\bmedina (?:de )?sale\b|المدين[ةه] القديم[ةه]"),
    ("Tabriquet", r"\btabri(?:quet|ket|kt|9et)\b|تابريكت"), ("Bettana", r"\bbett?ana\b|بطان[ةه]"),
    ("Sidi Moussa", r"\bsidi moussa\b|سيدي موسى"), ("Hay Salam", r"\bhay (?:es)?salam\b|حي السلام"),
    ("Laayayda", r"\bla?ayayda\b|\blaayayda\b|(?:ال|ل)عيايد[ةه]"), ("Karia", r"\bkaria\b|القري[ةه]"),
    ("Hssaine", r"\bhssa[iy]ne?\b|حصين"), ("Sehb El Caid", r"\bs[ae]hb el ca[iï]d\b|صهب القايد"),
    ("Bab Lamrissa", r"\bbab (?:la|el )?mrissa\b|باب المريس[ةه]"),
    ("Hay Inbiaat", r"\b(?:hay )?inbi?a+t\b|الانبعاث"),
]
SALE_DISTRICTS = [
    ("Sala Al Jadida", r"\b(?:sala|sale|sla)[\s-]*(?:(?:al|el)[\s-]*)?j(?:a)?dida\b|\bsala la nouvelle\b|سلا (?:ال)?جديد[ةه]"),
    ("Hay Karima", r"\bhay (?:al |el )?karima\b|حي الكريم[ةه]"), ("Hay Rahma", r"\bhay (?:al |el |er)?rahma\b|حي الرحم[ةه]"),
    *_SALE_NEIGHBOURS,
]

# Per-area place tables, keyed by area slug.
#   inside:  named → the listing is in the area (whole-city areas list their districts here)
#   outside: named → the listing is out of the area (other districts of the city, nearby towns)
AREA_PLACES: dict[str, dict[str, list[tuple[str, str]]]] = {
    "sala-al-jadida": {
        "inside": [],
        # other Salé districts (Hay Karima / Hay Rahma deliberately left neutral)
        "outside": _SALE_NEIGHBOURS + [
            ("Sidi Taibi", r"\bsidi taibi\b|سيدي الطيبي"), ("Bouknadel", r"\bbouknadel\b|بوقنادل"),
        ],
    },
    "kenitra": {
        # Kénitra districts — in the area
        "inside": [
            ("Bir Rami", r"\bbir (?:rami|errami)\b|بئر الرامي|بير الرامي"), ("Ouled Oujih", r"\bou?led ou?jih\b|اولاد اوجيه"),
            ("Saknia", r"\bsaknia\b|الساكني[ةه]"), ("Mimosas", r"\bmimosas?\b|الميموزا"),
            ("Maamora", r"\bmaa?mora\b|المعمور[ةه]"), ("Val Fleuri", r"\bval fleuri\b|فال فلوري"),
            ("Khabazat", r"\bkhabb?azat\b|الخبازات"), ("La Cigogne", r"\bla cigogne\b|لاسيگون|لاسيكون"),
            ("Assam", r"\bassam\b|عصام"), ("Fouarat", r"\bfouarat\b|الفوارات"),
            ("Ouled Arfa", r"\bou?led arfa\b|اولاد عرف[ةه]"), ("Alliance", r"\balliance\b"),
        ],
        # nearby towns outside the city proper (Mehdia, Sidi Yahya… are in OTHER_CITIES)
        "outside": [("Sidi Taibi", r"\bsidi taibi\b|سيدي الطيبي")],
    },
    "rabat": {
        # Rabat districts — in the area. Ambiguous words are kept strict: "Hassan" is also a first name
        # and every city has an avenue Hassan II; "l'océan" is a sea view in Harhoura or Mehdia; Médina,
        # المدينة and التقدم are generic (and Salé has a médina); Agdal also exists in Marrakech and Fès;
        # Massira is in Témara, so it is left neutral.
        "inside": [(n, rf"(?<!residence )(?<!residences )(?<!immeuble )(?:{p})") for n, p in [  # not "Résidence Agdal"
            ("Agdal", r"\bagdal\b(?![\s-]+(?:marrakech|fes)\b)|اكدال"),
            ("Hay Riad", r"\bhay (?:riad|ryad|riyad)\b|حي الرياض"), ("Souissi", r"\bsouissi\b|السويسي"),
            ("Hassan", r"\b(?:quartier|hay|tour) hassan\b(?! (?:ii|2)\b)|حي حسان"),
            ("Océan", r"\b(?:quartier|hay) (?:de l'?|l'?)?ocean\b|حي المحيط"),
            ("Akkari", r"\bakk?ari\b|العكاري"), ("Yacoub El Mansour", r"\byacoub (?:el )?mansour\b|يعقوب المنصور"),
            ("Hay Nahda", r"\bhay (?:en |al |el )?nahda\b|حي النهض[ةه]"), ("Takaddoum", r"\btakadd?oum\b|حي التقدم"),
            ("Youssoufia", r"\byoussoufia\b|اليوسفي[ةه]"), ("Diour Jamaa", r"\bdiour? (?:el )?jamaa?\b|ديور الجامع"),
            ("Hay El Fath", r"\bhay (?:el |al )?fath\b|حي الفتح"), ("Aviation", r"\baviation\b"),
            ("Mabella", r"\bmabell?a\b|مابيلا"), ("Les Orangers", r"\bles orangers\b"), ("Kamra", r"\bkamra\b|الكمر[ةه]"),
        ]],
        # Salé districts and nearby towns not in OTHER_CITIES (Témara, Harhoura, Skhirat, Ain Aouda… are)
        "outside": [(f"Salé ({n})", p) for n, p in SALE_DISTRICTS] + [
            ("Ain Atiq", r"\bain (?:atiq|attiq|ateq)\b|عين عتيق"),
            ("Bouknadel", r"\b(?:sidi )?bouknadel\b|بوقنادل"),
        ],
    },
}

# Rabat and Témara both have a Hay Nahda (and maybe a Hay El Fath): neutral for Témara, the city field decides
_RABAT_SHARED_WITH_TEMARA = {"Hay Nahda", "Hay El Fath"}


def _not_street(p: str) -> str:
    """Not as part of a street name ("avenue Al Massira" exists in every city)."""
    streets = ("avenue", "av", "boulevard", "bd", "rue", "residence", "immeuble")
    look = "".join(f"(?<!{w} )(?<!{w} al )(?<!{w} el )" for w in streets)
    return rf"{look}(?:{p})"


# Témara districts (strict forms only). In the Témara area; outside Rabat ("Located in Témara (Wifak)").
# Street names don't count ("avenue Al Massira" is in every city); الوفاق alone is a common word. Neutral
# (the city field decides), from live data: bare "Massira" (Rabat has a Hay Massira in Yacoub El Mansour;
# only Témara's numbered sectors Massira 1/2/3 count) and Guich Oudaya (on the border; Avito files it
# under Rabat, ads say Rabat or Témara).
TEMARA_DISTRICTS = [(n, _not_street(p)) for n, p in [
    ("Massira", r"\b(?:hay |quartier )?(?:al |el )?massira (?:[123]|i{1,3})\b|المسير[ةه] [123]"),
    ("Wifak", r"\b(?:hay )?(?:al |el )?wifa[kq]\b|حي الوفاق"),
    ("Oulad Mtaa", r"\bou?l[ae]?d m'?t?a+\b|اولاد مطاع"),
    ("Maghrib Arabi", r"\bhay (?:al |el )?maghr[ie]b (?:al |el )?arab[ie]\b|حي المغرب العربي"),
]]

AREA_PLACES["rabat"]["outside"] += [(f"Témara ({n})", p) for n, p in TEMARA_DISTRICTS]

AREA_PLACES["temara"] = {
    "inside": TEMARA_DISTRICTS,
    # Rabat districts (shared names excepted) and Salé districts; nearby towns not in OTHER_CITIES.
    # Ain Atiq is its own commune south of Témara: outside, like Mehdia for Kénitra.
    "outside": [(f"Rabat ({n})", p) for n, p in AREA_PLACES["rabat"]["inside"] if n not in _RABAT_SHARED_WITH_TEMARA]
    + [(f"Salé ({n})", p) for n, p in SALE_DISTRICTS] + [
        ("Ain Atiq", r"\bain (?:atiq|attiq|ateq)\b|عين عتيق"),
    ],
}

# Areas named after a city everyone uses as a landmark ("à 10 min de Rabat", "UIR de Rabat",
# "région Rabat-Salé-Kénitra"): their alias only counts outside proximity clauses and region names.
_LANDMARK_AREAS = {"rabat", "temara"}
# Per-area names that point at no particular town, removed before reading the text
# (the prefecture "Skhirat-Témara" from Témara's point of view)
_AREA_NOISE = {"temara": re.compile(r"\bskhirat[\s-]+temara\b|الصخيرات[\s-]+تمار[ةه]")}
# Extra landmark phrasing, per area: "entre le centre-ville et la station balnéaire de Témara", "plage de Témara"
_LANDMARK_EXTRA = {"temara": (re.compile(r"\bentre\b"), re.compile(r"(?:station balneaire|plage|plages)\s+(?:de |d'?)?$"))}

# "à 15 min de Rabat", "à 10 minutes de Technopolis et du centre-ville de Rabat", "قرب الرباط":
# proximity, not location — a proximity word anywhere earlier in the same clause.
_NEAR = re.compile(r"\b(?:proche|pres|a cote|cote|direction|route|vers|min(?:utes?)?|km|loin|acces|minutes|heures?|\d+ ?h)\b"
                   r"|قرب|قريب|بجانب|على بعد|دقيق[ةه]|دقائق|كلم|طريق|شارع")
_CLAUSE_END = re.compile(r"[.;!?\n•|]")
# Places named after Rabat but located in Salé / the region name
_RABAT_NOT_RABAT = re.compile(r"(?:\buir|universite internationale|aeroport|airport|universite|gare)\s+(?:de |du |d'?)?$")
# the region "Rabat-Salé(-Kénitra)" names no particular city
_REGION = re.compile(r"\brabat[\s-]+sale(?:[\s-]+(?:zemmour[\s-]+zaer|kenitra))?\b|الرباط[\s-]+سلا(?:[\s-]+القنيطر[ةه])?")


def _alias_regex(aliases: tuple[str, ...]) -> re.Pattern | None:
    alts = sorted({normalize(a) for a in aliases}, key=len, reverse=True)
    if not alts:
        return None
    # spaces optional between words: "salajadida", "sala-al-jadida"
    return re.compile("|".join(r"[\s-]*".join(map(re.escape, a.split())) for a in alts))


_ALIAS_CACHE: dict[str, re.Pattern | None] = {}


def _area_alias(slug: str) -> re.Pattern | None:
    if slug not in _ALIAS_CACHE:
        area = config.AREAS.get(slug)
        _ALIAS_CACHE[slug] = _alias_regex(area.aliases + (area.label,)) if area else None
    return _ALIAS_CACHE[slug]


def _named(patterns: list[tuple[str, str | list[str]]], text: str) -> str | None:
    """Display name of the first place clearly named in text (proximity mentions skipped)."""
    for name, pats in patterns:
        for p in [pats] if isinstance(pats, str) else pats:
            for m in re.finditer(p, text):
                before = text[max(0, m.start() - 70) : m.start()]
                clause = _CLAUSE_END.split(before)[-1]
                if _NEAR.search(clause) or _RABAT_NOT_RABAT.search(before[-40:]):
                    continue
                return name
    return None


def out_of_area_reason(l: RawListing) -> str | None:
    """Why this listing is outside its search area, or None when it is inside — or when we
    can't tell (unknown location must never hide a real rental).

    Evidence, strongest first: an area alias in the text (in) · for a whole-city area, one of
    its districts named (in) · another city clearly named (out) · an area alias, or one of its
    districts, in the neighbourhood field (in) · a known city field other than the area's city
    (out) · another district of the city / nearby town named (out) · otherwise in.
    """
    area = config.AREAS.get(l.area)
    alias = _area_alias(l.area)
    if area is None or alias is None:
        return None
    places = AREA_PLACES.get(l.area, {"inside": [], "outside": []})
    text = normalize(f"{l.title or ''} {l.description or ''}")
    if l.area in _AREA_NOISE:
        text = _AREA_NOISE[l.area].sub(" ", text)
    if l.area in _LANDMARK_AREAS:
        text = _REGION.sub(" ", text)
        own = rf"(?<!\w)(?:{alias.pattern})(?!\w)"  # not "www.xyzrabat.ma"
        if l.area in _LANDMARK_EXTRA:
            clause_word, prefix = _LANDMARK_EXTRA[l.area]
            for m in re.finditer(own, text):
                before = text[max(0, m.start() - 70) : m.start()]
                if clause_word.search(_CLAUSE_END.split(before)[-1]) or prefix.search(before[-40:]):
                    text = text[: m.start()] + " " * (m.end() - m.start()) + text[m.end() :]
        if _named([(area.label, own)], text):
            return None
    elif alias.search(text):
        return None
    text = _REGION.sub(" ", text)
    home = normalize(area.city)
    whole_city = area.scope == "city"
    if whole_city and _named(places["inside"], text):
        return None

    def located(place: str) -> str:
        if place == "Rabat":
            d = _named(RABAT_DISTRICTS, text)
            place = f"Rabat ({d})" if d else place
        elif place == "Salé":
            d = _named(SALE_DISTRICTS, text)
            place = f"Salé ({d})" if d else place
        return f"Located in {place}, outside {area.label} city" if whole_city else f"Located in {place}, not {area.label}"

    # skip the area's own city, and any city whose name is part of the area's own name
    # ("El Jadida" inside "Sala El Jadida": a bare mention is ambiguous there)
    own = " | ".join(normalize(x) for x in area.aliases + (area.label,))
    others = [(n, p) for n, p in OTHER_CITIES
              if normalize(n) != home and not alias.search(normalize(n)) and normalize(n) not in own]
    city = _named(others, text)
    if city:
        return located(city)
    hood = normalize(l.neighbourhood or "")
    if hood and (alias.search(hood) or (whole_city and _named(places["inside"], hood))):
        return None
    # a bare field has no proximity clause: another city or an outside place named there is "out"
    # (Avito files Harhoura as a neighbourhood of Témara, Tabriquet as one of Salé)
    if hood:
        city = _named(others, hood)
        if city:
            return located(city)
        place = _named(places["outside"], hood)
        if place:
            return located(place) if whole_city else f"Located in {place} ({area.city}), not {area.label}"
    if l.city and normalize(l.city) != home and not alias.search(normalize(l.city)):
        known = next((n for n, _ in OTHER_CITIES if normalize(n) == normalize(l.city)), l.city)
        return located(known)
    place = _named(places["outside"], text)
    if place:
        return located(place) if whole_city else f"Located in {place} ({area.city}), not {area.label}"
    return None


# ------------------------------------------------------------- rooms hint

_STUDIO = re.compile(r"\bstudios?\b|ستوديو|استوديو|\bgarconnieres?\b|كارسونير")
_F_TYPE = re.compile(r"\b(?:type )?f([1-6])\b")


def rooms_hint(l: RawListing) -> int | None:
    """Bedrooms implied by the title when the source gave neither bedrooms nor pièces:
    a studio counts as 0; "F3" (3 pièces) as 2. Ambiguous titles ("f2 f3") give None."""
    if l.bedrooms is not None or l.rooms_pieces is not None:
        return None
    t = normalize(l.title or "")
    if _STUDIO.search(t):
        return 0
    found = {int(n) for n in _F_TYPE.findall(t)}
    return max(found.pop() - 1, 0) if len(found) == 1 else None


# --------------------------------------------------------------- classifier

def _in_monthly_band(p: int | None) -> bool:
    return p is not None and MONTHLY_MIN <= p <= MONTHLY_MAX


BAD_PRICE_MAX = 1_000


def classify(l: RawListing) -> Classification:
    title = normalize(" ".join(filter(None, [l.title, l.property_type])))
    desc = normalize(l.description or "")
    text = f"{title} {desc}".strip()

    # Price: the source's field wins. A price written in the text is used only when the field
    # is missing or bogus (< 150, e.g. "85" meaning 85 millions), and its period is trusted only
    # when its amount is the listing price (not "parking 20 dh/jour").
    price, period = l.price_mad, l.price_period
    text_price = None
    hint = extract_price_hint(f"{l.title or ''} {l.description or ''}")
    if hint:
        amount, hint_period = hint
        if (price is None or price < DAILY_MIN) and amount >= DAILY_MIN:
            # (a text amount < 150 — "parking 30 dh par jour" — is a side cost: neither it nor its period is used)
            price, text_price = amount, amount
            period = period or hint_period
        elif period is None and abs(amount - price) <= PRICE_MATCH * max(amount, price):
            period = hint_period
    from_millions = text_price is not None and hint is not None and hint[1] == "total"
    notes: list[str] = []
    if price is not None and price < DAILY_MIN:
        # Facebook often shows truncated prices ("15", "58" for 15 000 / 58 000): never a signal on its own
        notes.append(f"Price {_fmt(price)} MAD ignored: too low to be a real rent (likely truncated)")
        price = None

    has_apartment = _find(APARTMENT, title) is not None
    raw_title = normalize(l.title or "")
    hint_rooms = rooms_hint(l)
    if hint_rooms == 0:
        notes.append("Studio: counted as 0 bedrooms for the rooms filter")
    elif hint_rooms is not None:
        notes.append(f"Type F{hint_rooms + 1}: counted as {hint_rooms} bedrooms for the rooms filter")

    # 0. wanted ad (opening of the title or of the description)
    for part, where in ((normalize(l.title or ""), "title"), (desc[:120], "description")):
        m = WANTED.search(part)
        if m:
            return Classification("wanted", [f'Wanted ad — someone looking for a flat: {where} starts "{m.group(0)[:60]}"'])
    w = _find(WANTED_ANYWHERE, text)
    if w:
        return Classification("wanted", [f'Wanted ad — someone looking for a flat: says "{w}"'])

    # 1. house / villa (title + source category only; descriptions often mention nearby villas)
    w = _find(HOUSE, title)
    if w and not has_apartment and not re.search(FLOOR_OF_HOUSE, title):
        return Classification("house_villa", [f'House/villa, not an apartment: title says "{w}"'])

    # 1b. not housing: shops, offices, garages, land… and service/furniture ads
    w = _find(PRO_USAGE, raw_title)
    if w:
        return Classification("not_apartment", [f'Not housing: title says "{w}"'])
    if _find(APARTMENT, raw_title) is None:
        w = _find(NON_HOUSING_PROPERTY, raw_title)
        if w:
            return Classification("not_apartment", [f'Not an apartment: title says "{w}"'])
        w = _find(NOT_REAL_ESTATE, raw_title)
        if w:
            return Classification("not_apartment", [f'Not a property listing (service or furniture): title says "{w}"'])

    # 1c. outside the search area
    reason = out_of_area_reason(l)
    if reason:
        return Classification("out_of_area", [reason])

    # 2. single room / colocation
    w = _find(ROOM_OFFER[:1], title) or _find(ROOM_OFFER[1:], text)
    if w:
        return Classification("room_or_shared", [f'Single room offered: mentions "{w}"'])
    w = _find(COLOC_WORDS, text)
    if w:
        if has_apartment or re.search(WHOLE_FLAT, text):
            notes.append(f'Mentions "{w}" but offers a whole apartment')
        else:
            return Classification("room_or_shared", [f'Room or colocation: mentions "{w}"'])
    if not has_apartment:
        w = _find(ROOM_WITHOUT_APARTMENT, title)
        if w:
            return Classification("room_or_shared", [f'Single room, not a whole apartment: title says "{w}"'])

    # 2b. rahn (pledge lease): a large deposit instead of rent — neither monthly rental nor sale
    w = _find(RAHN, text)
    if w:
        return Classification("unknown", [f'Rahn (pledge lease), not a standard monthly rent: mentions "{w}"'] + notes)

    monthly_word = _find(MONTHLY_STRONG, text) or (period == "month" and "per month")
    sale_word = _find(SALE, text)

    # 3. short-term / daily
    short_reason = None
    if period in ("day", "week"):
        short_reason = f"Short-term: price is per {'night/day' if period == 'day' else 'week'}"
    elif (w := _find(SHORT_STRONG, text)):
        short_reason = f'Short-term rental: mentions "{w}"'
    elif (w := _find(SHORT_PER_UNIT, text)):
        if _in_monthly_band(price):
            notes.append(f'Note: mentions "{w}", ignored because {_fmt(price)} MAD is a monthly-sized price')
        else:
            short_reason = f'Short-term rental: priced "{w}"'
    if (not short_reason and price is not None and DAILY_MIN <= price < NIGHTLY_MAX
            and not monthly_word and not sale_word):  # "شقة للبيع" at 180 = 180 000 truncated
        short_reason = (f"Short-term: {_fmt(price)} MAD looks like a nightly rate "
                        f"({_fmt(DAILY_MIN)}–{_fmt(NIGHTLY_MAX)}) and nothing says per month")
    if short_reason:
        if monthly_word and period not in ("day", "week") and _in_monthly_band(price):
            return Classification("rental_monthly", [
                f'Monthly rental: mentions "{monthly_word}" and {_fmt(price)} MAD fits a monthly rent',
                f"Note: also offered short-term ({short_reason.split(': ', 1)[1]})",
            ] + notes)
        return Classification("short_term", [short_reason] + [n for n in notes if n.startswith("Price")])

    # 4. sale
    if price is not None and period != "month":
        src = ""
        if from_millions:
            m = _MILLIONS.search(text)
            src = f' (text says "{m.group(0)}")' if m else " (written in the text)"
        elif text_price is not None:
            src = " (written in the text)"
        if price >= SALE_MIN:
            return Classification("sale", [f"Sale: price {_fmt(price)} MAD is sale-sized (≥ {_fmt(SALE_MIN)}){src}"])
        if price >= SALE_LIKELY_MIN or from_millions:
            return Classification("sale", [f"Sale: {_fmt(price)} MAD is far above any monthly rent{src}"])
    w = sale_word
    if w:
        rent_w = _find(RENTAL, text)
        # "titre foncier" / bank credit describe the property's papers — with rental wording they're no sale sign
        weak = re.fullmatch(r"titre foncier|credit.*bancaire", w) is not None
        if not (rent_w and (weak or _in_monthly_band(price))):
            return Classification("sale", [f'For sale: mentions "{w}"'])

    # 4b. unrealistic price: no real flat rents for under 1 000 MAD/month. These are Facebook
    # placeholders or truncated prices ("35", "16") with no usable rent in the text.
    # `price` is None when a tiny listed price was discarded as truncated — fall back to the listed one.
    shown = price if price is not None else l.price_mad
    if shown is not None and shown < BAD_PRICE_MAX:
        return Classification("bad_price", [
            f"Unrealistic price: {_fmt(shown)} MAD (under {_fmt(BAD_PRICE_MAX)}) and no real rent in the text"])

    # 5. monthly rental
    reasons = []
    w = _find(RENTAL, text)
    if w:
        reasons.append(f'Rental: mentions "{w}"')
    if _in_monthly_band(price):
        reasons.append(f"Price {_fmt(price)} MAD fits a monthly rent ({_fmt(MONTHLY_MIN)}–{_fmt(MONTHLY_MAX)})")
    elif period == "month":
        reasons.append("Price is stated per month")
    if reasons:
        if price is not None and price < MONTHLY_MIN and monthly_word:
            # explicit monthly wording ("للكراء الشهري") beats an odd/nightly-looking price
            return Classification("rental_monthly", reasons + [
                f'Says "{monthly_word}"; {_fmt(price)} MAD is unusually low — check the price'] + notes)
        if price is not None and not _in_monthly_band(price) and period != "month":
            if price > MONTHLY_MAX:
                return Classification("unknown", reasons + [f"But {_fmt(price)} MAD is unusual for a monthly rent"] + notes)
            return Classification("unknown", reasons + [
                f"But {_fmt(price)} MAD is between nightly and monthly rates — check the listing"] + notes)
        return Classification("rental_monthly", reasons + notes)

    # 6. unknown
    if price is not None:
        return Classification("unknown", [f"No rental/sale wording and {_fmt(price)} MAD fits no price band"] + notes)
    return Classification("unknown", ["No rental/sale wording and no usable price"])
