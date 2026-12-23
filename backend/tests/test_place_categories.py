"""Contracts for Trip Logic's immutable Open Places taxonomy registry."""

from __future__ import annotations

import re
import sys
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.place_categories import (  # noqa: E402
    ACTIVE_ATTRACTION_CATEGORY_IDS,
    ALL_PLACE_CATEGORIES,
    ATTRACTION_INTENT_ALIASES,
    ATTRACTION_CATEGORIES,
    CATEGORIES_BY_ID,
    PlaceCategoryFamily,
    GENERIC_ATTRACTION_GROUPS,
    HOTEL_CATEGORY_ID,
    INTENT_CATEGORY_PRESETS,
    RESTAURANT_CATEGORY_ID,
    resolve_attraction_intent_presets,
)


EXPECTED_ATTRACTION_IDS_BY_NAME = {
    "Museum": "museum",
    "Art Museum": "artmuseum",
    "History Museum": "historymuseum",
    "Science Museum": "sciencemuseum",
    "Art Gallery": "artgallery",
    "Cultural Center": "culturalcenter",
    "Performing Arts Venue": "performingartsvenue",
    "Amphitheater": "amphitheater",
    "Concert Hall": "concerthall",
    "Opera House": "operahouse",
    "Theater": "theater",
    "Exhibit": "exhibit",
    "Public Art": "publicart",
    "Outdoor Sculpture": "outdoorsculpture",
    "Street Art": "streetart",
    "Sculpture Garden": "sculpturegarden",
    "Historic and Protected Site": "historicandprotectedsite",
    "Monument": "monument",
    "Memorial Site": "memorialsite",
    "Palace": "palace",
    "Castle": "castle",
    "Lighthouse": "lighthouse",
    "Bridge": "bridge",
    "Fountain": "fountain",
    "Spiritual Center": "spiritualcenter",
    "Buddhist Temple": "buddhisttemple",
    "Hindu Temple": "hindutemple",
    "Church": "church",
    "Mosque": "mosque",
    "Shrine": "shrine",
    "Monastery": "monastery",
    "Temple": "temple",
    "Confucian Temple": "confuciantemple",
    "Sikh Temple": "sikhtemple",
    "Synagogue": "synagogue",
    "Scenic Lookout": "sceniclookout",
    "Hill": "hill",
    "Waterfront": "waterfront",
    "Botanical Garden": "botanicalgarden",
    "Garden": "garden",
    "Park": "park",
    "National Park": "nationalpark",
    "Natural Park": "naturalpark",
    "State or Provincial Park": "stateorprovincialpark",
    "Urban Park": "urbanpark",
    "Mountain": "mountain",
    "Waterfall": "waterfall",
    "Beach": "beach",
    "Lake": "lake",
    "River": "river",
    "Cave": "cave",
    "Forest": "forest",
    "Island": "island",
    "Hot Spring": "hotspring",
    "Bay": "bay",
    "Reservoir": "reservoir",
    "Dam": "dam",
    "Harbor or Marina": "harborormarina",
    "Nature Preserve": "naturepreserve",
    "Zoo": "zoo",
    "Aquarium": "aquarium",
    "Hiking Trail": "hikingtrail",
    "Bike Trail": "biketrail",
    "Dive Spot": "divespot",
    "Surf Spot": "surfspot",
    "Rock Climbing Spot": "rockclimbingspot",
    "Campground": "campground",
    "Amusement Park": "amusementpark",
    "Attraction": "attraction",
    "Water Park": "waterpark",
    "Arcade": "arcade",
    "Escape Room": "escaperoom",
    "Go Kart Track": "gokarttrack",
    "Mini Golf Course": "minigolfcourse",
    "Planetarium": "planetarium",
    "Observatory": "observatory",
}

EXPECTED_GENERIC_GROUP_NAMES = {
    "heritage_and_culture": (
        "Museum",
        "Art Gallery",
        "Cultural Center",
        "Public Art",
        "Historic and Protected Site",
        "Monument",
        "Palace",
        "Spiritual Center",
    ),
    "landscapes_and_water": (
        "Scenic Lookout",
        "Waterfall",
        "Beach",
        "Mountain",
        "Cave",
        "Lake",
        "Forest",
        "Waterfront",
    ),
    "parks_wildlife_and_outdoors": (
        "Botanical Garden",
        "National Park",
        "Natural Park",
        "Nature Preserve",
        "Hiking Trail",
        "Zoo",
        "Aquarium",
        "Island",
    ),
    "family_and_learning": (
        "Amusement Park",
        "Water Park",
        "Planetarium",
        "Observatory",
    ),
}

EXPECTED_INTENT_PRESET_NAMES = {
    "temples": (
        "Buddhist Temple",
        "Hindu Temple",
        "Temple",
        "Shrine",
        "Monastery",
    ),
    "historic_places": (
        "Historic and Protected Site",
        "Monument",
        "Memorial Site",
        "Palace",
        "Castle",
        "Lighthouse",
    ),
    "museums": ("Museum",),
    "art_galleries": ("Art Gallery",),
    "waterfalls": ("Waterfall",),
    "beaches": ("Beach",),
    "wildlife": (
        "Nature Preserve",
        "National Park",
        "Natural Park",
        "Zoo",
        "Aquarium",
    ),
    "nature": (
        "Nature Preserve",
        "National Park",
        "Natural Park",
        "Forest",
        "Mountain",
        "Waterfall",
        "Lake",
        "Cave",
    ),
    "scenic_places": (
        "Scenic Lookout",
        "Mountain",
        "Hill",
        "Waterfall",
        "Waterfront",
    ),
    "parks": (
        "National Park",
        "Natural Park",
        "State or Provincial Park",
        "Urban Park",
    ),
    "botanical_gardens": ("Botanical Garden",),
    "hiking": (
        "Hiking Trail",
        "Mountain",
        "Nature Preserve",
    ),
    "family_attractions": (
        "Amusement Park",
        "Water Park",
        "Zoo",
        "Aquarium",
        "Planetarium",
        "Science Museum",
    ),
    "fun_things_to_do": (
        "Amusement Park",
        "Water Park",
        "Arcade",
        "Escape Room",
        "Go Kart Track",
        "Mini Golf Course",
    ),
    "romantic_scenic_places": (
        "Scenic Lookout",
        "Botanical Garden",
        "Garden",
        "Waterfront",
        "Beach",
        "Lake",
    ),
}


def _expected_ids(names: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(EXPECTED_ATTRACTION_IDS_BY_NAME[name] for name in names)


class OpenPlacesTaxonomyTests(unittest.TestCase):
    def test_registry_contains_exactly_the_76_verified_attractions(self) -> None:
        actual = {
            category.official_name: category.provider_category_id
            for category in ATTRACTION_CATEGORIES
        }

        self.assertEqual(len(ATTRACTION_CATEGORIES), 76)
        self.assertEqual(actual, EXPECTED_ATTRACTION_IDS_BY_NAME)

    def test_provider_category_ids_are_unique(self) -> None:
        category_ids = [
            category.provider_category_id
            for category in ALL_PLACE_CATEGORIES
        ]

        self.assertEqual(len(category_ids), len(set(category_ids)))
        self.assertEqual(len(CATEGORIES_BY_ID), len(ALL_PLACE_CATEGORIES))

    def test_provider_ids_are_nonempty_semantic_strings(self) -> None:
        for category in ALL_PLACE_CATEGORIES:
            with self.subTest(category=category.official_name):
                self.assertIsInstance(category.provider_category_id, str)
                self.assertRegex(category.provider_category_id, r"^[a-z][a-z0-9]{1,63}$")

    def test_no_legacy_five_digit_numeric_category_ids_exist(self) -> None:
        for category in ALL_PLACE_CATEGORIES:
            with self.subTest(category=category.official_name):
                self.assertIsNone(
                    re.fullmatch(r"\d{5}", category.provider_category_id)
                )

    def test_every_category_has_an_official_name_and_family(self) -> None:
        for category in ALL_PLACE_CATEGORIES:
            with self.subTest(category=category.provider_category_id):
                self.assertTrue(category.official_name.strip())
                self.assertIsInstance(category.family, PlaceCategoryFamily)

    def test_every_required_attraction_family_is_used(self) -> None:
        required_families = {
            PlaceCategoryFamily.MUSEUMS,
            PlaceCategoryFamily.ART_AND_CULTURE,
            PlaceCategoryFamily.HERITAGE,
            PlaceCategoryFamily.SPIRITUAL,
            PlaceCategoryFamily.SCENIC,
            PlaceCategoryFamily.PARKS_AND_GARDENS,
            PlaceCategoryFamily.NATURAL_FEATURES,
            PlaceCategoryFamily.WILDLIFE,
            PlaceCategoryFamily.TRAILS_AND_OUTDOORS,
            PlaceCategoryFamily.FAMILY,
            PlaceCategoryFamily.EDUCATIONAL,
        }

        self.assertEqual(
            {category.family for category in ATTRACTION_CATEGORIES},
            required_families,
        )

    def test_exactly_28_attraction_categories_are_generic(self) -> None:
        generic_ids = {
            category.provider_category_id
            for category in ATTRACTION_CATEGORIES
            if category.generic_discovery
        }

        self.assertEqual(len(generic_ids), 28)

    def test_generic_groups_have_exact_verified_members_and_sizes(self) -> None:
        self.assertEqual(
            tuple(GENERIC_ATTRACTION_GROUPS),
            tuple(EXPECTED_GENERIC_GROUP_NAMES),
        )

        for group_name, category_names in EXPECTED_GENERIC_GROUP_NAMES.items():
            with self.subTest(group=group_name):
                self.assertEqual(
                    GENERIC_ATTRACTION_GROUPS[group_name],
                    _expected_ids(category_names),
                )

        self.assertEqual(
            [len(group) for group in GENERIC_ATTRACTION_GROUPS.values()],
            [8, 8, 8, 4],
        )

    def test_generic_group_union_has_28_unique_registered_ids(self) -> None:
        grouped_ids = {
            category_id
            for group in GENERIC_ATTRACTION_GROUPS.values()
            for category_id in group
        }
        registered_attraction_ids = {
            category.provider_category_id for category in ATTRACTION_CATEGORIES
        }

        self.assertEqual(len(grouped_ids), 28)
        self.assertTrue(grouped_ids.issubset(registered_attraction_ids))

    def test_generic_flags_match_the_generic_group_union(self) -> None:
        grouped_ids = {
            category_id
            for group in GENERIC_ATTRACTION_GROUPS.values()
            for category_id in group
        }
        flagged_ids = {
            category.provider_category_id
            for category in ATTRACTION_CATEGORIES
            if category.generic_discovery
        }

        self.assertEqual(flagged_ids, grouped_ids)

    def test_intent_presets_have_exact_verified_registered_members(self) -> None:
        self.assertEqual(
            tuple(INTENT_CATEGORY_PRESETS),
            tuple(EXPECTED_INTENT_PRESET_NAMES),
        )

        for preset_name, category_names in EXPECTED_INTENT_PRESET_NAMES.items():
            with self.subTest(preset=preset_name):
                expected_ids = _expected_ids(category_names)
                self.assertEqual(
                    INTENT_CATEGORY_PRESETS[preset_name],
                    expected_ids,
                )
                self.assertTrue(
                    set(expected_ids).issubset(CATEGORIES_BY_ID)
                )

    def test_every_intent_preset_has_immutable_whole_token_aliases(self) -> None:
        self.assertEqual(
            tuple(ATTRACTION_INTENT_ALIASES),
            tuple(INTENT_CATEGORY_PRESETS),
        )
        self.assertEqual(
            resolve_attraction_intent_presets(
                ("Historic temples and scenic waterfalls",)
            ),
            ("temples", "historic_places", "waterfalls", "scenic_places"),
        )
        self.assertEqual(resolve_attraction_intent_presets(("parking areas",)), ())

    def test_hotel_and_restaurant_canonical_ids_are_unchanged(self) -> None:
        self.assertEqual(HOTEL_CATEGORY_ID, "kindhotel")
        self.assertEqual(RESTAURANT_CATEGORY_ID, "kindrestaurant")

    def test_active_attraction_ids_are_unchanged(self) -> None:
        self.assertEqual(
            ACTIVE_ATTRACTION_CATEGORY_IDS,
            (
                "museum",
                "historicandprotectedsite",
                "spiritualcenter",
            ),
        )

    def test_registry_objects_and_mappings_are_immutable(self) -> None:
        with self.assertRaises(FrozenInstanceError):
            ATTRACTION_CATEGORIES[0].official_name = "Changed"  # type: ignore[misc]

        with self.assertRaises(TypeError):
            CATEGORIES_BY_ID["new"] = ATTRACTION_CATEGORIES[0]  # type: ignore[index]

        with self.assertRaises(TypeError):
            GENERIC_ATTRACTION_GROUPS["new"] = ()  # type: ignore[index]

        with self.assertRaises(TypeError):
            INTENT_CATEGORY_PRESETS["new"] = ()  # type: ignore[index]

        with self.assertRaises(TypeError):
            ATTRACTION_INTENT_ALIASES["new"] = ()  # type: ignore[index]


if __name__ == "__main__":
    unittest.main()
