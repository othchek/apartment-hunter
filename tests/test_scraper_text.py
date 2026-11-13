import pytest

from hunter.scrapers.text import (
    extract_bedrooms,
    extract_furnished,
    extract_neighbourhood,
    extract_pieces,
    extract_surface,
)


@pytest.mark.parametrize(
    "text,expected",
    [("Appartement de 85 m², 2e étage", 85), ("surface 120m2", 120), ("Appartement 78 M²", 78), ("3 chambres", None), (None, None), ("prix 5000 m2", None)],
)
def test_extract_surface(text, expected):
    assert extract_surface(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("3 chambres, 2 Salon", 3),
        ("Appartement 2 ch + salon", 2),
        ("شقة 2 غرف الطابق 1", 2),
        ("Appart lil kra 3 bit", 3),
        ("2 bedrooms flat", 2),
        ("Studio meublé", None),
        ("Chambre à louer", None),
    ],
)
def test_extract_bedrooms(text, expected):
    assert extract_bedrooms(text) == expected


@pytest.mark.parametrize("text,expected", [("Appartement 3 pièces", 3), ("F4 4 pieces", 4), ("3 chambres", None)])
def test_extract_pieces(text, expected):
    assert extract_pieces(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [("Appartement meublé", True), ("appart MEUBLE", True), ("شقة مفروشة", True), ("furnished flat", True),
     ("Appartement non meublé", False), ("vide non meublée", False), ("Appartement à louer", None)],
)
def test_extract_furnished(text, expected):
    assert extract_furnished(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [("Appartement à Sala Al Jadida", "Sala El Jadida"), ("sala el jadida", "Sala El Jadida"),
     ("Salé El Jadida", "Sala El Jadida"), ("SALA JADIDA", "Sala El Jadida"), ("شقة بسلا الجديدة", "Sala El Jadida"),
     ("Appartement à Salé", None)],
)
def test_extract_neighbourhood(text, expected):
    assert extract_neighbourhood(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [("cuisine équipée, sans meubles", False), ("appartement vide", False), ("شقة بدون أثاث", False), ("appart mafrouch", True)],
)
def test_extract_furnished_negations_and_spellings(text, expected):
    assert extract_furnished(text) == expected


# ---------------------------------------------------------------- floor (0 = ground floor)

from hunter.scrapers.text import extract_floor


@pytest.mark.parametrize(
    "text, floor",
    [
        ("Appartement au 2ème étage avec ascenseur", 2),
        ("appart 2e étage", 2),
        ("situé au 3 étage", 3),
        ("Bel appartement 1er étage", 1),
        ("au 1ere etage", 1),
        ("situé au 4eme etage", 4),
        ("au premier étage", 1),
        ("deuxième étage, vue dégagée", 2),
        ("troisieme etage", 3),
        ("au cinquième étage", 5),
        ("Appartement au rez-de-chaussée", 0),
        ("rez de chaussée avec jardin", 0),
        ("Appartement RDC 2 chambres", 0),
        ("étage: 3", 3),
        ("Étage 2", 2),
        ("شقة في الطابق الثاني", 2),
        ("الطابق 2", 2),
        ("الطابق ٣", 3),
        ("شقة طابق أرضي", 0),
        ("في الطابق الأرضي", 0),
        ("l'appart f tabe9 tani", 2),
        ("f tabe9 lowl", 1),
        ("2nd floor apartment", 2),
        ("ground floor flat", 0),
        ("duplex sur deux niveaux (2e et 3e étage, sans ascenseur)", 2),  # lower level, like Avito's form
        ("au 1er/2ème étage", 1),
    ],
)
def test_extract_floor_positives(text, floor):
    assert extract_floor(text) == floor


@pytest.mark.parametrize(
    "text",
    [
        "immeuble de 5 étages",
        "Résidence R+4 sécurisée",
        "bâtiment 4 étages avec ascenseur",
        "étage",
        "duplex 2 étages",
        "villa sur 3 étages",
        "Appartement 2 chambres 80 m²",
        "",
        None,
    ],
)
def test_extract_floor_negatives(text):
    assert extract_floor(text) is None


def test_ground_floor_is_zero_not_none():
    assert extract_floor("RDC") == 0 and extract_floor("RDC") is not None
