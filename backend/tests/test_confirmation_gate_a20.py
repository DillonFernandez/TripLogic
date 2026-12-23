"""A20-only contracts for the displayed-summary/acceptance dispatch gate."""

from __future__ import annotations

import sys
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import conversation_router  # noqa: E402
from app.auth import get_current_user  # noqa: E402
from app.conversation_confirmation_builder import build_confirmation_summary  # noqa: E402
from app.conversation_context_requirements import refresh_missing_fields  # noqa: E402
from app.conversation_extraction_models import ConversationInterpretation  # noqa: E402
from app.conversation_models import (  # noqa: E402
    FixedTravelPlace, TravelContext, TravelContextStage, TravelLocation,
    TravelRequestGroup,
)
from app.conversation_store import ConversationState  # noqa: E402


def ready_context(stage=TravelContextStage.COLLECTING):
    location = TravelLocation(
        displayName="Kandy", localityName="Kandy", source="searched",
        latitude=7.2906, longitude=80.6337, countryCode="LK", verified=True,
    )
    context = refresh_missing_fields(TravelContext(
        startingLocation=location, tripStartDate="2030-08-08", tripEndDate="2030-08-08",
        dailyStartTime="08:00:00", dailyEndTime="18:00:00", travelModes=["driving"],
        travellerType="soloTraveller", requiresCompleteItinerary=True,
        requestGroups=[TravelRequestGroup(
            id="a20-attraction", kind="attraction", query="temples",
            preferences=["temples"], requestedCount=1, searchLocation=location,
        )],
        fixedPlaces=[FixedTravelPlace(
            id="a20-end", name="Kandy", role="endPoint", location=location, confirmed=True,
        )],
    ))
    if stage != TravelContextStage.COLLECTING:
        context = context.model_copy(update={
            "stage": stage, "confirmation_summary": build_confirmation_summary(context),
            "is_confirmed": stage == TravelContextStage.CONFIRMED,
        })
    return context


class ConfirmationGateA20Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context = ready_context()
        self.responses = []
        self.events = []
        self.turn_number = 0
        self.acceptance_history = False
        self.interpreter = SimpleNamespace(interpret=AsyncMock())
        # These controlled boundaries stand in for the existing provider chain.
        # No provider algorithms, Open Places behavior, or unrelated features are tested.
        self.places = AsyncMock(side_effect=lambda: self.events.append("places"))
        self.weather = AsyncMock(side_effect=lambda: self.events.append("weather"))
        self.routes = AsyncMock(side_effect=lambda: self.events.append("routes"))
        self.runner = AsyncMock(side_effect=self.dispatch)
        self.builder = AsyncMock(return_value=("Day 1: confirmed itinerary", {"days": []}))
        self.geocoder = AsyncMock(side_effect=AssertionError("Locations already verified"))
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("app.conversation_trip_window.sri_lanka_now", return_value=datetime(
            2030, 8, 6, 12, tzinfo=ZoneInfo("Asia/Colombo"))))
        stack.enter_context(patch("app.conversation_weather.get_weather_forecast", new=AsyncMock(return_value={})))
        for name, replacement in (
            ("get_processed_response", Mock(return_value=None)),
            ("load_conversation_state", Mock(side_effect=self.load)),
            ("load_recommendation_pages", Mock(return_value=None)),
            ("validate_traveller_message", Mock(return_value={})),
            ("persist_conversation_response", Mock(side_effect=self.save)),
            ("get_conversation_interpreter", Mock(return_value=self.interpreter)),
            ("generate_conversation_recommendations", self.runner),
            ("build_conversation_itinerary", self.builder),
            ("resolve_sri_lankan_location", self.geocoder),
        ):
            stack.enter_context(patch.object(conversation_router, name, replacement))
        app = FastAPI()
        app.include_router(conversation_router.router)
        app.dependency_overrides[get_current_user] = lambda: {"uid": "a20-synthetic"}
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    def load(self, *, uid, request):
        return ConversationState(
            uid=uid, chat_id=request.chat_id, chat_reference=Mock(), chat_data={"title": "A20 test"},
            context_revision=self.context.revision, context=self.context,
            recent_messages=(
                (f"Assistant: {self.context.confirmation_summary}", "Traveller: yes")
                if self.acceptance_history else ()
            ),
        )

    def save(self, *, state, request, response, recommendation_pages=None):
        self.context = TravelContext.model_validate_json(response.context.model_dump_json())
        self.responses.append(response)
        self.events.append(response.assistant_messages[0].type.value)
        return response

    async def dispatch(self, context, *, include_internal_route_matrix):
        self.assertTrue(context.is_confirmed)
        self.assertEqual(context.stage, TravelContextStage.CONFIRMED)
        self.assertEqual(context.confirmation_summary, build_confirmation_summary(context))
        await self.places()
        await self.weather()
        await self.routes()
        return [{"requestGroupId": "a20-attraction", "result": {"topRecommendations": []}}]

    async def turn(self, text, action="requestItinerary", **interpretation_fields):
        self.turn_number += 1
        self.interpreter.interpret.return_value = ConversationInterpretation.model_validate({
            "action": action, **interpretation_fields,
        })
        response = await self.client.post("/conversation/turn", json={
            "requestId": f"a20-request-{self.turn_number}", "operation": "sendMessage",
            "chatId": "a20-chat", "travellerMessageId": f"a20-message-{self.turn_number}",
            "turnId": f"a20-turn-{self.turn_number}", "text": text,
            "travellerMessageSequence": self.turn_number * 2,
            "clientCreatedAt": datetime.now(timezone.utc).isoformat(),
            "expectedContextRevision": self.context.revision,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assert_gate_closed(self, body):
        for boundary in (self.runner, self.builder, self.places, self.weather, self.routes):
            boundary.assert_not_awaited()
        self.assertFalse(body["metadata"]["externalApisCalled"])
        self.assertFalse(body["context"]["isConfirmed"])
        self.assertFalse(body["assistantMessages"][0]["data"]["recommendationGroups"])

    async def test_itinerary_request_shows_unseen_summary_without_dispatch(self):
        body = await self.turn("Make me an itinerary now")
        self.assert_gate_closed(body)
        self.assertEqual(body["nextAction"], "requestConfirmation")
        self.assertEqual(body["assistantMessages"][0]["type"], "confirmation")
        self.assertEqual(body["assistantMessages"][0]["text"], self.context.confirmation_summary)

    async def test_repeated_itinerary_requests_do_not_accept_displayed_summary(self):
        for text in ("Make an itinerary", "Show my itinerary", "Generate it now"):
            body = await self.turn(text)
            self.assert_gate_closed(body)
            self.assertEqual(body["nextAction"], "requestConfirmation")

    async def test_summary_then_acceptance_opens_discovery_but_not_final_route(self):
        first = await self.turn("Make an itinerary")
        self.assert_gate_closed(first)
        body = await self.turn("yes", action="confirmSummary")
        self.assertTrue(body["context"]["isConfirmed"])
        self.assertIsNone(body["assistantMessages"][0]["data"]["itinerary"])
        self.assertIn("displayed cards", body["assistantMessages"][0]["text"])
        self.assertEqual(self.events, ["confirmation", "places", "weather", "routes", "text"])
        for boundary in (self.runner, self.places, self.weather, self.routes):
            boundary.assert_awaited_once()
        self.builder.assert_not_awaited()

    async def test_acceptance_before_any_summary_only_displays_review(self):
        for text in ("yes", "I accept the summary. Please proceed."):
            with self.subTest(text=text):
                self.context = ready_context()
                body = await self.turn(text, action="confirmSummary")
                self.assert_gate_closed(body)
                self.assertEqual(body["nextAction"], "requestConfirmation")

    async def test_missing_or_stale_stored_summary_cannot_be_accepted(self):
        for stage in (TravelContextStage.AWAITING_CONFIRMATION, TravelContextStage.CONFIRMED):
            for summary in (None, "Outdated summary"):
                with self.subTest(stage=stage, summary=summary):
                    self.context = ready_context(stage).model_copy(update={"confirmation_summary": summary})
                    body = await self.turn("yes", action="confirmSummary")
                    self.assert_gate_closed(body)
                    self.assertEqual(body["nextAction"], "requestConfirmation")
                    self.assertEqual(self.context.confirmation_summary, build_confirmation_summary(self.context))

    async def test_ambiguous_rejected_or_targeted_text_cannot_be_misclassified_as_acceptance(self):
        for text in (
            "no", "not yet", "maybe", "yes?", "I confirm the summary if the weather is good",
            "I accept the summary but change the date", "Make an itinerary now",
            "Keep the first group at one recommendation", "yes keep the first group at 1",
            "Make an itinerary with no changes", "No changes but wait",
        ):
            with self.subTest(text=text):
                self.context = ready_context(TravelContextStage.AWAITING_CONFIRMATION)
                body = await self.turn(text, action="confirmSummary")
                self.assert_gate_closed(body)

    async def test_interpreter_clarification_and_uncertainty_block_dispatch(self):
        for flags in (
            {"requiresClarification": True}, {"requiresUserConfirmation": True},
            {"uncertainties": ["Which trip do you mean?"]},
        ):
            with self.subTest(flags=flags):
                self.context = ready_context(TravelContextStage.AWAITING_CONFIRMATION)
                body = await self.turn("I accept the summary", action="confirmSummary", **flags)
                self.assert_gate_closed(body)

    async def test_changed_context_requires_new_review_then_acceptance(self):
        self.context = ready_context(TravelContextStage.AWAITING_CONFIRMATION)
        old_summary = self.context.confirmation_summary
        body = await self.turn("Yes, change the end date to August 9", action="confirmSummary", contextPatch={
            "tripEndDate": {"operation": "set", "value": "2030-08-09"},
        })
        self.assert_gate_closed(body)
        self.assertNotEqual(self.context.confirmation_summary, old_summary)
        self.assertIn("9 August 2030", self.context.confirmation_summary)
        body = await self.turn("go ahead", action="confirmSummary")
        self.assertTrue(body["context"]["isConfirmed"])
        self.runner.assert_awaited_once()

    async def test_itinerary_request_with_correction_invalidates_previous_acceptance(self):
        self.acceptance_history = True
        self.context = ready_context(TravelContextStage.CONFIRMED)
        body = await self.turn("Make an itinerary ending August 9", contextPatch={
            "tripEndDate": {"operation": "set", "value": "2030-08-09"},
        })
        self.assert_gate_closed(body)
        self.assertEqual(body["nextAction"], "requestConfirmation")

    async def test_new_itinerary_scope_requires_review_of_previously_confirmed_discovery(self):
        self.acceptance_history = True
        self.context = ready_context().model_copy(update={"requires_complete_itinerary": False})
        self.context = self.context.model_copy(update={
            "stage": TravelContextStage.CONFIRMED, "is_confirmed": True,
            "confirmation_summary": build_confirmation_summary(self.context),
        })
        body = await self.turn("Make this a complete itinerary")
        self.assert_gate_closed(body)
        self.assertTrue(body["context"]["requiresCompleteItinerary"])

    async def test_unchanged_summary_acceptance_does_not_stand_in_for_selection(self):
        self.acceptance_history = True
        self.context = ready_context(TravelContextStage.CONFIRMED)
        body = await self.turn("Show the itinerary for the accepted trip")
        self.runner.assert_awaited_once()
        self.builder.assert_not_awaited()
        self.assertIsNone(body["assistantMessages"][0]["data"]["itinerary"])
        self.assertTrue(body["context"]["isConfirmed"])

    async def test_legacy_self_confirmed_flag_without_recorded_acceptance_requires_review(self):
        self.context = ready_context(TravelContextStage.CONFIRMED)
        body = await self.turn("Generate the itinerary now")
        self.assert_gate_closed(body)
        self.assertEqual(body["nextAction"], "requestConfirmation")

    async def test_unverifiable_old_acceptance_is_reviewed_conservatively(self):
        self.context = ready_context(TravelContextStage.CONFIRMED)
        self.assertFalse(conversation_router._has_recorded_summary_acceptance(
            self.context, ("Assistant: An old different summary", "Traveller: yes"),
        ))
        body = await self.turn("Show my itinerary")
        self.assert_gate_closed(body)

    async def test_non_dispatch_acknowledgements_preserve_existing_confirmation(self):
        for text, action, fields in (
            ("Thanks", "continueCurrentRequest", {"assistantReply": "You are welcome."}),
            ("Keep the end date August 8", "confirmSummary", {"contextPatch": {
                "tripEndDate": {"operation": "set", "value": "2030-08-08"},
            }}),
        ):
            with self.subTest(text=text):
                self.context = ready_context(TravelContextStage.CONFIRMED)
                before = self.context.model_dump(exclude={"revision"})
                body = await self.turn(text, action=action, **fields)
                self.runner.assert_not_awaited()
                self.assertTrue(body["context"]["isConfirmed"])
                self.assertEqual(self.context.model_dump(exclude={"revision"}), before)

    async def test_repeated_detail_keeps_a19_confirmation_state_without_dispatch(self):
        self.context = ready_context(TravelContextStage.AWAITING_CONFIRMATION)
        before = self.context.model_dump(exclude={"revision"})
        body = await self.turn("Keep the end date August 8", action="confirmSummary", contextPatch={
            "tripEndDate": {"operation": "set", "value": "2030-08-08"},
        })
        self.assert_gate_closed(body)
        self.assertEqual(self.context.model_dump(exclude={"revision"}), before)

    async def test_incomplete_itinerary_requests_and_acceptances_do_not_dispatch(self):
        self.context = ready_context().model_copy(update={"daily_end_time": None})
        for text, action in (("Make my itinerary", "requestItinerary"), ("yes", "confirmSummary")):
            body = await self.turn(text, action=action)
            self.assert_gate_closed(body)
            self.assertEqual(body["nextAction"], "askQuestion")

    async def test_natural_language_acceptance_variants_preserve_existing_behavior(self):
        for text in (
            "yes", "yes please", "looks good", "confirmed", "go ahead", "okay thx",
            "I accept the summary. Please proceed.", "Everything in the summary is correct.",
            "Looks good to me, please proceed.",
            "No changes", "No changes, go ahead", "No further changes, everything is correct",
        ):
            with self.subTest(text=text):
                self.context = ready_context(TravelContextStage.AWAITING_CONFIRMATION)
                before_calls = self.runner.await_count
                body = await self.turn(text, action="confirmSummary")
                self.assertEqual(self.runner.await_count, before_calls + 1)
                self.assertTrue(body["context"]["isConfirmed"])


if __name__ == "__main__":
    unittest.main()
