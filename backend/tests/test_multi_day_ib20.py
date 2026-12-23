"""Focused IB20 schedule, provider and conversation regressions."""

from datetime import date, datetime, time, timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from app import conversation_itinerary_builder as builder, conversation_multi_day as planner
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_models import FixedTravelPlace
from app.conversation_weather import ForecastHour
from app.recommendation_models import SRI_LANKA_TIMEZONE
from test_selected_routes_ib11 import selected_fixture
from test_single_day_constraints_ib19 import hours

TODAY = date(2026, 12, 14)
CLOCK = datetime(2026, 12, 14, 6, tzinfo=SRI_LANKA_TIMEZONE)


def context_for(days):
    context, pages, _ = selected_fixture("17:00:00")
    return context.model_copy(update={"trip_start_date": TODAY, "trip_end_date": TODAY + timedelta(days=days - 1)}), pages


def matrix_for(points, *, missing=False, seconds=140):
    count = len(points)
    return {
        "durationsSeconds": [[0 if i == j else None if missing else seconds + 7 * i + j
                              for j in range(count)] for i in range(count)],
        "distancesMeters": [[0 if i == j else 900 + 20 * i + j
                            for j in range(count)] for i in range(count)],
    }


class MultiDayScheduleTests(IsolatedAsyncioTestCase):
    async def schedule(self, context, pages, *, missing=False, seconds=140, forecasts=None):
        async def matrix(*, locations, travel_mode):
            self.assertEqual(travel_mode, context.travel_modes[0])
            return matrix_for(locations, missing=missing, seconds=seconds)

        with patch("app.conversation_trip_window.sri_lanka_now", return_value=CLOCK), \
                patch.object(planner, "load_confirmed_forecasts", AsyncMock(return_value=forecasts or {})) as weather, \
                patch.object(planner, "get_route_matrix", AsyncMock(side_effect=matrix)) as provider:
            result = await builder.build_conversation_itinerary(
                context=context, recommendation_groups=[], selected_results=pages["selectedResults"],
            )
        provider.assert_awaited_once()
        weather.assert_awaited_once()
        return result

    def reconcile(self, itinerary):
        keys = ("travelSeconds", "visitSeconds", "restSeconds", "reservedBufferSeconds", "openingWaitSeconds",
                "mealWaitSeconds", "accommodationSeconds", "stayWaitSeconds")
        for day in itinerary["days"]:
            start = datetime.fromisoformat(day["startTime"])
            finish = datetime.fromisoformat(day["arrivalTime"])
            self.assertLessEqual(finish, datetime.fromisoformat(day["endTime"]))
            self.assertEqual((finish - start).total_seconds(), day["totalDurationSeconds"])
            self.assertEqual(sum(day[key] for key in keys), day["totalDurationSeconds"])
            cursor = start
            for event in day["events"]:
                self.assertEqual(datetime.fromisoformat(event["startTime"]), cursor)
                cursor = datetime.fromisoformat(event["endTime"])
            self.assertEqual(cursor, finish)
        for key in (*keys, "totalDurationSeconds"):
            self.assertEqual(itinerary[key], sum(day[key] for day in itinerary["days"]))

    async def test_two_day_allocation_obeys_openings_and_uses_directed_travel(self):
        context, page = context_for(2)
        for i, place in enumerate(page["selectedResults"]["temple"].values()):
            day = TODAY + timedelta(days=i)
            place["hours"] = hours(day.isoweekday(), "11:00", "14:00")
        text, itinerary = await self.schedule(context, page)
        self.assertIn("multi-day itinerary", text)
        self.assertEqual([[stop["id"] for stop in day["stops"]] for day in itinerary["days"]],
                         [["temple-1"], ["temple-2"]])
        self.assertEqual([day["base"]["name"] for day in itinerary["days"]], ["Kandy", "Kandy"])
        self.assertEqual(itinerary["days"][-1]["endpoint"]["name"], "Peradeniya")
        self.assertGreater(itinerary["openingWaitSeconds"], 0)
        self.assertEqual(itinerary["days"][0]["travelSeconds"], 288)
        self.reconcile(itinerary)

    async def test_three_days_and_fourteen_days_reconcile_exactly(self):
        for days in (3, 14):
            with self.subTest(days=days):
                context, page = context_for(days)
                _, route = await self.schedule(context, page)
                self.assertEqual(len(route["days"]), days)
                self.assertCountEqual([stop["id"] for day in route["days"] for stop in day["stops"]],
                                      context.selected_place_ids)
                self.reconcile(route)

    async def test_timing_defaults_do_not_invent_collected_context(self):
        context, page = context_for(3)
        context = refresh_missing_fields(context.model_copy(update={
            "trip_start_date": TODAY + timedelta(days=1), "daily_start_time": None, "daily_end_time": None,
        }))
        self.assertNotIn("dailyStartTime", context.missing_fields)
        self.assertNotIn("dailyEndTime", context.missing_fields)
        _, route = await self.schedule(context, page)
        self.assertTrue(all(day["startTime"].endswith("T09:00:00") for day in route["days"]))
        self.assertIsNone(context.daily_start_time)
        self.assertIsNone(context.daily_end_time)
        self.reconcile(route)

    async def test_insufficient_duration_or_missing_leg_never_produces_partial_itinerary(self):
        context, page = context_for(2)
        with self.assertRaisesRegex(builder.ItineraryNotFeasible, "All selections are unchanged"):
            await self.schedule(context, page, missing=True)
        too_short = context.model_copy(update={"daily_start_time": "08:00:00", "daily_end_time": "08:05:00"})
        with self.assertRaisesRegex(builder.ItineraryNotFeasible, "daily limits"):
            await self.schedule(too_short, page)
        self.assertEqual(context.selected_place_ids, ["temple-1", "temple-2"])

    async def test_long_day_reserves_actual_rest_and_buffers(self):
        context, page = context_for(2)
        group = context.request_groups[0].model_copy(update={"preferences": ["180-minute visit"]})
        context = context.model_copy(update={"request_groups": [group]})
        for place in page["selectedResults"]["temple"].values():
            place["hours"] = hours(TODAY.isoweekday(), "08:00", "17:00")
        _, route = await self.schedule(context, page, seconds=700)
        self.assertGreater(route["restSeconds"], 0)
        self.assertGreater(route["reservedBufferSeconds"], 0)
        self.assertEqual(route["visitSeconds"], 21600)
        self.reconcile(route)

    @staticmethod
    def selected_group(context, pages, kind, reference, name, latitude, longitude, preferences=()):
        sample = context.request_groups[0].model_dump(mode="json", by_alias=True)
        sample.update(id=reference, kind=kind, query=kind, selectedPlaceIds=[reference], preferences=list(preferences))
        group = type(context.request_groups[0]).model_validate(sample)
        pages["selectedResults"][reference] = {reference: {
            "name": name, "latitude": latitude, "longitude": longitude,
        }}
        return context.model_copy(update={"request_groups": [*context.request_groups, group],
                                          "selected_place_ids": [*context.selected_place_ids, reference]})

    async def test_selected_hotel_and_meal_with_explicit_endpoint(self):
        context, page = context_for(3)
        context = self.selected_group(context, page, "hotel", "hotel", "Selected Kandy Hotel", 7.2913, 80.6350)
        context = self.selected_group(context, page, "restaurant", "food", "Selected Restaurant", 7.2906, 80.6370, ["lunch"])
        text, itinerary = await self.schedule(context, page)
        days = itinerary["days"]
        self.assertEqual(days[0]["base"]["name"], "Kandy")
        self.assertEqual(days[0]["endpoint"]["name"], "Selected Kandy Hotel")
        self.assertEqual(days[1]["base"], days[0]["endpoint"])
        self.assertEqual(days[1]["endpoint"], days[2]["base"])
        self.assertEqual(days[2]["endpoint"]["name"], "Peradeniya")
        [restaurant] = [stop for day in days for stop in day["stops"] if stop["id"] == "food"]
        self.assertEqual(restaurant["meal"], "lunch")
        self.assertGreaterEqual(datetime.fromisoformat(restaurant["visitStart"]).time(), time(11, 30))
        self.assertLessEqual(datetime.fromisoformat(restaurant["visitEnd"]).time(), time(15))
        self.assertIn("Lunch at Selected Restaurant", text)
        self.assertEqual(itinerary["overnightStays"][0]["source"], "selectedHotel")
        self.assertEqual(itinerary["accommodationSeconds"], 1200)
        [check_in] = [event for day in days for event in day["events"] if event.get("activity") == "check-in"]
        self.assertGreaterEqual(datetime.fromisoformat(check_in["startTime"]).time(), time(14))
        self.reconcile(itinerary)

    async def test_verified_external_hotel_then_selected_hotel_uses_exact_nights(self):
        context, page = context_for(3)
        hotel = FixedTravelPlace.model_validate({"id": "booked-base-ext", "name": "External Kandy Hotel",
            "role": "dailyBase", "location": context.starting_location, "notes": "for one night"})
        context = context.model_copy(update={"fixed_places": [hotel, *context.fixed_places], "starting_location": None})
        context = self.selected_group(context, page, "hotel", "hotel", "Second Kandy Hotel", 7.2913, 80.6350,
                                      ["stay from 15 December 2026 to 16 December 2026"])
        _, itinerary = await self.schedule(context, page)
        days = itinerary["days"]
        self.assertEqual([day["overnightBase"]["name"] for day in days[:2]],
                         ["External Kandy Hotel", "Second Kandy Hotel"])
        self.assertEqual((days[1]["base"]["name"], days[1]["endpoint"]["name"]),
                         ("External Kandy Hotel", "Second Kandy Hotel"))
        self.assertEqual(days[2]["base"]["name"], "Second Kandy Hotel")
        self.assertEqual(itinerary["accommodationSeconds"], 2400)
        self.reconcile(itinerary)

    async def test_multiple_undated_hotel_choices_ask_before_provider_dispatch(self):
        context, page = context_for(3)
        context = self.selected_group(context, page, "hotel", "first", "First Hotel", 7.2913, 80.6350)
        context = self.selected_group(context, page, "hotel", "second", "Second Hotel", 7.2916, 80.6355)
        with self.assertRaisesRegex(builder.ItineraryNotFeasible, "Which dates"):
            await self.schedule(context, page)

    async def test_more_than_five_choices_and_required_stop_are_kept(self):
        context, page = context_for(3)
        for index in range(4):
            identity = f"extra-{index}"
            context = self.selected_group(context, page, "attraction", identity, identity,
                                          7.283 + index / 1000, 80.641)
        required = context.fixed_places[0].model_copy(update={
            "role": builder.FixedTravelPlaceRole.REQUIRED_STOP,
            "id": "fixed-garden", "name": "Required Garden", "notes": "30-minute visit",
        })
        context = context.model_copy(update={"fixed_places": [*context.fixed_places, required]})
        _, result = await self.schedule(context, page)
        self.assertCountEqual(
            [stop["id"] for day in result["days"] for stop in day["stops"]],
            [*context.selected_place_ids, "fixed-garden"],
        )
        self.assertTrue(all(len(day["stops"]) <= 5 for day in result["days"]))
        self.reconcile(result)

    async def test_stay_timing_is_planned_once_and_respects_explicit_appointment(self):
        context, page = context_for(3)
        hotel = FixedTravelPlace.model_validate({"id": "booked-base-timed", "name": "Timed Kandy Hotel",
            "role": "dailyBase", "location": context.starting_location,
            "notes": "check in 14 December 2026 at 4 pm and check out 16 December 2026 at 9 am"})
        context = context.model_copy(update={"fixed_places": [hotel, *context.fixed_places]})
        _, result = await self.schedule(context, page)
        events = [event for day in result["days"] for event in day["events"] if event["type"] == "accommodation"]
        self.assertEqual([(event["activity"], event["startTime"]) for event in events],
                         [("check-in", "2026-12-14T16:00:00"), ("checkout", "2026-12-16T09:00:00")])
        self.reconcile(result)

    async def test_conflicting_explicit_hotel_time_is_explained_before_routing(self):
        context, page = context_for(3)
        stay = FixedTravelPlace.model_validate({"id": "booked-base-timed", "name": "Timed Kandy Hotel",
            "role": "dailyBase", "location": context.starting_location,
            "notes": "check in 14 December 2026 at 4 pm and check out 16 December 2026 at 9 am"})
        context = context.model_copy(update={"fixed_places": [stay, *context.fixed_places], "daily_end_time": "14:00:00"})
        with patch("app.conversation_trip_window.sri_lanka_now", return_value=CLOCK), \
                patch.object(planner, "get_route_matrix", AsyncMock()) as matrix:
            with self.assertRaisesRegex(builder.ItineraryNotFeasible, r"check-in time you supplied for Timed Kandy Hotel.*16:00.*14:00"):
                await builder.build_conversation_itinerary(
                    context=context, recommendation_groups=[], selected_results=page["selectedResults"],
                )
        matrix.assert_not_awaited()
        self.assertTrue(context.selected_place_ids)

    async def test_weather_reallocates_same_visits_and_reports_partial_data(self):
        context, page = context_for(3)
        _, baseline = await self.schedule(context, page)
        visited_dates = {stop["id"]: day["date"] for day in baseline["days"] for stop in day["stops"]}
        forecast = {}
        for identity, place in page["selectedResults"]["temple"].items():
            forecast[place["latitude"], place["longitude"]] = {
                datetime.combine(TODAY + timedelta(days=i), time(hour)):
                    ForecastHour("high" if (TODAY + timedelta(days=i)).isoformat() == visited_dates[identity] else "low")
                for i in range(3) for hour in range(24)
            }
        text, shifted = await self.schedule(context, page, forecasts=forecast)
        self.assertTrue(shifted["weatherReordered"])
        self.assertIn("lower forecast risk", text)
        self.assertEqual({stop["id"] for day in shifted["days"] for stop in day["stops"]}, set(visited_dates))
        self.assertTrue(all(stop["visitWeather"] == {"status": "low", "complete": True, "timezone": "Asia/Colombo"}
                            for day in shifted["days"] for stop in day["stops"]))
        self.reconcile(shifted)
        text, partial = await self.schedule(context, page, forecasts={})
        self.assertFalse(partial["weatherReordered"])
        self.assertIn("missing or incomplete", text)
