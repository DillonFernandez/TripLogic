"""Saves each account's travel preferences in Firestore."""

from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from google.api_core.exceptions import GoogleAPICallError
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.auth import get_current_user
from app.conversation_scope import supported_planning_text
from app.firebase import firestore_db
from app.firestore_transactions import transactional
from app.shared_choice_store import save_answer, sharing, takes_part
from app.traveller_preferences import FACETS, activated, aggregate_events

router = APIRouter(prefix="/traveller-preferences")
Owner = Annotated[dict[str, Any], Depends(get_current_user)]


# Points to the saved preferences of an account.
def reference(db, uid):
    return db.collection("users").document(uid).collection("travelPreferences").document("current")


# Prepares a saved profile. Choices learned from an earlier place provider are set aside, because
# its categories differ from the current ones.
def _current_profile(stored):
    data = dict(stored or {})
    if data.get("placeSchema") is None:
        if "learning" in data:
            data["archivedLearning"] = data.pop("learning")
        data["placeSchema"] = "open-v1"
    return data


# Loads the preferences and gives up quickly, because the chat also works without them.
def read_preferences(db, uid):
    return _current_profile(reference(db, uid).get(timeout=3, retry=None).to_dict())


class PreferenceChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["setManual", "removeManual", "setLearning", "setAlwaysUse", "setSharing", "reset"]
    revision: Annotated[str, Field(min_length=1, max_length=40)]
    facet: str | None = None
    value: Literal["like", "avoid"] | None = None
    enabled: StrictBool | None = None
    confirmed: StrictBool | None = None

    # Checks that each action has exactly the fields it needs. A reset must be confirmed.
    @model_validator(mode="after")
    def validate_arguments(self):
        present = self.model_fields_set - {"action", "revision"}
        valid = {
            "setManual": present == {"facet", "value"} and self.facet in FACETS and self.value is not None,
            "removeManual": present == {"facet"} and self.facet in FACETS,
            "setLearning": present == {"enabled"} and self.enabled is not None,
            "setAlwaysUse": present == {"enabled"} and self.enabled is not None,
            "setSharing": present == {"enabled"} and self.enabled is not None,
            "reset": present == {"confirmed"} and self.confirmed is True,
        }
        if not valid[self.action]:
            raise ValueError("Invalid travel preference change or missing reset confirmation.")
        return self


# Returns the part of the profile that the app shows. Learned choices appear only once
# they are active.
def public_profile(data: dict) -> dict:
    return {
        "revision": data.get("revision", "0"),
        "learningEnabled": data.get("learningEnabled", True),
        "alwaysUse": data.get("alwaysUse", False),
        "manual": data.get("manual", {}),
        "learned": activated(data.get("learning", {})),
        "choices": [{"id": key, "group": item.group, "label": item.label} for key, item in FACETS.items()],
    }


# Saves one change, but only if the preferences are unchanged since the app loaded them.
# Switching learning or resetting starts a new generation, so replies still in progress cannot
# bring old choices back.
@transactional
def _change(transaction, document, change):
    data = _current_profile(document.get(transaction=transaction).to_dict())
    if change.revision != data.get("revision", "0"):
        raise HTTPException(409, "Your preferences changed. Reload them before trying again.")
    if change.action in {"setManual", "removeManual"}:
        manual = dict(data.get("manual", {}))
        if change.action == "setManual":
            manual[change.facet] = change.value
        else:
            manual.pop(change.facet, None)
        data["manual"] = manual
    elif change.action == "setLearning":
        data["learningEnabled"] = change.enabled
        data["learningGeneration"] = uuid4().hex
    elif change.action == "setAlwaysUse":
        data["alwaysUse"] = change.enabled
    else:
        data = {"learningEnabled": data.get("learningEnabled", True), "alwaysUse": data.get("alwaysUse", False),
                "learningGeneration": uuid4().hex}
    data["revision"] = uuid4().hex
    transaction.set(document, data)
    return data


MAXIMUM_MEMORIES = 40


# Returns the facts the traveller asked the app to remember.
def remembered_facts(profile: dict | None) -> list[str]:
    return [item for item in (profile or {}).get("memories", []) if isinstance(item, str)]


# Tells whether two facts say the same, apart from capital letters and full stops.
def _same_fact(first: str, second: str) -> bool:
    return " ".join(first.casefold().strip(" .").split()) == " ".join(second.casefold().strip(" .").split())


# Applies changes to the remembered facts and keeps the latest 40. Without automatic learning, only
# facts the traveller asked for are saved.
def merge_memories(facts: list[str], updates: list, *, automatic: bool) -> list[str]:
    result = list(facts)
    for update in updates:
        if update.operation == "forgetAll":
            result = []
            continue
        if update.operation == "forget":
            result = [fact for fact in result if not _same_fact(fact, update.text)]
            continue
        text, excluded = supported_planning_text(update.text)
        if excluded or not text or not (update.explicit or automatic):
            continue
        if update.replaces:
            result = [fact for fact in result if not _same_fact(fact, update.replaces)]
        if not any(_same_fact(fact, text) for fact in result):
            result.append(text)
    return result[-MAXIMUM_MEMORIES:]


# Saves the facts only when they have changed.
@transactional
def _save_memories(transaction, document, updates):
    data = _current_profile(document.get(transaction=transaction).to_dict())
    previous = remembered_facts(data)
    facts = merge_memories(previous, updates, automatic=data.get("learningEnabled", True))
    if facts != previous:
        transaction.set(document, {**data, "memories": facts, "revision": uuid4().hex})
    return facts


# Updates the remembered facts of an account and returns them.
def update_memories(db, uid, updates) -> list[str]:
    return _save_memories(db.transaction(), reference(db, uid), updates)


# Prepares learned choices, which are saved together with the reply. Returns nothing if learning was
# switched off or reset in the meantime.
def stage_learning(transaction, db, uid, baseline, events):
    document = reference(db, uid)
    data = _current_profile(document.get(transaction=transaction).to_dict())
    if (not baseline.get("learningEnabled", True)
            or baseline.get("learningGeneration") != data.get("learningGeneration")):
        return None
    updated = aggregate_events(data, events)
    if updated is None:
        return None
    return document, {**data, "learning": updated, "revision": uuid4().hex}


# Adds whether the traveller shares choices. It is saved apart from the preferences, so a reset keeps it.
def _with_sharing(profile: dict, uid: str) -> dict:
    return {**profile, "sharing": sharing(firestore_db, uid) is True} if takes_part(uid) else profile


# Returns the travel preferences for the app.
@router.get("")
def get_preferences(user: Owner):
    try:
        return _with_sharing(public_profile(read_preferences(firestore_db, user["uid"])), user["uid"])
    except GoogleAPICallError as exc:
        raise HTTPException(503, "Travel preferences could not be loaded.") from exc


# Changes one travel preference and returns the new state.
@router.post("")
def update_preferences(change: PreferenceChange, user: Owner):
    uid = user["uid"]
    try:
        if change.action == "setSharing":
            if not takes_part(uid):
                raise HTTPException(403, "This account cannot share choices.")
            save_answer(firestore_db, uid, change.enabled)
            profile = read_preferences(firestore_db, uid)
        else:
            profile = _change(firestore_db.transaction(), reference(firestore_db, uid), change)
        return _with_sharing(public_profile(profile), uid)
    except GoogleAPICallError as exc:
        raise HTTPException(503, "Travel preferences could not be saved.") from exc
