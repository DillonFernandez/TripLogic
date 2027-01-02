"""Lets the traveller share choices, stop sharing and say whether the places of a trip suit them."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from google.api_core.exceptions import GoogleAPICallError
from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError, model_validator

from app.auth import get_current_user
from app.conversation_models import Identifier, TravelContext, TravelContextStage
from app.conversation_recommendation_pages import matches_pool
from app.conversation_store import _pages_reference
from app.firebase import firestore_db
from app.shared_choice_store import described_lists, next_question, save_answer, save_rating, takes_part

router = APIRouter(prefix="/shared-choices")
Owner = Annotated[dict[str, Any], Depends(get_current_user)]


class SharedChoiceChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["share", "rate"]
    chatId: Identifier
    enabled: StrictBool | None = None
    rating: Literal["up", "down", "skip"] | None = None

    # Checks that each action has exactly the value it needs.
    @model_validator(mode="after")
    def validate_arguments(self):
        if (self.enabled is not None, self.rating is not None) != (self.action == "share", self.action == "rate"):
            raise ValueError("Invalid change to the shared choices.")
        return self


# Loads a chat of the signed-in traveller with a finished itinerary, or returns nothing. A trip that has
# already started asks for its time again after a message, but its itinerary still counts.
def _finished_trip(uid: str, chat_id: str) -> TravelContext | None:
    chat = firestore_db.collection("users").document(uid).collection("chats").document(chat_id).get().to_dict() or {}
    if "deletedAt" in chat or not isinstance(chat.get("travelContext"), dict):
        return None
    try:
        context = TravelContext.model_validate(chat["travelContext"])
    except ValidationError:
        return None
    finished = context.stage is TravelContextStage.COMPLETED or context.awaiting_trip_decision
    return context if finished else None


# Describes the choices already made in a chat, so that the trip on screen is included when the
# traveller agrees.
def _lists_of_trip(uid: str, chat_id: str, context: TravelContext) -> dict[str, dict]:
    pages = _pages_reference(uid, chat_id).get().to_dict()
    if not pages:
        return {}
    message = (firestore_db.collection("users").document(uid).collection("chats").document(chat_id)
               .collection("messages").document(pages["assistantMessageId"]).get().to_dict() or {})
    groups = (message.get("data") or {}).get("recommendationGroups")
    return described_lists(chat_id, context, pages, pages, groups) if matches_pool(pages, groups) else {}


# Tells the app what to ask once a trip is settled.
@router.get("")
def get_question(user: Owner, chat_id: Annotated[Identifier, Query(alias="chatId")]):
    try:
        ask = (next_question(firestore_db, user["uid"], chat_id)
               if takes_part(user["uid"]) and _finished_trip(user["uid"], chat_id) else None)
    except GoogleAPICallError as exc:
        raise HTTPException(503, "Shared choices could not be loaded.") from exc
    return {"ask": ask}


# Saves the answer to one of these questions.
@router.post("")
def change_shared_choices(change: SharedChoiceChange, user: Owner):
    uid = user["uid"]
    if not takes_part(uid):
        raise HTTPException(403, "This account cannot share choices.")
    try:
        trip = _finished_trip(uid, change.chatId)
        if trip is None:
            raise HTTPException(404, "The trip was not found.")
        if change.action == "rate":
            return {"saved": save_rating(firestore_db, uid, change.chatId, change.rating)}
        lists = _lists_of_trip(uid, change.chatId, trip) if change.enabled else {}
        save_answer(firestore_db, uid, change.enabled, chat_id=change.chatId, lists=lists)
        return {"saved": True}
    except GoogleAPICallError as exc:
        raise HTTPException(503, "Your answer could not be saved.") from exc
