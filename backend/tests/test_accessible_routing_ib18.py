from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
import httpx

from app import conversation_itinerary_builder as itinerary, openrouteservice as ors, recommendation_engine as engine
from app.conversation_claims import grounded_reply
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_patcher import apply_conversation_interpretation
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_location_verifier import LocationResolution, LocationResolutionStatus
from app.conversation_models import TravelContext, TravelContextStage, TravelLocation, TravelRequestGroup
from app.conversation_recommendation_adapter import build_recommendation_tasks
from app.conversation_selections import apply_selections
import test_itinerary_timing_ib10 as timing
import test_geographical_validation_ib01 as locations
import test_selected_routes_ib11 as selections


class AccessibilityContextTests(TestCase):
    def test_explicit_wheelchair_travel_is_distinct_from_venue_access(self):
        old = timing.context(confirmed=False)
        interpretation = ConversationInterpretation.model_validate({"action": "continueCurrentRequest"})
        traveller_message = "Use wheelchair travel and I need an accessible public entrance."
        result = apply_conversation_interpretation(
            current_context=old, interpretation=interpretation, traveller_message=traveller_message,
        )
        self.assertEqual(result.travel_modes, ["wheelchair"])
        for text in ("Keep driving; I need wheelchair access.", "Do not use wheelchair travel."):
            with self.subTest(text=text):
                result = apply_conversation_interpretation(
                    current_context=old, interpretation=interpretation, traveller_message=text,
                )
                self.assertEqual(result.travel_modes, old.travel_modes)

    def test_capability_answer_distinguishes_routing_from_venue_access(self):
        reply = grounded_reply("Does Trip Logic support wheelchair routing?", None, "askTravelQuestion")
        self.assertIn("wheelchair routing", reply)
        self.assertIn("Confirm actual route conditions and venue access separately", reply)

    def test_accessibility_correction_preserves_mode_and_other_requirements(self):
        ctx = timing.context(confirmed=False)
        ctx.accessibility_needs = ["step-free entrance", "lift"]
        update = ConversationInterpretation.model_validate({
            "action": "correctInformation", "contextPatch": {
                "accessibilityNeeds": {"operation": "remove", "values": ["lift"]},
                "travelModes": {"operation": "replace", "values": ["wheelchair"]},
            },
        })
        updated = apply_conversation_interpretation(
            current_context=ctx, interpretation=update, traveller_message="Keep driving. No lift needed; I still need wheelchair access.",
        )
        restored = TravelContext.model_validate_json(updated.model_dump_json(by_alias=True))
        self.assertEqual(restored.accessibility_needs, ["step-free entrance"])
        self.assertEqual(restored.travel_modes, ["driving"])
        self.assertEqual(restored.fixed_places, ctx.fixed_places)

    def test_explicit_wheelchair_choice_overrides_substitute_but_ambiguous_choice_does_not(self):
        old = timing.context()
        update = ConversationInterpretation.model_validate({
            "action": "correctInformation",
            "contextPatch": {"travelModes": {"operation": "replace", "values": ["walking"]}},
        })
        for text in ("Use a wheelchair", "I will travel by wheelchair"):
            with self.subTest(text=text):
                ctx = apply_conversation_interpretation(current_context=old, interpretation=update, traveller_message=text)
                self.assertEqual(ctx.travel_modes, ["wheelchair"])
                self.assertIsNone(ctx.unresolved_travel_mode)
                self.assertFalse(ctx.is_confirmed)
        ambiguous = apply_conversation_interpretation(
            current_context=old, interpretation=update, traveller_message="Walking or wheelchair",
        )
        self.assertEqual(ambiguous.travel_modes, ["driving"])
        self.assertEqual(ambiguous.unresolved_travel_mode, "Walking or wheelchair")
        self.assertFalse(ambiguous.is_ready_for_confirmation)

    def test_selected_place_retained_with_unknown_venue_access(self):
        ctx, pages, pool = selections.selected_fixture("12:00:00")
        ctx.accessibility_needs = ["wheelchair access"]
        updated, reply, _ = apply_selections("Keep the first temple", ctx, pages, pool)
        self.assertEqual(updated.selected_place_ids, ctx.selected_place_ids)
        self.assertIn("Venue accessibility is unknown", reply)


class AccessibleDiscoveryCorrectionTests(IsolatedAsyncioTestCase):
    asyncSetUp = locations.LocationConversationTests.asyncSetUp
    load = locations.LocationConversationTests.load
    save = locations.LocationConversationTests.save
    turn = locations.LocationConversationTests.turn

    async def test_switch_from_confirmed_park_verifies_new_search_without_losing_access_needs(self):
        city = TravelLocation(
            displayName="Colombo", source="searched", verified=True, countryCode="LK",
            latitude=6.93548, longitude=79.84868,
        )
        origin = TravelLocation(
            displayName="Colombo National Museum", source="fixedPlace", verified=True,
            countryCode="LK", providerPlaceId="museum-fixture", latitude=6.9106, longitude=79.8608,
        )
        park = TravelRequestGroup(
            id="park", kind="attraction", query="Viharamahadevi Park",
            preferences=["nature parks"], searchLocation=city,
        )
        self.context = timing.context("17:00:00").model_copy(update={
            "stage": TravelContextStage.CONFIRMED, "starting_location": origin, "fixed_places": [],
            "requires_complete_itinerary": False, "request_groups": [park],
            "travel_modes": ["wheelchair"],
            "accessibility_needs": ["step-free entrances", "accessible lift"],
        })
        self.context = TravelContext.model_validate({
            **self.context.model_dump(), "confirmation_summary": build_confirmation_summary(self.context),
        })
        self.resolver.side_effect = None
        self.resolver.return_value = LocationResolution(LocationResolutionStatus.VERIFIED, city)
        self.interpreter.interpret.return_value = ConversationInterpretation.model_validate({
            "action": "correctInformation", "responseIntent": "correctTripDetails",
            "contextPatch": {"requestGroups": {
                "operation": "replace",
                "targets": [{"kind": "attraction", "query": "Viharamahadevi Park"}],
                "groups": [{"kind": "restaurant", "query": "restaurants", "requestedCount": 2,
                            "searchLocationText": "Colombo", "preferences": ["no specific preference"],
                            "required": True}],
            }},
        })
        response = await self.turn(
            "Instead of the park, find two restaurants in Colombo. Any cuisine is fine. "
            "Keep Colombo National Museum as the starting point, wheelchair travel and my accessibility requirements."
        )
        self.resolver.assert_not_awaited()  # The trip already holds this verified town.
        self.runner.assert_not_awaited()
        self.assertEqual(response["assistantMessages"][0]["type"], "confirmation", response["assistantMessages"][0]["text"])
        self.assertFalse(self.context.is_confirmed)
        self.assertEqual(self.context.starting_location, origin)
        self.assertEqual(self.context.travel_modes, ["wheelchair"])
        self.assertEqual(self.context.accessibility_needs, ["step-free entrances", "accessible lift"])
        self.assertEqual([(g.kind.value, g.requested_count, g.search_location) for g in self.context.request_groups],
                         [("restaurant", 2, city)])
        await self.turn("yes")
        self.runner.assert_awaited_once()


class WheelchairProviderTests(IsolatedAsyncioTestCase):
    async def test_outside_sri_lanka_never_reaches_wheelchair_matrix(self):
        with patch.object(httpx.AsyncClient, "send", new_callable=AsyncMock) as send:
            with self.assertRaisesRegex(HTTPException, "within Sri Lanka"):
                await ors.get_route_matrix(locations=[(7.2906, 80.6337), (13.08, 80.27)], travel_mode="wheelchair")
        send.assert_not_awaited()

    async def test_matrix_verifies_profile_and_preserves_missing_legs(self):
        async def response(_client, request, **kwargs):
            self.assertTrue(request.url.path.endswith("/v2/matrix/wheelchair"))
            return httpx.Response(200, request=request, json={
                "metadata": {"query": {"profile": profile}},
                "distances": [[0, 400], [None, 0]],
                "durations": [[0, 350], [None, 0]],
            })

        with patch.object(httpx.AsyncClient, "send", new=response):
            profile = "wheelchair"
            result = await ors.get_route_matrix(locations=[(7.2906, 80.6337), timing.VISIT], travel_mode="wheelchair")
            self.assertEqual(result["durationsSeconds"], [[0, 350], [None, 0]])
            profile = "foot-walking"
            with self.assertRaisesRegex(HTTPException, "did not confirm"):
                await ors.get_route_matrix(locations=[(7.2906, 80.6337), timing.VISIT], travel_mode="wheelchair")

    async def test_route_evidence_and_venue_unknown_are_distinct_in_scoring(self):
        ctx = timing.context("12:00:00").model_copy(update={
            "travel_modes": ["wheelchair"], "accessibility_needs": ["step-free entrance"],
        })
        request = build_recommendation_tasks(ctx)[0].request
        accessible_label = {"name": "step-free entrance"}
        reachable = {"name": "First", "latitude": timing.VISIT[0], "longitude": timing.VISIT[1],
                     "categories": [accessible_label], "matchedCategories": [accessible_label], "distanceMeters": 5}
        unknown = {**reachable, "name": "Second"}
        matrix = {"durationsSeconds": [[0, 350, None, 10], [None, 0, None, 230], [None, None, 0, None], [100, None, None, 0]],
                  "distancesMeters": [[0, 400, None, 20], [None, 0, None, 400], [None, None, 0, None], [200, None, None, 0]]}
        with patch.object(engine, "get_route_matrix", AsyncMock(return_value=matrix)) as provider:
            await engine._load_route_information(request, [reachable, unknown])
        provider.assert_awaited_once()
        self.assertEqual(provider.await_args.kwargs["travel_mode"], "wheelchair")
        engine._score_candidates(request, [reachable, unknown])
        self.assertGreater(reachable["scoreBreakdown"]["route"], unknown["scoreBreakdown"]["route"])
        self.assertIn("wheelchair profile", reachable["explanation"])
        self.assertIn("Venue accessibility is unknown", reachable["explanation"])
        self.assertIn("wheelchair route estimate is unavailable", unknown["explanation"])
        self.assertNotIn("Provider category evidence", reachable["explanation"])
        with patch.object(engine, "get_route_matrix", AsyncMock(side_effect=HTTPException(503))) as failed:
            await engine._load_route_information(request, [unknown])
        failed.assert_awaited_once()
        self.assertIsNone(unknown["route"]["distanceMeters"])
        self.assertIsNone(unknown["route"]["durationSeconds"])

    async def test_itinerary_never_reuses_walking_matrix_or_drops_selected_stops(self):
        ctx, pages, groups = selections.selected_fixture("12:00:00")
        ctx.travel_modes = ["wheelchair"]
        groups[0]["result"]["_internalRouteMatrix"] = {
            "travelMode": "walking",
            "locations": [{"latitude": lat, "longitude": lon} for lat, lon in (
                (7.2906, 80.6337), timing.VISIT, selections.SECOND, (7.263, 80.597),
            )],
            "durationsSeconds": [[0] * 4 for _ in range(4)],
        }
        with (
            patch.object(itinerary, "get_route_matrix", AsyncMock(return_value=selections.MATRIX)) as provider,
            patch.object(itinerary, "load_confirmed_forecasts", AsyncMock(return_value={})),
        ):
            text, route = await itinerary.build_conversation_itinerary(
                context=ctx, recommendation_groups=groups, selected_results=pages["selectedResults"],
            )
        provider.assert_awaited_once()
        self.assertEqual(provider.await_args.kwargs["travel_mode"], "wheelchair")
        self.assertEqual(route["travelMode"], "wheelchair")
        self.assertEqual(route["endpoint"]["name"], "Peradeniya")
        self.assertEqual({stop["id"] for stop in route["stops"]}, set(ctx.selected_place_ids))
        self.assertIn("Actual conditions and venue access are unverified", text)
