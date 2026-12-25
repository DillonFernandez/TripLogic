"""Saves edits to earlier messages without showing a half-finished chat."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Any
from uuid import uuid4

from fastapi import HTTPException
from google.api_core.exceptions import GoogleAPICallError, InvalidArgument, ResourceExhausted
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import ValidationError

from app import conversation_store as store
from app.conversation_models import ConversationTurnRequest, ConversationTurnResponse, TravelContext
from app.conversation_recommendation_pages import matches_pool, restore_page_context
from app.conversation_legacy_fields import strip_retired_card_data

DELETE_CHUNK = 24


@dataclass(frozen=True)
class HistoricalEdit:
    state: store.ConversationState
    message_update_time: Any
    checkpoint: dict[str, Any]
    claim_token: str | None = None


# Points to a chat of this traveller.
def _chat(uid: str, chat_id: str) -> Any:
    return store.firestore_db.collection("users").document(uid).collection("chats").document(chat_id)


# Points to the message that is being edited.
def _message(chat: Any, request: ConversationTurnRequest) -> Any:
    return chat.collection("messages").document(request.traveller_message_id)


# Points to the document that marks an edit in progress.
def _claim_reference(chat: Any) -> Any:
    return chat.collection("editClaims").document("active")


# Claims the chat for one edit, so two edits cannot run at the same time.
def reserve_edit(edit: HistoricalEdit) -> HistoricalEdit:
    token = uuid4().hex
    try:
        _reserve_edit(store.firestore_db.transaction(), edit, token)
    except GoogleAPICallError as error:
        raise HTTPException(status_code=503, detail="Unable to start saving the edit. Please try again.") from error
    return replace(edit, claim_token=token)


# Writes the claim if the chat is unchanged and free. It ends after five minutes, so the chat
# recovers if the server stops before it saves a plan. It does not change the time limits of the AI
# or other services.
@firestore.transactional
def _reserve_edit(transaction: Any, edit: HistoricalEdit, token: str) -> None:
    chat = edit.state.chat_reference
    claim = _claim_reference(chat)
    chat_snapshot, claim_snapshot = store._read_together(transaction, chat, claim)
    data = chat_snapshot.to_dict() or {}
    store._validate_chat_owner(chat_data=data, uid=edit.state.uid)
    if data.get("pendingEdit") or store._read_context_revision(data) != edit.state.context_revision:
        raise HTTPException(status_code=409, detail="The conversation changed. Reopen it before editing.")
    current = claim_snapshot.to_dict() or {}
    now = datetime.now(timezone.utc)
    if current.get("expiresAt", now) > now:
        raise HTTPException(status_code=409, detail="Another edit is already being processed.")
    transaction.set(claim, {"token": token, "expiresAt": now + timedelta(minutes=5)})


# Removes the claim, but only if it still belongs to this edit.
@firestore.transactional
def _release_edit(transaction: Any, edit: HistoricalEdit) -> None:
    claim = _claim_reference(edit.state.chat_reference)
    value = claim.get(transaction=transaction).to_dict() or {}
    if value.get("token") == edit.claim_token:
        transaction.delete(claim)


# Gives the chat free after a failed edit. An error here is harmless, because the claim
# ends by itself.
def release_edit(edit: HistoricalEdit) -> None:
    try:
        _release_edit(store.firestore_db.transaction(), edit)
    except GoogleAPICallError:
        pass


# Creates the error for an old message whose original trip details are unknown.
def _unavailable_history() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail="This older message cannot be edited safely because its original trip details cannot be verified.",
    )


# Works out the trip details before an old message that has no checkpoint, from the receipt of the
# message before it. Older receipts do not hold the page position or selected results, so those are
# never guessed and the edit is refused instead.
def _legacy_checkpoint(
    state: store.ConversationState, request: ConversationTurnRequest, message: dict[str, Any],
) -> dict[str, Any]:
    sequence = request.traveller_message_sequence
    if sequence == 0:
        return store.turn_checkpoint(replace(state, context=TravelContext()), request, None)
    previous_revision = message.get("contextRevision")
    if type(previous_revision) is not int or previous_revision < 0:
        raise _unavailable_history()
    if message.get("deliveryStatus") == "delivered":
        previous_revision -= 1
    if previous_revision < 0:
        raise _unavailable_history()
    if previous_revision == 0:
        return store.turn_checkpoint(replace(state, context=TravelContext()), request, None)

    chat = state.chat_reference
    receipts = list(chat.collection("requests").where(
        filter=FieldFilter("contextRevision", "==", previous_revision),
    ).limit(2).stream())
    if len(receipts) != 1:
        raise _unavailable_history()
    saved = receipts[0].to_dict() or {}
    old_sequence = saved.get("travellerMessageSequence")
    if type(old_sequence) is not int or old_sequence >= sequence:
        raise _unavailable_history()
    try:
        previous = ConversationTurnResponse.model_validate(saved.get("response"))
    except ValidationError as error:
        raise _unavailable_history() from error
    if (
        previous.context_revision != previous_revision
        or previous.chat_id != request.chat_id
        or previous.request_id != receipts[0].id
    ):
        raise _unavailable_history()
    for assistant in previous.assistant_messages:
        if assistant.sequence >= sequence:
            raise _unavailable_history()
        doc = chat.collection("messages").document(assistant.id).get().to_dict() or {}
        if doc.get("requestId") != previous.request_id or doc.get("sequence") != assistant.sequence:
            raise _unavailable_history()

    prefix = chat.collection("messages").where(filter=FieldFilter("sequence", "<", sequence))
    for document in prefix.select(["data.recommendationGroups", "data.routeOverrun"]).stream():
        data = (document.to_dict() or {}).get("data") or {}
        if data.get("recommendationGroups") or data.get("routeOverrun"):
            raise _unavailable_history()
    return store.turn_checkpoint(replace(state, context=previous.context), request, None)


# Finds the trip details that applied when a message failed, so it can be edited like any other.
def _undelivered_checkpoint(
    state: store.ConversationState, request: ConversationTurnRequest,
) -> dict[str, Any] | None:
    """The trip as it stood when a message failed. A failed message changed nothing, so
    this is the state before the next processed message, or the current one."""
    chat = state.chat_reference
    following = list(chat.collection("requests").where(
        filter=FieldFilter("travellerMessageSequence", ">", request.traveller_message_sequence),
    ).order_by("travellerMessageSequence").limit(1).stream())
    if following:
        saved = chat.collection("turnCheckpoints").document(following[0].id).get().to_dict()
        if saved is None:
            return None
    else:
        saved = {"context": state.context.model_dump(mode="json", by_alias=True),
                 "pages": strip_retired_card_data(store.load_saved_pages(state))}
    return {**saved, "travellerMessageId": request.traveller_message_id,
            "travellerMessageSequence": request.traveller_message_sequence}


# Checks that the message may be edited and loads the trip as it was before it. The reads run
# together because none depends on another. The ordering fields are checked first, because Firestore
# leaves documents without them out of range queries and the cleanup would silently skip them.
def prepare_historical_edit(*, uid: str, request: ConversationTurnRequest) -> HistoricalEdit:
    try:
        state = store.load_conversation_state(uid=uid, request=request)
        chat = state.chat_reference
        target = state.turn_reads[0].result()
        if not target.exists:
            raise HTTPException(status_code=404, detail="The traveller message was not found.")
        message = target.to_dict() or {}
        store._validate_traveller_message_data(message_data=message, request=request)
        if message.get("type") != "text":
            raise HTTPException(status_code=409, detail="Only traveller text messages can be edited.")
        if message.get("text") == request.text:
            raise HTTPException(status_code=422, detail="Enter replacement text to save an edit.")
        sequence = request.traveller_message_sequence
        ordering = (
            ("messages", "sequence"),
            ("requests", "travellerMessageSequence"),
            ("turnCheckpoints", "travellerMessageSequence"),
        )
        scans = [store._reads.submit(lambda query: list(query.stream()), chat.collection(collection).select([field]))
                 for collection, field in ordering]
        checkpoint_read = (
            store._reads.submit(chat.collection("turnCheckpoints").document(message["requestId"]).get)
            if isinstance(message.get("requestId"), str) else None
        )
        for (collection, field), scan in zip(ordering, scans):
            for document in scan.result():
                order = (document.to_dict() or {}).get(field)
                if type(order) is not int or order < 0:
                    raise _unavailable_history()
                if collection == "messages" and order == sequence and document.id != target.id:
                    raise _unavailable_history()
        checkpoint = checkpoint_read.result().to_dict() if checkpoint_read is not None else None
        if checkpoint is None and message.get("deliveryStatus") != "delivered":
            checkpoint = _undelivered_checkpoint(state, request)
        if checkpoint is None:
            checkpoint = _legacy_checkpoint(state, request, message)
        if (checkpoint.get("travellerMessageId") != target.id
                or checkpoint.get("travellerMessageSequence") != sequence):
            raise _unavailable_history()
        try:
            context = TravelContext.model_validate(checkpoint["context"])
        except (KeyError, ValidationError) as error:
            raise _unavailable_history() from error
        pages = checkpoint.get("pages")
        groups: list[dict] = []
        if pages is not None:
            source = chat.collection("messages").document(pages["assistantMessageId"]).get().to_dict() or {}
            source_sequence = source.get("sequence")
            if type(source_sequence) is not int or source_sequence >= sequence:
                raise _unavailable_history()
            saved_groups = (source.get("data") or {}).get("recommendationGroups")
            if not matches_pool(pages, saved_groups):
                raise _unavailable_history()
            pages = restore_page_context(pages, context, checkpoint["context"])
            if pages is not None:
                groups = strip_retired_card_data(saved_groups)
        checkpoint = {**checkpoint, "context": context.model_dump(by_alias=True, mode="json"), "pages": pages}
        state = replace(state, context=context, historical_pages=(pages, groups))
        return HistoricalEdit(state, target.update_time, checkpoint)
    except GoogleAPICallError as error:
        raise HTTPException(status_code=503, detail="Unable to read the conversation at this time.") from error


# Saves the edited reply and finishes the cleanup. Sending the same edit twice returns
# the first result.
def persist_historical_edit(
    edit: HistoricalEdit,
    request: ConversationTurnRequest,
    response: ConversationTurnResponse,
    pages: tuple[dict | None, dict] | None = None,
) -> ConversationTurnResponse:
    store._validate_response_matches_request(request=request, response=response)
    if response.context_revision != edit.state.context_revision + 1:
        raise ValueError("An edit must advance the conversation revision.")
    response = response.model_copy(update={"suggested_chat_title": None})
    try:
        previous = _begin_edit(store.firestore_db.transaction(), edit, request, response, pages)
        if previous is not None:
            return previous
        resume_pending_edit(uid=edit.state.uid, chat_id=request.chat_id)
        saved = store.get_processed_response(uid=edit.state.uid, request=request)
        if saved is None:
            raise HTTPException(status_code=409, detail="The conversation changed after the edit.")
        return saved
    except GoogleAPICallError as error:
        raise HTTPException(status_code=503, detail="Unable to finish saving the edit. Reopen the chat to retry.") from error


# Saves the whole plan and locks the chat before anything is deleted, so the server can resume
# after an interruption.
@firestore.transactional
def _begin_edit(transaction: Any, edit: HistoricalEdit, request: ConversationTurnRequest,
                response: ConversationTurnResponse, pages: tuple[dict | None, dict] | None,
                ) -> ConversationTurnResponse | None:
    state = edit.state
    chat = state.chat_reference
    snapshot, receipt, target, claim_snapshot = store._read_together(
        transaction, chat, chat.collection("requests").document(request.request_id),
        _message(chat, request), _claim_reference(chat),
    )
    if not snapshot.exists:
        raise HTTPException(status_code=404, detail="The conversation was not found.")
    data = snapshot.to_dict() or {}
    store._validate_chat_owner(chat_data=data, uid=state.uid)
    if receipt.exists:
        return store._read_stored_response(request_data=receipt.to_dict(), request=request)
    if data.get("pendingEdit") == request.request_id:
        journal = chat.collection("editJournal").document(request.request_id).get(transaction=transaction)
        _require_same_edit(journal.to_dict() or {}, request)
        return None
    claim = claim_snapshot.to_dict() or {}
    if (data.get("pendingEdit") or store._read_context_revision(data) != request.expected_context_revision
            or data.get("lastSequence") != state.chat_data.get("lastSequence")
            or data.get("lastTurnId") != state.chat_data.get("lastTurnId")
            or target.update_time != edit.message_update_time
            or not edit.claim_token or claim.get("token") != edit.claim_token):
        raise HTTPException(status_code=409, detail="The conversation changed. Reopen it before editing.")
    journal = chat.collection("editJournal").document(request.request_id)
    transaction.create(journal, {
        "request": request.model_dump(mode="json", by_alias=True),
        "response": response.model_dump(mode="json", by_alias=True),
    })
    transaction.create(journal.collection("state").document("checkpoint"), edit.checkpoint)
    transaction.create(journal.collection("state").document("pages"), {
        "value": pages[1] if pages is not None else edit.checkpoint.get("pages"),
    })
    transaction.update(chat, {"pendingEdit": request.request_id})
    return None


# Refuses to continue when the unfinished edit is a different one.
def _require_same_edit(journal: dict[str, Any], request: ConversationTurnRequest) -> None:
    saved = ConversationTurnRequest.model_validate(journal.get("request"))
    if (saved.request_id, saved.turn_id, saved.text, saved.traveller_message_id,
        saved.traveller_message_sequence, saved.expected_context_revision) != (
        request.request_id, request.turn_id, request.text, request.traveller_message_id,
        request.traveller_message_sequence, request.expected_context_revision,
    ):
        raise HTTPException(status_code=409, detail="The conversation changed. Reopen it before editing.")


# Finishes an interrupted edit in small steps. If a step is too large for Firestore, it is halved
# and tried again.
def resume_pending_edit(
    *, uid: str, chat_id: str, matching_request: ConversationTurnRequest | None = None,
) -> None:
    chat = _chat(uid, chat_id)
    try:
        snapshot = chat.get()
        if not snapshot.exists:
            raise HTTPException(status_code=404, detail="The conversation was not found.")
        data = snapshot.to_dict() or {}
        store._validate_chat_owner(chat_data=data, uid=uid)
        pending = data.get("pendingEdit")
        if not pending:
            return
        journal = chat.collection("editJournal").document(pending)
        if matching_request is not None and matching_request.request_id == pending:
            saved = journal.get().to_dict()
            if saved is not None:
                _require_same_edit(saved, matching_request)
        chunk = DELETE_CHUNK
        while True:
            try:
                finished = _finish_edit_chunk(store.firestore_db.transaction(), chat, journal, uid, chunk)
            except (ResourceExhausted, InvalidArgument):
                if chunk == 1:
                    raise
                chunk = max(1, chunk // 2)
                continue
            if finished:
                return
    except GoogleAPICallError as error:
        raise HTTPException(status_code=503, detail="Unable to finish saving the edit. Reopen the chat to retry.") from error


# Deletes one part of the replaced messages. When none are left, it saves the new text and reply and
# unlocks the chat.
@firestore.transactional
def _finish_edit_chunk(transaction: Any, chat: Any, journal: Any, uid: str, chunk: int) -> bool:
    chat_snapshot, plan_snapshot = store._read_together(transaction, chat, journal)
    data = chat_snapshot.to_dict() or {}
    store._validate_chat_owner(chat_data=data, uid=uid)
    if data.get("pendingEdit") != journal.id:
        return True
    plan = plan_snapshot.to_dict() or {}
    request = ConversationTurnRequest.model_validate(plan.get("request"))
    cut = request.traveller_message_sequence

    # Finds the next documents after the edited message that must be removed.
    def replaced(collection: tuple[str, str, str]) -> list[Any]:
        name, field, comparison = collection
        query = chat.collection(name).where(filter=FieldFilter(field, comparison, cut)).limit(chunk)
        return [document.reference for document in query.select([]).stream(transaction=transaction)]

    documents = [reference for found in store._reads.map(replaced, (
        ("messages", "sequence", ">"),
        ("requests", "travellerMessageSequence", ">="),
        ("turnCheckpoints", "travellerMessageSequence", ">="),
    )) for reference in found]
    if documents:
        for reference in documents[:chunk]:
            transaction.delete(reference)
        return False

    response = ConversationTurnResponse.model_validate(plan.get("response"))
    checkpoint = journal.collection("state").document("checkpoint")
    paging = journal.collection("state").document("pages")
    target = _message(chat, request)
    checkpoint_snapshot, paging_snapshot, target_snapshot = store._read_together(transaction, checkpoint, paging, target)
    saved_checkpoint = checkpoint_snapshot.to_dict()
    saved_pages = paging_snapshot.get("value")
    original = target_snapshot.to_dict() or {}
    store._validate_traveller_message_data(message_data=original, request=request)
    previous_edits = original.get("editCount", 0)
    transaction.update(target, {
        "text": request.text, "turnId": request.turn_id, "requestId": request.request_id,
        "editedAt": firestore.SERVER_TIMESTAMP, "editCount": previous_edits + 1 if type(previous_edits) is int else 1,
        "deliveryStatus": "delivered", "contextRevision": response.context_revision,
    })
    assistant_ids = []
    for message in response.assistant_messages:
        assistant_ids.append(message.id)
        transaction.create(chat.collection("messages").document(message.id), {
            "turnId": response.turn_id, "sequence": message.sequence, "author": "assistant",
            "type": message.type.value, "origin": "backend", "text": message.text,
            "createdAt": message.created_at or response.created_at, "editedAt": None,
            "deliveryStatus": "delivered", "data": message.data, "requestId": request.request_id,
            "contextRevision": response.context_revision,
        })
    last = response.assistant_messages[-1]
    transaction.update(chat, {
        "pendingEdit": firestore.DELETE_FIELD, "contextRevision": response.context_revision,
        "travelContext": response.context.model_dump(mode="json", by_alias=True),
        "nextAction": response.next_action.value, "lastTurnId": request.turn_id,
        "lastProcessedRequestId": request.request_id, "lastMessageText": last.text,
        "requestProgress": response.next_action.value if response.next_action.value != "none" else "answered",
        "activeRequest": firestore.DELETE_FIELD,
        "lastSequence": last.sequence, "lastMessageAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    })
    page_ref = store._pages_reference(uid, request.chat_id)
    if saved_pages is None:
        transaction.delete(page_ref)
    else:
        transaction.set(page_ref, strip_retired_card_data(saved_pages))
    transaction.create(chat.collection("requests").document(request.request_id), {
        "uid": uid, "chatId": request.chat_id, "requestId": request.request_id,
        "operation": request.operation.value, "turnId": request.turn_id,
        "travellerMessageId": request.traveller_message_id, "travellerMessageSequence": cut,
        "contextRevision": response.context_revision, "assistantMessageIds": assistant_ids,
        "replacementDigest": sha256(request.text.encode()).hexdigest(),
        "createdAt": firestore.SERVER_TIMESTAMP, "response": response.model_dump(by_alias=True, mode="json"),
    })
    transaction.create(chat.collection("turnCheckpoints").document(request.request_id), saved_checkpoint)
    transaction.delete(checkpoint)
    transaction.delete(paging)
    transaction.delete(journal)
    return True
