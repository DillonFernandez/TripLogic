"""Immutable Trip Logic search intents with local semantic identifiers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Mapping


class PlaceCategoryFamily(str, Enum):
    """Trip Logic family for a verified Open Places category."""

    HOTEL = "hotel"
    RESTAURANT = "restaurant"
    MUSEUMS = "museums"
    ART_AND_CULTURE = "art_and_culture"
    HERITAGE = "heritage"
    SPIRITUAL = "spiritual"
    SCENIC = "scenic"
    PARKS_AND_GARDENS = "parks_and_gardens"
    NATURAL_FEATURES = "natural_features"
    WILDLIFE = "wildlife"
    TRAILS_AND_OUTDOORS = "trails_and_outdoors"
    FAMILY = "family"
    EDUCATIONAL = "educational"


@dataclass(frozen=True, slots=True)
class PlaceCategory:
    """One verified Open Places category and its Trip Logic classification."""

    provider_category_id: str
    official_name: str
    family: PlaceCategoryFamily
    generic_discovery: bool = False
    parent_name: str | None = None


HOTEL_CATEGORY = PlaceCategory(
    provider_category_id="kindhotel",
    official_name="Hotel",
    family=PlaceCategoryFamily.HOTEL,
    parent_name="Lodging",
)

RESTAURANT_CATEGORY = PlaceCategory(
    provider_category_id="kindrestaurant",
    official_name="Restaurant",
    family=PlaceCategoryFamily.RESTAURANT,
    parent_name="Dining and Drinking",
)


ATTRACTION_CATEGORIES: tuple[PlaceCategory, ...] = (
    # Museums
    PlaceCategory(
        "museum",
        "Museum",
        PlaceCategoryFamily.MUSEUMS,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "artmuseum",
        "Art Museum",
        PlaceCategoryFamily.MUSEUMS,
        parent_name="Museum",
    ),
    PlaceCategory(
        "historymuseum",
        "History Museum",
        PlaceCategoryFamily.MUSEUMS,
        parent_name="Museum",
    ),
    PlaceCategory(
        "sciencemuseum",
        "Science Museum",
        PlaceCategoryFamily.MUSEUMS,
        parent_name="Museum",
    ),
    # Art and culture
    PlaceCategory(
        "artgallery",
        "Art Gallery",
        PlaceCategoryFamily.ART_AND_CULTURE,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "culturalcenter",
        "Cultural Center",
        PlaceCategoryFamily.ART_AND_CULTURE,
        generic_discovery=True,
        parent_name="Community and Government",
    ),
    PlaceCategory(
        "performingartsvenue",
        "Performing Arts Venue",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "amphitheater",
        "Amphitheater",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Performing Arts Venue",
    ),
    PlaceCategory(
        "concerthall",
        "Concert Hall",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Performing Arts Venue",
    ),
    PlaceCategory(
        "operahouse",
        "Opera House",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Performing Arts Venue",
    ),
    PlaceCategory(
        "theater",
        "Theater",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Performing Arts Venue",
    ),
    PlaceCategory(
        "exhibit",
        "Exhibit",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "publicart",
        "Public Art",
        PlaceCategoryFamily.ART_AND_CULTURE,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "outdoorsculpture",
        "Outdoor Sculpture",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Public Art",
    ),
    PlaceCategory(
        "streetart",
        "Street Art",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Public Art",
    ),
    PlaceCategory(
        "sculpturegarden",
        "Sculpture Garden",
        PlaceCategoryFamily.ART_AND_CULTURE,
        parent_name="Landmarks and Outdoors",
    ),
    # Heritage and landmarks
    PlaceCategory(
        "historicandprotectedsite",
        "Historic and Protected Site",
        PlaceCategoryFamily.HERITAGE,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "monument",
        "Monument",
        PlaceCategoryFamily.HERITAGE,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "memorialsite",
        "Memorial Site",
        PlaceCategoryFamily.HERITAGE,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "palace",
        "Palace",
        PlaceCategoryFamily.HERITAGE,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "castle",
        "Castle",
        PlaceCategoryFamily.HERITAGE,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "lighthouse",
        "Lighthouse",
        PlaceCategoryFamily.HERITAGE,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "bridge",
        "Bridge",
        PlaceCategoryFamily.HERITAGE,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "fountain",
        "Fountain",
        PlaceCategoryFamily.HERITAGE,
        parent_name="Landmarks and Outdoors",
    ),
    # Spiritual places
    PlaceCategory(
        "spiritualcenter",
        "Spiritual Center",
        PlaceCategoryFamily.SPIRITUAL,
        generic_discovery=True,
        parent_name="Community and Government",
    ),
    PlaceCategory(
        "buddhisttemple",
        "Buddhist Temple",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "hindutemple",
        "Hindu Temple",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "church",
        "Church",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "mosque",
        "Mosque",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "shrine",
        "Shrine",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "monastery",
        "Monastery",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "temple",
        "Temple",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "confuciantemple",
        "Confucian Temple",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "sikhtemple",
        "Sikh Temple",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    PlaceCategory(
        "synagogue",
        "Synagogue",
        PlaceCategoryFamily.SPIRITUAL,
        parent_name="Spiritual Center",
    ),
    # Scenic places. Mountain is classified as a natural feature below.
    PlaceCategory(
        "sceniclookout",
        "Scenic Lookout",
        PlaceCategoryFamily.SCENIC,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "hill",
        "Hill",
        PlaceCategoryFamily.SCENIC,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "waterfront",
        "Waterfront",
        PlaceCategoryFamily.SCENIC,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    # Parks and gardens
    PlaceCategory(
        "botanicalgarden",
        "Botanical Garden",
        PlaceCategoryFamily.PARKS_AND_GARDENS,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "garden",
        "Garden",
        PlaceCategoryFamily.PARKS_AND_GARDENS,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "park",
        "Park",
        PlaceCategoryFamily.PARKS_AND_GARDENS,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "nationalpark",
        "National Park",
        PlaceCategoryFamily.PARKS_AND_GARDENS,
        generic_discovery=True,
        parent_name="Park",
    ),
    PlaceCategory(
        "naturalpark",
        "Natural Park",
        PlaceCategoryFamily.PARKS_AND_GARDENS,
        generic_discovery=True,
        parent_name="Park",
    ),
    PlaceCategory(
        "stateorprovincialpark",
        "State or Provincial Park",
        PlaceCategoryFamily.PARKS_AND_GARDENS,
        parent_name="Park",
    ),
    PlaceCategory(
        "urbanpark",
        "Urban Park",
        PlaceCategoryFamily.PARKS_AND_GARDENS,
        parent_name="Park",
    ),
    # Natural features
    PlaceCategory(
        "mountain",
        "Mountain",
        PlaceCategoryFamily.NATURAL_FEATURES,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "waterfall",
        "Waterfall",
        PlaceCategoryFamily.NATURAL_FEATURES,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "beach",
        "Beach",
        PlaceCategoryFamily.NATURAL_FEATURES,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "lake",
        "Lake",
        PlaceCategoryFamily.NATURAL_FEATURES,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "river",
        "River",
        PlaceCategoryFamily.NATURAL_FEATURES,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "cave",
        "Cave",
        PlaceCategoryFamily.NATURAL_FEATURES,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "forest",
        "Forest",
        PlaceCategoryFamily.NATURAL_FEATURES,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "island",
        "Island",
        PlaceCategoryFamily.NATURAL_FEATURES,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "hotspring",
        "Hot Spring",
        PlaceCategoryFamily.NATURAL_FEATURES,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "bay",
        "Bay",
        PlaceCategoryFamily.NATURAL_FEATURES,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "reservoir",
        "Reservoir",
        PlaceCategoryFamily.NATURAL_FEATURES,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "dam",
        "Dam",
        PlaceCategoryFamily.NATURAL_FEATURES,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "harborormarina",
        "Harbor or Marina",
        PlaceCategoryFamily.NATURAL_FEATURES,
        parent_name="Landmarks and Outdoors",
    ),
    # Wildlife. Nature Preserve is grouped here because it is the closest
    # verified provider category for wildlife reserves and sanctuaries.
    PlaceCategory(
        "naturepreserve",
        "Nature Preserve",
        PlaceCategoryFamily.WILDLIFE,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "zoo",
        "Zoo",
        PlaceCategoryFamily.WILDLIFE,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "aquarium",
        "Aquarium",
        PlaceCategoryFamily.WILDLIFE,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    # Trails and outdoor visitor activities
    PlaceCategory(
        "hikingtrail",
        "Hiking Trail",
        PlaceCategoryFamily.TRAILS_AND_OUTDOORS,
        generic_discovery=True,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "biketrail",
        "Bike Trail",
        PlaceCategoryFamily.TRAILS_AND_OUTDOORS,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "divespot",
        "Dive Spot",
        PlaceCategoryFamily.TRAILS_AND_OUTDOORS,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "surfspot",
        "Surf Spot",
        PlaceCategoryFamily.TRAILS_AND_OUTDOORS,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "rockclimbingspot",
        "Rock Climbing Spot",
        PlaceCategoryFamily.TRAILS_AND_OUTDOORS,
        parent_name="Landmarks and Outdoors",
    ),
    PlaceCategory(
        "campground",
        "Campground",
        PlaceCategoryFamily.TRAILS_AND_OUTDOORS,
        parent_name="Landmarks and Outdoors",
    ),
    # Family attractions and activities
    PlaceCategory(
        "amusementpark",
        "Amusement Park",
        PlaceCategoryFamily.FAMILY,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "attraction",
        "Attraction",
        PlaceCategoryFamily.FAMILY,
        parent_name="Amusement Park",
    ),
    PlaceCategory(
        "waterpark",
        "Water Park",
        PlaceCategoryFamily.FAMILY,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "arcade",
        "Arcade",
        PlaceCategoryFamily.FAMILY,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "escaperoom",
        "Escape Room",
        PlaceCategoryFamily.FAMILY,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "gokarttrack",
        "Go Kart Track",
        PlaceCategoryFamily.FAMILY,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "minigolfcourse",
        "Mini Golf Course",
        PlaceCategoryFamily.FAMILY,
        parent_name="Arts and Entertainment",
    ),
    # Educational visitor attractions
    PlaceCategory(
        "planetarium",
        "Planetarium",
        PlaceCategoryFamily.EDUCATIONAL,
        generic_discovery=True,
        parent_name="Arts and Entertainment",
    ),
    PlaceCategory(
        "observatory",
        "Observatory",
        PlaceCategoryFamily.EDUCATIONAL,
        generic_discovery=True,
        parent_name="Community and Government",
    ),
)


ALL_PLACE_CATEGORIES: tuple[PlaceCategory, ...] = (
    HOTEL_CATEGORY,
    RESTAURANT_CATEGORY,
    *ATTRACTION_CATEGORIES,
)

CATEGORIES_BY_ID: Mapping[str, PlaceCategory] = MappingProxyType(
    {
        category.provider_category_id: category
        for category in ALL_PLACE_CATEGORIES
    }
)

CATEGORIES_BY_OFFICIAL_NAME: Mapping[str, PlaceCategory] = MappingProxyType(
    {category.official_name: category for category in ALL_PLACE_CATEGORIES}
)

if len(CATEGORIES_BY_ID) != len(ALL_PLACE_CATEGORIES):
    raise RuntimeError("Open Places provider category IDs must be unique.")

if len(CATEGORIES_BY_OFFICIAL_NAME) != len(ALL_PLACE_CATEGORIES):
    raise RuntimeError("Open Places official category names must be unique.")


def _category_ids(*official_names: str) -> tuple[str, ...]:
    return tuple(
        CATEGORIES_BY_OFFICIAL_NAME[name].provider_category_id
        for name in official_names
    )


HOTEL_CATEGORY_ID = HOTEL_CATEGORY.provider_category_id
RESTAURANT_CATEGORY_ID = RESTAURANT_CATEGORY.provider_category_id

ACTIVE_ATTRACTION_CATEGORY_IDS = _category_ids(
    "Museum",
    "Historic and Protected Site",
    "Spiritual Center",
)


GENERIC_ATTRACTION_GROUPS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "heritage_and_culture": _category_ids(
            "Museum",
            "Art Gallery",
            "Cultural Center",
            "Public Art",
            "Historic and Protected Site",
            "Monument",
            "Palace",
            "Spiritual Center",
        ),
        "landscapes_and_water": _category_ids(
            "Scenic Lookout",
            "Waterfall",
            "Beach",
            "Mountain",
            "Cave",
            "Lake",
            "Forest",
            "Waterfront",
        ),
        "parks_wildlife_and_outdoors": _category_ids(
            "Botanical Garden",
            "National Park",
            "Natural Park",
            "Nature Preserve",
            "Hiking Trail",
            "Zoo",
            "Aquarium",
            "Island",
        ),
        "family_and_learning": _category_ids(
            "Amusement Park",
            "Water Park",
            "Planetarium",
            "Observatory",
        ),
    }
)


INTENT_CATEGORY_PRESETS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "temples": _category_ids(
            "Buddhist Temple",
            "Hindu Temple",
            "Temple",
            "Shrine",
            "Monastery",
        ),
        "historic_places": _category_ids(
            "Historic and Protected Site",
            "Monument",
            "Memorial Site",
            "Palace",
            "Castle",
            "Lighthouse",
        ),
        "museums": _category_ids("Museum"),
        "art_galleries": _category_ids("Art Gallery"),
        "waterfalls": _category_ids("Waterfall"),
        "beaches": _category_ids("Beach"),
        "wildlife": _category_ids(
            "Nature Preserve",
            "National Park",
            "Natural Park",
            "Zoo",
            "Aquarium",
        ),
        "nature": _category_ids(
            "Nature Preserve",
            "National Park",
            "Natural Park",
            "Forest",
            "Mountain",
            "Waterfall",
            "Lake",
            "Cave",
        ),
        "scenic_places": _category_ids(
            "Scenic Lookout",
            "Mountain",
            "Hill",
            "Waterfall",
            "Waterfront",
        ),
        "parks": _category_ids(
            "National Park",
            "Natural Park",
            "State or Provincial Park",
            "Urban Park",
        ),
        "botanical_gardens": _category_ids("Botanical Garden"),
        "hiking": _category_ids(
            "Hiking Trail",
            "Mountain",
            "Nature Preserve",
        ),
        "family_attractions": _category_ids(
            "Amusement Park",
            "Water Park",
            "Zoo",
            "Aquarium",
            "Planetarium",
            "Science Museum",
        ),
        "fun_things_to_do": _category_ids(
            "Amusement Park",
            "Water Park",
            "Arcade",
            "Escape Room",
            "Go Kart Track",
            "Mini Golf Course",
        ),
        "romantic_scenic_places": _category_ids(
            "Scenic Lookout",
            "Botanical Garden",
            "Garden",
            "Waterfront",
            "Beach",
            "Lake",
        ),
    }
)


ATTRACTION_INTENT_ALIASES: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "temples": (
            "temple",
            "temples",
            "buddhist temple",
            "buddhist temples",
            "hindu temple",
            "hindu temples",
            "shrine",
            "shrines",
            "monastery",
            "monasteries",
        ),
        "historic_places": (
            "historic",
            "historical",
            "heritage",
            "historic place",
            "historic places",
            "historical place",
            "historical places",
            "historic site",
            "historic sites",
            "historical site",
            "historical sites",
            "monument",
            "monuments",
            "palace",
            "palaces",
            "castle",
            "castles",
            "lighthouse",
            "lighthouses",
        ),
        "museums": (
            "museum",
            "museums",
        ),
        "art_galleries": (
            "art gallery",
            "art galleries",
        ),
        "waterfalls": (
            "waterfall",
            "waterfalls",
        ),
        "beaches": (
            "beach",
            "beaches",
        ),
        "wildlife": (
            "wildlife",
            "wild life",
            "wildlife reserve",
            "wildlife reserves",
            "zoo",
            "zoos",
            "aquarium",
            "aquariums",
            "safari",
            "safaris",
        ),
        "nature": (
            "nature",
            "natural attraction",
            "natural attractions",
            "natural place",
            "natural places",
            "forest",
            "forests",
            "mountain",
            "mountains",
            "cave",
            "caves",
            "lake",
            "lakes",
        ),
        "scenic_places": (
            "scenic",
            "scenic place",
            "scenic places",
            "scenic lookout",
            "scenic lookouts",
            "viewpoint",
            "viewpoints",
            "view point",
            "view points",
        ),
        "parks": (
            "park",
            "parks",
            "national park",
            "national parks",
            "natural park",
            "natural parks",
            "urban park",
            "urban parks",
        ),
        "botanical_gardens": (
            "botanical garden",
            "botanical gardens",
            "botanic garden",
            "botanic gardens",
        ),
        "hiking": (
            "hiking",
            "hike",
            "hikes",
            "hiking trail",
            "hiking trails",
            "trek",
            "treks",
            "trekking",
        ),
        "family_attractions": (
            "family attraction",
            "family attractions",
            "family friendly",
            "kid friendly",
            "kids attractions",
            "children attractions",
        ),
        "fun_things_to_do": (
            "fun things to do",
            "fun activities",
            "amusement park",
            "amusement parks",
            "water park",
            "water parks",
            "arcade",
            "arcades",
            "escape room",
            "escape rooms",
            "go kart",
            "go karts",
            "mini golf",
        ),
        "romantic_scenic_places": (
            "romantic scenic place",
            "romantic scenic places",
            "romantic place",
            "romantic places",
            "romantic view",
            "romantic views",
            "romantic getaway",
            "romantic getaways",
        ),
    }
)


GENERIC_ATTRACTION_SIGNAL_ALIASES: tuple[str, ...] = (
    "surprise me",
    "choose for me",
    "pick for me",
    "anything",
    "anything is fine",
    "anything is okay",
    "anything is ok",
    "no preference",
    "no preferences",
    "no specific preference",
    "i have no clue",
    "i dont have a clue",
    "no clue",
    "first time here",
    "first time visitor",
    "first time in sri lanka",
    "whatever you recommend",
    "i dont mind",
    "i do not mind",
)


if set(ATTRACTION_INTENT_ALIASES) != set(INTENT_CATEGORY_PRESETS):
    raise RuntimeError("Every attraction intent preset must define aliases.")


def normalize_attraction_intent_text(value: str) -> str:
    """Normalize semantic text for deterministic whole-token matching."""

    normalized = value.casefold().replace("’", "'").replace("“", '"')
    normalized = normalized.replace("”", '"').replace("—", " ").replace("–", " ")
    normalized = normalized.replace("'", "")
    normalized = re.sub(r"[^a-z0-9\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


def _contains_normalized_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


def resolve_attraction_intent_presets(values: tuple[str, ...]) -> tuple[str, ...]:
    """Resolve verified preset keys from already-extracted semantic text."""

    normalized_values = tuple(
        normalized
        for value in values
        if (normalized := normalize_attraction_intent_text(value))
    )

    matched_presets = [
        preset_name
        for preset_name, aliases in ATTRACTION_INTENT_ALIASES.items()
        if any(
            _contains_normalized_phrase(normalized_value, alias)
            for normalized_value in normalized_values
            for alias in aliases
        )
    ]

    # The romantic preset is intentionally more specific than the nested
    # scenic wording and already contains the appropriate scenic categories.
    if (
        "romantic_scenic_places" in matched_presets
        and "scenic_places" in matched_presets
    ):
        matched_presets.remove("scenic_places")

    return tuple(matched_presets)


def strip_generic_attraction_signals(value: str) -> str:
    """Remove known no-preference wording without substring matching."""

    tokens = normalize_attraction_intent_text(value).split()

    for alias in sorted(
        GENERIC_ATTRACTION_SIGNAL_ALIASES,
        key=lambda item: len(item.split()),
        reverse=True,
    ):
        alias_tokens = alias.split()
        alias_length = len(alias_tokens)
        index = 0

        while index <= len(tokens) - alias_length:
            if tokens[index : index + alias_length] == alias_tokens:
                del tokens[index : index + alias_length]
                continue

            index += 1

    return " ".join(tokens)
