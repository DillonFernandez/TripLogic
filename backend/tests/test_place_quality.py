from unittest import IsolatedAsyncioTestCase

from app.open_places import search_places
from app.place_quality import disputed_attraction
from app.traveller_preferences import card_facets, collect_events


class PlaceQualityTests(IsolatedAsyncioTestCase):
    def test_disputed_historical_cards_do_not_train_profiles(self):
        for uid, name, label in (
            ("ov:7e00165d-abb2-48f4-b0f3-34f465f02a27", "Ebsaw Electronics", "Art Gallery"),
            ("ov:76f092d3-e387-4b70-a450-7358c9cf4e8c", "Unawatuna - Sri Lanka", "Beach"),
            ("osm:way:1", "Temple car park", "Park"),
            ("ov:1", "Car Parking", "Park"),
        ):
            card = dict(id=uid, name=name, categories=[dict(name=label)])
            for direction in ("like", "avoid"):
                self.assertEqual(collect_events("saved", [("attraction", uid, direction, card)]), [])
            self.assertEqual(card["categories"][0]["name"], label)

    def test_supported_labels_and_other_venues_are_preserved(self):
        self.assertFalse(disputed_attraction("ov:76f092d3-e387-4b70-a450-7358c9cf4e8c", "Updated", "Museum"))
        for name, label, key in (("Viharamahadevi Park", "Park", "parks"),
                                  ("Unawatuna", "Beach", "beaches"), ("Art Space", "Art Gallery", "galleries")):
            self.assertEqual(card_facets(dict(id="ov:other", name=name, categories=[dict(name=label)]),
                                         "attraction"), {key})

    async def test_index_filters_before_limiting(self):
        for name, label, lat, lon in (
            ("Ebsaw Electronics", "artgallery", 6.93797362, 79.85006133),
            ("Unawatuna - Sri Lanka", "beach", 6.90948, 79.86924),
            ("Chalmers Granaries Car Park", "park", 6.93673124, 79.84867084),
        ):
            cards = await search_places(query=name, category_ids=[label], latitude=lat, longitude=lon,
                                        radius=25000, limit=3)
            self.assertTrue(cards)
            self.assertNotIn(name, [card["name"] for card in cards])
