"""Selected single-day routes, inline warnings, and traveller corrections."""
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from app import conversation_itinerary_builder as builder, conversation_router as router
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_patcher import ContextPatchClarificationRequired, apply_conversation_interpretation
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_models import FixedTravelPlace, TravelContextStage
from app.conversation_recommendation_pages import context_key, new_state, ranked_groups
from app.conversation_selections import apply_selections
import test_itinerary_timing_ib10 as timing
import test_recommendation_pages_ib08 as fixture


SECOND = (7.283, 80.648)
MATRIX = {"durationsSeconds": [[0, 700, 300, 400], [200, 0, 900, 600],
                               [300, 200, 0, 400], [400, 500, 600, 0]],
          "distancesMeters": [[0, 2100, 900, 1100], [700, 0, 2800, 1900],
                              [950, 650, 0, 1200], [1250, 1700, 1900, 0]]}


def selected_fixture(end_time, *, required=False):
    context = timing.context(end_time).model_copy(update={"stage": TravelContextStage.CONFIRMED})
    context.request_groups[0].requested_count = 2
    pool = ranked_groups([fixture.ranked("temple", "temples", count=2)])
    first, second = pool[0]["result"]["topRecommendations"]
    first.update(name="Temple One", latitude=timing.VISIT[0], longitude=timing.VISIT[1])
    second.update(name="Temple Two", latitude=SECOND[0], longitude=SECOND[1])
    if required:
        extra = context.fixed_places[0].model_copy(update={
            "id": "fixed", "name": "Required Garden", "role": builder.FixedTravelPlaceRole.REQUIRED_STOP,
            "notes": "30-minute visit",
            "location": context.fixed_places[0].location.model_copy(update={"latitude": SECOND[0], "longitude": SECOND[1]}),
        })
        context.fixed_places.append(extra)
    context.confirmation_summary = build_confirmation_summary(context)
    page = new_state(context, "selected-source", pool)
    context, _, page = apply_selections("Select the first temple" if required else "Select both temples", context, page, pool)
    return context, page, pool


class SelectedRouteTests(IsolatedAsyncioTestCase):
    def test_required_stop_extraction_retains_origin_and_endpoint_without_invented_names(self):
        ctx = timing.context("10:00:00")
        interpretation = ConversationInterpretation.model_validate({
            "action": "correctInformation", "contextPatch": {"requiredStopNames": ["Garden"]},
        })
        updated = apply_conversation_interpretation(
            current_context=ctx, interpretation=interpretation, traveller_message="We must visit Garden.",
        )
        self.assertEqual(updated.starting_location, ctx.starting_location)
        self.assertEqual(updated.fixed_places[0], ctx.fixed_places[0])
        self.assertEqual(updated.fixed_places[1].role, builder.FixedTravelPlaceRole.REQUIRED_STOP)
        self.assertFalse(updated.fixed_places[1].location.is_route_ready)
        self.assertFalse(updated.is_ready_for_confirmation)
        with self.assertRaises(ContextPatchClarificationRequired):
            apply_conversation_interpretation(
                current_context=ctx, interpretation=interpretation, traveller_message="We must visit another temple.",
            )

    async def test_directed_exact_fit_orders_selected_and_required_stop(self):
        ctx, page, _ = selected_fixture("09:43:20", required=True)
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)) as matrix:
            text, route = await builder.build_conversation_itinerary(
                context=ctx, recommendation_groups=[], selected_results=page["selectedResults"],
            )
        self.assertEqual(matrix.call_args.kwargs["locations"], [(7.2906, 80.6337), timing.VISIT, SECOND, (7.263, 80.597)])
        self.assertEqual([stop["id"] for stop in route["stops"]], ["fixed", "temple-1"])
        self.assertEqual([route[key] for key in ("travelSeconds", "visitSeconds", "reservedBufferSeconds", "totalDurationSeconds", "unusedTimeSeconds")],
                         [1100, 3600, 1500, 6200, 0])
        self.assertIn("Finish at Peradeniya", text)

    async def test_missing_complete_route_is_distinct_from_time_overrun(self):
        ctx, page, _ = selected_fixture("09:00:00")
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)):
            with self.assertRaises(builder.SelectedRouteOverrun) as error:
                await builder.build_conversation_itinerary(context=ctx, recommendation_groups=[], selected_results=page["selectedResults"])
        self.assertEqual(error.exception.available_seconds, 3600)
        broken = {**MATRIX, "durationsSeconds": [[0, 700, 300, 400], [200, 0, None, 600], [300, None, 0, 400], [400, 500, 600, 0]]}
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=broken)):
            with self.assertRaisesRegex(builder.ItineraryNotFeasible, "unavailable for a complete route"):
                await builder.build_conversation_itinerary(context=ctx, recommendation_groups=[], selected_results=page["selectedResults"])

    async def test_untrusted_selection_never_reaches_provider(self):
        ctx, _, _ = selected_fixture("10:00:00")
        with patch.object(builder, "get_route_matrix", new=AsyncMock()) as matrix:
            with self.assertRaisesRegex(builder.ItineraryNotFeasible, "saved results"):
                await builder.build_conversation_itinerary(context=ctx, recommendation_groups=[], selected_results={})
        matrix.assert_not_called()

    async def test_unverified_required_stop_is_never_silently_skipped(self):
        ctx, page, _ = selected_fixture("10:00:00", required=True)
        ctx.fixed_places[-1].confirmed = False
        with patch.object(builder, "get_route_matrix", new=AsyncMock()) as matrix:
            with self.assertRaisesRegex(builder.ItineraryNotFeasible, "verified location for the required stop"):
                await builder.build_conversation_itinerary(context=ctx, recommendation_groups=[], selected_results=page["selectedResults"])
        matrix.assert_not_called()


class WarningWorkflowTests(IsolatedAsyncioTestCase):
    asyncSetUp = fixture.WorkflowTests.asyncSetUp
    load = fixture.WorkflowTests.load
    save = fixture.WorkflowTests.save
    turn = fixture.WorkflowTests.turn

    def prepare(self):
        self.context, self.saved, self.pool = selected_fixture("09:20:00")
        self.history.extend([f"Assistant: {self.context.confirmation_summary}", "Traveller: yes"])
        interpreter = Mock(interpret=AsyncMock(return_value=ConversationInterpretation(action="requestItinerary")))
        router.get_conversation_interpreter.side_effect = None
        router.get_conversation_interpreter.return_value = interpreter

    async def test_hotel_endpoint_restatement_preserves_selections_and_requires_itinerary_review(self):
        for wording, source in (
            ("Build the single-day itinerary for my selected places, starting and finishing at the booked hotel.", "searched"),
            ("Build the single-day itinerary for my selected places, starting and finishing at the booked hotel.", "venue"),
            ("Create the itinerary.", None),
        ):
            with self.subTest(source=source):
                self.prepare()
                self.responses.clear()
                base_place = FixedTravelPlace(
                    id="booked-base-kandy", name="Grand Kandyan Hotel", role="dailyBase",
                    location=timing.context().starting_location, notes="for two nights",
                )
                self.context = self.context.model_copy(update={
                    "starting_location": None, "fixed_places": [base_place],
                    "requires_complete_itinerary": False, "daily_end_time": "17:00:00",
                })
                self.context.confirmation_summary = build_confirmation_summary(self.context)
                self.history[:] = [f"Assistant: {self.context.confirmation_summary}", "Traveller: yes"]
                self.saved = {**self.saved, "contextKey": context_key(self.context)}
                base = self.context.verified_booked_base
                selected = self.context.selected_place_ids[:]
                if source:
                    search = "the booked hotel" if source == "searched" else "The Grand Kandyan Hotel, Kandy"
                    location = {"operation": "set", "source": source, "searchText": search}
                    router.get_conversation_interpreter.return_value.interpret.return_value = (
                        ConversationInterpretation.model_validate({
                            "action": "requestItinerary",
                            "contextPatch": {"startingLocation": location, "finalEndingLocation": location},
                        })
                    )
                with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)) as provider:
                    summary = await self.turn(wording)
                    self.assertEqual(summary["type"], "confirmation")
                    self.assertEqual(self.context.verified_booked_base, base)
                    self.assertEqual(self.context.selected_place_ids, selected)
                    provider.assert_not_awaited()
                    route = await self.turn("yes")
                self.assertEqual(route["type"], "itinerary")
                itinerary = route["data"]["itinerary"]
                self.assertEqual(itinerary["base"], itinerary["endpoint"])
                self.assertEqual({stop["id"] for stop in itinerary["stops"]}, set(selected))
                self.dispatch.assert_not_awaited()

    async def test_warning_is_replay_safe_and_route_recomputes_after_removal(self):
        self.prepare()
        removed_matrix = {"durationsSeconds": [[0, 700, 400], [200, 0, 600], [400, 500, 0]],
                          "distancesMeters": [[0, 2100, 1100], [700, 0, 1900], [1250, 1700, 0]]}
        with patch.object(builder, "get_route_matrix", new=AsyncMock(side_effect=[MATRIX, removed_matrix])) as provider:
            warning = await self.turn("Build the route.")
            self.assertEqual(warning["type"], "warning")
            self.assertEqual(warning["data"]["routeOverrun"]["availableSeconds"], 4800)
            self.assertEqual(self.context.selected_place_ids, ["temple-1", "temple-2"])
            self.assertTrue(self.saved["routeOverrun"])
            self.assertEqual(await self.turn("Build the route.", replay=1), warning)
            route = await self.turn("Remove the second temple.")
        self.assertEqual(route["type"], "itinerary")
        self.assertIn("Removed Temple Two", route["text"])
        self.assertEqual(self.context.selected_place_ids, ["temple-1"])
        self.assertNotIn("routeOverrun", self.saved)
        self.assertEqual(provider.await_count, 2)
        self.dispatch.assert_not_awaited()

    async def test_later_time_requires_a_new_summary_and_preserves_saved_cards(self):
        self.prepare()
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)) as provider:
            self.assertEqual((await self.turn("Build the route."))["type"], "warning")
            ambiguous = await self.turn("Increase available time to two or three hours.")
            self.assertIn("time window has not changed", ambiguous["text"])
            summary = await self.turn("Add 45 minutes.")
            self.assertEqual(summary["type"], "confirmation")
            self.assertEqual(self.context.daily_end_time, "10:05:00")
            self.assertFalse(self.context.is_confirmed)
            self.assertEqual(provider.await_count, 1)
            route = await self.turn("Yes")
        self.assertEqual(route["type"], "itinerary")
        self.assertEqual([stop["id"] for stop in route["data"]["itinerary"]["stops"]], ["temple-2", "temple-1"])
        self.assertEqual(self.context.selected_place_ids, ["temple-1", "temple-2"])
        self.assertEqual(provider.await_count, 2)
        self.dispatch.assert_not_awaited()
