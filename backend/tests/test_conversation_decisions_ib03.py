"""IB03 decision validation and real router/store serialization regressions."""
from __future__ import annotations

import copy
import sys
import unittest
from contextlib import ExitStack
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import main, conversation_router as router, conversation_trip_window as window
from app.auth import get_current_user
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_patcher import apply_conversation_interpretation
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_decisions import TRIP_DECISION_QUESTION, trip_decision, validate_requested_action
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_models import TravelContext, TravelLocation
from app.conversation_location_verifier import LocationResolution, LocationResolutionStatus
from app.conversation_question_builder import build_next_question
from app.conversation_store import ConversationState, _read_travel_context

NOW = datetime(2026, 11, 19, 4, 30, tzinfo=timezone.utc)


def interpretation(action="continueCurrentRequest", **kwargs):
    return ConversationInterpretation.model_validate({"action": action, **kwargs})


def scalar(value):
    return {"operation": "set", "value": value}


def context(*, complete=False):
    location = TravelLocation(displayName="Kandy", localityName="Kandy", source="searched",
        latitude=7.2906, longitude=80.6337, countryCode="LK", verified=True)
    data = {"requestGroups": [{"id": "ib03-group", "kind": "attraction", "query": "temples",
        "preferences": ["history"], "searchLocation": location.model_dump(by_alias=True)}]}
    if complete:
        data.update(requiresCompleteItinerary=True, startingLocation=location,
            tripStartDate="2026-11-20", tripEndDate="2026-11-20", dailyStartTime="08:00:00",
            dailyEndTime="12:00:00", travelPartyDescription="two colleagues",
            travellerType="friendsGroup", travelModes=["driving"], fixedPlaces=[{
                "id":"ib03-end", "name":"Kandy", "role":"endPoint", "location":location}])
    return refresh_missing_fields(TravelContext.model_validate(data))


class ProposedQuestionTests(unittest.TestCase):
    def test_model_can_choose_a_relevant_detail_out_of_canonical_order(self):
        c = context(complete=True).model_copy(update={
            "trip_end_date": None, "traveller_type": None, "travel_party_description": None,
        })
        c = refresh_missing_fields(c)
        question = "Who are you travelling with?"
        self.assertEqual(build_next_question(c, question), question)

    def test_known_or_unrelated_or_combined_questions_are_rejected(self):
        c = refresh_missing_fields(context(complete=True).model_copy(update={"trip_end_date": None}))
        for question in ("Who are you travelling with?", "What is your email?", "What date will the trip start?",
                         "What day will you finish and who is travelling with you?", "Shall I book a room?",
                         "What colour do you like?", "When will you start? What time will you finish?"):
            with self.subTest(question=question):
                self.assertNotEqual(build_next_question(c, question), question)

    def test_no_optional_question_delays_a_complete_summary(self):
        self.assertIsNone(build_next_question(context(), "What kinds of attractions do you enjoy?"))

    def test_relevant_preference_question_is_consumed(self):
        c = context(); c.request_groups[0].preferences = []
        self.assertEqual(build_next_question(c, "What kinds of attractions would you enjoy?"),
                         "What kinds of attractions would you enjoy?")

    def test_relevant_conflict_question_can_review_an_existing_fact(self):
        c = context(complete=True).model_copy(update={"uncertainties":["What time should the trip start?"]})
        self.assertEqual(build_next_question(c,"What start time should I keep?"),"What start time should I keep?")

    def test_extra_unrelated_question_cannot_be_combined_with_a_missing_fact(self):
        c = refresh_missing_fields(context(complete=True).model_copy(update={"traveller_type":None}))
        self.assertNotEqual(build_next_question(c,"Who are you travelling with and what colour do you like?"),
                            "Who are you travelling with and what colour do you like?")


class ActionValidationTests(unittest.TestCase):
    def test_every_unconnected_action_has_an_explicit_outcome(self):
        for action in ("selectRecommendation", "removeRecommendation", "replaceRecommendation", "showMore",
                       "rejectResults", "continueDespiteRouteWarning", "unknown"):
            with self.subTest(action=action):
                self.assertIsNotNone(validate_requested_action(interpretation(action), context(), None).explanation)

    def test_nested_actions_cannot_hide_in_a_supported_top_level_action(self):
        value = interpretation(recommendationActions=[{"action":"select", "selectionNumbers":[1]}])
        self.assertIsNotNone(validate_requested_action(value, context(), None).explanation)

    def test_unknown_group_reference_is_explained(self):
        value = interpretation(recommendationActions=[{"action":"showMore", "group":{"kind":"hotel"}}])
        self.assertIn("not part", validate_requested_action(value, context(), None).explanation)

    def test_invalid_selection_arguments_fail_schema_validation(self):
        for numbers in ([0], [-1], [True], [1.5]):
            with self.subTest(numbers=numbers), self.assertRaises(ValidationError):
                interpretation(recommendationActions=[{"action":"select", "selectionNumbers":numbers}])

    def test_invalid_current_location_or_search_arguments_are_explained(self):
        for action in ("useCurrentLocation", "searchLocation", "increaseAvailableTime"):
            with self.subTest(action=action):
                self.assertIsNotNone(validate_requested_action(interpretation(action), context(), None).explanation)

    def test_supported_search_and_time_operations_are_admitted(self):
        for value in (interpretation("searchLocation", contextPatch={"startingLocation":{
                "operation":"set", "source":"searched", "searchText":"Kandy"}}),
                interpretation("increaseAvailableTime", contextPatch={"dailyEndTime":scalar("13:00:00")})):
            self.assertIsNone(validate_requested_action(value, context(), None).explanation)

    def test_natural_two_choice_decisions_never_infer_reset_from_yes(self):
        for text, expected in (("Let's do another trip", "new"), ("Keep this one", "modify"),
                ("I want to tweak the current plan", "modify"), ("Start over", "new"),
                ("Something new please", "new"), ("The second option", "new"),
                ("I'll stick with this one", "modify"), ("The former", "modify"),
                ("Not a new trip", "modify"), ("yes", None), ("no", None),
                ("Modify or start a new trip", None)):
            with self.subTest(text=text):
                self.assertEqual(trip_decision(text, interpretation("startNewTrip")), expected)


class ConversationDecisionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context = context()
        self.raw = None
        self.number = 0
        self.recent = []
        self.saved_pages = None
        self.saved_cards = []
        self.messages = [{"type":"itinerary", "text":"Earlier saved itinerary"}]
        self.processed = {}
        self.interpreter = SimpleNamespace(interpret=AsyncMock())
        self.runner = AsyncMock(return_value=[])
        self.builder = AsyncMock(return_value=("Verified existing itinerary output", {"days":[]}))
        self.geocoder = AsyncMock(side_effect=AssertionError("Verified locations must remain unchanged"))
        stack = ExitStack(); self.addCleanup(stack.close)
        stack.enter_context(patch.object(window, "sri_lanka_now", return_value=NOW))
        stack.enter_context(patch("app.conversation_weather.get_weather_forecast", new=AsyncMock(return_value={})))
        for name, value in (("get_processed_response", Mock(side_effect=lambda **kw:self.processed.get(kw['request'].request_id))),
                ("load_conversation_state", Mock(side_effect=self.load)),
                ("load_recommendation_pages", Mock(side_effect=lambda state: (
                    (self.saved_pages, self.saved_cards) if self.saved_pages else None
                ))),
                ("validate_traveller_message", Mock()),
                ("persist_conversation_response", Mock(side_effect=self.save)),
                ("get_conversation_interpreter", Mock(return_value=self.interpreter)),
                ("generate_conversation_recommendations", self.runner), ("build_conversation_itinerary", self.builder),
                ("resolve_sri_lankan_location", self.geocoder)):
            stack.enter_context(patch.object(router, name, value))
        main.app.dependency_overrides[get_current_user] = lambda:{"uid":"ib03-synthetic"}
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    def load(self, *, uid, request):
        return ConversationState(uid=uid, chat_id=request.chat_id, chat_reference=Mock(), chat_data={},
            context_revision=self.context.revision, context=self.context, recent_messages=tuple(self.recent))

    def save(self, *, state, request, response, recommendation_pages=None):
        self.raw = copy.deepcopy(response.context.model_dump(mode="json", by_alias=True))
        self.context = _read_travel_context({"travelContext":self.raw}, context_revision=response.context_revision)
        self.recent.extend(["Traveller: "+request.text, "Assistant: "+response.assistant_messages[0].text])
        self.messages.extend(m.model_dump(mode="json") for m in response.assistant_messages)
        if recommendation_pages is not None:
            previous, self.saved_pages = recommendation_pages
            if previous is None:
                self.saved_cards = response.assistant_messages[0].data["recommendationGroups"]
        self.processed[request.request_id] = response
        return response

    async def turn(self, text, value=None):
        self.number += 1
        self.interpreter.interpret.return_value = value or interpretation()
        self.request = {"operation":"sendMessage", "requestId":f"ib03-r{self.number}", "chatId":"ib03-chat",
            "turnId":f"ib03-t{self.number}", "travellerMessageId":f"ib03-m{self.number}",
            "travellerMessageSequence":self.number*2, "text":text, "clientCreatedAt":NOW.isoformat(),
            "expectedContextRevision":self.context.revision}
        response = await self.client.post("/conversation/turn", json=self.request)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assert_not_dispatched(self, result):
        self.assertFalse(result["metadata"]["externalApisCalled"])
        self.runner.assert_not_awaited(); self.builder.assert_not_awaited()

    async def test_relevant_model_question_reaches_transcript(self):
        self.context = refresh_missing_fields(context(complete=True).model_copy(update={
            "trip_end_date": None, "traveller_type": None, "travel_party_description": None,
        }))
        result = await self.turn("Help me plan", interpretation(proposedNextQuestion="Who are you travelling with?"))
        self.assertEqual(result["assistantMessages"][0]["text"], "Who are you travelling with?")

    async def test_relevant_model_reply_question_is_not_replaced_by_canonical_order(self):
        self.context = refresh_missing_fields(context(complete=True).model_copy(update={
            "daily_start_time": None, "traveller_type": None, "travel_party_description": None,
        }))
        result = await self.turn("Ask me who I am travelling with first", interpretation(
            assistantReply="Who are you travelling with?"))
        self.assertEqual(result["assistantMessages"][0]["text"],"Who are you travelling with?")
        self.assertEqual(result["assistantMessages"][0]["data"]["questionSource"],"assistantReply")

    async def test_advice_is_answered_before_unrelated_collection(self):
        self.context = TravelContext()
        result = await self.turn("What are the supported transport options?", interpretation(responseIntent="askTravelQuestion",
            assistantReply="Trip Logic supports driving, walking and cycling."))
        self.assertIn("supports driving", result["assistantMessages"][0]["text"])
        self.assertNotIn("date", result["assistantMessages"][0]["text"])

    async def test_social_reply_is_not_replaced_by_a_form_question(self):
        result = await self.turn("Thank you", interpretation("unknown", responseIntent="socialChat", assistantReply="You're welcome!"))
        self.assertEqual(result["assistantMessages"][0]["text"], "You're welcome!")

    async def test_conflict_and_geographical_safety_take_priority_over_model_wording(self):
        result = await self.turn("It may start at a different time", interpretation(uncertainties=["Which start time did you mean?"],
            proposedNextQuestion="Who are you travelling with?"))
        self.assertIn("start time", result["assistantMessages"][0]["text"])
        self.assert_not_dispatched(result)

    async def test_conflict_question_is_not_replaced_by_a_different_missing_fact(self):
        self.context = refresh_missing_fields(context(complete=True).model_copy(update={"traveller_type":None}))
        result = await self.turn("The start date might be different", interpretation(
            uncertainties=["Which start date should I use?"],proposedNextQuestion="Who are you travelling with?"))
        self.assertIn("start date",result["assistantMessages"][0]["text"])
        self.assert_not_dispatched(result)

    async def test_unsupported_action_is_atomic_even_with_a_valid_patch(self):
        old = self.context.model_dump(exclude={"revision"})
        result = await self.turn("Select place 99 and change my party", interpretation("selectRecommendation",
            contextPatch={"travelPartyDescription":scalar("four colleagues")}))
        self.assertIn("could not match that", result["assistantMessages"][0]["text"])
        self.assertEqual(self.context.model_dump(exclude={"revision"}), old)
        self.assert_not_dispatched(result)

    async def test_invalid_targeted_context_reference_clarifies_without_modification(self):
        before = self.context.request_groups[0].model_dump()
        result = await self.turn("Remove the ninth group", interpretation("correctInformation", contextPatch={
            "requestGroups":{"operation":"remove","targets":[{"ordinal":9}]}}))
        self.assertEqual(self.context.request_groups[0].model_dump(), before)
        self.assertIn("clarify", result["assistantMessages"][0]["text"].lower())
        self.assert_not_dispatched(result)

    async def test_invalid_reference_after_an_itinerary_keeps_facts_and_clarifies(self):
        await self.generate_itinerary()
        before = self.context.request_groups[0].model_dump()
        result = await self.turn("Remove the ninth group", interpretation("correctInformation",contextPatch={
            "requestGroups":{"operation":"remove","targets":[{"ordinal":9}]}}))
        self.assertEqual(self.context.request_groups[0].model_dump(),before)
        self.assertFalse(result["metadata"]["externalApisCalled"])
        self.assertEqual(self.runner.await_count,1)

    async def test_modify_decision_with_model_clarification_preserves_confirmed_facts(self):
        await self.generate_itinerary()
        result = await self.turn("I want to modify this trip", interpretation("modifyCurrentTrip",
            requiresClarification=True,uncertainties=["Which details should change?"]))
        self.assertEqual(self.context.request_groups[0].id,"ib03-group")
        self.assertFalse(result["metadata"]["externalApisCalled"])

    async def test_supported_correction_is_applied_without_changing_siblings(self):
        self.context = context(complete=True)
        old = self.context.model_dump()
        result = await self.turn("Change start time to 9am", interpretation("correctInformation", contextPatch={"dailyStartTime":scalar("09:00:00")}))
        self.assertEqual(self.context.daily_start_time, "09:00:00")
        self.assertEqual(self.context.daily_end_time, old["daily_end_time"])
        self.assertEqual(self.context.request_groups[0].model_dump(), old["request_groups"][0])
        self.assert_not_dispatched(result)

    async def test_unsupported_modes_preserve_intent_and_existing_profile(self):
        for text in ("I want to travel by train", "Take a tuk tuk", "I will use the ferry"):
            with self.subTest(text=text):
                self.context = context(complete=True)
                result = await self.turn(text, interpretation(contextPatch={"travelModes":{"operation":"replace","values":["driving"]}}))
                self.assertEqual(self.context.travel_modes,["driving"])
                self.assertEqual(self.context.unresolved_travel_mode,text)
                self.assertIn("supports driving", result["assistantMessages"][0]["text"])
                self.assertFalse(self.context.is_ready_for_confirmation)
                self.assert_not_dispatched(result)

    async def test_ambiguous_supported_modes_do_not_choose_either(self):
        result = await self.turn("Walking or cycling", interpretation(contextPatch={"travelModes":{"operation":"replace","values":["walking"]}}))
        self.assertEqual(self.context.travel_modes,[])
        self.assertEqual(self.raw["unresolvedTravelMode"],"Walking or cycling")
        self.assert_not_dispatched(result)

    async def test_tentative_or_ambiguous_bike_mode_is_not_a_committed_choice(self):
        for text in ("Maybe walking", "I will use a bike"):
            with self.subTest(text=text):
                self.context = context()
                result = await self.turn(text, interpretation(contextPatch={"travelModes":{"operation":"replace","values":["cycling"]}}))
                self.assertEqual(self.context.travel_modes,[])
                self.assertEqual(self.context.unresolved_travel_mode,text)
                self.assert_not_dispatched(result)

    async def test_model_cannot_turn_mode_advice_into_a_committed_patch(self):
        self.context = context(complete=True)
        result = await self.turn("Should I use walking or cycling?",interpretation(responseIntent="requestAdvice",
            assistantReply="Walking and cycling are supported. Which would you prefer?",contextPatch={
                "travelModes":{"operation":"replace","values":["cycling"]}}))
        self.assertEqual(self.context.travel_modes,["driving"])
        self.assert_not_dispatched(result)

    async def test_model_preserves_an_unrecognized_mode_request(self):
        result = await self.turn("Use a cable car", interpretation(unresolvedTravelMode="cable car"))
        self.assertEqual(self.context.unresolved_travel_mode,"cable car")
        self.assertIn("unsupported or unclear",result["assistantMessages"][0]["text"])

    async def test_unclear_mode_correction_is_saved_atomically(self):
        self.context = context(complete=True)
        old = self.context.request_groups[0].model_dump()
        result = await self.turn("Use a bus",interpretation("correctInformation",requiresClarification=True,
            unresolvedTravelMode="bus",uncertainties=["Unsupported bus mode"],contextPatch={"travelModes":{"operation":"replace","values":["driving"]}}))
        self.assertEqual(self.context.unresolved_travel_mode,"Use a bus")
        self.assertEqual(self.context.request_groups[0].model_dump(),old)
        self.assertFalse(self.context.is_ready_for_confirmation)
        self.assert_not_dispatched(result)

    async def test_transport_capability_question_does_not_change_profile(self):
        self.context = context(complete=True)
        result = await self.turn("Can we take the train?",interpretation(responseIntent="askTravelQuestion",
            assistantReply="Train routing is unavailable. Driving, walking and cycling are supported."))
        self.assertIsNone(self.context.unresolved_travel_mode)
        self.assertEqual(self.context.travel_modes,["driving"])
        self.assertIn("Train routing",result["assistantMessages"][0]["text"])

    async def test_train_capability_question_does_not_repeat_pending_location_prompt(self):
        self.context = context(complete=True)
        self.context.starting_location = TravelLocation(displayName="London", source="searched")
        before = self.context.starting_location
        result = await self.turn("Can we take the train?",interpretation(responseIntent="askTravelQuestion"))
        self.assertIn("Train routing is unavailable", result["assistantMessages"][0]["text"])
        self.assertEqual(self.context.starting_location, before)
        self.assertEqual(self.context.travel_modes, ["driving"])
        self.interpreter.interpret.assert_awaited_once()
        self.assert_not_dispatched(result)

    async def test_mode_words_in_place_descriptions_are_not_transport_requests(self):
        result = await self.turn("I like the railway museum",interpretation())
        self.assertIsNone(self.context.unresolved_travel_mode)

    async def test_negated_unsupported_mode_allows_explicit_supported_choice(self):
        result = await self.turn("Use driving instead of a train",interpretation(contextPatch={"travelModes":{"operation":"replace","values":["driving"]}}))
        self.assertIsNone(self.context.unresolved_travel_mode)
        self.assertEqual(self.context.travel_modes,["driving"])

    async def test_hallucinated_new_trip_action_does_not_clear_current_context(self):
        old = self.context.request_groups[0].model_dump()
        result = await self.turn("Tell me more",interpretation("startNewTrip"))
        self.assertEqual(self.context.request_groups[0].model_dump(),old)
        self.assertIn("kept",result["assistantMessages"][0]["text"])
        self.assert_not_dispatched(result)

    async def test_supported_increase_action_updates_only_the_finish(self):
        self.context = context(complete=True)
        result = await self.turn("Increase the finish time to 1pm",interpretation("increaseAvailableTime",contextPatch={"dailyEndTime":scalar("13:00:00")}))
        self.assertEqual(self.context.daily_end_time,"13:00:00")
        self.assertEqual(self.context.daily_start_time,"08:00:00")
        self.assert_not_dispatched(result)

    async def test_invalid_increase_action_explains_without_changing_time(self):
        self.context = context(complete=True)
        result = await self.turn("Increase the finish time to 11am",interpretation("increaseAvailableTime",contextPatch={"dailyEndTime":scalar("11:00:00")}))
        self.assertEqual(self.context.daily_end_time,"12:00:00")
        self.assertIn("does not increase",result["assistantMessages"][0]["text"])
        self.assert_not_dispatched(result)

    async def test_unrelated_message_cannot_clear_a_pending_mode(self):
        await self.turn("Use a bus", interpretation(unresolvedTravelMode="bus"))
        result = await self.turn("two colleagues", interpretation(contextPatch={"travelModes":{"operation":"replace","values":["driving"]}}))
        self.assertEqual(self.context.unresolved_travel_mode,"Use a bus")
        self.assertEqual(self.context.travel_modes,[])
        self.assert_not_dispatched(result)

    async def test_explicit_supported_choice_resolves_saved_mode_intent(self):
        await self.turn("Use a train")
        self.context = _read_travel_context({"travelContext":copy.deepcopy(self.raw)},context_revision=self.context.revision)
        result = await self.turn("I'll drive instead",interpretation(contextPatch={"travelModes":{"operation":"replace","values":["driving"]}}))
        self.assertIsNone(self.context.unresolved_travel_mode)
        self.assertEqual(self.context.travel_modes,["driving"])
        self.assertEqual(result["nextAction"],"requestConfirmation")

    async def test_invalid_window_still_blocks_confirmation_with_valid_question(self):
        self.context = context(complete=True)
        result = await self.turn("Change end date to 10 December 2026", interpretation("correctInformation",
            contextPatch={"tripEndDate":scalar("2026-12-10")},proposedNextQuestion="Who are you travelling with?"))
        self.assertIn("trip end date",result["assistantMessages"][0]["text"])
        self.assert_not_dispatched(result)

    async def generate_itinerary(self):
        self.context = context(complete=True)
        group = self.context.request_groups[0]
        self.runner.return_value = [{
            "requestGroupId": group.id,
            "recommendationType": "attraction",
            "result": {"topRecommendations": [
                {"id": "ib03-card", "name": "Test display place", "rank": 1,
                 "latitude": 7.285, "longitude": 80.641},
            ]},
        }]
        await self.turn("Please plan the day",interpretation("requestItinerary"))
        self.runner.assert_not_awaited()
        discovery = await self.turn("yes")
        self.assertIsNone(discovery["assistantMessages"][0]["data"]["itinerary"])
        await self.turn("Select Test display place")
        return await self.turn("Build the itinerary", interpretation("requestItinerary"))

    async def test_generated_itinerary_asks_and_persists_two_choice_question(self):
        result = await self.generate_itinerary()
        self.assertEqual(result["nextAction"],"askModifyOrNewTrip")
        self.assertEqual(result["assistantMessages"][0]["text"].count(TRIP_DECISION_QUESTION),1)
        self.assertTrue(self.raw["awaitingTripDecision"])
        self.runner.assert_awaited_once();self.builder.assert_awaited_once()

    async def test_modify_preserves_context_and_historical_itinerary(self):
        await self.generate_itinerary()
        old = self.context.model_dump(exclude={"revision","awaiting_trip_decision"})
        result = await self.turn("Let's keep this trip",interpretation("modifyCurrentTrip"))
        self.assertFalse(self.context.awaiting_trip_decision)
        self.assertEqual(self.context.model_dump(exclude={"revision","awaiting_trip_decision"}),old)
        self.assertEqual(self.messages[0]["text"],"Earlier saved itinerary")
        self.assertIn("like to change",result["assistantMessages"][0]["text"])

    async def test_new_trip_resets_active_facts_in_same_saved_chat(self):
        await self.generate_itinerary()
        result = await self.turn("Let's start a fresh trip",interpretation("startNewTrip"))
        self.assertEqual(result["chatId"],"ib03-chat")
        self.assertEqual(self.context.request_groups,[])
        self.assertIsNone(self.context.trip_start_date)
        self.assertIsNone(self.context.starting_location)
        self.assertEqual(self.context.travel_modes,[])
        self.assertEqual(self.context.fixed_places,[])
        self.assertFalse(self.context.is_confirmed)
        self.assertFalse(self.context.awaiting_trip_decision)
        self.assertEqual(self.messages[0]["text"],"Earlier saved itinerary")

    async def test_new_trip_can_include_new_details_without_inheriting_old_facts(self):
        await self.generate_itinerary()
        self.geocoder.side_effect = None
        self.geocoder.return_value = LocationResolution(status=LocationResolutionStatus.VERIFIED,
            location=context().request_groups[0].search_location)
        result = await self.turn("A new trip, find hotels in Kandy",interpretation("startNewTrip",contextPatch={
            "requestGroups":{"operation":"add","groups":[{"kind":"hotel","query":"hotels","searchLocationText":"Kandy"}]}}))
        self.assertEqual(self.context.request_groups[0].kind.value,"hotel")
        self.assertIsNone(self.context.trip_start_date)
        self.assertEqual(self.context.travel_modes,[])

    async def test_vague_decision_does_not_reset_or_redispatch_even_after_reopen(self):
        await self.generate_itinerary()
        before = copy.deepcopy(self.raw)
        self.context = _read_travel_context({"travelContext":before},context_revision=self.context.revision)
        result = await self.turn("yes",interpretation("startNewTrip"))
        self.assertEqual(result["nextAction"],"askModifyOrNewTrip")
        self.assertTrue(self.context.awaiting_trip_decision)
        self.assertEqual(self.context.request_groups[0].id,"ib03-group")
        self.assertEqual(self.runner.await_count,1)

    async def test_unsupported_action_during_pending_decision_is_explicitly_rejected(self):
        await self.generate_itinerary()
        result = await self.turn("Select place 99 and change my group",interpretation("selectRecommendation"))
        self.assertIn("could not match that",result["assistantMessages"][0]["text"])
        self.assertTrue(self.context.awaiting_trip_decision)
        self.assertEqual(self.runner.await_count,1)

    async def test_concrete_correction_answers_pending_decision(self):
        await self.generate_itinerary()
        result = await self.turn("Make the start time 9am",interpretation("correctInformation",contextPatch={"dailyStartTime":scalar("09:00:00")}))
        self.assertFalse(self.context.awaiting_trip_decision)
        self.assertEqual(self.context.daily_start_time,"09:00:00")
        self.assertEqual(result["nextAction"],"requestConfirmation")
        self.assertEqual(self.runner.await_count,1)

    async def test_duplicate_request_replays_without_double_decision(self):
        await self.generate_itinerary()
        first = await self.turn("Start a new trip",interpretation("startNewTrip"))
        replay = await self.client.post("/conversation/turn",json=self.request)
        self.assertEqual(replay.json(),first)
        self.assertEqual(self.runner.await_count,1)


if __name__ == "__main__":
    unittest.main()
