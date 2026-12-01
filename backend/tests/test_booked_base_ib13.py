"""IB13 venue identity, booked stay, and planning integration."""
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from app import conversation_router as router
from app.conversation_booked_base import literal_planning_details, requests_hotel_discovery
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_itinerary_builder import _route_anchor, _route_endpoint
from app.conversation_location_verifier import LocationResolutionStatus, resolve_venue_results
from app.conversation_recommendation_adapter import _resolve_route_origin, build_recommendation_tasks
from app.conversation_models import TravelContext
import test_geographical_validation_ib01 as fixture
import test_itinerary_timing_ib10 as timing


def venue(identifier="property-1", name="The Grand Kandyan Hotel", lat=7.30277, kind="Hotel"):
    return {"id": identifier, "name": name, "latitude": lat, "longitude": 80.63695,
            "categories": [{"name": kind}], "location": {"locality": "Kandy", "country": "Sri Lanka"}}


class VenueTests(TestCase):
    def test_hotel_identity_requires_provider_category_and_country(self):
        for candidate in (venue(kind="City"), venue(lat=3), venue(name="Kandy")):
            self.assertEqual(resolve_venue_results("Grand Kandyan Hotel", [candidate], hotel=True).status,
                             LocationResolutionStatus.NOT_FOUND)
        result = resolve_venue_results("Grand Kandyan Hotel", [venue(), venue()], hotel=True)
        self.assertTrue(result.is_verified)
        self.assertEqual(result.location.provider_place_id, "property-1")

    def test_distinct_matches_stay_ambiguous_and_have_unique_labels(self):
        result = resolve_venue_results("Grand Kandyan Hotel", [venue(), venue("p2", lat=7.31)], hotel=True)
        self.assertEqual(result.status, LocationResolutionStatus.AMBIGUOUS)
        self.assertEqual(len(set(result.candidates)), 2)

    def test_provider_bilingual_landmark_preserves_identity(self):
        result = resolve_venue_results("Temple of the Sacred Tooth Relic", [venue(
            name="Temple of the Sacred Tooth Relic (ශ්‍රී දළදා මාළිගාව)", kind="Buddhist Temple")])
        self.assertTrue(result.is_verified)
        self.assertEqual(result.location.country_code, "LK")

    def test_prospective_and_negated_bookings_create_no_base(self):
        for text in ("Can you book a hotel?", "I have not already booked a hotel", "If I already booked a hotel"):
            self.assertEqual(literal_planning_details(text, has_booked_base=False), {})

    def test_locality_and_stay_dates_are_separate_from_venue_identity(self):
        self.assertEqual(literal_planning_details(
            "I already booked Grand Kandyan Hotel in Kandy from December 1 to December 3.",
            has_booked_base=False,
        ), {"bookedHotelName": "Grand Kandyan Hotel, Kandy", "bookedHotelStay": "from December 1 to December 3"})
        self.assertEqual(literal_planning_details(
            "I am travelling with two friends and I already booked Grand Kandyan Hotel.",
            has_booked_base=False,
        ), {})

    def test_correction_stops_at_next_clause_and_keeps_explicit_stay(self):
        self.assertEqual(literal_planning_details(
            "The booked hotel is Grand Kandyan Hotel in Kandy. I already booked it for two nights.",
            has_booked_base=True,
        ), {"bookedHotelName": "Grand Kandyan Hotel, Kandy", "bookedHotelStay": "for two nights"})

    def test_booked_hotel_reference_is_distinct_from_explicit_hotel_discovery(self):
        self.assertFalse(requests_hotel_discovery("Recommend two temples near the booked hotel."))
        self.assertTrue(requests_hotel_discovery("Recommend a family hotel near the booked hotel."))


class PlanningTests(IsolatedAsyncioTestCase):
    asyncSetUp = fixture.LocationConversationTests.asyncSetUp
    load = fixture.LocationConversationTests.load
    save = fixture.LocationConversationTests.save
    turn = fixture.LocationConversationTests.turn

    async def test_near_booked_hotel_request_preserves_saved_base_and_skips_invented_hotel_search(self):
        self.context = TravelContext()
        hotel = resolve_venue_results("Grand Kandyan Hotel", [venue()], hotel=True)
        with patch.object(router, "resolve_sri_lankan_venue", AsyncMock(return_value=hotel)) as resolver:
            await self.turn("I already booked the Grand Kandyan Hotel for two nights.")
            original = self.context.verified_booked_base
            self.interpreter.interpret.return_value = ConversationInterpretation.model_validate({
                "action": "startNewTrip", "contextPatch": {
                    "requestGroups": {"operation": "add", "groups": [
                        {"kind": "attraction", "query": "temples", "requestedCount": 2,
                         "searchLocationText": "the booked hotel"},
                        {"kind": "hotel", "query": "hotels"},
                    ]},
                },
            })
            await self.turn("Recommend two temples near the booked hotel. We are two colleagues travelling by car.")
        resolver.assert_awaited_once()
        self.assertEqual(self.context.verified_booked_base, original)
        self.assertEqual(self.context.verified_booked_base.notes, "for two nights")
        self.assertEqual(self.context.verified_booked_base.location.provider_place_id, "property-1")
        self.assertEqual([(group.query, group.requested_count) for group in self.context.request_groups], [("temples", 2)])
        self.assertEqual(_resolve_route_origin(self.context), original.location)
        self.runner.assert_not_awaited()

    async def test_original_example_correction_summary_and_saved_ranking_origin(self):
        self.context = TravelContext()
        resolver = AsyncMock(return_value=resolve_venue_results("Grand Kandyan Hotel", [venue()], hotel=True))
        with patch.object(router, "resolve_sri_lankan_venue", resolver):
            response = await self.turn("I already booked the Grand Kandyan Hotel for two nights.")
            self.assertIn("plan around", response["assistantMessages"][0]["text"])
            self.assertEqual(self.context.verified_booked_base.notes, "for two nights")
            self.assertFalse(self.context.request_groups)
            ready = refresh_missing_fields(self.context.model_copy(update={"request_groups": [timing.context().request_groups[0]]}))
            self.assertIn("for two nights", build_confirmation_summary(ready))
            request = build_recommendation_tasks(ready.model_copy(update={"is_confirmed": True}))[0].request
            self.assertEqual(request.route_origin.latitude, 7.30277)
            await self.turn("Actually, three nights.")
        resolver.assert_awaited_once()
        self.assertEqual(self.context.verified_booked_base.notes, "three nights")
        self.assertIsNone(self.context.trip_start_date)
        self.assertEqual(_resolve_route_origin(self.context).provider_place_id, "property-1")
        self.runner.assert_not_awaited()

    async def test_landmark_preserves_booked_base_and_explicit_endpoint(self):
        self.context = timing.context(confirmed=False)
        end = self.context.fixed_places[0]
        hotel = resolve_venue_results("Grand Kandyan Hotel", [venue()], hotel=True)
        landmark = resolve_venue_results("Kandy Railway Station", [venue("station", "Kandy Railway Station", 7.29, "Rail Station")])
        with patch.object(router, "resolve_sri_lankan_venue", AsyncMock(side_effect=[hotel, landmark])):
            await self.turn("I already booked the Grand Kandyan Hotel for two nights.")
            await self.turn("Start at Kandy Railway Station.")
        self.assertEqual(self.context.fixed_places[0], end)
        self.assertEqual(self.context.verified_booked_base.notes, "for two nights")
        self.assertEqual(_resolve_route_origin(self.context).provider_place_id, "station")
        origin = _route_anchor(self.context)
        self.assertEqual(_route_endpoint(self.context, origin)[0], "Peradeniya")
        base_only = self.context.model_copy(update={"starting_location": None, "fixed_places": [self.context.verified_booked_base]})
        self.assertEqual(_route_anchor(base_only), _route_endpoint(base_only, _route_anchor(base_only)))

    async def test_ambiguous_hotel_requires_choice_and_keeps_stay(self):
        self.context = TravelContext()
        matches = resolve_venue_results("Grand Kandyan Hotel", [venue(), venue("p2", lat=7.31)], hotel=True)
        with patch.object(router, "resolve_sri_lankan_venue", AsyncMock(return_value=matches)):
            response = await self.turn("I already booked the Grand Kandyan Hotel for two nights.")
            self.assertIn("Which already booked hotel", response["assistantMessages"][0]["text"])
            self.assertIsNone(self.context.verified_booked_base)
            await self.turn("The second one")
        self.assertEqual(self.context.verified_booked_base.location.provider_place_id, "p2")
        self.assertEqual(self.context.verified_booked_base.notes, "for two nights")
        self.runner.assert_not_awaited()

    async def test_city_match_cannot_replace_unavailable_hotel(self):
        self.context = TravelContext()
        not_found = resolve_venue_results("Kandy", [venue(name="Kandy", kind="City")], hotel=True)
        with patch.object(router, "resolve_sri_lankan_venue", AsyncMock(return_value=not_found)):
            response = await self.turn("I already booked Kandy for two nights.")
        self.assertIn("exact name and city", response["assistantMessages"][0]["text"])
        self.assertIsNone(self.context.verified_booked_base)
        self.assertFalse(self.context.is_ready_for_confirmation)
        self.runner.assert_not_awaited()
