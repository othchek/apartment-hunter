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
        # Salé (FB location id), 10 km radius covers Sala Al Jadida (~8 km from Salé's centroid), newest first
        aliases=(
            "sala al jadida", "sala el jadida", "sala jadida", "sala aljadida", "sala eljadida",
            "sale al jadida", "sale el jadida", "sale jadida", "sala jdida", "sla jdida", "sla el jadida",
            "salé la nouvelle", "sale la nouvelle", "sala la nouvelle", "sla la nouvelle", "sla al jadida",
            "سلا الجديدة", "سلا الجديده", "سلا جديدة",
        ),
        facebook_url="https://www.facebook.com/marketplace/108085075885850/propertyrentals?radius=10&sortBy=creation_time_descend&exact=false",
    ),
}
