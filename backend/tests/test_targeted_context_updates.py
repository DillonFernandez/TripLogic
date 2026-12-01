"""A19: targeted corrections preserve facts and clarify unsafe updates."""

from __future__ import annotations

import json
import sys
import unittest
from contextlib import ExitStack
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI
from openai import AsyncOpenAI

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app import conversation_router, conversation_store  # noqa: E402
from app.auth import get_current_user  # noqa: E402
from app.conversation_confirmation_builder import build_confirmation_summary  # noqa: E402
from app.conversation_context_patcher import (  # noqa: E402
    ContextPatchClarificationRequired,
    apply_conversation_interpretation,
)
from app.conversation_context_requirements import refresh_missing_fields  # noqa: E402
from app.conversation_extraction_models import ConversationInterpretation  # noqa: E402
from app.conversation_models import (  # noqa: E402
    FixedTravelPlace,
    TravelContext,
    TravelContextStage,
    TravelLocation,
    TravelRequestGroup,
)
from app.conversation_store import ConversationState  # noqa: E402
from app.conversation_interpreter import (  # noqa: E402
    ConversationInterpreter,
    ConversationInterpreterTimeoutError,
    INTERPRETATION_TIMEOUT_SECONDS,
)


def location(name: str) -> TravelLocation:
    return TravelLocation(
        displayName=name, localityName=name, source="searched", verified=True,
        latitude=7.29, longitude=80.63, countryCode="LK",
        providerPlaceId=f"test-{name.lower()}",
    )


def context() -> TravelContext:
    groups = [
        TravelRequestGroup(
            id=f"restaurant-{name.lower()}", kind="restaurant", query="restaurants",
            searchLocation=location(name), requestedCount=count,
            preferences=["outdoor seating"], cuisinePreferences=["Sri Lankan"],
            dietaryRequirements=["vegetarian"], foodAvoidances=["peanuts"],
            mealIntents=["lunch"],
        )
        for name, count in (("Kandy", 3), ("Galle", 2))
    ]
    groups.insert(1, TravelRequestGroup(
        id="attraction-ella", kind="attraction", query="waterfalls",
        searchLocation=location("Ella"), requestedCount=2, preferences=["nature"],
    ))
    result = refresh_missing_fields(TravelContext(
        revision=7, startingLocation=location("Colombo"),
        tripStartDate="2030-08-08", tripEndDate="2030-08-10",
        dailyStartTime="08:00:00", dailyEndTime="18:00:00",
        travellerType="friendsGroup", travellerCount=3,
        travelPartyDescription="Three colleagues", travelModes=["driving"],
        preferences=["nature"], accessibilityNeeds=["step-free"], avoidances=["stairs"],
        requestGroups=groups, selectedPlaceIds=["saved-selection"],
        fixedPlaces=[FixedTravelPlace(
            id="test-end", name="Colombo", role="endPoint",
            location=location("Colombo"), confirmed=True,
        )], requiresCompleteItinerary=True,
    ))
    return result.model_copy(update={
        "stage": TravelContextStage.AWAITING_CONFIRMATION,
        "confirmation_summary": build_confirmation_summary(result),
    })


def interpretation(patch_data: dict, action: str = "correctInformation"):
    return ConversationInterpretation.model_validate({
        "action": action, "contextPatch": patch_data,
    })


def group_patch(targets: list[dict], groups: list[dict] | None = None) -> dict:
    return {"requestGroups": {
        "operation": "replace" if groups is not None else "remove",
        "targets": targets, "groups": groups or [],
    }}


def apply(current: TravelContext, patch_data: dict, *, text="Correct this detail", action="correctInformation"):
    return apply_conversation_interpretation(
        current_context=current, interpretation=interpretation(patch_data, action),
        traveller_message=text,
    )


class TargetedContextUpdateTests(unittest.TestCase):
    def assert_other_facts_equal(self, before, after, changed_fields):
        excluded = set(changed_fields) | {
            "stage", "is_confirmed", "confirmation_summary", "allow_overlong_route",
            "uncertainties", "missing_fields",
        }
        self.assertEqual(
            before.model_dump(exclude=excluded), after.model_dump(exclude=excluded),
        )

    def test_ordinal_only_remove_changes_exactly_one_group(self):
        for ordinal in (1, 2, 3):
            with self.subTest(ordinal=ordinal):
                before = context()
                after = apply(before, group_patch([{"ordinal": ordinal}]))
                self.assertEqual(after.request_groups, [
                    group for index, group in enumerate(before.request_groups, 1)
                    if index != ordinal
                ])
                self.assert_other_facts_equal(before, after, {"request_groups"})

    def test_ordinal_replacement_preserves_position_id_and_omitted_facts(self):
        before = context()
        after = apply(before, group_patch([{"ordinal": 1}], [{
            "kind": "restaurant", "query": "restaurants", "requestedCount": 4,
        }]))
        self.assertEqual(after.request_groups[0], before.request_groups[0].model_copy(
            update={"requested_count": 4},
        ))
        self.assertEqual(after.request_groups[1:], before.request_groups[1:])
        self.assert_other_facts_equal(before, after, {"request_groups"})
        self.assertEqual(before.request_groups[0].requested_count, 3)
        self.assertEqual(after.stage, TravelContextStage.COLLECTING)
        self.assertIsNone(after.confirmation_summary)

    def test_all_reference_constraints_must_match_the_same_global_position(self):
        before = context()
        after = apply(before, group_patch([{
            "ordinal": 3, "kind": "restaurant", "query": "restaurants",
            "searchLocationText": "Galle",
        }]))
        self.assertEqual(after.request_groups, before.request_groups[:2])
        for target in (
            {"ordinal": 2, "kind": "restaurant"},
            {"ordinal": 3, "searchLocationText": "Kandy"},
            {"ordinal": 1, "query": "waterfalls"}, {"ordinal": 20},
            {"searchLocationText": "Unknown"},
        ):
            with self.subTest(target=target), self.assertRaises(ContextPatchClarificationRequired):
                apply(before, group_patch([target]))

    def test_ambiguous_replacement_and_missing_targets_require_clarification(self):
        before = context()
        original = before.model_dump_json()
        for targets in ([{"kind": "restaurant"}], [{"query": "restaurants"}],
                        [{"ordinal": 1}, {"ordinal": 20}]):
            with self.subTest(targets=targets), self.assertRaises(ContextPatchClarificationRequired):
                apply(before, group_patch(targets, [{"kind": "restaurant", "query": "restaurants"}]))
            self.assertEqual(before.model_dump_json(), original)

    def test_category_removal_keeps_unrelated_kinds(self):
        before = context()
        after = apply(before, group_patch([{"kind": "restaurant"}]), text="No restaurants")
        self.assertEqual(after.request_groups, [before.request_groups[1]])

    def test_multiple_replacements_follow_target_order_not_sorted_indexes(self):
        before = context()
        after = apply(before, group_patch([{"ordinal": 3}, {"ordinal": 1}], [
            {"kind": "restaurant", "query": "restaurants", "requestedCount": 5},
            {"kind": "restaurant", "query": "restaurants", "requestedCount": 4},
        ]))
        self.assertEqual([g.requested_count for g in after.request_groups], [4, 2, 5])
        self.assertEqual([g.id for g in after.request_groups], [g.id for g in before.request_groups])
        self.assertEqual(after.request_groups[1], before.request_groups[1])
        for index in (0, 2):
            self.assertEqual(after.request_groups[index].preferences, before.request_groups[index].preferences)

    def test_mismatched_replacement_count_is_not_a_broad_overwrite(self):
        with self.assertRaises(ContextPatchClarificationRequired):
            apply(context(), group_patch([{"ordinal": 1}, {"ordinal": 3}], [
                {"kind": "restaurant", "query": "restaurants"},
            ]))

    def test_explicit_list_replacements_and_clears_preserve_other_fields(self):
        fields = {
            "preferences": "preferences", "cuisinePreferences": "cuisine_preferences",
            "dietaryRequirements": "dietary_requirements", "foodAvoidances": "food_avoidances",
            "mealIntents": "meal_intents",
        }
        for alias, field in fields.items():
            for value in ([], ["replacement"]):
                with self.subTest(field=field, value=value):
                    before = context()
                    after = apply(before, group_patch([{"ordinal": 1}], [{
                        "kind": "restaurant", "query": "restaurants", alias: value,
                    }]))
                    self.assertEqual(after.request_groups[0], before.request_groups[0].model_copy(
                        update={field: value},
                    ))
                    self.assertEqual(after.request_groups[1:], before.request_groups[1:])

    def test_null_lists_survive_structured_output_json_roundtrip_as_omitted(self):
        before = context()
        data = group_patch([{"ordinal": 1}], [{
            "kind": "restaurant", "query": "restaurants", "requestedCount": 4,
        }])
        extracted = interpretation(data)
        roundtrip = ConversationInterpretation.model_validate_json(extracted.model_dump_json(by_alias=True))
        self.assertIsNone(roundtrip.context_patch.request_groups.groups[0].preferences)
        after = apply_conversation_interpretation(
            current_context=before, interpretation=roundtrip, traveller_message="Make the first four",
        )
        self.assertEqual(after.request_groups[0].preferences, before.request_groups[0].preferences)

    def test_explicit_location_replacement_preserves_count_lists_and_siblings(self):
        before = context()
        after = apply(before, group_patch([{"ordinal": 1}], [{
            "kind": "restaurant", "query": "restaurants", "searchLocationText": "Ella",
        }]))
        expected = before.request_groups[0].model_dump(exclude={"search_location"})
        self.assertEqual(after.request_groups[0].model_dump(exclude={"search_location"}), expected)
        self.assertEqual(after.request_groups[0].search_location.display_name, "Ella")
        self.assertFalse(after.request_groups[0].search_location.verified)
        self.assertEqual(after.request_groups[1:], before.request_groups[1:])

    def test_repeated_location_and_count_updates_preserve_confirmation(self):
        before = context()
        for data in (
            group_patch([{"ordinal": 1}], [{"kind": "restaurant", "query": "restaurants", "searchLocationText": "Kandy"}]),
            {"startingLocation": {"operation": "replace", "source": "searched", "searchText": "Colombo"}},
            {"travellerCount": {"operation": "set", "value": 3}},
        ):
            with self.subTest(data=data):
                after = apply(before, data)
                self.assertEqual(after, before)
                self.assertEqual(apply(after, data), before)

    def test_narrow_replacements_never_trigger_scope_filtering(self):
        before = context().model_copy(update={"stage": TravelContextStage.COLLECTING})
        for action in ("correctInformation", "modifyCurrentTrip", "continueCurrentRequest"):
            with self.subTest(action=action):
                after = apply(before, group_patch([{"ordinal": 1}], [{
                    "kind": "restaurant", "query": "restaurants", "requestedCount": 4,
                }]), text="Change the first restaurants to four", action=action)
                self.assertEqual(after.request_groups[1:], before.request_groups[1:])

    def test_clear_party_corrections_outside_keyword_guard_are_applied(self):
        for data, text, expected in (
            ({"travellerCount": {"operation": "set", "value": 4}}, "Actually make that four", {"traveller_count": 4}),
            ({"travellerType": {"operation": "replace", "value": "soloTraveller"}}, "It is just me now", {"traveller_type": "soloTraveller"}),
            ({"travelPartyDescription": {"operation": "replace", "value": "My colleagues"}}, "My colleagues instead", {"travel_party_description": "My colleagues"}),
            ({"travellerCount": {"operation": "clear"}}, "Forget the earlier headcount", {"traveller_count": None}),
        ):
            with self.subTest(text=text):
                before = context()
                after = apply(before, data, text=text)
                for field, value in expected.items():
                    self.assertEqual(getattr(after, field), value)
                self.assert_other_facts_equal(before, after, expected)

    def test_unsubstantiated_party_change_requires_clarification_not_silent_discard(self):
        with self.assertRaisesRegex(ContextPatchClarificationRequired, "travel party"):
            apply(context(), {"travellerCount": {"operation": "set", "value": 4}},
                  text="More waterfalls please", action="continueCurrentRequest")

    def test_modify_action_also_accepts_a_clear_party_correction(self):
        before = context()
        after = apply(before, {
            "travellerCount": {"operation": "set", "value": 1},
            "travellerType": {"operation": "set", "value": "soloTraveller"},
            "travelPartyDescription": {"operation": "replace", "value": "Just me"},
        }, action="modifyCurrentTrip", text="It is just me now")
        self.assertEqual(after.traveller_count, 1)
        self.assertEqual(after.traveller_type.value, "soloTraveller")
        self.assertEqual(after.travel_party_description, "Just me")
        self.assert_other_facts_equal(before, after, {
            "traveller_count", "traveller_type", "travel_party_description",
        })

    def test_independent_start_end_changes_and_clears_preserve_other_facts(self):
        for alias, field, value in (
            ("tripStartDate", "trip_start_date", "2030-08-09"),
            ("tripEndDate", "trip_end_date", "2030-08-12"),
            ("tripStartDate", "trip_start_date", None),
            ("tripEndDate", "trip_end_date", None),
        ):
            with self.subTest(field=field, value=value):
                before = context()
                patch_value = {"operation": "set", "value": value} if value else {"operation": "clear"}
                boundary = "start" if field == "trip_start_date" else "end"
                text = f"Change the {boundary} date to {value}" if value else f"Clear the {boundary} date"
                after = apply(before, {alias: patch_value}, text=text)
                self.assertEqual(getattr(after, field), date.fromisoformat(value) if value else None)
                self.assert_other_facts_equal(before, after, {field})

    def test_start_date_never_invents_end_date_and_explicit_single_day_is_allowed(self):
        before = context().model_copy(update={"trip_end_date": None})
        data = {"tripStartDate": {"operation": "set", "value": "2030-08-09"}}
        after = apply(before, data, text="Start on August 9")
        self.assertIsNone(after.trip_end_date)
        self.assertIn("tripEndDate", after.missing_fields)
        data["tripEndDate"] = {"operation": "set", "value": "2030-08-09"}
        after = apply(before, data, text="Make it a single-day trip on August 9")
        self.assertEqual(after.trip_end_date, after.trip_start_date)

    def test_conflicting_date_change_requests_clarification_instead_of_defaults(self):
        before = context()
        for text, data in (
            ("Start on August 15", {"tripStartDate": {"operation": "set", "value": "2030-08-15"}}),
            ("End on August 1", {"tripEndDate": {"operation": "set", "value": "2030-08-01"}}),
        ):
            with self.subTest(data=data), self.assertRaises(ContextPatchClarificationRequired):
                apply(before, data, text=text)
        self.assertEqual(before.trip_start_date, date(2030, 8, 8))
        self.assertEqual(before.trip_end_date, date(2030, 8, 10))

    def test_ambiguous_add_count_correction_is_not_applied_to_any_sibling(self):
        before = context()
        with self.assertRaises(ContextPatchClarificationRequired):
            apply(before, {"requestGroups": {"operation": "add", "groups": [{
                "kind": "restaurant", "query": "restaurants", "requestedCount": 4,
            }]}})
        self.assertEqual([g.requested_count for g in before.request_groups], [3, 2, 2])

    def test_explicit_new_request_scope_can_change_the_number_of_groups(self):
        before = context().model_copy(update={"stage": TravelContextStage.COLLECTING})
        after = apply(before, group_patch(
            [{"kind": "restaurant"}, {"kind": "attraction"}],
            [{"kind": "attraction", "query": "temples", "searchLocationText": "Kandy"}],
        ), action="continueCurrentRequest", text="Show me temples and attractions in Kandy")
        self.assertEqual(len(after.request_groups), 1)
        self.assertEqual(after.request_groups[0].query, "temples")
        self.assert_other_facts_equal(before, after, {"request_groups"})

    def test_final_location_updates_preserve_notes_order_and_other_places(self):
        before = context()
        endpoint = before.fixed_places[0].model_copy(update={"notes": "Return here"})
        other = FixedTravelPlace(
            id="test-base", name="Existing planning location", role="dailyBase",
            location=location("Kandy"), notes="Keep this supplied fact", confirmed=True,
        )
        before = before.model_copy(update={"fixed_places": [endpoint, other]})
        data = {"finalEndingLocation": {
            "operation": "replace", "source": "searched", "searchText": "Colombo",
        }}
        self.assertEqual(apply(before, data), before)
        data["finalEndingLocation"]["searchText"] = "Galle"
        after = apply(before, data)
        self.assertEqual(after.fixed_places[0].notes, endpoint.notes)
        self.assertEqual(after.fixed_places[0].id, endpoint.id)
        self.assertEqual(after.fixed_places[1], other)
        self.assert_other_facts_equal(before, after, {"fixed_places"})

    def test_duplicate_query_and_locality_require_ordinal_for_count_corrections(self):
        before = context()
        duplicate = before.request_groups[0].model_copy(update={"id": "separate-kandy-request"})
        before = before.model_copy(update={"request_groups": [*before.request_groups, duplicate]})
        with self.assertRaises(ContextPatchClarificationRequired):
            apply(before, {"requestGroups": {"operation": "add", "groups": [{
                "kind": "restaurant", "query": "restaurants", "searchLocationText": "Kandy",
                "requestedCount": 4,
            }]}})
        after = apply(before, group_patch([{"ordinal": 4}], [{
            "kind": "restaurant", "query": "restaurants", "requestedCount": 4,
        }]))
        self.assertEqual(after.request_groups[:3], before.request_groups[:3])
        self.assertEqual(after.request_groups[3].requested_count, 4)

    def test_repeated_facts_preserve_already_confirmed_context(self):
        before = context().model_copy(update={
            "stage": TravelContextStage.CONFIRMED, "is_confirmed": True,
            "allow_overlong_route": True,
        })
        self.assertEqual(apply(before, {
            "travellerCount": {"operation": "set", "value": 3},
        }), before)

    def test_extractor_ambiguity_is_not_used_to_apply_a_speculative_correction(self):
        before = context()
        extracted = interpretation({"travellerCount": {"operation": "set", "value": 4}})
        extracted.requires_clarification = True
        extracted.proposed_next_question = "Do you mean four travellers or four restaurants?"
        with self.assertRaisesRegex(ContextPatchClarificationRequired, "four travellers"):
            apply_conversation_interpretation(
                current_context=before, interpretation=extracted, traveller_message="Make that four",
            )
        self.assertEqual(before.traveller_count, 3)


class TargetedContextApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.saved_context = json.loads(context().model_dump_json(by_alias=True))
        self.saved_messages = [{"text": "Existing itinerary", "data": {
            "itinerary": {"days": [{"title": "Existing day"}]},
            "recommendationGroups": [{"id": "existing-recommendations"}],
        }}]
        self.original_message = json.loads(json.dumps(self.saved_messages[0]))
        self.interpreter = SimpleNamespace(interpret=AsyncMock())
        self.runner = AsyncMock(return_value=[])
        self.builder = AsyncMock(return_value=("Generated itinerary", {"days": []}))
        self.location_resolver = AsyncMock(side_effect=AssertionError("Unexpected provider call"))
        self.stack = ExitStack()
        self.stack.enter_context(patch("app.conversation_trip_window.sri_lanka_now", return_value=datetime(
            2030, 8, 6, 12, tzinfo=ZoneInfo("Asia/Colombo"))))
        self.stack.enter_context(patch("app.conversation_weather.get_weather_forecast", new=AsyncMock(return_value={})))
        for name, replacement in (
            ("get_processed_response", Mock(return_value=None)),
            ("load_conversation_state", Mock(side_effect=self.load)),
            ("load_recommendation_pages", Mock(return_value=None)),
            ("validate_traveller_message", Mock(return_value={})),
            ("persist_conversation_response", Mock(side_effect=self.save)),
            ("get_conversation_interpreter", Mock(return_value=self.interpreter)),
            ("generate_conversation_recommendations", self.runner),
            ("build_conversation_itinerary", self.builder),
            ("resolve_sri_lankan_location", self.location_resolver),
        ):
            self.stack.enter_context(patch.object(conversation_router, name, replacement))
        self.addCleanup(self.stack.close)
        app = FastAPI()
        app.include_router(conversation_router.router)
        app.dependency_overrides[get_current_user] = lambda: {"uid": "a19-synthetic-user"}
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    def load(self, *, uid, request):
        current = TravelContext.model_validate(self.saved_context)
        self.assertEqual(current.revision, request.expected_context_revision)
        return ConversationState(
            uid=uid, chat_id=request.chat_id, chat_reference=Mock(),
            chat_data={"title": "Synthetic A19 trip"}, context_revision=current.revision,
            context=current, recent_messages=tuple(m["text"] for m in self.saved_messages[-6:]),
        )

    def save(self, *, state, request, response, recommendation_pages=None):
        self.saved_context = json.loads(response.context.model_dump_json(by_alias=True))
        self.saved_messages.extend(json.loads(m.model_dump_json(by_alias=True)) for m in response.assistant_messages)
        self.assertEqual(self.saved_messages[0], self.original_message)
        # Also exercise the actual store transaction's update contract with
        # synthetic snapshots, never a Firebase connection or real user data.
        chat = Mock()
        chat.get.return_value = SimpleNamespace(exists=True, to_dict=lambda: {
            "uid": state.uid, "contextRevision": state.context_revision,
        })
        message = Mock()
        message.get.return_value = SimpleNamespace(exists=True, to_dict=lambda: {
            "turnId": request.turn_id, "sequence": request.traveller_message_sequence,
            "author": "traveller", "text": request.text, "origin": "client",
        })
        receipt = Mock()
        receipt.get.return_value = SimpleNamespace(exists=False)
        chat.collection.return_value.document.side_effect = lambda identifier: (
            message if identifier == request.traveller_message_id else
            receipt if identifier == request.request_id else Mock()
        )
        transaction = Mock()
        stored_state = ConversationState(
            uid=state.uid, chat_id=state.chat_id, chat_reference=chat,
            chat_data=state.chat_data, context_revision=state.context_revision,
            context=state.context, recent_messages=state.recent_messages,
        )
        result = conversation_store._persist_response_transaction.to_wrap(
            transaction, stored_state, request, response,
        )
        self.assertEqual(result, response)
        chat_updates = next(call.args[1] for call in transaction.update.call_args_list if call.args[0] is chat)
        self.assertEqual(chat_updates["travelContext"], self.saved_context)
        self.assertNotIn("messages", chat_updates)
        transaction.delete.assert_not_called()
        return response

    async def turn(self, text, patch_data, action="correctInformation", expected_status=200):
        self.interpreter.interpret.return_value = interpretation(patch_data, action)
        revision = self.saved_context["revision"]
        response = await self.client.post("/conversation/turn", json={
            "requestId": f"request-{revision}", "operation": "sendMessage",
            "chatId": "a19-synthetic-chat", "travellerMessageId": f"traveller-{revision}",
            "turnId": f"turn-{revision}", "travellerMessageSequence": revision * 2,
            "text": text, "expectedContextRevision": revision,
            "clientCreatedAt": datetime.now(timezone.utc).isoformat(),
        })
        self.assertEqual(response.status_code, expected_status, response.text)
        body = response.json()
        if expected_status != 200:
            return body
        self.assertEqual(body["contextRevision"], revision + 1)
        self.assertEqual(body["context"], self.saved_context)
        self.assertEqual(self.saved_messages[0], self.original_message)
        return body

    async def test_literal_colleague_description_survives_correction_and_storage(self):
        before = context().model_copy(update={
            "traveller_type": None, "travel_party_description": None,
            "traveller_count": None, "requires_complete_itinerary": False,
        })
        self.saved_context = json.loads(before.model_dump_json(by_alias=True))
        for phrase, count in (("three colleagues", 3), ("four colleagues", 4)):
            response = await self.turn("We are " + phrase, {
                "travelPartyDescription": {"operation": "set", "value": phrase},
                "travellerCount": {"operation": "set", "value": count},
            })
            self.assertEqual(response["context"]["travelPartyDescription"], phrase)
            self.assertEqual(response["context"]["travellerCount"], count)
            self.assertIsNone(response["context"]["travellerType"])
            self.assertEqual(response["context"]["requestGroups"], before.model_dump(
                by_alias=True, mode="json",
            )["requestGroups"])
            self.assertIn(phrase, response["context"]["confirmationSummary"].lower())
        response = await self.turn("Start on August 9", {
            "tripStartDate": {"operation": "set", "value": "2030-08-09"},
        })
        self.assertEqual(response["context"]["travelPartyDescription"], "four colleagues")
        self.assertEqual(response["context"]["travellerCount"], 4)

    async def test_interpreter_timeout_returns_504_without_applying_or_saving_patch(self):
        before = json.dumps(self.saved_context, sort_keys=True)
        messages_before = len(self.saved_messages)
        self.interpreter.interpret.side_effect = ConversationInterpreterTimeoutError("Timed out")
        body = await self.turn("Make the first group four", {}, expected_status=504)
        self.assertIn("could not interpret", body["detail"])
        self.assertEqual(json.dumps(self.saved_context, sort_keys=True), before)
        self.assertEqual(len(self.saved_messages), messages_before)
        self.runner.assert_not_awaited()
        self.builder.assert_not_awaited()

    async def test_redundant_targeted_patch_is_not_whole_summary_confirmation(self):
        before = TravelContext.model_validate(self.saved_context)
        response = await self.turn(
            "Keep the first request group at 3 recommendations. Change nothing else.",
            group_patch([{"ordinal": 1}], [{
                "kind": "restaurant", "query": "restaurants", "requestedCount": 3,
            }]), action="confirmSummary",
        )
        self.assertEqual(response["nextAction"], "requestConfirmation")
        self.assertFalse(response["context"]["isConfirmed"])
        self.assertEqual(response["context"]["stage"], "awaitingConfirmation")
        self.assertEqual(response["context"]["confirmationSummary"], before.confirmation_summary)
        self.assertEqual(response["context"]["requestGroups"], before.model_dump(
            by_alias=True, mode="json",
        )["requestGroups"])
        self.runner.assert_not_awaited()
        self.builder.assert_not_awaited()

    async def test_multi_turn_target_clarify_correct_repeat_and_confirm(self):
        before = TravelContext.model_validate(self.saved_context)
        first = group_patch([{"ordinal": 1}], [{"kind": "restaurant", "query": "restaurants", "requestedCount": 4}])
        response = await self.turn("Make the first restaurants four", first)
        self.assertEqual(response["nextAction"], "requestConfirmation")
        self.assertIn("Number requested: 4", response["assistantMessages"][0]["text"])
        self.assertEqual(TravelContext.model_validate(self.saved_context).request_groups[1:], before.request_groups[1:])
        accepted = TravelContext.model_validate(self.saved_context)
        ambiguous = group_patch([{"kind": "restaurant"}], [{"kind": "restaurant", "query": "restaurants", "requestedCount": 5}])
        response = await self.turn("Make the restaurants five", ambiguous)
        self.assertEqual(response["nextAction"], "askQuestion")
        self.assertTrue(response["assistantMessages"][0]["data"]["requiresClarification"])
        current = TravelContext.model_validate(self.saved_context)
        self.assertEqual(current.request_groups, accepted.request_groups)
        self.assertIsNone(current.confirmation_summary)
        self.assertFalse(current.is_confirmed)
        self.assertEqual(current.stage, TravelContextStage.COLLECTING)
        second = group_patch([{"ordinal": 3, "kind": "restaurant"}], [{"kind": "restaurant", "query": "restaurants", "requestedCount": 5}])
        response = await self.turn("I mean the third group in Galle", second)
        self.assertFalse(response["context"]["uncertainties"])
        self.assertEqual([g["requestedCount"] for g in response["context"]["requestGroups"]], [4, 2, 5])
        response = await self.turn("Actually make that four colleagues", {"travellerCount": {"operation": "set", "value": 4}})
        self.assertEqual(response["context"]["travellerCount"], 4)
        response = await self.turn("Start on August 9 instead", {"tripStartDate": {"operation": "set", "value": "2030-08-09"}})
        self.assertEqual(response["context"]["tripEndDate"], "2030-08-10")
        summary = response["context"]["confirmationSummary"]
        response = await self.turn("Keep that same start", {"tripStartDate": {"operation": "set", "value": "2030-08-09"}})
        self.assertEqual(response["context"]["confirmationSummary"], summary)
        self.runner.assert_not_awaited()
        self.builder.assert_not_awaited()
        self.location_resolver.assert_not_awaited()
        response = await self.turn("yes", {}, action="confirmSummary")
        self.assertTrue(response["context"]["isConfirmed"])
        # The fixture has an explicit selection. IB11 routes saved selections
        # directly after acceptance without fetching replacement recommendations.
        self.runner.assert_not_awaited()
        self.builder.assert_awaited_once()
        self.assertEqual(response["assistantMessages"][0]["type"], "itinerary")
        self.assertEqual(self.saved_messages[0], self.original_message)

    async def test_unsafe_patches_ask_for_clarification_without_changing_any_facts(self):
        for data, action in (
            (group_patch([{"ordinal": 20}], [{"kind": "restaurant", "query": "restaurants"}]), "correctInformation"),
            ({"tripStartDate": {"operation": "set", "value": "2030-08-15"}}, "correctInformation"),
            ({"travellerCount": {"operation": "set", "value": 5}}, "continueCurrentRequest"),
            ({"requestGroups": {"operation": "add", "groups": [{"kind": "restaurant", "query": "restaurants", "requestedCount": 4}]}}, "correctInformation"),
        ):
            with self.subTest(data=data):
                before = TravelContext.model_validate(self.saved_context)
                response = await self.turn("Change this detail", data, action)
                self.assertEqual(response["nextAction"], "askQuestion")
                after = TravelContext.model_validate(response["context"])
                workflow_fields = {"revision", "uncertainties", "stage", "confirmation_summary", "is_confirmed"}
                self.assertEqual(before.model_dump(exclude=workflow_fields), after.model_dump(exclude=workflow_fields))
                self.assertFalse(after.is_confirmed)
                self.assertTrue(after.uncertainties)
        self.runner.assert_not_awaited()
        self.builder.assert_not_awaited()

    async def test_targeted_no_preference_does_not_fill_unrelated_empty_groups(self):
        before = context()
        before = before.model_copy(update={"request_groups": [
            group.model_copy(update={"preferences": []}) for group in before.request_groups
        ]})
        self.saved_context = json.loads(before.model_dump_json(by_alias=True))
        response = await self.turn("For the first restaurant cuisine I have no preference", group_patch(
            [{"ordinal": 1}], [{"kind": "restaurant", "query": "restaurants", "cuisinePreferences": []}],
        ))
        after = TravelContext.model_validate(response["context"])
        self.assertEqual(after.request_groups[0], before.request_groups[0].model_copy(
            update={"cuisine_preferences": []},
        ))
        self.assertEqual(after.request_groups[1:], before.request_groups[1:])

    async def test_rejected_patch_skips_location_and_preference_fallbacks(self):
        before = context()
        before = before.model_copy(update={"request_groups": [
            group.model_copy(update={"preferences": [], "search_location": group.search_location.model_copy(
                update={"verified": False},
            )}) for group in before.request_groups
        ]})
        self.saved_context = json.loads(before.model_dump_json(by_alias=True))
        response = await self.turn("Change that group, I have no preference", group_patch(
            [{"kind": "restaurant"}], [{"kind": "restaurant", "query": "restaurants"}],
        ))
        self.assertEqual(response["nextAction"], "askQuestion")
        after = TravelContext.model_validate(response["context"])
        self.assertEqual(before.request_groups, after.request_groups)
        self.location_resolver.assert_not_awaited()


class InterpretationTransportTests(unittest.IsolatedAsyncioTestCase):
    def interpreter(self, handler):
        sdk = AsyncOpenAI(
            api_key="synthetic-test-key", max_retries=0,
            timeout=INTERPRETATION_TIMEOUT_SECONDS,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        self.addAsyncCleanup(sdk.close)
        interpreter = ConversationInterpreter.__new__(ConversationInterpreter)
        interpreter._model = "synthetic-model"
        interpreter._client = sdk
        return interpreter

    async def test_sdk_read_timeout_is_classified_logged_and_not_retried(self):
        requests = []

        def handler(request):
            requests.append(request)
            raise httpx.ReadTimeout("Synthetic timeout", request=request)

        interpreter = self.interpreter(handler)
        with self.assertLogs("app.conversation_interpreter", level="WARNING") as logs:
            with self.assertRaises(ConversationInterpreterTimeoutError) as caught:
                await interpreter.interpret(
                    traveller_message="Private synthetic request",
                    current_context=context(),
                )
        self.assertEqual(len(requests), 1)
        self.assertEqual(type(caught.exception.__cause__.__cause__), httpx.ReadTimeout)
        self.assertIn("cause=ReadTimeout", logs.output[0])
        self.assertIn("timeout=45.0s", logs.output[0])
        self.assertNotIn("Private synthetic request", logs.output[0])
        self.assertNotIn("synthetic-test-key", logs.output[0])

    async def test_sdk_structured_description_is_preserved_through_patching(self):
        extracted = interpretation({
            "travelPartyDescription": {"operation": "set", "value": "three colleagues"},
            "travellerCount": {"operation": "set", "value": 3},
        }, action="startNewTrip")

        def handler(request):
            return httpx.Response(200, json={
                "id": "resp_synthetic", "object": "response", "created_at": 1,
                "status": "completed", "model": "synthetic-model",
                "output": [{
                    "id": "msg_synthetic", "type": "message", "role": "assistant",
                    "status": "completed", "content": [{
                        "type": "output_text", "annotations": [],
                        "text": extracted.model_dump_json(by_alias=True),
                    }],
                }],
            })

        parsed = await self.interpreter(handler).interpret(
            traveller_message="Plan a trip for three colleagues",
            current_context=TravelContext(),
        )
        updated = apply_conversation_interpretation(
            current_context=TravelContext(), interpretation=parsed,
            traveller_message="Plan a trip for three colleagues",
        )
        restored = TravelContext.model_validate_json(updated.model_dump_json(by_alias=True))
        self.assertEqual(restored.travel_party_description, "three colleagues")
        self.assertEqual(restored.traveller_count, 3)
        self.assertIsNone(restored.traveller_type)


if __name__ == "__main__":
    unittest.main()
