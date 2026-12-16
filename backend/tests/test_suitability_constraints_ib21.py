"""Focused IB21 regressions. Live providers are exercised separately."""

from datetime import timedelta
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from app import conversation_itinerary_builder as single, conversation_multi_day as multi, recommendation_engine as engine
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_patcher import apply_conversation_interpretation, ContextPatchClarificationRequired
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_models import FixedTravelPlace, TravelContext
from app.conversation_recommendation_adapter import build_recommendation_tasks
from app.conversation_recommendation_pages import new_state, next_page
from app.conversation_trip_window import sri_lanka_now
from app.trip_constraints import ConstraintConflict, constraint_problem, evaluate_constraints, literal_constraint_turn, update_constraints
from app.venue_accessibility import AccessibilityAssessment, AttributeAssessment
from test_selected_routes_ib11 import selected_fixture
from test_multi_day_ib20 import matrix_for


def constraints(text, old=(), quoted=()):
    return update_constraints(list(old), text, list(quoted), hotel_is_origin=False)


def access(status):
    return AccessibilityAssessment(status, (
        AttributeAssessment("accessibleEntrance", "accessible public entrance", status, "Controlled fixture"),
    ))


def patch_turn(context, text, quotes=None):
    interpretation = ConversationInterpretation.model_validate({
        "action": "correctInformation", "contextPatch": {"customConstraintQuotes": quotes},
    })
    return apply_conversation_interpretation(current_context=context, interpretation=interpretation,
                                            traveller_message=text)


class ConstraintIntakeTests(TestCase):
    def test_explicit_short_constraint_turn_does_not_handle_a_compound_trip_request(self):
        self.assertEqual(len(literal_constraint_turn(
            "Change the travel time limit to 60 minutes. I prefer museums within 1 kilometre one way."
        )), 2)
        self.assertTrue(literal_constraint_turn("Hotels must have an accessible entrance."))
        self.assertFalse(literal_constraint_turn("Hotels must have an accessible entrance. Start in Kandy."))
        self.assertFalse(literal_constraint_turn("Should I require hotels to have an accessible entrance?"))

    def test_literal_requirements_summary_confirmation_invalidation_and_round_trip(self):
        previous, _, _ = selected_fixture("16:00:00")
        updated = patch_turn(previous, "Attractions must be within 25 minutes one way from the starting point. "
                                      "I prefer attractions with an accessible entrance.")
        self.assertFalse(updated.is_confirmed)
        self.assertIsNone(updated.confirmation_summary)
        self.assertEqual(updated.selected_place_ids, previous.selected_place_ids)
        self.assertEqual([(c.scope, c.strength, c.value) for c in updated.custom_constraints],
                         [("attraction", "required", 1500), ("attraction", "preferred", "accessibleEntrance")])
        summary = build_confirmation_summary(updated)
        self.assertIn("Required constraint (attractions): Attractions must be within 25 minutes", summary)
        self.assertIn("Preferred constraint (attractions)", summary)
        self.assertEqual(TravelContext.model_validate(updated.model_dump(mode="json", by_alias=True)), updated)

    def test_corrections_and_contradictions_preserve_unrelated_constraints(self):
        previous, _, _ = selected_fixture("16:00:00")
        previous = patch_turn(previous, "Attractions must be within 25 minutes one way. Hotels must have an accessible entrance.")
        with self.assertRaises(ContextPatchClarificationRequired):
            patch_turn(previous, "Attractions must be within 35 minutes one way.")
        updated = patch_turn(previous, "Change the travel time limit to 15 minutes.")
        self.assertEqual([item.value for item in updated.custom_constraints], [900, "accessibleEntrance"])
        self.assertEqual(updated.custom_constraints[0].scope, "attraction")
        self.assertEqual(updated.custom_constraints[1], previous.custom_constraints[1])
        self.assertEqual(len(patch_turn(updated, "Remove the travel time limit.").custom_constraints), 1)
        with self.assertRaises(ConstraintConflict):
            constraints("Attractions must be within 10 minutes one way; attractions must be within 20 minutes one way")

    def test_unknown_constraints_are_literal_and_block_only_when_required(self):
        spoken = "I require certified allergy-safe food"
        literal = constraints(spoken, quoted=(spoken,))
        self.assertIn("cannot verify", constraint_problem(literal, route_origin=True, mode=True))
        self.assertEqual(literal[0].wording, spoken)
        self.assertEqual(constraints("Show me temples", quoted=("I require live venue compliance",)), [])
        optional = constraints("I would like a sensory-friendly venue", quoted=("I would like a sensory-friendly venue",))
        self.assertEqual(optional[0].strength, "preferred")
        self.assertIsNone(constraint_problem(optional, route_origin=True, mode=True))
        self.assertEqual(evaluate_constraints(optional, None, None, None)[0].status, "unknown")
        self.assertEqual(constraints("Remove the requirement for I require certified allergy-safe food", literal), [])

    def test_standalone_unverifiable_constraint_uses_the_literal_correction_path(self):
        context, _, _ = selected_fixture("16:00:00")
        text = "I require certified allergy-safe food."
        quotes = literal_constraint_turn(text)
        self.assertEqual(quotes, ["I require certified allergy-safe food"])
        updated = patch_turn(context, text, quotes)
        self.assertFalse(updated.is_confirmed)
        self.assertEqual(updated.custom_constraints[0].kind, "unverified")
        self.assertIn("cannot verify", constraint_problem(
            updated.custom_constraints, route_origin=True, mode=True,
        ))
        self.assertEqual(updated.selected_place_ids, context.selected_place_ids)
        self.assertFalse(literal_constraint_turn(text + " Start in Kandy."))
        self.assertFalse(literal_constraint_turn("Do I require certified allergy-safe food?"))

    def test_inclusive_exclusive_limits_and_unknown_legs_use_verified_values(self):
        inclusive = constraints("Attractions must be within 2 km one way from the starting point")
        strict = constraints("Attractions must be under 2 km one way from the starting point")
        self.assertEqual(evaluate_constraints(inclusive, None, 0, 2000)[0].status, "met")
        self.assertEqual(evaluate_constraints(strict, None, 0, 2000)[0].status, "conflict")
        strict = constraints("Change the travel distance limit to 3 km", strict)
        self.assertEqual(evaluate_constraints(strict, None, 0, 3000)[0].status, "conflict")
        self.assertEqual(evaluate_constraints(strict, None, 0, None)[0].status, "unknown")
        self.assertIn("verified starting point and travel mode", constraint_problem(inclusive, route_origin=False, mode=True))
        self.assertTrue(constraints("Prefer attractions within 2 km one way")[0].strength == "preferred")

    def test_narrow_place_targets_and_a_strict_cap_survive_a_flexible_limit(self):
        from app.trip_constraints import matching_constraints
        records = constraints("Museums must be within 20 minutes one way. I prefer museums within 10 minutes one way.")
        self.assertEqual([entry.strength for entry in matching_constraints(records, "attraction", ("history museum",))],
                         ["required", "preferred"])
        self.assertEqual(matching_constraints(records, "attraction", ("temples",)), ())
        self.assertTrue(all(check.status == "unknown" for check in
                            evaluate_constraints(records, None, 120, 100, venue_categories=("Historic and Protected Site",))))
        self.assertTrue(all(check.status == "met" for check in
                            evaluate_constraints(records, None, 120, 100, venue_categories=("History Museum",))))

    def test_old_ranked_pages_cannot_claim_new_constraints(self):
        context, _, groups = selected_fixture("16:00:00")
        fixed = patch_turn(context, "Attractions must be within 20 minutes one way.")
        page = new_state(fixed, "assistant-page", groups)
        revised = patch_turn(fixed, "Change the travel time limit to 15 minutes.")
        text, cards, update = next_page("temple", revised, page, groups)
        self.assertIn("earlier constraints", text)
        self.assertEqual(cards, [])
        self.assertIsNone(update)


class AccessibilityScheduleTests(IsolatedAsyncioTestCase):
    async def scenario(self, *, multi_day=False, barrier=None, required=False, strict=False):
        context, page, _ = selected_fixture("17:00:00", required=False)
        context = context.model_copy(update={"travel_modes": ["wheelchair"]})
        if multi_day:
            tomorrow = sri_lanka_now().date() + timedelta(days=1)
            context = context.model_copy(update={"trip_start_date": tomorrow, "trip_end_date": tomorrow + timedelta(days=1)})
        if strict:
            context = context.model_copy(update={"custom_constraints": constraints("Attractions must be within 2 minutes one way.")})
        if required:
            fixed = FixedTravelPlace.model_validate({"id": "fixed-visit", "name": "Required Garden",
                "role": "requiredStop", "location": context.fixed_places[0].location})
            context = context.model_copy(update={"fixed_places": [*context.fixed_places, fixed]})
        async def route_provider(*, locations, travel_mode):
            self.assertEqual(travel_mode, "wheelchair")
            return matrix_for(locations)
        def evidence(place, *args, **kwargs):
            return access(barrier if barrier and place["name"] == "Temple Two"
                          else "supported" if place["name"] == "Temple Two" else "limited")
        with patch.object(single, "assess_venue_accessibility", side_effect=evidence), \
                patch.object(single, "get_route_matrix", AsyncMock(side_effect=route_provider)) as one, \
                patch.object(multi, "get_route_matrix", AsyncMock(side_effect=route_provider)) as many, \
                patch.object(single, "load_confirmed_forecasts", AsyncMock(return_value={})), \
                patch.object(multi, "load_confirmed_forecasts", AsyncMock(return_value={})):
            result = await single.build_conversation_itinerary(context=context, recommendation_groups=[],
                                                                selected_results=page["selectedResults"])
        (many if multi_day else one).assert_awaited_once()
        return result

    async def test_single_day_prefers_supported_before_limited_and_keeps_evidence(self):
        text, route = await self.scenario()
        self.assertEqual([stop["id"] for stop in route["stops"]], ["temple-2", "temple-1"])
        self.assertEqual([stop["venueAccessibility"]["status"] for stop in route["stops"]], ["supported", "limited"])
        self.assertIn("Venue evidence supports", text)
        self.assertIn("limited at Temple One", text)

    async def test_multi_day_places_supported_before_limited_without_losing_required_unknown(self):
        text, route = await self.scenario(multi_day=True, required=True)
        actual = [stop for day in route["days"] for stop in day["stops"]]
        self.assertCountEqual([stop["id"] for stop in actual], ["temple-2", "temple-1", "fixed-visit"])
        self.assertLess([stop["id"] for stop in actual].index("temple-2"),
                        [stop["id"] for stop in actual].index("temple-1"))
        self.assertIn("Venue accessibility is unverified at Required Garden", text)
        self.assertIn("wheelchair profile", text)

    async def test_documented_barrier_requests_decision_without_itinerary_override(self):
        for days in (False, True):
            with self.subTest(multi_day=days), self.assertRaisesRegex(single.ItineraryNotFeasible, "documented barrier .*Your selection is saved"):
                await self.scenario(multi_day=days, barrier="unsuitable")

    async def test_strict_route_limit_blocks_final_route_without_dropping_choices(self):
        with self.assertRaisesRegex(single.ItineraryNotFeasible, "does not meet .*Your choices are saved"):
            await self.scenario(strict=True)


class ConstraintRankingTests(IsolatedAsyncioTestCase):
    async def test_wheelchair_visited_node_limit_uses_bounded_directed_batches(self):
        context, _, _ = selected_fixture("16:00:00")
        context = context.model_copy(update={"travel_modes": ["wheelchair"], "custom_constraints": constraints(
            "Attractions must be within 15 minutes one way.",
        )})
        [task] = build_recommendation_tasks(context)
        places = [{"name": f"place {i}", "latitude": 7.28 + i / 1000, "longitude": 80.63} for i in range(6)]

        async def matrix(*, locations, travel_mode):
            self.assertEqual(travel_mode, "wheelchair")
            if len(locations) > 6:
                raise HTTPException(status_code=502, detail="Search exceeds the limit of visited nodes.")
            return matrix_for(locations)

        with patch.object(engine, "get_route_matrix", AsyncMock(side_effect=matrix)) as provider:
            self.assertIsNone(await engine._load_route_information(task.request, places))
        self.assertEqual([len(call.kwargs["locations"]) for call in provider.await_args_list], [8, 6, 4])
        self.assertTrue(all(place["route"]["directedEstimateSource"] == "OpenRouteService" for place in places))
        self.assertTrue(all(place["route"]["outboundDurationSeconds"] > 0 for place in places))

    async def test_hard_limit_filters_before_count_or_named_boost_and_soft_preference(self):
        context, _, _ = selected_fixture("16:00:00")
        context = context.model_copy(update={"custom_constraints": constraints(
            "Attractions must be within 15 minutes one way. I prefer attractions within 1 km one way."
        )})
        [task] = build_recommendation_tasks(context)
        places = [{"name": name, "latitude": 7.29, "longitude": 80.63, "categories": [],
                   "route": {"travelMode": task.request.travel_mode,
                             "directedEstimateSource": "OpenRouteService" if trusted else None,
                             "outboundDurationSeconds": seconds, "outboundDistanceMeters": metres}}
                  for name, trusted, seconds, metres in (("Explicit but too far", True, 901, 100),
                                                        ("Unknown", False, 5, 50), ("Allowed", True, 899, 900),
                                                        ("Also allowed", True, 899, 1300))]
        with patch.object(engine, "_collect_candidates", AsyncMock(return_value=places)), \
                patch.object(engine, "_load_route_information", AsyncMock()), \
                patch.object(engine, "_load_location_weather_summary", AsyncMock()), \
                patch.object(engine, "_load_candidate_weather_information", AsyncMock()):
            result = await engine.generate_recommendations(task.request, requested_count=2,
                                                          explicit_place_name="Explicit but too far")
        self.assertEqual([item["name"] for item in result["topRecommendations"]], ["Allowed", "Also allowed"])
        self.assertIn("lacked the evidence", result["constraintNotice"])
        checks = result["topRecommendations"][0]["constraintEvidence"]
        self.assertEqual([(item["strength"], item["status"]) for item in checks], [("required", "met"), ("preferred", "met")])
        self.assertIn("OpenRouteService estimated", result["topRecommendations"][0]["explanation"])
