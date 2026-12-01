"""IB12 authenticated GPS turns and persisted capture facts."""
from unittest import IsolatedAsyncioTestCase, TestCase

from app.conversation_gps import gps_location_target
from app.conversation_models import TravelLocation
import test_geographical_validation_ib01 as fixture


class IntentTests(TestCase):
    def test_target_resolves_start_and_finish_and_excludes_information_or_negation(self):
        for text, target in (
            ("Use my GPS", "starting_location"),
            ("Can you use my current location as the ending point?", "final_ending_location"),
            ("Start from my current GPS location.", "starting_location"),
        ):
            self.assertEqual(gps_location_target(text), (target, True))
        for text in ("How do I use GPS?", "Don't use my GPS", "Use GPS navigation", "Find hotels in Kandy"):
            self.assertEqual(gps_location_target(text), (None, False))

    def test_historical_non_gps_location_serialization_is_unchanged(self):
        data = TravelLocation(displayName="Kandy", source="searched").model_dump(by_alias=True)
        self.assertFalse(any(key.startswith("gps") for key in data))


class GpsTurnTests(IsolatedAsyncioTestCase):
    asyncSetUp = fixture.LocationConversationTests.asyncSetUp
    load = fixture.LocationConversationTests.load
    save = fixture.LocationConversationTests.save
    turn = fixture.LocationConversationTests.turn

    async def test_precise_start_is_saved_with_original_coordinates_and_capture(self):
        body = await self.turn("Use my current GPS location.", deviceLocation={
            "latitude": 7.29061234, "longitude": 80.63371234, "accuracyMetres": 4.5, "approximate": False,
        })
        saved = self.saved["startingLocation"]
        self.assertEqual(saved, body["context"]["startingLocation"])
        self.assertTrue(saved["verified"])
        self.assertEqual((saved["latitude"], saved["longitude"]), (7.29061234, 80.63371234))
        self.assertEqual(saved["gpsAccuracyMetres"], 4.5)
        self.assertFalse(saved["gpsApproximate"])
        self.assertTrue(saved["gpsCapturedAt"].endswith("Z"))
        self.interpreter.interpret.assert_not_awaited()
        self.runner.assert_not_awaited()

    async def test_approximate_finish_does_not_replace_verified_start(self):
        old_origin = self.context.starting_location
        await self.turn("Use my current location as the ending point.", deviceLocation={
            "latitude": 7.263, "longitude": 80.597, "accuracyMetres": 900, "approximate": True,
        })
        self.assertEqual(self.context.starting_location, old_origin)
        finish = self.saved["fixedPlaces"][0]["location"]
        self.assertTrue(finish["verified"])
        self.assertTrue(finish["gpsApproximate"])
        self.assertEqual(finish["displayName"], "Approximate current location")

    async def test_a_fix_with_unverified_country_never_dispatches(self):
        for lat, lon, accuracy in ((13.08, 80.27, 10), (6.9271, 79.8612, 6000)):
            await self.turn("Use GPS", deviceLocation={
                "latitude": lat, "longitude": lon, "accuracyMetres": accuracy, "approximate": True,
            })
            self.assertFalse(self.saved["startingLocation"]["verified"])
            self.assertFalse(self.context.is_ready_for_confirmation)
        self.runner.assert_not_awaited()
        self.assertFalse(any("current location" in call.args[0].casefold() for call in self.resolver.await_args_list))

    async def test_missing_or_unsolicited_fix_does_not_modify_location(self):
        before = self.context.starting_location
        result = await self.turn("Use my GPS")
        self.assertIn("needs a location from your device", result["assistantMessages"][0]["text"])
        self.assertEqual(before, self.context.starting_location)
        await self.turn("What is GPS?", deviceLocation={"latitude": 7.29, "longitude": 80.63})
        self.assertEqual(before, self.context.starting_location)
