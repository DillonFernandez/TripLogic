"""IB10-focused visit budgets, directed routing and transcript results."""
import unittest
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

from fastapi import HTTPException
import httpx

from app import conversation_itinerary_builder as builder, recommendation_engine as engine
from app import conversation_router as router
from app import openrouteservice as ors
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_itinerary_timing import overall_allowance_seconds, visit_duration
from app.conversation_models import TravelContext, TravelContextStage
from app.conversation_recommendation_adapter import build_recommendation_tasks
from app.conversation_recommendation_pages import new_state, ranked_groups
from app.conversation_selections import apply_selections
import test_recommendation_pages_ib08 as fixture

END = {**fixture.KANDY, "displayName": "Peradeniya", "latitude": 7.263, "longitude": 80.597}
VISIT = (7.285, 80.641)


def context(end_time="09:00:00", *, confirmed=True):
    day = (datetime.now(ZoneInfo("Asia/Colombo")) + timedelta(days=1)).date()
    group = fixture.group("temple", "temples", count=1)
    group["preferences"] = ["temples", "30-minute visit"]
    return refresh_missing_fields(TravelContext(
        startingLocation=fixture.KANDY, requestGroups=[group], requiresCompleteItinerary=True,
        tripStartDate=day, tripEndDate=day, dailyStartTime="08:00:00", dailyEndTime=end_time,
        travelModes=["driving"], travelPartyDescription="solo traveller",
        fixedPlaces=[{"id": "finish", "name": "Peradeniya", "role": "endPoint", "location": END, "confirmed": True}],
    )).model_copy(update={"is_confirmed": confirmed})


def groups():
    group = fixture.ranked("temple", "temples", count=1, requested=1)
    place = group["result"]["topRecommendations"][0]
    place.update(latitude=VISIT[0], longitude=VISIT[1])
    return [group]


MATRIX = {"durationsSeconds": [[0, 300, 500], [13000, 0, 600], [0, 900, 0]],
          "distancesMeters": [[0, 1000, 3000], [2000, 0, 2300], [3000, 2500, 0]]}


async def build_selected(ctx, discovery):
    cards = ranked_groups(discovery)
    ctx, _, page = apply_selections("Select the first temple.", ctx, new_state(ctx, "cards", cards), cards)
    return await builder.build_conversation_itinerary(
        context=ctx, recommendation_groups=discovery, selected_results=page["selectedResults"],
    )


def enable_itinerary_turns():
    router.get_conversation_interpreter.side_effect = None
    router.get_conversation_interpreter.return_value = Mock(
        interpret=AsyncMock(return_value=ConversationInterpretation(action="requestItinerary")),
    )


class TimingTests(unittest.IsolatedAsyncioTestCase):
    async def test_hosted_matrix_request_preserves_direction_and_unknown_legs(self):
        payload = {
            "durations": [[0, 300, 500], [13000, 0, None], [500, 900, 0]],
            "distances": MATRIX["distancesMeters"],
        }

        async def respond(client, request, **kwargs):
            self.assertEqual(str(request.url), "https://api.heigit.org/openrouteservice/v2/matrix/driving-car")
            self.assertEqual(request.method, "POST")
            self.assertTrue(request.headers.get("Authorization"))
            self.assertEqual(json.loads(request.content), {
                "locations": [[80.6337, 7.2906], [80.641, 7.285], [80.597, 7.263]],
                "metrics": ["duration", "distance"], "units": "m",
            })
            return httpx.Response(200, json=payload, request=request)

        with patch.object(httpx.AsyncClient, "send", new=respond):
            result = await ors.get_route_matrix(
                locations=[(7.2906, 80.6337), VISIT, (7.263, 80.597)], travel_mode="driving",
            )
        self.assertEqual(result["durationsSeconds"], payload["durations"])

    def test_activity_and_preference_specific_durations(self):
        self.assertEqual(visit_duration("attraction", [], ["Temple"]).target, 45 * 60)
        self.assertEqual(visit_duration("attraction", ["brief visit"], ["Temple"]).target, 30 * 60)
        self.assertEqual(visit_duration("attraction", [], ["Hiking"]).minimum, 60 * 60)
        explicit = visit_duration("attraction", ["45-minute visit"], ["Hiking"])
        self.assertEqual((explicit.minimum, explicit.target, explicit.supplied), (2700, 2700, True))
        self.assertEqual(overall_allowance_seconds(None, None, "two hours"), 7200)

    async def test_exact_fit_asymmetric_endpoint_buffers_and_elapsed_time(self):
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)) as matrix:
            text, data = await build_selected(context(), groups())
        self.assertEqual(matrix.call_args.kwargs["locations"], [(7.2906, 80.6337), VISIT, (7.263, 80.597)])
        self.assertEqual((data["travelSeconds"], data["visitSeconds"], data["reservedBufferSeconds"]), (900, 1800, 900))
        self.assertEqual((data["totalDurationSeconds"], data["unusedTimeSeconds"]), (3600, 0))
        self.assertEqual(data["arrivalTime"][-8:], "09:00:00")
        self.assertEqual(data["stops"][0]["visitStart"][-8:], "08:15:00")
        self.assertIn("09:00 Finish at Peradeniya", text)
        self.assertIn("60 min (15 min travel, 30 min visits, 15 min extra time for delays)", text)

    async def test_over_limit_and_missing_endpoint_leg_are_different(self):
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)):
            with self.assertRaises(builder.SelectedRouteOverrun) as error:
                await build_selected(context("08:59:59"), groups())
            self.assertEqual(error.exception.additional_seconds, 1)
        broken = {**MATRIX, "durationsSeconds": [[0, 300, 500], [120, 0, None], [300, 100, 0]]}
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=broken)):
            with self.assertRaisesRegex(builder.ConversationItineraryBuilderError, "unavailable"):
                await build_selected(context(), groups())

    async def test_estimate_adjusts_to_time_after_long_leg_allowance(self):
        ctx = context("09:42:00")
        ctx.request_groups[0].preferences = ["temples"]
        long_leg = {**MATRIX, "durationsSeconds": [[0, 1800, 500], [13000, 0, 600], [0, 900, 0]]}
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=long_leg)):
            _, data = await build_selected(ctx, groups())
        self.assertEqual(data["reservedBufferSeconds"], 1200)
        self.assertEqual(data["stops"][0]["visitSeconds"], 42 * 60)

    async def test_adapter_and_recommendation_feasibility_keep_exact_and_over_limit_candidates(self):
        for end_time, fits in (("09:00:00", True), ("08:59:59", False)):
            ctx = context(end_time)
            request = build_recommendation_tasks(ctx)[0].request
            candidate = groups()[0]["result"]["topRecommendations"][0]
            with patch.object(engine, "get_route_matrix", new=AsyncMock(return_value=MATRIX)) as matrix:
                await engine._load_route_information(request, [candidate])
            self.assertEqual(matrix.call_args.kwargs["locations"][-1], (7.263, 80.597))
            route = candidate["route"]
            self.assertEqual(route["timeFeasible"], fits)
            self.assertEqual(route["totalPlannedMinutes"], 60)
            self.assertIsNone(route["roundTripDurationSeconds"])
            explanation = engine._build_explanation(candidate=candidate, request=request, route=route,
                                                    weather_assessment={}, partner_match=False)
            self.assertIn("fits" if fits else "exceeds", explanation)
            self.assertIn("Peradeniya", explanation)

    async def test_missing_provider_evidence_is_not_reported_as_infeasible(self):
        request = build_recommendation_tasks(context())[0].request
        candidate = groups()[0]["result"]["topRecommendations"][0]
        with patch.object(engine, "get_route_matrix", new=AsyncMock(side_effect=HTTPException(503))):
            await engine._load_route_information(request, [candidate])
        explanation = engine._build_explanation(candidate=candidate, request=request, route=candidate["route"],
                                                weather_assessment={}, partner_match=False)
        self.assertIn("feasibility is unknown", explanation)
        self.assertIsNone(candidate["route"]["durationSeconds"])

    async def test_reuses_matrix_only_when_it_contains_configured_endpoint(self):
        saved = groups()
        saved[0]["result"]["_internalRouteMatrix"] = {**MATRIX, "locations": [
            {"latitude": lat, "longitude": lon} for lat, lon in [(7.2906, 80.6337), VISIT, (7.263, 80.597)]
        ]}
        with patch.object(builder, "get_route_matrix", new=AsyncMock()) as matrix:
            _, data = await build_selected(context(), saved)
        matrix.assert_not_awaited()
        self.assertEqual(data["finalLeg"], {"travelSeconds": 600, "bufferSeconds": 300, "distanceMeters": 2300})


class WorkflowTest(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixture.WorkflowTests.asyncSetUp
    load = fixture.WorkflowTests.load
    save = fixture.WorkflowTests.save
    turn = fixture.WorkflowTests.turn

    async def test_confirmed_discovery_cards_then_selection_and_inline_itinerary(self):
        self.context = context(confirmed=False)
        self.context = self.context.model_copy(update={
            "stage": TravelContextStage.AWAITING_CONFIRMATION,
            "confirmation_summary": build_confirmation_summary(self.context),
        })
        self.history.append(f"Assistant: {self.context.confirmation_summary}")
        self.dispatch.return_value = groups()
        enable_itinerary_turns()
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)) as provider:
            discovery = await self.turn("yes")
            self.assertIsNone(discovery["data"]["itinerary"])
            provider.assert_not_awaited()
            await self.turn("Select the first temple.")
            reply = await self.turn("Build the itinerary.")
        self.assertEqual(reply["type"], "itinerary")
        self.assertIn("Finish at Peradeniya", reply["text"])
        self.assertEqual(reply["data"]["itinerary"]["totalDurationSeconds"], 3600)
        self.assertEqual(len(discovery["data"]["recommendationGroups"]), 1)

    async def test_over_limit_keeps_cards_with_explicit_notice(self):
        self.context = context("08:59:59", confirmed=False)
        self.context = self.context.model_copy(update={
            "stage": TravelContextStage.AWAITING_CONFIRMATION,
            "confirmation_summary": build_confirmation_summary(self.context),
        })
        self.history.append(f"Assistant: {self.context.confirmation_summary}")
        self.dispatch.return_value = groups()
        enable_itinerary_turns()
        with patch.object(builder, "get_route_matrix", new=AsyncMock(return_value=MATRIX)):
            discovery = await self.turn("yes")
            await self.turn("Select the first temple.")
            reply = await self.turn("Build the itinerary.")
        self.assertEqual(reply["type"], "warning")
        self.assertIn("1 sec more", reply["text"])
        self.assertIsNone(reply["data"]["itinerary"])
        self.assertEqual(len(discovery["data"]["recommendationGroups"]), 1)
