import json
import time
import unittest
from unittest.mock import patch

from app.ml import fyp
from app.recommendation_engine import _score_candidates
from app.recommendation_models import RecommendationRequest


class ForecastTests(unittest.TestCase):
    def test_gate(self):
        claims = dict(uid="fyp-example", tripLogicFyp=fyp.VERSION, tripLogicFypUntil=int(time.time()) + 600)
        with patch.dict("os.environ", TRIP_LOGIC_DISABLE_FYP="0"):
            self.assertTrue(fyp.authorized(claims))
            for invalid in (dict(uid="ordinary"), dict(tripLogicFyp="other"),
                            dict(tripLogicFypUntil=0), dict(tripLogicFypUntil=True),
                            dict(tripLogicFypUntil=int(time.time()) + 30000)):
                self.assertFalse(fyp.authorized({**claims, **invalid}))
        with patch.dict("os.environ", TRIP_LOGIC_DISABLE_FYP="1"):
            self.assertFalse(fyp.authorized(claims))

    def test_colab_parity(self):
        reference = json.loads(fyp.MODEL.read_text())
        for row, facet in enumerate(fyp.SUPPORTED):
            result = fyp.predict(facet)
            self.assertEqual(set(result), set(fyp.SUPPORTED))
            for index, key in enumerate(fyp.SUPPORTED):
                self.assertAlmostEqual(result[key], reference["forecast"][row][index], places=12)
        with self.assertRaises(ValueError):
            fyp.predict("galleries")

    def order(self, prefs, enabled=True):
        request = RecommendationRequest.model_validate({
            "recommendationType": "attraction",
            "location": {"displayName": "Colombo", "countryCode": "LK", "latitude": 6.93,
                         "longitude": 79.84, "source": "selected"},
            "categories": [{"name": "attractions"}],
        })
        request.attach_usual_preferences(prefs, fyp_demo=enabled)
        cards = [{"id": "ov:" + label, "name": label, "categories": [{"name": category}]}
                 for label, category in (("A", "Beach"), ("B", "Art Gallery"), ("C", "Park"),
                                         ("D", "Temple"), ("E", "Museum"))]
        _score_candidates(request, cards)
        self.assertEqual([card["rank"] for card in cards], list(range(1, 6)))
        return "".join(card["name"] for card in cards)

    def test_actual_model_moves_only_neutral_peers(self):
        self.assertEqual(self.order({"museums": "like"}, False), "EABCD")
        self.assertEqual(self.order({"museums": "like"}), "ECBAD")
        self.assertEqual(self.order({"museums": "like", "parks": "avoid"}), "EABDC")
        for prefs in ({}, {"galleries": "like"}, {"museums": "avoid"},
                      {"parks": "like", "beaches": "like"}):
            self.assertEqual(self.order(prefs), self.order(prefs, False))

    def test_failure_atomicity(self):
        prefs = {"museums": "like"}
        baseline = self.order(prefs, False)
        with patch.object(fyp, "DIGEST", "0" * 64):
            self.assertEqual(self.order(prefs), baseline)
        with patch.object(fyp, "MODEL", fyp.MODEL.with_suffix(".missing")):
            self.assertEqual(self.order(prefs), baseline)

    def test_exclusions(self):
        from types import SimpleNamespace
        request = SimpleNamespace(usual_preferences={"museums": "like"}, custom_constraints=[],
                                  accessibility_needs=[])
        beach = {"id": "osm:a", "categories": [{"name": "Beach"}]}
        park = {"id": "ov:b", "categories": [{"name": "Park"}]}
        for change in ({"suitabilityWarnings": [{"status": "conflict"}]},
                       {"suitabilityWarnings": [{"status": "caution"}]},
                       {"id": "unsupported"}, {"scoreBreakdown": {"route": 5}}):
            cards = [beach, {**park, **change}]
            fyp.apply_forecast(cards, request, lambda card: 0)
            self.assertIs(cards[0], beach)
        cards = [beach, park]
        fyp.apply_forecast(cards, request, lambda card: card["id"])
        self.assertIs(cards[0], beach)
