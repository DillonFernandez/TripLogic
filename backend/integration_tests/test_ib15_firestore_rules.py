"""Run against the Firestore emulator with the repository's firestore.rules."""
import base64
from datetime import datetime, timezone
import json
import os
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from google.cloud import firestore
import httpx

from app import conversation_store as store
from app.auth import get_current_user
from app.conversation_models import ConversationTurnRequest, ConversationTurnResponse
from app.main import app


PROJECT = "demo-triplogic-ib15"
DATABASE = f"projects/{PROJECT}/databases/(default)/documents"


def token(uid):
    def encode(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    now = int(time.time())
    return ".".join((encode({"alg": "none", "typ": "JWT"}), encode({
        "sub": uid, "user_id": uid, "aud": PROJECT,
        "iat": now, "exp": now + 3600, "auth_time": now,
        "iss": f"https://securetoken.google.com/{PROJECT}",
        "firebase": {"sign_in_provider": "password"},
    }), ""))


def value(data):
    if data is None:
        return {"nullValue": None}
    if isinstance(data, bool):
        return {"booleanValue": data}
    if isinstance(data, int):
        return {"integerValue": str(data)}
    if isinstance(data, datetime):
        return {"timestampValue": data.isoformat().replace("+00:00", "Z")}
    if isinstance(data, dict):
        return {"mapValue": {"fields": {k: value(v) for k, v in data.items()}}}
    return {"stringValue": data}


class RulesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        host = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
        if not host.startswith(("127.0.0.1:", "localhost:")):
            raise RuntimeError("Start the localhost Firestore rules emulator first.")
        cls.http = httpx.Client(base_url=f"http://{host}", timeout=15)
        cls.addClassCleanup(cls.http.close)
        cls.admin = firestore.Client(project=PROJECT)
        cls.addClassCleanup(cls.admin.close)

    def setUp(self):
        self.uid = uuid4().hex
        self.path = f"users/{self.uid}/chats/chat"
        self.chat = self.admin.document(self.path)
        self.now = datetime.now(timezone.utc)

    def write(self, path, fields, *, update=None):
        result = {"update": {
            "name": f"{DATABASE}/{path}", "fields": {k: value(v) for k, v in fields.items()},
        }}
        if update is not None:
            result["updateMask"] = {"fieldPaths": update}
        return result

    def headers(self, uid):
        return {"Authorization": f"Bearer {token(uid)}"} if uid else {}

    def check(self, expected, writes, *, uid="owner"):
        uid = self.uid if uid == "owner" else uid
        response = self.http.post(f"/v1/{DATABASE}:commit", json={"writes": writes}, headers=self.headers(uid))
        self.assertEqual(response.status_code, expected, response.text[:650])

    def chat_fields(self):
        return {
            "uid": self.uid, "title": "New trip", "pinned": False, "contextRevision": 0,
            "travelContext": None, "nextAction": "none", "lastSequence": -1,
            "lastMessageText": "", "createdAt": self.now, "updatedAt": self.now,
            "titleManuallyRenamed": False, "titleAutomaticallyAssigned": False,
        }

    def turn(self, sequence=0, revision=0, number=1, *, fresh=True):
        message = f"{number:020d}"
        turn = f"turn_{message}"
        request = f"{number + 10:020d}"
        chat_fields = {
            "lastSequence": sequence + 1, "lastMessageText": "Plan Colombo",
            "lastMessageAt": self.now, "lastTurnId": turn, "updatedAt": self.now,
        }
        pending = {
            "turnId": turn, "origin": "client", "deliveryStatus": "pending",
            "requestId": request, "contextRevision": revision, "createdAt": self.now,
        }
        return ([
            self.write(self.path, {**self.chat_fields(), **chat_fields} if fresh else chat_fields,
                       update=None if fresh else list(chat_fields)),
            self.write(f"{self.path}/messages/{message}", {
                **pending, "author": "traveller", "type": "text", "text": "Plan Colombo",
                "sequence": sequence, "editedAt": None, "data": {},
            }),
            self.write(f"{self.path}/messages/loading_{message}", {
                **pending, "author": "assistant", "type": "loading",
                "text": "Thinking...", "sequence": sequence + 1,
            }),
        ], ConversationTurnRequest.model_validate({
            "chatId": "chat", "operation": "sendMessage", "text": "Plan Colombo",
            "requestId": request, "turnId": turn, "travellerMessageId": message,
            "travellerMessageSequence": sequence, "expectedContextRevision": revision,
            "clientCreatedAt": self.now,
        }))

    def persist_response(self, request, *, fields=None, before_commit=None):
        with patch.object(store, "firestore_db", self.admin):
            state = store.load_conversation_state(uid=self.uid, request=request)
            store.validate_traveller_message(state=state, request=request)
            response = ConversationTurnResponse.model_validate({
                "turnId": request.turn_id, "chatId": "chat", "requestId": request.request_id,
                "acceptedTravellerMessageId": request.traveller_message_id,
                "contextRevision": state.context_revision + 1,
                "context": {"revision": state.context_revision + 1}, "nextAction": "askQuestion",
                "assistantMessages": [{
                    "id": f"answer_{request.traveller_message_id}",
                    "sequence": request.traveller_message_sequence + 1,
                    "type": "text", "text": "Saved by FastAPI", "data": {"ranking": "trusted"},
                }],
                "createdAt": self.now,
                **(fields or {}),
            })
            if before_commit is not None:
                before_commit()
            return store.persist_conversation_response(state=state, request=request, response=response)

    def test_ib24_pending_request_is_fenced_and_completed_request_is_replayed(self):
        from dataclasses import replace
        from datetime import timedelta
        writes, request = self.turn()
        self.check(200, writes)
        with patch.object(store, "firestore_db", self.admin):
            state = store.load_conversation_state(uid=self.uid, request=request)
            token = store.reserve_execution(state, request)
            self.assertEqual(self.chat.get().to_dict()["requestProgress"], "processing")
            with self.assertRaises(store.ConversationInProgress):
                store.reserve_execution(state, request)
            response = ConversationTurnResponse.model_validate({
                "turnId": request.turn_id, "chatId": request.chat_id, "requestId": request.request_id,
                "acceptedTravellerMessageId": request.traveller_message_id, "contextRevision": 1,
                "context": {"revision": 1}, "nextAction": "askQuestion",
                "assistantMessages": [{"id": "restored", "sequence": 1, "type": "text", "text": "A saved question"}],
                "createdAt": self.now,
            })
            saved = store.persist_conversation_response(state=replace(state, execution_token=token),
                                                        request=request, response=response)
            self.assertEqual(store.reserve_execution(state, request), saved)
            current = self.chat.get().to_dict()
            self.assertEqual((current["contextRevision"], current["requestProgress"], current["nextAction"]),
                             (1, "askQuestion", "askQuestion"))
            self.assertNotIn("activeRequest", current)
            # Losing the executor after external dispatch must not issue the
            # same provider request again or allow the old response to commit.
            writes, interrupted = self.turn(sequence=2, revision=1, number=2, fresh=False)
            self.check(200, writes)
            state = store.load_conversation_state(uid=self.uid, request=interrupted)
            token = store.reserve_execution(state, interrupted)
            self.chat.update({"activeRequest.leaseUntil": datetime.now(timezone.utc) - timedelta(seconds=1)})
            with self.assertRaises(store.ConversationExecutionInterrupted):
                store.reserve_execution(state, interrupted)
            failure = self.chat.collection("messages").document(f"loading_{interrupted.traveller_message_id}").get().to_dict()
            self.assertEqual(failure["type"], "error")
            self.assertIn("interrupted", failure["text"])
            self.assertEqual(self.chat.get().to_dict()["contextRevision"], 1)
            self.assertEqual(self.chat.get().to_dict()["requestProgress"], "failed")
            late_response = response.model_copy(update={
                "request_id": interrupted.request_id, "turn_id": interrupted.turn_id,
                "accepted_traveller_message_id": interrupted.traveller_message_id,
                "context_revision": 2, "context": response.context.model_copy(update={"revision": 2}),
                "assistant_messages": [response.assistant_messages[0].model_copy(update={"sequence": 3})],
            })
            with self.assertRaises(store.ConversationInProgress):
                store.persist_conversation_response(state=replace(state, execution_token=token), request=interrupted,
                                                    response=late_response)
        self.check(403, [self.write(self.path, {"requestProgress": "completed"}, update=["requestProgress"])])
        self.check(403, [self.write(self.path, {"activeRequest": {"token": "forged"}}, update=["activeRequest"])],
                   uid=uuid4().hex)

    def test_owner_creates_draft_pins_renames_and_reserves_turn(self):
        self.check(200, [self.write(self.path, self.chat_fields())])
        self.check(200, [self.write(self.path, {"pinned": True, "updatedAt": self.now},
                                    update=["pinned", "updatedAt"])])
        self.rename("My Colombo trip")
        writes, _ = self.turn(fresh=False)
        self.check(200, writes)

    def rename(self, title):
        self.check(200, [self.write(
            self.path, {"title": title, "updatedAt": self.now, "titleManuallyRenamed": True},
            update=["title", "updatedAt", "titleManuallyRenamed"],
        )])

    def test_rename_needs_two_to_four_words(self):
        self.check(200, [self.write(self.path, self.chat_fields())])
        for title, status in (("Kandy", 403), ("one two three four five", 403), ("", 403), ("Kandy  Trip", 403),
                              ("Kandy Trip", 200), ("Family Food In Kandy", 200), ("\u0db8\u0dc4\u0db1\u0dd4\u0dc0\u0dbb \u0dc3\u0d82\u0da0\u0dcf\u0dbb\u0dba", 200)):
            with self.subTest(title=title):
                self.check(status, [self.write(
                    self.path, {"title": title, "updatedAt": self.now, "titleManuallyRenamed": True},
                    update=["title", "updatedAt", "titleManuallyRenamed"])])

    def recommended(self, request, title, *, before_commit=None):
        return self.persist_response(request, fields={
            "suggestedChatTitle": title,
            "assistantMessages": [{
                "id": f"answer_{request.traveller_message_id}",
                "sequence": request.traveller_message_sequence + 1,
                "type": "recommendationGroup", "text": "A recommendation",
                "data": {"recommendationGroups": [{"result": {"topRecommendations": [{"id": "fixture"}]}}]},
            }],
        }, before_commit=before_commit)

    def name_chat(self, title):
        with patch.object(store, "firestore_db", self.admin):
            return store.save_generated_title(self.chat, title)

    def test_generated_title_is_saved_once_beside_the_reply(self):
        writes, first = self.turn()
        self.check(200, writes)
        self.assertTrue(self.name_chat("Colombo City Trip"))
        self.assertIsNone(self.persist_response(first).suggested_chat_title)
        self.assertFalse(self.name_chat("Another Colombo Trip"))
        writes, second = self.turn(sequence=2, revision=1, number=2, fresh=False)
        self.check(200, writes)
        self.recommended(second, "First Recommendation Title")
        self.assertEqual(self.chat.get().get("title"), "Colombo City Trip")
        self.assertTrue(self.chat.get().get("titleAutomaticallyAssigned"))
        self.rename("Family In Colombo")
        self.assertFalse(self.name_chat("Another Colombo Trip"))
        self.assertEqual(self.chat.get().get("title"), "Family In Colombo")

    def test_manual_placeholder_and_legacy_title_survive_first_recommendation(self):
        writes, request = self.turn()
        self.check(200, writes)
        self.rename("New chat named manually")
        self.assertIsNone(self.recommended(request, None).suggested_chat_title)
        self.assertFalse(self.name_chat("Colombo City Trip"))
        self.assertEqual(self.chat.get().get("title"), "New chat named manually")
        self.assertFalse(self.chat.get().get("titleAutomaticallyAssigned"))
        self.chat.update({"title": "New chat from history",
                          "titleManuallyRenamed": firestore.DELETE_FIELD,
                          "titleAutomaticallyAssigned": firestore.DELETE_FIELD})
        writes, second = self.turn(sequence=2, revision=1, number=2, fresh=False)
        self.check(200, writes)
        self.assertIsNone(self.recommended(second, "Replacement Chat Title").suggested_chat_title)
        self.assertFalse(self.name_chat("Colombo City Trip"))
        self.assertEqual(self.chat.get().get("title"), "New chat from history")

    def test_rename_after_backend_load_wins_over_in_flight_recommendation(self):
        writes, request = self.turn()
        self.check(200, writes)
        result = self.recommended(request, "Ignored Recommendation Title",
                                  before_commit=lambda: self.rename("New trip with family"))
        self.assertIsNone(result.suggested_chat_title)
        self.assertFalse(self.name_chat("Colombo City Trip"))
        self.assertEqual(self.chat.get().get("title"), "New trip with family")
        self.assertTrue(self.chat.get().get("titleManuallyRenamed"))

    def test_owner_and_other_identities_read_and_write(self):
        writes, request = self.turn()
        for uid in ("non-owner", None):
            self.check(403, writes, uid=uid)
        self.check(200, writes)
        for path in (self.path, f"{self.path}/messages/{request.traveller_message_id}"):
            for uid, status in ((self.uid, 200), ("non-owner", 403), (None, 403)):
                with self.subTest(path=path, status=status):
                    self.assertEqual(self.http.get(f"/v1/{DATABASE}/{path}", headers=self.headers(uid)).status_code, status)

    def test_forged_creation_and_unpaired_turns_are_denied(self):
        writes, _ = self.turn()
        self.check(403, writes[:1])
        self.check(403, writes[1:])
        for field, forged_value in (("travelContext", {"revision": 0}), ("lastSequence", 8),
                                    ("lastProcessedRequestId", "forged"), ("pinned", "false")):
            with self.subTest(field=field):
                fields = self.chat_fields() | {field: forged_value}
                self.check(403, [self.write(self.path, fields)])
        for index, field, forged_value in ((1, "author", "assistant"), (1, "origin", "backend"),
                                              (1, "data", {"ranking": "forged"}),
                                              (2, "type", "recommendationGroup"),
                                              (2, "requestId", "8" * 20)):
            with self.subTest(field=field):
                writes, _ = self.turn()
                writes[index]["update"]["fields"][field] = value(forged_value)
                self.check(403, writes)

    def test_trusted_writes_are_server_owned_and_owner_can_continue(self):
        writes, request = self.turn()
        self.check(200, writes)
        self.persist_response(request)
        self.assertEqual(self.chat.get().get("contextRevision"), 1)
        # Rules compare changed keys. Rewriting True would be a no-op.
        self.assertTrue(self.name_chat("Colombo City Trip"))
        self.assertIs(self.chat.get().get("titleAutomaticallyAssigned"), True)
        turn_message = self.chat.collection("messages").document(request.traveller_message_id)
        self.assertEqual(turn_message.get().get("deliveryStatus"), "delivered")
        message = f"{self.path}/messages/answer_{request.traveller_message_id}"
        receipt = f"{self.path}/requests/{request.request_id}"
        for path, field, change in (
            (self.path, "travelContext.revision", {"travelContext": {"revision": 2}}),
            (self.path, "nextAction", {"nextAction": "none"}),
            (self.path, "contextRevision", {"contextRevision": 2}),
            (self.path, "titleAutomaticallyAssigned", {"titleAutomaticallyAssigned": False}),
            (message, "data.ranking", {"data": {"ranking": "forged"}}),
            (message, "data.weather", {"data": {"weather": "forged"}}),
            (message, "data.suitability", {"data": {"suitability": "forged"}}),
            (message, "data.itinerary", {"data": {"itinerary": "forged"}}),
            (receipt, "response", {"response": {}}),
        ):
            with self.subTest(field=field):
                self.check(403, [self.write(path, change, update=[field])])
        for path in (self.path, message, receipt, turn_message.path):
            with self.subTest(path=path):
                self.check(403, [{"delete": f"{DATABASE}/{path}"}])
        self.check(403, [self.write(self.path, self.chat_fields())])
        self.check(403, [self.write(f"{message}/nested/forged", {"weather": "forged"})])
        self.check(403, [self.write("conversationRecommendationPages/forged", {"ranking": "forged"})])
        self.assertEqual(self.http.get(f"/v1/{DATABASE}/{receipt}", headers=self.headers(self.uid)).status_code, 403)
        writes, _ = self.turn(sequence=2, revision=1, number=2, fresh=False)
        self.check(200, writes)

    def test_server_deletion_retires_id_and_cleans_children(self):
        writes, first = self.turn()
        self.check(200, writes)
        self.persist_response(first)
        with patch.object(store, "firestore_db", self.admin), TestClient(app) as api:
            self.assertEqual(api.post("/conversation/chats/chat/delete").status_code, 401)
            with patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": "other"}}):
                self.assertEqual(api.post("/conversation/chats/chat/delete").status_code, 200)
                self.assertTrue(self.chat.get().get("updatedAt"))
            with patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": self.uid}}):
                for _ in range(2):
                    self.assertEqual(api.post("/conversation/chats/chat/delete").status_code, 200)
        self.assertEqual(set(self.chat.get().to_dict()), {"uid", "deletedAt"})
        self.assertFalse(list(self.chat.collection("messages").stream()))
        self.assertFalse(list(self.chat.collection("requests").stream()))
        self.check(403, [self.write(self.path, self.chat_fields())])
