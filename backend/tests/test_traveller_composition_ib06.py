"""Focused IB06 checks across the chat patch, recommendation and saved state."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_conversation_decisions_ib03 import context, interpretation
from app import conversation_router as router
from app.auth import get_current_user
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_patcher import apply_conversation_interpretation
from app.conversation_context_requirements import compute_missing_fields
from app.conversation_models import TravelContext
from app.conversation_recommendation_adapter import (
    ConversationRecommendationAdapterError,
    build_recommendation_tasks,
)
from app.conversation_store import ConversationState, _read_travel_context
from app.main import app
from app.recommendation_engine import _score_candidates
from app.recommendation_models import RecommendationRequest


def party_patch(before, message, **changes):
    return apply_conversation_interpretation(
        current_context=before, traveller_message=message,
        interpretation=interpretation("correctInformation", contextPatch=changes),
    )


def value(text):
    return {"operation": "set", "value": text}


def hotel_context():
    before = context()
    before.request_groups[0] = before.request_groups[0].model_copy(update={
        "kind": type(before.request_groups[0].kind).HOTEL, "query": "hotels", "preferences": ["pool"],
    })
    return before


class PartyCompositionTests(unittest.TestCase):
    def test_context_and_hotel_boundaries_preserve_existing_contracts(self):
        for message, count in (("1 traveller", 1), ("twenty people", 20)):
            with self.subTest(count=count):
                updated = party_patch(hotel_context(), message)
                request = build_recommendation_tasks(updated.model_copy(update={"is_confirmed": True}))[0].request
                self.assertEqual(request.travellers, count)
        general = party_patch(context(), "Fifty travellers")
        self.assertEqual(general.traveller_count, 50)
        self.assertEqual(build_recommendation_tasks(general.model_copy(update={"is_confirmed": True}))[0].request.party_context[1], 50)
        legacy = hotel_context().model_copy(update={"traveller_count": 21, "is_confirmed": True})
        with self.assertRaisesRegex(ConversationRecommendationAdapterError, "up to 20"):
            build_recommendation_tasks(legacy)
        for invalid in (0, 21, 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                RecommendationRequest(recommendationType="hotel", location={
                    "displayName": "Kandy", "source": "selected", "latitude": 7.29, "longitude": 80.63,
                }, categories=[{"name": "hotel"}], travellers=invalid)

    def test_invalid_and_conflicting_counts_suspend_confirmation_without_truncation(self):
        before = party_patch(hotel_context(), "Four people")
        for message, proposed, expected in (
            ("Zero travellers", 0, "whole number from 1 to 50"),
            ("-2 travellers", -2, "whole number from 1 to 50"),
            ("1.5 travellers", 1, "whole number from 1 to 50"),
            ("51 people", 51, "whole number from 1 to 50"),
            ("Twenty-one travellers", 20, "up to 20"),
            ("We are 4 people: two adults and three children", 4, "differs"),
            ("4 or 5 people", 4, "more than one"),
        ):
            with self.subTest(message=message):
                blocked = party_patch(before, message, travellerCount=value(proposed))
                self.assertEqual(blocked.traveller_count, 4)
                self.assertFalse(blocked.is_ready_for_confirmation)
                self.assertIn(expected, blocked.uncertainties[0])
                self.assertEqual(party_patch(blocked, "yes").uncertainties, blocked.uncertainties)
                corrected = party_patch(blocked, "Twenty")
                self.assertEqual(corrected.traveller_count, 20)
                self.assertTrue(corrected.is_ready_for_confirmation)
                self.assertEqual(corrected.request_groups, before.request_groups)

    def test_saved_business_mixed_and_arbitrary_descriptions_do_not_require_categories(self):
        for phrase in ("three colleagues attending a conference", "family and colleagues", "members of the chess club"):
            with self.subTest(phrase=phrase):
                updated = party_patch(context(), f"We are five people: {phrase}",
                                      travelPartyDescription=value(phrase))
                raw = updated.model_dump(mode="json", by_alias=True)
                reopened = _read_travel_context({"travelContext": raw}, context_revision=updated.revision)
                self.assertEqual(reopened.travel_party_description, phrase)
                self.assertEqual(reopened.traveller_count, 5)
                self.assertIsNone(reopened.traveller_type)
                self.assertNotIn("travellerType", compute_missing_fields(
                    reopened.model_copy(update={"requires_complete_itinerary": True})
                ))

    def test_age_and_count_corrections_preserve_other_party_facts(self):
        before = party_patch(context(), "We are five people, family and colleagues, with children aged 8 and 12.",
                             travelPartyDescription=value("family and colleagues"))
        self.assertEqual(before.traveller_ages, [8, 12])
        corrected = party_patch(before, "Change age 8 to 9. There are six people.")
        self.assertEqual(corrected.traveller_count, 6)
        self.assertEqual(corrected.traveller_ages, [9, 12])
        self.assertEqual(corrected.travel_party_description, "family and colleagues")
        self.assertEqual(corrected.request_groups, before.request_groups)
        reopened = TravelContext.model_validate_json(corrected.model_dump_json(by_alias=True))
        self.assertIn("Supplied ages: 9, 12", build_confirmation_summary(reopened))
        ambiguous = party_patch(reopened, "One child is aged 11.")
        self.assertEqual(ambiguous.traveller_ages, [9, 12])
        self.assertIn("Which traveller's age", ambiguous.uncertainties[0])
        self.assertEqual(party_patch(ambiguous, "11").traveller_count, 6)
        self.assertEqual(party_patch(reopened, "The hotel is 100 years old.").traveller_ages, [9, 12])
        conflict = party_patch(reopened, "1 traveller")
        self.assertIn("ages outnumber", conflict.uncertainties[0])
        self.assertEqual(conflict.traveller_count, 6)

    def test_age_correction_updates_the_same_literal_age_in_description(self):
        before = party_patch(
            context(), "We are six people, family and colleagues, with children aged 8 and 12.",
            travelPartyDescription=value("family and colleagues with children aged 8 and 12"),
        )
        corrected = party_patch(before, "Change age 8 to 9.")
        self.assertEqual(corrected.travel_party_description, "family and colleagues with children aged 9 and 12")
        self.assertEqual(corrected.traveller_ages, [9, 12])
        self.assertEqual(corrected.traveller_count, 6)

    def test_only_provider_category_supports_a_positive_meeting_signal(self):
        for description, expected in (("colleagues attending a conference", 4.0),
                                      ("family and colleagues", 0.0), ("chess club", 0.0)):
            with self.subTest(description=description):
                state = party_patch(context(), "Four people, one child aged 8.",
                                    travelPartyDescription=value(description))
                request = build_recommendation_tasks(state.model_copy(update={"is_confirmed": True}))[0].request
                labelled = {"name": "Labelled", "categories": [{"name": "Conference Center"}]}
                marketing = {"name": "Conference Center", "matchedCategories": [{"name": "Conference Center"}]}
                _score_candidates(request, [labelled, marketing])
                self.assertEqual(labelled["scoreBreakdown"]["travelPartner"], expected)
                self.assertEqual(marketing["scoreBreakdown"]["travelPartner"], 0.0)
                for candidate in (labelled, marketing):
                    self.assertIn("Capacity for 4 travellers is unverified", candidate["explanation"])
                    self.assertIn("Suitability for the supplied ages is unverified", candidate["explanation"])
                self.assertNotIn("stated meeting plans", marketing["explanation"])


class PartyConversationTests(unittest.IsolatedAsyncioTestCase):
    async def test_hotel_count_blocks_dispatch_then_correction_reopens_confirmation(self):
        current = hotel_context()
        request_number = 0
        dispatched = AsyncMock(return_value=[])
        interpreter = SimpleNamespace(interpret=AsyncMock(return_value=interpretation()))

        def load(*, uid, request):
            return ConversationState(uid, request.chat_id, Mock(), {"title": "IB06"}, current.revision, current, ())

        def save(*, state, request, response):
            nonlocal current
            current = _read_travel_context(
                {"travelContext": response.context.model_dump(mode="json", by_alias=True)},
                context_revision=response.context_revision,
            )
            return response

        async def turn(client, message):
            nonlocal request_number
            request_number += 1
            response = await client.post("/conversation/turn", json={
                "operation": "sendMessage", "chatId": "ib06-chat",
                "requestId": f"ib06-request-{request_number}",
                "turnId": f"ib06-turn-{request_number}",
                "travellerMessageId": f"ib06-message-{request_number}",
                "travellerMessageSequence": 2 * request_number,
                "clientCreatedAt": datetime.now(timezone.utc).isoformat(),
                "expectedContextRevision": current.revision, "text": message,
            })
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        with (
            patch.object(router, "get_processed_response", return_value=None),
            patch.object(router, "load_conversation_state", side_effect=load),
            patch.object(router, "validate_traveller_message"),
            patch.object(router, "get_conversation_interpreter", return_value=interpreter),
            patch.object(router, "persist_conversation_response", side_effect=save),
            patch.object(router, "generate_conversation_recommendations", dispatched),
            patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": "ib06"}}),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                invalid = await turn(client, "Twenty-one travellers")
                self.assertIn("up to 20 travellers", invalid["assistantMessages"][0]["text"])
                await turn(client, "Yes")
                interpreter.interpret.reset_mock()
                corrected = await turn(client, "Twenty")
                interpreter.interpret.assert_not_awaited()
                self.assertIn("20 travellers", corrected["assistantMessages"][0]["text"])
                self.assertIn("Pool", corrected["assistantMessages"][0]["text"])
                dispatched.assert_not_awaited()
                accepted = await turn(client, "Yes")
                self.assertTrue(accepted["metadata"]["externalApisCalled"])
                dispatched.assert_awaited_once()
                self.assertEqual(build_recommendation_tasks(current)[0].request.travellers, 20)
