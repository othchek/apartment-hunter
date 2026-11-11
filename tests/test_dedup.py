from datetime import datetime, timedelta

from hunter.dedup import find_duplicates
from hunter.models import ListingRow

T0 = datetime(2026, 11, 1, 10, 0)


def R(id, title, price=4500, surface=None, bedrooms=None, source="avito", days=0, photos=(), category="rental_monthly"):
    return ListingRow(
        source=source, source_id=str(id), area="sala-al-jadida", url=f"https://x/{id}", title=title,
        price_mad=price, surface_m2=surface, bedrooms=bedrooms, photos=list(photos),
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


def test_rooms_used_when_surface_unknown():
    a = R(1, "Appartement à louer Sala Al Jadida", 4500, bedrooms=2)
    b = R(2, "Appartement à louer Sala Al Jadida", 4500, bedrooms=2, days=1)
    c = R(3, "Appartement à louer Sala Al Jadida", 4500, bedrooms=3, days=2)
    assert find_duplicates([a, b, c]) == {2: 1}


def test_no_size_info_not_enough():
    a = R(1, "Appartement à louer Sala Al Jadida", 4500)
    b = R(2, "Appartement à louer Sala Al Jadida", 4500, days=1)
    assert find_duplicates([a, b]) == {}


def test_dissimilar_titles_not_duplicate():
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80)
    b = R(2, "Joli studio meublé proche tramway Hay Karima", 4500, surface=80, days=1)
    assert find_duplicates([a, b]) == {}


def test_chain_collapses_to_earliest():
    # 3 matches 2, 2 matches 1 → both point to 1 (the earliest first_seen), even when listed out of order
    a = R(1, "Appartement 2 chambres à louer Sala Al Jadida", 4500, surface=80, days=0)
    b = R(2, "Appartement 2 chambres à louer Sala Al Jadida", 4550, surface=80, days=2)
    c = R(3, "Appartement 2 chambres à louer Sala Al Jadida", 4600, surface=80, days=3)
    assert find_duplicates([c, b, a]) == {2: 1, 3: 1}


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
    a = R2(1, "Appartement 2 chambres à louer Sala Al Jadida", 3000, bedrooms=2, hood="Secteur 1")
    b = R2(2, "Appartement 2 chambres à louer Sala Al Jadida", 3000, bedrooms=2, hood="Secteur 9", days=1)
    assert find_duplicates([a, b]) == {}
