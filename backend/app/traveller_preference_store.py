"""Authenticated account-level travel preferences and their write boundary."""

from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from google.api_core.exceptions import GoogleAPICallError
from google.cloud import firestore
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.auth import get_current_user
from app.conversation_scope import supported_planning_text
from app.firebase import firestore_db
from app.traveller_preferences import FACETS, activated, aggregate_events

router = APIRouter(prefix="/traveller-preferences")
Owner = Annotated[dict[str, Any], Depends(get_current_user)]


def reference(db, uid):
    return db.collection("users").document(uid).collection("travelPreferences").document("current")


def _current_profile(stored):
    """Unversioned event hashes cannot prove independent place provenance."""
    data = dict(stored or {})
    if data.get("placeSchema") is None:
        if "learning" in data:
            data["archivedLearning"] = data.pop("learning")
        data["placeSchema"] = "open-v1"
    return data


def read_preferences(db, uid):
    return _current_profile(reference(db, uid).get(timeout=3, retry=None).to_dict())


class PreferenceChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["setManual", "removeManual", "setLearning", "reset"]
    revision: Annotated[str, Field(min_length=1, max_length=40)]
    facet: str | None = None
    value: Literal["like", "avoid"] | None = None
    enabled: StrictBool | None = None
    confirmed: StrictBool | None = None

    @model_validator(mode="after")
    def validate_arguments(self):
        present = self.model_fields_set - {"action", "revision"}
        valid = {
            "setManual": present == {"facet", "value"} and self.facet in FACETS and self.value is not None,
            "removeManual": present == {"facet"} and self.facet in FACETS,
            "setLearning": present == {"enabled"} and self.enabled is not None,
            "reset": present == {"confirmed"} and self.confirmed is True,
        }
        if not valid[self.action]:
            raise ValueError("Invalid travel preference change or missing reset confirmation.")
        return self


def public_profile(data: dict) -> dict:
    return {
        "revision": data.get("revision", "0"),
        "learningEnabled": data.get("learningEnabled", True),
        "manual": data.get("manual", {}),
        "learned": activated(data.get("learning", {})),
        "choices": [{"id": key, "group": item.group, "label": item.label} for key, item in FACETS.items()],
    }


@firestore.transactional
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
    else:
        data = {"learningEnabled": data.get("learningEnabled", True), "learningGeneration": uuid4().hex}
    data["revision"] = uuid4().hex
    transaction.set(document, data)
    return data


MAXIMUM_MEMORIES = 40


def remembered_facts(profile: dict | None) -> list[str]:
    return [item for item in (profile or {}).get("memories", []) if isinstance(item, str)]


def _same_fact(first: str, second: str) -> bool:
    return " ".join(first.casefold().strip(" .").split()) == " ".join(second.casefold().strip(" .").split())


def merge_memories(facts: list[str], updates: list, *, automatic: bool) -> list[str]:
    """Apply only this turn's changes. Turning learning off stops automatic ones."""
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


@firestore.transactional
def _save_memories(transaction, document, updates):
    data = _current_profile(document.get(transaction=transaction).to_dict())
    previous = remembered_facts(data)
    facts = merge_memories(previous, updates, automatic=data.get("learningEnabled", True))
    if facts != previous:
        transaction.set(document, {**data, "memories": facts, "revision": uuid4().hex})
    return facts


def update_memories(db, uid, updates) -> list[str]:
    return _save_memories(db.transaction(), reference(db, uid), updates)


def stage_learning(transaction, db, uid, baseline, events):
    """Read before the caller's first write, so one turn can commit atomically."""
    document = reference(db, uid)
    data = _current_profile(document.get(transaction=transaction).to_dict())
    if (not baseline.get("learningEnabled", True)
            or baseline.get("learningGeneration") != data.get("learningGeneration")):
        return None
    updated = aggregate_events(data, events)
    if updated is None:
        return None
    return document, {**data, "learning": updated, "revision": uuid4().hex}


@router.get("")
def get_preferences(user: Owner):
    try:
        return public_profile(read_preferences(firestore_db, user["uid"]))
    except GoogleAPICallError as exc:
        raise HTTPException(503, "Travel preferences could not be loaded.") from exc


@router.post("")
def update_preferences(change: PreferenceChange, user: Owner):
    try:
        return public_profile(_change(firestore_db.transaction(), reference(firestore_db, user["uid"]), change))
    except GoogleAPICallError as exc:
        raise HTTPException(503, "Travel preferences could not be saved.") from exc
