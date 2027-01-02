"""Checks what the traveller decided before any trip detail changes."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.conversation_extraction_models import (
    ConversationInterpretation, ConversationInterpretationAction as Action,
    ExtractedLocationSource, PatchOperation,
)
from app.conversation_models import ConversationDeviceLocation, TravelContext
from app.transport import mentioned_modes, mode_is_open, named_mode, ordered_modes, stated_modes, unsupported_mode

ANSWERING_INTENTS = frozenset({"requestAdvice", "askTravelQuestion", "socialChat"})
TRIP_DECISION_QUESTION = "Would you like to modify the current trip or start a new trip?"
_WHEELCHAIR_MODE = re.compile(
    r"^\s*(?:please )?(?:use )?(?:a |my |our )?wheelchair(?: (?:routing|mode|travel))?[.!?\s]*$|"
    r"\b(?:by|(?:travel(?:l?ing)?|go(?:ing)?|get(?:ting)? around) (?:in|by|using))\s+(?:a |my |our |the )?wheelchair\b(?![- ]accessib)|"
    r"\b(?:\d ?[ap]m|today|tomorrow),? in a wheelchair\b(?![- ]accessib)|"
    r"\b(?:use|choose|want|need|prefer|switch to) wheelchair (?:routing|mode|travel)\b|"
    r"\busing (?:a |my |our )?wheelchair to (?:travel|get around)\b|"
    r"\b(?:change|switch|set|make|turn|convert)\b[^.;!?]{0,40}?\b(?:to|into|as) (?:a |the )?wheelchair\b(?![- ](?:accessib|friendly|access))|"
    r"\bwheelchair(?:[- ](?:accessible|friendly))? (?:routes?|routing|directions?)\b|"
    r"\b(?:travel|transport|route) (?:mode|method)(?: (?:to|is|as|should be|will be))?:? (?:a )?wheelchair\b(?![- ](?:accessib|friendly|access))",
    re.I,
)
_LEAVES_WHEELCHAIR = re.compile(
    r"\b(?:no longer|don['’]?t|do not|not|without|instead of|rather than|from)(?: (?:need|use|using|want|in))* (?:an? |the |my |our )?"
    r"wheelchair\b(?![- ](?:accessib|friendly|access))", re.I,
)


# Tells whether the traveller asks which way to travel instead of choosing one. "Can you change it
# to walking?" is a polite request, not a question about what is possible.
def is_mode_advice(text: str) -> bool:
    if re.search(r"\b(?:can|could|would|will) you (?:please )?(?:change|switch|set|make|use|plan|build|give|show)\b", text, re.I):
        return False
    return bool("?" in text and re.search(r"\b(?:can|could|should|best|recommend|possible)\b", text, re.I)
                and not re.search(r"\b(?:i want|i will|i'll|we will|we'll)\b", text, re.I))


# Tells whether the traveller wants to travel by wheelchair, which is more than asking for
# an accessible venue.
def requests_wheelchair_mode(text: str) -> bool:
    return any(
        not re.search(r"\b(?:not|no|don't|do not|instead of|rather than|without)\s+(?:(?:want|need|use) )?(?:an? |the )?$", text[:match.start()], re.I)
        for match in _WHEELCHAIR_MODE.finditer(text)
    )


# Tells whether the traveller no longer uses a wheelchair.
def leaves_wheelchair(text: str) -> bool:
    return bool(_LEAVES_WHEELCHAIR.search(text))


# Reads the travel choice in a message. Returns the chosen way to travel, or the wording that leaves it
# unclear or names an unsupported one. Clear words decide before the AI, which may overlook or misread them, but
# a question such as "how long is it by bus?" chooses nothing.
def travel_choice(text: str, interpretation: ConversationInterpretation, open_question: str | None) -> tuple[str | None, str | None]:
    patch = interpretation.context_patch.travel_modes
    asks = "?" in text
    if is_mode_advice(text) or (asks and patch is None and re.match(r"\s*(?:how|what|which|is|are|does|do|will)\b", text, re.I)):
        return None, None
    if unsupported_mode(text) or mode_is_open(text):
        return None, text[:300]
    if not asks and (stated := stated_modes(text)):
        return stated[0], None
    if requests_wheelchair_mode(text):
        return "walking", None
    if patch is not None and patch.operation not in {PatchOperation.CLEAR, PatchOperation.REMOVE}:
        modes = ordered_modes(value.value for value in patch.values)
        if len([mode for mode in modes if mode != "walking"]) > 1:
            return None, text[:300]
        if modes and (open_question is None or mentioned_modes(text) or modes[0] in mentioned_modes(open_question)):
            return modes[0], None
    unclear = (interpretation.unresolved_travel_mode or "").strip(" .!?")
    if not unclear or (len(text.split()) <= 2 and unclear.casefold() not in text.casefold()):
        return None, None
    if mode := named_mode(unclear):
        return (mode if mode in mentioned_modes(text) else None), None
    refused = re.search(r"\b(?:not|no|don't|dont|can't|cant|without)\s+(?:a\s+)?(?:driving|drive|car)\b", text, re.I)
    return None, None if refused else unclear[:300]


# Tells whether the traveller wants a new trip or a change to this one. A short correction such as
# "make the start 9am" is enough for a change, but the AI may not reset the trip on its own.
def trip_decision(text: str, interpretation: ConversationInterpretation) -> str | None:
    normalized = " ".join(re.sub(r"[^a-z0-9 ]", " ", text.casefold()).split())
    new = bool(re.search(r"\b(?:new|another|different|fresh|separate) (?:one|trip|journey|itinerary|plan)\b|\bstart (?:over|afresh)\b", normalized))
    modify = bool(re.search(r"\b(?:modify|adjust|edit|change|tweak|keep|continue|current|existing|same)\b", normalized))
    new = new or bool(re.search(r"\b(?:something new|fresh start|begin again|second option|the latter|forget (?:that|it|this|all that|the) ?(?:trip|plan)?|scrap (?:that|it|this|the)|something else|start again)\b", normalized))
    modify = modify or bool(re.search(r"\b(?:stick with|first option|the former)\b", normalized))
    if re.search(r"\b(?:not|dont|do not) (?:a )?(?:new|another|different|fresh)\b", normalized):
        new = False
        modify = True
    if new and not modify:
        return "new"
    if modify and not new:
        return "modify"
    # "Yes" alone does not answer this question, but it can accept a way to travel that was just suggested.
    if not new and interpretation.context_patch.travel_modes is not None:
        return "modify"
    if not new and normalized not in {"yes", "no", "maybe", "okay", "ok", "sure", "not sure"} and interpretation.context_patch.model_dump(exclude_none=True):
        return "modify"
    return None


@dataclass(frozen=True)
class ActionValidation:
    explanation: str | None = None


# Stops a requested action that cannot be done safely and explains why, before any
# trip detail changes.
def validate_requested_action(
    interpretation: ConversationInterpretation, context: TravelContext,
    device_location: ConversationDeviceLocation | None,
    traveller_message: str | None = None,
    *,
    saved_page_request: bool = False,
    saved_selection_request: bool = False,
) -> ActionValidation:
    action, patch = interpretation.action, interpretation.context_patch
    if saved_page_request and action is Action.SHOW_MORE and not patch.model_dump(exclude_none=True):
        return ActionValidation()
    if saved_selection_request and not patch.model_dump(exclude_none=True):
        return ActionValidation()
    if action is Action.CONTINUE_DESPITE_ROUTE_WARNING:
        return ActionValidation(
            'Review the current route warning and type "I accept the overrun" to accept it explicitly. '
            "Your route choices are unchanged."
        )
    unavailable = {
        Action.SELECT_RECOMMENDATION, Action.REMOVE_RECOMMENDATION,
        Action.REPLACE_RECOMMENDATION, Action.SHOW_MORE, Action.REJECT_RESULTS,
    }
    if action in unavailable or interpretation.recommendation_actions:
        if interpretation.recommendation_actions:
            for item in interpretation.recommendation_actions:
                if item.group is not None and not any(
                    (item.group.kind is None or group.kind == item.group.kind)
                    and (item.group.query is None or group.query.casefold() == item.group.query.casefold())
                    for group in context.request_groups
                ):
                    return ActionValidation("That action refers to a recommendation group that is not part of this trip. No action was applied.")
        return ActionValidation(
            "I could not match that to a place on a current displayed card. "
            "Which place name or card number do you mean? Your trip details are unchanged."
        )
    if action is Action.UNKNOWN and interpretation.weather_query is None and not interpretation.memory_updates and interpretation.response_intent.value not in ANSWERING_INTENTS:
        return ActionValidation("Sorry, I didn't quite catch that. What would you like to plan or know about Sri Lanka?")
    if (action is Action.START_NEW_TRIP and (context.request_groups or context.booked_planning_base)
            and not context.awaiting_trip_decision and traveller_message is not None
            and trip_decision(traveller_message, interpretation) != "new"):
        return ActionValidation("Do you want to start a new trip or change the current one? Your current trip details have been kept.")
    if action is Action.USE_CURRENT_LOCATION:
        patches = [p for p in (patch.starting_location, patch.final_ending_location) if p is not None]
        if not patches or any(p.source is not ExtractedLocationSource.CURRENT for p in patches) or device_location is None:
            return ActionValidation("I don't have your location for that yet. Say \"near me\" with what you want to find, or tell me the town.")
    if action is Action.SEARCH_LOCATION:
        searched = any(p is not None and p.source is ExtractedLocationSource.SEARCHED
                       for p in (patch.starting_location, patch.final_ending_location))
        searched = searched or bool(patch.request_groups and any(g.search_location_text for g in patch.request_groups.groups))
        if not searched:
            return ActionValidation("Which Sri Lankan location should I verify, and should it be the starting point, ending point or place-search locality? No action was applied.")
    if action is Action.INCREASE_AVAILABLE_TIME and not any(
        getattr(patch, field) is not None and getattr(patch, field).operation is not PatchOperation.CLEAR
        for field in ("available_time_description", "daily_end_time", "trip_end_date")
    ):
        return ActionValidation("What new duration or finish time should I use? The available time has not been changed.")
    if action is Action.INCREASE_AVAILABLE_TIME:
        for field in ("trip_end_date", "daily_end_time"):
            proposed = getattr(patch, field)
            existing = getattr(context, field)
            if proposed is not None and existing is not None and proposed.value is not None and proposed.value < existing:
                return ActionValidation("That value does not increase the available time. Which new finish date, finish time or duration should I use? No change was applied.")
    return ActionValidation()
