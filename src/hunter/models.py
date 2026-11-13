"""Shared data model. Owned by the supervisor — workers: do not edit."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

Source = Literal["avito", "facebook"]
SOURCES: tuple[str, ...] = ("avito", "facebook")

Category = Literal["rental_monthly", "sale", "short_term", "room_or_shared", "house_villa", "wanted", "not_apartment", "out_of_area", "bad_price", "unknown"]
CATEGORIES: tuple[str, ...] = (
    "rental_monthly", "sale", "short_term", "room_or_shared", "house_villa", "wanted", "not_apartment", "out_of_area", "bad_price", "unknown",
)

# Kinds of hidden listings, in precedence order. Categories not listed here are visible.
HIDDEN_KINDS: tuple[str, ...] = (
    "not_interested", "sale", "short_term", "room_or_shared", "house_villa", "wanted", "not_apartment", "out_of_area", "bad_price", "duplicate", "stale",
)

# The user's own marks on a listing ("not_interested" hides it).
UserStatus = Literal["favourite", "contacted", "not_interested"]
USER_STATUSES: tuple[str, ...] = ("favourite", "contacted", "not_interested")

PricePeriod = Literal["month", "day", "week", "total"]

# Ticked features a source reports (Avito's checkbox ids). "furnished" has its own field.
AMENITIES: tuple[str, ...] = (
    "parking", "elevator", "airconditioner", "heater", "balcony", "terrace", "security", "janitor", "furnished_kitchen",
)

# A listing whose source time was bumped this long after its real posting date is a repost, not a new offer.
REPOSTED_AFTER = timedelta(days=7)


@dataclass
class RawListing:
    source: Source
    source_id: str
    area: str
    url: str
    title: str
    description: str | None = None
    price_mad: int | None = None
    price_period: PricePeriod | None = None
    city: str | None = None
    neighbourhood: str | None = None
    rooms_pieces: int | None = None
    bedrooms: int | None = None
    surface_m2: int | None = None
    floor: int | None = None  # storey: 0 = ground floor (RDC), 1 = first floor, ...
    furnished: bool | None = None
    property_type: str | None = None
    photos: list[str] = field(default_factory=list)
    # When the ad was FIRST posted. For Avito this is estimated from the ad number when the
    # site's own time has been reset by a bump; the site's time goes in refreshed_at.
    posted_at: datetime | None = None
    refreshed_at: datetime | None = None  # last "bump"/refresh time as the source shows it, if it has one
    amenities: list[str] = field(default_factory=list)  # subset of AMENITIES the source says are present


@dataclass
class Classification:
    category: Category
    reasons: list[str]


@dataclass
class ScrapeResult:
    listings: list[RawListing]
    status: Literal["ok", "login_required", "error"]
    error: str | None = None


_EPOCH = datetime(1970, 1, 1)


@dataclass
class ListingRow(RawListing):
    id: int = 0
    category: Category = "unknown"
    reasons: list[str] = field(default_factory=list)
    classified: bool = False
    override_category: Category | None = None
    duplicate_of: int | None = None
    stale: bool = False
    first_seen: datetime = _EPOCH
    last_seen: datetime = _EPOCH
    user_status: UserStatus | None = None
    note: str | None = None
    prev_price: int | None = None  # price before the last price change
    price_changed_at: datetime | None = None

    @property
    def price_drop(self) -> int | None:
        """MAD the price went down at its last change, or None."""
        if self.prev_price is not None and self.price_mad is not None and self.price_mad < self.prev_price:
            return self.prev_price - self.price_mad
        return None

    @property
    def reposted(self) -> bool:
        """True when the source's time was refreshed well after the ad was first posted (an old ad bumped)."""
        return (self.posted_at is not None and self.refreshed_at is not None
                and self.refreshed_at - self.posted_at >= REPOSTED_AFTER)

    @property
    def effective_category(self) -> Category:
        return self.override_category or self.category

    @property
    def effective_rooms(self) -> int | None:
        if self.bedrooms is not None:
            return self.bedrooms
        if self.rooms_pieces is not None:
            return max(self.rooms_pieces - 1, 0)
        return None

    @property
    def hidden_kind(self) -> str | None:
        if self.user_status == "not_interested":
            return "not_interested"
        if self.effective_category in HIDDEN_KINDS:
            return self.effective_category
        if self.duplicate_of is not None:
            return "duplicate"
        if self.stale:
            return "stale"
        return None


@dataclass
class ListingFilter:
    area: str | None = None
    neighbourhood: str | None = None
    min_price: int | None = None
    max_price: int | None = None
    min_rooms: int | None = 2
    min_surface: int | None = None
    furnished: bool | None = None
    sources: tuple[str, ...] = SOURCES
    posted_within_days: int | None = None
    show: str = "visible"  # "visible" or one of HIDDEN_KINDS
    user_status: str | None = None  # "favourite", "contacted", or "mine" (= either of those)
