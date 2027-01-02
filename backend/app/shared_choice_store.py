"""Keeps the choices of travellers who agreed to share them, under a random code without personal details."""

from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from google.cloud import firestore

from app.conversation_legacy_fields import legacy_card
from app.conversation_selections import _available_results
from app.firestore_transactions import transactional
from app.ml import fyp
from app.traveller_preferences import card_facets

CONSENT_VERSION = 1
MAXIMUM_LISTS = 200
OTHER = "other"


# Points to the saved answer of an account about sharing and, once it agreed, its random code.
def _answer_reference(db, uid):
    return db.collection("users").document(uid).collection("travelPreferences").document("sharing")


# Points to the shared choices. The app cannot read this collection, and its documents do not name the account.
def _choices_reference(db, code):
    return db.collection("sharedChoices").document(code)


# Tells whether an account may take part. Demonstration accounts see another order, so they never do.
def takes_part(uid: str) -> bool:
    return not uid.startswith("fyp-")


# Returns whether the traveller shares choices, or None if they were never asked.
def sharing(db, uid) -> bool | None:
    return (_answer_reference(db, uid).get(timeout=5).to_dict() or {}).get("enabled")


# Returns the kind of an attraction card. Cards that fit none or several kinds are only counted.
def _kind(place: dict) -> str:
    facets = set() if legacy_card(place) else card_facets(place, "attraction")
    return next(iter(facets)) if len(facets) == 1 else OTHER


# Describes every list of attractions by the kinds on show and the positions picked and refused. What was
# on show comes from before the choice, because a reply can add new cards after it.
def described_lists(chat_id: str, context, before: dict, after: dict, groups: list[dict]) -> dict[str, dict]:
    chosen, refused = after.get("selectedResults", {}), after.get("rejectedResults", {})
    lists = {}
    for group in context.request_groups:
        if group.kind.value != "attraction":
            continue
        picks = chosen.get(group.id, {})
        cards = [card for card in _available_results(before, groups)
                 if card.group_id == group.id and (card.displayed or card.identity in picks)]
        if cards:
            lists[f"{chat_id}/{group.id}/{before.get('poolDigest')}"] = {
                "shown": [_kind(card.place) for card in cards],
                "picked": [index for index, card in enumerate(cards) if card.identity in picks],
                "refused": [index for index, card in enumerate(cards) if card.identity not in picks
                            and card.identity in refused.get(group.id, [])],
            }
    return lists


# Returns only the lists whose picks or refusals this message changed.
def changed_lists(chat_id: str, context, before: dict, after: dict, groups: list[dict]) -> dict[str, dict]:
    earlier = described_lists(chat_id, context, before, before, groups)
    return {key: value for key, value in described_lists(chat_id, context, before, after, groups).items()
            if (value["picked"], value["refused"]) != (earlier.get(key, {}).get("picked", []),
                                                       earlier.get(key, {}).get("refused", []))}


# Turns an internal name into one that leads back to nothing.
def _hidden(code: str, name: str) -> str:
    return sha256(f"{code}/{name}".encode()).hexdigest()[:32]


# Adds the lists of one chat to the shared choices. A list whose last choice was taken back is removed, and
# the oldest lists go first when there are too many.
def _with_lists(data: dict, code: str, chat_id: str, lists: dict[str, dict]) -> dict:
    saved, number = dict(data.get("lists", {})), data.get("number", 0)
    for name, item in lists.items():
        key = _hidden(code, name)
        if not item["picked"] and not item["refused"]:
            saved.pop(key, None)
            continue
        if key not in saved:
            number += 1
        previous = saved.get(key, {})
        saved[key] = {
            **item, "trip": _hidden(code, chat_id), "number": previous.get("number", number),
            "day": previous.get("day", datetime.now(timezone.utc).date().isoformat()),
            "order": previous.get("order", fyp.VERSION if fyp.released() else "standard"),
        }
    newest = sorted(saved, key=lambda key: saved[key]["number"])[-MAXIMUM_LISTS:]
    return {**data, "version": CONSENT_VERSION, "number": number, "lists": {key: saved[key] for key in newest}}


# Prepares the changed lists, which are saved together with the reply. Returns nothing unless the traveller
# shares choices at this moment.
def stage_lists(transaction, db, uid, chat_id, lists):
    answer = _answer_reference(db, uid).get(transaction=transaction).to_dict() or {}
    if answer.get("enabled") is not True:
        return None
    document = _choices_reference(db, answer["code"])
    data = document.get(transaction=transaction).to_dict() or {}
    return document, _with_lists(data, answer["code"], chat_id, lists)


# Saves the traveller's answer. A yes creates a random code and can include the current trip. A no deletes the
# code and everything shared under it in the same step.
@transactional
def _save_answer(transaction, db, uid, enabled, chat_id, lists):
    reference = _answer_reference(db, uid)
    answer = reference.get(transaction=transaction).to_dict() or {}
    code = answer.get("code")
    if not enabled:
        if code:
            transaction.delete(_choices_reference(db, code))
        transaction.set(reference, {"enabled": False, "answeredAt": firestore.SERVER_TIMESTAMP})
        return
    if answer.get("enabled") is True:
        data = _choices_reference(db, code).get(transaction=transaction).to_dict() or {}
    else:
        code, data = uuid4().hex, {}
        transaction.set(reference, {"enabled": True, "code": code, "consentVersion": CONSENT_VERSION,
                                    "answeredAt": firestore.SERVER_TIMESTAMP})
    if lists:
        transaction.set(_choices_reference(db, code), _with_lists(data, code, chat_id, lists))


# Turns sharing on or off for an account.
def save_answer(db, uid, enabled: bool, *, chat_id: str | None = None, lists: dict | None = None) -> None:
    _save_answer(db.transaction(), db, uid, enabled, chat_id, lists or {})


# Saves the answer about one trip, if the traveller still shares choices.
@transactional
def _save_rating(transaction, db, uid, chat_id, rating):
    answer = _answer_reference(db, uid).get(transaction=transaction).to_dict() or {}
    if answer.get("enabled") is not True:
        return False
    document = _choices_reference(db, answer["code"])
    data = document.get(transaction=transaction).to_dict() or {}
    ratings = {**data.get("ratings", {}), _hidden(answer["code"], chat_id): rating}
    transaction.set(document, {"version": CONSENT_VERSION, **data, "ratings": ratings})
    return True


# Saves whether the places of a trip suit the traveller.
def save_rating(db, uid, chat_id: str, rating: str) -> bool:
    return _save_rating(db.transaction(), db, uid, chat_id, rating)


# Tells what to ask after a trip: whether to share choices, whether the places suit, or nothing.
def next_question(db, uid, chat_id: str) -> str | None:
    answer = _answer_reference(db, uid).get(timeout=5).to_dict() or {}
    if answer.get("enabled") is None:
        return "share"
    if answer["enabled"] is not True:
        return None
    data = _choices_reference(db, answer["code"]).get(timeout=5).to_dict() or {}
    trip = _hidden(answer["code"], chat_id)
    shared = any(item["trip"] == trip for item in data.get("lists", {}).values())
    return "rate" if shared and trip not in data.get("ratings", {}) else None
