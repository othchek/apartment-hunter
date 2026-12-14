from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DB_PATH = PROJECT_ROOT / "data" / "hunter.db"
PROFILE_DIR = PROJECT_ROOT / "browser-profile"


@dataclass(frozen=True)
class Area:
    slug: str
    label: str
    city: str
    avito_url: str  # filled in by Task S1
    facebook_url: str  # filled in by Task S2
    # Spellings that mean "this area" in listing text (normalized: lowercase, no accents).
    aliases: tuple[str, ...] = ()
    # "district": one part of a city (other districts of `city` are out of area);
    # "city": the whole city (anything in `city` is in area).
    scope: str = "district"


AREAS: dict[str, Area] = {
    "sala-al-jadida": Area(
        slug="sala-al-jadida",
        label="Sala Al Jadida",
        city="Salé",
        avito_url="https://www.avito.ma/fr/sale/sala_el_jadida/appartements-%C3%A0_louer",
        aliases=(
            "sala al jadida", "sala el jadida", "sala jadida", "sala aljadida", "sala eljadida",
            "sale al jadida", "sale el jadida", "sale jadida", "sala jdida", "sla jdida", "sla el jadida",
            "salé la nouvelle", "sale la nouvelle", "sala la nouvelle", "sla la nouvelle", "sla al jadida",
            "سلا الجديدة", "سلا الجديده", "سلا جديدة",
        ),
        # Salé's FB location id, re-centred on Sala Al Jadida (OSM suburb centre) with a 4 km radius:
        # FB's own query echoes buyLocation 33.999,-6.743 / radius 4000; recon: 54/54 cards in Salé, 0 Rabat.
        facebook_url=(
            "https://www.facebook.com/marketplace/108085075885850/propertyrentals"
            "?latitude=33.999&longitude=-6.743&radius=4&sortBy=creation_time_descend&exact=false"
        ),
    ),
    "kenitra": Area(
        slug="kenitra",
        label="Kénitra",
        city="Kénitra",
        scope="city",
        aliases=("kenitra", "knitra", "qnitra", "kenitra ville", "القنيطرة", "قنيطرة"),
        # city-wide; the ASCII slug matters ("k%C3%A9nitra" silently falls back to all of Morocco)
        avito_url="https://www.avito.ma/fr/kenitra/appartements-%C3%A0_louer",
        # Kénitra's FB location id, centred on the city (OSM bbox centre) with 7 km radius: whole city.
        # FB echoes buyLocation 34.25,-6.5833 / radius 7000; recon: 49/54 cards Kenitra, 5 Mehdia, 0 Rabat/Salé.
        facebook_url=(
            "https://www.facebook.com/marketplace/110671262287922/propertyrentals"
            "?latitude=34.256&longitude=-6.582&radius=7&sortBy=creation_time_descend&exact=false"
        ),
    ),
    "rabat": Area(
        slug="rabat",
        label="Rabat",
        city="Rabat",
        scope="city",
        aliases=("rabat", "rbat", "الرباط"),
        # Avito city-wide search; recon 2026-11-16: 37/37 cards city "Rabat" (no Salé/Témara), 3842 ads,
        # neighbourhoods Hay Riad 16, Agdal 11, Souissi 3, Hassan 3, Diour Jamaa 2, Guich Oudaya 1.
        avito_url="https://www.avito.ma/fr/rabat/appartements-%C3%A0_louer",
        # Rabat's FB location id (city_page "Rabat, Morocco"), centred on the city (Agdal/Hassan),
        # radius 5 km: Hay Riad, Souissi, Océan, Yacoub El Mansour, Oudayas; Salé's centre is ~7 km and
        # Témara's ~8 km away. FB echoes buyLocation 33.9865,-6.8517 / radius 5000. Recon 2026-11-16:
        # 5 km -> 54/54 cards Rabat, 0 Salé, 0 Témara; 6 km -> 49 Rabat, 4 Salé, 1 Temara (so not 6).
        # Some "Rabat"-labelled cards still describe Salé/Témara flats in their text (left to classify).
        facebook_url=(
            "https://www.facebook.com/marketplace/107930952574950/propertyrentals"
            "?latitude=33.985&longitude=-6.85&radius=5&sortBy=creation_time_descend&exact=false"
        ),
    ),
    "temara": Area(
        slug="temara",
        label="Témara",
        city="Témara",
        scope="city",
        aliases=("temara", "tmara", "تمارة", "تماره"),
        # Avito city-wide search (ASCII slug); recon 2026-12-14: 35/35 cards city "Temara" (no Rabat),
        # 1546 ads, neighbourhoods Wifak 13, Autre secteur 10, Harhoura 5, Riad Oulad Mtaa 4, Nahda-1 1,
        # Oued Eddahab 1, Val d'or 1. Avito files Harhoura under Témara; 2 "Autre secteur" ads say
        # "à Skhirat" / "à Rabat" in their title (left to classify).
        avito_url="https://www.avito.ma/fr/temara/appartements-%C3%A0_louer",
        # Témara's FB location id (city_page "Temara"; the /marketplace/temara/ slug does not resolve and
        # falls back to a 65 km default), re-centred on the city (Wifak/Massira/Hay Nahda), radius 4 km:
        # Hay Riad/Souissi and Harhoura start ~5 km out, Skhirat ~14 km. FB echoes buyLocation
        # 33.92,-6.905 / radius 4000. Recon 2026-12-14: 84/84 cards Temara, 0 Rabat, 0 Harhoura,
        # 0 Skhirat, 0 other. A few card titles still name Hay Riad/Harhoura/Skhirat (left to classify).
        facebook_url=(
            "https://www.facebook.com/marketplace/111916645492261/propertyrentals"
            "?latitude=33.92&longitude=-6.905&radius=4&sortBy=creation_time_descend&exact=false"
        ),
    ),
}
