"""Focused tests for saved transcript slots and authoritative turn outcomes."""
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException
import httpx
from google.cloud import firestore

from test_conversation_decisions_ib03 import context
from app import conversation_router as router, conversation_store as store
from app.auth import get_current_user
from app.conversation_models import ConversationTurnRequest, ConversationTurnResponse
from app.main import app


class Document:
    def __init__(self, records, key):
        self.records = records
        self.key = key

    def collection(self, name):
        return Document(self.records, (*self.key, name))

    def document(self, name):
        return self.collection(name)

    @property
    def path(self):
        return "/".join(self.key)

    def get(self, **kwargs):
        return SimpleNamespace(exists=self.key in self.records, reference=self,
                               to_dict=lambda: self.records.get(self.key))


class MemoryTransaction:
    def get_all(self, references):
        # The real service returns documents in any order.
        return [reference.get() for reference in reversed(references)]

    def update(self, ref, payload):
        record = ref.records[ref.key]
        for key, value in payload.items():
            if value is firestore.DELETE_FIELD:
                record.pop(key, None)
            else:
                record[key] = value

    def set(self, ref, payload):
        ref.records[ref.key] = dict(payload)

    def create(self, ref, payload):
        assert ref.key not in ref.records
        self.set(ref, payload)

    def delete(self, ref):
        del ref.records[ref.key]


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.request = ConversationTurnRequest.model_validate({
            "operation": "sendMessage", "chatId": "test-chat", "requestId": "test-request",
            "turnId": "test-turn", "travellerMessageId": "test-message",
            "travellerMessageSequence": 0, "expectedContextRevision": 0,
            "text": "A saved request", "clientCreatedAt": self.now,
        })
        self.records = {}
        self.chat = Document(self.records, ("chat",))
        self.traveller = self.chat.collection("messages").document("test-message")
        self.loading = self.chat.collection("messages").document("loading_test-message")
        self.saved_response = self.chat.collection("requests").document("test-request")
        self.transaction = MemoryTransaction()
        self.transaction.set(self.chat, {"uid": "ib07-test", "lastTurnId": "test-turn",
                                         "lastSequence": 1, "contextRevision": 0})
        self.transaction.set(self.traveller, {
            "author": "traveller", "text": self.request.text, "turnId": "test-turn",
            "sequence": 0, "requestId": "test-request", "deliveryStatus": "pending",
        })
        self.transaction.set(self.loading, {
            "author": "assistant", "type": "loading", "origin": "client", "text": "Thinking...",
            "turnId": "test-turn", "requestId": "test-request", "sequence": 1,
        })
        self.state = store.ConversationState("ib07-test", "test-chat", self.chat, {}, 0, context(), ())
        self.response = ConversationTurnResponse.model_validate({
            "requestId": "test-request", "chatId": "test-chat", "turnId": "test-turn",
            "acceptedTravellerMessageId": "test-message", "contextRevision": 1,
            "context": context().model_copy(update={"revision": 1}), "nextAction": "askQuestion",
            "assistantMessages": [{"id": "answer", "sequence": 1, "type": "text", "text": "Saved"}],
            "createdAt": self.now,
        })

    def succeed(self):
        return store._persist_response_transaction.to_wrap(
            self.transaction, self.state, self.request, self.response,
        )

    def fail(self, code=504, uid="ib07-test"):
        store._persist_failure_transaction.to_wrap(self.transaction, self.chat, uid, self.request, code)

    def test_loaded_slot_becomes_one_success_and_retry_returns_canonical_response(self):
        self.assertEqual(self.loading.get().to_dict()["type"], "loading")
        saved = self.succeed()
        self.assertEqual(saved, self.succeed())
        self.fail()
        self.assertFalse(self.loading.get().exists)
        self.assertEqual(self.traveller.get().to_dict()["deliveryStatus"], "delivered")
        self.assertTrue(self.saved_response.get().exists)
        self.assertEqual(self.chat.get().to_dict()["lastSequence"], 1)
        self.assertEqual(self.chat.get().to_dict()["contextRevision"], 1)
        self.assertEqual(self.chat.get().to_dict()["travelContext"]["revision"], 1)

    def test_timeout_is_one_ordered_error_and_late_success_cannot_replace_it(self):
        self.fail()
        original = dict(self.loading.get().to_dict())
        self.fail(500)
        self.assertEqual(self.loading.get().to_dict(), original)
        self.assertEqual((original["type"], original["origin"], original["sequence"]), ("error", "backend", 1))
        self.assertEqual(self.traveller.get().to_dict()["deliveryStatus"], "failed")
        self.assertIn("in time", original["text"])
        self.assertEqual(self.chat.get().to_dict()["contextRevision"], 0)
        with self.assertRaises(HTTPException) as failure:
            self.succeed()
        self.assertEqual(failure.exception.status_code, 409)
        self.assertFalse(self.saved_response.get().exists)

    def test_interrupted_old_slot_cannot_overwrite_newer_transcript_or_context(self):
        self.transaction.update(self.chat, {"lastSequence": 3, "lastTurnId": "next-turn",
                                            "lastMessageText": "Newer request"})
        with self.assertRaises(HTTPException) as late:
            self.succeed()
        self.assertEqual(late.exception.status_code, 409)
        self.fail(409)
        self.assertEqual(self.chat.get().to_dict()["lastMessageText"], "Newer request")
        self.assertEqual(self.chat.get().to_dict()["lastSequence"], 3)
        self.assertEqual(self.loading.get().to_dict()["sequence"], 1)

    def test_errors_require_owner_and_matching_client_reservation(self):
        with self.assertRaises(HTTPException):
            self.fail(uid="other-user")
        self.transaction.update(self.loading, {"requestId": "another-request"})
        self.fail()
        self.assertEqual(self.loading.get().to_dict()["type"], "loading")
        self.assertEqual(self.traveller.get().to_dict()["deliveryStatus"], "pending")

    async def test_authenticated_endpoint_persists_safe_error_on_server_timeout(self):
        with (
            patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": "ib07-test"}}),
            patch.object(router, "process_conversation_turn", new=AsyncMock(side_effect=HTTPException(504, "Timed out."))),
            patch.object(router, "persist_conversation_failure", new=Mock(side_effect=lambda **kw: self.fail(
                code=kw["status_code"], uid=kw["uid"],
            ))),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                result = await client.post("/conversation/turn", json=self.request.model_dump(mode="json", by_alias=True))
        self.assertEqual(result.status_code, 504)
        self.assertEqual(self.loading.get().to_dict()["text"], "Trip Logic could not complete this request in time. Please try again.")
