"""Selection-gated routes and directed matrix optimization."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app import conversation_itinerary_builder as builder, conversation_router as router
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_selections import SelectionClarification, current_route_selections
import test_selected_routes_ib11 as fixtures

MATRIX = fixtures.MATRIX
selected_fixture = fixtures.selected_fixture


class ConstrainedItineraryTests(IsolatedAsyncioTestCase):
    async def build(self, context, page, matrix=MATRIX):
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value=matrix)) as provider, \
                patch.object(builder, "load_confirmed_forecasts", AsyncMock(return_value={})):
            result = await builder.build_conversation_itinerary(
                context=context, recommendation_groups=[], selected_results=page["selectedResults"],
            )
        provider.assert_awaited_once()
        return result

    async def test_duration_tie_uses_directed_distances_and_keeps_endpoint(self):
        context, page, _ = selected_fixture("12:00:00")
        matrix = {
            "durationsSeconds": [[0, 120, 120, 90], [120, 0, 180, 120], [120, 180, 0, 120], [90, 120, 120, 0]],
            "distancesMeters": [[0, 500, 200, 150], [300, 0, 800, 300], [500, 250, 0, 450], [140, 280, 330, 0]],
        }
        _, route = await self.build(context, page, matrix)
        self.assertEqual([stop["id"] for stop in route["stops"]], ["temple-2", "temple-1"])
        self.assertEqual(route["routeDistanceMeters"], 750)
        self.assertEqual(route["travelSeconds"], 420)
        self.assertEqual(route["endpoint"]["name"], "Peradeniya")

    async def test_missing_distance_has_no_route(self):
        context, page, _ = selected_fixture("12:00:00")
        matrix = {**MATRIX, "distancesMeters": [[0, 2100, 900, 1100], [700, 0, None, 1900],
                                               [950, None, 0, 1200], [1250, 1700, 1900, 0]]}
        with self.assertRaisesRegex(builder.ItineraryNotFeasible, "unavailable for a complete route"):
            await self.build(context, page, matrix)

    async def test_legacy_or_hidden_selection_is_rejected_before_route(self):
        context, page, groups = selected_fixture("12:00:00")
        valid = current_route_selections(context, page, groups)
        self.assertEqual(set(valid["temple"]), {"temple-1", "temple-2"})
        with self.assertRaisesRegex(SelectionClarification, "stale or unverified"):
            current_route_selections(context, {**page, "cursors": {"temple": 1}}, groups)
        with patch.object(builder, "get_route_matrix", AsyncMock()) as provider:
            with self.assertRaisesRegex(builder.ItineraryNotFeasible, "Select at least one displayed"):
                await builder.build_conversation_itinerary(context=context, recommendation_groups=groups)
        provider.assert_not_awaited()

    async def test_overrun_suggests_only_feasible_recalculated_removals(self):
        context, page, _ = selected_fixture("09:20:00")
        before = context.selected_place_ids[:]
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value=MATRIX)) as provider:
            with self.assertRaises(builder.SelectedRouteOverrun) as error:
                await builder.build_conversation_itinerary(
                    context=context, recommendation_groups=[], selected_results=page["selectedResults"],
                )
        provider.assert_awaited_once()
        facts = error.exception.details()
        self.assertEqual((facts["requiredSeconds"], facts["availableSeconds"], facts["additionalSeconds"]),
                         (6200, 4800, 1400))
        self.assertEqual([(option["stopIds"], option["requiredSeconds"], option["secondsSaved"])
                          for option in facts["removalSuggestions"]],
                         [(["temple-1"], 3400, 2800), (["temple-2"], 4000, 2200)])
        self.assertEqual(facts["removalSuggestions"][0]["travelSeconds"], 700)
        self.assertIn("23 min 20 sec more", str(error.exception))
        self.assertIn("Remove Temple One to save 46 min 40 sec", str(error.exception))
        self.assertEqual(context.selected_place_ids, before)

    async def test_required_stops_and_last_selected_card_are_never_suggested_for_removal(self):
        context, page, _ = selected_fixture("09:20:00", required=True)
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value=MATRIX)):
            with self.assertRaises(builder.SelectedRouteOverrun) as error:
                await builder.build_conversation_itinerary(
                    context=context, recommendation_groups=[], selected_results=page["selectedResults"],
                )
        self.assertEqual(error.exception.details()["removalSuggestions"], [])
        self.assertIn("keeping the required stops and at least one selected place", str(error.exception))


class RouteOfferWorkflowTests(IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.WarningWorkflowTests.asyncSetUp
    load = fixtures.WarningWorkflowTests.load
    save = fixtures.WarningWorkflowTests.save
    turn = fixtures.WarningWorkflowTests.turn
    prepare = fixtures.WarningWorkflowTests.prepare

    async def test_explicit_acceptance_saves_exact_warned_route_without_new_matrix(self):
        self.prepare()
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value=MATRIX)) as provider, \
                patch.object(builder, "load_confirmed_forecasts", AsyncMock(return_value={})):
            warning = await self.turn("Build the route.")
            self.assertEqual(warning["type"], "warning")
            self.assertIsNone(warning["data"]["itinerary"])
            offered = self.saved["pendingRouteOverrun"]["itinerary"]
            accepted = await self.turn("I accept the overrun.")
            repeated = await self.turn("I accept the overrun.", replay=2)
        provider.assert_awaited_once()
        self.assertEqual(accepted, repeated)
        self.assertEqual(accepted["type"], "itinerary")
        self.assertIn("Accepted time overrun", accepted["text"])
        self.assertEqual(accepted["data"]["routeOverrun"]["additionalSeconds"], 1400)
        self.assertTrue(accepted["data"]["routeOverrun"]["accepted"])
        route = accepted["data"]["itinerary"]
        self.assertEqual({key: route[key] for key in offered}, offered)
        self.assertEqual(route["unusedTimeSeconds"], 0)
        self.assertEqual(self.context.selected_place_ids, ["temple-1", "temple-2"])
        self.assertNotIn("pendingRouteOverrun", self.saved)
        self.assertEqual(self.responses["ib08-request-2"].assistant_messages[0].data["itinerary"], route)

    async def test_model_action_and_vague_yes_do_not_authorize_override_then_decline(self):
        self.prepare()
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value=MATRIX)) as provider, \
                patch.object(builder, "load_confirmed_forecasts", AsyncMock(return_value={})):
            await self.turn("Build the route.")
            router.get_conversation_interpreter.return_value.interpret.return_value = (
                ConversationInterpretation(action="continueDespiteRouteWarning")
            )
            for reply in ("Yes.", "Maybe accept the overrun.", "I accept the overrun if there is less traffic."):
                with self.subTest(reply=reply):
                    result = await self.turn(reply)
                    self.assertIsNone(result["data"]["itinerary"])
                    self.assertIn("pendingRouteOverrun", self.saved)
            refused = await self.turn("No.")
            later = await self.turn("I accept the overrun.")
        provider.assert_awaited_once()
        self.assertIn("Your selections are unchanged", refused["text"])
        self.assertNotIn("pendingRouteOverrun", self.saved)
        self.assertIsNone(later["data"]["itinerary"])
        self.assertIn("no current verified overrun", later["text"])

    async def test_time_change_invalidates_offer_and_missing_metrics_cannot_be_accepted(self):
        self.prepare()
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value=MATRIX)) as provider, \
                patch.object(builder, "load_confirmed_forecasts", AsyncMock(return_value={})):
            await self.turn("Build the route.")
            changed = await self.turn("Add 45 minutes.")
            self.assertEqual(changed["type"], "confirmation")
            invalid = await self.turn("I accept the overrun.")
        provider.assert_awaited_once()
        self.assertNotIn("pendingRouteOverrun", self.saved)
        self.assertIsNone(invalid["data"]["itinerary"])
        self.prepare()
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value={"durationsSeconds": []})):
            unavailable = await self.turn("Build the route.")
            invalid = await self.turn("I accept the overrun.")
        self.assertIsNone(unavailable["data"].get("routeOverrun"))
        self.assertIn("unavailable", unavailable["text"])
        self.assertIsNone(invalid["data"]["itinerary"])

    async def test_reselected_place_invalidates_previous_offer(self):
        self.prepare()
        with patch.object(builder, "get_route_matrix", AsyncMock(return_value=MATRIX)) as provider, \
                patch.object(builder, "load_confirmed_forecasts", AsyncMock(return_value={})):
            await self.turn("Build the route.")
            # Removing a stop builds the smaller route and must discard the original offer.
            await self.turn("Remove the second temple.")
            invalid = await self.turn("I accept the overrun.")
        self.assertEqual(provider.await_count, 2)
        self.assertNotIn("pendingRouteOverrun", self.saved)
        self.assertIsNone(invalid["data"]["itinerary"])
