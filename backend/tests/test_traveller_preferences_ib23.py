"""IB23 deterministic preference, ranking and conversation tests."""

from unittest import TestCase

from pydantic import ValidationError

from app.conversation_models import TravelContext
from app.recommendation_engine import _score_candidates
from app.recommendation_models import RecommendationRequest
from app.traveller_preference_store import PreferenceChange, public_profile
from app.traveller_preferences import (
    activated, aggregate_events, card_facets, collect_events, explicit_card_acceptance,
    reuse_reply, usual_preferences,
)


class PreferenceTests(TestCase):
    def test_old_account_has_empty_defaults_and_reset_requires_literal_confirmation(self):
        profile = public_profile({})
        self.assertEqual(profile["manual"], {})
        self.assertEqual(profile["learned"], {})
        self.assertTrue(profile["learningEnabled"])
        for confirmation in (None, False, 1, "true"):
            with self.assertRaises(ValidationError):
                PreferenceChange(action="reset", revision="0", confirmed=confirmation)
        with self.assertRaises(ValidationError):
            PreferenceChange(action="setManual", revision="0", facet="crowds", value="avoid")
        with self.assertRaises(ValidationError):
            PreferenceChange.model_validate({
                "action": "setManual", "revision": "0", "facet": "parks", "value": "like", "uid": "someone-else",
            })

    def test_learning_requires_two_distinct_occurrences_and_never_infers_from_search(self):
        first = ("attraction", "one", "like", {"categories": [{"name": "History Museum"}]})
        second = ("attraction", "two", "like", {"categories": [{"name": "Art Museum"}]})
        unknown = ("attraction", "three", "avoid", {"name": "Museum of History", "matchedCategories": ["Museum"]})
        self.assertEqual(card_facets(unknown[-1], "attraction"), set())
        first_events = collect_events("chat", [first, first, unknown])
        learned = aggregate_events({}, first_events)
        self.assertEqual(activated(learned), {})
        self.assertIsNone(aggregate_events({"learning": learned}, first_events))
        self.assertIsNone(aggregate_events({"learning": learned, "learningEnabled": False}, collect_events("chat", [second])))
        learned = aggregate_events({"learning": learned}, collect_events("chat", [first, second]))
        self.assertEqual(activated(learned), {"museums": "like"})
        self.assertIsNone(aggregate_events({"learning": learned}, collect_events("chat", [second])))

    def test_several_cards_in_one_rejection_count_as_one_occurrence(self):
        cards = [("restaurant", f"fish-{i}", "avoid", {"categories": [{"name": "Seafood Restaurant"}]})
                 for i in range(6)]
        first = aggregate_events({}, collect_events("chat", cards[:3]))
        self.assertEqual(activated(first), {})
        second = aggregate_events({"learning": first}, collect_events("chat", cards[3:]))
        self.assertEqual(activated(second), {"seafood": "avoid"})
        self.assertIsNone(aggregate_events({"learning": second}, collect_events("chat", cards)))

    def test_ranking_with_current_manual_learned_and_default_sources(self):
        profile = {"manual": {"museums": "avoid"}, "learning": {
            "museums": {"like": [{"cards": ["m1"]}, {"cards": ["m2"]}]},
            "parks": {"like": [{"cards": ["p1"]}, {"cards": ["p2"]}]},
        }}
        context = TravelContext(requestGroups=[
            {"id": "general", "kind": "attraction", "query": "attractions"},
            {"id": "explicit", "kind": "attraction", "query": "museums", "preferences": ["Museums"]},
        ])
        general, explicit = context.request_groups
        self.assertEqual(usual_preferences(profile, context, general), {"parks": "like", "museums": "avoid"})
        self.assertEqual(usual_preferences(profile, context, explicit), {})
        self.assertEqual(usual_preferences({**profile, "learningEnabled": False}, context, general), {"museums": "avoid"})
        request = RecommendationRequest.model_validate({
            "recommendationType": "attraction",
            "location": {"displayName": "Colombo", "countryCode": "LK", "latitude": 6.93, "longitude": 79.84,
                         "source": "selected"},
            "categories": [{"name": "attractions"}],
        })
        request.attach_usual_preferences(usual_preferences(profile, context, general))
        cards = [{"id": key, "name": name, "categories": [{"name": category}]}
                 for key, name, category in (
                     ("m", "A Museum", "History Museum"), ("d", "B attraction", "Monument"), ("p", "Z Park", "Park"),
                 )]
        _score_candidates(request, cards)
        self.assertEqual([card["id"] for card in cards], ["p", "d", "m"])
        self.assertEqual(cards[-1]["usualPreferenceEvidence"]["avoidances"], ["Museums"])

    def test_reuse_consent_is_separate_from_trip_or_card_acceptance(self):
        self.assertIsNone(reuse_reply("yes", False))
        self.assertTrue(reuse_reply("yes", True))
        self.assertFalse(reuse_reply("no thanks", True))
        self.assertIsNone(reuse_reply("yes?", True))
        self.assertIsNone(explicit_card_acceptance("I accept the trip details"))
        self.assertIsNone(explicit_card_acceptance("Can I accept the first museum?"))
        self.assertEqual(explicit_card_acceptance("I accept the first museum."), "the first museum")
