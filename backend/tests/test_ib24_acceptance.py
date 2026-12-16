from datetime import timedelta
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.conversation_combined_requests import literal_combined_discovery, literal_modified_deadline
from app.conversation_context_patcher import apply_conversation_interpretation
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_models import TravelContext
from app.conversation_navigation import navigation_plan
from app.conversation_recommendation_runner import generate_conversation_recommendations
from app.conversation_router import _is_explicit_summary_acceptance
from app.conversation_trip_window import sri_lanka_now


class CombinedRequestTests(TestCase):
    def test_both_q13_examples_preserve_all_groups_and_unknown_quietness(self):
        for text in (
            "Temples, seafood restaurants, quiet nature places, hotel",
            "I want to visit temples, eat at a seafood restaurant, spend time somewhere quiet in nature, and stay at a hotel.",
        ):
            groups, _ = literal_combined_discovery(text)
            interpretation = ConversationInterpretation.model_validate({"action": "continueCurrentRequest", "contextPatch": {
                "requestGroups": {"operation": "add", "groups": groups},
            }})
            context = apply_conversation_interpretation(current_context=TravelContext(),
                                                       interpretation=interpretation, traveller_message=text)
            self.assertEqual([group.query for group in context.request_groups],
                             ["temples", "seafood restaurants", "nature places", "hotels"])
            self.assertEqual(context.request_groups[1].cuisine_preferences, ["seafood"])
            self.assertEqual(context.custom_constraints[0].kind, "unverified")
            self.assertEqual(context.custom_constraints[0].strength, "preferred")
            self.assertFalse(context.is_confirmed)

    def test_q29_update_duration_remove_only_seafood_and_preserve_other_facts(self):
        start = sri_lanka_now().date() + timedelta(days=1)
        before = TravelContext(tripStartDate=start, tripEndDate=start, dailyStartTime="09:00:00", dailyEndTime="17:00:00",
                               travelModes=["walking"], requestGroups=[
                                   {"id": "t", "kind": "attraction", "query": "temples"},
                                   {"id": "s", "kind": "restaurant", "query": "restaurants", "cuisinePreferences": ["seafood"]},
                                   {"id": "r", "kind": "restaurant", "query": "vegetarian restaurants"},
                                   {"id": "h", "kind": "hotel", "query": "hotels"},
                               ])
        result = apply_conversation_interpretation(
            current_context=before,
            traveller_message="Change the trip to three days, remove seafood restaurants, and add quiet nature places.",
            interpretation=ConversationInterpretation.model_validate({"action": "correctInformation", "contextPatch": {
                "availableTimeDescription": {"operation": "set", "value": "3 calendar days"},
            }}),
        )
        self.assertEqual(result.trip_end_date, start + timedelta(days=2))
        self.assertEqual(result.trip_start_date, start)
        self.assertEqual([g.id for g in result.request_groups[:3]], ["t", "r", "h"])
        self.assertEqual(result.request_groups[-1].query, "nature places")
        self.assertEqual((result.daily_start_time, result.daily_end_time, result.travel_party_description, result.travel_modes),
                         (before.daily_start_time, before.daily_end_time, before.travel_party_description, before.travel_modes))
        self.assertFalse(result.is_confirmed)
        self.assertFalse(result.uncertainties)

    def test_combined_deadline_uses_only_explicit_clock(self):
        message = "Modify the current trip and change the deadline to 5:30 PM."
        value = literal_modified_deadline(message)
        patch = ConversationInterpretation.model_validate({"action": "correctInformation", "contextPatch": {
            "dailyEndTime": {"operation": "set", "value": value},
        }})
        self.assertEqual(patch.context_patch.daily_end_time.value, "17:30:00")
        self.assertIsNone(literal_modified_deadline("Modify the current trip and change the deadline to 5."))

    def test_accept_current_details_without_accepting_conditional_or_questioned_approval(self):
        self.assertTrue(_is_explicit_summary_acceptance("Yes I confirm these details."))
        self.assertFalse(_is_explicit_summary_acceptance("I confirm these details if the end changes."))
        self.assertFalse(_is_explicit_summary_acceptance("Should I confirm these details?"))


class NavigationTests(TestCase):
    def test_requires_selected_verified_points_and_confirmed_mode(self):
        base = {"name": "Colombo", "latitude": 6.9321, "longitude": 79.845}
        location = {"displayName": "Colombo", "countryCode": "LK", "verified": True,
                    "source": "searched", "latitude": base["latitude"], "longitude": base["longitude"]}
        context = TravelContext(isConfirmed=True, travelModes=["driving"], startingLocation=location, requestGroups=[
            {"id": "t", "kind": "attraction", "query": "temples", "selectedPlaceIds": ["t1"]},
        ])
        itinerary = {"date": "2026-12-17", "travelMode": "driving", "base": base, "endpoint": base,
                     "stops": [{"id": "t1", "name": "Museum", "latitude": 6.91, "longitude": 79.86}]}
        plan = navigation_plan(context, itinerary, 8)
        self.assertEqual(plan["revision"], 8)
        self.assertEqual([p["name"] for p in plan["days"][0]["points"]], ["Colombo", "Museum", "Colombo"])
        self.assertIsNone(navigation_plan(context, {**itinerary, "stops": []}, 8))
        self.assertIsNone(navigation_plan(context, {**itinerary, "travelMode": "walking"}, 8))
        self.assertIsNone(navigation_plan(context, {**itinerary, "endpoint": {**base, "latitude": 0}}, 8))
        self.assertIsNone(navigation_plan(context.model_copy(update={"is_confirmed": False}), itinerary, 8))


class RecommendationCoverageTests(IsolatedAsyncioTestCase):
    async def test_group_failure_keeps_successful_groups_and_explains_unavailability(self):
        location = {"displayName": "Colombo", "countryCode": "LK", "verified": True,
                    "source": "searched", "latitude": 6.9321, "longitude": 79.845}
        context = TravelContext(isConfirmed=True, travelModes=["driving"], startingLocation=location,
                                requestGroups=[
            {"id": "t", "kind": "attraction", "query": "temples"},
            {"id": "s", "kind": "restaurant", "query": "seafood restaurants"},
        ])
        live_shape = {"count": 1, "topRecommendations": [{"id": "temple-test"}], "moreRecommendations": []}
        with patch("app.conversation_recommendation_runner.generate_recommendations", new=AsyncMock(side_effect=[
            live_shape, HTTPException(503, "Temporary provider error"),
        ])):
            groups = await generate_conversation_recommendations(context)
        self.assertEqual(groups[0]["result"], live_shape)
        self.assertEqual(groups[1]["result"]["count"], 0)
        self.assertIn("seafood restaurants are unavailable", groups[1]["result"]["message"])
