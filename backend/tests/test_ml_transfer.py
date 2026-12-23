"""Transfer checks only. No app users, provider responses or training data are read."""

from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from app.ml.attractions import load_ranker
from app.conversation_models import TravelContext
from app.traveller_preferences import activated, aggregate_events, usual_preferences


class TransferTests(TestCase):
    def test_v2_is_strictly_directional_or_abstains(self):
        model = load_ranker(enabled=True)
        for category in model.categories:
            with self.subTest(category=category):
                self.assertEqual(model.preference_delta(category, None), 0)
                self.assertGreater(model.preference_delta(category, "like"), 0)
                self.assertLess(model.preference_delta(category, "avoid"), 0)
                for invalid in (True, 2, "rejected", [], {}):
                    self.assertIsNone(model.preference_delta(category, invalid))
        self.assertIsNone(model.preference_delta("Hotel", "like"))
        reversed_model = replace(model, weights=tuple(-w for w in model.weights))
        self.assertIsNone(reversed_model.preference_delta("Museums", "avoid"))
        self.assertIsNone(reversed_model.preference_delta("Museums", "like"))

    def test_v2_history_replay_contradiction_and_precedence(self):
        model = load_ranker(enabled=True)
        context = TravelContext(requestGroups=[
            {"id": "all", "kind": "attraction", "query": "attractions"},
            {"id": "specific", "kind": "attraction", "query": "beaches", "preferences": ["Beaches"]},
        ])
        general, explicit = context.request_groups

        def delta(profile, group=general):
            return model.preference_delta("Museums", usual_preferences(profile, context, group).get("museums"))

        def order(profile, original):
            preferences = usual_preferences(profile, context, general)
            return sorted(original, key=lambda category: model.preference_delta(
                category, preferences.get(category.lower())
            ), reverse=True)

        for choice, direction in (("like", 1), ("avoid", -1)):
            other = "like" if choice == "avoid" else "avoid"
            profile = {}
            initial = ["Beaches", "Museums"] if choice == "like" else ["Museums", "Beaches"]
            self.assertEqual(delta(profile), 0)
            self.assertEqual(order(profile, initial), initial)
            for identity in ("first", "second"):
                event = ("museums", choice, (identity,))
                profile["learning"] = aggregate_events(profile, [event])
                self.assertIsNone(aggregate_events(profile, [event]))
                if identity == "first":
                    self.assertEqual(delta(profile), 0)
                    self.assertEqual(order(profile, initial), initial)
            self.assertGreater(direction * delta(profile), 0)
            self.assertEqual(order(profile, initial), initial[::-1])
            self.assertEqual(delta({**profile, "learningEnabled": False}), 0)
            manual = {**profile, "manual": {"museums": other}}
            self.assertLess(direction * delta(manual), 0)
            self.assertEqual(order(manual, initial), initial)
            self.assertEqual(delta(manual, explicit), 0)
            for identity in ("third", "fourth"):
                profile["learning"] = aggregate_events(profile, [("museums", other, (identity,))])
            self.assertEqual(delta(profile), 0)

    def test_disabled_missing_corrupt_and_unsupported_inputs_abstain(self):
        self.assertIsNone(load_ranker())
        with patch("app.ml.attractions._ARTIFACT") as path:
            path.open.return_value.__enter__.return_value.read.return_value = b"{}"
            self.assertIsNone(load_ranker(enabled=True))
            path.open.side_effect = FileNotFoundError
            self.assertIsNone(load_ranker(enabled=True))
        ranker = load_ranker(enabled=True)
        self.assertIsNone(ranker.utility("Hotel", 0, 0, 0))
        for value in (True, float("inf"), float("nan"), 1.01, -0.1, "1"):
            self.assertIsNone(ranker.utility("Museums", 1, value, 1))

    def test_two_occurrence_projection_would_incorrectly_reward_avoidance(self):
        # Stress the tempting mapping of two same-facet events to a pure category
        # history. Reject that mapping if even negative sentiment boosts the item.
        ranker = load_ranker(enabled=True)
        beach = ranker.utility("Beaches", 0, 0, 0)
        neutral = ranker.utility("Museums", 0, 0, 0)
        self.assertLess(neutral, beach)
        scores = {}
        for polarity in ("like", "avoid"):
            event = ("museums", polarity, ("first",))
            profile = {"learning": aggregate_events({}, [event])}
            self.assertEqual(activated(profile["learning"]), {})
            self.assertIsNone(aggregate_events(profile, [event]))
            self.assertIsNone(aggregate_events({**profile, "learningEnabled": False}, [event]))
            learned = aggregate_events(profile, [("museums", polarity, ("second",))])
            choice = activated(learned)["museums"]
            scores[choice] = ranker.utility("Museums", 1 if choice == "like" else -1, 1, 1)
        self.assertGreater(scores["like"], scores["avoid"])
        self.assertGreater(scores["avoid"], beach)
        self.assertEqual(activated({}), {})
