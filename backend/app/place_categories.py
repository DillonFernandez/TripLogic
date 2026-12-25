"""Defines the place types and search wording the app understands."""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True, slots=True)
class PlaceCategory:
    provider_category_id: str
    official_name: str


HOTEL_CATEGORY = PlaceCategory(
    provider_category_id="kindhotel",
    official_name="Hotel",
)

RESTAURANT_CATEGORY = PlaceCategory(
    provider_category_id="kindrestaurant",
    official_name="Restaurant",
)


ATTRACTION_CATEGORIES: tuple[PlaceCategory, ...] = (
    PlaceCategory("museum", "Museum"),
    PlaceCategory("artmuseum", "Art Museum"),
    PlaceCategory("historymuseum", "History Museum"),
    PlaceCategory("sciencemuseum", "Science Museum"),
    PlaceCategory("artgallery", "Art Gallery"),
    PlaceCategory("culturalcenter", "Cultural Center"),
    PlaceCategory("performingartsvenue", "Performing Arts Venue"),
    PlaceCategory("amphitheater", "Amphitheater"),
    PlaceCategory("concerthall", "Concert Hall"),
    PlaceCategory("operahouse", "Opera House"),
    PlaceCategory("theater", "Theater"),
    PlaceCategory("exhibit", "Exhibit"),
    PlaceCategory("publicart", "Public Art"),
    PlaceCategory("outdoorsculpture", "Outdoor Sculpture"),
    PlaceCategory("streetart", "Street Art"),
    PlaceCategory("sculpturegarden", "Sculpture Garden"),
    PlaceCategory("historicandprotectedsite", "Historic and Protected Site"),
    PlaceCategory("monument", "Monument"),
    PlaceCategory("memorialsite", "Memorial Site"),
    PlaceCategory("palace", "Palace"),
    PlaceCategory("castle", "Castle"),
    PlaceCategory("lighthouse", "Lighthouse"),
    PlaceCategory("bridge", "Bridge"),
    PlaceCategory("fountain", "Fountain"),
    PlaceCategory("spiritualcenter", "Spiritual Center"),
    PlaceCategory("buddhisttemple", "Buddhist Temple"),
    PlaceCategory("hindutemple", "Hindu Temple"),
    PlaceCategory("church", "Church"),
    PlaceCategory("mosque", "Mosque"),
    PlaceCategory("shrine", "Shrine"),
    PlaceCategory("monastery", "Monastery"),
    PlaceCategory("temple", "Temple"),
    PlaceCategory("confuciantemple", "Confucian Temple"),
    PlaceCategory("sikhtemple", "Sikh Temple"),
    PlaceCategory("synagogue", "Synagogue"),
    PlaceCategory("sceniclookout", "Scenic Lookout"),
    PlaceCategory("hill", "Hill"),
    PlaceCategory("waterfront", "Waterfront"),
    PlaceCategory("botanicalgarden", "Botanical Garden"),
    PlaceCategory("garden", "Garden"),
    PlaceCategory("park", "Park"),
    PlaceCategory("nationalpark", "National Park"),
    PlaceCategory("naturalpark", "Natural Park"),
    PlaceCategory("stateorprovincialpark", "State or Provincial Park"),
    PlaceCategory("urbanpark", "Urban Park"),
    PlaceCategory("mountain", "Mountain"),
    PlaceCategory("waterfall", "Waterfall"),
    PlaceCategory("beach", "Beach"),
    PlaceCategory("lake", "Lake"),
    PlaceCategory("river", "River"),
    PlaceCategory("cave", "Cave"),
    PlaceCategory("forest", "Forest"),
    PlaceCategory("island", "Island"),
    PlaceCategory("hotspring", "Hot Spring"),
    PlaceCategory("bay", "Bay"),
    PlaceCategory("reservoir", "Reservoir"),
    PlaceCategory("dam", "Dam"),
    PlaceCategory("harborormarina", "Harbor or Marina"),
    PlaceCategory("naturepreserve", "Nature Preserve"),
    PlaceCategory("zoo", "Zoo"),
    PlaceCategory("aquarium", "Aquarium"),
    PlaceCategory("hikingtrail", "Hiking Trail"),
    PlaceCategory("biketrail", "Bike Trail"),
    PlaceCategory("divespot", "Dive Spot"),
    PlaceCategory("surfspot", "Surf Spot"),
    PlaceCategory("rockclimbingspot", "Rock Climbing Spot"),
    PlaceCategory("campground", "Campground"),
    PlaceCategory("amusementpark", "Amusement Park"),
    PlaceCategory("attraction", "Attraction"),
    PlaceCategory("waterpark", "Water Park"),
    PlaceCategory("arcade", "Arcade"),
    PlaceCategory("escaperoom", "Escape Room"),
    PlaceCategory("gokarttrack", "Go Kart Track"),
    PlaceCategory("minigolfcourse", "Mini Golf Course"),
    PlaceCategory("planetarium", "Planetarium"),
    PlaceCategory("observatory", "Observatory"),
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


# Returns the IDs for the given type names. A misspelled name fails at startup instead of
# being missed later.
def _category_ids(*official_names: str) -> tuple[str, ...]:
    return tuple(
        CATEGORIES_BY_OFFICIAL_NAME[name].provider_category_id
        for name in official_names
    )


HOTEL_CATEGORY_ID = HOTEL_CATEGORY.provider_category_id
RESTAURANT_CATEGORY_ID = RESTAURANT_CATEGORY.provider_category_id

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


# Reduces text to plain lower-case words.
def normalize_attraction_intent_text(value: str) -> str:
    normalized = value.casefold().replace("’", "'").replace("“", '"')
    normalized = normalized.replace("”", '"').replace("—", " ").replace("–", " ")
    normalized = normalized.replace("'", "")
    normalized = re.sub(r"[^a-z0-9\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


# Tells whether a phrase appears as whole words.
def _contains_normalized_phrase(text: str, phrase: str) -> bool:
    return f" {phrase} " in f" {text} "


# Finds the kinds of attraction named in the text. The romantic set already contains scenic places,
# so the general one is left out when both match.
def resolve_attraction_intent_presets(values: tuple[str, ...]) -> tuple[str, ...]:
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

    if (
        "romantic_scenic_places" in matched_presets
        and "scenic_places" in matched_presets
    ):
        matched_presets.remove("scenic_places")

    return tuple(matched_presets)


# Removes phrases such as "surprise me" that name no kind of place.
def strip_generic_attraction_signals(value: str) -> str:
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
