import os
from unittest import TestCase
from types import SimpleNamespace
from unittest.mock import patch

from app.conversation_legacy_fields import strip_retired_card_data
from app.recommendation_engine import _score_candidates
from app.recommendation_models import RecommendationRequest
from app.traveller_preference_store import _current_profile, public_profile
from app.traveller_preferences import activated, aggregate_events, collect_events


class OpenTransferTests(TestCase):
    def rank(self, preferences):
        request = RecommendationRequest.model_validate({
            "recommendationType": "attraction",
            "location": {"displayName": "Colombo", "countryCode": "LK", "latitude": 6.93,
                         "longitude": 79.84, "source": "selected"},
            "categories": [{"name": "attractions"}],
        })
        request.attach_usual_preferences(preferences)
        cards = [{"id": "ov:" + label, "name": name, "categories": [{"name": label}]}
                 for label, name in (("Museum", "A"), ("Beach", "Z"))]
        _score_candidates(request, cards)
        self.assertEqual([c["rank"] for c in cards], [1, 2])
        return [c["name"] for c in cards]

    @patch("app.ml.open_ranking.firebase_admin.get_app", lambda: SimpleNamespace(project_id="demo-triplogic-ib15"))
    @patch.dict(os.environ, TRIP_LOGIC_ML_EXPERIMENT="signed-v2", FIREBASE_AUTH_EMULATOR_HOST="127.0.0.1:9099",
                FIRESTORE_EMULATOR_HOST="127.0.0.1:8080")
    def test_fixed_artifact_changes_equal_tier_order_and_rolls_back(self):
        likes = {"museums": "like", "beaches": "like"}
        self.assertEqual(self.rank(likes), ["Z", "A"])
        self.assertEqual(self.rank(dict.fromkeys(likes, "avoid")), ["A", "Z"])
        with patch.dict(os.environ, FIRESTORE_EMULATOR_HOST=""):
            self.assertEqual(self.rank(likes), ["A", "Z"])
        with patch("app.ml.attractions._DIGEST", "bad"):
            self.assertEqual(self.rank(likes), ["A", "Z"])

    @patch.dict(os.environ, TRIP_LOGIC_ML_EXPERIMENT="signed-v2")
    def test_qualifying_interactions_and_replay(self):
        for polarity, facet in (("like", "beaches"), ("avoid", "museums")):
            once = (facet, polarity, ("a",))
            profile = {"learning": aggregate_events({}, [once])}
            self.assertIsNone(aggregate_events(profile, [once]))
            self.assertEqual(self.rank(activated(profile["learning"])), ["A", "Z"])
            updated = aggregate_events(profile, [(facet, polarity, ("b",))])
            self.assertEqual(self.rank(activated(updated)), ["Z", "A"])

    def test_archived_cards_and_preferences(self):
        card = {"id": "a"*24, "name": "old", "categories": [{"name": "Museum"}],
                "notes": "keep", "rating": 5, "latitude": 7}
        data = strip_retired_card_data({"cards": [card], "sort": "POPULARITY", "popularityScore": 1})
        self.assertEqual(set(data), {"cards"})
        self.assertEqual(data["cards"][0]["notes"], "keep")
        self.assertNotIn("latitude", data["cards"][0])
        self.assertEqual(collect_events("a", [("attraction", "1", "like", card)]), [])
        old = {"learning": {"museums": {"like": [{}, {}]}}, "manual": {"beaches": "avoid"},
               "learningEnabled": False}
        profile = _current_profile(old)
        self.assertEqual(_current_profile(profile), profile)
        self.assertEqual(profile["archivedLearning"], old["learning"])
        self.assertEqual(public_profile(profile)["learned"], {})
        self.assertEqual(public_profile(profile)["manual"], old["manual"])
        self.assertFalse(public_profile(profile)["learningEnabled"])
