from __future__ import annotations

import re
from app.conversation_itinerary_timing import is_visit_timing_preference, visit_timing_is_ambiguous

from app.conversation_models import (
    TravelContext,
    TravelRequestGroup,
    TravelRequestKind,
)
from app.place_categories import (
    ATTRACTION_INTENT_ALIASES,
    normalize_attraction_intent_text,
    resolve_attraction_intent_presets,
    strip_generic_attraction_signals,
)

NO_SPECIFIC_PREFERENCE = "no specific preference"
_GENERIC_ACTIVITIES = {
    "", "activity", "activities", "attraction", "attractions", "sightseeing",
    "things to do", "places to visit", "places to see", "places",
    "outdoor activities", "indoor activities", "adventure", "culture",
}
_EXCLUSION = re.compile(r"\b(?:avoid|avoiding|no|not|without|exclude)\b", re.I)


def _normalize_reply_text(text: str) -> str:
    normalized = text.casefold().replace("’", "'").replace("“", '"').replace("”", '"')
    normalized = normalized.replace("—", " ").replace("–", " ")
    normalized = normalized.replace("'", "")
    normalized = re.sub(r"[^a-z0-9\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


def is_no_specific_preference_reply(text: str) -> bool:
    normalized = _normalize_reply_text(text)
    if not normalized:
        return False

    exact_matches = {
        "no",
        "nope",
        "nah",
        "anything",
        "anything is fine",
        "anything is okay",
        "anything is ok",
        "no preference",
        "no preferences",
        "no specific preference",
        "whatever",
        "whatever you recommend",
        "surprise me",
        "i dont mind",
        "i do not mind",
    }

    if normalized in exact_matches:
        return True

    for phrase in (
        "no preference",
        "no specific preference",
        "whatever you recommend",
        "surprise me",
        "i do not mind",
        "i dont mind",
    ):
        if normalized == phrase or normalized.endswith(phrase):
            return True

    return False


def apply_no_specific_preference_reply(
    context: TravelContext,
    traveller_message: str,
) -> TravelContext:
    if not is_no_specific_preference_reply(traveller_message):
        return context

    unresolved_groups = [
        group
        for group in context.request_groups
        if group.kind in {TravelRequestKind.ATTRACTION, TravelRequestKind.RESTAURANT}
        and not group.preferences
    ]

    if not unresolved_groups:
        return context

    updated_context = context.model_copy()
    updated_context.request_groups = [
        (
            group.model_copy(update={"preferences": [NO_SPECIFIC_PREFERENCE]})
            if group in unresolved_groups
            else group
        )
        for group in updated_context.request_groups
    ]
    return updated_context


def build_request_preference_question(
    context: TravelContext,
) -> str | None:
    needs_restaurant_preference = any(
        group.kind is TravelRequestKind.RESTAURANT
        and not (
            group.preferences
            or group.cuisine_preferences
            or group.dietary_requirements
            or group.food_avoidances
            or group.meal_intents
        )
        for group in context.request_groups
    )

    needs_attraction_preference = any(
        group.kind is TravelRequestKind.ATTRACTION and not group.preferences
        for group in context.request_groups
    )

    if needs_restaurant_preference and needs_attraction_preference:
        return (
            "What would you like to eat, and what kinds of places "
            "would you like to see? You can tell me preferences for "
            "both, or say anything if you have no preference."
        )

    if needs_restaurant_preference:
        return (
            "What would you like to eat? You can mention a cuisine, "
            "type of food, dietary preference, or say anything if "
            "you have no preference."
        )

    if needs_attraction_preference:
        return (
            "What kinds of places would you like to see? You can "
            "mention things like nature, history, temples, culture, "
            "or adventure, or say anything if you have no preference."
        )

    return None


def provider_preferences(
    group: TravelRequestGroup,
) -> list[str]:
    return [
        preference
        for preference in group.preferences
        if preference.casefold() != NO_SPECIFIC_PREFERENCE.casefold()
        and not is_visit_timing_preference(preference)
    ]


def food_cuisine_key(value: str) -> str:
    return re.sub(r" (?:cuisine|food|restaurants?)$", "", _normalize_reply_text(value))


def food_exclusion_key(value: str) -> str:
    return food_cuisine_key(
        re.sub(r"^\s*(?:avoid(?:ing)?|no|without|exclude)\s+", "", value, flags=re.I)
    )


_MOOD_ONLY = re.compile(
    r"(?:(?:a|an|and|or|very|really|super|somewhere|something|places?|spots?|vibes?|for|with|not|too|less|"
    r"relax(?:ed|ing)?|chill(?:ed|ing|ax)?|calm|quiet|peaceful|romantic|scenic|beautiful|pretty|cute|cosy|cozy|fun|cool|nice|"
    r"good|interesting|unique|special|popular|famous|must see|hidden|gems?|touristy|busy|crowded|easy|gentle|"
    r"family|kid|kids|couple|couples|friendly|instagrammable|photogenic|laid back|slow|slow paced)\s*)+"
)


def activity_interests(group: TravelRequestGroup) -> list[str]:
    """Keep explicit interests distinct from open-ended sightseeing requests."""
    values = provider_preferences(group)
    if not values:
        values = [group.query]
    return [
        value for value in values
        if _normalize_reply_text(strip_generic_attraction_signals(value)) not in _GENERIC_ACTIVITIES
        # A mood describes the outing. It is not a type of place to search for.
        and (activity_presets((value,)) or not _MOOD_ONLY.fullmatch(_normalize_reply_text(value)))
    ]


def activity_presets(values: tuple[str, ...]) -> tuple[str, ...]:
    # Traveller wording can name an existing intent without using its provider alias.
    return resolve_attraction_intent_presets(tuple(
        re.sub(r"\bhistory\b", "historic places", value, flags=re.I)
        for value in values
    ))


def _unsupported_activity(group: TravelRequestGroup) -> str | None:
    if group.kind is TravelRequestKind.ATTRACTION:
        return next((
            interest for interest in activity_interests(group)
            if _EXCLUSION.search(interest) or not activity_presets((interest,))
        ), None)
    return None


def _activity_clarification(interest: str) -> str:
    return (
        f"I couldn't match your activity preference “{interest}” to a supported search. "
        "Would you like to specify a supported activity, such as hiking, museums, "
        "beaches or wildlife, or leave this activity out?"
    )


def activity_clarification_patch(
    context: TravelContext, message: str, recent_messages: tuple[str, ...]
) -> dict | None:
    """Apply an exact supported reply to the group named by the last prompt."""
    if not recent_messages or context.awaiting_trip_decision or context.is_confirmed:
        return None
    # The app persists a traveller message before calling the backend. A
    # repeated reply can therefore follow an identical, undelivered attempt.
    previous_prompt = next(
        (entry for entry in reversed(recent_messages)
         if entry.strip().casefold() != f"Traveller: {message.strip()}".casefold()),
        None,
    )
    pending = [
        (ordinal, group, interest)
        for ordinal, group in enumerate(context.request_groups, 1)
        if (interest := _unsupported_activity(group))
        and previous_prompt == f"Assistant: {_activity_clarification(interest)}"
    ]
    if len(pending) != 1:
        return None
    ordinal, group, interest = pending[0]
    choice = re.sub(r"^\s*(?:a|an|just)\s+", "", message.strip(), flags=re.I)
    choice = re.sub(r"(?:\s+(?:instead|please))*[.!]*$", "", choice, flags=re.I)
    key = normalize_attraction_intent_text(choice)
    skip = key in {"leave this activity out", "leave it out", "skip it"}
    # A bare yes accepts the offer to leave it out, keeping the search itself.
    accepted = bool(re.fullmatch(r"(?:yes|yeah|yep|yup|ok|okay|sure|fine|whatever|anything|leave out|skip)", key))
    supported = key == "history" or any(
        key in aliases for aliases in ATTRACTION_INTENT_ALIASES.values()
    )
    if not skip and not supported and not accepted:
        return None

    remaining = [value for value in group.preferences if value != interest]
    if accepted:
        remaining = remaining or [NO_SPECIFIC_PREFERENCE]
    elif not skip:
        remaining.append(choice)
    target = {"kind": "attraction", "ordinal": ordinal}
    if not remaining:
        return {"operation": "remove", "targets": [target]}
    return {
        "operation": "replace",
        "targets": [target],
        "groups": [{
            "kind": "attraction",
            "query": remaining[0],
            "preferences": remaining,
        }],
    }


def request_preference_problem(groups: list[TravelRequestGroup]) -> str | None:
    for group in groups:
        if visit_timing_is_ambiguous(group.preferences):
            return f"How long should one visit for {group.query} last? Please give one duration."
    for group in groups:
        if group.kind is TravelRequestKind.RESTAURANT:
            exclusions = {food_exclusion_key(value) for value in group.food_avoidances}
            for value in (*group.cuisine_preferences, *group.dietary_requirements):
                if food_cuisine_key(value) in exclusions - {""}:
                    return (
                        f"You listed “{value}” as both a food preference or requirement "
                        "and an exclusion. Should I look for it or leave it out?"
                    )
        interest = _unsupported_activity(group)
        if interest is not None:
            return _activity_clarification(interest)
    return None
