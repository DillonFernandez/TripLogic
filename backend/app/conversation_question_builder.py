from __future__ import annotations

import re

from app.conversation_context_requirements import (
    MISSING_AVAILABLE_TIME,
    MISSING_DAILY_END_TIME,
    MISSING_DAILY_START_TIME,
    MISSING_FINAL_ENDING_LOCATION,
    MISSING_REQUEST_GROUPS,
    MISSING_SEARCH_LOCATION,
    MISSING_STARTING_LOCATION,
    MISSING_TRAVEL_MODE,
    MISSING_TRAVELLER_TYPE,
    MISSING_TRIP_END_DATE,
    MISSING_TRIP_START_DATE,
)
from app.conversation_models import TravelContext
from app.conversation_party import asks_for_headcount
from app.conversation_trip_window import timing_question
from app.conversation_preference_rules import (
    build_request_preference_question,
)

QUESTION_BY_MISSING_FIELD: dict[str, str] = {
    MISSING_REQUEST_GROUPS: (
        "What would you like help planning, such as attractions, "
        "hotels, restaurants, a route, or an itinerary?"
    ),
    MISSING_STARTING_LOCATION: ("Where in Sri Lanka should your trip start?"),
    MISSING_SEARCH_LOCATION: (
        "Which Sri Lankan locality should I search for these places?"
    ),
    MISSING_FINAL_ENDING_LOCATION: (
        "Where in Sri Lanka must the complete trip end?"
    ),
    MISSING_TRIP_START_DATE: ("What date will your trip start?"),
    MISSING_TRIP_END_DATE: ("What date will your trip end?"),
    MISSING_AVAILABLE_TIME: ("How much time do you have for this trip?"),
    MISSING_DAILY_START_TIME: ("What time would you like to start?"),
    MISSING_DAILY_END_TIME: ("What time must you finish?"),
    MISSING_TRAVELLER_TYPE: ("Who are you travelling with?"),
    MISSING_TRAVEL_MODE: "Will you be driving, walking, cycling, or using a wheelchair?",
}


def build_next_question(
    context: TravelContext,
    proposed_next_question: str | None = None,
) -> str | None:
    if is_relevant_question(context, proposed_next_question):
        return proposed_next_question
    question = timing_question(context.model_dump(mode="python"), context.missing_fields)
    if question is not None:
        return question
    preference_question = build_request_preference_question(context)

    if preference_question is not None:
        return preference_question

    for missing_field in context.missing_fields:
        if missing_field == MISSING_REQUEST_GROUPS and context.verified_booked_base is not None:
            return f"What would you like to plan around {context.verified_booked_base.name}, such as attractions, restaurants, or a route?"
        question = QUESTION_BY_MISSING_FIELD.get(missing_field)

        if question is not None:
            return question

    return None


def is_relevant_question(context: TravelContext, question: str | None) -> bool:
    """Treat model wording as a proposal, never as evidence a fact is missing."""
    if not question or question.count("?") != 1 or not question.rstrip().endswith("?") or asks_for_headcount(question):
        return False
    text = question.casefold()
    if re.search(r"\b(?:and|also|plus)\s+(?:what|which|who|how|where|when)\b", text):
        return False
    if re.search(r"\b(book|booking|reserve|reservation|payment|pay|purchase|rooms?|password|email|budget|crowd)\b", text):
        return False
    patterns = {
        "startingLocation": r"\b(?:where|location|place|city).*(?:start|depart|begin)\b|\b(?:start|depart|begin).*(?:where|location|place|city)\b",
        "finalEndingLocation": r"\b(?:where|location|place|city).*(?:end|finish)\b|\b(?:end|finish).*(?:where|location|place|city)\b",
        "searchLocation": r"\b(?:which|what) (?:sri lankan )?(?:city|town|locality|area|region)\b|\bwhere.*(?:search|find|look)\b",
        "tripStartDate": r"\b(?:date|day|when).*(?:start|begin|depart)\b|\b(?:start|begin|depart).*\b(?:date|day|when)\b",
        "tripEndDate": r"\b(?:date|day|when).*(?:end|finish|return)\b|\b(?:end|finish|return).*\b(?:date|day|when)\b",
        "dailyStartTime": r"\b(?:time|when).*(?:start|begin|depart)\b|\b(?:start|begin|depart).*\btime\b",
        "dailyEndTime": r"\b(?:time|when).*(?:end|finish|return)\b|\b(?:end|finish|return).*\btime\b",
        "availableTime": r"\b(?:how long|how much time|duration|hours available)\b",
        "travellerType": r"\b(?:who.*(?:with|travell)|solo|couple|family|friends|party)\b",
        "travelMode": r"\b(?:transport|travel mode|travel method|driv|walk|cycl)\w*\b|\bhow.*(?:travel|get around)\b",
        "requestGroups": r"\b(?:what|which).*(?:help|plan|looking for|place types)\b",
        "restaurantPreference": r"\b(?:eat|food|cuisine|diet|dietary|meal|dining)\b",
        "attractionPreference": r"\b(?:kinds? of places|attraction|attractions|nature|history|temples|adventure)\b",
    }
    if not re.search(r"\b(?:what|which|who|where|when|how|would|will|do|does|did|are|is|can|could|should|shall|any)\b", text):
        return True  # Asked in the traveller's own language, so English topics cannot apply.
    topics = {key for key, pattern in patterns.items() if re.search(pattern, text)}
    # "What time ... start" must not also be treated as an origin question.
    if "time" in text:
        topics -= {"startingLocation", "finalEndingLocation"}
    if "date" in text or "day" in text:
        topics -= {"startingLocation", "finalEndingLocation"}
    if "when" in text:
        if "tripStartDate" in topics and context.trip_start_date is not None:
            topics.discard("tripStartDate")
        if "tripEndDate" in topics and context.trip_end_date is not None:
            topics.discard("tripEndDate")
    needed = set(context.missing_fields)
    uncertain_topics = {
        key for uncertainty in context.uncertainties for key, pattern in patterns.items()
        if re.search(pattern, uncertainty.casefold())
    }
    for group in context.request_groups:
        if group.kind.value == "restaurant" and not any((group.preferences, group.cuisine_preferences,
                group.dietary_requirements, group.food_avoidances, group.meal_intents)):
            needed.add("restaurantPreference")
        if group.kind.value == "attraction" and not group.preferences:
            needed.add("attractionPreference")
    # One relevant supported topic only. Unknown/off-topic wording falls back safely.
    # A conflicting fact takes precedence over a different missing fact.
    relevant = uncertain_topics if context.uncertainties else needed
    # Naming the requested place type or party in passing is natural wording.
    incidental = {"attractionPreference", "restaurantPreference", "travellerType", "requestGroups"}
    return bool(topics & relevant) and (len(topics) == 1 or topics - relevant <= incidental)
