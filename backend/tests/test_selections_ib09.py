"""IB09 selection, mutation, and retention contracts."""
import unittest
from unittest.mock import AsyncMock, patch

from app import recommendation_engine as engine
from app.conversation_models import TravelContext
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_recommendation_pages import context_key, new_state, next_page, ranked_groups
from app.conversation_selections import SelectionClarification, apply_selections
import test_recommendation_pages_ib08 as fixture


def setup_results():
    specs = [
        ("t", "temples", "attraction", 6),
        ("r", "seafood restaurants", "restaurant", 2),
        ("n", "nature places", "attraction", 2),
    ]
    context = TravelContext(requestGroups=[fixture.group(key, query, kind) for key, query, kind, _ in specs])
    groups = ranked_groups([fixture.ranked(key, query, kind, count) for key, query, kind, count in specs])
    return context, new_state(context, "ib09-results", groups), groups


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.context, self.state, self.groups = setup_results()

    def apply(self, command):
        self.context, reply, self.state = apply_selections(command, self.context, self.state, self.groups)
        return reply

    def test_multi_group_original_examples_and_atomic_replacement(self):
        self.apply("Choose the first temple, the second restaurant, and both nature places.")
        self.assertEqual(self.context.selected_place_ids, ["t-1", "r-2", "n-1", "n-2"])
        self.apply("Add the third attraction.")
        self.assertEqual(self.context.selected_place_ids, ["t-1", "t-3", "r-2", "n-1", "n-2"])
        with self.assertRaisesRegex(SelectionClarification, "Several saved cards"):
            self.apply("Remove the second place.")
        self.apply("Remove the second nature place.")
        self.apply("Replace the restaurant.")
        self.assertIn("r-1", self.context.selected_place_ids)
        with self.assertRaisesRegex(SelectionClarification, "Several"):
            self.apply("Keep the temple but replace the nature place.")
        self.apply("Keep the first temple but replace the nature place.")
        self.assertEqual(self.context.selected_place_ids, ["t-1", "t-3", "r-1", "n-2"])
        self.apply("Remove the second place.")
        self.assertNotIn("n-2", self.context.selected_place_ids)

    def test_unavailable_or_ambiguous_replacement_keeps_every_selection(self):
        self.apply("Choose the first temple and the second restaurant.")
        before = self.context.model_dump()
        for command in ("Replace the temple.", "Replace the restaurant with Unknown Cafe.",
                        "Keep the temple but replace the restaurant with option 4."):
            with self.subTest(command=command), self.assertRaises(SelectionClarification):
                self.apply(command)
            self.assertEqual(self.context.model_dump(), before)

    def test_original_keep_and_replace_applies_when_both_references_are_unique(self):
        self.apply("Choose the first temple and first nature place.")
        self.apply("Keep the temple but replace the nature place.")
        self.assertEqual(self.context.selected_place_ids, ["t-1", "n-2"])
        self.apply("Choose the first nature place.")
        with self.assertRaisesRegex(SelectionClarification, "No other displayed card"):
            self.apply("Replace the second nature place.")
        self.assertEqual(self.context.selected_place_ids, ["t-1", "n-2", "n-1"])

    def test_saved_page_rank_and_version(self):
        with self.assertRaises(SelectionClarification):
            self.apply("Choose the fourth temple.")
        _, _, self.state = next_page("temples", self.context, self.state, self.groups)
        self.apply("Choose card 4 temple.")
        self.assertEqual(self.context.selected_place_ids, ["t-4"])
        self.state["hasPreviousResults"] = True
        with self.assertRaisesRegex(SelectionClarification, "saved list has changed"):
            self.apply("Choose the first temple.")
        with self.assertRaisesRegex(SelectionClarification, "latest list"):
            self.apply("Choose first temple from the previous list.")
        self.apply("Choose the first temple from the latest list.")
        self.assertEqual(self.context.selected_place_ids, ["t-4", "t-1"])
        self.assertEqual(context_key(self.context), self.state["contextKey"])

    def test_duplicate_names_clarify_and_group_qualifier_resolves(self):
        for group in self.groups[:2]:
            group["result"]["topRecommendations"][0]["name"] = "The Twin Place"
        with self.assertRaisesRegex(SelectionClarification, "Several cards"):
            self.apply("Choose The Twin Place.")
        self.apply("Choose The Twin Place from seafood restaurants.")
        self.assertEqual(self.context.selected_place_ids, ["r-1"])

    def test_low_rank_is_retained_with_evidence_and_capacity_after_display(self):
        low = self.groups[0]["result"]["moreRecommendations"][-1]
        low["name"] = "Hill Shrine"
        low["weatherSuitability"] = {"status": "unsuitable", "message": "The forecast indicates heavy rain."}
        with self.assertRaisesRegex(SelectionClarification, "available saved card"):
            self.apply("Select Hill Shrine.")
        _, _, self.state = next_page("temples", self.context, self.state, self.groups)
        reply = self.apply("Select the first temple, the second temple, the third temple, both nature places, and Hill Shrine.")
        self.assertEqual(len(self.context.selected_place_ids), 6)
        self.assertIn("t-6", self.context.selected_place_ids)
        self.assertNotIn("heavy rain", reply)  # The traveller did not ask about the weather.
        self.assertIn("All 6 choices are saved", reply)
        self.assertIn("5 stops", reply)
        self.context = TravelContext.model_validate_json(self.context.model_dump_json())
        self.groups[0]["result"]["moreRecommendations"].clear()
        self.apply("Keep Hill Shrine.")
        self.assertIn("t-6", self.context.selected_place_ids)
        self.apply("Remove the second nature place.")
        self.assertIn("t-6", self.context.selected_place_ids)

    def test_unverified_coordinates_refuse_the_atomic_command(self):
        self.groups[2]["result"]["topRecommendations"][0]["longitude"] = -80
        with self.assertRaisesRegex(SelectionClarification, "Sri Lanka"):
            self.apply("Choose the first temple and both nature places.")
        self.assertEqual(self.context.selected_place_ids, [])


class RouterTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixture.WorkflowTests.asyncSetUp
    load = fixture.WorkflowTests.load
    save = fixture.WorkflowTests.save
    turn = fixture.WorkflowTests.turn

    async def test_selection_is_idempotent_and_does_not_regenerate_or_advance_pages(self):
        await self.turn("yes")
        first = await self.turn("Choose the first temple and the second restaurant.")
        self.assertIn("Selected temples 1", first["text"])
        ids = self.context.selected_place_ids.copy()
        self.assertEqual(ids, ["t-1", "r-2"])
        self.assertEqual(first, await self.turn("Choose the first temple and the second restaurant.", replay=2))
        self.assertEqual(self.context.selected_place_ids, ids)
        self.assertTrue(self.context.is_confirmed)
        await self.turn("Show me more temples.")
        await self.turn("Add the fourth temple.")
        self.assertEqual(self.context.selected_place_ids, ["t-1", "t-4", "r-2"])
        self.dispatch.assert_awaited_once()

    async def test_model_classification_never_substitutes_a_place_name(self):
        await self.turn("yes")
        interpreted = ConversationInterpretation.model_validate({
            "action": "selectRecommendation",
            "recommendationActions": [{"action": "select", "placeNames": ["temples 1"]}],
        })
        with patch.object(fixture.router, "get_conversation_interpreter") as get_interpreter:
            get_interpreter.return_value.interpret = AsyncMock(return_value=interpreted)
            await self.turn("Add temples 2.")
        self.assertEqual(self.context.selected_place_ids, ["t-2"])
        self.dispatch.assert_awaited_once()


class ExplicitVenueTests(unittest.IsolatedAsyncioTestCase):
    async def test_exact_named_venue_survives_the_ranked_output_cutoff(self):
        candidates = [
            {"id": f"venue-{i}", "name": f"Hall {i}", "rank": i, "latitude": 7.29, "longitude": 80.63}
            for i in range(1, 9)
        ]
        request = engine.RecommendationRequest.model_validate({
            "recommendationType": "attraction",
            "location": {"displayName": "Kandy", "source": "selected", "latitude": 7.29, "longitude": 80.63},
            "categories": [{"name": "Temple"}],
        })
        with (
            patch.object(engine, "_collect_candidates", new=AsyncMock(return_value=candidates)),
            patch.object(engine, "_load_route_information", new=AsyncMock(return_value=None)),
            patch.object(engine, "_load_location_weather_summary", new=AsyncMock(return_value=None)),
            patch.object(engine, "_load_candidate_weather_information", new=AsyncMock()),
            patch.object(engine, "_score_candidates"),
        ):
            result = await engine.generate_recommendations(request, requested_count=2, explicit_place_name="Hall 8")
        self.assertEqual([p["id"] for p in result["topRecommendations"]], ["venue-8", "venue-1"])
