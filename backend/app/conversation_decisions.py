"""Checks what the traveller decided before any trip detail changes."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.conversation_extraction_models import (
    ConversationInterpretation, ConversationInterpretationAction as Action,
    ExtractedLocationSource, PatchOperation,
)
from app.conversation_models import ConversationDeviceLocation, TravelContext

ANSWERING_INTENTS = frozenset({"requestAdvice", "askTravelQuestion", "socialChat"})
TRIP_DECISION_QUESTION = "Would you like to modify the current trip or start a new trip?"
MODE_SUPPORT = "Trip Logic supports driving, walking and cycling, as well as wheelchair routing."
MODE_QUESTION = (
    MODE_SUPPORT + " "
    "Which of these would you like to use? I will not substitute a different mode."
)
SUPPORTED_MODE_WORDS = re.compile(r"\b(?:driving|drive|car|taxi|walking|walk|on foot|cycling|cycle|bicycle|bike)\b", re.I)
_WHEELCHAIR_MODE = re.compile(
    r"^\s*(?:please )?(?:use )?(?:a |my |our )?wheelchair(?: (?:routing|mode|travel))?[.!?\s]*$|"
    r"\b(?:by|(?:travel(?:l?ing)?|go(?:ing)?|get(?:ting)? around) (?:in|by|using))\s+(?:a |my |our |the )?wheelchair\b(?![- ]accessib)|"
    r"\b(?:\d ?[ap]m|today|tomorrow),? in a wheelchair\b(?![- ]accessib)|"
    r"\b(?:use|choose|want|need|prefer|switch to) wheelchair (?:routing|mode|travel)\b|"
    r"\b(?:using (?:a |my |our )?wheelchair to (?:travel|get around)|"
    r"(?:or|versus) wheelchair|wheelchair (?:or|versus))\b|"
    r"\b(?:change|switch|set|make|turn|convert)\b[^.;!?]{0,40}?\b(?:to|into|as) (?:a |the )?wheelchair\b(?![- ](?:accessib|friendly|access))|"
    r"\bwheelchair(?:[- ](?:accessible|friendly))? (?:routes?|routing|directions?)\b|"
    r"\b(?:travel|transport|route) (?:mode|method)(?: (?:to|is|as|should be|will be))?:? (?:a )?wheelchair\b(?![- ](?:accessib|friendly|access))",
    re.I,
)
UNSUPPORTED_MODE_WORDS = re.compile(
    r"\b(?:bus|buses|train|rail|railway|tuk[ -]?tuk|three[ -]wheeler|motorcycle|motorbike|"
    r"scooter|boat|ferry|plane|airplane|flight|helicopter|public transport|transit)\b", re.I,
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


# Returns the wording that leaves the travel mode unclear or names an unsupported one. "Car" is a
# clear choice, "not driving" names no other vehicle, and questions about what is possible do not
# change a mode already given.
def unresolved_mode_request(text: str, interpretation: ConversationInterpretation) -> str | None:
    normalized = text.casefold()
    if is_mode_advice(text):
        return None
    unsupported = UNSUPPORTED_MODE_WORDS.search(text)
    negated = unsupported and re.search(r"\b(?:not|no|don't|do not|instead of|rather than)\s+(?:a |the )?$", text[:unsupported.start()], re.I)
    mode_statement = re.search(r"\b(?:travel|travelling|traveling|transport|use|take|by|aboard|ride|wheelchair)\b", text, re.I)
    if unsupported and not negated and (mode_statement or normalized.strip(' .!?') == unsupported[0].casefold()):
        return text[:300]
    modes = len(SUPPORTED_MODE_WORDS.findall(text)) + int(requests_wheelchair_mode(text))
    if modes > 1 and re.search(r"\b(?:or|either|not sure|maybe)\b", text, re.I):
        return text[:300]
    if modes and re.search(r"\b(?:maybe|perhaps|not sure|unsure)\b", text, re.I):
        return text[:300]
    if re.search(r"\bbike\b", text, re.I) and not re.search(r"\b(?:bicycle|cycling|cycle|pedal|(?:push|mountain) ?bike|bike (?:rides?|riding|tours?|paths?|trails?))\b", text, re.I):
        return text[:300]
    named = (interpretation.unresolved_travel_mode or "").strip(" .!?")
    if not unsupported and (SUPPORTED_MODE_WORDS.fullmatch(named) and modes == 1 and not re.search(r"\bcable car\b", text, re.I) or re.search(r"\b(?:not|no|don't|dont|can't|cant|without)\s+(?:a\s+)?(?:driving|drive|car)\b", text, re.I)):
        return None
    if len(text.split()) <= 2 and not unsupported and not modes and interpretation.unresolved_travel_mode and (
        interpretation.unresolved_travel_mode.casefold() not in normalized
    ):
        return None
    return interpretation.unresolved_travel_mode


_NAMED_MODES = {
    "driving": r"(?:car|taxi|driving|drive)", "walking": r"(?:walking|walk|foot)", "cycling": r"(?:cycling|cycle|bicycle)",
}
_STATED_MODE = {
    "driving": r"(?:by|in) (?:(?:my|our|a|own|hired?|rental|private) ){0,2}(?:car|taxi)",
    "walking": r"(?:on|by) foot", "cycling": r"by bicycle",
}


# Returns the travel mode when the text names exactly one, such as "car" or "by car". The AI sometimes
# reports such a clear choice as unclear or leaves it out.
def named_travel_mode(value: str | None) -> str | None:
    words = re.sub(r"^(?:by|on|in|using) |\b(?:my|our|a|the|own|hired?|rental|private) ", "", (value or "").casefold().strip(" .!?"))
    return next((mode for mode, pattern in _NAMED_MODES.items() if re.fullmatch(pattern, words)), None)


# Returns the only travel mode that a message states in clear words, such as "Kandy on Saturday by car".
def stated_travel_mode(text: str) -> str | None:
    if "?" in text or UNSUPPORTED_MODE_WORDS.search(text) or requests_wheelchair_mode(text) or is_mode_advice(text):
        return None
    if re.search(r"\b(?:not|no|don't|dont|can't|cant|without|or|maybe|instead of|rather than)\s+(?:(?:by|on|in|a|my) )*(?:car|taxi|foot|bicycle|driv\w*|walk\w*|cycl\w*)\b", text, re.I):
        return None
    modes = {mode for mode, pattern in _STATED_MODE.items() if re.search(rf"\b{pattern}\b", text, re.I)}
    return modes.pop() if len(modes) == 1 and len(SUPPORTED_MODE_WORDS.findall(text)) <= 1 else None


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
