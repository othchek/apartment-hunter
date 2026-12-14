import pytest

from hunter.classify import classify, extract_price_hint, normalize, rooms_hint
from hunter.models import RawListing


def L(title, price=None, description=None, period=None, property_type=None):
    return RawListing(
        source="avito",
        source_id="x",
        area="sala-al-jadida",
        url="https://example.test/x",
        title=title,
        description=description,
        price_mad=price,
        price_period=period,
        property_type=property_type,
    )


CASES = [
    # --- monthly rentals: French ---
    ("Appartement 2 chambres à louer Sala Al Jadida", 4500, None, "rental_monthly"),
    ("Appartement à louer", 3800, None, "rental_monthly"),
    ("Location appartement 3 pièces", None, "Loyer 4000 dh par mois", "rental_monthly"),
    ("Bel appartement meublé à louer longue durée", 6000, "Pas de location courte durée.", "rental_monthly"),
    ("Appartement à louer 2 chambres", 4000, "Colocation non acceptée, famille uniquement", "rental_monthly"),
    ("Appartement à louer Hay Riad", 7000, None, "rental_monthly"),
    ("Appartement 3 chambres à louer", 4500, "Pour famille, pas de location à la nuit", "rental_monthly"),
    ("Appartement à louer", 4000, "Pas de location à la journée ni de colocation", "rental_monthly"),
    ("Appartement résidence Dar Essalam à louer", 4200, None, "rental_monthly"),
    ("Étage de villa à louer Sala Al Jadida", 5000, None, "rental_monthly"),
    ("Studio meublé", 2500, "Disponible, 2500dh/mois", "rental_monthly"),
    ("APPARTEMENT A LOUER", None, "prix 5 000 DH / mois", "rental_monthly"),
    ("Appartement", 4500, None, "rental_monthly"),  # price alone fits monthly band
    ("Appartement", 3000, None, "rental_monthly"),
    ("Appartement 2 chambres", 4500, None, "rental_monthly"),
    ("Appartement vide", 4000, None, "rental_monthly"),
    # --- monthly rentals: English ---
    ("2 bedroom flat for rent", 5000, None, "rental_monthly"),
    # --- monthly rentals: Arabic script ---
    ("شقة للكراء بسلا الجديدة", 3500, None, "rental_monthly"),
    ("شقة للإيجار", None, "الثمن 4000 درهم شهريا", "rental_monthly"),
    ("شقة مفروشة للكراء", 5000, None, "rental_monthly"),
    # --- monthly rentals: Darija in Latin script ---
    ("Appart lil kra 3 bit", None, None, "rental_monthly"),
    ("chqa lkra f sala jadida", None, None, "rental_monthly"),
    ("Che9a lil kra 2 bit w salon", 3000, None, "rental_monthly"),
    ("appartement l kra", None, "4500dh f chhar", "rental_monthly"),
    # --- sales ---
    ("Appartement à louer", 950000, None, "sale"),
    ("Appartement à vendre 85 millions", None, None, "sale"),
    ("Appartement à vendre", None, None, "sale"),
    ("Appartement 90m² titre foncier", 750000, None, "sale"),
    ("شقة للبيع في سلا الجديدة", None, None, "sale"),
    ("Appart lil bi3 f Sala Jadida", None, None, "sale"),
    ("Appartement location", None, "prix: 85 millions négociable", "sale"),
    ("Apartment for sale", None, None, "sale"),
    ("Appartement", 620000, None, "sale"),
    ("شقة", None, "الثمن 70 مليون", "sale"),
    # --- short-term / daily ---
    ("Appartement meublé 350 dh la nuit", 350, None, "short_term"),
    ("Location vacances appart", None, None, "short_term"),
    ("Appartement à louer par jour", 400, None, "short_term"),
    ("Appartement meublé à louer", 500, None, "short_term"),  # nightly-sized price, no "mois"
    ("Appartement courte durée", None, None, "short_term"),
    ("Appartement meublé pour weekend", None, None, "short_term"),
    ("شقة مفروشة للكراء لليلة", 300, None, "short_term"),
    ("Appart meublé lil kra bel youm", None, None, "short_term"),
    # --- rooms / colocation ---
    ("Chambre en colocation pour étudiante", 1200, None, "room_or_shared"),
    ("Chambre meublée à louer", 1500, None, "room_or_shared"),
    ("Chambre dans un appartement à louer", 1800, None, "room_or_shared"),
    ("Coloc Sala Al Jadida", 1300, None, "room_or_shared"),
    ("غرفة للكراء", 1000, None, "room_or_shared"),
    ("bit lil kra l talib", 900, None, "room_or_shared"),
    # --- houses / villas ---
    ("Villa à louer Sala Al Jadida", 12000, None, "house_villa"),
    ("Maison à louer", 5000, None, "house_villa"),
    ("فيلا للكراء", 15000, None, "house_villa"),
    ("Dar lil kra f Sala Jadida", 3000, None, "house_villa"),
    ("دار للكراء", 2500, None, "house_villa"),
    # --- unknown ---
    ("Appartement", None, None, "unknown"),
    ("Appartement Sala Al Jadida", 60000, None, "unknown"),
]


@pytest.mark.parametrize("title,price,description,expected", CASES)
def test_classify_table(title, price, description, expected):
    c = classify(L(title, price, description))
    assert c.category == expected, (title, c.reasons)
    assert c.reasons and all(isinstance(r, str) and r for r in c.reasons)


def test_week_period_from_source_is_short_term():
    assert classify(L("Appartement à louer", 2000, period="week")).category == "short_term"


def test_day_period_from_source_is_short_term():
    assert classify(L("Appartement", 600, period="day")).category == "short_term"


def test_month_period_overrides_nightly_sized_price():
    # a cheap studio explicitly priced per month is still a monthly rental
    assert classify(L("Studio", 1400, period="month")).category == "rental_monthly"


def test_property_type_villa_is_house():
    assert classify(L("Bien à louer", 9000, property_type="Villas et Riads")).category == "house_villa"


def test_property_type_vacation_is_short_term():
    assert classify(L("Bel appart", None, property_type="Location de vacances")).category == "short_term"


def test_sale_reason_mentions_price():
    c = classify(L("Appartement à louer", 950000))
    assert any("950" in r for r in c.reasons)


def test_millions_reason_shows_converted_amount():
    c = classify(L("Appartement à vendre 85 millions"))
    assert any("850 000" in r for r in c.reasons)


def test_daily_and_monthly_both_offered_stays_visible():
    # "par jour ou par mois" — don't silently drop a possible monthly rental
    c = classify(L("Appartement meublé à louer par jour ou par mois", 6000))
    assert c.category == "rental_monthly"
    assert any("short" in r.lower() or "jour" in r.lower() for r in c.reasons)


# --- normalize ---

def test_normalize_strips_accents_and_case():
    assert normalize("  Appartement  À   LOUER Sala Éte ") == "appartement a louer sala ete"


def test_normalize_keeps_arabic_and_unifies_alef():
    assert normalize("شقة للإيجار") == "شقة للايجار"
    assert normalize("أَهلاً") == "اهلا"


# --- extract_price_hint ---

@pytest.mark.parametrize(
    "text,expected",
    [
        ("5000dh/mois", (5000, "month")),
        ("Loyer 4 500 DH par mois", (4500, "month")),
        ("prix 5.000 dhs / mois", (5000, "month")),
        ("350 dh la nuit", (350, "day")),
        ("400dh par jour", (400, "day")),
        ("prix: 85 millions", (850000, "total")),
        ("85,5 millions", (855000, "total")),
        ("1,2 million de dirhams", (1200000, "total")),
        ("الثمن 4000 درهم شهريا", (4000, "month")),
        ("300 درهم لليلة", (300, "day")),
        ("الثمن 70 مليون", (700000, "total")),
        ("4500dh f chhar", (4500, "month")),
        ("1500 dh la semaine", (1500, "week")),
        ("Prix 4500 DH", (4500, None)),
        ("3 chambres, 2ème étage, tel 0612345678", None),
        ("", None),
    ],
)
def test_extract_price_hint(text, expected):
    assert extract_price_hint(text) == expected


# --- final-review regressions -------------------------------------------------

@pytest.mark.parametrize(
    "description",
    [
        "Ensoleillé toute la journée, 3 chambres",          # C1: everyday phrases are not short-term signals
        "Visite possible le week-end",
        "Endroit calme la nuit",
        "Sécurité 24h/24, gardien la nuit",
        "idéal pour les vacances scolaires",
        "خدمة يومية",
        "Gardien b nhar",
        "Femme de ménage disponible 100 dh par jour",       # C2: a per-day amount about something else
        "Parking 20dh/jour à côté",
        "Pas pour la location courte durée",                # I2: negations
        "pas pour airbnb",
        "Interdit pour airbnb",
        "ne convient pas pour colocation",
        "non à la colocation",
        "ممنوع الكراء لليلة",
        "لا للكراء اليومي",
    ],
)
def test_real_monthly_rental_not_hidden_by_description(description):
    c = classify(L("Appartement à louer", 4000, description))
    assert c.category == "rental_monthly", c.reasons


@pytest.mark.parametrize(
    "title,price,description,expected",
    [
        ("Appartement à vendre non meublé", None, None, "sale"),                # I2: "non" after keyword ≠ negation
        ("Appartement à vendre non loin de la plage", None, None, "sale"),
        ("Colocation non fumeur", 1500, None, "room_or_shared"),
        ("Location vacances non meublée", None, None, "short_term"),
        ("Appartement à louer", None, "Syndic 200dh. Loyer 4000dh", "rental_monthly"),   # I1
        ("Appartement à louer", None, "Prix 3,500 DH", "rental_monthly"),
        ("Appartement à louer", None, "à titre indicatif, 3 chambres", "rental_monthly"),  # I3
        ("Appartement à louer, immeuble titré", None, None, "rental_monthly"),
        ("Appartement à louer", None, "Proche du centre de vente", "rental_monthly"),
        ("Vente appartement Sala Al Jadida", None, None, "sale"),
        ("Chambre + salon à louer", 2500, None, "rental_monthly"),             # I4
        ("Chambre salon cuisine à louer", 1800, None, "rental_monthly"),
        ("Logement social 14 millions", None, None, "sale"),                    # I5
        ("Appartement à louer", 140000, None, "sale"),
        ("Studio à louer", 1400, None, "unknown"),                              # between nightly and monthly bands
        ("Appartement meublé pour weekend", None, None, "short_term"),
        ("Location courte durée", 4000, None, "short_term"),
    ],
)
def test_review_regressions(title, price, description, expected):
    c = classify(L(title, price, description))
    assert c.category == expected, c.reasons


def test_text_millions_ignored_when_source_price_differs():
    c = classify(L("Appartement à louer", 4500, "Résidence de standing, projet de 2 millions"))
    assert c.category == "rental_monthly", c.reasons


def test_bogus_tiny_source_price_falls_back_to_text_millions():
    assert classify(L("Appartement", 85, "prix 85 millions")).category == "sale"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Syndic 200dh. Loyer 4000dh", (4000, None)),
        ("Prix 3,500 DH", (3500, None)),
        ("contact: 0661 234 567 dh", None),
        ("loyer 4500,00 dh", (4500, None)),
    ],
)
def test_extract_price_hint_review_cases(text, expected):
    assert extract_price_hint(text) == expected



# --- live-run fixes (supervisor fix 1) ------------------------------------------

UIR = ("Bel appartement de 2 chambres entièrement meublé, salon, cuisine équipée, à 5 min de l'UIR et de "
       "Technopolis. Parfait pour étudiants ou jeunes professionnels, possibilité colocataires.")


def test_whole_flat_mentioning_colocataires_is_rental():
    c = classify(L("Magnifique Apt 2 chambres - 5min UIR/technopolis", 6000, UIR))
    assert c.category == "rental_monthly", c.reasons
    assert any("whole apartment" in r for r in c.reasons)


@pytest.mark.parametrize(
    "title,description",
    [
        ("Appartement 3 chambres", "Je cherche colocataire pour une chambre libre"),
        ("Chambre à louer dans appartement", "Pour étudiante, tout inclus"),
        ("Appartement meublé", "Une chambre dans un appartement partagé, pour étudiant"),
        ("Place en colocation Sala Al Jadida", "Appartement 3 chambres, il reste une place"),
        ("Logement étudiant", "Chambre meublée à louer, colocation avec 2 étudiantes"),
    ],
)
def test_single_room_offers_still_room_or_shared(title, description):
    assert classify(L(title, 1500, description)).category == "room_or_shared"


@pytest.mark.parametrize(
    "text",
    [
        "Longue durée : 7 500 DH/mois. Courte durée : 8 500 DH/mois",
        "Courte durée : 8 500 DH/mois. Longue durée : 7 500 DH/mois",
        "Courte durée 350 dh la nuit, longue durée 7500 dh par mois",
    ],
)
def test_price_hint_prefers_long_term_monthly_figure(text):
    assert extract_price_hint(text) == (7500, "month")


def test_long_and_short_term_offer_without_price_stays_rental():
    c = classify(L("Appartement meublé Sala Al Jadida", None,
                   "Courte durée : 8 500 DH/mois. Longue durée : 7 500 DH/mois"))
    assert c.category == "rental_monthly", c.reasons


# --- wanted ads (supervisor ruling 2) -------------------------------------------

@pytest.mark.parametrize(
    "title,description",
    [
        ("Recherche studio vide à louer mensuellement à Salé", None),
        ("Je cherche un appartement à louer à Sala Al Jadida", "Budget 4000 dh"),
        ("Cherche appartement 2 chambres", None),
        ("On cherche appart meublé longue durée", None),
        ("Looking for a 2 bedroom apartment in Sala Al Jadida", None),
        ("كنقلب على شقة للكراء فسلا الجديدة", None),
        ("أبحث عن شقة للكراء", None),
        ("bghit nkri chi appartement f sala jadida", None),
        ("Location appartement", "Bonjour, je cherche un appartement 2 chambres à Sala Al Jadida, budget 5000 dh"),
        ("Recherche chambre ou studio pour étudiante", None),
    ],
)
def test_wanted_ads(title, description):
    c = classify(L(title, 4000, description))
    assert c.category == "wanted", c.reasons
    assert c.reasons


@pytest.mark.parametrize(
    "title,description,expected",
    [
        ("Appartement à louer", "Idéal pour qui cherche le calme, 2 chambres, salon", "rental_monthly"),
        ("Appartement meublé à louer", "Parfait pour ceux qui recherchent la tranquillité près de l'UIR", "rental_monthly"),
        ("Appartement dans quartier recherché", None, "rental_monthly"),
        ("Cherche locataire pour appartement 2 chambres", None, "rental_monthly"),
        ("Je cherche colocataire pour une chambre libre", None, "room_or_shared"),
        ("Appartement à louer", "3 chambres. Je recherche un locataire sérieux.", "rental_monthly"),
    ],
)
def test_not_wanted(title, description, expected):
    c = classify(L(title, 4000, description))
    assert c.category == expected, c.reasons


@pytest.mark.parametrize(
    "description",
    [
        "Voici l'annonce prête à l'emploi. Demande de location : petit appartement non meublé. Budget : 3000 MAD par mois.",
        "Annonce : je veux louer un petit appartement vide, paiements réguliers. Merci de me contacter.",
        "Texte : actuellement à Salé, je souhaite louer un studio. Je prie les propriétaires de bien vouloir me contacter.",
    ],
)
def test_wanted_ad_with_filler_opening(description):
    c = classify(L("Sla la Nouvelle", 3000, description))
    assert c.category == "wanted", c.reasons


def test_offer_mentioning_budget_word_is_not_wanted():
    c = classify(L("Appartement à louer", 3000, "Adapté à un petit budget étudiant, 2 chambres, contactez le propriétaire"))
    assert c.category == "rental_monthly", c.reasons


# --- live Facebook run (supervisor fix 2) ---------------------------------------

def FB(title, price=None, description=None, property_type=None):
    # These cases test wording/price rules on real Facebook titles (some from Rabat); an
    # unconfigured area slug keeps the out-of-area check out of the way.
    l = L(title, price, description, property_type=property_type)
    l.source, l.area = "facebook", "test-anywhere"
    return l


@pytest.mark.parametrize(
    "title,price,property_type",
    [
        ("Magasin commercial", 4500, None),
        ("Appartement à usage bureau 110m2", 6500, None),
        ("Appartement à louer pour usage professionnel", 5000, "Appartements, à louer"),
        ("كراج  كبير للكراء سلا حي الانبعاث قرب شريع حسان", None, None),
        ("☕️مقهى مسيرة و مجهزة للكراء في موقع  استراتيجي☕️", 120000, None),
        ("Comptoir Réception sur Mesure au Maroc", 1, None),
        ("معلم صباغة جميع ديكورات", 30, "Property to rent"),
        ("ديكورات صباغة عصرية آي آستفسار مرحبا", 25, None),
        ("محل تجاري للكراء بمساحة 16 متر مربع – مازة العيايدة، سلا", 2000, None),
        ("Garage avandre محل تجاري للبيع سلا", 16, None),
        ("كراج للبيع سلا الجديدة", 58, None),
        ("محال للبيع قصارياة الحمد18 الميترو", 45, None),
        ("Magasin à louer en gérance libre", 18000, None),
        ("Commerce en location", 1, None),
        ("À louer restaurant déjà équipé", 15000, None),
        ("مخزن للكراء بسلا الجديدة – مساحة 100 متر", 8500, None),
        ("لاكاب للكراء مساح 90 متر العنوان لعيايدة", 4000, None),
        ("Plateau bureau 110m2 deux façades à louer au médecin", None, None),
        ("Terrain à vendre Sala Al Jadida", 900000, None),
        ("بقعة أرضية للبيع", None, None),
        ("Dépôt à louer 200 m²", 6000, None),
        ("Lit superposé\nغرفة نوم طبقات لمساحة أكثر", None, None),
    ],
)
def test_not_apartment(title, price, property_type):
    c = classify(FB(title, price, property_type=property_type))
    assert c.category == "not_apartment", c.reasons


@pytest.mark.parametrize(
    "title,description",
    [
        ("Appartement à louer avec garage", "2 chambres, parking"),
        ("Appartement à louer", "Proche magasins, café et commerces, 2 chambres"),
        ("Appartement 3 chambres", "Bureau dans le salon, cuisine équipée"),
        ("شقة للكراء مع كراج", None),
        ("شقة للكراء في الطابق الأرضي", None),
    ],
)
def test_apartment_with_incidental_non_apartment_words(title, description):
    assert classify(L(title, 4500, description)).category == "rental_monthly"


def test_rahn_is_unknown_with_reason():
    c = classify(FB("شقة للرهن رباط"))
    assert c.category == "unknown"
    assert any("Rahn" in r for r in c.reasons)


def test_explicit_monthly_wording_with_tiny_price_is_bad_price():
    # user decision 2026-11-11: listings priced under 1 000 MAD are hidden as unrealistic,
    # even with monthly wording (it's not short_term either)
    c = classify(FB("شقق مفروشة للكراء الشهري بسلا - القرية قرب مستشفى مولاي عبد", 200))
    assert c.category == "bad_price", c.reasons


@pytest.mark.parametrize("price", [15, 35, 45, 58, 99])
def test_tiny_price_never_triggers_short_term(price):
    assert classify(FB("شقة للكراء سلا الجديدة", price)).category != "short_term"


def test_tiny_price_with_sale_wording_is_sale():
    assert classify(FB("شقة للبيع سلا الجديدة", 16)).category == "sale"


def test_sale_wording_beats_nightly_price_band():
    # "180" on Facebook = 180 000 truncated
    assert classify(FB("شقة للبيع مدينة الرباط العكاري (هوتة) 😍😍", 180)).category == "sale"


def test_misspelled_nuite_is_short_term():
    assert classify(FB("Location par nuite")).category == "short_term"


def test_arabic_ijar_daily_is_short_term():
    c = classify(FB("ستوديو فاخرة مفروشة للإيجار اليومي في الرباط", None))
    assert c.category == "short_term", c.reasons


def test_f3_is_an_apartment_not_a_riad():
    c = classify(FB("À louer F3 à Maha riad rabat", 4500))
    assert c.category == "rental_monthly", c.reasons


@pytest.mark.parametrize(
    "title,bedrooms,expected",
    [
        ("Studio à louer agdal", None, 0),
        ("ستوديو مفروش بالرباط الكورنيش", None, 0),
        ("استوديو للكراء", None, 0),
        ("Location garçonnière", None, 0),
        ("Appartement F3 à louer", None, 2),
        ("Studio à louer", 1, None),          # source already knows → no hint needed
        ("Appartement à louer", None, None),
        ("Apparemments neufs f2 f3 a louer", None, None),   # ambiguous
    ],
)
def test_rooms_hint(title, bedrooms, expected):
    l = FB(title, 3000)
    l.bedrooms = bedrooms
    assert rooms_hint(l) == expected


def test_studio_reason_mentions_zero_bedrooms():
    c = classify(FB("Studio à louer à côté de i9amat Assabah", 3000))
    assert any("0 bedrooms" in r for r in c.reasons)


# --- out of area (supervisor fix 4: Sala Al Jadida only) -------------------------

def AT(title, description=None, city=None, hood=None, source="facebook", price=4500):
    l = L(title, price, description)
    l.source, l.city, l.neighbourhood = source, city, hood
    return l


@pytest.mark.parametrize(
    "title,description,city,hood,where",
    [
        ("Appartement à louer agdal", None, "Rabat", None, "Rabat"),
        ("شقة للكراء في الرباط حي الرياض شارع النخيل", None, "Rabat", None, "Rabat"),
        ("Jolie appartement à louer meublé médina Rabat", None, "Rabat", None, "Rabat"),
        ("Appartement à louer Témara", None, "Témara", None, "Temara"),
        ("Appartement à louer", None, "Kénitra", None, "Kenitra"),
        ("Appartement à louer à Tabriquet", None, "Salé", None, "Tabriquet"),
        ("شقة للكراء سلا بطانة", None, "Salé", None, "Bettana"),
        ("Appartement à louer Hay Salam Salé", None, "Salé", None, "Hay Salam"),
        ("شقة للكراء العيايدة سلا", None, "Salé", None, "Laayayda"),
        ("Appartement à louer", "Situé à Sidi Moussa, Salé", "Salé", None, "Sidi Moussa"),
        ("شقق مفروشة للكراء بسلا - القرية", None, "Salé", None, "Karia"),
        ("Appartement à louer Bab Lamrissa", None, None, None, "Bab Lamrissa"),
        # no city field, but the text clearly names another city
        ("Appartement à louer à Rabat Agdal", None, None, None, "Rabat"),
        # Avito search-sector neighbourhood, but the text clearly says another city
        ("Appartement à louer à Kénitra centre", None, "Salé", "Sala El Jadida", "Kenitra"),
    ],
)
def test_out_of_area(title, description, city, hood, where):
    c = classify(AT(title, description, city, hood))
    assert c.category == "out_of_area", c.reasons
    assert "not Sala Al Jadida" in c.reasons[0]
    assert normalize(where) in normalize(c.reasons[0])


@pytest.mark.parametrize(
    "title,description,city,hood,source",
    [
        ("Appartement à louer", None, "Salé", None, "facebook"),                       # Salé, no district: unknown → keep
        ("Appartement à louer", None, None, None, "facebook"),                         # no location at all
        ("Appartement à louer Sala Al Jadida", None, "Rabat", None, "facebook"),       # alias in title wins over city
        ("Appartement meublé Rabat Salé al jadida", None, "Rabat", None, "facebook"),
        ("شقة للكراء سلا الجديدة", None, "Rabat", None, "facebook"),
        ("Appartement à louer", "Résidence à Sala El Jadida, proche Tabriquet", "Salé", None, "facebook"),
        ("Appartement à louer", None, "Rabat", "Sala El Jadida", "facebook"),          # neighbourhood alias
        ("Appartement à louer", "À 15 min de Rabat, proche tramway", "Salé", "Sala El Jadida", "avito"),
        ("Appartement à louer", "Proche de la gare de Tabriquet", "Salé", "Sala El Jadida", "avito"),
        ("Appartement à louer près de Technopolis", None, "Salé", "Sala El Jadida", "avito"),
        ("Appartement à louer Hay Karima", None, "Salé", None, "facebook"),           # neutral districts
        ("Appartement à louer Hay Rahma", None, "Salé", None, "facebook"),
        ("Appartement à louer salajadida", None, "Rabat", None, "facebook"),           # glued spelling
        ("Appartement à louer Sala la Nouvelle", None, "Rabat", None, "facebook"),
    ],
)
def test_not_out_of_area(title, description, city, hood, source):
    c = classify(AT(title, description, city, hood, source))
    assert c.category != "out_of_area", c.reasons


def test_out_of_area_reason_names_rabat_district():
    c = classify(AT("Appartement à louer agdal", None, "Rabat"))
    assert c.reasons[0].startswith("Located in Rabat (Agdal), not Sala Al Jadida"), c.reasons


def test_unknown_area_slug_never_out_of_area():
    l = AT("Appartement à louer agdal", None, "Rabat")
    l.area = "somewhere-else"
    assert classify(l).category != "out_of_area"


def test_not_apartment_wins_over_out_of_area():
    assert classify(AT("Magasin à louer agdal", None, "Rabat")).category == "not_apartment"


@pytest.mark.parametrize(
    "description",
    [
        "Situé à côté de la rocade et à 10 minutes de Technopolis et du centre-ville de Rabat. Un logement agréable.",
        "Résidence calme. À 10 min à pieds de Technopolis et de l'UIR de Rabat. À 10 min en voiture de l'aéroport de Rabat.",
        "Proche de l'Université Internationale de Rabat",
        "Région Rabat-Salé-Kénitra, résidence fermée",
    ],
)
def test_institutions_and_distances_do_not_place_listing_in_rabat(description):
    c = classify(AT("Appartement à louer", description, "Salé", "Sala El Jadida", "avito"))
    assert c.category == "rental_monthly", c.reasons


def test_besoin_d_un_appartement_is_wanted():
    c = classify(AT("Appartement à louer 1 m² à Salé", "Besoin d'un appartement à louer Rabat Salé Kwass Kénitra",
                    "Salé", "Sala El Jadida", "avito"))
    assert c.category == "wanted", c.reasons


# --- supervisor final review (fix 5) ---------------------------------------------

@pytest.mark.parametrize(
    "title,price,description",
    [
        ("Appartement à louer 3 chambres", None, "Loyer 4000 dh. Femme de ménage disponible 100 dh par jour"),
        ("Appartement à louer 3 chambres", 40, "Loyer 4000 dh. Femme de ménage disponible 100 dh par jour"),
        ("Appartement à louer 3 chambres", None, "3800 dh charges comprises, parking 30 dh par jour"),
        ("Appartement à louer", None, "Titre foncier, 2 chambres, ascenseur"),
    ],
)
def test_review5_real_rentals_not_hidden(title, price, description):
    c = classify(L(title, price, description))
    assert c.category == "rental_monthly", c.reasons


def test_titre_foncier_alone_still_sale():
    assert classify(L("Appartement titre foncier", None, None)).category == "sale"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Loyer 4000 dh. Femme de ménage disponible 100 dh par jour", (4000, None)),
        ("3800 dh charges comprises, parking 30 dh par jour", (3800, None)),
        ("frais d'agence 2000 dh, loyer 4000", (4000, None)),
        ("caution 7000 dh, loyer 3500", (3500, None)),
        ("Avance 2 mois 9000 dh. Prix 4500 dh", (4500, None)),
        ("Loyer: 5000", (5000, None)),
        ("350 dh la nuit", (350, "day")),                       # unchanged: a real nightly price
        ("Loyer 4000 dh par mois, ménage 100 dh par jour", (4000, "month")),
    ],
)
def test_review5_price_hint(text, expected):
    assert extract_price_hint(text) == expected


# --- Kénitra (whole-city area, supervisor fix 7) ----------------------------------

def KT(title, description=None, city="Kénitra", hood=None, source="facebook", price=4000):
    l = AT(title, description, city, hood, source, price)
    l.area = "kenitra"
    return l


@pytest.mark.parametrize(
    "title,description,city,hood",
    [
        ("Appartement à louer Bir Rami", None, "Kénitra", None),
        ("Appartement à louer", None, "Kénitra", "Bir Rami"),
        ("شقة للكراء بئر الرامي", None, "Kénitra", None),
        ("Appartement à louer Ouled Oujih 2 chambres", None, None, None),
        ("Appartement à louer Val Fleuri", None, "Kénitra", None),
        ("Appartement à louer quartier Mimosas", None, "Kénitra", None),
        ("Appartement à louer La Cigogne", None, None, None),
        ("Appartement à louer", None, "Kénitra", None),                    # whole city: no district needed
        ("Appartement à louer", None, None, None),                         # unknown location: keep
        ("Appartement à louer à Kénitra", None, "Rabat", None),           # alias wins over city field
        ("Appartement à louer", "À 30 min de Rabat, proche autoroute", "Kénitra", None),
        ("Appartement à louer Maamora", "Proche de la gare Kénitra ville", None, None),
    ],
)
def test_kenitra_in_area(title, description, city, hood):
    c = classify(KT(title, description, city, hood))
    assert c.category == "rental_monthly", c.reasons


@pytest.mark.parametrize(
    "title,description,city,where",
    [
        ("Appartement à louer agdal", None, "Rabat", "Rabat"),
        ("Appartement à louer", None, "Rabat", "Rabat"),
        ("Appartement à louer Sala Al Jadida", None, "Salé", "Sal"),
        ("Appartement à louer", None, "Salé", "Sal"),
        ("Appartement à louer Sidi Slimane", None, None, "Sidi Slimane"),
        ("Appartement à louer", None, "Sidi Kacem", "Sidi Kacem"),
        ("Appartement à louer Mehdia plage", None, None, "Mehdia"),
        ("Appartement à louer", None, "Mehdia", "Mehdia"),
        ("Appartement à louer Sidi Taibi", None, None, "Sidi Taibi"),
    ],
)
def test_kenitra_out_of_area(title, description, city, where):
    c = classify(KT(title, description, city))
    assert c.category == "out_of_area", c.reasons
    assert where in c.reasons[0] and "outside Kénitra city" in c.reasons[0], c.reasons


def test_mehdia_reason_wording():
    c = classify(KT("Appartement à louer Mehdia plage"))
    assert c.reasons[0] == "Located in Mehdia, outside Kénitra city"


def test_sala_area_kenitra_listing_still_out_of_area():
    c = classify(AT("Appartement à louer Bir Rami", None, "Kénitra"))
    assert c.category == "out_of_area" and "not Sala Al Jadida" in c.reasons[0], c.reasons


def test_sala_row_unchanged_by_kenitra():
    assert classify(AT("Appartement à louer", None, "Salé", "Sala El Jadida", "avito")).category == "rental_monthly"
    assert classify(AT("Appartement à louer à Tabriquet", None, "Salé")).category == "out_of_area"


@pytest.mark.parametrize("title", ["شقة الضحى طريق القنيطرة", "Appartement à louer route de Kénitra"])
def test_road_named_after_a_city_is_not_that_city(title):
    # "طريق القنيطرة" / "route de Kénitra" is a road in Salé, not a location in Kénitra
    assert classify(AT(title, None, "Salé")).category != "out_of_area"


# --- other Moroccan cities named in the text (whole-city areas) ---------------------

@pytest.mark.parametrize(
    "title,where",
    [
        ("شقة مفرشة للكراء بتجزئة الكولف بطنجة", "Tanger"),        # live Kénitra miss (city field says Kenitra)
        ("Appartement à louer à Tanger Malabata", "Tanger"),
        ("Appartement meublé Casablanca Maarif", "Casablanca"),
        ("شقة للكراء بالدار البيضاء", "Casablanca"),
        ("Appartement à louer Marrakech Guéliz", "Marrakech"),
        ("شقة للكراء في مراكش", "Marrakech"),
        ("Appartement à louer Fès", "Fès"),
        ("شقة للكراء بفاس", "Fès"),
        ("Appartement à louer Agadir", "Agadir"),
        ("شقة للكراء بأكادير", "Agadir"),
        ("Appartement à louer Meknès", "Meknès"),
        ("شقة للكراء مكناس", "Meknès"),
        ("Appartement à louer Tétouan", "Tétouan"),
        ("شقة للكراء تطوان", "Tétouan"),
        ("Appartement à louer Oujda", "Oujda"),
        ("شقة للكراء بوجدة", "Oujda"),
        ("Appartement à louer El Jadida", "El Jadida"),
        ("شقة للكراء بالجديدة", "El Jadida"),
        ("شقة للكراء سلا الجديدة", "Salé"),
        ("Appartement à louer Sala Al Jadida", "Salé"),
        ("Appartement à louer Témara", "Temara"),
        ("شقة للكراء بالمحمدية", "Mohammedia"),
        ("شقة للكراء بالرباط", "Rabat"),
    ],
)
def test_kenitra_text_naming_another_city(title, where):
    c = classify(KT(title, None, "Kenitra"))
    assert c.category == "out_of_area", c.reasons
    assert where in c.reasons[0], c.reasons


@pytest.mark.parametrize(
    "title",
    [
        "شقة للكراء في الإقامة الجديدة بالقنيطرة",   # "the new residence" + alias
        "شقة للكراء في الإقامة الجديدة",            # الجديدة as an adjective, no city
        "شقة جديدة للكراء",
        "Appartement à louer, 2h de Casablanca",       # distance, not location
        "Appartement à louer Kénitra, ancien de Fès",  # alias wins
        "Appartement à louer près de la route de Tanger",
    ],
)
def test_kenitra_not_fooled_by_city_words(title):
    assert classify(KT(title, None, "Kenitra")).category != "out_of_area"


def test_sala_area_unchanged_by_new_cities():
    assert classify(AT("شقة للكراء سلا الجديدة", None, "Salé")).category == "rental_monthly"
    assert classify(AT("Appartement à louer Sala El Jadida", None, "Salé")).category == "rental_monthly"
    assert classify(AT("شقة للكراء بطنجة", None, "Salé")).category == "out_of_area"


def test_el_jadida_is_ambiguous_inside_sala_el_jadida():
    # live rows #115/#120: Avito sector Sala El Jadida, "résidence Romana" (in Sala Al Jadida) —
    # locals shorten Sala El Jadida to "El Jadida", so in this area the city name proves nothing
    c = classify(AT("Appartement deux chambres salon à vendre El Jadida",
                    "Appartement deux chambres salon à vendre El Jadida\nrésidence Romana", "Salé", "Sala El Jadida",
                    "avito", 6300))
    assert c.category != "out_of_area", c.reasons
    # …but from Kénitra it is still another city
    assert classify(KT("Appartement deux chambres salon à vendre El Jadida", None, "Kenitra")).category == "out_of_area"


@pytest.mark.parametrize("title,price,desc", [
    ("شقة للكراء سلا الجديدة", 35, None),
    ("Appartement a louer", 60, None),
    ("Apartement 72m jawharte lba7r", 46, None),
    ("شقق", 52, None),
    ("شقق مفروشة للكراء الشهري بسلا", 200, None),
])
def test_unrealistic_price_is_hidden(title, price, desc):
    from hunter.models import RawListing
    c = classify(RawListing(source="facebook", source_id="x", area="sala-al-jadida", url="u",
                            title=title, price_mad=price, description=desc, city="Salé"))
    assert c.category == "bad_price"
    assert "unrealistic" in c.reasons[0].lower()


def test_low_field_price_but_real_rent_in_text_is_kept():
    from hunter.models import RawListing
    c = classify(RawListing(source="facebook", source_id="x", area="sala-al-jadida", url="u",
                            title="Appartement à louer", price_mad=35,
                            description="2 chambres, loyer 3500 dh par mois", city="Salé"))
    assert c.category == "rental_monthly"


# --- Rabat (whole-city area, supervisor fix 8) ------------------------------------

def RT(title, description=None, city="Rabat", hood=None, source="facebook", price=6000):
    l = AT(title, description, city, hood, source, price)
    l.area = "rabat"
    return l


@pytest.mark.parametrize(
    "title,description,city,hood",
    [
        ("Appartement à louer Agdal", None, "Rabat", None),
        ("Appartement à louer agdal", None, None, None),                   # district alone, no city field
        ("شقة للكراء حي الرياض", None, None, None),
        ("Appartement à louer Hay Riad", None, "Témara", None),           # district beats a wrong city field
        ("Appartement à louer Souissi", None, None, None),
        ("Appartement à louer Hay Nahda", None, None, None),
        ("Appartement à louer Takaddoum", None, None, None),
        ("Appartement meublé Diour Jamaa", None, None, None),
        ("Appartement à louer Hay El Fath", None, None, None),
        ("Appartement à louer Mabella", None, None, None),
        ("Appartement à louer Les Orangers", None, None, None),
        ("Appartement à louer Yacoub El Mansour", None, None, None),
        ("Appartement à louer quartier Hassan", None, None, None),
        ("Appartement à louer quartier de l'Océan", None, None, None),
        ("Appartement à louer", None, "Rabat", None),                     # whole city: no district needed
        ("Appartement à louer", None, None, None),                        # unknown location: keep
        ("Appartement à louer", None, "Rabat", "Agdal"),
        ("Appartement à louer à Rabat", None, "Salé", None),              # alias wins over city field
        ("شقة للكراء بالرباط", None, None, None),
        ("Appartement à louer Rabat centre", "À 10 min de Salé, proche tram", "Rabat", None),
        ("Appartement à louer Agdal", "Accès rapide à l'autoroute de Casablanca", "Rabat", None),
    ],
)
def test_rabat_in_area(title, description, city, hood):
    c = classify(RT(title, description, city, hood))
    assert c.category == "rental_monthly", c.reasons


@pytest.mark.parametrize(
    "title,description,city,where",
    [
        ("Appartement à louer", None, "Témara", "Temara"),
        ("Appartement à louer Témara", None, "Rabat", "Temara"),
        ("Appartement à louer Sala Al Jadida", None, "Rabat", "Salé"),
        ("Appartement à louer Tabriquet", None, None, "Tabriquet"),
        ("Appartement à louer Hay Karima", None, None, "Hay Karima"),
        ("شقة للكراء بطانة", None, None, "Bettana"),
        ("Appartement à louer", None, "Salé", "Salé"),
        ("Appartement à louer Harhoura", None, "Rabat", "Harhoura"),
        ("Appartement à louer Ain Atiq", None, None, "Ain Atiq"),
        ("Appartement à louer Ain Aouda", None, "Rabat", "Ain Aouda"),
        ("Appartement à louer Bouknadel", None, None, "Bouknadel"),
        ("Appartement à louer Skhirat", None, None, "Skhirat"),
        ("Appartement à louer Kénitra", None, "Rabat", "Kénitra"),
    ],
)
def test_rabat_out_of_area(title, description, city, where):
    c = classify(RT(title, description, city))
    assert c.category == "out_of_area", c.reasons
    assert where in c.reasons[0] and "outside Rabat city" in c.reasons[0], c.reasons


def test_rabat_sala_reason_names_the_sale_district():
    c = classify(RT("Appartement à louer Sala Al Jadida", None, "Rabat"))
    assert c.reasons[0] == "Located in Salé (Sala Al Jadida), outside Rabat city", c.reasons


# Trap: proximity to Rabat is not a location in Rabat
@pytest.mark.parametrize(
    "title,description,city,where",
    [
        ("Appartement à louer à Salé", "À 10 min de Rabat", None, "Salé"),
        ("Appartement à louer Témara", "Proche de Rabat, résidence fermée", None, "Temara"),
        ("شقة للكراء بتمارة قرب الرباط", None, None, "Temara"),
        ("Appartement à louer", "À 10 minutes de Rabat", "Salé", "Salé"),
        ("Appartement à louer Sala Al Jadida", "À 15 min du centre-ville de Rabat", "Rabat", "Salé"),
    ],
)
def test_rabat_proximity_is_not_rabat(title, description, city, where):
    c = classify(RT(title, description, city))
    assert c.category == "out_of_area", c.reasons
    assert where in c.reasons[0], c.reasons


# Trap: the region name and places named after Rabat are not Rabat
@pytest.mark.parametrize(
    "description",
    [
        "Région Rabat-Salé-Kénitra, résidence fermée",
        "Proche de l'UIR de Rabat",
        "À 5 min de l'aéroport Rabat-Salé",
        "Près de la gare de Rabat",
    ],
)
def test_rabat_region_and_institutions_are_not_rabat(description):
    c = classify(RT("Appartement à louer Tabriquet", description, "Salé"))
    assert c.category == "out_of_area", c.reasons
    assert "Tabriquet" in c.reasons[0], c.reasons


def test_rabat_own_city_never_hides_a_rabat_listing():
    # home-city skip: "Rabat" in OTHER_CITIES never fires for the Rabat area
    for title in ["Appartement à louer Rabat Agdal", "Appartement à louer médina Rabat", "Appartement à louer"]:
        c = classify(RT(title, None, "Rabat"))
        assert c.category == "rental_monthly", (title, c.reasons)
        assert not any("Located in Rabat" in r for r in c.reasons), c.reasons


@pytest.mark.parametrize(
    "title",
    [
        "Appartement à louer, Hassan II",                       # avenue Hassan II exists in every city
        "Appartement à louer, contact Hassan",                  # a person's name
        "Appartement à louer, vue sur l'océan",                 # not the Océan district
        "Appartement à louer médina de Salé",
    ],
)
def test_rabat_ambiguous_district_words_are_not_evidence(title):
    # in a Salé listing these words must not pull it into Rabat
    c = classify(RT(title, None, "Salé"))
    assert c.category == "out_of_area", c.reasons


def test_rabat_agdal_of_another_city_is_not_rabat():
    c = classify(RT("Appartement à louer Agdal Marrakech", None, None))
    assert c.category == "out_of_area" and "Marrakech" in c.reasons[0], c.reasons


def test_sala_and_kenitra_unchanged_by_rabat():
    # Sala row saying Rabat → still out; Sala proximity to Rabat → still in
    c = classify(AT("Appartement à louer à Rabat Agdal", None, None))
    assert c.category == "out_of_area" and c.reasons[0].startswith("Located in Rabat (Agdal), not Sala Al Jadida")
    assert classify(AT("Appartement à louer", "À 15 min de Rabat, proche tramway", "Salé", "Sala El Jadida",
                       "avito")).category == "rental_monthly"
    assert classify(KT("Appartement à louer", "À 30 min de Rabat, proche autoroute")).category == "rental_monthly"
    assert classify(KT("Appartement à louer Hay Riad", None, "Rabat")).category == "out_of_area"


@pytest.mark.parametrize(
    "title,description,where",
    [
        # live Sala row #204 seen from Rabat: "rabat" inside a web address is not the city
        ("Appartement neuf à louer à Salé Al Jadida", "Site web : www.fifthavrabat.ma", "Salé"),
        # live Sala row #118: "Résidence Agdal" is a residence name in Sala Al Jadida, not the district
        ("Appartement à louer 67 m² à Salé", "Appartement à Sala El Jadida, Résidence Agdal", "Salé"),
    ],
)
def test_rabat_live_traps(title, description, where):
    c = classify(RT(title, description, "Salé"))
    assert c.category == "out_of_area", c.reasons
    assert where in c.reasons[0], c.reasons


# --- Témara (whole-city area, supervisor fix 9) -----------------------------------

def TT(title, description=None, city="Témara", hood=None, source="facebook", price=4000):
    l = AT(title, description, city, hood, source, price)
    l.area = "temara"
    return l


@pytest.mark.parametrize(
    "title,description,city,hood",
    [
        ("Appartement à louer Massira", None, "Témara", None),
        ("Appartement à louer Massira 2", None, None, None),             # district alone, no city field
        ("Appartement à louer Massira III", None, "Rabat", None),        # district beats a wrong city field
        ("شقة للكراء حي المسيرة", None, None, None),
        ("Appartement à louer Massira 1", None, "Rabat", None),          # numbered sectors are Témara's
        ("Appartement à louer Wifak", None, None, None),
        ("شقة للكراء حي الوفاق", None, None, None),
        ("Appartement à louer Guich Oudaya", None, None, None),
        ("Appartement à louer Guich Loudaya", None, None, None),
        ("Appartement à louer Oulad Mtaa", None, None, None),
        ("Appartement à louer Hay Maghrib Arabi", None, None, None),
        ("Appartement à louer", None, "Témara", None),                  # whole city: no district needed
        ("Appartement à louer", None, "Temara", None),                  # home-city skip, unaccented city field
        ("Appartement à louer", None, None, None),                      # unknown location: keep
        ("Appartement à louer", None, "Témara", "Massira"),
        ("Appartement à louer à Témara", None, "Rabat", None),          # alias wins over city field
        ("Appartement à louer Tmara", None, None, None),
        ("شقة للكراء بتمارة", None, None, None),
        ("Appartement à louer Hay Nahda", None, "Témara", None),        # Hay Nahda: in both cities → neutral
        # proximity the other way: Rabat and its districts as landmarks keep a Témara ad in Témara
        ("Appartement à louer", "À 10 min de Rabat, résidence fermée", "Témara", None),
        ("Appartement à louer", "Proche Hay Riad et de l'autoroute", "Témara", None),
        ("شقة للكراء قرب الرباط", None, "Témara", None),
        ("Appartement à louer Massira", "À 15 minutes d'Agdal", None, None),
    ],
)
def test_temara_in_area(title, description, city, hood):
    c = classify(TT(title, description, city, hood))
    assert c.category == "rental_monthly", c.reasons


@pytest.mark.parametrize(
    "title,description,city,where",
    [
        ("Appartement à louer", None, "Rabat", "Rabat"),
        ("Appartement à louer Hay Riad", None, None, "Rabat (Hay Riad)"),
        ("Appartement à louer Agdal", None, "Témara", "Rabat (Agdal)"),
        ("Appartement à louer Souissi", None, None, "Rabat (Souissi)"),
        ("Appartement à louer à Rabat Agdal", None, "Témara", "Rabat (Agdal)"),
        ("Appartement à louer Harhoura", None, "Témara", "Harhoura"),
        ("Appartement à louer Skhirat", None, None, "Skhirat"),
        ("Appartement à louer Ain Atiq", None, None, "Ain Atiq"),
        ("Appartement à louer Sidi Yahya Zaer", None, None, "Sidi Yahya Zaer"),
        ("Appartement à louer Ain Aouda", None, None, "Ain Aouda"),
        ("Appartement à louer Sala Al Jadida", None, "Témara", "Salé (Sala Al Jadida)"),
        ("Appartement à louer Tabriquet", None, None, "Tabriquet"),
        ("Appartement à louer Kénitra", None, None, "Kénitra"),
    ],
)
def test_temara_out_of_area(title, description, city, where):
    c = classify(TT(title, description, city))
    assert c.category == "out_of_area", c.reasons
    assert where in c.reasons[0] and "outside Témara city" in c.reasons[0], c.reasons


def test_temara_reason_wording():
    c = classify(TT("Appartement à louer Hay Riad", None, None))
    assert c.reasons[0] == "Located in Rabat (Hay Riad), outside Témara city", c.reasons


# Trap: Témara itself is a landmark for Harhoura / Skhirat / Ain Atiq ads
@pytest.mark.parametrize(
    "title,description,city,where",
    [
        ("Appartement à louer Harhoura", "À 10 min de Témara, vue mer", None, "Harhoura"),
        ("Appartement à louer Skhirat", "Proche de Témara centre", None, "Skhirat"),
        ("شقة للكراء بالصخيرات قرب تمارة", None, None, "Skhirat"),
        ("Appartement à louer", "À 5 min de Témara", "Rabat", "Rabat"),
        # the prefecture "Skhirat-Témara" names no particular town
        ("Appartement à louer", "Préfecture de Skhirat-Témara", "Rabat", "Rabat"),
    ],
)
def test_temara_proximity_is_not_temara(title, description, city, where):
    c = classify(TT(title, description, city))
    assert c.category == "out_of_area", c.reasons
    assert where in c.reasons[0], c.reasons


@pytest.mark.parametrize(
    "title",
    [
        "Appartement à louer avenue Al Massira",          # streets named Massira exist in every city
        "Appartement à louer, boulevard Massira Al Khadra",
        "Appartement à louer, rue Wifak",
    ],
)
def test_temara_street_names_are_not_districts(title):
    # in a Rabat listing these words must not pull it into Témara
    assert classify(TT(title, None, "Rabat")).category == "out_of_area"


def test_temara_hay_nahda_is_neutral():
    # Rabat and Témara both have a Hay Nahda: the city field decides
    assert classify(TT("Appartement à louer Hay Nahda", None, "Rabat")).category == "out_of_area"
    assert classify(TT("Appartement à louer Hay Nahda", None, None)).category == "rental_monthly"


def test_other_areas_unchanged_by_temara():
    # Massira stays neutral for Rabat; a Rabat row saying Témara is still out
    assert classify(RT("Appartement à louer Massira", None, "Rabat")).category == "rental_monthly"
    assert classify(RT("Appartement à louer Massira", None, None)).category == "rental_monthly"
    c = classify(RT("Appartement à louer Témara", None, "Rabat"))
    assert c.category == "out_of_area" and "Temara" in c.reasons[0], c.reasons
    assert classify(AT("Appartement à louer Témara", None, "Témara")).category == "out_of_area"
    assert classify(KT("Appartement à louer Témara", None, "Kenitra")).category == "out_of_area"


@pytest.mark.parametrize(
    "title,description,city,hood",
    [
        # live Rabat rows: Avito files Massira (Yacoub El Mansour) and Guich Oudaya under Rabat
        ("Studio à louer", "studio à louer", "Rabat", "Massira"),
        ("Rabat, quartier Al Massira", "Appartement à louer pour célibataires", "Rabat", "Massira"),
        ("Appartements meublés et vides à louer", None, "Rabat", "Guich Oudaya"),
        ("Studio à louer", "Studio en bon état à Guich Oudaya, Rabat", "Rabat", "Guich Oudaya"),
        # live Rabat rows #908/#915: Témara as a landmark ("entre … et la station balnéaire de Témara")
        ("Appartement meublé à louer 97 m² à Rabat",
         "Hay Riad, entre le centre ville et la station balnéaire de Témara, à Rabat", "Rabat", "Hay Riad"),
        ("Appartement à louer", "À deux pas de la plage de Témara", "Rabat", None),
    ],
)
def test_temara_shared_names_and_landmarks_follow_the_city_field(title, description, city, hood):
    c = classify(TT(title, description, city, hood))
    assert c.category == "out_of_area" and "Rabat" in c.reasons[0], c.reasons


@pytest.mark.parametrize("title,city", [("Appartement à louer Massira", None), ("Appartement à louer Guich Oudaya", None),
                                        ("Appartement à louer Massira", "Témara"), ("Appartement à louer Témara plage", None)])
def test_temara_shared_names_without_other_evidence_stay_in(title, city):
    assert classify(TT(title, None, city)).category == "rental_monthly"


# --- neighbourhood field as "out" evidence (supervisor fix 10) ---------------------

def test_temara_harhoura_neighbourhood_is_out():
    # Avito files Harhoura as a neighbourhood of Témara
    c = classify(TT("Appartement 3 chambres à louer", None, "Temara", "Harhoura", "avito"))
    assert c.category == "out_of_area", c.reasons
    assert c.reasons[0] == "Located in Harhoura, outside Témara city", c.reasons


@pytest.mark.parametrize(
    "title,description,hood",
    [
        ("Appartement 3 chambres à louer", None, "Wifak"),
        ("Appartement à louer Témara, Massira 2", None, "Harhoura"),      # alias in the text wins
        ("Appartement à louer Massira 2", None, "Harhoura"),              # inside district in the text wins
        ("Appartement à louer", None, "Autre secteur"),
    ],
)
def test_temara_neighbourhood_in_or_overridden(title, description, hood):
    assert classify(TT(title, description, "Temara", hood, "avito")).category == "rental_monthly"


@pytest.mark.parametrize(
    "hood,where",
    [("Ain Atiq", "Ain Atiq"), ("Hay Riad", "Rabat (Hay Riad)"), ("Skhirat", "Skhirat")],
)
def test_temara_neighbourhood_naming_outside_places(hood, where):
    c = classify(TT("Appartement à louer", None, "Temara", hood, "avito"))
    assert c.category == "out_of_area" and where in c.reasons[0], c.reasons


def test_sala_tabriquet_neighbourhood_is_out():
    c = classify(AT("Appartement à louer", None, "Salé", "Tabriquet", "avito"))
    assert c.category == "out_of_area", c.reasons
    assert c.reasons[0] == "Located in Tabriquet (Salé), not Sala Al Jadida", c.reasons


@pytest.mark.parametrize("title,hood", [("Appartement à louer", "Bab Fès"), ("Appartement à louer Bab Fès", None),
                                        ("شقة للكراء باب فاس", None)])
def test_bab_fes_is_a_district_not_the_city_of_fes(title, hood):
    # live Kénitra row #431: Avito neighbourhood "Bab Fès" (a Kénitra district; Salé has a Bab Fès gate too)
    assert classify(KT(title, None, "Kénitra", hood, "avito")).category == "rental_monthly"


# --- user decisions on fix 9/10 (supervisor fix 11) --------------------------------

@pytest.mark.parametrize(
    "title,description,city,where",
    [
        ("Appartement à louer Wifak", None, "Rabat", "Témara (Wifak)"),
        ("Appartement à louer à Al Wifak", "Joli appartement, grand salon", "Rabat", "Témara (Wifak)"),
        ("Appartement location ouled Mtaa", None, "Rabat", "Témara (Oulad Mtaa)"),
        ("Appartement à louer Massira 2", None, "Rabat", "Témara (Massira)"),
        ("Appartement à louer Hay Maghrib Arabi", None, None, "Témara (Maghrib Arabi)"),
    ],
)
def test_rabat_knows_temara_districts(title, description, city, where):
    c = classify(RT(title, description, city))
    assert c.category == "out_of_area", c.reasons
    assert c.reasons[0] == f"Located in {where}, outside Rabat city", c.reasons


@pytest.mark.parametrize(
    "title,description,city,hood",
    [
        ("Appartement à louer", "À 5 min de Wifak", "Rabat", None),              # proximity
        ("Appartement à louer Hay Riad", "Proche Oulad Mtaa", "Rabat", None),
        ("Appartement à louer Massira", None, "Rabat", "Massira"),              # bare Massira stays neutral
        ("Appartement à louer Guich Oudaya", None, "Rabat", "Guich Oudaya"),
        ("Appartement à louer Hay Nahda", None, "Rabat", None),
        ("Appartement à louer avenue Al Massira", None, "Rabat", None),         # street name
        ("Appartement à louer Agdal", "Wifak", "Rabat", None),                  # Rabat district wins
    ],
)
def test_rabat_temara_district_traps(title, description, city, hood):
    assert classify(RT(title, description, city, hood)).category == "rental_monthly"


@pytest.mark.parametrize("make", [AT, KT, RT])
def test_tmara_spelling_is_temara_everywhere(make):
    c = classify(make("Appartement à louer tmara", None, None))
    assert c.category == "out_of_area" and "Temara" in c.reasons[0], c.reasons


@pytest.mark.parametrize("title", ["Appartement à louer, tmarat 3 chambres", "Appartement à louer stmara",
                                   "Appartement à louer, استمارة التسجيل"])
def test_temara_spellings_do_not_match_inside_words(title):
    assert classify(RT(title, None, "Rabat")).category == "rental_monthly"


def test_arabic_temara_with_prefixes_still_matches():
    for t in ["شقة للكراء بتمارة", "شقة للكراء في التمارة", "شقة للكراء تماره"]:
        c = classify(RT(t, None, None))
        assert c.category == "out_of_area" and "Temara" in c.reasons[0], (t, c.reasons)
