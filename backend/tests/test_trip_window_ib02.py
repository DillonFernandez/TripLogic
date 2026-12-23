"""IB02-only timing interpretation, policy boundaries and conversation paths."""
from __future__ import annotations

import copy
import sys
import unittest
from contextlib import ExitStack
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import main, conversation_router, conversation_trip_window as window
from app.auth import get_current_user
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_confirmation_handler import confirm_travel_context
from app.conversation_context_patcher import apply_conversation_interpretation
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_models import TravelContext, TravelContextStage, TravelLocation
from app.conversation_question_builder import build_next_question
from app.conversation_recommendation_adapter import build_recommendation_tasks, ConversationRecommendationAdapterError
from app.conversation_store import ConversationState, _read_travel_context
from app.conversation_time_parser import parse_duration_minutes, parse_duration_seconds
from app.recommendation_models import RecommendationRequest, SRI_LANKA_TIMEZONE

NOW = datetime(2026, 11, 18, 4, 30, tzinfo=timezone.utc)  # 10:00 Asia/Colombo
TODAY = date(2026, 11, 18)


def scalar(value):
    return {"operation": "set", "value": value}


def location():
    return TravelLocation(displayName="Kandy", localityName="Kandy", source="searched",
                          latitude=7.2906, longitude=80.6337, countryCode="LK", verified=True)


def context(*, hotel=False, itinerary=False, dates=True, clocks=True):
    data = {
        "requestGroups": [{"id": "ib02-group", "kind": "hotel" if hotel else "attraction",
            "query": "hotels" if hotel else "temples", "preferences": ["no specific preference"],
            "searchLocation": location().model_dump(by_alias=True)}],
        "travelPartyDescription": "colleagues",
    }
    if dates:
        data.update(tripStartDate="2026-11-19", tripEndDate="2026-11-19")
    if clocks:
        data.update(dailyStartTime="08:00:00", dailyEndTime="12:00:00")
    if itinerary:
        data.update(requiresCompleteItinerary=True, startingLocation=location(), travellerType="couple",
                    travelModes=["driving"], fixedPlaces=[{"id": "ib02-end", "name": "Kandy",
                    "role": "endPoint", "location": location()}])
    return refresh_missing_fields(TravelContext.model_validate(data))


class DurationInterpretationTests(unittest.TestCase):
    def apply(self, previous, message, **fields):
        interpretation = ConversationInterpretation.model_validate({
            "action": "continueCurrentRequest", "contextPatch": {key: scalar(value) for key, value in fields.items()},
        })
        return apply_conversation_interpretation(current_context=previous, interpretation=interpretation,
                                                traveller_message=message)

    def test_clear_duration_forms(self):
        for text, expected in (("four hours",240),("two and a half hours",150),
            ("an hour and thirty minutes",90),("ninety minutes",90),("twenty five minutes",25),("2h30m",150)):
            with self.subTest(text=text):
                self.assertEqual(parse_duration_minutes(text), expected)

    def test_ambiguous_negative_and_multiple_durations_are_not_precise(self):
        for text in ("two or three hours","about four hours","a few hours","2-3 hours","-2 hours",
                     "2 hours and 3 hours", "2 hours and 3 hours and 10 minutes"):
            with self.subTest(text=text):
                self.assertIsNone(parse_duration_minutes(text))

    def test_fractional_and_compound_duration_precision(self):
        self.assertEqual(parse_duration_minutes("an hour and a half"),90)
        self.assertEqual(parse_duration_minutes(".5 hours"),30)
        self.assertEqual(parse_duration_seconds("ninety seconds"),90)
        self.assertEqual(parse_duration_seconds("1.5 minutes"),90)
        self.assertIsNone(parse_duration_minutes("1.5 minutes"))

    def test_other_choices_do_not_make_clear_duration_ambiguous(self):
        self.assertEqual(parse_duration_minutes("four hours, walking or cycling"),240)

    def test_seconds_in_the_supplied_clock_anchor_are_preserved(self):
        result=self.apply(context(dates=False,clocks=False),"19 November 2026 at 08:00:30 for ninety seconds",
            tripStartDate="2026-11-19",dailyStartTime="08:00:30",availableTimeDescription="ninety seconds")
        self.assertEqual(result.daily_end_time,"08:02:00")

    def test_unspecified_days_mean_calendar_days(self):
        result=self.apply(context(hotel=True,dates=False,clocks=False),"Start 19 November 2026 for three days",
            tripStartDate="2026-11-19",availableTimeDescription="three days")
        self.assertEqual(result.trip_end_date,date(2026,11,21))
        self.assertFalse(result.uncertainties)

    def test_explicit_calendar_and_daily_qualifiers_survive_later_turns(self):
        result=self.apply(context(hotel=True,dates=False,clocks=False),"Start 20 November 2026 for three calendar days",
            tripStartDate="2026-11-20",availableTimeDescription="three days")
        result=self.apply(result,"Thanks")
        self.assertFalse(result.uncertainties)
        self.assertEqual(result.available_time_description,"three calendar days")
        data=context().model_dump(mode="python");data["trip_end_date"]=date(2026,11,21)
        result=self.apply(TravelContext.model_validate(data),"Four hours per day",availableTimeDescription="four hours")
        result=self.apply(result,"Thanks")
        self.assertFalse(result.uncertainties)
        self.assertEqual(result.available_time_description,"four hours daily")

    def test_invalid_duration_does_not_override_a_valid_window(self):
        result=self.apply(context(),"I have zero hours",availableTimeDescription="zero hours")
        self.assertTrue(result.uncertainties)
        self.assertEqual(result.daily_end_time,"12:00:00")

    def test_duration_and_start_derive_only_missing_finish(self):
        base = context(dates=False, clocks=False)
        result = self.apply(base,"19 November 2026 from 8am for four hours",
            tripStartDate="2026-11-19",dailyStartTime="08:00:00",availableTimeDescription="four hours")
        self.assertEqual(result.daily_end_time,"12:00:00")
        self.assertEqual(result.trip_end_date,date(2026,11,19))
        self.assertFalse(result.missing_fields)
        self.assertIsNone(build_next_question(result))
        self.assertEqual(result.travel_party_description,"colleagues")

    def test_model_supplied_matching_finish_still_derives_the_missing_date(self):
        result=self.apply(context(dates=False,clocks=False),"20 November 2026 from 8am for four hours",
            tripStartDate="2026-11-20",dailyStartTime="08:00:00",dailyEndTime="12:00:00",availableTimeDescription="four hours")
        self.assertEqual(result.trip_end_date,date(2026,11,20))

    def test_total_duration_is_not_silently_reinterpreted_as_daily(self):
        data=context().model_dump(mode="python");data["trip_end_date"]=date(2026,11,21)
        result=self.apply(TravelContext.model_validate(data),"I have four hours total",availableTimeDescription="four hours")
        self.assertTrue(result.uncertainties)
        result=self.apply(TravelContext.model_validate(data),"I have four hours daily",availableTimeDescription="four hours daily")
        self.assertFalse(result.uncertainties)

    def test_end_anchor_derives_missing_start(self):
        result = self.apply(context(dates=False,clocks=False),"Finish 19 November 2026 at 4pm; I have two hours",
            tripEndDate="2026-11-19",dailyEndTime="16:00:00",availableTimeDescription="two hours")
        self.assertEqual(result.daily_start_time,"14:00:00")
        self.assertEqual(result.trip_start_date,date(2026,11,19))

    def test_duration_without_clock_does_not_invent_one(self):
        result = self.apply(context(dates=False,clocks=False),"19 November 2026 for four hours",
            tripStartDate="2026-11-19",dailyStartTime="08:00:00",dailyEndTime="12:00:00",
            availableTimeDescription="four hours")
        self.assertIsNone(result.daily_start_time)
        self.assertIsNone(result.daily_end_time)
        self.assertIsNone(result.trip_end_date)
        self.assertIn("AM/PM",build_next_question(result))

    def test_duration_without_date_does_not_invent_today(self):
        result = self.apply(context(dates=False,clocks=False),"I have four hours from 8am",
            tripStartDate="2026-11-18",tripEndDate="2026-11-18",dailyStartTime="08:00:00",
            availableTimeDescription="four hours")
        self.assertIsNone(result.trip_start_date)
        self.assertIsNone(result.trip_end_date)
        self.assertEqual(result.daily_end_time,"12:00:00")
        self.assertIn("date",build_next_question(result))

    def test_ambiguous_duration_preserves_known_anchors_and_asks(self):
        result = self.apply(context(dates=False,clocks=False),"19 November 2026 at 8am for two or three hours",
            tripStartDate="2026-11-19",dailyStartTime="08:00:00",availableTimeDescription="two hours")
        self.assertEqual(result.trip_start_date,date(2026,11,19))
        self.assertEqual(result.daily_start_time,"08:00:00")
        self.assertIsNone(result.daily_end_time)
        self.assertTrue(result.uncertainties)

    def test_unqualified_clock_does_not_become_assumed_morning(self):
        result = self.apply(context(clocks=False),"Start at 8",dailyStartTime="08:00:00")
        self.assertIsNone(result.daily_start_time)

    def test_numeric_date_ambiguity_retains_previous_dates(self):
        old = context()
        result = self.apply(old,"Change start date to 01/02/2027",tripStartDate="2027-02-01")
        self.assertEqual(result.trip_start_date,old.trip_start_date)
        self.assertTrue(result.uncertainties)

    def test_start_date_alone_does_not_supply_end_date(self):
        result = self.apply(context(dates=False,clocks=False),"Start date 19 November 2026",
            tripStartDate="2026-11-19",tripEndDate="2026-11-19")
        self.assertIsNone(result.trip_end_date)

    def test_explicitly_cleared_boundaries_are_not_restored_by_assumptions(self):
        for field, attribute in (("tripStartDate","trip_start_date"),("tripEndDate","trip_end_date"),
                                 ("dailyStartTime","daily_start_time"),("dailyEndTime","daily_end_time")):
            with self.subTest(field=field):
                old=context()
                interpretation=ConversationInterpretation.model_validate({"action":"correctInformation", "contextPatch":{
                    field:{"operation":"clear"}}})
                result=apply_conversation_interpretation(current_context=old,interpretation=interpretation,
                    traveller_message="Clear "+attribute.replace("_"," "))
                self.assertIsNone(getattr(result,attribute))

    def test_cleared_clock_is_not_rederived_on_an_unrelated_acknowledgement(self):
        data=context().model_dump(mode="python");data.update(daily_start_time=None,available_time_description="four hours")
        result=self.apply(TravelContext.model_validate(data),"Thanks")
        self.assertIsNone(result.daily_start_time)

    def test_extreme_duration_does_not_overflow_date_arithmetic(self):
        result=self.apply(context(hotel=True,dates=False,clocks=False),"For "+"9"*350+" days",
            availableTimeDescription="9"*350+" days")
        self.assertTrue(result.uncertainties)
        self.assertIsNone(result.trip_end_date)

    def test_single_day_and_explicit_clock_range_are_sufficient(self):
        for message, fields in (
            ("Single-day trip 19 November 2026", {"tripStartDate":"2026-11-19"}),
            ("19 November 2026 from 08:00 to 12:00", {"tripStartDate":"2026-11-19",
             "dailyStartTime":"08:00:00","dailyEndTime":"12:00:00"}),
        ):
            with self.subTest(message=message):
                result=self.apply(context(dates=False,clocks=False),message,**fields)
                self.assertEqual(result.trip_end_date,date(2026,11,19))

    def test_overnight_duration_derives_explicit_next_date(self):
        result=self.apply(context(dates=False,clocks=False),"Start 19 November 2026 at 10pm for four hours",
            tripStartDate="2026-11-19",dailyStartTime="22:00:00",availableTimeDescription="four hours")
        self.assertEqual(result.trip_end_date,date(2026,11,20))
        self.assertEqual(result.daily_end_time,"02:00:00")

    def test_day_and_night_durations_keep_their_different_meaning(self):
        for description, expected in (("three calendar days",21),("two nights",21)):
            result=self.apply(context(hotel=True,dates=False,clocks=False),
                "Start 19 November 2026 for "+description,tripStartDate="2026-11-19",availableTimeDescription=description)
            self.assertEqual(result.trip_end_date,date(2026,11,expected))
            self.assertIsNone(result.daily_start_time)
            self.assertIsNone(result.daily_end_time)
            self.assertFalse(result.missing_fields)

    def test_independent_date_and_clock_corrections_preserve_other_boundary(self):
        old=context()
        data=old.model_dump(mode="python"); data["trip_end_date"]=date(2026,11,22)
        old=TravelContext.model_validate(data)
        result=self.apply(old,"Change only the start date to 20 November 2026",
            tripStartDate="2026-11-20",tripEndDate="2026-11-20")
        self.assertEqual(result.trip_end_date,old.trip_end_date)
        result=self.apply(result,"Change end date to 23 November 2026",tripEndDate="2026-11-23")
        self.assertEqual(result.trip_start_date,date(2026,11,20))
        result=self.apply(result,"Change only start time to 9am",dailyStartTime="09:00:00",dailyEndTime="13:00:00")
        self.assertEqual(result.daily_end_time,"12:00:00")

    def test_conflicting_duration_does_not_move_explicit_end(self):
        old=context()
        result=self.apply(old,"I have three hours",availableTimeDescription="three hours")
        self.assertEqual(result.daily_end_time,old.daily_end_time)
        self.assertTrue(result.uncertainties)

    def test_repeated_details_keep_the_current_summary(self):
        old=context()
        data=old.model_dump(mode="python");data.update(stage="awaitingConfirmation",confirmation_summary=build_confirmation_summary(old))
        old=TravelContext.model_validate(data)
        result=self.apply(old,"Keep start date 19 November 2026",tripStartDate="2026-11-19")
        self.assertEqual(result.confirmation_summary,old.confirmation_summary)
        self.assertEqual(result.stage,old.stage)


class TripWindowPolicyTests(unittest.TestCase):
    def test_today_and_fourteen_days_ahead_are_inclusive(self):
        for value in (TODAY,TODAY+timedelta(days=14)):
            self.assertIsNone(window.window_problem({"trip_start_date":value,"trip_end_date":value,
                "daily_start_time":"11:00:00","daily_end_time":"12:00:00"},now=NOW))

    def test_each_supplied_date_is_validated_even_without_the_other(self):
        for key in ("trip_start_date","trip_end_date"):
            for value in (TODAY-timedelta(days=1),TODAY+timedelta(days=15)):
                with self.subTest(key=key,value=value):
                    self.assertIsNotNone(window.window_problem({key:value},now=NOW))

    def test_today_start_must_be_strictly_in_the_future(self):
        for clock in (None,"09:59:59","10:00:00"):
            self.assertIsNotNone(window.window_problem({"trip_start_date":TODAY,"daily_start_time":clock},now=NOW))
        self.assertIsNone(window.window_problem({"trip_start_date":TODAY,"daily_start_time":"10:00:01"},now=NOW))

    def test_utc_date_is_not_used_at_sri_lankan_midnight(self):
        before=datetime(2026,11,18,18,29,59,tzinfo=timezone.utc)
        after=before+timedelta(seconds=1)
        data={"trip_start_date":date(2026,11,19),"daily_start_time":"00:00:01"}
        self.assertIsNone(window.window_problem(data,now=before))
        self.assertIsNone(window.window_problem(data,now=after))
        self.assertIsNotNone(window.window_problem(data,now=after+timedelta(seconds=1)))
        self.assertIsNotNone(window.window_problem({"trip_end_date":TODAY},now=after))

    def test_overnight_finish_beyond_day_fifteen_is_rejected(self):
        result=DurationInterpretationTests().apply(context(dates=False,clocks=False),
            "4 December 2026 at 10pm for four hours",tripStartDate="2026-12-04",
            dailyStartTime="22:00:00",availableTimeDescription="four hours")
        self.assertEqual(result.trip_end_date,date(2026,12,5))
        self.assertIsNotNone(window.window_problem(result.model_dump(mode="python"),now=NOW))

    def test_inconsistent_and_unanchored_overnight_windows_are_not_accepted(self):
        self.assertIsNotNone(window.window_problem({"trip_start_date":TODAY+timedelta(days=2),"trip_end_date":TODAY+timedelta(days=1)},now=NOW))
        self.assertIsNotNone(window.window_problem({"daily_start_time":"22:00:00","daily_end_time":"02:00:00"},now=NOW))
        self.assertIsNone(window.window_problem({"trip_start_date":TODAY+timedelta(days=1),"trip_end_date":TODAY+timedelta(days=2),
            "daily_start_time":"22:00:00","daily_end_time":"02:00:00"},now=NOW))

    def test_undated_hotel_discovery_stays_undated(self):
        old=context(hotel=True,dates=False,clocks=False)
        self.assertFalse(old.requires_trip_period)
        self.assertIsNone(window.window_problem(old.model_dump(mode="python"),now=NOW))
        self.assertFalse(old.missing_fields)

    def test_historical_confirmed_context_can_still_be_read(self):
        old=context()
        data=old.model_dump(mode="python");data.update(stage="confirmed",is_confirmed=True)
        saved=TravelContext.model_validate(data)
        restored=_read_travel_context({"travelContext":saved.model_dump(mode="json",by_alias=True)},context_revision=0)
        self.assertEqual(restored.trip_start_date,date(2026,11,19))
        self.assertIsNotNone(window.window_problem(restored.model_dump(mode="python"),now=NOW+timedelta(days=30)))

    def test_legacy_confirmed_undated_window_is_read_without_mutating_saved_data(self):
        saved=context(dates=False,clocks=True).model_dump(mode="json",by_alias=True)
        saved.update(isConfirmed=True,stage="confirmed",confirmationSummary="Legacy summary")
        original=copy.deepcopy(saved)
        restored=_read_travel_context({"travelContext":saved},context_revision=0)
        self.assertFalse(restored.is_confirmed)
        self.assertEqual(restored.stage,TravelContextStage.COLLECTING)
        self.assertIsNone(restored.trip_start_date)
        self.assertEqual(restored.daily_start_time,"08:00:00")
        self.assertIn("tripStartDate",restored.missing_fields)
        self.assertEqual(saved,original)

    def test_shared_confirmation_and_adapter_reject_invalid_hotel_context(self):
        with patch.object(window,"sri_lanka_now",return_value=NOW):
            old=context(hotel=True,clocks=False)
            data=old.model_dump(mode="python");data.update(trip_end_date=TODAY+timedelta(days=16),stage="awaitingConfirmation")
            invalid=TravelContext.model_validate(data)
            with self.assertRaises(ValueError):confirm_travel_context(invalid)
            data.update(stage="confirmed",is_confirmed=True)
            with self.assertRaises(ConversationRecommendationAdapterError):build_recommendation_tasks(TravelContext.model_validate(data))


class TripWindowConversationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context=context()
        self.number=0
        self.responses=[]
        self.interpreter=SimpleNamespace(interpret=AsyncMock())
        self.runner=AsyncMock(return_value=[])
        self.builder=AsyncMock(return_value=("Existing itinerary",{"days":[]}))
        self.geocoder=AsyncMock(side_effect=AssertionError("IB01 verified locations must be preserved"))
        stack=ExitStack(); self.addCleanup(stack.close)
        stack.enter_context(patch.object(window,"sri_lanka_now",return_value=NOW))
        for name,value in (("get_processed_response",Mock(return_value=None)),("load_conversation_state",Mock(side_effect=self.load)),
            ("validate_traveller_message",Mock()),("persist_conversation_response",Mock(side_effect=self.save)),
            ("load_recommendation_pages", Mock(return_value=None)),
            ("persist_conversation_failure", Mock()),
            ("get_conversation_interpreter",Mock(return_value=self.interpreter)),("generate_conversation_recommendations",self.runner),
            ("build_conversation_itinerary",self.builder),("resolve_sri_lankan_location",self.geocoder)):
            stack.enter_context(patch.object(conversation_router,name,value))
        main.app.dependency_overrides[get_current_user]=lambda:{"uid":"ib02-synthetic"}
        self.addCleanup(main.app.dependency_overrides.clear)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    def load(self,*,uid,request):
        return ConversationState(uid=uid,chat_id=request.chat_id,chat_reference=Mock(),chat_data={},context_revision=self.context.revision,
                                 context=self.context,recent_messages=())

    def save(self,*,state,request,response):
        self.context=_read_travel_context({"travelContext":copy.deepcopy(response.context.model_dump(mode="json",by_alias=True))},context_revision=response.context_revision)
        self.responses.append(response)
        return response

    async def turn(self,text,*,action="continueCurrentRequest",**fields):
        self.number+=1
        self.interpreter.interpret.return_value=ConversationInterpretation.model_validate({"action":action,
            "contextPatch":{key:scalar(value) for key,value in fields.items()}})
        response=await self.client.post("/conversation/turn",json={"operation":"sendMessage","requestId":f"ib02-request-{self.number}",
            "chatId":"ib02-chat","turnId":f"ib02-turn-{self.number}","travellerMessageId":f"ib02-message-{self.number}",
            "travellerMessageSequence":self.number*2,"text":text,"clientCreatedAt":NOW.isoformat(),"expectedContextRevision":self.context.revision})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def assert_closed(self,result):
        self.assertFalse(result["context"]["isConfirmed"])
        self.assertFalse(result["metadata"]["externalApisCalled"])
        self.runner.assert_not_awaited();self.builder.assert_not_awaited()

    async def test_clear_duration_completes_window_without_timing_followup(self):
        self.context=context(dates=False,clocks=False)
        result=await self.turn("19 November 2026 at 8am for four hours",tripStartDate="2026-11-19",
            dailyStartTime="08:00:00",availableTimeDescription="four hours")
        self.assertEqual(result["nextAction"],"requestConfirmation")
        self.assertEqual(self.context.daily_end_time,"12:00:00")
        self.assertEqual(self.context.trip_end_date,date(2026,11,19))
        self.assert_closed(result)

    async def test_missing_clock_followup_then_supplied_anchor_completes_saved_window(self):
        self.context=context(dates=False,clocks=False)
        first=await self.turn("19 November 2026 for four hours",tripStartDate="2026-11-19",availableTimeDescription="four hours")
        self.assertIn("start",first["assistantMessages"][0]["text"].lower())
        second=await self.turn("Start at 8am",dailyStartTime="08:00:00")
        self.assertEqual(second["nextAction"],"requestConfirmation")
        self.assertEqual(self.context.daily_end_time,"12:00:00")

    async def test_ambiguous_duration_does_not_dispatch(self):
        self.context=context(dates=False,clocks=False)
        result=await self.turn("19 November 2026 at 8am for two or three hours",tripStartDate="2026-11-19",
            dailyStartTime="08:00:00",availableTimeDescription="two hours")
        self.assert_closed(result)
        self.assertIn("ambiguous",result["assistantMessages"][0]["text"])

    async def test_dates_past_fourteen_days_and_past_dates_are_clarified_for_each_boundary(self):
        for start,end in ((TODAY+timedelta(days=15),TODAY+timedelta(days=15)),
                          (TODAY+timedelta(days=1),TODAY+timedelta(days=15)),
                          (TODAY,TODAY+timedelta(days=14)),
                          (TODAY-timedelta(days=1),TODAY)):
            with self.subTest(start=start,end=end):
                self.context=context()
                result=await self.turn(f"From {start.isoformat()} through {end.isoformat()}",
                    tripStartDate=start.isoformat(),tripEndDate=end.isoformat())
                self.assert_closed(result)
                self.assertIn("date",result["assistantMessages"][0]["text"])

    async def test_past_start_today_is_not_confirmed(self):
        result=await self.turn("Single-day trip today from 9am to 12pm",tripStartDate=TODAY.isoformat(),
            tripEndDate=TODAY.isoformat(),dailyStartTime="09:00:00",dailyEndTime="12:00:00")
        self.assert_closed(result)
        self.assertIn("future",result["assistantMessages"][0]["text"])

    async def test_invalid_awaiting_confirmation_is_rechecked_without_model_or_providers(self):
        data=self.context.model_dump(mode="python");data.update(trip_end_date=TODAY+timedelta(days=16),stage="awaitingConfirmation")
        self.context=TravelContext.model_validate(data)
        self.context=self.context.model_copy(update={"confirmation_summary":build_confirmation_summary(self.context)})
        result=await self.turn("yes",action="confirmSummary")
        self.assert_closed(result)
        self.interpreter.interpret.assert_not_awaited()

    async def test_invalid_then_corrected_window_requires_fresh_summary_then_acceptance(self):
        invalid=await self.turn("Change end date to 2 December 2026",tripEndDate="2026-12-02")
        self.assert_closed(invalid)
        corrected=await self.turn("Change end date to 20 November 2026",tripEndDate="2026-11-20")
        self.assertEqual(corrected["nextAction"],"requestConfirmation")
        self.assertEqual(self.context.trip_start_date,date(2026,11,19))
        self.runner.assert_not_awaited()
        accepted=await self.turn("yes",action="confirmSummary")
        self.assertTrue(accepted["context"]["isConfirmed"])
        self.runner.assert_awaited_once()

    async def test_hotel_only_context_validates_range_and_today_start(self):
        self.context=context(hotel=True,clocks=False)
        result=await self.turn("Single-day trip today",tripStartDate=TODAY.isoformat(),tripEndDate=TODAY.isoformat())
        self.assert_closed(result)
        self.assertIn("future start time",result["assistantMessages"][0]["text"])
        result=await self.turn("Start time is 11am",dailyStartTime="11:00:00")
        self.assertEqual(result["nextAction"],"requestConfirmation")
        self.assertIsNone(self.context.daily_end_time)

    async def test_expired_confirmed_context_can_be_corrected_without_stale_dispatch(self):
        self.context=context(itinerary=True)
        data=self.context.model_dump(mode="python");data.update(stage="confirmed",is_confirmed=True,
            trip_start_date=TODAY-timedelta(days=1),trip_end_date=TODAY-timedelta(days=1))
        self.context=TravelContext.model_validate(data)
        result=await self.turn("Make the itinerary",action="requestItinerary")
        self.assert_closed(result)

    async def test_invalid_independent_date_change_preserves_other_facts(self):
        old=self.context.model_dump(mode="json")
        result=await self.turn("Change only start date to 21 November 2026",tripStartDate="2026-11-21")
        self.assert_closed(result)
        self.assertEqual(result["context"]["tripEndDate"],old["trip_end_date"])
        self.assertEqual(result["context"]["requestGroups"][0]["searchLocation"]["countryCode"],"LK")
        self.assertEqual(result["context"]["travelPartyDescription"],"colleagues")


if __name__ == "__main__":
    unittest.main()
