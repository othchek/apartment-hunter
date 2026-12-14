"""Seed a demo database with realistic FAKE listings (Sala Al Jadida, Kénitra, Rabat, Témara).

Runs the real classifier + dedup over them, so the page shows genuine decisions.

    uv run python tests/seed_demo.py data/demo.db
    uv run uvicorn --factory hunter.web.demo:app   # or see docs in the brains report

Not a test module (pytest only collects test_*.py).
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

from hunter import storage
from hunter.classify import classify
from hunter.dedup import find_duplicates
from hunter.models import RawListing

AREA = "sala-al-jadida"


# picsum.photos ids that show buildings, streets and windows (it has no real apartment interiors)
PHOTO_POOL = [57, 101, 164, 192, 193, 208, 212, 214, 221, 234, 289, 299, 308, 323, 369, 398, 42, 78, 311, 290, 76, 122, 153]
_next = 0


def pic(seed: str, n: int = 3) -> list[str]:
    global _next
    ids = [PHOTO_POOL[(_next + i) % len(PHOTO_POOL)] for i in range(n)]
    _next += 1
    return [f"https://picsum.photos/id/{i}/800/600" for i in ids]


# (source, id, title, description, price, bedrooms, pieces, m2, furnished, hood, hours_ago, n_photos)
DEMO = [
    ("avito", "a101", "Appartement 2 chambres à louer, résidence sécurisée", "Bel appartement au 2ème étage, cuisine équipée, ascenseur, parking.", 4500, 2, None, 85, False, "Sala Al Jadida Centre", 2, 4),
    ("facebook", "f201", "Appart lil kra 3 bit w salon, qrib tram", "3 bit, salon, kuzina, 2 bit l7mam. 5500dh f chhar.", 5500, 3, None, 110, False, "Hay Karima", 5, 3),
    ("avito", "a102", "Appartement meublé avec terrasse", "Meublé et équipé, terrasse 20 m², vue dégagée. Longue durée uniquement.", 6500, 2, None, 95, True, "Sala Al Jadida Centre", 9, 5),
    ("avito", "a103", "شقة للكراء بسلا الجديدة قرب المسجد", "شقة من 3 غرف وصالون، الطابق الثالث", 4000, None, 4, 90, False, "Hay Rahma", 20, 3),
    ("facebook", "f202", "Appartement neuf 3 chambres, 2 salles de bain", "Jamais habité, double façade, proche écoles.", 6000, 3, None, 120, False, "Hay Karima", 30, 4),
    ("avito", "a104", "Appartement à louer proche gare Salé Tabriquet", "2 chambres + salon marocain, balcon.", 3800, 2, None, 75, False, "Tabriquet", 40, 2),
    ("avito", "a105", "Grand appartement familial 4 chambres", "Idéal famille, 150 m², garage, concierge 24h/24.", 8500, 4, None, 150, False, "Sala Al Jadida Centre", 52, 4),
    ("facebook", "f203", "Appartement à louer", "Contact pour visite. Pas de colocation.", 4200, None, None, None, None, "Hay Rahma", 60, 1),
    ("avito", "a106", "Duplex moderne avec jardin privatif", "Duplex 3 chambres, jardin 40 m², cuisine américaine.", 9000, 3, None, 140, True, "Sala Al Jadida Centre", 75, 5),
    ("avito", "a107", "Appartement 3 pièces lumineux", "Exposé plein sud, 1er étage, résidence calme.", 4300, None, 3, 80, False, "Hay Karima", 96, 3),
    ("facebook", "f204", "Che9a lil kra f sala jadida, 2 bit", "Mezyana, qriba mn tram w l7anut.", 3500, 2, None, 70, False, "Sala Al Jadida Centre", 110, 2),
    ("avito", "a108", "Studio meublé pour cadre", "Studio tout équipé, wifi inclus.", 2800, 0, 1, 40, True, "Tabriquet", 130, 3),
    ("avito", "a109", "Appartement haut standing vue sur parc", "3 chambres, 2 SDB, chauffage central, piscine résidentielle.", 11000, 3, None, 160, True, "Sala Al Jadida Centre", 150, 5),
    ("facebook", "f205", "Appartement 2 chambres, cuisine équipée", None, 4600, 2, None, 82, False, "Hay Rahma", 170, 0),
    # duplicate of a101 posted on Marketplace a day later
    ("facebook", "f206", "Appartement à louer 2 chambres résidence sécurisée", "Même annonce que sur Avito.", 4550, 2, None, 85, False, "Sala Al Jadida Centre", 1, 2),
    # junk the tool should hide
    ("avito", "a110", "Appartement à vendre 85 millions, titre foncier", "Prix à négocier, 3 chambres.", None, 3, None, 100, False, "Hay Karima", 12, 3),
    ("facebook", "f207", "Appartement à louer", "Belle opportunité d'investissement.", 950000, 2, None, 90, False, "Sala Al Jadida Centre", 25, 2),
    ("avito", "a111", "Appartement meublé 350 dh la nuit", "Wifi, Netflix, proche plage.", 350, 2, None, 70, True, "Tabriquet", 8, 3),
    ("facebook", "f208", "Location vacances appart meublé", "Par nuit ou par semaine.", 500, 2, None, 65, True, "Hay Karima", 45, 2),
    ("avito", "a112", "Chambre en colocation pour étudiante", "Chambre meublée dans appartement partagé.", 1200, None, None, None, True, "Hay Rahma", 33, 2),
    ("avito", "a113", "Villa à louer avec piscine", "Villa 5 chambres, jardin.", 15000, 5, None, 400, False, "Sala Al Jadida Centre", 70, 4),
    # something the classifier cannot decide → shown with a "Check" badge
    ("facebook", "f209", "Appartement 3 chambres disponible", "Appelez pour le prix.", None, 3, None, 105, False, "Hay Karima", 15, 3),
]


# (source, id, title, description, price, bedrooms, m2, furnished, neighbourhood, city, hours_ago, n_photos)
KENITRA_DEMO = [
    ("avito", "k301", "Appartement 2 chambres à louer Bir Rami", "Résidence fermée, ascenseur, proche tramway.", 3500, 2, 80, False, "Bir Rami", "Kénitra", 3, 3),
    ("facebook", "k302", "Appartement meublé Val Fleuri", "3 chambres, salon, cuisine équipée, longue durée.", 5200, 3, 110, True, "Val Fleuri", "Kénitra", 11, 4),
    ("avito", "k303", "Appartement neuf quartier Mimosas", "2 chambres, double façade, parking.", 4000, 2, 85, False, "Mimosas", "Kénitra", 26, 3),
    ("facebook", "k304", "شقة للكراء أولاد اوجيه", "شقة من 3 غرف، الطابق الثاني", 2800, 3, None, None, None, "Kénitra", 40, 2),
    ("facebook", "k305", "Appartement vue mer Mehdia plage", "Location à l'année, 2 chambres.", 4500, 2, 75, True, None, "Mehdia", 18, 3),
]

# (source, id, title, description, price, bedrooms, m2, furnished, neighbourhood, city, hours_ago, n_photos)
RABAT_DEMO = [
    ("avito", "r401", "Appartement 2 chambres à louer Agdal", "Proche tramway et facultés, ascenseur, concierge.", 7500, 2, 90, False, "Agdal", "Rabat", 4, 4),
    ("facebook", "r402", "Appartement meublé Hay Riad, vue jardin", "3 chambres, 2 SDB, parking sous-sol. Longue durée.", 12000, 3, 140, True, "Hay Riad", "Rabat", 13, 5),
    ("avito", "r403", "شقة للكراء حي السويسي", "شقة من 3 غرف وصالون، حديقة", 15000, 3, 170, False, "Souissi", "Rabat", 28, 3),
    ("facebook", "r404", "Studio meublé Océan, proche plage", "Studio rénové quartier de l'Océan, idéal cadre.", 4500, 0, 38, True, None, "Rabat", 36, 2),
    ("avito", "r405", "Appartement à louer Hassan, centre-ville", "2 chambres, balcon, à deux pas de la Tour Hassan.", 6800, 2, 85, False, "Hassan", "Rabat", 50, 3),
    # proximity to Rabat is not Rabat → hidden as "Outside Rabat"
    ("facebook", "r406", "Appartement à louer Témara", "À 10 min de Rabat, résidence fermée.", 4200, 2, 80, False, None, "Témara", 20, 2),
]

# (source, id, title, description, price, bedrooms, m2, furnished, neighbourhood, city, hours_ago, n_photos)
TEMARA_DEMO = [
    ("avito", "t501", "Appartement 2 chambres à louer Massira 2", "Résidence fermée, ascenseur, proche Marjane.", 3800, 2, 80, False, "Massira", "Témara", 6, 3),
    ("facebook", "t502", "Appartement meublé Wifak, proche plage", "3 chambres, salon, terrasse. Longue durée.", 5500, 3, 115, True, "Wifak", "Témara", 16, 4),
    ("avito", "t503", "شقة للكراء أولاد مطاع", "شقة من غرفتين وصالون، الطابق الأول", 3000, 2, 70, False, None, "Témara", 30, 2),
    ("facebook", "t504", "Appartement à louer Témara, à 10 min de Rabat", "2 chambres, double façade, parking.", 4200, 2, 85, False, None, "Témara", 44, 3),
    # Rabat district, not a proximity mention → hidden as "Outside Témara"
    ("avito", "t505", "Appartement à louer Hay Riad", "Standing, 3 chambres, 2 SDB.", 9500, 3, 130, False, "Hay Riad", "Rabat", 22, 3),
]

# later scrapes saw a lower price
PRICE_DROPS = {"a102": 6000, "a109": 10200, "f202": 5600}
# the user's own marks: (status, note)
MY_MARKS = {
    "a103": ("favourite", "Owner speaks Arabic only — call after 6 pm"),
    "a105": ("favourite", None),
    "f201": ("contacted", "Visit Thursday 17:00, ask about the deposit"),
    "a104": ("not_interested", None),
    "k302": ("favourite", "Near the station — 10 min walk"),
    "r402": ("contacted", "Agent says the price is negotiable"),
    "t502": ("favourite", None),
}


def seed(path: Path) -> None:
    if path.exists():
        path.unlink()
    conn = storage.connect(path)
    now = datetime.now()
    for src, sid, title, desc, price, bed, pieces, m2, furn, hood, hours, nph in DEMO:
        l = RawListing(
            source=src, source_id=sid, area=AREA,
            url=f"https://www.avito.ma/fr/sale/appartements/{sid}.htm" if src == "avito"
            else f"https://www.facebook.com/marketplace/item/{sid}/",
            title=title, description=desc, price_mad=price, city="Salé", neighbourhood=hood,
            rooms_pieces=pieces, bedrooms=bed, surface_m2=m2, furnished=furn, photos=pic(sid, nph),
        )
        storage.upsert_listings(conn, [l], now - timedelta(hours=hours))
        if sid in PRICE_DROPS:  # the landlord lowered the price on a later scrape
            l.price_mad = PRICE_DROPS[sid]
            storage.upsert_listings(conn, [l], now - timedelta(hours=max(hours - 30, 1) if hours > 31 else hours / 2))
    for src, sid, title, desc, price, bed, m2, furn, hood, city, hours, nph in KENITRA_DEMO:
        storage.upsert_listings(conn, [RawListing(
            source=src, source_id=sid, area="kenitra",
            url=f"https://www.avito.ma/fr/kenitra/appartements/{sid}.htm" if src == "avito"
            else f"https://www.facebook.com/marketplace/item/{sid}/",
            title=title, description=desc, price_mad=price, city=city, neighbourhood=hood,
            bedrooms=bed, surface_m2=m2, furnished=furn, photos=pic(sid, nph),
        )], now - timedelta(hours=hours))
    for src, sid, title, desc, price, bed, m2, furn, hood, city, hours, nph in RABAT_DEMO:
        storage.upsert_listings(conn, [RawListing(
            source=src, source_id=sid, area="rabat",
            url=f"https://www.avito.ma/fr/rabat/appartements/{sid}.htm" if src == "avito"
            else f"https://www.facebook.com/marketplace/item/{sid}/",
            title=title, description=desc, price_mad=price, city=city, neighbourhood=hood,
            bedrooms=bed, surface_m2=m2, furnished=furn, photos=pic(sid, nph),
        )], now - timedelta(hours=hours))
    for src, sid, title, desc, price, bed, m2, furn, hood, city, hours, nph in TEMARA_DEMO:
        storage.upsert_listings(conn, [RawListing(
            source=src, source_id=sid, area="temara",
            url=f"https://www.avito.ma/fr/temara/appartements/{sid}.htm" if src == "avito"
            else f"https://www.facebook.com/marketplace/item/{sid}/",
            title=title, description=desc, price_mad=price, city=city, neighbourhood=hood,
            bedrooms=bed, surface_m2=m2, furnished=furn, photos=pic(sid, nph),
        )], now - timedelta(hours=hours))
    for r in storage.all_rows(conn):
        storage.set_classification(conn, r.id, classify(r))
    for dup, orig in find_duplicates(storage.all_rows(conn)).items():
        storage.set_duplicate_of(conn, dup, orig)
    by_sid = {r.source_id: r.id for r in storage.all_rows(conn)}
    for sid, (status, note) in MY_MARKS.items():
        storage.set_user_status(conn, by_sid[sid], status)
        storage.set_note(conn, by_sid[sid], note)
    for src in ("avito", "facebook"):
        ids = {d[1] for d in DEMO if d[0] == src}
        storage.record_run(conn, src, AREA, "ok", ids, now - timedelta(minutes=40 if src == "avito" else 190))
    conn.close()


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "data/demo.db")
    seed(target)
    rows = storage.all_rows(storage.connect(target))
    print(f"seeded {len(rows)} listings into {target}")
    for r in rows:
        print(f"  {r.effective_category:15} dup={r.duplicate_of!s:5} {r.title[:60]}")
