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
}
