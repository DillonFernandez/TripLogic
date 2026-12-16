from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from app import conversation_router as router
from app.conversation_booked_base import literal_planning_details
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_location_verifier import resolve_venue_results
from app.conversation_models import TravelContext
from app.conversation_scope import SCOPE_NOTICE, supported_planning_text
import test_booked_base_ib13 as accommodation


class ProductScopeTests(TestCase):
    def test_planning_vocabulary_is_preserved(self):
        for message in (
            "I have already booked the Grand Kandyan Hotel for two nights.",
            "Our hotel stay is from 12 December until 14 December",
            "Find a hotel with a pool and quiet rooms",
            "Use three hours as the time budget",
            "Is the temple open on Saturday?",
            "Show forecast availability for Sunday",
        ):
            with self.subTest(message=message):
                self.assertEqual(supported_planning_text(message), (message, False))

    def test_retains_supported_request_when_financial_modifiers_are_attached(self):
        self.assertEqual(
            supported_planning_text("Temples and a budget hotel under LKR 8,000 per night"),
            ("Temples and a hotel", True),
        )
        self.assertEqual(
            supported_planning_text("We are two colleagues with a budget of USD 200"),
            ("We are two colleagues", True),
        )
        self.assertEqual(supported_planning_text("Cheap hotels below Rs. 8,000"), ("hotels", True))
        self.assertEqual(supported_planning_text("Budget Rs. 8,000"), ("", True))
        self.assertEqual(
            supported_planning_text("Find a hotel with available rooms, a pool and wheelchair access"),
            ("Find a hotel, a pool and wheelchair access", True),
        )

    def test_legacy_context_keeps_identity_and_clears_obsolete_constraints(self):
        raw = {
            "revision": 12, "budgetAmount": 5000, "roomCount": 2, "crowdPrediction": "Quiet",
            "missingFields": ["roomCount", "crowdPrediction", "travelMode"],
            "preferences": ["wheelchair accessible", "crowd levels"],
            "requestGroups": [{
                "id": "hotel-group", "kind": "hotel", "query": "budget hotel under USD 120",
                "preferences": ["pool", "under USD 120"],
                "roomAvailability": True, "selectedPlaceIds": ["property-1"],
            }],
            "fixedPlaces": [{
                "id": "booked-base-kandy", "role": "dailyBase", "name": "Grand Kandyan Hotel",
                "notes": "for two nights",
                "location": {"displayName": "Grand Kandyan Hotel", "source": "fixedPlace"},
            }],
        }
        context = TravelContext.model_validate(raw)
        self.assertEqual(context.revision, 12)
        self.assertEqual(context.missing_fields, ["travelMode"])
        self.assertEqual(context.preferences, ["wheelchair accessible"])
        self.assertEqual(context.request_groups[0].query, "hotel")
        self.assertEqual(context.request_groups[0].preferences, ["pool"])
        self.assertEqual(context.request_groups[0].selected_place_ids, ["property-1"])
        self.assertEqual(context.booked_planning_base.notes, "for two nights")
        self.assertEqual(raw["requestGroups"][0]["roomAvailability"], True)


class ProductScopeTurnTests(IsolatedAsyncioTestCase):
    asyncSetUp = accommodation.PlanningTests.asyncSetUp
    load = accommodation.PlanningTests.load
    save = accommodation.PlanningTests.save
    turn = accommodation.PlanningTests.turn

    async def test_excluded_requests_do_not_start_an_action_or_change_valid_facts(self):
        original = self.context
        for message in (
            "Please reserve a hotel for me.",
            "How many rooms are available?",
            "Find me a cheaper alternative.",
            "Will there be crowds there?",
            "What is my budget?",
            "Can I pay for the tickets?",
            "Please book a room and pay for it.",
        ):
            response = await self.turn(message)
            self.assertEqual(response["assistantMessages"][0]["text"], SCOPE_NOTICE)
            self.assertEqual(self.context.request_groups, original.request_groups)
        self.interpreter.interpret.assert_not_awaited()
        self.runner.assert_not_awaited()
        self.resolver.assert_not_awaited()
        self.builder.assert_not_awaited()

    async def test_mixed_request_keeps_and_verifies_external_accommodation(self):
        self.context = TravelContext()
        message = "I have already booked the Grand Kandyan Hotel for two nights; can you check room availability?"
        plan, _ = supported_planning_text(message)
        self.assertEqual(literal_planning_details(plan, has_booked_base=False)["bookedHotelStay"], "for two nights")
        hotel = resolve_venue_results("Grand Kandyan Hotel", [accommodation.venue()], hotel=True)
        with patch.object(router, "resolve_sri_lankan_venue", AsyncMock(return_value=hotel)) as resolver:
            response = await self.turn(message)
        self.assertIn(SCOPE_NOTICE, response["assistantMessages"][0]["text"])
        resolver.assert_awaited_once()
        self.assertEqual(self.context.verified_booked_base.notes, "for two nights")
        self.assertEqual(self.context.verified_booked_base.location.provider_place_id, "property-1")
        self.runner.assert_not_awaited()

    async def test_mixed_discovery_filters_excluded_model_preferences(self):
        self.context = TravelContext(preferences=["accessible entrance"])
        self.interpreter.interpret.return_value = ConversationInterpretation.model_validate({
            "action": "continueCurrentRequest",
            "contextPatch": {
                "preferences": {"operation": "replace", "values": ["budget hotel"]},
                "requestGroups": {"operation": "add", "groups": [
                    {"kind": "hotel", "query": "budget hotel", "preferences": ["pool", "crowd suitability"]},
                    {"kind": "restaurant", "query": "seafood", "dietaryRequirements": ["gluten-free"]},
                    {"kind": "attraction", "query": "temples"},
                ]},
            },
        })
        response = await self.turn("Hotels with a pool, seafood restaurants, temples; my budget is USD 200")
        self.assertEqual(self.interpreter.interpret.await_args.kwargs["traveller_message"],
                         "Hotels with a pool, seafood restaurants, temples")
        self.assertIn(SCOPE_NOTICE, response["assistantMessages"][0]["text"])
        self.assertEqual(self.context.preferences, ["accessible entrance"])
        self.assertEqual({group.query for group in self.context.request_groups}, {"hotel", "seafood", "temples"})
        hotel = next(group for group in self.context.request_groups if group.kind == "hotel")
        self.assertEqual(hotel.preferences, ["pool"])
        self.runner.assert_not_awaited()
