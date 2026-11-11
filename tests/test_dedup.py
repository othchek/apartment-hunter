from datetime import datetime, timedelta

from hunter.dedup import find_duplicates
from hunter.models import ListingRow

T0 = datetime(2026, 11, 1, 10, 0)


def R(id, title, price=4500, surface=None, bedrooms=None, source="avito", days=0, photos=(), category="rental_monthly",
      desc=None):
    return ListingRow(
        source=source, source_id=str(id), area="sala-al-jadida", url=f"https://x/{id}", title=title,
        description=desc, price_mad=price, surface_m2=surface, bedrooms=bedrooms, photos=list(photos),
        id=id, category=category, first_seen=T0 + timedelta(days=days),
    )


def test_same_flat_on_both_sites_marked_duplicate():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, source="avito")
    b = R(2, "Appartement à louer 2 chambres Sala Al Jadida", 4550, surface=80, source="facebook", days=1)
    assert find_duplicates([a, b]) == {2: 1}


def test_different_price_not_duplicate():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80)
    b = R(2, "Appartement 2 chambres à louer Sala Al Jadida", 6000, surface=80, days=1)
    assert find_duplicates([a, b]) == {}


def test_different_surface_not_duplicate():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80)
    b = R(2, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=110, days=1)
    assert find_duplicates([a, b]) == {}


def test_same_rooms_and_price_without_descriptions_not_enough():
    # Avito titles are generic: rooms + price + title alone do not identify a flat
    a = R(1, "Appartement à louer Sala Al Jadida", 4500, bedrooms=2)
    b = R(2, "Appartement à louer Sala Al Jadida", 4500, bedrooms=2, days=1)
    assert find_duplicates([a, b]) == {}


def test_no_size_info_not_enough():
    a = R(1, "Appartement à louer Sala Al Jadida", 4500)
    b = R(2, "Appartement à louer Sala Al Jadida", 4500, days=1)
    assert find_duplicates([a, b]) == {}


def test_dissimilar_titles_not_duplicate():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80)
    b = R(2, "Joli studio meublé proche tramway Hay Karima", 4500, surface=80, days=1)
    assert find_duplicates([a, b]) == {}


def test_direct_matches_all_point_to_earliest():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, days=0)
    b = R(2, "Appartement 2 chambres à louer Sala Al Jadida", 4550, surface=80, days=2)
    c = R(3, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=81, days=3)
    assert find_duplicates([c, b, a]) == {2: 1, 3: 1}


def test_no_transitive_chaining():
    # A~B and B~C but not A~C: C must not be hidden through B
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, days=0)
    b = R(2, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=82, days=1)
    c = R(3, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=84, days=2)
    d = find_duplicates([a, b, c])
    assert d == {2: 1}


def test_earliest_first_seen_wins_over_lower_id():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, days=5)
    b = R(2, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, days=1)
    assert find_duplicates([a, b]) == {1: 2}


def test_identical_photo_is_duplicate_even_with_different_text():
    p = "https://content.avito.ma/classifieds/images/10093847561-a8f3c2.jpg?t=1"
    a = R(1, "Appartement à louer", 4500, photos=[p])
    b = R(2, "Bel appart lil kra", 4200, photos=[p.replace("?t=1", "?t=2")], source="facebook", days=1)
    assert find_duplicates([a, b]) == {2: 1}


def test_generic_photo_names_do_not_match():
    a = R(1, "Appartement à louer A", 4500, photos=["https://picsum.photos/seed/aaa/800/600"])
    b = R(2, "Villa piscine", 9000, photos=["https://picsum.photos/seed/bbb/800/600"], days=1)
    assert find_duplicates([a, b]) == {}


def test_different_categories_never_duplicates():
    a = R(1, "Appartement 2 chambres Sala Al Jadida", 950000, surface=80, category="sale")
    b = R(2, "Appartement 2 chambres Sala Al Jadida", 950000, surface=80, days=1)
    assert find_duplicates([a, b]) == {}


def test_never_maps_row_to_itself():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80)
    assert find_duplicates([a]) == {}


def R2(*a, stale=False, hood=None, **k):
    r = R(*a, **k)
    r.stale, r.neighbourhood = stale, hood
    return r


def test_live_repost_is_root_over_stale_original():
    a = R2(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, stale=True)
    b = R2(2, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, days=10)
    assert find_duplicates([a, b]) == {1: 2}


def test_common_placeholder_photo_does_not_merge():
    ph = "https://cdn.test/static/no-image-placeholder.png"
    rows = [R(1, "Appartement 3 chambres", 4000, photos=[ph]), R(2, "Studio meublé", 2000, photos=[ph], days=1),
            R(3, "Bel appart lil kra", 5200, photos=[ph], days=2)]
    assert find_duplicates(rows) == {}


def test_shared_photo_with_very_different_price_not_duplicate():
    p = "https://content.avito.ma/classifieds/images/10093847561-a8f3c2.jpg"
    assert find_duplicates([R(1, "Appartement 3 chambres", 4000, photos=[p]),
                            R(2, "Studio meublé", 2000, photos=[p], days=1)]) == {}


def test_same_source_different_neighbourhood_not_duplicate():
    a = R2(1, "Appartement 2 chambres à louer Sala Al Jadida", 3000, bedrooms=2, surface=80, hood="Secteur 1")
    b = R2(2, "Appartement 2 chambres à louer Sala Al Jadida", 3000, bedrooms=2, surface=80, hood="Secteur 9", days=1)
    assert find_duplicates([a, b]) == {}


# --- live-run false positives (supervisor fix 1) --------------------------------

DESC_A = ("Bel appartement meublé au deuxième étage avec ascenseur, deux chambres, salon marocain, cuisine équipée, "
          "balcon ensoleillé, proche du tramway et des commerces, résidence calme et sécurisée avec gardien")
DESC_B = ("Appartement lumineux de deux chambres dans une résidence neuve, grande terrasse, parking sous-sol, "
          "à deux pas de l'université et du centre commercial, idéal pour une famille ou un couple")


def test_live_fp_generic_titles_different_surfaces():
    a = R(1, "Appartement meublé à louer", 5000, bedrooms=2, surface=54, desc=DESC_A)
    b = R(2, "Un appartement à louer", 5000, bedrooms=2, surface=70, desc=DESC_B, days=1)
    assert find_duplicates([a, b]) == {}


def test_live_fp_close_surfaces_but_different_descriptions():
    a = R(1, "Appartement meublé", 5000, bedrooms=2, surface=67, desc=DESC_A)
    b = R(2, "Un appartement à louer", 5000, bedrooms=2, surface=70, desc=DESC_B, days=1)
    assert find_duplicates([a, b]) == {}


def test_live_fp_unknown_surface_same_price():
    a = R(1, "Joli appartement meublé à louer Sala Jadida", 7000, bedrooms=2, desc=DESC_A)
    b = R(2, "Appartement 1er étage – à louer", 7000, bedrooms=2, surface=89, desc=DESC_B, days=1)
    assert find_duplicates([a, b]) == {}


def test_live_fp_chain_through_row_without_surface():
    a = R(1, "Appartement meublé à louer", 5000, bedrooms=2, surface=54)
    b = R(2, "Appartement meublé à louer", 5000, bedrooms=2, days=1)
    c = R(3, "Un appartement à louer", 5000, bedrooms=2, surface=70, days=2)
    assert find_duplicates([a, b, c]) == {}


def test_same_description_repost_is_duplicate_even_with_new_title():
    a = R(1, "Appartement meublé à louer", 5000, bedrooms=2, desc=DESC_A)
    b = R(2, "Bel appart meublé Sala Al Jadida", 5050, bedrooms=2, desc=DESC_A + " Contactez-nous.", days=1)
    assert find_duplicates([a, b]) == {2: 1}


def test_same_description_but_different_rooms_not_duplicate():
    a = R(1, "Appartement meublé à louer", 5000, bedrooms=2, desc=DESC_A)
    b = R(2, "Appartement meublé à louer", 5000, bedrooms=3, desc=DESC_A, days=1)
    assert find_duplicates([a, b]) == {}


def test_short_identical_descriptions_do_not_count():
    a = R(1, "Appartement à louer", 4000, bedrooms=2, desc="Appartement à louer, contactez-moi")
    b = R(2, "Appartement à louer", 4000, bedrooms=2, desc="Appartement à louer, contactez-moi", days=1)
    assert find_duplicates([a, b]) == {}


def test_no_descriptions_needs_near_identical_title_and_surface_within_3m2():
    a = R(1, "Appartement à louer 80 m² à Salé", 6000, bedrooms=2, surface=80)
    b = R(2, "Appartement à louer 80 m² à Salé", 6000, bedrooms=2, surface=82, days=1)
    c = R(3, "Appartement à louer 80 m² à Salé", 6000, bedrooms=2, surface=86, days=2)
    assert find_duplicates([a, b, c]) == {2: 1}


def test_title_rule_not_used_when_a_description_is_usable():
    a = R(1, "Appartement à louer 80 m² à Salé", 6000, bedrooms=2, surface=80, desc=DESC_A)
    b = R(2, "Appartement à louer 80 m² à Salé", 6000, bedrooms=2, surface=80, desc=DESC_B, days=1)
    assert find_duplicates([a, b]) == {}


def test_live_fp_short_but_different_descriptions():
    # real pair from the first live run: titles near-identical, same 60 m², different short texts
    a = R(1, "Appartement à louer 60 m² à Salé", 5000, bedrooms=2, surface=60,
          desc="Bel appartement meublé à louer, byti 2, nouveau salon, 2ème étage. Agent immobilier")
    b = R(2, "Appartement à louer de 60 m² à Salé", 5000, bedrooms=2, surface=60, days=1,
          desc="Appartement meublé à Salé Jadida, à 5 min de l'UM6 et de Technopolis, proche de Dar Dariba.")
    assert find_duplicates([a, b]) == {}


def test_avito_category_placeholder_photo_is_not_evidence():
    ph = "https://content.avito.ma/static/ad_pl_cat_1010_rent.jpg"
    a = R(1, "Appartement à louer", 5000, bedrooms=2, photos=[ph])
    b = R(2, "Bel appartement meublé", 5000, bedrooms=2, photos=[ph], days=1)
    assert find_duplicates([a, b]) == {}


def test_same_agency_template_different_floors_not_duplicate():
    # live run, listings 21/22: same agency template, same building, same price/m²/rooms —
    # but 1er étage vs 2e étage (and 22 has an extra salle d'eau): two real flats, both must stay visible
    import json
    from pathlib import Path
    a, b = json.loads((Path(__file__).parent / "fixtures/brains/skillshare_belvedere_two_floors.json").read_text())
    ra = R(1, a["title"], a["price_mad"], surface=a["surface_m2"], bedrooms=a["bedrooms"], desc=a["description"])
    rb = R(2, b["title"], b["price_mad"], surface=b["surface_m2"], bedrooms=b["bedrooms"], desc=b["description"], days=1)
    assert find_duplicates([ra, rb]) == {}
