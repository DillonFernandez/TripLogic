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

    def test_legacy_removed_fields_do_not_block_hotel_or_lose_composition(self):
        raw = hotel_context().model_dump(by_alias=True, mode="json")
        raw.update(travellerCount=21, travelPartyDescription="twenty one colleagues",
                   missingFields=["travellerCount"],
                   uncertainties=["Hotel recommendations support up to 20 travellers. What is the correct count?"])
        reopened = TravelContext.model_validate(raw)
        self.assertEqual(reopened.travel_party_description, "colleagues")
        self.assertFalse(reopened.uncertainties)
        self.assertNotIn("travellerCount", reopened.model_dump(by_alias=True))
        self.assertNotIn("travellers", RecommendationRequest.model_fields)
        self.assertEqual(reopened.request_groups[0].query, "hotels")
    def test_saved_business_mixed_and_arbitrary_descriptions_do_not_require_categories(self):
        for phrase in ("three colleagues attending a conference", "family and colleagues", "members of the chess club"):
            with self.subTest(phrase=phrase):
                updated = party_patch(context(), f"We are five people: {phrase}",
                                      travelPartyDescription=value(phrase))
                raw = updated.model_dump(mode="json", by_alias=True)
                reopened = _read_travel_context({"travelContext": raw}, context_revision=updated.revision)
                self.assertEqual(reopened.travel_party_description, phrase.removeprefix("three "))
                self.assertIsNone(reopened.traveller_type)
                self.assertNotIn("travellerType", compute_missing_fields(
                    reopened.model_copy(update={"requires_complete_itinerary": True})
                ))

    def test_age_corrections_preserve_other_party_facts(self):
        before = party_patch(context(), "We are five people, family and colleagues, with children aged 8 and 12.",
                             travelPartyDescription=value("family and colleagues"))
        self.assertEqual(before.traveller_ages, [8, 12])
        corrected = party_patch(before, "Change age 8 to 9. There are six people.")
        self.assertEqual(corrected.traveller_ages, [9, 12])
        self.assertEqual(corrected.travel_party_description, "family and colleagues")
        self.assertEqual(corrected.request_groups, before.request_groups)
        reopened = TravelContext.model_validate_json(corrected.model_dump_json(by_alias=True))
        self.assertIn("Supplied ages: 9, 12", build_confirmation_summary(reopened))
        ambiguous = party_patch(reopened, "One child is aged 11.")
        self.assertEqual(ambiguous.traveller_ages, [9, 12])
        self.assertIn("Which traveller's age", ambiguous.uncertainties[0])
        self.assertEqual(party_patch(reopened, "The hotel is 100 years old.").traveller_ages, [9, 12])

    def test_age_correction_updates_the_same_literal_age_in_description(self):
        before = party_patch(
            context(), "We are six people, family and colleagues, with children aged 8 and 12.",
            travelPartyDescription=value("family and colleagues with children aged 8 and 12"),
        )
        corrected = party_patch(before, "Change age 8 to 9.")
        self.assertEqual(corrected.travel_party_description, "family and colleagues with children aged 9 and 12")
        self.assertEqual(corrected.traveller_ages, [9, 12])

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
                    self.assertIn("Suitability for the supplied ages is unverified", candidate["explanation"])
                self.assertNotIn("stated meeting plans", marketing["explanation"])
