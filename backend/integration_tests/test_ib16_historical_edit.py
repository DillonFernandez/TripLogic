"""Historical edit tests against real Firestore emulator transactions and rules."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from google.cloud import firestore
from google.api_core.exceptions import ServiceUnavailable

from app import conversation_edit_store as edits, conversation_store as store
from app import conversation_router as router
from app.auth import get_current_user
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_interpreter import ConversationInterpreterTimeoutError
from app.conversation_models import ConversationTurnResponse
from app.conversation_recommendation_pages import new_state
from app.main import app
import test_ib15_firestore_rules as ib15


class HistoricalEditTests(ib15.RulesTests):
    def setUp(self):
        super().setUp()
        database = patch.object(store, "firestore_db", self.admin)
        database.start()
        self.addCleanup(database.stop)

    def send(self, number, sequence, revision, *, fields=None):
        writes, request = self.turn(sequence, revision, number, fresh=number == 1)
        self.check(200, writes)
        return request, self.persist_response(request, fields=fields)

    def replacement(self, target, revision, text="Replacement travel request"):
        return target.model_copy(update={
            "operation": type(target.operation).EDIT_MESSAGE,
            "request_id": f"edit-{revision}", "turn_id": f"edited-turn-{revision}",
            "text": text, "expected_context_revision": revision,
        })

    def prepared(self, request):
        return edits.reserve_edit(edits.prepare_historical_edit(uid=self.uid, request=request))

    def answer(self, edit, request):
        context = edit.state.context.model_copy(update={"revision": edit.state.context_revision + 1})
        return ConversationTurnResponse.model_validate({
            "requestId": request.request_id, "chatId": request.chat_id, "turnId": request.turn_id,
            "acceptedTravellerMessageId": request.traveller_message_id,
            "contextRevision": context.revision, "context": context, "nextAction": "askQuestion",
            "assistantMessages": [{
                "id": f"{request.turn_id}-answer", "sequence": request.traveller_message_sequence + 1,
                "type": "text", "text": "New response",
            }],
            "createdAt": self.now, "suggestedChatTitle": "Must not replace title",
        })

    def test_same_document_exact_context_and_preceding_results(self):
        first, _ = self.send(1, 0, 0, fields={
            "context": {"revision": 1, "travelPartyDescription": "Three colleagues",
                        "travellerCount": 3, "accessibilityNeeds": ["accessible entrance"]},
        })
        first_data = self.chat.collection("messages").document(first.traveller_message_id).get().to_dict()
        target, _ = self.send(2, 2, 1, fields={
            "context": {"revision": 2, "travelPartyDescription": "Two adults", "travellerCount": 2,
                        "accessibilityNeeds": ["accessible lift"]},
        })
        tail, _ = self.send(3, 4, 2)
        self.rename("My preserved title")
        self.chat.update({"pinned": True, "titleAutomaticallyAssigned": True})
        before = self.chat.get().to_dict()
        target_ref = self.chat.collection("messages").document(target.traveller_message_id)
        old = target_ref.get().to_dict()
        request = self.replacement(target, 3)
        edit = self.prepared(request)
        self.assertEqual(edit.state.context.travel_party_description, "colleagues")
        self.assertNotIn("travellerCount", edit.state.context.model_dump(by_alias=True))
        self.assertEqual(edit.state.context.accessibility_needs, ["accessible entrance"])
        self.assertEqual(edit.state.context.revision, 1)
        response = edits.persist_historical_edit(edit, request, self.answer(edit, request))
        self.assertIsNone(response.suggested_chat_title)
        self.assertEqual(self.chat.get().get("contextRevision"), 4)
        saved = target_ref.get().to_dict()
        self.assertEqual(saved["text"], request.text)
        self.assertEqual(saved["createdAt"], old["createdAt"])
        self.assertEqual(saved["sequence"], old["sequence"])
        self.assertEqual(saved["editCount"], 1)
        self.assertIsNotNone(saved["editedAt"])
        self.assertEqual(self.chat.collection("messages").document(first.traveller_message_id).get().to_dict(), first_data)
        after = self.chat.get().to_dict()
        self.assertEqual(after["travelContext"]["accessibilityNeeds"], ["accessible entrance"])
        for field in ("title", "pinned", "createdAt", "titleManuallyRenamed", "titleAutomaticallyAssigned"):
            self.assertEqual(before[field], after[field])
        self.assertFalse(self.chat.collection("messages").document(tail.traveller_message_id).get().exists)
        self.assertFalse(self.chat.collection("requests").document(target.request_id).get().exists)
        self.assertFalse(self.chat.collection("requests").document(tail.request_id).get().exists)
        self.assertEqual(store.get_processed_response(uid=self.uid, request=request), response)
        with self.assertRaises(HTTPException) as conflict:
            store.get_processed_response(uid=self.uid, request=request.model_copy(update={"text": "Different"}))
        self.assertEqual(conflict.exception.status_code, 409)

    def test_interrupted_long_tail_recovers_and_blocks_client_during_cleanup(self):
        first, _ = self.send(1, 0, 0)
        kinds = ("warning", "error", "confirmation", "loading", "itinerary", "recommendationGroup", "text")
        for start in range(2, 527, 100):
            batch = self.admin.batch()
            for seq in range(start, min(527, start + 100)):
                batch.set(self.chat.collection("messages").document(f"tail-{seq}"), {
                    "sequence": seq, "author": "assistant" if seq % 2 else "traveller",
                    "type": kinds[seq % len(kinds)], "data": {"itinerary": {}, "ranking": 1},
                })
            batch.commit()
        self.chat.update({"lastSequence": 526})
        request = self.replacement(first, 1)
        edit = self.prepared(request)
        with patch.object(edits, "resume_pending_edit", side_effect=ServiceUnavailable("interrupted")):
            with self.assertRaises(HTTPException) as error:
                edits.persist_historical_edit(edit, request, self.answer(edit, request))
        self.assertEqual(error.exception.status_code, 503)
        journal = self.chat.collection("editJournal").document(request.request_id)
        self.assertEqual(self.chat.get().get("pendingEdit"), request.request_id)
        self.assertFalse(edits._finish_edit_chunk(self.admin.transaction(), self.chat, journal, self.uid, 24))
        self.check(403, self.turn(527, 1, 2, fresh=False)[0])
        self.check(403, [self.write(self.path, {"pendingEdit": "forged"}, update=["pendingEdit"])])
        self.check(403, [self.write(f"{self.path}/editJournal/forged", {"request": {}})])
        self.check(403, [self.write(f"{self.path}/turnCheckpoints/forged", {"context": {}})])
        self.check(403, [self.write(
            f"{self.path}/messages/{first.traveller_message_id}", {"text": "forged"}, update=["text"],
        )])
        path = f"/v1/{ib15.DATABASE}/{self.path}/messages/{first.traveller_message_id}"
        self.assertEqual(self.http.get(path, headers=self.headers(self.uid)).status_code, 403)
        edits.resume_pending_edit(uid=self.uid, chat_id="chat", matching_request=request)
        remaining = {doc.id for doc in self.chat.collection("messages").stream()}
        self.assertEqual(remaining, {first.traveller_message_id, f"{request.turn_id}-answer"})
        self.assertFalse(journal.get().exists)
        self.assertFalse(list(journal.collection("state").stream()))
        self.assertNotIn("pendingEdit", self.chat.get().to_dict())
        self.assertEqual(self.http.get(path, headers=self.headers(self.uid)).status_code, 200)

    def test_stale_revision_concurrent_reservation_and_late_response(self):
        first, _ = self.send(1, 0, 0)
        request = self.replacement(first, 1)
        edit = self.prepared(request)
        with self.assertRaises(HTTPException) as conflict:
            self.prepared(request)
        self.assertEqual(conflict.exception.status_code, 409)
        writes, new = self.turn(2, 1, 2, fresh=False)
        self.check(200, writes)
        with self.assertRaises(HTTPException) as conflict:
            edits.persist_historical_edit(edit, request, self.answer(edit, request))
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertFalse(self.chat.collection("editJournal").document(request.request_id).get().exists)
        self.persist_response(new)
        with self.assertRaises(HTTPException) as conflict:
            edits.prepare_historical_edit(uid=self.uid, request=request)
        self.assertEqual(conflict.exception.status_code, 409)

    def test_late_send_cannot_restore_deleted_branch_and_same_message_can_be_edited_again(self):
        first, _ = self.send(1, 0, 0)
        writes, pending = self.turn(2, 1, 2, fresh=False)
        self.check(200, writes)
        state = store.load_conversation_state(uid=self.uid, request=pending)
        old_response = self.answer(edits.HistoricalEdit(state, None, {}), pending)
        request = self.replacement(first, 1)
        edit = self.prepared(request)
        edits.persist_historical_edit(edit, request, self.answer(edit, request))
        edits.release_edit(edit)
        with self.assertRaises(HTTPException) as conflict:
            store.persist_conversation_response(state=state, request=pending, response=old_response)
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertFalse(self.chat.collection("requests").document(pending.request_id).get().exists)
        again = self.replacement(first, 2, text="Second replacement request")
        next_edit = self.prepared(again)
        edits.persist_historical_edit(next_edit, again, self.answer(next_edit, again))
        self.assertEqual(self.chat.collection("messages").document(first.traveller_message_id).get().get("editCount"), 2)

    def test_role_owner_legacy_and_unordered_data_are_validated_before_mutation(self):
        first, _ = self.send(1, 0, 0, fields={
            "context": {"revision": 1, "travelPartyDescription": "Earlier facts"},
        })
        target, _ = self.send(2, 2, 1)
        self.chat.collection("turnCheckpoints").document(target.request_id).delete()
        request = self.replacement(target, 2)
        edit = edits.prepare_historical_edit(uid=self.uid, request=request)
        self.assertEqual(edit.state.context.travel_party_description, "Earlier facts")
        with self.assertRaises(HTTPException) as error:
            edits.prepare_historical_edit(uid="another", request=request)
        self.assertEqual(error.exception.status_code, 404)
        assistant = request.model_copy(update={"traveller_message_id": f"answer_{first.traveller_message_id}",
                                               "traveller_message_sequence": 1})
        with self.assertRaises(HTTPException) as error:
            edits.prepare_historical_edit(uid=self.uid, request=assistant)
        self.assertEqual(error.exception.status_code, 409)
        self.chat.collection("requests").document(first.request_id).delete()
        with self.assertRaises(HTTPException) as error:
            edits.prepare_historical_edit(uid=self.uid, request=request)
        self.assertIn("cannot be verified", error.exception.detail)
        self.chat.collection("messages").document("malformed").set({"text": "No sequence"})
        with self.assertRaises(HTTPException) as error:
            edits.prepare_historical_edit(uid=self.uid, request=self.replacement(first, 2))
        self.assertIn("cannot be verified", error.exception.detail)
        self.assertNotIn("pendingEdit", self.chat.get().to_dict())

    def test_checkpoint_restores_earlier_paging_state_and_invalidates_later_state(self):
        first, response = self.send(1, 0, 0)
        source = self.chat.collection("messages").document(f"answer_{first.traveller_message_id}")
        groups = [{"requestGroupId": "temples", "result": {"topRecommendations": [{"id": "one"}]}}]
        source.update({"data": {"recommendationGroups": groups}})
        earlier_pages = new_state(response.context, source.id, groups)
        page_ref = store._pages_reference(self.uid, "chat")
        page_ref.set(earlier_pages)
        target, _ = self.send(2, 2, 1)
        page_ref.update({"cursors.temples": 6})
        request = self.replacement(target, 2)
        edit = self.prepared(request)
        self.assertEqual(store.load_recommendation_pages(edit.state), (earlier_pages, groups))
        edits.persist_historical_edit(edit, request, self.answer(edit, request))
        self.assertEqual(page_ref.get().to_dict(), earlier_pages)

    def test_checkpoint_restores_custom_constraint_scope_and_strength(self):
        required = {"kind": "travelTimeLimit", "scope": "attraction", "strength": "required",
                    "value": 900, "wording": "Attractions must be within 15 minutes one way"}
        flexible = {"kind": "venueAccess", "scope": "hotel", "strength": "preferred",
                    "value": "accessibleEntrance", "wording": "I prefer a hotel with an accessible entrance"}
        self.send(1, 0, 0, fields={"context": {"revision": 1, "customConstraints": [required, flexible]}})
        target, _ = self.send(2, 2, 1, fields={"context": {"revision": 2, "customConstraints": [flexible]}})
        request = self.replacement(target, 2)
        edit = self.prepared(request)
        self.assertEqual([item.model_dump(by_alias=True) for item in edit.state.context.custom_constraints],
                         [required, flexible])
        response = edits.persist_historical_edit(edit, request, self.answer(edit, request))
        self.assertEqual(self.chat.get().get("travelContext")["customConstraints"], [required, flexible])
        self.assertEqual(store.get_processed_response(uid=self.uid, request=request), response)

    def test_expired_interpretation_lease_can_be_recovered(self):
        first, _ = self.send(1, 0, 0)
        request = self.replacement(first, 1)
        old = self.prepared(request)
        reference = self.chat.collection("editClaims").document("active")
        reference.update({"expiresAt": datetime.now(timezone.utc) - timedelta(seconds=1)})
        current = self.prepared(request)
        edits.release_edit(old)
        self.assertEqual(reference.get().get("token"), current.claim_token)
        with self.assertRaises(HTTPException) as stale:
            edits.persist_historical_edit(old, request, self.answer(old, request))
        self.assertEqual(stale.exception.status_code, 409)
        edits.persist_historical_edit(current, request, self.answer(current, request))

    def test_endpoint_reinterprets_and_replays_without_dispatching_unconfirmed_results(self):
        first, _ = self.send(1, 0, 0)
        self.send(2, 2, 1)
        request = self.replacement(first, 2, text="Actually, make it two adults")
        interpretation = ConversationInterpretation.model_validate({
            "action": "correctInformation",
            "contextPatch": {
                "travelPartyDescription": {"operation": "set", "value": "Two adults"},
            },
        })
        model = AsyncMock(return_value=interpretation)
        recommendations = AsyncMock(side_effect=AssertionError("An edit must not dispatch on unconfirmed facts"))
        payload = request.model_dump(mode="json", by_alias=True)
        with (
            TestClient(app) as api,
            patch.object(router, "get_conversation_interpreter", return_value=SimpleNamespace(interpret=model)),
            patch.object(router, "generate_conversation_recommendations", new=recommendations),
        ):
            self.assertEqual(api.post("/conversation/turn", json=payload).status_code, 401)
            with patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": "other"}}):
                self.assertEqual(api.post("/conversation/turn", json=payload).status_code, 404)
            with patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": self.uid}}):
                response = api.post("/conversation/turn", json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                replay = api.post("/conversation/turn", json=payload)
                self.assertEqual(replay.status_code, 200, replay.text)
                self.assertEqual(replay.json(), response.json())
        model.assert_awaited_once()
        recommendations.assert_not_awaited()
        self.assertEqual(model.await_args.kwargs["traveller_message"], request.text)
        self.assertEqual(model.await_args.kwargs["recent_messages"], ())
        self.assertNotIn("travellerCount", response.json()["context"])
        self.assertFalse(response.json()["context"]["isConfirmed"])
        self.assertEqual(len(list(self.chat.collection("messages").stream())), 2)

    def test_failed_interpretation_leaves_original_transcript_and_releases_reservation(self):
        first, _ = self.send(1, 0, 0)
        request = self.replacement(first, 1)
        model = AsyncMock(side_effect=ConversationInterpreterTimeoutError("controlled timeout"))
        documents = {doc.id: doc.to_dict() for doc in self.chat.collection("messages").stream()}
        with (
            TestClient(app) as api,
            patch.dict(app.dependency_overrides, {get_current_user: lambda: {"uid": self.uid}}),
            patch.object(router, "get_conversation_interpreter", return_value=SimpleNamespace(interpret=model)),
        ):
            response = api.post("/conversation/turn", json=request.model_dump(mode="json", by_alias=True))
        self.assertEqual(response.status_code, 504)
        self.assertEqual({doc.id: doc.to_dict() for doc in self.chat.collection("messages").stream()}, documents)
        self.assertFalse(self.chat.collection("editClaims").document("active").get().exists)
        self.assertNotIn("pendingEdit", self.chat.get().to_dict())
