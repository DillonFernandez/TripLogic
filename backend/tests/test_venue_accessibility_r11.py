"""R11 evidence, venue matching, and recommendation ordering regression checks."""

import json
from dataclasses import replace
from datetime import date, datetime
from unittest import TestCase
from unittest.mock import patch

from app import recommendation_engine as engine, venue_accessibility as access
from app.conversation_models import TravelContext
from app.conversation_recommendation_adapter import build_recommendation_tasks

REVIEW_DATE = date(2026, 12, 10)


def candidate(name, locality, category, latitude, longitude, **fields):
    return {
        "name": name, "latitude": latitude, "longitude": longitude,
        "location": {"locality": locality, "country": "Sri Lanka"},
        "categories": [{"name": category}],
        **fields,
    }


HILTON = candidate("Hilton Colombo", "කොළඹ", "Hotel", 6.93249, 79.84473)
XPLORERS = candidate("Xplorers by the Sea", "Habaraduwa", "Restaurant", 5.99355, 80.30482)
SIGIRIYA = candidate("Sigiriya Rock (සීගිරිය)", "සීගිරිය", "Historic and Protected Site", 7.9571, 80.75735)


class VenueAccessibilityTests(TestCase):
    def test_official_sources_support_only_individual_facilities(self):
        needs = ("step-free entrance", "accessible toilet", "accessible lift")
        # The coastal pin is outside the app's verification band. Test the
        # operator's actual attribute claims with controlled location approval.
        unverified = access.assess_venue_accessibility(XPLORERS, "restaurant", needs, None, today=REVIEW_DATE)
        self.assertEqual(unverified.status, "unknown")
        with patch.object(access, "is_supported_coordinate", return_value=True):
            result = access.assess_venue_accessibility(XPLORERS, "restaurant", needs, None, today=REVIEW_DATE)
        self.assertEqual(result.status, "limited")
        self.assertEqual([a.status for a in result.attributes], ["supported", "supported", "unknown"])
        self.assertEqual(result.attributes[0].sources[0].url, "https://xplorers.lk/accessibility")
        self.assertIn("operator page checked 2026-12-10", result.explanation())

        public_entrance = access.assess_venue_accessibility(
            HILTON, "hotel", ("accessible entrance",), "walking", today=REVIEW_DATE,
        )
        self.assertEqual(public_entrance.status, "supported")
        self.assertIn("Hilton Colombo", public_entrance.explanation())

        yala = candidate("Hilton Yala Resort", "Palatupana", "Resort", 6.2560165, 81.4012132)
        lift = access.assess_venue_accessibility(
            yala, "hotel", ("accessible lift", "accessible toilet"), None, today=REVIEW_DATE,
        )
        self.assertEqual([a.status for a in lift.attributes], ["supported", "unknown"])
        self.assertIn("Hilton Yala Resort", lift.explanation())

    def test_real_limited_access_and_negative_summit_evidence_are_scoped(self):
        wheelchair = access.assess_venue_accessibility(SIGIRIYA, "attraction", (), "wheelchair", today=REVIEW_DATE)
        self.assertEqual(wheelchair.status, "limited")
        self.assertIn("steep stairs", wheelchair.explanation())
        summit = access.assess_venue_accessibility(
            SIGIRIYA, "attraction", ("step-free access to the summit", "step-free entrance"), "wheelchair",
            today=REVIEW_DATE,
        )
        self.assertEqual(summit.status, "unsuitable")
        self.assertEqual([a.status for a in summit.attributes], ["limited", "unsuitable", "unknown"])

    def test_old_osm_general_tags_and_lapsed_operator_review_cannot_verify_access(self):
        hotel = candidate("Cinnamon Grand", "Colombo", "Hotel", 6.91809, 79.84849)
        current = access.assess_venue_accessibility(hotel, "hotel", (), "wheelchair", today=REVIEW_DATE)
        self.assertEqual(current.status, "unknown")
        self.assertIn("OpenStreetMap contributors", current.explanation())
        self.assertIn("2022-11-29", current.explanation())
        future = access.assess_venue_accessibility(
            HILTON, "hotel", ("accessible entrance",), "walking", today=date(2027, 12, 11),
        )
        self.assertEqual(future.status, "unknown")
        self.assertIn("lack current evidence", future.explanation())

    def test_similar_names_wrong_geography_and_wrong_category_do_not_inherit_evidence(self):
        for place in (
            {**HILTON, "name": "Hilton Colombo Residences"},
            {**HILTON, "location": {"locality": "Kandy", "country": "Sri Lanka"}},
            {**HILTON, "categories": [{"name": "Gym"}]},
            {**HILTON, "latitude": 6.95},
            {**HILTON, "longitude": None},
            {**HILTON, "location": {"locality": "Colombo", "country": "India"}},
        ):
            with self.subTest(place=place):
                result = access.assess_venue_accessibility(
                    place, "hotel", ("accessible entrance",), "walking", today=REVIEW_DATE,
                )
                self.assertEqual(result.status, "unknown")
                self.assertEqual(result.attributes[0].sources, ())

    def test_ambiguous_identity_and_conflicting_current_claims_fail_closed(self):
        record = next(v for v in access.venue_catalog() if v.key == "hilton-colombo" and v.evidence[0].attribute == "accessibleEntrance")
        contradictory = replace(record, evidence=(replace(record.evidence[0], status="unsuitable"),))
        for pair, reason in (
            ((record, replace(contradictory, key="different-venue")), "identity is ambiguous"),
            ((record, contradictory), "Current sources disagree"),
        ):
            with self.subTest(reason=reason), patch.object(access, "venue_catalog", return_value=pair):
                result = access.assess_venue_accessibility(
                    HILTON, "hotel", ("accessible entrance",), "walking", today=REVIEW_DATE,
                )
                self.assertEqual(result.status, "unknown")
                self.assertIn(reason, result.explanation())

    def test_arbitrary_accessibility_requirements_are_preserved_without_generic_substitution(self):
        value = "accessible entrance from the underground car park"
        result = access.assess_venue_accessibility(
            HILTON, "hotel", (value,), "walking", today=REVIEW_DATE,
        )
        self.assertEqual(result.attributes[0].label, value)
        self.assertEqual(result.status, "unknown")

    def test_saved_context_adapter_and_ranking_use_current_evidence_without_changing_mode(self):
        context = TravelContext.model_validate_json(json.dumps({
            "stage": "confirmed", "isConfirmed": True, "revision": 6,
            "startingLocation": {
                "displayName": "Colombo", "localityName": "Colombo", "source": "searched",
                "verified": True, "countryCode": "LK", "latitude": 6.93548, "longitude": 79.84868,
            },
            "tripStartDate": "2026-12-11", "tripEndDate": "2026-12-12",
            "dailyStartTime": "09:00:00", "dailyEndTime": "17:00:00",
            "travelModes": ["wheelchair"], "accessibilityNeeds": ["accessible entrance"],
            "requestGroups": [{"id": "hotels", "kind": "hotel", "query": "hotels", "requestedCount": 3}],
        }))
        from app.recommendation_models import SRI_LANKA_TIMEZONE
        today = datetime(2026, 12, 10, tzinfo=SRI_LANKA_TIMEZONE)
        with patch("app.conversation_trip_window.sri_lanka_now", return_value=today), \
                patch("app.recommendation_models.datetime", wraps=datetime) as clock:
            clock.now.return_value = today
            request = build_recommendation_tasks(context)[0].request
        unknown = {**HILTON, "name": "Another hotel", "bestSearchPosition": 0, "id": "other"}
        supported = {
            **HILTON, "id": "hilton", "bestSearchPosition": 6,
            "route": {"available": True, "travelMode": "wheelchair", "durationSeconds": 600},
        }
        places = [unknown, supported]
        with patch.object(engine, "datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 12, 10)
            engine._score_candidates(request, places)
        self.assertEqual(request.travel_mode, "wheelchair")
        self.assertEqual(request.accessibility_needs, ("accessible entrance",))
        self.assertEqual([v["id"] for v in places], ["hilton", "other"])
        self.assertIn("wheelchair profile", supported["explanation"])
        self.assertEqual(supported["venueAccessibility"]["status"], "limited")
        self.assertEqual(unknown["venueAccessibility"]["status"], "unknown")
        self.assertEqual(json.loads(json.dumps(supported))["venueAccessibility"]["attributes"][1]["status"], "supported")

    def test_ranking_without_accessibility_needs_remains_unchanged(self):
        request = engine.RecommendationRequest.model_validate({
            "recommendationType": "hotel",
            "location": {"displayName": "Colombo", "latitude": 6.93548, "longitude": 79.84868, "source": "selected"},
            "travelMode": "walking",
            "travelPartner": "couple",
            "categories": [{"name": "hotels"}],
        })
        places = [
            {**HILTON, "bestSearchPosition": 6},
            {**HILTON, "name": "Another hotel", "bestSearchPosition": 0},
        ]
        engine._score_candidates(request, places)
        self.assertEqual(places[0]["name"], "Another hotel")
        self.assertTrue(all("venueAccessibility" not in p for p in places))
