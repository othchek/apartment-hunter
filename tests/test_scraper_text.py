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
