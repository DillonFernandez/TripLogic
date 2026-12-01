"""IB04 checks at the recommendation and conversation response boundaries."""
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from test_conversation_decisions_ib03 import context, interpretation, router
from app.auth import get_current_user
from app.conversation_claims import grounded_reply, safe_model_question
from app.conversation_models import ConversationTurnRequest
from app.conversation_store import ConversationState
from app.main import app
from app.recommendation_engine import _score_candidates
from app.recommendation_models import RecommendationRequest


class RecommendationEvidenceTests(unittest.TestCase):
    def score(self, **candidate_fields):
        request = RecommendationRequest.model_validate({
            "recommendationType": "restaurant",
            "travelMode": "walking",
            "location": {"displayName": "Kandy", "source": "selected", "latitude": 7.29, "longitude": 80.63},
            "categories": [{"name": "restaurants"}],
        })
        candidate = {"name": "Example", **candidate_fields}
        _score_candidates(request, [candidate])
        return candidate

    def test_search_provenance_is_not_suitability_evidence(self):
        result = self.score(matchedCategories=[{"name": "Guaranteed vegan wheelchair access"}])
        explanation = result["explanation"]
        self.assertIn("returned this result for the search", explanation)
        self.assertIn("do not verify dietary suitability, accessibility or facilities", explanation)
        self.assertNotIn("Guaranteed", explanation)

    def test_real_route_and_forecast_are_attributed(self):
        result = self.score(
            route={"available": True, "durationSeconds": 720, "remainingVisitMinutes": 48},
            weather={"precipitationProbabilityMax": 80},
        )
        self.assertIn("routing provider estimates a round trip of about 12 minutes by walking", result["explanation"])
        self.assertIn("48 minutes remain after estimated travel", result["explanation"])
        self.assertIn("Forecast screening flagged", result["explanation"])

    def test_unavailable_route_and_empty_weather_do_not_offer_assurances(self):
        result = self.score(route={"available": False, "durationSeconds": 120}, weather={})
        self.assertNotIn("minutes", result["explanation"])
        self.assertEqual(result["weatherSuitability"]["status"], "unknown")
        self.assertIn("unavailable", result["weatherSuitability"]["message"])
        self.assertIn("unavailable", result["explanation"])


class ConversationEvidenceTests(unittest.IsolatedAsyncioTestCase):
    async def turn(self, text, **output):
        current = context()
        request = ConversationTurnRequest.model_validate({
            "operation": "sendMessage", "requestId": "ib04-request", "chatId": "ib04-chat",
            "turnId": "ib04-turn", "travellerMessageId": "ib04-message",
            "travellerMessageSequence": 0, "text": text,
            "clientCreatedAt": datetime.now(timezone.utc), "expectedContextRevision": current.revision,
        })
        state = ConversationState("ib04-user", request.chat_id, Mock(), {"title": "IB04"},
                                  current.revision, current, ())
        interpreter = SimpleNamespace(interpret=AsyncMock(return_value=interpretation(**output)))
        with (
            patch.object(router, "get_processed_response", return_value=None),
            patch.object(router, "load_conversation_state", return_value=state),
            patch.object(router, "validate_traveller_message"),
            patch.object(router, "get_conversation_interpreter", return_value=interpreter),
            patch.object(router, "persist_conversation_response", side_effect=lambda **kw: kw["response"]) as save,
            patch.object(router, "generate_conversation_recommendations", new_callable=AsyncMock) as dispatch,
        ):
            with patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": "ib04-user"}}):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    response = await client.post("/conversation/turn", json=request.model_dump(by_alias=True, mode="json"))
            self.assertEqual(response.status_code, 200, response.text)
            saved = save.call_args.kwargs["response"].assistant_messages[0].text
            self.assertEqual(response.json()["assistantMessages"][0]["text"], saved)
            dispatch.assert_not_awaited()
        return saved

    async def test_fabricated_price_never_reaches_persisted_message(self):
        text = await self.turn("What is the ticket price?", responseIntent="askTravelQuestion",
                               assistantReply="The ticket costs LKR 1500 today.")
        self.assertIn("don't have verified current prices", text)
        self.assertNotIn("1500", text)

    async def test_model_prose_cannot_publish_a_price_on_generic_advice_path(self):
        text = await self.turn("What should I know before visiting?", responseIntent="requestAdvice",
                               assistantReply="Entry is 1500 rupees and admission is guaranteed.")
        self.assertIn("don't have verified information", text)
        self.assertNotIn("1500", text)

    async def test_fabricated_availability_or_accessibility_is_replaced(self):
        for query, expected in (
            ("Is the temple open?", "current opening or availability"),
            ("Is it wheelchair accessible?", "can't verify that requirement"),
        ):
            with self.subTest(query=query):
                text = await self.turn(query, responseIntent="askTravelQuestion",
                                       assistantReply="It's guaranteed and opens at 7AM.")
                self.assertIn(expected, text)
                self.assertNotIn("7AM", text)

    async def test_claim_hidden_in_clarification_cannot_reach_saved_chat(self):
        text = await self.turn("I might want a different time", requiresClarification=True,
                               uncertainties=["Entry is free. Which start time did you mean?"],
                               proposedNextQuestion="Which day can you visit the free attraction?")
        self.assertIn("Which trip detail", text)
        self.assertNotIn("free", text)

    async def test_ordinary_social_reply_and_supported_transport_information(self):
        self.assertEqual(await self.turn("Thank you", responseIntent="socialChat",
                                        assistantReply="You're welcome!"), "You're welcome!")
        text = await self.turn("Which travel modes do you support?", responseIntent="askTravelQuestion",
                               assistantReply="Trip Logic supports free train rides.")
        self.assertIn("driving, walking and cycling", text)
        self.assertNotIn("train rides", text)

    def test_question_with_presupposition_is_not_approved(self):
        self.assertIsNone(safe_model_question("When would you visit the wheelchair-accessible temple?"))
        self.assertEqual(safe_model_question("Okay. Who are you travelling with?"),
                         "Who are you travelling with?")

    def test_free_form_advice_is_withheld_even_without_price_keywords(self):
        reply = grounded_reply("What do you recommend?", "This venue is ideal for toddlers.", "requestAdvice")
        self.assertIn("don't have verified information", reply)
        self.assertNotIn("toddlers", reply)
