"""Reads and saves chats, messages and replies in Firestore."""

from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from time import sleep
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, status
from google.api_core.exceptions import (
    Aborted,
    FailedPrecondition,
    GoogleAPICallError,
    NotFound,
)
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import ValidationError

from app.conversation_models import (
    ConversationTurnOperation,
    ConversationTurnRequest,
    ConversationTurnResponse,
    TravelContext,
)
from app.firebase import firestore_db
from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_recommendation_pages import context_key, matches_pool, restore_page_context
from app.conversation_legacy_fields import strip_retired_card_data
from app.conversation_titles import needs_title
from app.traveller_preference_store import read_preferences, stage_learning


RECENT_MESSAGE_LIMIT = 40
TITLE_SAVE_ATTEMPTS = 5
_reads = ThreadPoolExecutor(max_workers=32, thread_name_prefix="conversation-read")


@dataclass(frozen=True, slots=True)
class ConversationState:
    uid: str
    chat_id: str
    chat_reference: Any
    chat_data: dict[str, Any]
    context_revision: int
    context: TravelContext
    recent_messages: tuple[str, ...]
    historical_pages: tuple[dict | None, list[dict]] | None = None
    checkpoint_pages: dict | None = None
    saved_cards: Future | None = None
    traveller_preferences: dict | None = None
    execution_token: str | None = None
    turn_reads: tuple[Future, Future] | None = None


# Reads several documents in one step and returns them in the order asked for.
def _read_together(transaction: Any, *references: Any) -> list[Any]:
    found = {snapshot.reference.path: snapshot for snapshot in transaction.get_all(list(references))}
    return [found[reference.path] for reference in references]


class ConversationInProgress(HTTPException):
    # Creates the error for a message that is already being processed.
    def __init__(self):
        super().__init__(409, "This request is already processing. Check the saved conversation for its result.")


_INTERRUPTED_REQUEST = "This request was interrupted. Your trip is saved. Send a new message if you want to try again."


class ConversationExecutionInterrupted(HTTPException):
    # Creates the error for a message that was interrupted. It is not started again, because
    # services may already have been called.
    def __init__(self):
        super().__init__(409, _INTERRUPTED_REQUEST)


# Claims the message for this request, or returns the saved reply if it is already finished. An
# expired claim ends the message as failed instead of repeating calls to other services.
@firestore.transactional
def _reserve_execution(transaction, state, request):
    chat = state.chat_reference
    chat_snapshot, receipt, loading = _read_together(
        transaction, chat, chat.collection("requests").document(request.request_id), _loading_reference(chat, request),
    )
    data = chat_snapshot.to_dict() or {}
    _validate_chat_owner(chat_data=data, uid=state.uid)
    if receipt.exists:
        return _read_stored_response(request_data=receipt.to_dict() or {}, request=request)
    pending = loading.to_dict() or {}
    if (data.get("pendingEdit") or data.get("lastTurnId") != request.turn_id
            or _read_context_revision(data) != request.expected_context_revision
            or pending.get("requestId") != request.request_id or pending.get("type") != "loading"):
        raise ConversationInProgress()
    active = data.get("activeRequest") or {}
    now = datetime.now(timezone.utc)
    expiry = active.get("leaseUntil")
    if active.get("id") == request.request_id:
        if isinstance(expiry, datetime) and expiry > now:
            raise ConversationInProgress()
        traveller = chat.collection("messages").document(request.traveller_message_id)
        _validate_traveller_message_data(message_data=traveller.get(transaction=transaction).to_dict() or {}, request=request)
        _write_failed_turn(transaction, chat, data, traveller, _loading_reference(chat, request), request,
                           _INTERRUPTED_REQUEST)
        return None
    token = uuid4().hex
    transaction.update(chat, {
        "activeRequest": {"id": request.request_id, "token": token, "leaseUntil": now + timedelta(minutes=5)},
        "requestProgress": "processing",
    })
    return token


# Claims the message and reports an interrupted one to the app.
def reserve_execution(state, request):
    result = _reserve_execution(firestore_db.transaction(), state, request)
    if result is None:
        raise ConversationExecutionInterrupted()
    return result


# Returns the saved reply if this request was already answered, after checking that the chat belongs
# to the traveller.
def get_processed_response(
    *,
    uid: str,
    request: ConversationTurnRequest,
) -> ConversationTurnResponse | None:
    chat_reference = (
        firestore_db.collection("users")
        .document(uid)
        .collection("chats")
        .document(request.chat_id)
    )

    request_reference = chat_reference.collection("requests").document(
        request.request_id
    )

    try:
        request_read = _reads.submit(request_reference.get)
        chat_snapshot = chat_reference.get()
        request_snapshot = request_read.result()
    except GoogleAPICallError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read the conversation at this time.",
        ) from error

    if not chat_snapshot.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The conversation was not found.",
        )

    _validate_chat_owner(
        chat_data=chat_snapshot.to_dict() or {},
        uid=uid,
    )
    if (chat_snapshot.to_dict() or {}).get("pendingEdit"):
        raise HTTPException(status_code=409, detail="A conversation edit is being saved.")

    if not request_snapshot.exists:
        return None

    return _read_stored_response(
        request_data=request_snapshot.to_dict() or {},
        request=request,
    )


# Loads the trip with everything the message may need. The reads do not depend on each other, so
# they share one round trip. Most messages after a search need its cards, so those are loaded early.
def load_conversation_state(
    *,
    uid: str,
    request: ConversationTurnRequest,
) -> ConversationState:
    chat_reference = (
        firestore_db.collection("users")
        .document(uid)
        .collection("chats")
        .document(request.chat_id)
    )

    messages = chat_reference.collection("messages")
    turn_reads = (
        _reads.submit(messages.document(request.traveller_message_id).get),
        _reads.submit(_loading_reference(chat_reference, request).get),
    )
    pages_read = _reads.submit(lambda: _pages_reference(uid, request.chat_id).get().to_dict())
    preferences_read = _reads.submit(read_preferences, firestore_db, uid)
    messages_read = _reads.submit(
        _load_recent_messages,
        chat_reference=chat_reference,
        current_sequence=request.traveller_message_sequence,
    )

    try:
        chat_snapshot = chat_reference.get()
    except GoogleAPICallError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read the conversation at this time.",
        ) from error

    if not chat_snapshot.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The conversation was not found.",
        )

    chat_data = chat_snapshot.to_dict() or {}

    _validate_chat_owner(
        chat_data=chat_data,
        uid=uid,
    )
    if chat_data.get("pendingEdit"):
        raise HTTPException(status_code=409, detail="A conversation edit is being saved.")

    context_revision = _read_context_revision(chat_data)

    if request.expected_context_revision != context_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The conversation changed before this message was processed. "
                "Reload the latest chat and try again."
            ),
        )

    context = _read_travel_context(
        chat_data,
        context_revision=context_revision,
    )

    recent_messages = messages_read.result()
    try:
        checkpoint_pages = pages_read.result()
    except GoogleAPICallError as error:
        raise HTTPException(status_code=503, detail="Unable to read the conversation at this time.") from error
    saved_cards = _reads.submit(messages.document(checkpoint_pages["assistantMessageId"]).get) if checkpoint_pages else None

    try:
        traveller_preferences = preferences_read.result()
    except GoogleAPICallError:
        traveller_preferences = None

    return ConversationState(
        uid=uid,
        chat_id=request.chat_id,
        chat_reference=chat_reference,
        chat_data=chat_data,
        context_revision=context_revision,
        context=context,
        recent_messages=recent_messages,
        checkpoint_pages=checkpoint_pages,
        saved_cards=saved_cards,
        traveller_preferences=traveller_preferences,
        turn_reads=turn_reads,
    )


# Loads the latest messages before this one. Only the text fields are read, because cards make
# the documents large.
def _load_recent_messages(
    *,
    chat_reference: Any,
    current_sequence: int,
) -> tuple[str, ...]:
    try:
        snapshots = (
            chat_reference.collection("messages")
            .select(["sequence", "text", "author", "type", "deliveryStatus"])
            .where(filter=FieldFilter("sequence", "<", current_sequence))
            .order_by(
                "sequence",
                direction=firestore.Query.DESCENDING,
            )
            .limit(RECENT_MESSAGE_LIMIT)
            .stream()
        )
    except GoogleAPICallError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to load recent conversation messages.",
        ) from error

    collected_messages: list[tuple[int, str]] = []

    try:
        for snapshot in snapshots:
            message_data = snapshot.to_dict() or {}

            sequence = message_data.get("sequence")
            text = message_data.get("text")
            author = message_data.get("author")
            if message_data.get("type") in {"loading", "error"} or message_data.get("deliveryStatus") == "failed":
                continue
            if author == "traveller" and message_data.get("deliveryStatus") == "pending":
                continue

            if (
                isinstance(sequence, bool)
                or not isinstance(sequence, int)
                or sequence >= current_sequence
            ):
                continue

            if not isinstance(text, str) or not text.strip():
                continue

            speaker = "Traveller" if author == "traveller" else "Assistant"

            collected_messages.append(
                (
                    sequence,
                    f"{speaker}: {text.strip()}",
                )
            )
    except GoogleAPICallError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to load recent conversation messages.",
        ) from error

    collected_messages.sort(key=lambda item: item[0])

    return tuple(text for _, text in collected_messages)


# Checks that the message is saved and matches the request. A request that already ended with an
# error is not run again.
def validate_traveller_message(
    *,
    state: ConversationState,
    request: ConversationTurnRequest,
) -> dict[str, Any]:
    message_reference = state.chat_reference.collection("messages").document(
        request.traveller_message_id
    )

    message_read, loading_read = state.turn_reads or (None, None)

    try:
        message_snapshot = message_read.result() if message_read else message_reference.get()
    except GoogleAPICallError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read the traveller message at this time.",
        ) from error

    if not message_snapshot.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The traveller message was not found.",
        )

    message_data = message_snapshot.to_dict() or {}

    _validate_traveller_message_data(
        message_data=message_data,
        request=request,
    )
    if message_data.get("requestId") == request.request_id:
        try:
            outcome = loading_read.result() if loading_read else _loading_reference(state.chat_reference, request).get()
        except GoogleAPICallError as error:
            raise HTTPException(status_code=503, detail="Unable to read the conversation at this time.") from error
        if outcome.exists and (outcome.to_dict() or {}).get("type") == "error":
            raise HTTPException(status_code=409, detail="This request already ended. Send a new message.")

    return message_data


# Points to the placeholder that shows the app is working on a message.
def _loading_reference(chat: Any, request: ConversationTurnRequest) -> Any:
    return chat.collection("messages").document(f"loading_{request.traveller_message_id}")


# Saves an error in the chat when a new message fails.
def persist_conversation_failure(*, uid: str, request: ConversationTurnRequest, status_code: int) -> None:
    if request.operation is not ConversationTurnOperation.SEND_MESSAGE:
        return
    chat = firestore_db.collection("users").document(uid).collection("chats").document(request.chat_id)
    _persist_failure_transaction(firestore_db.transaction(), chat, uid, request, status_code)


# Replaces the placeholder with the error, unless the reply was saved in the meantime or an
# edit is running.
@firestore.transactional
def _persist_failure_transaction(transaction: Any, chat: Any, uid: str,
                                 request: ConversationTurnRequest, status_code: int) -> None:
    traveller = chat.collection("messages").document(request.traveller_message_id)
    loading = _loading_reference(chat, request)
    processed = chat.collection("requests").document(request.request_id)
    chat_snapshot = chat.get(transaction=transaction)
    if not chat_snapshot.exists:
        return
    chat_data = chat_snapshot.to_dict() or {}
    _validate_chat_owner(chat_data=chat_data, uid=uid)
    if chat_data.get("pendingEdit"):
        return
    active = chat_data.get("activeRequest") or {}
    if active.get("id") == request.request_id and active.get("token") != request._execution_token:
        return
    if processed.get(transaction=transaction).exists:
        return
    traveller_data = traveller.get(transaction=transaction).to_dict() or {}
    loading_data = loading.get(transaction=transaction).to_dict() or {}
    if (
        traveller_data.get("requestId") != request.request_id
        or loading_data.get("type") != "loading"
        or loading_data.get("requestId") != request.request_id
        or loading_data.get("turnId") != request.turn_id
        or loading_data.get("sequence") != request.traveller_message_sequence + 1
    ):
        return
    _validate_traveller_message_data(message_data=traveller_data, request=request)
    text = {
        409: "This request was superseded by another update. Reopen the chat to continue.",
        422: "Trip Logic could not process these details. Please check them and try again.",
        504: "Trip Logic could not complete this request in time. Please try again.",
    }.get(status_code, "Trip Logic could not complete this request. Please try again.")
    _write_failed_turn(transaction, chat, chat_data, traveller, loading, request, text)


# Writes the error message and marks the traveller's message as failed. The chat list changes only
# if this is still the latest message.
def _write_failed_turn(transaction, chat, chat_data, traveller, loading, request, text):
    created_at = datetime.now(timezone.utc)
    transaction.update(traveller, {"deliveryStatus": "failed"})
    transaction.set(loading, {
        "turnId": request.turn_id,
        "sequence": request.traveller_message_sequence + 1,
        "author": "assistant",
        "type": "error",
        "origin": "backend",
        "text": text,
        "createdAt": created_at,
        "deliveryStatus": "delivered",
        "requestId": request.request_id,
        "contextRevision": _read_context_revision(chat_data),
    })
    if chat_data.get("lastTurnId") == request.turn_id:
        transaction.update(chat, {
            "lastMessageText": text, "lastMessageAt": created_at, "updatedAt": created_at,
            "lastProcessedRequestId": request.request_id, "requestProgress": "failed",
            "activeRequest": firestore.DELETE_FIELD,
        })


# Points to the saved cards of this chat.
def _recommendation_pages_reference(state: ConversationState) -> Any:
    return _pages_reference(state.uid, state.chat_id)


# Points to the saved cards under a hashed name. The collection is outside the data the app
# can read directly.
def _pages_reference(uid: str, chat_id: str) -> Any:
    key = sha256(f"{uid}/{chat_id}".encode()).hexdigest()
    return firestore_db.collection("conversationRecommendationPages").document(key)


# Deletes a chat with its messages and saved cards. It can be repeated safely if it was interrupted.
def delete_conversation(*, uid: str, chat_id: str) -> None:
    chat = firestore_db.collection("users").document(uid).collection("chats").document(chat_id)
    try:
        if not _retire_chat(firestore_db.transaction(), chat, uid):
            return
        for collection in chat.collections():
            firestore_db.recursive_delete(collection)
        _pages_reference(uid, chat_id).delete()
    except GoogleAPICallError as error:
        raise HTTPException(status_code=503, detail="Unable to delete the conversation. Please retry.") from error


# Replaces the chat with an empty marker. This stops the chat ID from being used again while a
# message is still running, and without updatedAt the chat also leaves the list.
@firestore.transactional
def _retire_chat(transaction: Any, chat: Any, uid: str) -> bool:
    snapshot = chat.get(transaction=transaction)
    if not snapshot.exists:
        return False
    data = snapshot.to_dict() or {}
    if "deletedAt" not in data:
        _validate_chat_owner(chat_data=data, uid=uid)
        if data.get("pendingEdit"):
            raise HTTPException(status_code=409, detail="Finish saving the edit before deleting this chat.")
        transaction.set(chat, {"uid": uid, "deletedAt": firestore.SERVER_TIMESTAMP})
    return True


# Loads the saved cards directly from Firestore.
def load_saved_pages(state: ConversationState) -> dict | None:
    return _recommendation_pages_reference(state).get().to_dict()


# Returns the saved cards if they still fit the trip and are unchanged.
def load_recommendation_pages(state: ConversationState) -> tuple[dict, list[dict]] | None:
    if state.historical_pages is not None:
        paging, groups = state.historical_pages
        return (paging, groups) if paging is not None else None
    if not state.checkpoint_pages or state.saved_cards is None:
        return None
    paging = deepcopy(state.checkpoint_pages)
    restored = restore_page_context(paging, state.context, state.chat_data.get("travelContext"))
    if restored is None:
        return None
    try:
        source = state.saved_cards.result().to_dict() or {}
        groups = (source.get("data") or {}).get("recommendationGroups")
        if matches_pool(paging, groups):
            return restored, strip_retired_card_data(groups)
    except GoogleAPICallError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to read saved recommendations at this time.",
        ) from error
    return None


# Saves the reply and turns database errors into messages the app understands.
def persist_conversation_response(
    *,
    state: ConversationState,
    request: ConversationTurnRequest,
    response: ConversationTurnResponse,
    recommendation_pages: tuple[dict | None, dict] | None = None,
    learning_events: list | None = None,
) -> ConversationTurnResponse:
    _validate_response_matches_request(
        request=request,
        response=response,
    )

    transaction = firestore_db.transaction()

    try:
        return _persist_response_transaction(
            transaction,
            state,
            request,
            response,
            recommendation_pages,
            learning_events,
        )
    except HTTPException:
        raise
    except Aborted as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The conversation changed while the response was being saved. "
                "Reload the latest chat and try again."
            ),
        ) from error
    except GoogleAPICallError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to save the conversation at this time.",
        ) from error


# Saves the reply, the trip and the cards in one step, so a chat never holds only half of them.
# Firestore requires all reads before the first write. A repeated request is recognised before the
# revision is compared, because its first run has already raised it.
@firestore.transactional
def _persist_response_transaction(
    transaction: Any,
    state: ConversationState,
    request: ConversationTurnRequest,
    response: ConversationTurnResponse,
    recommendation_pages: tuple[dict | None, dict] | None = None,
    learning_events: list | None = None,
) -> ConversationTurnResponse:
    chat_reference = state.chat_reference

    message_reference = chat_reference.collection("messages").document(
        request.traveller_message_id
    )

    request_reference = chat_reference.collection("requests").document(
        request.request_id
    )

    loading_reference = _loading_reference(chat_reference, request)
    pages_reference = _recommendation_pages_reference(state)
    current_pages = state.checkpoint_pages
    chat_snapshot, message_snapshot, request_snapshot, loading_snapshot, pages_snapshot = _read_together(
        transaction, chat_reference, message_reference, request_reference, loading_reference, pages_reference,
    )

    if not chat_snapshot.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The conversation was not found.",
        )

    chat_data = chat_snapshot.to_dict() or {}

    _validate_chat_owner(
        chat_data=chat_data,
        uid=state.uid,
    )
    if chat_data.get("pendingEdit"):
        raise HTTPException(status_code=409, detail="A conversation edit is being saved.")

    if request_snapshot.exists:
        return _read_stored_response(
            request_data=request_snapshot.to_dict() or {},
            request=request,
        )

    if state.execution_token is not None and (chat_data.get("activeRequest") or {}).get("token") != state.execution_token:
        raise ConversationInProgress()
    current_revision = _read_context_revision(chat_data)

    if current_revision != request.expected_context_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "The conversation changed before this response was saved. "
                "Reload the latest chat and try again."
            ),
        )

    if not message_snapshot.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The traveller message was not found.",
        )

    message_data = message_snapshot.to_dict() or {}

    _validate_traveller_message_data(
        message_data=message_data,
        request=request,
    )
    managed_turn = message_data.get("requestId") == request.request_id
    if managed_turn:
        pending = loading_snapshot.to_dict() or {}
        if (
            chat_data.get("lastTurnId") != request.turn_id
            or pending.get("requestId") != request.request_id
            or pending.get("turnId") != request.turn_id
            or pending.get("sequence") != request.traveller_message_sequence + 1
            or pending.get("type") != "loading"
        ):
            raise HTTPException(status_code=409, detail="This request is no longer current.")
    elif (
        request.operation is ConversationTurnOperation.SEND_MESSAGE
        and chat_data.get("lastTurnId") not in (None, request.turn_id)
    ):
        raise HTTPException(status_code=409, detail="This request is no longer current.")

    expected_response_revision = current_revision + 1

    if response.context_revision != expected_response_revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unable to save the conversation at this time.",
        )

    learning_update = None
    if learning_events and state.traveller_preferences is not None:
        learning_update = stage_learning(
            transaction, firestore_db, state.uid, state.traveller_preferences, learning_events,
        )
    if recommendation_pages is not None:
        previous_pages, updated_pages = recommendation_pages
        current_pages = pages_snapshot.to_dict()
        restored = (restore_page_context(current_pages, state.context, state.chat_data.get("travelContext"))
                    if current_pages is not None else None)
        if previous_pages is not None and current_pages != previous_pages and restored != previous_pages:
            raise HTTPException(status_code=409, detail="The saved recommendation page has changed.")
        if previous_pages is None and current_pages:
            updated_pages = {
                **updated_pages,
                "hasPreviousResults": True,
            }
        transaction.set(pages_reference, strip_retired_card_data(updated_pages))
    elif current_pages and current_pages.get("contextKey") != context_key(state.context):
        actual_pages = pages_snapshot.to_dict()
        if actual_pages == current_pages:
            restored = restore_page_context(current_pages, state.context, state.chat_data.get("travelContext"))
            if restored is not None:
                transaction.set(pages_reference, restored)

    if learning_update is not None:
        document, preferences = learning_update
        transaction.set(document, preferences)

    if managed_turn:
        transaction.set(
            chat_reference.collection("turnCheckpoints").document(request.request_id),
            turn_checkpoint(state, request, strip_retired_card_data(current_pages)),
        )

    response = response.model_copy(update={"suggested_chat_title": None})
    response_payload = response.model_dump(
        by_alias=True,
        mode="json",
    )
    if managed_turn:
        transaction.delete(loading_reference)

    transaction.update(
        message_reference,
        {
            "deliveryStatus": "delivered",
            "contextRevision": response.context_revision,
        },
    )

    assistant_message_ids: list[str] = []

    for assistant_message in response.assistant_messages:
        assistant_message_ids.append(assistant_message.id)

        assistant_reference = chat_reference.collection("messages").document(
            assistant_message.id
        )

        transaction.create(
            assistant_reference,
            {
                "turnId": response.turn_id,
                "sequence": assistant_message.sequence,
                "author": "assistant",
                "type": assistant_message.type.value,
                "origin": "backend",
                "text": assistant_message.text,
                "createdAt": (assistant_message.created_at or response.created_at),
                "editedAt": None,
                "deliveryStatus": "delivered",
                "data": assistant_message.data,
                "requestId": request.request_id,
                "contextRevision": (response.context_revision),
            },
        )

    final_assistant_message = response.assistant_messages[-1]

    chat_updates: dict[str, Any] = {
        "contextRevision": response.context_revision,
        "travelContext": response.context.model_dump(
            by_alias=True,
            mode="json",
        ),
        "nextAction": response.next_action.value,
        "lastTurnId": response.turn_id,
        "lastProcessedRequestId": request.request_id,
        "requestProgress": response.next_action.value if response.next_action.value != "none"
        else ("completed" if response.context.stage.value == "completed" else "answered"),
        "activeRequest": firestore.DELETE_FIELD,
        "lastMessageText": final_assistant_message.text,
        "lastMessageAt": response.created_at,
        "lastSequence": final_assistant_message.sequence,
        "updatedAt": response.created_at,
    }

    transaction.update(
        chat_reference,
        chat_updates,
    )

    transaction.create(
        request_reference,
        {
            "uid": state.uid,
            "chatId": request.chat_id,
            "requestId": request.request_id,
            "operation": request.operation.value,
            "turnId": request.turn_id,
            "travellerMessageId": (request.traveller_message_id),
            "travellerMessageSequence": (request.traveller_message_sequence),
            "contextRevision": response.context_revision,
            "assistantMessageIds": assistant_message_ids,
            "createdAt": response.created_at,
            "response": response_payload,
        },
    )

    return response


# Saves the generated title if the traveller has not chosen one. It uses no transaction, because
# that would lock the chat and hold up the reply being saved to it.
def save_generated_title(chat, title: str) -> bool:
    for attempt in range(TITLE_SAVE_ATTEMPTS):
        sleep(attempt * 0.25)
        snapshot = chat.get()
        data = snapshot.to_dict() or {}
        if data.get("deletedAt") is not None or not needs_title(data):
            return False
        try:
            chat.update({"title": title, "titleAutomaticallyAssigned": True},
                        option=firestore_db.write_option(last_update_time=snapshot.update_time))
            return True
        except (Aborted, FailedPrecondition, NotFound):
            continue
    raise TimeoutError("The chat kept changing while its title was being saved.")


# Returns the trip as it was before this message, so the message can be edited later.
def turn_checkpoint(
    state: ConversationState, request: ConversationTurnRequest, pages: dict | None,
) -> dict[str, Any]:
    return {
        "travellerMessageId": request.traveller_message_id,
        "travellerMessageSequence": request.traveller_message_sequence,
        "context": state.context.model_dump(mode="json", by_alias=True),
        "pages": pages,
    }


# Returns the saved reply of a repeated request. A request with the same ID but other
# content is refused.
def _read_stored_response(
    *,
    request_data: dict[str, Any],
    request: ConversationTurnRequest,
) -> ConversationTurnResponse:
    if (
        request_data.get("chatId") != request.chat_id
        or request_data.get("turnId") != request.turn_id
        or request_data.get("travellerMessageId") != request.traveller_message_id
        or request_data.get("operation") != request.operation.value
        or (request.operation is ConversationTurnOperation.EDIT_MESSAGE
            and request_data.get("replacementDigest") != sha256(request.text.encode()).hexdigest())
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This message changed. Reopen the chat and try again.",
        )

    raw_response = request_data.get("response")

    if not isinstance(raw_response, dict):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This saved conversation could not be read. Please start a new chat.",
        )

    try:
        return ConversationTurnResponse.model_validate(raw_response)
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=("This saved conversation could not be read. Please start a new chat."),
        ) from error


# Checks that the reply belongs to this request and that its messages follow the traveller's
# message without gaps.
def _validate_response_matches_request(
    *,
    request: ConversationTurnRequest,
    response: ConversationTurnResponse,
) -> None:
    if response.request_id != request.request_id:
        raise ValueError("response.requestId must match request.requestId")

    if response.chat_id != request.chat_id:
        raise ValueError("response.chatId must match request.chatId")

    if response.turn_id != request.turn_id:
        raise ValueError("response.turnId must match request.turnId")

    if response.accepted_traveller_message_id != request.traveller_message_id:
        raise ValueError(
            "response.acceptedTravellerMessageId must match "
            "request.travellerMessageId"
        )

    expected_sequences = list(
        range(
            request.traveller_message_sequence + 1,
            request.traveller_message_sequence + 1 + len(response.assistant_messages),
        )
    )

    actual_sequences = [message.sequence for message in response.assistant_messages]

    if actual_sequences != expected_sequences:
        raise ValueError(
            "assistant message sequences must be contiguous and begin "
            "immediately after the traveller message"
        )


# Refuses deleted chats and chats of other travellers.
def _validate_chat_owner(
    *,
    chat_data: dict[str, Any],
    uid: str,
) -> None:
    if "deletedAt" in chat_data:
        raise HTTPException(status_code=404, detail="The conversation was not found.")
    stored_uid = chat_data.get("uid")

    if stored_uid is not None and stored_uid != uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this conversation.",
        )


# Checks that the saved message is the one the app sent, including its position and text.
def _validate_traveller_message_data(
    *,
    message_data: dict[str, Any],
    request: ConversationTurnRequest,
) -> None:
    if message_data.get("author") != "traveller":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This message changed. Reopen the chat and try again.",
        )

    stored_sequence = message_data.get("sequence")

    if (
        isinstance(stored_sequence, bool)
        or not isinstance(stored_sequence, int)
        or stored_sequence < 0
    ):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This saved conversation could not be read. Please start a new chat.",
        )

    if stored_sequence != request.traveller_message_sequence:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This message changed. Reopen the chat and try again.",
        )

    if request.operation is ConversationTurnOperation.SEND_MESSAGE:
        stored_turn_id = message_data.get("turnId")
        stored_text = message_data.get("text")
        if message_data.get("requestId") not in (None, request.request_id):
            raise HTTPException(status_code=409, detail="This message changed. Reopen the chat and try again.")

        if stored_turn_id != request.turn_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This message changed. Reopen the chat and try again.",
            )

        if not isinstance(stored_text, str):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="This saved conversation could not be read. Please start a new chat.",
            )

        if stored_text.strip() != request.text.strip():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This message changed. Reopen the chat and try again.",
            )


# Returns the revision of the trip and reports a damaged value.
def _read_context_revision(
    chat_data: dict[str, Any],
) -> int:
    raw_revision = chat_data.get("contextRevision", 0)

    if (
        isinstance(raw_revision, bool)
        or not isinstance(raw_revision, int)
        or raw_revision < 0
    ):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This saved conversation could not be read. Please start a new chat.",
        )

    return raw_revision


# Reads the saved trip, or starts an empty one. Older chats could be confirmed with only part of a
# time window, so they stay readable and the rest is asked for later.
def _read_travel_context(
    chat_data: dict[str, Any],
    *,
    context_revision: int,
) -> TravelContext:
    raw_context = chat_data.get("travelContext")

    if raw_context is None:
        return TravelContext(
            revision=context_revision,
            missing_fields=[
                "requestedPlaces",
                "startingLocation",
                "tripPeriod",
            ],
        )

    if not isinstance(raw_context, dict):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This saved conversation could not be read. Please start a new chat.",
        )

    try:
        context = TravelContext.model_validate(raw_context)
    except ValidationError as error:
        legacy_discovery = (
            raw_context.get("isConfirmed", raw_context.get("is_confirmed", False))
            and not raw_context.get("requiresCompleteItinerary", raw_context.get("requires_complete_itinerary", False))
            and bool(raw_context.get("requestGroups", raw_context.get("request_groups")))
            and not (raw_context.get("tripStartDate", raw_context.get("trip_start_date"))
                     and raw_context.get("tripEndDate", raw_context.get("trip_end_date")))
            and any(raw_context.get(camel, raw_context.get(snake)) is not None for camel, snake in (
                ("tripStartDate", "trip_start_date"), ("tripEndDate", "trip_end_date"),
                ("dailyStartTime", "daily_start_time"), ("dailyEndTime", "daily_end_time"),
                ("availableTimeDescription", "available_time_description"),
            ))
        )
        if legacy_discovery:
            review = dict(raw_context)
            for key in ("isConfirmed", "is_confirmed", "confirmationSummary", "confirmation_summary"):
                review.pop(key, None)
            review.update(is_confirmed=False, stage="collecting", confirmation_summary=None)
            try:
                context = refresh_missing_fields(TravelContext.model_validate(review))
            except ValidationError:
                raise HTTPException(status_code=500, detail="This saved conversation could not be read. Please start a new chat.") from error
        else:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="This saved conversation could not be read. Please start a new chat.",
            ) from error

    if context.revision != context_revision:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="This saved conversation could not be read. Please start a new chat.",
        )

    return context
