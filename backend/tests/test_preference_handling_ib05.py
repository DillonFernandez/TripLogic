"""IB05 checks for preference evidence, dispatch and saved context."""
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from test_conversation_decisions_ib03 import context, interpretation
from app import conversation_router as router
from app.auth import get_current_user
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_models import TravelContext, TravelContextStage, TravelRequestGroup
from app.conversation_preference_rules import request_preference_problem
from app.conversation_recommendation_adapter import build_recommendation_tasks
from app.conversation_store import ConversationState, _read_travel_context
from app.place_categories import HOTEL_CATEGORY_ID, INTENT_CATEGORY_PRESETS
from app.main import app
from app.recommendation_engine import generate_recommendations


def group(kind, query, **preferences):
    return TravelRequestGroup(
        id=kind,
        kind=kind,
        query=query,
        searchLocation=context().request_groups[0].search_location,
        **preferences,
    )


def candidate(identifier, *categories):
    return {
        "id": identifier,
        "name": identifier,
        "categories": [{"id": category_id, "name": name} for category_id, name in categories],
    }


class PreferenceResultsTests(unittest.IsolatedAsyncioTestCase):
    async def recommendations(self, request_group, candidates):
        state = TravelContext(stage="confirmed", isConfirmed=True, requestGroups=[request_group])
        request = build_recommendation_tasks(state)[0].request
        with patch("app.recommendation_engine.search_places", new=AsyncMock(return_value=candidates)) as search:
            result = await generate_recommendations(request)
        return result, request, search

    async def test_food_categories_apply_multiple_preferences_and_exclusions(self):
        result, request, _ = await self.recommendations(
            group(
                "restaurant", "restaurants",
                cuisinePreferences=["Italian", "Sri Lankan"],
                dietaryRequirements=["vegetarian", "nut-free"],
                foodAvoidances=["seafood"],
                mealIntents=["lunch"],
            ),
            [
                candidate("Excluded", ("sea", "Seafood Restaurant"), ("it", "Italian Restaurant")),
                candidate("Unknown"),
                candidate("Italy", ("it", "Italian Restaurant")),
                candidate("Sri Lanka", ("lk", "Sri Lankan Restaurant"), ("diet", "Vegan and Vegetarian Restaurant")),
            ],
        )
        self.assertEqual(request.restaurant_cuisine_preferences, ("Italian", "Sri Lankan"))
        self.assertEqual(request.restaurant_dietary_requirements, ("vegetarian", "nut-free"))
        self.assertEqual(request.restaurant_meal_intents, ("lunch",))
        self.assertEqual(result["count"], 3)
        indexed = {place["name"]: place for place in result["topRecommendations"]}
        self.assertNotIn("Excluded", indexed)
        self.assertGreater(indexed["Sri Lanka"]["score"], indexed["Unknown"]["score"])
        explanation = indexed["Sri Lanka"]["explanation"]
        self.assertIn("Sri Lankan Restaurant, Vegan and Vegetarian Restaurant", explanation)
        self.assertIn("vegetarian, nut-free, exclusion of seafood", explanation)
        self.assertNotIn("allergy-safe", explanation)

    async def test_excluded_cuisine_is_removed_from_discovery_query_and_empty_results_explain_limits(self):
        result, _, search = await self.recommendations(
            group("restaurant", "seafood restaurants", foodAvoidances=["avoid seafood"]),
            [candidate("Seafood", ("sea", "Seafood Restaurant"))],
        )
        self.assertIsNone(search.await_args.kwargs["query"])
        self.assertEqual(result["count"], 0)
        self.assertIn("food exclusions", result["message"])
        self.assertIn("cannot verify ingredients or allergy safety", result["message"])

    async def test_hotel_preferences_apply_only_existing_category_evidence(self):
        result, request, search = await self.recommendations(
            group("hotel", "hotel", preferences=["Resort", "quiet rooms", "pool"]),
            [candidate("Unknown", (HOTEL_CATEGORY_ID, "Hotel")),
             candidate("With type", (HOTEL_CATEGORY_ID, "Hotel"), ("resort", "Resort"))],
        )
        self.assertEqual(request.place_preferences, ("Resort", "quiet rooms", "pool"))
        self.assertEqual(search.await_args.kwargs["query"], "hotel")
        self.assertEqual(search.await_args.kwargs["category_ids"], [HOTEL_CATEGORY_ID])
        by_name = {place["name"]: place for place in result["topRecommendations"]}
        self.assertIn("Provider category evidence relevant to your preferences: Resort.", by_name["With type"]["explanation"])
        self.assertIn("requested details: quiet rooms, pool", by_name["With type"]["explanation"])
        self.assertIn("requested details: Resort, quiet rooms, pool", by_name["Unknown"]["explanation"])

    async def test_activity_uses_existing_presets_and_keeps_custom_qualifiers(self):
        hike = group("attraction", "activities", preferences=["short scenic hikes"])
        self.assertIsNone(request_preference_problem([hike]))
        category_id = INTENT_CATEGORY_PRESETS["hiking"][0]
        result, request, _ = await self.recommendations(hike, [
            candidate("Trail", (category_id, "Hiking Trail")),
            candidate("Other", ("generic", "Landmark")),
        ])
        self.assertEqual(request.place_preferences, ("short scenic hikes",))
        self.assertTrue(set(INTENT_CATEGORY_PRESETS["hiking"]).issubset({
            category_id for item in request.provider_filters for category_id in item.category_ids
        }))
        trail = next(place for place in result["topRecommendations"] if place["name"] == "Trail")
        self.assertIn("Provider category evidence relevant to your preferences: Hiking Trail.", trail["explanation"])
        self.assertIn("Could not verify these requested details: short scenic hikes", trail["explanation"])

    def test_generic_and_established_history_requests_keep_supported_paths(self):
        self.assertIsNone(request_preference_problem([group("attraction", "attractions", preferences=["anything"])]))
        self.assertIsNone(request_preference_problem([group("attraction", "temples", preferences=["history"])]))

    async def test_exact_provider_place_category_is_not_also_listed_as_unknown(self):
        category_id = INTENT_CATEGORY_PRESETS["temples"][0]
        result, _, _ = await self.recommendations(
            group("attraction", "temples", preferences=["Buddhist temple"]),
            [candidate("Temple", (category_id, "Buddhist Temple"))],
        )
        explanation = result["topRecommendations"][0]["explanation"]
        self.assertIn("Provider category evidence relevant to your preferences: Buddhist Temple", explanation)
        self.assertNotIn("Could not verify these requested details: Buddhist temple", explanation)

    async def test_plural_place_kinds_match_but_extra_details_stay_unverified(self):
        for kind, wanted, category, met in (
            ("attraction", "beaches", "Beach", True), ("attraction", "temples", "Hindu Temple", True),
            ("attraction", "waterfalls", "Waterfall", True), ("attraction", "museums", "History Museum", True),
            ("attraction", "historical places", "Historic and Protected Site", True),
            ("attraction", "viewpoints", "Scenic Lookout", True), ("hotel", "resorts", "Resort", True),
            ("attraction", "quiet beaches", "Beach", False), ("attraction", "Buddhist temples", "Hindu Temple", False),
            ("attraction", "beaches", "Tourist Attraction", False), ("hotel", "beach resort", "Resort", False),
        ):
            with self.subTest(wanted=wanted, category=category):
                identity = "".join(category.casefold().split())
                result, _, _ = await self.recommendations(
                    group(kind, wanted if kind == "attraction" else "hotels", preferences=[wanted]),
                    [candidate("Place", (identity, category))],
                )
                warnings = [w["message"] for w in result["topRecommendations"][0]["suitabilityWarnings"]]
                self.assertEqual(any("Could not verify: " + wanted in w for w in warnings), not met, warnings)


class PreferenceConversationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.current = TravelContext()
        self.turn_number = 0
        self.saved = None
        self.recent = ()

    async def turn(self, text, output=None):
        self.turn_number += 1
        state = ConversationState("ib05", "ib05-chat", Mock(), {"title": "IB05"},
                                  self.current.revision, self.current, self.recent)
        interpreter = SimpleNamespace(interpret=AsyncMock(return_value=output or interpretation()))
        with (
            patch.object(router, "get_processed_response", return_value=None),
            patch.object(router, "load_conversation_state", return_value=state),
            patch.object(router, "validate_traveller_message"),
            patch.object(router, "get_conversation_interpreter", return_value=interpreter),
            patch.object(router, "persist_conversation_response", side_effect=self.save),
            patch.object(router, "generate_conversation_recommendations", new=AsyncMock(return_value=[])) as dispatch,
            patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": "ib05"}}),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post("/conversation/turn", json={
                    "operation": "sendMessage",
                    "requestId": f"ib05-request-{self.turn_number}",
                    "turnId": f"ib05-turn-{self.turn_number}",
                    "travellerMessageId": f"ib05-message-{self.turn_number}",
                    "chatId": "ib05-chat",
                    "travellerMessageSequence": self.turn_number * 2,
                    "text": text,
                    "clientCreatedAt": datetime.now(timezone.utc).isoformat(),
                    "expectedContextRevision": self.current.revision,
                })
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(dispatch.await_count, int(response.json()["metadata"]["externalApisCalled"]))
        return response.json()

    def save(self, *, state, request, response):
        self.saved = response.context.model_dump(by_alias=True, mode="json")
        self.current = _read_travel_context({"travelContext": self.saved}, context_revision=response.context_revision)
        self.recent = (f"Assistant: {response.assistant_messages[0].text}",)
        return response

    async def test_counted_hike_and_resort_survive_an_incomplete_mixed_extraction(self):
        result = await self.turn(
            "Find one Italian or Sri Lankan restaurant with vegetarian options and no seafood, "
            "one resort hotel with a pool, and one short scenic hike. Use Kandy for all three.",
            interpretation("continueCurrentRequest", contextPatch={"requestGroups": {
                "operation": "add",
                "groups": [
                    {"kind": "restaurant", "query": "restaurants", "cuisinePreferences": ["Italian", "Sri Lankan"],
                     "dietaryRequirements": ["vegetarian"], "foodAvoidances": ["seafood"]},
                    {"kind": "hotel", "query": "hotels", "preferences": ["pool"]},
                ],
            }}),
        )
        self.assertFalse(result["metadata"]["externalApisCalled"])
        groups = {item["kind"]: item for item in self.saved["requestGroups"]}
        self.assertEqual(groups["restaurant"]["cuisinePreferences"], ["Italian", "Sri Lankan"])
        self.assertEqual(groups["hotel"]["preferences"], ["resort", "pool"])
        self.assertEqual(groups["attraction"]["preferences"], ["short scenic hike"])
        self.assertEqual(groups["attraction"]["requestedCount"], 1)

    async def test_contradictory_food_intent_is_persisted_and_cannot_confirm(self):
        restaurant = group("restaurant", "restaurants", cuisinePreferences=["Italian"],
                           dietaryRequirements=["halal"], foodAvoidances=["avoid Italian food"])
        current = TravelContext(stage="awaitingConfirmation", requestGroups=[restaurant])
        self.current = current.model_copy(update={"confirmation_summary": build_confirmation_summary(current)})
        result = await self.turn("Yes")
        self.assertIn("both a food preference or requirement and an exclusion", result["assistantMessages"][0]["text"])
        self.assertFalse(result["metadata"]["externalApisCalled"])
        self.assertFalse(self.current.is_confirmed)
        self.assertEqual(self.saved["requestGroups"][0]["dietaryRequirements"], ["halal"])

    async def test_unsupported_activity_is_preserved_and_targeted_replacement_unlocks_confirmation(self):
        attraction = group("attraction", "activities", preferences=["museums", "pottery workshop"])
        hotel = group("hotel", "hotel", preferences=["Resort", "pool"])
        self.current = TravelContext(requestGroups=[attraction, hotel])
        first = await self.turn("Find museums and a pottery workshop")
        self.assertIn("pottery workshop", first["assistantMessages"][0]["text"])
        self.assertFalse(first["metadata"]["externalApisCalled"])
        self.assertEqual(self.current.request_groups[0].preferences, ["museums", "pottery workshop"])
        replaced = await self.turn("Only museums instead", interpretation("correctInformation", contextPatch={
            "requestGroups": {"operation": "replace", "targets": [{"kind": "attraction"}],
                              "groups": [{"kind": "attraction", "query": "museums", "preferences": ["museums"]}]},
        }))
        self.assertEqual(self.current.request_groups[0].preferences, ["museums"])
        self.assertEqual(self.current.request_groups[1], hotel)
        self.assertEqual(self.current.stage, TravelContextStage.AWAITING_CONFIRMATION)
        self.assertFalse(replaced["metadata"]["externalApisCalled"])
        accepted = await self.turn("Yes")
        self.assertTrue(accepted["metadata"]["externalApisCalled"])
        self.assertTrue(self.current.is_confirmed)

    async def test_short_clarification_reply_replaces_only_the_unsupported_interest(self):
        attraction = group("attraction", "pottery workshop", preferences=["museums", "pottery workshop"])
        hotel = group("hotel", "hotel", preferences=["pool"])
        self.current = TravelContext(requestGroups=[hotel, attraction])
        await self.turn("Find a pottery workshop")
        self.recent += ("Traveller: A Buddhist temple instead.",)
        corrected = await self.turn("A Buddhist temple instead.")
        self.assertEqual(self.current.request_groups[0], hotel)
        self.assertEqual(self.current.request_groups[1].preferences, ["museums", "Buddhist temple"])
        self.assertEqual(self.current.request_groups[1].search_location, attraction.search_location)
        self.assertIn("Please confirm", corrected["assistantMessages"][0]["text"])
        self.assertFalse(corrected["metadata"]["externalApisCalled"])

    async def test_explicit_skip_retains_other_groups(self):
        restaurant = group("restaurant", "restaurants", dietaryRequirements=["vegetarian"])
        self.current = TravelContext(requestGroups=[
            group("attraction", "pottery workshop", preferences=["pottery workshop"]), restaurant,
        ])
        await self.turn("Find a pottery workshop")
        await self.turn("Leave this activity out.")
        self.assertEqual(self.current.request_groups, [restaurant])
