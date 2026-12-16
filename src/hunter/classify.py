from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, NamedTuple

from . import config
from .models import Classification, RawListing

SALE_MIN = 200_000
SALE_LIKELY_MIN = 100_000
MONTHLY_MIN, MONTHLY_MAX = 1_500, 20_000
DAILY_MIN = 150
NIGHTLY_MAX = 1_000
PRICE_MATCH = 0.02


_ARABIC_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")


def normalize(text: str) -> str:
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


_SEP = r"[ .,  ]"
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
_SIDE_COST = re.compile(r"(?:caution|avance|frais|agence|honoraires|charges|syndic|depot|garantie|parking|menage"
                        r"|tsbi9|تسبيق|ضمان|سنديك)\b[^.,;\n]{0,18}$")
_CLAUSE = re.compile(r"[.;\n•]")
_PRICE_WORD = re.compile(r"(?:loyer|prix|price|tamane|taman|الثمن|ثمن|السومه|السومة|kra|a louer|location|rent)\W*$")


def _to_int(s: str) -> int:
    return int(re.sub(_SEP, "", s))


_MAD_PER_MILLION_CENTIMES = 10_000
_CENTIME_MILLIONS_FROM = 10
_LONG_TERMS = ("longue duree", "long terme", "a l'annee", "annuel", "annuelle")


def _millions_to_mad(n: float) -> int:
    if n >= _CENTIME_MILLIONS_FROM:
        return round(n * _MAD_PER_MILLION_CENTIMES)
    return round(n * 1_000_000)


def _lease_term(before: str) -> int:
    terms = _TERM_CTX.findall(before)
    if not terms:
        return 0
    return 1 if terms[-1] in _LONG_TERMS else -1


class _PriceRank(NamedTuple):
    lease_term: int
    not_side_cost: bool
    after_price_word: bool
    says_per_month: bool
    monthly_sized: bool
    has_period: bool


class _PriceCandidate(NamedTuple):
    amount: int
    period: str | None
    rank: _PriceRank


def extract_price_hint(text: str) -> tuple[int, str | None] | None:
    t = normalize(text)
    if not t:
        return None
    m = _MILLIONS.search(t)
    if m:
        return _millions_to_mad(float(m.group(1).replace(",", "."))), "total"
    cands: list[_PriceCandidate] = []
    for m in _AMOUNT.finditer(t):
        period = next((k for k in _PERIODS if m.group(k)), None)
        digits = re.sub(_SEP, "", m.group("num"))
        if digits.startswith("0") and len(digits) >= 9:
            continue
        amount = int(digits)
        before = t[max(0, m.start() - 30) : m.start()]
        if not (m.group("cur") or period):
            if not (_PRICE_WORD_STRICT.search(before) and amount >= 100):
                continue
        side = bool(_SIDE_COST.search(_CLAUSE.split(before)[-1])) or (period == "day" and amount < DAILY_MIN)
        rank = _PriceRank(
            lease_term=_lease_term(before),
            not_side_cost=not side,
            after_price_word=bool(_PRICE_WORD.search(before[-25:])),
            says_per_month=period == "month",
            monthly_sized=MONTHLY_MIN <= amount <= MONTHLY_MAX and period in (None, "month"),
            has_period=period is not None,
        )
        cands.append(_PriceCandidate(amount, period, rank))
    if not cands:
        return None
    best_rank = max(c.rank for c in cands)
    tied = [c for c in cands if c.rank == best_rank]
    if best_rank.after_price_word or best_rank.has_period:
        best = tied[0]
    else:
        best = max(tied, key=lambda c: c.amount)
    return best.amount, best.period


_NEG_BEFORE = re.compile(
    r"(?:^|\W)(?:pas|ni|non|sauf|no|not|jamais|interdite?|ماشي|لا|ممنوع)"
    r"(?:\s+(?:de|d|pour|la|le|les|a|au|aux|en|du|un|une|location|locations|الكراء|للكراء))*\s*$"
)
_NEG_AFTER = re.compile(
    r"^\s*(?:non (?:autorise|accepte|admis|permis)e?s?|interdite?s?|refusee?s?|exclue?s?"
    r"|pas (?:autorise|accepte|admis)e?s?|not allowed|ممنوع|غير مسموح)"
)


def _find(patterns: list[str], text: str) -> str | None:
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

NON_HOUSING_PROPERTY = [r"\bmagasins?\b", r"\blocal (?:commercial|professionnel|a usage)\b", r"\bcommerces?\b",
                        r"\bbureaux?\b", r"\bgarages?\b", r"\bgaraj\b", r"كراج", r"گراج", r"\bcafes?\b", r"مقه[يى]",
                        r"(?<!\w)(?:ال)?محل(?:ات)?\b", r"(?<!\w)محال\b", r"\bdepots?\b", r"مستودع", r"(?<!\w)(?:ال)?مخزن\b",
                        r"\bterrains?\b", r"(?<!\w)(?:ال)?ارض\b", r"بقع[ةه]", r"\bcomptoirs?\b",
                        r"\bentrepots?\b", r"\bhangars?\b", r"\brestaurants?\b", r"مطعم", r"\bcave\b", r"لاكاب",
                        r"\bgerance libre\b", r"\bplateau bureau\b"]
PRO_USAGE = [r"\b(?:a )?usage (?:de )?(?:bureau|professionnel|commercial)\b", r"\bplateau bureau\b"]
NOT_REAL_ESTATE = [r"صباغ[ةه]", r"\bpeintres?\b", r"\bpeinture\b", r"\bplombiers?\b", r"\belectriciens?\b",
                   r"\bmenuisiers?\b", r"نجار", r"جبص", r"ترصيص", r"\bbricolage\b", r"\bdemenagements?\b",
                   r"\blits? superposes?\b", r"\bmatelas\b", r"\bcanapes?\b", r"\barmoires?\b"]
RAHN = [r"(?<!\w)(?:لل|ال)?رهن\b", r"\brahn\b", r"\brhen\b"]

_NOT_SALON = r"(?!\s*(?:\+|et|w|,|-|&)?\s*(?:salon|sejour|cuisine))"
ROOM_OFFER = [rf"^chambres?\b{_NOT_SALON}",
              r"\bchambres? (?:dans|en) (?:un |une |l')?(?:appartement|appart|colocation)\b",
              r"\bune chambre (?:dans|a louer dans|libre dans|disponible dans)\b",
              r"\bcherche (?:un |une |des |deux |2 )?colocataires?\b", r"\bplaces? (?:en|dans une?) colocation\b",
              r"\b(?:appartement|appart|logement) (?:a partager )?en colocation\b",
              r"\bbit f (?:chqa|che9a|chka|appart)", r"غرف[ةه] (?:في|ف) شق[ةه]", r"\broom for rent\b",
              r"\bshared (?:flat|apartment|room)\b"]
COLOC_WORDS = [r"\bcoloc(?:ation|ataires?)?\b"]
_N = r"(?:\d+|deux|trois|quatre|cinq|زوج|جوج|ثلاث)"
WHOLE_FLAT = (r"(?:\bappartements?\b|\bappart\b|\bappt?\b|شق[ةه]|\bchqa\b|\bche9a\b)"
              rf".{{0,40}}?(?:\b{_N} ?(?:chambres|pieces|ch|bit|غرف)\b)")
ROOM_WITHOUT_APARTMENT = [r"\bchambres? (?:a louer|meublee?s?|pour|disponibles?|libres?)\b",
                          r"\bbit (?:lil|l|li|lel)? ?kra\b", r"\bbit l ?talib", r"غرف[ةه]"]

_GREETING = r"(?:(?:bonjour|bonsoir|salam|salut|slm|hello|hi|السلام عليكم|سلام)\W*)?"
_SEEK = (r"(?:(?:je |on |nous )?(?:re)?cherch(?:e|ons|ent)?\b|looking for\b|searching for\b|كنقلب\w*|ابحث\b|نبحث\b"
         r"|bghit (?:nkri|chi)\b|bghina (?:nkriw|chi)\b|kan9elleb\w*|kanqalab\w*)")
_HOUSING = (r"(?:\bappartements?\b|\bappart\b|\bappt?\b|\bstudios?\b|\blogements?\b|\bchambres?\b|\bflat\b"
            r"|\bapartment\b|\bbedroom\b|\bhouse\b|\bmaison\b|شق[ةه]|غرف[ةه]|\bchqa\b|\bche9a\b|\bdar\b|\bbit\b|\bkra\b|\bnkri\b)")
WANTED = re.compile(rf"^{_GREETING}{_SEEK}(?!\s+(?:un |une |des |le |la )?(?:co)?(?:locataires?|acheteurs?|preneurs?)\b)"
                    rf".{{0,60}}?{_HOUSING}")
WANTED_ANYWHERE = [r"\bdemande de location\b", r"\b(?:j'?\s?ai )?besoin d['\s]?un (?:appartement|appart|studio|logement)\b", r"\bje (?:veux|voudrais|souhaite|cherche a) louer\b",
                   r"\bnous (?:voulons|souhaitons|cherchons a) louer\b", r"\bbudget(?: max(?:imum)?)? ?: ?\d",
                   r"\bproprietaires? de (?:bien vouloir )?me contacter\b", r"\bbghit nkri\b"]

SHORT_STRONG = [r"\blocations? (?:de )?vacances\b", r"\b(?:appartement|appart|studio)s? (?:de|pour (?:les )?)vacances\b(?! scolaires)",
                r"\bcourte duree\b", r"\blocations? saisonnieres?\b", r"\blocations? journalieres?\b",
                r"\b(?:location|louer|loue|kra|kira) (?:a )?la (?:nuit(?:ee?)?|journee)\b",
                r"\b(?:pour|par|location) (?:le |un |les )?week-?ends?\b", r"\bairbnb\b", r"\bshort[- ]term\b",
                r"\bholiday (?:rental|let|apartment)\b", r"\bvacation rental\b",
                r"(?<!\w)(?:لل|ال)?(?:كراء|ايجار) (?:ال)?(?:يومي|لليل[ةه])"]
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


OTHER_CITIES = [
    ("Rabat", [r"\brabat\b", r"الرباط", r"\brbat\b"]),
    ("Salé", [r"\bsale\b", r"\bsla\b", r"(?<!\w)ب?سلا\b", r"\bsala (?:al |el )?jadida\b"]),
    ("Temara", [r"\bt(?:e)?mara\b", r"(?<![^\W\d_])(?:ال|بال|فال|[بلف])?تمار[ةه](?!\w)"]),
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
    ("Fès", [r"(?<!bab )\bfe[sz]\b", r"(?<!باب )(?<!\w)[بلف]?فاس\b"]),
    ("Agadir", [r"\bagadir\b", r"(?<!\w)[بلف]?اكادير"]),
    ("Meknès", [r"\bmeknes\b", r"(?<!\w)[بلف]?مكناس"]),
    ("Tétouan", [r"\btetou?an\b", r"(?<!\w)[بلف]?تطوان"]),
    ("Oujda", [r"\boujda\b", r"(?<!\w)[بلف]?وجد[ةه]\b"]),
    ("El Jadida", [r"(?<!sala )(?<!sale )(?<!sla )\b(?:el|al)[ -]?jadida\b", r"(?<!\w)بالجديد[ةه]\b",
                   r"(?:\bفي|مدين[ةه]) الجديد[ةه]\b"]),
]
RABAT_DISTRICTS = [("Agdal", r"\bagdal\b|اكدال"), ("Hay Riad", r"\bhay riad\b|حي الرياض"), ("Hassan", r"\bhassan\b|حسان"),
                   ("Océan", r"\bocean\b|المحيط"), ("Souissi", r"\bsouissi\b|السويسي"), ("Médina", r"\bmedina\b|المدين[ةه]"),
                   ("Akkari", r"\bakkari\b|العكاري"), ("Yacoub El Mansour", r"\byacoub el mansour\b|يعقوب المنصور")]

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

AREA_PLACES: dict[str, dict[str, list[tuple[str, str]]]] = {
    "sala-al-jadida": {
        "inside": [],
        "outside": _SALE_NEIGHBOURS + [
            ("Sidi Taibi", r"\bsidi taibi\b|سيدي الطيبي"), ("Bouknadel", r"\bbouknadel\b|بوقنادل"),
        ],
    },
    "kenitra": {
        "inside": [
            ("Bir Rami", r"\bbir (?:rami|errami)\b|بئر الرامي|بير الرامي"), ("Ouled Oujih", r"\bou?led ou?jih\b|اولاد اوجيه"),
            ("Saknia", r"\bsaknia\b|الساكني[ةه]"), ("Mimosas", r"\bmimosas?\b|الميموزا"),
            ("Maamora", r"\bmaa?mora\b|المعمور[ةه]"), ("Val Fleuri", r"\bval fleuri\b|فال فلوري"),
            ("Khabazat", r"\bkhabb?azat\b|الخبازات"), ("La Cigogne", r"\bla cigogne\b|لاسيگون|لاسيكون"),
            ("Assam", r"\bassam\b|عصام"), ("Fouarat", r"\bfouarat\b|الفوارات"),
            ("Ouled Arfa", r"\bou?led arfa\b|اولاد عرف[ةه]"), ("Alliance", r"\balliance\b"),
        ],
        "outside": [("Sidi Taibi", r"\bsidi taibi\b|سيدي الطيبي")],
    },
    "rabat": {
        "inside": [(n, rf"(?<!residence )(?<!residences )(?<!immeuble )(?:{p})") for n, p in [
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
        "outside": [(f"Salé ({n})", p) for n, p in SALE_DISTRICTS] + [
            ("Ain Atiq", r"\bain (?:atiq|attiq|ateq)\b|عين عتيق"),
            ("Bouknadel", r"\b(?:sidi )?bouknadel\b|بوقنادل"),
        ],
    },
}

_RABAT_SHARED_WITH_TEMARA = {"Hay Nahda", "Hay El Fath"}


def _not_street(p: str) -> str:
    streets = ("avenue", "av", "boulevard", "bd", "rue", "residence", "immeuble")
    look = "".join(f"(?<!{w} )(?<!{w} al )(?<!{w} el )" for w in streets)
    return rf"{look}(?:{p})"


TEMARA_DISTRICTS = [(n, _not_street(p)) for n, p in [
    ("Massira", r"\b(?:hay |quartier )?(?:al |el )?massira (?:[123]|i{1,3})\b|المسير[ةه] [123]"),
    ("Wifak", r"\b(?:hay )?(?:al |el )?wifa[kq]\b|حي الوفاق"),
    ("Oulad Mtaa", r"\bou?l[ae]?d m'?t?a+\b|اولاد مطاع"),
    ("Maghrib Arabi", r"\bhay (?:al |el )?maghr[ie]b (?:al |el )?arab[ie]\b|حي المغرب العربي"),
]]

AREA_PLACES["rabat"]["outside"] += [(f"Témara ({n})", p) for n, p in TEMARA_DISTRICTS]

AREA_PLACES["temara"] = {
    "inside": TEMARA_DISTRICTS,
    "outside": [(f"Rabat ({n})", p) for n, p in AREA_PLACES["rabat"]["inside"] if n not in _RABAT_SHARED_WITH_TEMARA]
    + [(f"Salé ({n})", p) for n, p in SALE_DISTRICTS] + [
        ("Ain Atiq", r"\bain (?:atiq|attiq|ateq)\b|عين عتيق"),
    ],
}

_LANDMARK_AREAS = {"rabat", "temara"}
_AREA_NOISE = {"temara": re.compile(r"\bskhirat[\s-]+temara\b|الصخيرات[\s-]+تمار[ةه]")}
_LANDMARK_EXTRA = {"temara": (re.compile(r"\bentre\b"), re.compile(r"(?:station balneaire|plage|plages)\s+(?:de |d'?)?$"))}

_NEAR = re.compile(r"\b(?:proche|pres|a cote|cote|direction|route|vers|min(?:utes?)?|km|loin|acces|minutes|heures?|\d+ ?h)\b"
                   r"|قرب|قريب|بجانب|على بعد|دقيق[ةه]|دقائق|كلم|طريق|شارع")
_CLAUSE_END = re.compile(r"[.;!?\n•|]")
_PLACE_NAMED_AFTER_CITY = re.compile(r"(?:\buir|universite internationale|aeroport|airport|universite|gare)\s+(?:de |du |d'?)?$")
_REGION = re.compile(r"\brabat[\s-]+sale(?:[\s-]+(?:zemmour[\s-]+zaer|kenitra))?\b|الرباط[\s-]+سلا(?:[\s-]+القنيطر[ةه])?")


def _alias_regex(aliases: tuple[str, ...]) -> re.Pattern | None:
    alts = sorted({normalize(a) for a in aliases}, key=len, reverse=True)
    if not alts:
        return None
    return re.compile("|".join(r"[\s-]*".join(map(re.escape, a.split())) for a in alts))


_ALIAS_CACHE: dict[str, re.Pattern | None] = {}


def _area_alias(slug: str) -> re.Pattern | None:
    if slug not in _ALIAS_CACHE:
        area = config.AREAS.get(slug)
        _ALIAS_CACHE[slug] = _alias_regex(area.aliases + (area.label,)) if area else None
    return _ALIAS_CACHE[slug]


def _named(patterns: list[tuple[str, str | list[str]]], text: str) -> str | None:
    for name, pats in patterns:
        for p in [pats] if isinstance(pats, str) else pats:
            for m in re.finditer(p, text):
                before = text[max(0, m.start() - 70) : m.start()]
                clause = _CLAUSE_END.split(before)[-1]
                if _NEAR.search(clause) or _PLACE_NAMED_AFTER_CITY.search(before[-40:]):
                    continue
                return name
    return None


class _Inside:
    pass


_INSIDE = _Inside()
_AreaFinding = str | _Inside | None


def _own_area_pattern(alias: re.Pattern) -> str:
    return rf"(?<!\w)(?:{alias.pattern})(?!\w)"


@dataclass(frozen=True)
class _AreaEvidence:
    area: config.Area
    alias: re.Pattern
    places: dict[str, list]
    own_text: str
    text: str
    hood: str
    city: str | None
    other_cities: list[tuple[str, str | list[str]]]

    @property
    def whole_city(self) -> bool:
        return self.area.scope == "city"

    def located(self, place: str) -> str:
        if place == "Rabat":
            d = _named(RABAT_DISTRICTS, self.text)
            place = f"Rabat ({d})" if d else place
        elif place == "Salé":
            d = _named(SALE_DISTRICTS, self.text)
            place = f"Salé ({d})" if d else place
        if self.whole_city:
            return f"Located in {place}, outside {self.area.label} city"
        return f"Located in {place}, not {self.area.label}"

    def located_at_place(self, place: str) -> str:
        if self.whole_city:
            return self.located(place)
        return f"Located in {place} ({self.area.city}), not {self.area.label}"


def _area_evidence(l: RawListing) -> _AreaEvidence | None:
    area = config.AREAS.get(l.area)
    alias = _area_alias(l.area)
    if area is None or alias is None:
        return None
    text = normalize(f"{l.title or ''} {l.description or ''}")
    if l.area in _AREA_NOISE:
        text = _AREA_NOISE[l.area].sub(" ", text)
    if l.area in _LANDMARK_AREAS:
        text = _REGION.sub(" ", text)
        if l.area in _LANDMARK_EXTRA:
            clause_word, prefix = _LANDMARK_EXTRA[l.area]
            for m in re.finditer(_own_area_pattern(alias), text):
                before = text[max(0, m.start() - 70) : m.start()]
                if clause_word.search(_CLAUSE_END.split(before)[-1]) or prefix.search(before[-40:]):
                    text = text[: m.start()] + " " * (m.end() - m.start()) + text[m.end() :]
    home = normalize(area.city)
    own_names = " | ".join(normalize(x) for x in area.aliases + (area.label,))
    others = [(n, p) for n, p in OTHER_CITIES
              if normalize(n) != home and not alias.search(normalize(n)) and normalize(n) not in own_names]
    return _AreaEvidence(
        area=area,
        alias=alias,
        places=AREA_PLACES.get(l.area, {"inside": [], "outside": []}),
        own_text=text,
        text=_REGION.sub(" ", text),
        hood=normalize(l.neighbourhood or ""),
        city=l.city,
        other_cities=others,
    )


def _text_names_own_area(e: _AreaEvidence) -> _AreaFinding:
    if e.area.slug in _LANDMARK_AREAS:
        named = _named([(e.area.label, _own_area_pattern(e.alias))], e.own_text)
    else:
        named = e.alias.search(e.own_text)
    return _INSIDE if named else None


def _text_names_inside_place(e: _AreaEvidence) -> _AreaFinding:
    return _INSIDE if e.whole_city and _named(e.places["inside"], e.text) else None


def _text_names_other_city(e: _AreaEvidence) -> _AreaFinding:
    city = _named(e.other_cities, e.text)
    return e.located(city) if city else None


def _neighbourhood_field(e: _AreaEvidence) -> _AreaFinding:
    if not e.hood:
        return None
    if e.alias.search(e.hood) or (e.whole_city and _named(e.places["inside"], e.hood)):
        return _INSIDE
    city = _named(e.other_cities, e.hood)
    if city:
        return e.located(city)
    place = _named(e.places["outside"], e.hood)
    return e.located_at_place(place) if place else None


def _city_field(e: _AreaEvidence) -> _AreaFinding:
    if not e.city:
        return None
    city = normalize(e.city)
    if city == normalize(e.area.city) or e.alias.search(city):
        return None
    return e.located(next((n for n, _ in OTHER_CITIES if normalize(n) == city), e.city))


def _text_names_outside_place(e: _AreaEvidence) -> _AreaFinding:
    place = _named(e.places["outside"], e.text)
    return e.located_at_place(place) if place else None


_AREA_EVIDENCE_IN_ORDER: tuple[Callable[[_AreaEvidence], _AreaFinding], ...] = (
    _text_names_own_area,
    _text_names_inside_place,
    _text_names_other_city,
    _neighbourhood_field,
    _city_field,
    _text_names_outside_place,
)


def out_of_area_reason(l: RawListing) -> str | None:
    e = _area_evidence(l)
    if e is None:
        return None
    for check in _AREA_EVIDENCE_IN_ORDER:
        finding = check(e)
        if finding is not None:
            return None if finding is _INSIDE else finding
    return None


_STUDIO = re.compile(r"\bstudios?\b|ستوديو|استوديو|\bgarconnieres?\b|كارسونير")
_F_TYPE = re.compile(r"\b(?:type )?f([1-6])\b")


def rooms_hint(l: RawListing) -> int | None:
    if l.bedrooms is not None or l.rooms_pieces is not None:
        return None
    t = normalize(l.title or "")
    if _STUDIO.search(t):
        return 0
    found = {int(n) for n in _F_TYPE.findall(t)}
    return max(found.pop() - 1, 0) if len(found) == 1 else None


def _in_monthly_band(p: int | None) -> bool:
    return p is not None and MONTHLY_MIN <= p <= MONTHLY_MAX


BAD_PRICE_MAX = 1_000


@dataclass
class _Listing:
    source: RawListing
    title: str
    raw_title: str
    desc: str
    text: str
    price: int | None
    period: str | None
    text_price: int | None
    from_millions: bool
    has_apartment: bool
    monthly_word: str | None
    sale_word: str | None
    notes: list[str]

    @classmethod
    def read(cls, l: RawListing) -> _Listing:
        title = normalize(" ".join(filter(None, [l.title, l.property_type])))
        desc = normalize(l.description or "")
        text = f"{title} {desc}".strip()
        price, period = l.price_mad, l.price_period
        text_price = None
        hint = extract_price_hint(f"{l.title or ''} {l.description or ''}")
        if hint:
            amount, hint_period = hint
            if (price is None or price < DAILY_MIN) and amount >= DAILY_MIN:
                price, text_price = amount, amount
                period = period or hint_period
            elif period is None and abs(amount - price) <= PRICE_MATCH * max(amount, price):
                period = hint_period
        notes: list[str] = []
        if price is not None and price < DAILY_MIN:
            # Facebook often shows truncated prices ("15", "58" for 15 000 / 58 000): never a signal on its own
            notes.append(f"Price {_fmt(price)} MAD ignored: too low to be a real rent (likely truncated)")
            price = None
        hint_rooms = rooms_hint(l)
        if hint_rooms == 0:
            notes.append("Studio: counted as 0 bedrooms for the rooms filter")
        elif hint_rooms is not None:
            notes.append(f"Type F{hint_rooms + 1}: counted as {hint_rooms} bedrooms for the rooms filter")
        return cls(
            source=l,
            title=title,
            raw_title=normalize(l.title or ""),
            desc=desc,
            text=text,
            price=price,
            period=period,
            text_price=text_price,
            from_millions=text_price is not None and hint is not None and hint[1] == "total",
            has_apartment=_find(APARTMENT, title) is not None,
            monthly_word=_find(MONTHLY_STRONG, text) or ("per month" if period == "month" else None),
            sale_word=_find(SALE, text),
            notes=notes,
        )


def _wanted(x: _Listing) -> Classification | None:
    for part, where in ((x.raw_title, "title"), (x.desc[:120], "description")):
        m = WANTED.search(part)
        if m:
            return Classification("wanted", [f'Wanted ad, someone looking for a flat. The {where} starts "{m.group(0)[:60]}"'])
    w = _find(WANTED_ANYWHERE, x.text)
    if w:
        return Classification("wanted", [f'Wanted ad, someone looking for a flat. It says "{w}"'])
    return None


def _house_or_villa(x: _Listing) -> Classification | None:
    w = _find(HOUSE, x.title)
    if w and not x.has_apartment and not re.search(FLOOR_OF_HOUSE, x.title):
        return Classification("house_villa", [f'House/villa, not an apartment: title says "{w}"'])
    return None


def _not_housing(x: _Listing) -> Classification | None:
    w = _find(PRO_USAGE, x.raw_title)
    if w:
        return Classification("not_apartment", [f'Not housing: title says "{w}"'])
    if _find(APARTMENT, x.raw_title) is not None:
        return None
    w = _find(NON_HOUSING_PROPERTY, x.raw_title)
    if w:
        return Classification("not_apartment", [f'Not an apartment: title says "{w}"'])
    w = _find(NOT_REAL_ESTATE, x.raw_title)
    if w:
        return Classification("not_apartment", [f'Not a property listing (service or furniture): title says "{w}"'])
    return None


def _out_of_area(x: _Listing) -> Classification | None:
    reason = out_of_area_reason(x.source)
    return Classification("out_of_area", [reason]) if reason else None


def _room_or_shared(x: _Listing) -> Classification | None:
    w = _find(ROOM_OFFER[:1], x.title) or _find(ROOM_OFFER[1:], x.text)
    if w:
        return Classification("room_or_shared", [f'Single room offered: mentions "{w}"'])
    w = _find(COLOC_WORDS, x.text)
    if w:
        if x.has_apartment or re.search(WHOLE_FLAT, x.text):
            x.notes.append(f'Mentions "{w}" but offers a whole apartment')
        else:
            return Classification("room_or_shared", [f'Room or colocation: mentions "{w}"'])
    if not x.has_apartment:
        w = _find(ROOM_WITHOUT_APARTMENT, x.title)
        if w:
            return Classification("room_or_shared", [f'Single room, not a whole apartment: title says "{w}"'])
    return None


def _rahn(x: _Listing) -> Classification | None:
    w = _find(RAHN, x.text)
    if w:
        return Classification("unknown", [f'Rahn (pledge lease), not a standard monthly rent: mentions "{w}"'] + x.notes)
    return None


def _short_term_reason(x: _Listing) -> str | None:
    if x.period in ("day", "week"):
        return f"Short-term: price is per {'night/day' if x.period == 'day' else 'week'}"
    if (w := _find(SHORT_STRONG, x.text)):
        return f'Short-term rental: mentions "{w}"'
    if (w := _find(SHORT_PER_UNIT, x.text)):
        if not _in_monthly_band(x.price):
            return f'Short-term rental: priced "{w}"'
        x.notes.append(f'Note: mentions "{w}", ignored because {_fmt(x.price)} MAD is a monthly-sized price')
    if (x.price is not None and DAILY_MIN <= x.price < NIGHTLY_MAX
            and not x.monthly_word and not x.sale_word):
        return (f"Short-term: {_fmt(x.price)} MAD looks like a nightly rate "
                f"({_fmt(DAILY_MIN)}–{_fmt(NIGHTLY_MAX)}) and nothing says per month")
    return None


def _short_term(x: _Listing) -> Classification | None:
    reason = _short_term_reason(x)
    if not reason:
        return None
    if x.monthly_word and x.period not in ("day", "week") and _in_monthly_band(x.price):
        return Classification("rental_monthly", [
            f'Monthly rental: mentions "{x.monthly_word}" and {_fmt(x.price)} MAD fits a monthly rent',
            f"Note: also offered short-term ({reason.split(': ', 1)[1]})",
        ] + x.notes)
    return Classification("short_term", [reason] + [n for n in x.notes if n.startswith("Price")])


def _sale(x: _Listing) -> Classification | None:
    if x.price is not None and x.period != "month":
        src = ""
        if x.from_millions:
            m = _MILLIONS.search(x.text)
            src = f' (text says "{m.group(0)}")' if m else " (written in the text)"
        elif x.text_price is not None:
            src = " (written in the text)"
        if x.price >= SALE_MIN:
            return Classification("sale", [f"Sale: price {_fmt(x.price)} MAD is sale-sized (≥ {_fmt(SALE_MIN)}){src}"])
        if x.price >= SALE_LIKELY_MIN or x.from_millions:
            return Classification("sale", [f"Sale: {_fmt(x.price)} MAD is far above any monthly rent{src}"])
    w = x.sale_word
    if w:
        rent_w = _find(RENTAL, x.text)
        weak = re.fullmatch(r"titre foncier|credit.*bancaire", w) is not None
        if not (rent_w and (weak or _in_monthly_band(x.price))):
            return Classification("sale", [f'For sale: mentions "{w}"'])
    return None


def _bad_price(x: _Listing) -> Classification | None:
    shown = x.price if x.price is not None else x.source.price_mad
    if shown is not None and shown < BAD_PRICE_MAX:
        return Classification("bad_price", [
            f"Unrealistic price: {_fmt(shown)} MAD (under {_fmt(BAD_PRICE_MAX)}) and no real rent in the text"])
    return None


def _monthly_or_unknown(x: _Listing) -> Classification:
    price, period, notes = x.price, x.period, x.notes
    reasons = []
    w = _find(RENTAL, x.text)
    if w:
        reasons.append(f'Rental: mentions "{w}"')
    if _in_monthly_band(price):
        reasons.append(f"Price {_fmt(price)} MAD fits a monthly rent ({_fmt(MONTHLY_MIN)}–{_fmt(MONTHLY_MAX)})")
    elif period == "month":
        reasons.append("Price is stated per month")
    if reasons:
        if price is not None and price < MONTHLY_MIN and x.monthly_word:
            return Classification("rental_monthly", reasons + [
                f'Says "{x.monthly_word}"; {_fmt(price)} MAD is unusually low. Check the price.'] + notes)
        if price is not None and not _in_monthly_band(price) and period != "month":
            if price > MONTHLY_MAX:
                return Classification("unknown", reasons + [f"But {_fmt(price)} MAD is unusual for a monthly rent"] + notes)
            return Classification("unknown", reasons + [
                f"But {_fmt(price)} MAD is between nightly and monthly rates. Check the listing."] + notes)
        return Classification("rental_monthly", reasons + notes)
    if price is not None:
        return Classification("unknown", [f"No rental/sale wording and {_fmt(price)} MAD fits no price band"] + notes)
    return Classification("unknown", ["No rental/sale wording and no usable price"])


_STAGES_IN_PRECEDENCE: tuple[Callable[[_Listing], Classification | None], ...] = (
    _wanted,
    _house_or_villa,
    _not_housing,
    _out_of_area,
    _room_or_shared,
    _rahn,
    _short_term,
    _sale,
    _bad_price,
)


def classify(l: RawListing) -> Classification:
    x = _Listing.read(l)
    for stage in _STAGES_IN_PRECEDENCE:
        result = stage(x)
        if result is not None:
            return result
    return _monthly_or_unknown(x)
