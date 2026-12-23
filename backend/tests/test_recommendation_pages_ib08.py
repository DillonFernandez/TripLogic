"""IB08 capacity, initial visibility, and saved pagination regressions."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import httpx

from app import conversation_router as router, conversation_store as store
from app.auth import get_current_user
from app.conversation_confirmation_builder import build_confirmation_summary
from app.conversation_context_patcher import ContextPatchClarificationRequired, apply_conversation_interpretation
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_itinerary_builder import itinerary_candidate_capacity, itinerary_stop_limit_problem
from app.conversation_models import TravelContext, TravelContextStage
from app.conversation_recommendation_pages import GROUP_QUESTION, matches_pool, next_page, ranked_groups
from app.main import app
import test_saved_chat_ib07 as saved_chat_fixture


KANDY = {
    "displayName": "Kandy", "source": "searched", "localityName": "Kandy",
    "countryCode": "LK", "latitude": 7.2906, "longitude": 80.6337, "verified": True,
}


def group(group_id, query, kind="attraction", count=None):
    return {"id": group_id, "kind": kind, "query": query, "requestedCount": count,
            "preferences": [query], "searchLocation": KANDY}


def ranked(group_id, query, kind="attraction", count=8, requested=None):
    places = [
        {"id": f"{group_id}-{rank}", "name": f"{query} {rank}", "rank": rank,
         "latitude": 7.2906, "longitude": 80.6337}
        for rank in range(1, count + 1)
    ]
    return {
        "requestGroupId": group_id, "travellerQuery": query, "required": True,
        "recommendationType": kind, "requestedCount": requested,
        "result": {"recommendationType": kind, "count": count,
                   "topRecommendations": places[:3], "moreRecommendations": places[3:]},
    }


def patch_context(groups, message, current=None):
    extracted = ConversationInterpretation.model_validate({
        "action": "continueCurrentRequest", "contextPatch": {
            "requestGroups": {"operation": "add", "groups": groups},
        },
    })
    return apply_conversation_interpretation(
        current_context=current or TravelContext(), interpretation=extracted, traveller_message=message,
    )


class CapacityTests(unittest.TestCase):
    def test_nineteen_per_item_and_twenty_groups_are_inclusive_and_atomic(self):
        items = [{"kind": "restaurant", "query": f"cuisine {i}", "requestedCount": 19} for i in range(20)]
        context = patch_context(items, "Find these restaurants")
        self.assertEqual(len(context.request_groups), 20)
        with self.assertRaisesRegex(ContextPatchClarificationRequired, "20 recommendation groups"):
            patch_context([{"kind": "hotel", "query": "hotels"}], "Add hotels", context)
        with self.assertRaisesRegex(ContextPatchClarificationRequired, "19 results per item"):
            patch_context([{"kind": "restaurant", "query": "cuisine 0", "requestedCount": 20}],
                          "Make it twenty restaurants", context)
        self.assertEqual([item.requested_count for item in context.request_groups], [19] * 20)

    def test_split_temple_seafood_nature_with_own_counts_and_location(self):
        context = patch_context([
            {"kind": "attraction", "query": "temples and nature places", "preferences": ["temples", "nature"],
             "searchLocationText": "Kandy", "requestedCount": 6},
            {"kind": "restaurant", "query": "seafood restaurants", "cuisinePreferences": ["seafood"],
             "searchLocationText": "Kandy", "requestedCount": 3},
        ], "Find three temples, three seafood restaurants and three nature places in Kandy.")
        self.assertEqual({g.query: g.requested_count for g in context.request_groups},
                         {"temples": 3, "seafood restaurants": 3, "nature places": 3})
        self.assertEqual(len({g.id for g in context.request_groups}), 3)
        self.assertTrue(all(g.search_location.display_name == "Kandy" for g in context.request_groups))

    def test_candidate_and_stop_limits_explain_conflicts(self):
        context = TravelContext(requiresCompleteItinerary=True, requestGroups=[
            group("t", "temples", count=3), group("n", "nature", count=2),
        ])
        self.assertIsNone(itinerary_stop_limit_problem(context))
        context.request_groups[1].requested_count = 3
        self.assertIn("5 stops", itinerary_stop_limit_problem(context))
        self.assertEqual(itinerary_candidate_capacity([ranked("t", "temples", count=8)]), (None, False))
        self.assertEqual(itinerary_candidate_capacity([ranked("t", "temples", count=9)]), (None, True))
        problem, limited = itinerary_candidate_capacity([ranked("t", "temples"), ranked("n", "nature")])
        self.assertTrue(limited)
        self.assertIn("8 itinerary candidates", problem)
        self.assertIn("Which groups", problem)
        partial, limited = itinerary_candidate_capacity([
            ranked("t", "temples", count=6), ranked("r", "seafood", "restaurant", count=3, requested=3),
        ])
        self.assertTrue(limited)
        self.assertIn("8 itinerary candidates", partial)

    def test_initial_page_honors_counts_and_state_rejects_modified_pool(self):
        raw = ranked("t", "temples", count=6, requested=2)
        raw["result"]["topRecommendations"].insert(1, raw["result"]["topRecommendations"][0])
        [initial] = ranked_groups([raw])
        self.assertEqual([p["rank"] for p in initial["result"]["topRecommendations"]], [1, 2])
        self.assertEqual(initial["result"]["moreRecommendations"], [])
        self.assertTrue(initial["paged"])
        page_state = router.new_recommendation_page_state(TravelContext(), "source", [initial])
        self.assertTrue(matches_pool(page_state, [initial]))
        self.assertFalse(matches_pool(page_state, [raw]))


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.groups = [
            group("t", "temples"), group("n", "nature places"),
            group("r", "seafood restaurants", "restaurant"), group("h", "hotels", "hotel"),
        ]
        self.context = refresh_missing_fields(TravelContext(requestGroups=self.groups))
        self.context = self.context.model_copy(update={
            "stage": TravelContextStage.AWAITING_CONFIRMATION,
            "confirmation_summary": build_confirmation_summary(self.context),
        })
        self.history = []
        self.responses = {}
        self.traveller_preferences = None
        self.learning_events = []
        self.saved = None
        self.pool = []
        self.dispatch = AsyncMock(return_value=[
            ranked(item["id"], item["query"], item["kind"], count=8) for item in self.groups
        ])
        stack = ExitStack()
        self.addCleanup(stack.close)
        for name, replacement in (
            ("get_processed_response", Mock(side_effect=lambda **kw: self.responses.get(kw["request"].request_id))),
            ("load_conversation_state", Mock(side_effect=self.load)),
            ("validate_traveller_message", Mock()),
            ("persist_conversation_response", Mock(side_effect=self.save)),
            ("persist_conversation_failure", Mock()),
            ("load_recommendation_pages", Mock(side_effect=lambda state: (self.saved, self.pool) if self.saved else None)),
            ("generate_conversation_recommendations", self.dispatch),
            ("get_conversation_interpreter", Mock(side_effect=AssertionError("Paging and acceptance must not use the model"))),
        ):
            stack.enter_context(patch.object(router, name, replacement))
        stack.enter_context(patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": "ib08-test"}}))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    def load(self, *, uid, request):
        return store.ConversationState(uid, request.chat_id, Mock(), {"title": "IB08"},
                                       self.context.revision, self.context, tuple(self.history[-6:]),
                                       traveller_preferences=self.traveller_preferences)

    def save(self, *, state, request, response, recommendation_pages=None, learning_events=None):
        self.context = TravelContext.model_validate_json(response.context.model_dump_json())
        self.history.extend((f"Traveller: {request.text}", f"Assistant: {response.assistant_messages[0].text}"))
        if recommendation_pages is not None:
            previous, self.saved = recommendation_pages
            if previous is None:
                self.pool = response.assistant_messages[0].data["recommendationGroups"]
        self.responses[request.request_id] = response
        if learning_events:
            self.learning_events.extend(learning_events)
        return response

    async def turn(self, text, replay=None):
        number = replay or len(self.responses) + 1
        response = await self.client.post("/conversation/turn", json={
            "requestId": f"ib08-request-{number}", "operation": "sendMessage", "chatId": "ib08-chat",
            "travellerMessageId": f"ib08-message-{number}", "turnId": f"ib08-turn-{number}",
            "text": text, "travellerMessageSequence": number * 2,
            "clientCreatedAt": datetime.now(timezone.utc).isoformat(),
            "expectedContextRevision": self.context.revision,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["assistantMessages"][0]

    async def test_api_initial_four_original_examples_hotel_retry_and_exhaustion(self):
        unapproved = await self.turn("Show me more temples.")
        self.assertIn("no saved recommendations", unapproved["text"])
        self.dispatch.assert_not_called()
        initial = await self.turn("yes")
        saved_initial = initial["data"]["recommendationGroups"]
        self.assertEqual({g["requestGroupId"] for g in saved_initial}, {"t", "r", "h", "n"})
        self.assertTrue(all(len(g["result"]["topRecommendations"]) == 3 for g in saved_initial))
        for phrase, key in (
            ("Show me more temples.", "t"), ("Show three more restaurants.", "r"),
            ("Find more hotels.", "h"), ("Give me different nature places.", "n"),
        ):
            with self.subTest(phrase=phrase):
                page = await self.turn(phrase)
                [g] = page["data"]["recommendationGroups"]
                self.assertEqual(g["requestGroupId"], key)
                self.assertEqual([p["rank"] for p in g["result"]["topRecommendations"]], [4, 5, 6])
                self.assertFalse(g["result"]["moreRecommendations"])

        replay = await self.turn("Find more hotels.", replay=5)
        self.assertEqual([p["rank"] for p in replay["data"]["recommendationGroups"][0]["result"]["topRecommendations"]], [4, 5, 6])
        self.assertEqual(self.saved["cursors"], {"t": 6, "r": 6, "h": 6, "n": 6})
        generic = await self.turn("Show different options.")
        self.assertIn(GROUP_QUESTION, generic["text"])
        hotel = await self.turn("Hotels")
        self.assertIn("last saved", hotel["text"])
        self.assertEqual([p["rank"] for p in hotel["data"]["recommendationGroups"][0]["result"]["topRecommendations"]], [7, 8])
        exhausted = await self.turn("Show me more hotels.")
        self.assertIn("no more saved recommendations", exhausted["text"])
        self.assertEqual(self.pool, saved_initial)
        self.dispatch.assert_awaited_once()

    async def test_one_group_generic_different_options_and_unrelated_facts(self):
        self.context = refresh_missing_fields(TravelContext(
            requestGroups=[self.groups[2]], travelPartyDescription="three colleagues",
        ))
        self.context = self.context.model_copy(update={
            "stage": TravelContextStage.AWAITING_CONFIRMATION,
            "confirmation_summary": build_confirmation_summary(self.context),
        })
        self.dispatch.return_value = [ranked("r", "seafood restaurants", "restaurant")]
        await self.turn("yes")
        page = await self.turn("Show different options.")
        self.assertEqual(page["data"]["recommendationGroups"][0]["requestGroupId"], "r")
        self.assertEqual(self.context.travel_party_description, "colleagues")
        self.assertTrue(self.context.is_confirmed)

    async def test_rejection_feedback_survives_a_replayed_turn_and_keeps_other_groups(self):
        await self.turn("yes")
        await self.turn("Show me more temples.")
        original = await self.turn("None of these restaurants suit me.")
        replayed = await self.turn("None of these restaurants suit me.", replay=3)
        self.assertEqual(original, replayed)
        self.assertEqual(original["data"]["recommendationRejections"], {"r": ["r-1", "r-2", "r-3"]})
        self.assertEqual(self.saved["rejectedResults"], {"r": ["r-1", "r-2", "r-3"]})
        self.assertEqual(self.saved["cursors"], {"t": 6, "n": 3, "r": 6, "h": 3})
        self.dispatch.assert_awaited_once()

    async def test_ib23_reuse_consent_cannot_approve_the_trip_summary(self):
        from app.traveller_preferences import REUSE_QUESTION
        self.traveller_preferences = {"manual": {"museums": "like"}}
        self.context = refresh_missing_fields(TravelContext(requestGroups=[group("g", "attractions")]))
        self.context.request_groups[0].preferences = []
        self.dispatch.return_value = [ranked("g", "attractions")]
        offered = await self.turn("yes")
        self.assertEqual(offered["text"], REUSE_QUESTION)
        self.dispatch.assert_not_awaited()
        reviewed = await self.turn("yes")
        self.assertIn("Saved preferences: Use where relevant", reviewed["text"])
        self.assertFalse(self.context.is_confirmed)
        self.dispatch.assert_not_awaited()
        await self.turn("yes")
        self.assertTrue(self.context.is_confirmed)
        self.dispatch.assert_awaited_once()
        self.assertEqual(self.dispatch.call_args.kwargs["traveller_preferences"], self.traveller_preferences)
        self.assertFalse(self.learning_events)

    async def test_ib23_eligible_actions_and_replay_reach_learning_once(self):
        self.traveller_preferences = {"learningEnabled": True}
        for result in self.dispatch.return_value:
            if result["requestGroupId"] != "r":
                continue
            for place in result["result"]["topRecommendations"] + result["result"]["moreRecommendations"]:
                place["categories"] = [{"name": "Seafood Restaurant"}]
        await self.turn("yes")
        self.assertFalse(self.learning_events)
        await self.turn("Select seafood restaurants 1.")
        self.assertEqual(len(self.learning_events), 1)
        await self.turn("Select seafood restaurants 1.", replay=2)
        self.assertEqual(len(self.learning_events), 1)
        await self.turn("I accept seafood restaurants 2.")
        await self.turn("None of these restaurants suit me.")
        self.assertEqual([(item[0], item[1]) for item in self.learning_events],
                         [("seafood", "like"), ("seafood", "like"), ("seafood", "avoid")])

    def prepare_itinerary(self, groups):
        tomorrow = datetime.now(ZoneInfo("Asia/Colombo")).date() + timedelta(days=1)
        self.context = refresh_missing_fields(TravelContext(
            requestGroups=groups, startingLocation=KANDY,
            fixedPlaces=[{"id": "end", "name": "Kandy", "role": "endPoint", "location": KANDY, "confirmed": True}],
            tripStartDate=tomorrow, tripEndDate=tomorrow, dailyStartTime="08:00:00",
            dailyEndTime="18:00:00", travelModes=["driving"],
            travelPartyDescription="solo traveller", requiresCompleteItinerary=True,
        ))
        self.context = self.context.model_copy(update={
            "stage": TravelContextStage.AWAITING_CONFIRMATION,
            "confirmation_summary": build_confirmation_summary(self.context),
        })

    async def test_six_requested_stops_allows_discovery_and_preserves_final_limit(self):
        self.prepare_itinerary([group("t", "temples", count=3), group("n", "nature", count=3)])
        self.dispatch.return_value = [ranked("t", "temples", count=3), ranked("n", "nature", count=3)]
        with patch.object(router, "build_conversation_itinerary", new=AsyncMock()) as route:
            reply = await self.turn("yes")
        self.assertIn("at most 5 stops", reply["text"])
        self.assertTrue(self.context.is_confirmed)
        self.assertIsNone(reply["data"]["itinerary"])
        self.assertEqual(len(reply["data"]["recommendationGroups"]), 2)
        self.dispatch.assert_awaited_once()
        route.assert_not_awaited()

    async def test_ninth_candidate_remains_discoverable_without_building_route(self):
        self.prepare_itinerary([
            group("t", "temples"), group("r", "seafood", "restaurant", count=3),
        ])
        self.dispatch.return_value = [
            ranked("t", "temples", count=6), ranked("r", "seafood", "restaurant", count=3, requested=3),
        ]
        with patch.object(router, "build_conversation_itinerary", new=AsyncMock()) as route:
            reply = await self.turn("yes")
        self.assertIn("displayed cards", reply["text"])
        self.assertIsNone(reply["data"]["itinerary"])
        self.assertTrue(reply["data"]["showRecommendationNotice"])
        self.assertEqual(len(self.context.request_groups), 2)
        self.assertEqual(reply["data"]["recommendationGroups"][1]["requestGroupId"], "r")
        self.dispatch.assert_awaited_once()
        route.assert_not_called()


class TownPageTests(unittest.TestCase):
    def test_a_town_named_inside_another_groups_address_still_picks_one_group(self):
        towns = {"w": ("Weligama", "Weligama, Matara District"), "m": ("Mirissa", "Mirissa, Weligama, Matara District")}
        context = TravelContext(requestGroups=[
            {**group(key, "beaches"), "searchLocation": {**KANDY, "localityName": town, "displayName": address}}
            for key, (town, address) in towns.items()])
        pool = ranked_groups([ranked(key, "beaches") for key in towns])
        state = router.new_recommendation_page_state(context, "m1", pool)
        for target, expected in (("Weligama beaches", "w"), ("Mirissa beaches", "m")):
            with self.subTest(target=target):
                _, [page], _ = next_page(target, context, state, pool)
                self.assertEqual(page["requestGroupId"], expected)
        self.assertEqual(next_page("beaches", context, state, pool)[0], GROUP_QUESTION)


class FirestorePageTests(unittest.TestCase):
    def test_restart_resolves_saved_pool_without_rewriting_original_document(self):
        fixture = saved_chat_fixture.LifecycleTests()
        fixture.setUp()
        pool = ranked_groups([ranked("h", "hotels", "hotel")])
        context = TravelContext(requestGroups=[group("h", "hotels", "hotel")], revision=1)
        message = fixture.response.assistant_messages[0].model_copy(update={
            "data": {"recommendationGroups": pool},
        })
        response = fixture.response.model_copy(update={"context": context, "assistant_messages": [message]})
        page_state = router.new_recommendation_page_state(context, message.id, pool)
        with patch.object(store, "firestore_db", saved_chat_fixture.Document(fixture.records, ("db",))):
            store._persist_response_transaction.to_wrap(
                fixture.transaction, fixture.state, fixture.request, response, (None, page_state),
            )
            restored = store.ConversationState(
                fixture.state.uid, fixture.state.chat_id, fixture.chat, {}, 1,
                TravelContext.model_validate(fixture.chat.get().to_dict()["travelContext"]), (),
            )
            state, groups = store.load_recommendation_pages(restored)
            _, page, updated = next_page("hotels", restored.context, state, groups)
            self.assertEqual([p["rank"] for p in page[0]["result"]["topRecommendations"]], [4, 5, 6])
            self.assertEqual(updated["cursors"]["h"], 6)
            source = fixture.chat.collection("messages").document(message.id)
            self.assertEqual(source.get().to_dict()["data"]["recommendationGroups"], pool)
            fixture.transaction.update(source, {"data": {"recommendationGroups": []}})
            self.assertIsNone(store.load_recommendation_pages(restored))
