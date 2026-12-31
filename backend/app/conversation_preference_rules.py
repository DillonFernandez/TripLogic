"""Turns stated interests into the place types the app supports."""

from __future__ import annotations

import re
from app.conversation_itinerary_timing import is_visit_timing_preference, visit_timing_is_ambiguous

from app.conversation_models import (
    TravelContext,
    TravelRequestGroup,
    TravelRequestKind,
)
from app.supported_destinations import (
    Activity, Destination, activities_in, covering_destination, popular_destinations, suits_activity,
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


# Tells whether the traveller says that anything is fine.
def is_no_specific_preference_reply(text: str) -> bool:
    normalized = normalize_attraction_intent_text(text)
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


# Stores "no specific preference" for searches without one, so the question is not asked again.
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


# Asks for food or activity wishes when a search has none, using one question for both.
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


# Returns the preferences that help the search, without visit lengths and "no preference".
def provider_preferences(
    group: TravelRequestGroup,
) -> list[str]:
    return [
        preference
        for preference in group.preferences
        if preference.casefold() != NO_SPECIFIC_PREFERENCE.casefold()
        and not is_visit_timing_preference(preference)
    ]


# Shortens a cuisine to its name, so "Indian food" equals "Indian".
def food_cuisine_key(value: str) -> str:
    return re.sub(r" (?:cuisine|food|restaurants?)$", "", normalize_attraction_intent_text(value))


# Returns the cuisine or food that an exclusion such as "no seafood" is about.
def food_exclusion_key(value: str) -> str:
    return food_cuisine_key(
        re.sub(r"^\s*(?:avoid(?:ing)?|no|without|exclude)\s+", "", value, flags=re.I)
    )


_MOOD_ONLY = re.compile(
    r"(?:(?:a|an|and|or|very|really|super|somewhere|something|places?|spots?|vibes?|for|with|not|too|less|"
    r"relax(?:ed|ing)?|chill(?:ed|ing|ax)?|calm|quiet|peaceful|romantic|scenic|beautiful|pretty|cute|cosy|cozy|fun|cool|nice|"
    r"good|best|top|main|interesting|unique|special|popular|famous|well known|must sees?|must|sights?|landmarks?|highlights?|attractions?|hidden|gems?|touristy|busy|crowded|easy|gentle|"
    r"family|kid|kids|couple|couples|friendly|instagrammable|photogenic|laid back|slow|slow paced)\s*)+"
)


# Returns the activities the traveller named, without general words and moods such as "relaxing".
def activity_interests(group: TravelRequestGroup) -> list[str]:
    values = provider_preferences(group)
    if not values:
        values = [group.query]
    return [
        value for value in values
        if normalize_attraction_intent_text(strip_generic_attraction_signals(value)) not in _GENERIC_ACTIVITIES
        and (activity_presets((value,)) or not _MOOD_ONLY.fullmatch(normalize_attraction_intent_text(value)))
    ]


# Matches activities to the supported place types. "History" means historic places here.
def activity_presets(values: tuple[str, ...]) -> tuple[str, ...]:
    return resolve_attraction_intent_presets(tuple(
        re.sub(r"\bhistory\b", "historic places", value, flags=re.I)
        for value in values
    ))


# Finds an activity that is excluded or cannot be matched to a supported type.
def _unsupported_activity(group: TravelRequestGroup) -> str | None:
    if group.kind is TravelRequestKind.ATTRACTION:
        return next((
            interest for interest in activity_interests(group)
            if _EXCLUSION.search(interest) or not activity_presets((interest,))
        ), None)
    return None


# Asks for a supported activity or whether to leave this one out.
def _activity_clarification(interest: str) -> str:
    return (
        f"I couldn't match your activity preference “{interest}” to a supported search. "
        "Would you like to specify a supported activity, such as hiking, museums, "
        "beaches or wildlife, or leave this activity out?"
    )


# Applies a short reply to the question about an unsupported activity without asking the AI. A bare
# yes leaves the activity out and keeps the search. The app saves a message before sending it, so a
# repeated reply can follow an identical one that never arrived.
def activity_clarification_patch(
    context: TravelContext, message: str, recent_messages: tuple[str, ...]
) -> dict | None:
    if not recent_messages or context.awaiting_trip_decision or context.is_confirmed:
        return None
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


# Returns the names from the latest message that the reply does not already say it cannot handle.
def _unexplained(names: list[str], message: str, reply: str) -> list[str]:
    def plain(text: str) -> str:
        return " ".join(text.casefold().replace("-", " ").split())

    said = plain(reply) if re.search(r"\b(?:cannot|could not|(?:ca|could|is|are)n['’]t)\b", reply, re.I) else ""
    return [name for name in dict.fromkeys(names) if plain(name) in plain(message) and plain(name) not in said]


# Says that a search cannot be sorted by nearness to a landmark, unless the reply already does.
def near_landmark_notice(names: list[str], message: str, reply: str, groups: list[TravelRequestGroup]) -> str | None:
    areas = " ".join(group.search_location.display_name for group in groups if group.search_location).casefold()
    left = [name[:80] for name in _unexplained(names, message, reply)
            if re.sub(r"^the\s+", "", name.casefold()) not in areas]
    if not left or not groups:
        return None
    return f"I can't sort places by how close they are to {' or '.join(left)}, so the search covers the whole town."


# Says that an activity cannot be searched for, unless the reply already does. Only activities named in
# the latest message count.
def unsupported_activity_notice(names: list[str], message: str, reply: str, *, has_summary: bool) -> str | None:
    left = _unexplained(names, message, reply)
    if not left:
        return None
    named = " or ".join(f"“{name[:80]}”" for name in left)
    notice = f"I can't search for {named}, so it is not part of this search."
    return f"{notice} The place types below are used instead." if has_summary else notice


# Joins names such as "Arugam Bay, Weligama and Hikkaduwa".
def joined_names(names: list[str]) -> str:
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


# Says which places are known for an activity. Only one of them is a place, the others are places.
def known_for_sentence(activity: Activity, places: list[Destination]) -> str:
    kind = "place" if len(places) == 1 else "places"
    return f"{joined_names([place.name for place in places])} {'is a' if len(places) == 1 else 'are'} popular {kind} for {activity.name}."


# Explains how an activity without a search type of its own fits the planned towns. A town known for it
# is confirmed, and for other towns the best-known places are named.
def activity_notice(names: list[str], message: str, context: TravelContext) -> str | None:
    towns = {place.key: place for group in context.request_groups if group.kind is TravelRequestKind.ATTRACTION
             if group.search_location is not None and (place := covering_destination(group.search_location)) is not None}
    if not towns:
        return None
    lines = []
    for activity in activities_in(" , ".join(name for name in names if name.casefold() in message.casefold())):
        if activity.providers is None:
            continue
        fitting = [place for place in towns.values() if suits_activity(place, activity)]
        if fitting:
            lines.append(f"{known_for_sentence(activity, fitting)} I can't check {activity.providers}, "
                         f"so I'll look for {activity.searched} there.")
        else:
            lines.append(f"{joined_names([place.name for place in towns.values()])} "
                         f"{'is' if len(towns) == 1 else 'are'} not known for {activity.name}. "
                         f"{known_for_sentence(activity, popular_destinations(activity))} "
                         "Name one of them if you'd like to go there instead.")
    return "\n".join(lines) or None


# Returns a question when wishes are unclear, contradict each other or are not supported.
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
