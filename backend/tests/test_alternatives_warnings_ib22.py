"""IB22 alternatives and warnings using controlled provider evidence."""

from datetime import date, time
from types import SimpleNamespace
from unittest import TestCase

from app.conversation_alternatives import REFERENCE_QUESTION, AlternativeRequest, alternative_request, offer_alternatives
from app.conversation_models import TravelContext
from app.conversation_recommendation_pages import context_key, new_state
from app.conversation_selections import apply_selections
from app.recommendation_warnings import has_conflict, suitability_warnings
from test_recommendation_pages_ib08 import group, ranked


def route(seconds, **kwargs):
    return {
        "travelMode": "walking",
        "available": True,
        "directedEstimateSource": "OpenRouteService",
        "durationSeconds": seconds,
        **kwargs,
    }


class AlternativesTests(TestCase):
    def setUp(self):
        self.context = TravelContext(travelModes=["walking"], requestGroups=[{
            **group("t", "temples"), "selectedPlaceIds": ["t-1"],
        }])
        self.pool = [ranked("t", "temples", count=8)]
        self.places = self.pool[0]["result"]["topRecommendations"] + self.pool[0]["result"]["moreRecommendations"]
        for place, seconds in zip(self.places, (1200, 300, 600, 400, 500, 700, 800, 1300), strict=True):
            place["route"] = route(seconds)
        self.places[1]["constraintEvidence"] = [{"strength": "required", "status": "unknown"}]
        self.places[3]["suitabilityWarnings"] = [{"status": "conflict", "message": "Closed"}]
        self.places[4]["route"]["directedEstimateSource"] = "unverified"
        self.state = new_state(self.context, "seed", self.pool)

    def test_comparison_returns_up_to_three_verified_faster_options(self):
        message, [page], updated = offer_alternatives(
            alternative_request("Show practical alternatives to temples 1."), self.context, self.state, self.pool,
        )
        self.assertIn("10.0 min versus 20.0 min", message)
        self.assertIn("Your choices are unchanged", message)
        self.assertEqual([p["id"] for p in page["result"]["topRecommendations"]], ["t-3", "t-6", "t-7"])
        self.assertEqual(updated["alternativeDisplays"], {"t": ["t-3", "t-6", "t-7"]})
        self.assertEqual(self.context.request_groups[0].selected_place_ids, ["t-1"])

    def test_nearby_clarifies_quiet_and_does_not_select_an_unknown_venue(self):
        message, [page], _ = offer_alternatives(
            alternative_request("Add another quiet place nearby."), self.context, self.state, self.pool,
        )
        self.assertIn("straight-line", message)
        self.assertIn("Quietness is unverified", message)
        self.assertEqual(page["result"]["count"], 1)
        self.assertNotEqual(page["result"]["topRecommendations"][0]["id"], "t-2")
        self.assertEqual(self.context.request_groups[0].selected_place_ids, ["t-1"])

    def test_nearby_reference_reply_preserves_the_requested_ambience(self):
        history = ("Traveller: Add another quiet place nearby.", "Assistant: " + REFERENCE_QUESTION)
        self.assertEqual(alternative_request("Near temples 1", history),
                         AlternativeRequest("temples 1", nearby=True, quiet=True))

    def test_nearby_alias_records_do_not_count_as_two_alternatives(self):
        self.places[2]["name"] = "The Colombo Dutch Museum"
        self.places[5]["name"] = "Dutch Museum"
        self.places[5]["latitude"] += .0004
        _, [page], _ = offer_alternatives(alternative_request("Show alternatives"), self.context, self.state, self.pool)
        names = [place["name"] for place in page["result"]["topRecommendations"]]
        self.assertIn("The Colombo Dutch Museum", names)
        self.assertNotIn("Dutch Museum", names)

    def test_no_selected_anchor_or_route_evidence_produces_clarification(self):
        ambiguous = self.context.model_copy(update={"request_groups": [self.context.request_groups[0].model_copy(
            update={"selected_place_ids": []},
        )]})
        text, cards, _ = offer_alternatives(alternative_request("Show alternatives"), ambiguous, self.state, self.pool)
        self.assertIn("Which displayed place", text)
        self.assertFalse(cards)
        self.places[0].pop("route")
        text, cards, _ = offer_alternatives(alternative_request("Show alternatives"), self.context, self.state, self.pool)
        self.assertIn("no saved options", text)
        self.assertFalse(cards)

    def test_rekeyed_route_pool_is_not_reused_for_earlier_alternative_estimates(self):
        updated = self.context.model_copy(update={"available_time_description": "25 minutes"})
        rekeyed = {**self.state, "contextKey": context_key(updated)}
        text, cards, _ = offer_alternatives(alternative_request("Show alternatives"), updated, rekeyed, self.pool)
        self.assertIn("earlier trip details", text)
        self.assertFalse(cards)

    def test_dated_access_improvement_is_explained_even_without_a_faster_route(self):
        self.places[0]["venueAccessibility"] = {"attributes": [{
            "attribute": "stepFreeEntrance", "label": "step-free entrance", "status": "unsuitable",
        }]}
        self.places[0].pop("route")
        candidate = self.places[-1]
        candidate["venueAccessibility"] = {"attributes": [{
            "attribute": "stepFreeEntrance", "label": "step-free entrance", "status": "supported",
            "sources": [{"date": "2026-12-01"}],
        }]}
        text, [page], _ = offer_alternatives(alternative_request("Show alternatives"), self.context, self.state, self.pool)
        self.assertIn("Dated venue evidence supports step-free entrance", text)
        self.assertEqual(page["result"]["topRecommendations"][0]["id"], candidate["id"])


class WarningsTests(TestCase):
    def test_material_issues_are_separate_and_say_nothing_about_opening_hours(self):
        place = {
            "route": route(600, timeFeasible=False),
            "weatherSuitability": {"status": "caution", "message": "Rain could affect the visit."},
            "hours": {"openNow": True},
            "venueAccessibility": {"attributes": [{
                "label": "step-free entrance", "status": "unsuitable", "reason": "Documented steps.",
                "sources": [{"source": "Venue operator", "date": "2026-12-01"}],
            }]},
            "constraintEvidence": [{"strength": "required", "status": "unknown", "requirement": "Accessible toilet",
                                    "evidence": "No facility evidence"}],
        }
        request = SimpleNamespace(visit_date=date(2026, 12, 17), start_time=time(9))
        warnings = suitability_warnings(place, request, ("allergen separation",))
        self.assertEqual(len(warnings), 4)
        # Weather and travel time are not warnings unless the traveller asked about them.
        self.assertFalse(any("Rain" in warn["message"] for warn in warnings))
        unasked = {"route": {"available": False}, "weatherSuitability": {"status": "unsuitable", "message": "Heavy rain."}}
        self.assertEqual(suitability_warnings(unasked, request), [])
        self.assertTrue(has_conflict(unasked))
        request.conversation_timing = (240, None, ())
        self.assertEqual([warn["message"] for warn in suitability_warnings(unasked, request)],
                         ["Travel feasibility could not be verified."])
        self.assertIn("Venue operator (2026-12-01)", [warn["evidence"] for warn in warnings])
        self.assertFalse(any("opening" in warn["message"].casefold() for warn in warnings))
        self.assertTrue(any(warn["status"] == "unknown" and "allergen separation" in warn["message"] for warn in warnings))

    def test_selection_keeps_warned_stop_and_preserves_all_evidence(self):
        context = TravelContext(requestGroups=[group("t", "temples")])
        pool = [ranked("t", "temples")]
        place = pool[0]["result"]["topRecommendations"][0]
        place["suitabilityWarnings"] = [
            {"status": "conflict", "message": "Does not fit available time.", "evidence": "Routed estimate"},
            {"status": "unknown", "message": "Parking unverified.", "evidence": "No parking evidence"},
        ]
        updated, text, selected = apply_selections("Select temples 1", context, new_state(context, "seed", pool), pool)
        self.assertIn("Routed estimate", text)
        self.assertIn("No parking evidence", text)
        self.assertEqual(updated.selected_place_ids, ["t-1"])
        self.assertEqual(selected["selectedResults"]["t"]["t-1"]["suitabilityWarnings"], place["suitabilityWarnings"])
