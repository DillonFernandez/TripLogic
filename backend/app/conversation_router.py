"""Handles each chat message from the traveller's request to the saved reply."""

import asyncio
import json
import logging
import re
import traceback
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta, timezone
from time import perf_counter
from typing import Annotated, Any
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
    Header,
)

from app.auth import get_current_user
from app.conversation_acceptance import plan_acceptance, without_acceptance
from app.conversation_claims import (
    UNCLEAR_DETAIL,
    supported_prose,
    grounded_reply,
    routing_capability_reply,
    safe_model_question,
    safe_model_uncertainties,
    unverified_information_reply,
)
from app.conversation_context_patcher import (
    ContextPatchClarificationRequired,
    apply_conversation_interpretation,
)
from app.conversation_preference_rules import (
    NO_SPECIFIC_PREFERENCE,
    activity_clarification_patch,
    apply_no_specific_preference_reply,
    build_request_preference_question,
    near_landmark_notice,
    request_preference_problem,
    activity_notice, unsupported_activity_notice,
)
from app.conversation_party import is_literal_age_correction
from app.conversation_gps import (
    SEARCH_TARGET, apply_gps_target, gps_location_target, gps_search_area, has_search_area, search_groups_at,
)
from app.conversation_booked_base import (
    STAY_STATEMENT,
    BOOKED_STATEMENT, NEGATED_STAY, is_booked_base_reference, literal_planning_details, names_booked_hotel, refers_to_booked_base,
    requests_hotel_discovery,
)
from app.conversation_confirmation_builder import (
    build_confirmation_summary, route_sentence,
)
from app.conversation_confirmation_handler import (
    confirm_travel_context,
)
from app.conversation_recommendation_adapter import (
    ConversationRecommendationAdapterError,
)
from app.conversation_recommendation_runner import (
    generate_conversation_recommendations,
)
from app.conversation_context_requirements import (
    refresh_missing_fields,
)
from app.conversation_extraction_models import (
    ConversationInterpretation,
    ConversationInterpretationAction,
    PatchOperation,
)
from app.conversation_interpreter import (
    ConversationInterpreterOutputError,
    ConversationInterpreterTimeoutError,
    ConversationInterpreterUnavailableError,
    get_conversation_interpreter,
)
from app.conversation_itinerary_builder import (
    MAXIMUM_ITINERARY_STOPS,
    ConversationItineraryBuilderError,
    SelectedRouteOverrun,
    build_conversation_itinerary,
)
from app.conversation_recommendation_pages import (
    constraint_ranking_key,
    context_key,
    new_state as new_recommendation_page_state,
    next_page,
    pagination_target,
    rejection_target,
    ranked_groups,
)
from app.conversation_selections import (
    displayed_cards, structured_command,
    SelectionClarification, accepted_recommendations, apply_selections, current_route_selections, disliked_card,
    disliked_reference, keep_choices, reject_card, selection_command, selection_with_itinerary,
)
from app.conversation_destinations import (
    confirm_uncovered, coverage_message, decline_alternatives, declines_offer, hold_uncovered_places, named_alternative,
    destination_question, left_out_stops_notice, limit_required_stops, settled_choice, with_destination_image, with_places_on_the_way, without_foreign_places,
    without_uncovered,
)
from app.conversation_navigation import navigation_plan
from app.conversation_combined_requests import literal_combined_discovery, literal_duration_and_groups, literal_modified_deadline
from app.recommendation_warnings import has_conflict
from app.traveller_preferences import (
    preference_labels,
    REUSE_QUESTION, asks_about_preferences, collect_events, explicit_card_acceptance, reuse_reply, usual_preferences,
)
from app.conversation_route_overrun import (
    accepted_itinerary, explicitly_accepts_overrun, explicitly_declines_overrun, overrun_offer,
)
from app.conversation_weather import (
    coverage_notice, current_conditions_notice, fitted_text, load_weather_early, spoken_dates, trip_period_forecast,
    weather_answer_evidence, weather_card_data, weather_card_text, weather_fallback_text,
)
from app.plan_feasibility import plan_notice
from app.supported_destinations import activities_in, offers_destinations
from app.shared_choice_store import changed_lists, takes_part
from app.traveller_preference_store import remembered_facts, update_memories
from app.conversation_location_verifier import (
    LocationResolution,
    LocationResolutionStatus,
    resolve_sri_lankan_location,
    resolve_sri_lankan_venue,
    choose_location_candidate,
)
from app.conversation_models import (
    TravelRequestGroup,
    Identifier,
    AssistantConversationMessage,
    ConversationMessageType,
    ConversationNextAction,
    ConversationTurnOperation,
    ConversationTurnRequest,
    ConversationTurnResponse,
    FixedTravelPlaceRole,
    MAXIMUM_REQUESTED_RECOMMENDATIONS,
    TravelContext,
    TravelContextStage,
    TravelLocationSource,
    TravelLocation,
)
from app.conversation_question_builder import (
    build_next_question,
    is_relevant_question,
)
from app.conversation_titles import start_chat_title
from app.conversation_trip_window import TIMING_FIELDS, sri_lanka_now, window_problem
from app.transport import SPOKEN_MODES, mode_question, route_mode, suggested_mode, travel_signature
from app.trip_constraints import constraint_problem, literal_constraint_turn
from app.conversation_alternatives import AlternativeRequest, alternative_request, offer_alternatives
from app.conversation_scope import SCOPE_NOTICE, supported_planning_text
from app.conversation_time_parser import QUANTITY_PATTERN, parse_duration_seconds
from app.conversation_decisions import (
    ANSWERING_INTENTS, TRIP_DECISION_QUESTION, trip_decision, validate_requested_action,
)
from app.conversation_store import (
    ConversationInProgress,
    delete_conversation,
    persist_conversation_failure,
    get_processed_response,
    load_conversation_state,
    load_recommendation_pages,
    persist_conversation_response,
    validate_traveller_message,
    reserve_execution,
)
from app.conversation_edit_store import (
    HistoricalEdit, persist_historical_edit, prepare_historical_edit, release_edit,
    reserve_edit, resume_pending_edit,
)
from google.api_core.exceptions import GoogleAPICallError
from starlette.concurrency import run_in_threadpool
from app.firebase import firestore_db
from app.weather import weather_relay

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/conversation",
    tags=["Conversation"],
)


# Deletes one of the traveller's own chats with everything saved in it.
@router.post("/chats/{chat_id}/delete")
def delete_saved_chat(
    chat_id: Identifier,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> dict[str, bool]:
    delete_conversation(uid=current_user["uid"], chat_id=chat_id)
    return {"deleted": True}


# Finishes an edit that was interrupted, for example when the server restarted.
@router.post("/chats/{chat_id}/resume-edit")
def resume_saved_chat_edit(
    chat_id: Identifier,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> dict[str, bool]:
    resume_pending_edit(uid=current_user["uid"], chat_id=chat_id)
    return {"completed": True}


# Creates a check value for the details that decide which cards fit. New times, a new end point or
# access needs do not make verified choices invalid, but a change to the search does. A new travel mode
# needs a new search too, but the choices are kept for it.
def _route_pool_facts(context: TravelContext) -> str:
    return context_key(context.model_copy(update={
        **dict.fromkeys(TIMING_FIELDS), "requires_complete_itinerary": False, "fixed_places": [], "travel_modes": [],
        "travel_mode_required": False, "walking_limit_metres": None, "walking_limit_minutes": None,
        "custom_constraints": [], "accessibility_needs": [],
    }))


# Tells whether the traveller has chosen any place yet.
def _has_selected_cards(context: TravelContext) -> bool:
    return bool(context.selected_place_ids or any(group.selected_place_ids for group in context.request_groups))


_SELECT_FOR_ROUTE = (
    "Choose the places you want from the displayed cards by name or card number, "
    "then ask me to build the itinerary. "
    f"A single-day itinerary can include at most {MAXIMUM_ITINERARY_STOPS} stops, including required stops."
)


_EXTEND_ROUTE_TIME = re.compile(
    r"^(?:please\s+)?(?:(?:increase|extend|change|make|set)\s+"
    r"(?:the |our |my )?(?:available |trip |route |finish |end )?time(?: window)?\s*|"
    r"(?:give (?:us|me)|add)\s+(?=(?:\d|" + QUANTITY_PATTERN + r")\b|more time))"
    r"(?:(?P<operator>by|to|until)\s+)?(?P<value>.*?)\s*[.!]?$", re.I,
)
_ROUTE_DURATION = re.compile(
    rf"{QUANTITY_PATTERN}\s*(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)"
    rf"(?:\s+(?:and\s+)?{QUANTITY_PATTERN}\s*(?:minutes?|mins?|m|seconds?|secs?|s))*", re.I,
)


# Applies a request for more time, such as "add 2 hours" or "finish at 18:00". It accepts only a
# later finish on the same day and asks again otherwise.
def _overrun_time_correction(context: TravelContext, match: re.Match) -> tuple[TravelContext, str | None]:
    clarification = "What longer total duration, extra time, or later finish time should I use? Your time window has not changed."
    if not context.trip_start_date or not context.daily_start_time or not context.daily_end_time:
        return context, clarification
    day = context.trip_start_date
    start = datetime.combine(day, time.fromisoformat(context.daily_start_time))
    end = datetime.combine(day, time.fromisoformat(context.daily_end_time))
    value = match["value"].strip().casefold()
    operator = (match["operator"] or "").casefold()
    duration = parse_duration_seconds(value) if _ROUTE_DURATION.fullmatch(value) else None
    new_end = None
    if duration is not None and duration < 86400 and operator != "until":
        relative = operator == "by" or bool(re.match(r"(?:please )?(?:add|give)\b", match[0], re.I))
        new_end = (end if relative else start) + timedelta(seconds=duration)
    elif operator != "by":
        for fmt in ("%H:%M", "%H:%M:%S", "%I %p", "%I:%M %p", "%I%p", "%I:%M%p"):
            try:
                new_end = datetime.combine(day, datetime.strptime(value, fmt).time())
                break
            except ValueError:
                continue
    if new_end is None or new_end <= end or new_end.date() != day:
        return context, clarification
    data = context.model_dump(mode="python")
    data.update(
        daily_end_time=new_end.time().isoformat(), available_time_description=None,
        stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None,
    )
    if window_problem(data) is not None:
        return context, clarification
    return refresh_missing_fields(TravelContext.model_validate(data)), None


@dataclass(frozen=True, slots=True)
class PendingLocationVerification:
    role: str
    query: str
    resolution: LocationResolution
    request_kind: str | None = None


# Finds a verified location of this trip by name, so it is not looked up again.
def _known_location(query: str, known: list[TravelLocation]) -> TravelLocation | None:
    name, *qualifiers = [part.strip().casefold() for part in query.split(",") if part.strip()] or [""]
    matches = {
        (place.latitude, place.longitude): place for place in known if place.is_route_ready
        and name in {
            (place.locality_name or "").casefold(), place.display_name.split(",")[0].strip().casefold(),
            re.sub(r" (?:town|city)$", "", place.display_name.split(",")[0].strip().casefold()),
        }
        and all(part == "sri lanka" or part in place.display_name.casefold() for part in qualifiers)
    }
    return next(iter(matches.values())) if len(matches) == 1 else None


# Settles a venue with several matches when the traveller's message names the town of only one.
def _named_town_only(resolution: LocationResolution, traveller_text: str) -> LocationResolution:
    words = f" {re.sub(r'[^a-z0-9]+', ' ', traveller_text.casefold())} "
    matches = [place for place in resolution.candidate_locations
               if place.locality_name and f" {place.locality_name.casefold()} " in words]
    if len(resolution.candidate_locations) > 1 and len(matches) == 1:
        return LocationResolution(LocationResolutionStatus.VERIFIED, location=matches[0])
    return resolution


# Verifies all new locations of the trip and returns the first one that needs the traveller's help.
# All places are looked up at once, so a trip with five places waits only for the slowest one.
async def _verify_context_locations(
    context: TravelContext, known: list[TravelLocation] = [], traveller_text: str = "",
) -> tuple[TravelContext, PendingLocationVerification | None]:
    data = context.model_dump(mode="python")
    cache: dict[tuple, LocationResolution | BaseException] = {}
    pending = None

    # Finds a location that was verified earlier, unless the traveller still has to
    # choose between several.
    def reusable(location: TravelLocation) -> TravelLocation | None:
        if location.source is TravelLocationSource.SEARCHED and not location.verification_candidates:
            return _known_location(location.display_name, known)
        return None

    # Identifies one lookup, so the same place is not searched twice.
    def lookup_key(role: str, location: TravelLocation) -> tuple:
        return location.source, role, " ".join(location.display_name.casefold().split())

    # Looks up a hotel or venue by its name, and anything else as a town or landmark.
    async def look_up(role: str, location: TravelLocation) -> LocationResolution:
        if location.source is TravelLocationSource.FIXED_PLACE:
            return _named_town_only(
                await resolve_sri_lankan_venue(location.display_name, hotel=role == "bookedBase"), traveller_text,
            )
        resolution = await resolve_sri_lankan_location(location.display_name)
        if (not resolution.is_verified
                and (settled := settled_choice(location.display_name, resolution.candidate_locations,
                                               visited=role in {"searchLocation", "fixedPlace"})) is not None):
            return LocationResolution(LocationResolutionStatus.VERIFIED, location=settled)
        return resolution

    wanted = {}
    for _, role, _, location in _context_location_roles(context):
        if (not location.is_route_ready and not location.verification_candidates and reusable(location) is None
                and location.source in {TravelLocationSource.SEARCHED, TravelLocationSource.FIXED_PLACE}):
            wanted.setdefault(lookup_key(role, location), (role, location))
    cache.update(zip(wanted, await asyncio.gather(
        *(look_up(*item) for item in wanted.values()), return_exceptions=True,
    )))

    for path, role, kind, location in _context_location_roles(context):
        if location.is_route_ready:
            continue
        if (reused := reusable(location)) is not None:
            _set_location_path(data, path, reused)
            continue
        if location.verification_candidates:
            resolution = LocationResolution(
                status=LocationResolutionStatus.AMBIGUOUS,
                candidates=tuple(c.display_name for c in location.verification_candidates),
                candidate_locations=tuple(location.verification_candidates),
            )
        elif location.source in {TravelLocationSource.SEARCHED, TravelLocationSource.FIXED_PLACE}:
            resolution = cache[lookup_key(role, location)]
            if isinstance(resolution, BaseException):
                raise resolution
        else:
            resolution = LocationResolution(status=LocationResolutionStatus.NOT_FOUND)
        if resolution.is_verified:
            replacement = resolution.location
        else:
            replacement = location.model_copy(update={
                "verified": False,
                "verification_candidates": list(resolution.candidate_locations),
            })
            if pending is None:
                pending = PendingLocationVerification(
                    role=role, query=location.display_name, resolution=resolution, request_kind=kind,
                )
        _set_location_path(data, path, replacement)
    if pending is not None:
        data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
    return refresh_missing_fields(TravelContext.model_validate(data)), pending


# Goes through every location of the trip with its role and its place in the saved data.
def _context_location_roles(context: TravelContext):
    if context.starting_location is not None:
        yield ("starting_location",), "routeOrigin", None, context.starting_location
    for index, place in enumerate(context.fixed_places):
        role = ("bookedBase" if place == context.booked_planning_base else
                "finalEndingLocation" if place.role is FixedTravelPlaceRole.END_POINT else "fixedPlace")
        yield ("fixed_places", index, "location"), role, None, place.location
    for index, group in enumerate(context.request_groups):
        if group.search_location is not None:
            yield ("request_groups", index, "search_location"), "searchLocation", group.kind.value, group.search_location


# Writes a location to its place in the saved trip.
def _set_location_path(data: dict, path: tuple, location: TravelLocation) -> None:
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = location.model_dump(mode="python")


# Applies the traveller's reply to an open question about a location. A plain yes accepts a single
# match or the first suggested alternative, but never chooses between places that share a name. Other
# searches with the same question are answered too. A plain no drops the parts of a trip that are not
# covered.
def _apply_saved_location_choice(context: TravelContext, text: str) -> TravelContext | None:
    if (declined := decline_alternatives(context, text)) is not None:
        return declined
    for path, _, _, location in _context_location_roles(context):
        if not location.verification_candidates:
            continue
        choice = named_alternative(location, text) or choose_location_candidate(location, text)
        if choice is None and _is_simple_confirmation(text) and (
            len(location.verification_candidates) == 1 or offers_destinations(location)
        ):
            choice = location.verification_candidates[0]
        if choice is None:
            return None
        data = context.model_dump(mode="python")
        for other_path, _, _, other in _context_location_roles(context):
            if other_path == path or other.verification_candidates == location.verification_candidates:
                _set_location_path(data, other_path, choice)
                if other_path[0] == "fixed_places" and offers_destinations(other):
                    data["fixed_places"][other_path[1]]["name"] = choice.locality_name
        data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
        return refresh_missing_fields(TravelContext.model_validate(data))
    return None


# Asks which location is meant and numbers the choices.
def _location_clarification_message(
    pending: PendingLocationVerification,
) -> str:
    if len(pending.resolution.candidates) == 1 and pending.role != "bookedBase":
        if pending.resolution.candidates[0].split(",")[0].casefold() == pending.query.split(",")[0].strip().casefold():
            return f"Did you mean {pending.resolution.candidates[0]}?"
        return f"I couldn't find an exact match for {pending.query}. Did you mean {pending.resolution.candidates[0]}?"
    candidate_text = "\n".join(f"{i}. {label}" for i, label in enumerate(pending.resolution.candidates, 1))

    if pending.role == "searchLocation":
        subject = (
            f"the {pending.request_kind} search"
            if pending.request_kind is not None
            else "the place search"
        )
        question = f"Which Sri Lankan location should I use for {subject}?"
    elif pending.role == "finalEndingLocation":
        question = "Which Sri Lankan location must the complete trip end at?"
    elif pending.role == "bookedBase":
        question = "Which already-booked hotel should I use as your planning base?"
    elif pending.role == "fixedPlace":
        question = f"Which Sri Lankan location should I use for {pending.query}?"
    else:
        question = "Which Sri Lankan location should the trip start from?"

    return f"{question}\n{candidate_text}" if candidate_text else question


# Tells whether any location of the trip still needs to be verified.
def _has_unverified_context_location(context: TravelContext) -> bool:
    return any(not location.is_route_ready for _, _, _, location in _context_location_roles(context))


# Tells whether the message is only a short yes, such as "ok", "go ahead" or a thumbs up.
def _is_simple_confirmation(text: str) -> bool:
    if re.fullmatch(r"(?:[\U0001F44D\U0001F44C\u2705\u2714][\U0001F3FB-\U0001F3FF\uFE0F]*\s*)+", text.strip()):
        return True
    normalized = text.casefold().replace("’", "'")
    normalized = normalized.replace("—", " ").replace("–", " ").replace("-", " ")
    normalized = normalized.replace("'", "")
    normalized = re.sub(r"[^a-z0-9\s]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()

    if not normalized:
        return False

    polite_suffix = r"(?:\s+(?:please|pls|thanks|thank you|thx))*"
    confirmation_patterns = (
        rf"(?:yes|yes correct|correct|confirm|i confirm|confirmed|okay|ok|proceed){polite_suffix}",
        rf"(?:yes\s+)?(?:go ahead|looks good|sounds good|thats correct|that is correct|do it|give it(?:\s+to me)?){polite_suffix}",
        rf"(?:(?:yes|okay|ok)\s+)?go ahead(?:\s+and\s+(?:give|show|send)\s+(?:it|them)(?:\s+to\s+me)?(?:\s+so)?)?{polite_suffix}",
    )

    return any(
        re.fullmatch(pattern, normalized) is not None
        for pattern in confirmation_patterns
    )


# Returns the trip details that the traveller confirms, without status fields.
def _confirmation_fact_snapshot(
    context: TravelContext,
) -> dict[str, Any]:
    snapshot = context.model_dump(
        mode="json",
    )

    for state_field in (
        "revision",
        "stage",
        "missing_fields",
        "confirmation_summary",
        "is_confirmed",
        "allow_overlong_route",
        "destination_image",
    ):
        snapshot.pop(state_field, None)

    return snapshot


# Returns the confirmed details without open questions, to see whether a message changed any fact.
def _settled_facts(context: TravelContext) -> dict[str, Any]:
    facts = _confirmation_fact_snapshot(context)
    return {key: value for key, value in facts.items() if key not in {"uncertainties", "unresolved_travel_mode"}}


# Tells whether two versions describe the same trip, even if only one asks for a complete itinerary.
def _same_trip_for_itinerary(before: TravelContext, after: TravelContext) -> bool:
    ignored = {"requires_complete_itinerary"}
    first, second = (_confirmation_fact_snapshot(context) for context in (before, after))
    return ({key: value for key, value in first.items() if key not in ignored}
            == {key: value for key, value in second.items() if key not in ignored})


# Tells whether the traveller has seen a summary that still matches the trip.
def _has_current_confirmation_summary(context: TravelContext) -> bool:
    return (
        context.is_ready_for_confirmation
        and window_problem(context.model_dump(mode="python")) is None
        and bool(context.confirmation_summary)
        and context.confirmation_summary == build_confirmation_summary(context)
    )


# Keeps the saved cards usable after a change to the trip details that does not affect the search.
def _pages_for_context(pages: dict, before: TravelContext, after: TravelContext) -> dict:
    revised = {**pages, "contextKey": context_key(after)}
    revised.setdefault("alternativeEvidenceKey", pages["contextKey"])
    if constraint_ranking_key(before) != constraint_ranking_key(after):
        revised.setdefault("constraintRankingKey", constraint_ranking_key(before))
    if travel_signature(before) != travel_signature(after):
        revised.setdefault("searchedModes", travel_signature(before))
    return revised


# Tells whether the saved cards were found for another way to travel than the trip has now.
def _searched_for_other_mode(pages: dict, context: TravelContext) -> bool:
    signature = travel_signature(context)
    return pages.get("searchedModes", signature) != signature


# Prepares the summary and waits for the traveller to confirm it.
def _awaiting_confirmation(context: TravelContext) -> TravelContext:
    return TravelContext.model_validate({
        **context.model_dump(mode="python"),
        "stage": TravelContextStage.AWAITING_CONFIRMATION,
        "is_confirmed": False,
        "confirmation_summary": build_confirmation_summary(context),
    })


# No stated length, or just a day such as "a full day".
_WHOLE_DAY = re.compile(r"(?:(?:for )?(?:the |a |an |one |1 |single )?(?:(?:full|whole|entire|single|calendar|all) ?)?days?(?: trip)?)?", re.I)
# A question for the time that repeats no time from the message, unlike "Do you mean 7 AM or 7 PM?"
_OPEN_TIME_QUESTION = re.compile(r"(?:what|which) time\b[^?\d]*\?", re.I)
_TIME_HINT = re.compile(r"\b(?:\d{1,2}(?:[:.]\d\d)?\s*(?:am|pm|o'?clock|hours?|hrs?)|morning|noon|afternoon|evening|night|sunrise|sunset|early|late)\b", re.I)


# Tells whether the traveller leaves the answer to the app, as in "you choose" or "not sure".
def _leaves_it_open(text: str) -> bool:
    return _is_simple_confirmation(text) or bool(re.fullmatch(
        r"(?:idk[ ,]+)?(?:idk|dunno|i don'?t (?:know|mind|care)|any(?:thing|time|where)?|whatever|whenever|wherever|either|you (?:choose|decide|pick)|"
        r"u (?:choose|decide|pick)|up to (?:you|u)|not sure|no idea|doesn'?t matter|surprise me|yeah|yep|yup|sure|go on(?: then)?)"
        r"(?: (?:is )?(?:fine|ok|okay|good|works))?[.! ]*", text.strip().casefold().replace("’", "'"),
    ))


_ACCEPTED_SUMMARY_TEXT = "Your trip details are confirmed. Your recommendations are ready."
_KEPT_PLAN_TEXT = "Great, we'll continue with your current plan."


# Tells whether a short reply that the AI read as a yes accepts the summary in the traveller's own
# words. Any sign of doubt, a condition or a change beside the acceptance rules that out.
def _is_natural_summary_acceptance(text: str) -> bool:
    normalized = without_acceptance(text)
    return bool(text.strip()) and "?" not in text and len(text.split()) <= 20 and not re.search(
        r"\b(?:no|nah|nope|not|never|dont|doesnt|isnt|wrong|reject|cancel|wait|hold|maybe|perhaps|unsure|uncertain|"
        r"except|but|unless|if|later|change|instead|actually|almost|nearly|\d+|"
        r"make|keep|build|create|add|remove|find|set|use|itinerary)\b", normalized,
    )


# Tells whether the message only asks something and changes nothing about the trip.
def _asks_question_only(interpretation: ConversationInterpretation) -> bool:
    return (
        not interpretation.context_patch.model_dump(exclude_none=True)
        and (interpretation.weather_query is not None or bool(interpretation.memory_updates)
             or interpretation.assistant_reply is not None
             and interpretation.response_intent.value in ANSWERING_INTENTS)
    )


# Tells whether the traveller clearly accepts the summary. Questions, conditions and numbers never
# count, because only a real acceptance may start a search.
def _is_explicit_summary_acceptance(text: str) -> bool:
    if "?" in text:
        return False
    if _is_simple_confirmation(text) or plan_acceptance(text) is not None:
        return True
    normalized = re.sub(
        r"[^a-z0-9\s]", " ", text.casefold().replace("’", "'").replace("'", ""),
    )
    normalized = " ".join(normalized.split())
    if normalized in {"no changes", "no further changes"}:
        return True
    normalized = " ".join(re.sub(r"\bno (?:further )?changes\b", " ", normalized).split())
    if _is_simple_confirmation(normalized):
        return True
    if re.search(
        r"\b(?:no|not|never|dont|reject|cancel|wait|hold|maybe|perhaps|unsure|"
        r"uncertain|except|but|unless|if|\d+)\b", normalized,
    ):
        return False
    acceptance_patterns = (
        r"\bi (?:confirm|accept|approve) (?:the|this|that|these|your) (?:summary|(?:trip )?details|plan)\b",
        r"\bi agree (?:with|to) (?:the|this|that|your) (?:summary|trip details|plan)\b",
        r"\b(?:everything|all (?:the )?details|(?:the|this|that|your) summary) "
        r"(?:is|are|looks) (?:correct|right|accurate|good)\b",
        r"\b(?:looks|sounds) good to me\b",
        r"\byes (?:thats|that is) (?:exactly )?(?:correct|right|what i want)\b",
    )
    return any(re.search(pattern, normalized) for pattern in acceptance_patterns)


# Tells whether the saved messages show that the summary was reviewed and accepted. An older version
# could save a confirmation without a reply, so the saved flag alone is not enough. Asking for the
# itinerary only adds planning notes to a summary that was already accepted.
def _has_recorded_summary_acceptance(
    context: TravelContext, recent_messages: tuple[str, ...],
) -> bool:
    shown = False
    summaries = {context.confirmation_summary}
    if context.requires_complete_itinerary:
        earlier = context.model_copy(update={"requires_complete_itinerary": False})
        if earlier.is_ready_for_confirmation:
            summaries.add(build_confirmation_summary(earlier))
    summaries = {text for summary in summaries if summary
                 for text in (summary, _apply_conversation_punctuation_style(summary))}
    for message in recent_messages:
        if message.startswith("Assistant: ") and any(
            message == f"Assistant: {summary}" or message.endswith(f"\n\n{summary}") for summary in summaries
        ):
            shown = True
        elif shown and message.startswith((f"Assistant: {_ACCEPTED_SUMMARY_TEXT}", f"Assistant: {_KEPT_PLAN_TEXT}")):
            return True
        elif shown and message.startswith("Traveller: "):
            reply = message.removeprefix("Traveller: ")
            if _is_explicit_summary_acceptance(reply) or _is_natural_summary_acceptance(reply):
                return True
    return False


# Gives all replies the same plain punctuation, without dashes, semicolons or Markdown stars. Times,
# links and words with a hyphen stay as they are.
def _apply_conversation_punctuation_style(
    text: str,
) -> str:
    time_colon_token = "\ue000"

    styled = re.sub(
        r"(?<=\d):(?=\d)",
        time_colon_token,
        text,
    )
    styled = re.sub(r"(?m)^\s*[-*]\s+", "• ", styled)
    styled = styled.replace("**", "")
    styled = re.sub(r"(?<=\w)-(?=\w)", "\ue001", styled)
    styled = styled.replace("://", "\ue002")

    styled = re.sub(r"(?<=\d)\s*[—–]\s*(?=\d)", " to ", styled)
    styled = re.sub(r"[ \t]*[—–][ \t]*|[ \t]+-[ \t]+", ", ", styled)
    styled = styled.replace("-", " ")
    styled = styled.replace(";", ",")

    styled = styled.replace(
        time_colon_token,
        ":",
    ).replace("\ue001", "-").replace("\ue002", "://")

    styled = re.sub(
        r"[ \t]{2,}",
        " ",
        styled,
    )

    styled = re.sub(
        r" *\n *",
        "\n",
        styled,
    )

    return styled.strip()


# Turns an open point into a question. If more places are wanted than the app can return, it offers
# the largest number.
def _uncertainty_clarification_message(uncertainty: str) -> str:
    normalized = " ".join(uncertainty.casefold().split())
    requested_numbers = [
        int(value)
        for value in re.findall(r"\b\d+\b", normalized)
    ]
    count_uncertainty = (
        "requestedcount" in normalized
        or "requested count" in normalized
        or ("request" in normalized and "capacity" in normalized)
    )

    over_capacity = any(
        value > MAXIMUM_REQUESTED_RECOMMENDATIONS
        for value in requested_numbers
    ) or (
        any(
            marker in normalized
            for marker in ("greater than", "exceeds", "above", "over")
        )
        and MAXIMUM_REQUESTED_RECOMMENDATIONS in requested_numbers
    )

    if count_uncertainty and over_capacity:
        return (
            "Trip Logic can currently return up to "
            f"{MAXIMUM_REQUESTED_RECOMMENDATIONS} verified recommendations "
            "for this request. Would you like me to use "
            f"{MAXIMUM_REQUESTED_RECOMMENDATIONS}?"
        )

    if "?" in uncertainty:
        return uncertainty.strip()
    return f"Could you clarify this detail? {uncertainty}"


# Returns the traveller's first name for a friendlier reply.
def _first_name_from_user(
    current_user: dict[str, Any],
) -> str | None:
    raw_name = (
        current_user.get("name")
        or current_user.get("displayName")
        or current_user.get("display_name")
    )

    if not isinstance(raw_name, str):
        return None

    normalized_name = " ".join(raw_name.strip().split())

    if not normalized_name:
        return None

    return normalized_name.split(" ", 1)[0]


# Receives one chat message. If it fails, the error is saved in the chat, but only for the reserved
# message and its owner. The log keeps the place of the failure, because the traveller sees only a
# plain sentence, and a failure to save the error never replaces the original response.
@router.post(
    "/turn",
    response_model=ConversationTurnResponse,
    response_model_by_alias=True,
)
async def conversation_turn_endpoint(
    request: ConversationTurnRequest,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
    x_weather_relay: Annotated[str | None, Header()] = None,
) -> ConversationTurnResponse:
    try:
        with weather_relay(current_user["uid"], request.request_id, supported=x_weather_relay == "1"):
            return await process_conversation_turn(request, current_user)
    except ConversationInProgress:
        raise
    except Exception as error:
        origin = traceback.extract_tb(error.__traceback__)[-1]
        logger.warning("TRIP_LOGIC_TURN_FAILED type=%s at=%s:%s", type(error).__name__,
                       origin.name, origin.lineno)
        try:
            await run_in_threadpool(
                persist_conversation_failure,
                uid=current_user["uid"],
                request=request,
                status_code=error.status_code if isinstance(error, HTTPException) else 500,
            )
        except Exception as failure:
            logger.warning("TRIP_LOGIC_FAILURE_NOT_SAVED type=%s", type(failure).__name__)
        raise


# Handles a new message directly and prepares the chat first when an older message is edited. The
# chat is given free again even if the edit fails.
async def process_conversation_turn(
    request: ConversationTurnRequest,
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
) -> ConversationTurnResponse:
    if request.operation is not ConversationTurnOperation.EDIT_MESSAGE:
        return await _process_conversation_turn(request, current_user)
    uid = current_user["uid"]
    await run_in_threadpool(
        resume_pending_edit, uid=uid, chat_id=request.chat_id, matching_request=request,
    )
    saved = await run_in_threadpool(get_processed_response, uid=uid, request=request)
    if saved is not None:
        return saved
    prepared = await run_in_threadpool(prepare_historical_edit, uid=uid, request=request)
    edit = await run_in_threadpool(reserve_edit, prepared)
    try:
        return await _process_conversation_turn(request, current_user, edit=edit)
    finally:
        await run_in_threadpool(release_edit, edit)


# Handles one message from reading it to saving the reply. Only a clear acceptance of the full
# summary may start a search. An unclear or unsupported change is refused as a whole, so known
# details stay correct. A question is answered before the next detail is asked for, and the backend
# decides what is still needed, even if the AI suggests another question.
async def _process_conversation_turn(
    request: ConversationTurnRequest,
    current_user: dict[str, Any],
    *,
    edit: HistoricalEdit | None = None,
) -> ConversationTurnResponse:
    request_started_at = perf_counter()

    load_state_seconds = 0.0
    interpret_seconds = 0.0
    recommendation_seconds = 0.0
    itinerary_seconds = 0.0

    uid = current_user["uid"]
    traveller_first_name = _first_name_from_user(current_user)

    load_state_started_at = perf_counter()
    if edit is None:
        stored_response, state = await asyncio.gather(
            run_in_threadpool(get_processed_response, uid=uid, request=request),
            run_in_threadpool(load_conversation_state, uid=uid, request=request),
            return_exceptions=True,
        )
        for outcome in (stored_response, state):
            if isinstance(outcome, BaseException):
                raise outcome
            if outcome is stored_response and stored_response is not None:
                return stored_response
        validated = await run_in_threadpool(validate_traveller_message, state=state, request=request)
        if isinstance(validated, dict) and validated.get("requestId") == request.request_id:
            reservation = await run_in_threadpool(reserve_execution, state, request)
            if isinstance(reservation, ConversationTurnResponse):
                return reservation
            request._execution_token = reservation
            state = replace(state, execution_token=reservation)
        start_chat_title(state, request)
    else:
        state = edit.state

    if edit is None and request.waiting_location_text and request.device_location is None:
        state = replace(state, recent_messages=(
            *state.recent_messages, f"Traveller: {request.waiting_location_text}",
            "Assistant: Trip Logic needs your location for that. Allow location access or type a town.",
        ))

    load_state_seconds = perf_counter() - load_state_started_at

    planning_text, excluded_scope = supported_planning_text(request.text)
    profile = state.traveller_preferences
    pending_reuse = bool(state.recent_messages and state.recent_messages[-1].startswith("Assistant:")
                         and state.recent_messages[-1].endswith(REUSE_QUESTION))
    reuse_choice = reuse_reply(planning_text, pending_reuse) if (
        edit is None and not excluded_scope and not state.context.awaiting_trip_decision
    ) else None
    card_acceptance = explicit_card_acceptance(planning_text) if (
        edit is None and not excluded_scope and state.context.is_confirmed
        and not _is_explicit_summary_acceptance(planning_text)
        and not explicitly_accepts_overrun(planning_text)
    ) else None
    learning_cards = []
    saved_groups = []
    accepts_overrun = edit is None and not excluded_scope and explicitly_accepts_overrun(request.text)
    declined_overrun_page = None
    if (edit is None and not excluded_scope and state.context.is_confirmed
            and _has_selected_cards(state.context) and explicitly_declines_overrun(request.text)):
        saved = await run_in_threadpool(load_recommendation_pages, state)
        if saved is not None and saved[0].get("pendingRouteOverrun"):
            declined_overrun_page = saved[0]
    if excluded_scope and _is_explicit_summary_acceptance(planning_text):
        planning_text = ""
    evidence_notice = (
        SCOPE_NOTICE if excluded_scope and not planning_text else None
    )
    unverified_notice = routing_capability_reply(planning_text) or unverified_information_reply(planning_text)
    planning_details = literal_planning_details(planning_text, has_booked_base=state.context.booked_planning_base is not None)
    combined_discovery = literal_combined_discovery(planning_text)
    compound_correction = literal_duration_and_groups(planning_text) if state.context.request_groups else None
    modified_deadline = literal_modified_deadline(planning_text) if state.context.request_groups else None
    constraint_literals = literal_constraint_turn(planning_text, state.context.custom_constraints)
    gps_target, simple_gps = gps_location_target(planning_text, has_area=has_search_area(state.context))
    alternatives = alternative_request(planning_text, state.recent_messages) if evidence_notice is None else None
    if alternatives is not None and alternatives.nearby and (
        not alternatives.group_ids(state.context) or gps_target == SEARCH_TARGET and request.device_location is not None
    ):
        alternatives = None
    if alternatives is not None and gps_target == SEARCH_TARGET:
        gps_target = None
    if request.device_location is not None and gps_target is None:
        request = request.model_copy(update={"device_location": None})
    gps_area = gps_search_area(request.device_location, state.context) if gps_target == SEARCH_TARGET else None
    gps_waiting = gps_target is not None and request.device_location is None and gps_area is None
    rejected_group = rejection_target(planning_text, state.recent_messages) if evidence_notice is None else None
    page_target = rejected_group if rejected_group is not None else pagination_target(planning_text, state.recent_messages)
    if page_target is not None and rejected_group is None and (
        not state.context.request_groups or re.search(r"\b(?:month|week|weekend|day|year|time|morning)\b", planning_text, re.I)
    ):
        page_target = None
    if alternatives is not None:
        page_target = ""
    build_choice = selection_with_itinerary(planning_text) if page_target is None and evidence_notice is None else None
    selection_text = build_choice or (
        selection_command(planning_text) if page_target is None and evidence_notice is None else None)
    if (selection_text is None and evidence_notice is None and _is_simple_confirmation(planning_text) and state.recent_messages
            and (offered := re.search(r"Would you like me to add ([^?\n]+)\?$", state.recent_messages[-1]))):
        selection_text = f"add {offered[1]}"
    extend_time = _EXTEND_ROUTE_TIME.fullmatch(planning_text.strip()) if page_target is None and evidence_notice is None else None
    route_time_context, route_time_reply = None, None
    if extend_time is not None and state.context.is_confirmed and _has_current_confirmation_summary(state.context):
        saved = await run_in_threadpool(load_recommendation_pages, state)
        if saved is not None and saved[0].get("routeOverrun") is True:
            route_time_context, route_time_reply = _overrun_time_correction(state.context, extend_time)
            selection_text = None
    location_choice_context = _apply_saved_location_choice(state.context, planning_text)
    clarified_activity = activity_clarification_patch(
        state.context, planning_text, state.recent_messages
    )
    party_correction = not state.context.awaiting_trip_decision and is_literal_age_correction(planning_text)
    unresolved_location_reply = (
        any(location.verification_candidates for _, _, _, location in _context_location_roles(state.context))
        and (planning_text.strip().casefold().rstrip(".!?") in {"yes", "no", "maybe", "not sure", "okay", "ok"}
             or _is_explicit_summary_acceptance(request.text))
    )
    accepted_plan = None if excluded_scope else plan_acceptance(request.text)
    confirmation_fast_path = (
        state.context.stage is TravelContextStage.AWAITING_CONFIRMATION
        and _has_current_confirmation_summary(state.context)
        and (_is_simple_confirmation(request.text) or accepted_plan is not None)
    )
    confirmation_review_fast_path = (
        not confirmation_fast_path
        and not state.context.is_confirmed
        and state.context.is_ready_for_confirmation
        and (_is_simple_confirmation(request.text) or accepted_plan is not None and not pending_reuse)
    )
    last_reply = state.recent_messages[-1] if state.recent_messages else ""
    kept_plan_reply = None
    if edit is None and evidence_notice is None and declined_overrun_page is None and not accepts_overrun:
        if state.context.awaiting_trip_decision and accepted_plan in {"keep", "praise"}:
            kept_plan_reply = "Great, your plan stays as it is. Tell me whenever you want to change something or start a new trip."
        elif (state.context.is_confirmed and not state.context.awaiting_trip_decision and accepted_plan == "keep"
                and _has_current_confirmation_summary(state.context) and not last_reply.rstrip().endswith("?")):
            kept_plan_reply = _KEPT_PLAN_TEXT + (
                "" if not state.context.requires_complete_itinerary
                else " Ask me to build the itinerary when you're ready." if _has_selected_cards(state.context)
                else f" {_SELECT_FOR_ROUTE}")
    if kept_plan_reply is not None:
        selection_text = build_choice = page_target = rejected_group = card_acceptance = alternatives = None

    card_dislike = None
    if (edit is None and not excluded_scope and evidence_notice is None and page_target is None
            and state.context.is_confirmed and _has_current_confirmation_summary(state.context)
            and (disliked := disliked_reference(planning_text)) is not None
            and (saved := await run_in_threadpool(load_recommendation_pages, state)) is not None):
        try:
            if (card := disliked_card(disliked, state.context, *saved)) is not None:
                card_dislike = (card, *saved)
        except SelectionClarification as error:
            card_dislike = str(error)

    interpret_started_at = perf_counter()
    saved_results = None
    card_question = None
    unclear_selection = None
    if selection_text is not None and edit is None:
        if state.context.is_confirmed and _has_current_confirmation_summary(state.context):
            saved_results = await run_in_threadpool(load_recommendation_pages, state)
        try:
            if saved_results is None:
                raise SelectionClarification("No displayed cards.")
            apply_selections(selection_text, state.context, *saved_results)
        except SelectionClarification as error:
            unclear_selection, selection_text = selection_text, None
            if saved_results is not None and build_choice is None and not str(error).startswith("I could not match"):
                card_question = str(error)
            build_choice = None

    # Asks the AI to read the message with the trip, recent messages and cards on screen. Saved
    # results are loaded only when a finished summary exists.
    async def interpret_message() -> ConversationInterpretation:
        nonlocal saved_results
        if state.context.request_groups and _has_current_confirmation_summary(state.context):
            saved_results = await run_in_threadpool(load_recommendation_pages, state)
        return await get_conversation_interpreter().interpret(
            traveller_message=planning_text, current_context=state.context,
            recent_messages=state.recent_messages, traveller_name=traveller_first_name,
            displayed_recommendations=displayed_cards(state.context, *saved_results) if saved_results else (),
            remembered=remembered_facts(profile),
            saved_preferences=preference_labels(profile) if asks_about_preferences(planning_text) else (),
        )

    try:
        edited_interpretation = (
            await interpret_message()
            if edit is not None and planning_text else None
        )
        if accepts_overrun or declined_overrun_page is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        elif (reuse_choice is not None or card_acceptance is not None or card_dislike is not None
                or kept_plan_reply is not None):
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        elif compound_correction is not None:
            interpretation = ConversationInterpretation.model_validate({
                "action": "correctInformation", "contextPatch": {
                    "availableTimeDescription": {"operation": "set", "value": f"{compound_correction[0]} calendar days"},
                },
            })
        elif modified_deadline is not None:
            interpretation = ConversationInterpretation.model_validate({
                "action": "correctInformation", "contextPatch": {
                    "dailyEndTime": {"operation": "set", "value": modified_deadline},
                },
            })
        elif combined_discovery is not None:
            interpretation = ConversationInterpretation.model_validate({
                "action": "continueCurrentRequest", "contextPatch": {
                    "requestGroups": {"operation": "add", "groups": combined_discovery[0]},
                },
            })
        elif gps_waiting or (simple_gps and request.device_location is not None):
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CORRECT_INFORMATION)
        elif planning_details:
            interpretation = ConversationInterpretation.model_validate({"action": "correctInformation", "contextPatch": planning_details})
        elif selection_text is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.SELECT_RECOMMENDATION)
        elif route_time_context is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CORRECT_INFORMATION)
        elif constraint_literals:
            interpretation = ConversationInterpretation.model_validate({
                "action": "correctInformation", "contextPatch": {"customConstraintQuotes": constraint_literals},
            })
        elif page_target is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.SHOW_MORE)
        elif evidence_notice is not None:
            interpretation = ConversationInterpretation(
                action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST,
                response_intent="askTravelQuestion",
            )
        elif state.context.awaiting_trip_decision and _is_simple_confirmation(request.text) and not suggested_mode(last_reply):
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        elif location_choice_context is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CORRECT_INFORMATION)
        elif clarified_activity is not None:
            interpretation = ConversationInterpretation.model_validate({
                "action": "correctInformation",
                "contextPatch": {"requestGroups": clarified_activity},
            })
        elif party_correction and (
            not any(location.verification_candidates for _, _, _, location in _context_location_roles(state.context))
        ):
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CORRECT_INFORMATION)
        elif unresolved_location_reply:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        elif _is_simple_confirmation(request.text) and window_problem(state.context.model_dump(mode="python")) is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        elif confirmation_fast_path:
            interpretation = ConversationInterpretation(
                action=ConversationInterpretationAction.CONFIRM_SUMMARY,
            )
        elif confirmation_review_fast_path:
            interpretation = ConversationInterpretation(
                action=(
                    ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST
                ),
            )
        else:
            interpretation = edited_interpretation or await interpret_message()

        interpret_seconds = perf_counter() - interpret_started_at
    except ConversationInterpreterTimeoutError as error:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Trip Logic could not complete this request in time. Please try again.",
        ) from error
    except ConversationInterpreterUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Trip Logic is temporarily unavailable. Please try again.",
        ) from error
    except ConversationInterpreterOutputError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Trip Logic could not process this message. Your conversation was not changed. Please try again.",
        ) from error

    interpretation = interpretation.model_copy(update={
        "uncertainties": safe_model_uncertainties(interpretation.uncertainties, interpretation.proposed_next_question),
        "proposed_next_question": safe_model_question(interpretation.proposed_next_question),
    })
    interpretation = without_foreign_places(interpretation, planning_text)
    interpretation = with_places_on_the_way(interpretation, planning_text)
    interpretation, left_out_stops = limit_required_stops(interpretation, state.context, planning_text)
    if gps_target is not None and not gps_waiting:
        interpretation = apply_gps_target(interpretation, gps_target)

    extracted = interpretation.context_patch
    supplied = " ".join(planning_text.casefold().split())
    if not planning_details and (extracted.booked_hotel_name or extracted.booked_hotel_stay):
        hotel_name = extracted.booked_hotel_name
        literal_hotel = (hotel_name and hotel_name.casefold() in supplied
                         and (BOOKED_STATEMENT.search(supplied) or STAY_STATEMENT.search(supplied)
                              or names_booked_hotel(supplied, hotel_name)) and not NEGATED_STAY.search(supplied))
        stay = extracted.booked_hotel_stay
        hotel_updates = {
            "booked_hotel_name": hotel_name if literal_hotel else None,
            "booked_hotel_stay": stay if literal_hotel and stay and stay.casefold() in supplied else None,
        }
        if literal_hotel and extracted.request_groups and not re.search(
            r"\b(?:find|suggest|recommend|show|need|looking for)\b[^.;]*\b(?:hotel|hotels|accommodation|lodging)\b", supplied,
        ):
            group_patch = extracted.request_groups
            groups = [group for group in group_patch.groups if group.kind.value != "hotel"]
            if len(groups) != len(group_patch.groups):
                hotel_updates["request_groups"] = group_patch.model_copy(update={"groups": groups}) if groups else None
        interpretation = interpretation.model_copy(update={"context_patch": extracted.model_copy(update=hotel_updates)})
    extracted = interpretation.context_patch
    if (state.context.booked_planning_base is not None and refers_to_booked_base(planning_text)
            and not requests_hotel_discovery(planning_text)):
        group_patch = extracted.request_groups
        if group_patch and group_patch.operation in {PatchOperation.ADD, PatchOperation.REPLACE}:
            groups = [group for group in group_patch.groups if group.kind.value != "hotel"]
            if len(groups) != len(group_patch.groups):
                if group_patch.operation is PatchOperation.REPLACE and group_patch.targets:
                    group_patch = None
                else:
                    group_patch = group_patch.model_copy(update={"groups": groups}) if groups else None
            if group_patch:
                groups = [
                    group.model_copy(update={"search_location_text": None})
                    if group.search_location_text and is_booked_base_reference(group.search_location_text)
                    else group
                    for group in group_patch.groups
                ]
                group_patch = group_patch.model_copy(update={"groups": groups})
        action = interpretation.action
        if action is ConversationInterpretationAction.START_NEW_TRIP and trip_decision(planning_text, interpretation) != "new":
            action = ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST
        interpretation = interpretation.model_copy(update={
            "action": action,
            "context_patch": extracted.model_copy(update={"request_groups": group_patch}),
        })
    extracted = interpretation.context_patch
    if (extracted.starting_location is not None and extracted.starting_location.source == "venue"
            and not all(part.strip().casefold() in supplied for part in extracted.starting_location.search_text.split(","))):
        interpretation = interpretation.model_copy(update={"context_patch": extracted.model_copy(update={"starting_location": None})})

    if (interpretation.action is ConversationInterpretationAction.START_NEW_TRIP and not state.context.request_groups
            and not state.context.awaiting_trip_decision and trip_decision(planning_text, interpretation) != "new"):
        interpretation = interpretation.model_copy(update={"action": ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST})

    booked_base = state.context.verified_booked_base
    if (interpretation.action is ConversationInterpretationAction.START_NEW_TRIP
            and booked_base is not None and not state.context.request_groups
            and interpretation.context_patch.request_groups is not None
            and booked_base.name.casefold() in supplied
            and trip_decision(planning_text, interpretation) != "new"):
        interpretation = interpretation.model_copy(update={"action": ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST})

    if (
        interpretation.action is ConversationInterpretationAction.CONFIRM_SUMMARY
        and interpretation.context_patch.model_dump(exclude_none=True)
    ):
        interpretation = interpretation.model_copy(update={
            "action": ConversationInterpretationAction.CORRECT_INFORMATION,
        })

    if interpretation.action is ConversationInterpretationAction.UNKNOWN and (
        state.context.request_groups or state.context.trip_start_date or state.context.starting_location
    ) and not interpretation.recommendation_actions:
        interpretation = interpretation.model_copy(update={"action": ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST})
    decision_reply = None
    decision = None
    requested_interpretation_action = interpretation.action.value
    resolved_selection = None
    if (selection_text is None and page_target is None and evidence_notice is None
            and not interpretation.requires_clarification
            and not interpretation.context_patch.model_dump(exclude_none=True)):
        card_actions = interpretation.recommendation_actions
        kinds = {item.action.value for item in card_actions} or {interpretation.action.value}
        if kinds <= {"showMore", "rejectResults", "reject"}:
            page_target = next((item.group.query for item in card_actions if item.group and item.group.query), "")
            if len(state.context.request_groups) == 1:
                page_target = ""
            if kinds != {"showMore"}:
                rejected_group = page_target
        elif card_actions and saved_results is not None:
            resolved_selection = structured_command(card_actions)
            if resolved_selection and interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY:
                build_choice = resolved_selection
            selection_text = selection_command(planning_text, explicit_action=True) or resolved_selection
        if page_target is not None or selection_text is not None:
            interpretation = interpretation.model_copy(update={"recommendation_actions": []})
    if selection_text is None and page_target is None and evidence_notice is None and (
        interpretation.action in {
            ConversationInterpretationAction.SELECT_RECOMMENDATION,
            ConversationInterpretationAction.REMOVE_RECOMMENDATION,
            ConversationInterpretationAction.REPLACE_RECOMMENDATION,
        }
        and not interpretation.context_patch.model_dump(exclude_none=True)
        and not interpretation.requires_clarification
    ):
        selection_text = selection_command(planning_text, explicit_action=True)
    # Keeps the clear choices of a message when only one part of it needs a question.
    names_cards = bool(interpretation.recommendation_actions) or (
        interpretation.action is ConversationInterpretationAction.SELECT_RECOMMENDATION)
    if (selection_text is None and page_target is None and saved_results is not None
            and (card_question is not None or unclear_selection is not None and build_choice is None and names_cards)
            and not interpretation.context_patch.model_dump(exclude_none=True)):
        try:
            apply_selections(unclear_selection, state.context, *saved_results, partial=True)
        except SelectionClarification:
            pass
        else:
            selection_text = unclear_selection
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
    action_validation = validate_requested_action(
        interpretation, state.context, request.device_location, planning_text,
        saved_page_request=page_target is not None,
        saved_selection_request=selection_text is not None,
    )
    if card_question is not None and (action_validation.explanation or "").startswith("I could not match that to a place"):
        action_validation = replace(action_validation, explanation=card_question)
    if kept_plan_reply is not None:
        decision_reply = kept_plan_reply
    elif (state.context.awaiting_trip_decision and action_validation.explanation is None and evidence_notice is None
            and page_target is None and selection_text is None and card_acceptance is None and card_dislike is None
            and not _asks_question_only(interpretation)):
        decision = trip_decision(planning_text, interpretation)
        if decision is None:
            decision_reply = TRIP_DECISION_QUESTION
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        else:
            interpretation = interpretation.model_copy(update={"action": (
                ConversationInterpretationAction.START_NEW_TRIP if decision == "new"
                else ConversationInterpretationAction.MODIFY_CURRENT_TRIP
            )})
            if not interpretation.context_patch.model_dump(exclude_none=True):
                decision_reply = ("Let's start a new trip. What would you like help planning?" if decision == "new"
                                  else "I'll keep the current trip details. What would you like to change?")

    if action_validation.explanation is not None:
        interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        location_choice_context = None

    question_only = _asks_question_only(interpretation) or (
        unverified_notice is not None and interpretation.action is not ConversationInterpretationAction.CONFIRM_SUMMARY
        and not interpretation.context_patch.model_dump(exclude_none=True)
    )
    patch_needs_clarification = False
    held_question = None
    try:
        keep_current_facts = (
            evidence_notice is not None
            or question_only and not (gps_target or party_correction or location_choice_context or clarified_activity)
            or gps_waiting
            or page_target is not None
            or selection_text is not None
            or reuse_choice is not None
            or card_acceptance is not None
            or card_dislike is not None
            or action_validation.explanation is not None
            or (state.context.awaiting_trip_decision and decision is None)
            or (decision == "modify" and decision_reply is not None)
            or kept_plan_reply is not None
        )
        patched_context = route_time_context or (state.context if keep_current_facts else apply_conversation_interpretation(
            current_context=location_choice_context or state.context,
            interpretation=interpretation,
            traveller_message=planning_text,
            device_location=request.device_location,
            confirmed_question=(
                state.recent_messages[-1].removeprefix("Assistant: ").rsplit("\n", 1)[-1]
                if _is_simple_confirmation(planning_text) and state.recent_messages
                and state.recent_messages[-1].startswith("Assistant: ") and state.recent_messages[-1].rstrip().endswith("?") else None
            ),
        ))
        if gps_area is not None and not keep_current_facts:
            patched_context = search_groups_at(patched_context, gps_area)
            if [group.search_location for group in patched_context.request_groups] != [
                group.search_location for group in state.context.request_groups
            ]:
                patched_context = patched_context.model_copy(update={
                    "stage": TravelContextStage.COLLECTING, "is_confirmed": False, "confirmation_summary": None,
                })
            patched_context = refresh_missing_fields(patched_context)
        if (state.context.is_confirmed and _has_current_confirmation_summary(state.context)
                and (patched_context.uncertainties or patched_context.unresolved_travel_mode)
                and _settled_facts(patched_context) == _settled_facts(state.context)):
            held_question = (mode_question(patched_context.unresolved_travel_mode)
                             if patched_context.unresolved_travel_mode else patched_context.uncertainties[0])
            patched_context = state.context
            patch_needs_clarification = True
    except ContextPatchClarificationRequired as error:
        if state.context.is_confirmed and _has_current_confirmation_summary(state.context):
            held_question = str(error)
            patched_context = state.context
        else:
            question = str(error)
            if len(question) > 200:
                held_question = question
            patched_data = state.context.model_dump(mode="python")
            patched_data["uncertainties"] = [question[:200]]
            patched_data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
            patched_context = refresh_missing_fields(
                TravelContext.model_validate(patched_data)
            )
        patch_needs_clarification = True
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Trip Logic could not process these details. Please check them and try again.",
        ) from error

    pending_location = None
    if route_time_context is None and not keep_current_facts and not patch_needs_clarification:
        patched_context, pending_location = await _verify_context_locations(
            patched_context, [location for _, _, _, location in _context_location_roles(state.context)], planning_text,
        )
        if (
            interpretation.context_patch.request_groups is None
            or not state.context.request_groups
            or interpretation.action is ConversationInterpretationAction.START_NEW_TRIP
        ):
            patched_context = apply_no_specific_preference_reply(
                patched_context,
                planning_text,
            )

    uncovered, coverage_reply, coverage_notice_text = [], None, None
    if (evidence_notice is None and not gps_waiting and decision_reply is None
            and action_validation.explanation is None and not patch_needs_clarification
            and (not question_only or location_choice_context is not None)):
        patched_context, uncovered = hold_uncovered_places(patched_context, planning_text)
        if uncovered:
            coverage_reply = coverage_message(uncovered, patched_context, declined=(
                declines_offer(planning_text) and any(
                    offers_destinations(location) for _, _, _, location in _context_location_roles(state.context))))
            page_target = rejected_group = selection_text = card_acceptance = declined_overrun_page = None
            alternatives, accepts_overrun = None, False
    if interpretation.unsupported_destination_texts and not uncovered:
        uncovered = await confirm_uncovered(interpretation.unsupported_destination_texts, planning_text, patched_context)
        if uncovered and (question_only or not patched_context.request_groups):
            coverage_reply = coverage_message(uncovered, patched_context, planned=False)
        elif uncovered:
            coverage_notice_text = coverage_message(uncovered, patched_context, ask=False)

    chose_destination = any(offers_destinations(location) for _, _, _, location in _context_location_roles(state.context))
    if (not question_only and not keep_current_facts and not patch_needs_clarification and state.recent_messages
            and not chose_destination
            and state.recent_messages[-1].startswith("Assistant: ") and "?" in state.recent_messages[-1]
            and build_request_preference_question(state.context) is not None):
        waiting = {
            group.id for group in state.context.request_groups
            if build_request_preference_question(TravelContext(request_groups=[group])) is not None
        }
        patched_context = refresh_missing_fields(patched_context.model_copy(update={"request_groups": [
            group.model_copy(update={"preferences": [NO_SPECIFIC_PREFERENCE]})
            if group.id in waiting and build_request_preference_question(TravelContext(request_groups=[group])) is not None
            else group for group in patched_context.request_groups
        ]}))

    if (patched_context.requires_complete_itinerary and not patched_context.request_groups
            and not question_only and not keep_current_facts and not patch_needs_clarification
            and state.context.requires_complete_itinerary and state.recent_messages
            and state.recent_messages[-1].startswith("Assistant: ") and "?" in state.recent_messages[-1]):
        patched_context = refresh_missing_fields(patched_context.model_copy(update={"request_groups": [TravelRequestGroup(
            id=f"request-group-{uuid4().hex}", kind="attraction", query="attractions", preferences=[NO_SPECIFIC_PREFERENCE],
        )]}))

    if any(group.kind.value == "attraction" and NO_SPECIFIC_PREFERENCE in group.preferences and len(group.preferences) > 1 for group in patched_context.request_groups):
        patched_context = patched_context.model_copy(update={"request_groups": [
            group.model_copy(update={"preferences": [value for value in group.preferences if value != NO_SPECIFIC_PREFERENCE]
                                     or [NO_SPECIFIC_PREFERENCE]}) if group.kind.value == "attraction" else group
            for group in patched_context.request_groups
        ]})
    towns = [group.search_location for group in patched_context.request_groups
             if group.search_location is not None and group.search_location.is_route_ready]
    if (towns and patched_context.requires_complete_itinerary and patched_context.starting_location is None
            and "startingLocation" in patched_context.missing_fields and _leaves_it_open(planning_text)
            and state.recent_messages and re.search(r"\b(?:trip|itinerary|route) (?:to )?start\b[^?]*\?$", state.recent_messages[-1], re.I)):
        patched_context = refresh_missing_fields(patched_context.model_copy(update={"starting_location": towns[0]}))
    # A one-day plan without any times uses the same usual day as a longer trip. The summary shows the
    # hours, so the traveller can change them. A trip today is asked about, because part of it has passed.
    if (patched_context.requires_complete_itinerary and {"dailyStartTime", "dailyEndTime"} <= set(patched_context.missing_fields)
            and patched_context.trip_start_date is not None and patched_context.trip_start_date > sri_lanka_now().date()
            and _WHOLE_DAY.fullmatch(patched_context.available_time_description or "")
            and all(_OPEN_TIME_QUESTION.fullmatch(question.strip()) for question in patched_context.uncertainties)
            and not _TIME_HINT.search(planning_text)):
        patched_context = refresh_missing_fields(patched_context.model_copy(update={
            "daily_start_time": "09:00:00", "daily_end_time": "18:00:00", "uncertainties": [],
        }))
    if (patched_context.requires_complete_itinerary and {"dailyStartTime", "dailyEndTime"} & set(patched_context.missing_fields)
            and _leaves_it_open(planning_text) and state.recent_messages
            and re.search(r"\btimes?\b[^?]*\?", state.recent_messages[-1], re.I)):
        start_text, end_text = patched_context.daily_start_time or "09:00:00", patched_context.daily_end_time or "18:00:00"
        if start_text < end_text:
            patched_context = refresh_missing_fields(patched_context.model_copy(update={
                "daily_start_time": start_text, "daily_end_time": end_text,
            }))
    distinct = []
    for group in patched_context.request_groups:
        if not any(group.model_dump(exclude={"id"}) == kept.model_dump(exclude={"id"}) for kept in distinct):
            distinct.append(group)
    if len(distinct) != len(patched_context.request_groups):
        patched_context = refresh_missing_fields(patched_context.model_copy(update={"request_groups": distinct}))
    if (state.recent_messages and re.search(r"(?:travelling with|joining you|solo|on your own|alone)[^?]*\?$", state.recent_messages[-1], re.I)
            and "travellerType" in state.context.missing_fields and "travellerType" in patched_context.missing_fields
            and "?" not in planning_text and (len(planning_text.split()) <= 5 or re.search(r"\bof us\b|\bpeople\b", planning_text, re.I)) and not question_only and not keep_current_facts):
        patched_context = refresh_missing_fields(patched_context.model_copy(update={"travel_party_description": "Not specified"}))

    # With the switch on the Travel preferences page, the saved preferences are used without asking.
    # Skipping them in a chat still counts for that chat.
    apply_preferences = reuse_choice
    if (reuse_choice is None and profile and profile.get("alwaysUse") is True and not keep_current_facts
            and patched_context.use_usual_preferences is not False and not patched_context.is_confirmed):
        matching = [group for group in patched_context.request_groups
                    if usual_preferences(profile, patched_context, group)]
        if matching and (patched_context.use_usual_preferences is None
                         or any(not group.preferences for group in matching)):
            apply_preferences = True
    if apply_preferences is not None:
        patched_context = patched_context.model_copy(update={
            "use_usual_preferences": apply_preferences,
            "stage": TravelContextStage.COLLECTING,
            "is_confirmed": False,
            "confirmation_summary": None,
            "request_groups": [
                group.model_copy(update={"preferences": [NO_SPECIFIC_PREFERENCE]})
                if apply_preferences and not group.preferences and usual_preferences(profile or {}, patched_context, group)
                else group for group in patched_context.request_groups
            ],
        })

    timing_problem = window_problem(patched_context.model_dump(mode="python"))
    if timing_problem is not None:
        data = patched_context.model_dump(mode="python")
        data.update(
            stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None,
            uncertainties=list(dict.fromkeys([timing_problem, *patched_context.uncertainties])),
        )
        patched_context = TravelContext.model_validate(data)

    confirmation_facts_changed = (
        state.context.stage is TravelContextStage.AWAITING_CONFIRMATION
        and _confirmation_fact_snapshot(state.context)
        != _confirmation_fact_snapshot(patched_context)
    )

    if (
        state.context.stage is TravelContextStage.AWAITING_CONFIRMATION
        and not confirmation_facts_changed
        and timing_problem is None
        and not patch_needs_clarification
        and not patched_context.uncertainties
        and patched_context.stage is not TravelContextStage.AWAITING_CONFIRMATION
    ):
        restored_context_data = patched_context.model_dump(mode="python")
        restored_context_data["stage"] = TravelContextStage.AWAITING_CONFIRMATION
        restored_context_data["is_confirmed"] = False
        restored_context_data["confirmation_summary"] = (
            state.context.confirmation_summary
        )
        patched_context = TravelContext.model_validate(restored_context_data)

    if (interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY
            and state.context.is_confirmed and not patched_context.is_confirmed
            and timing_problem is None and not patch_needs_clarification
            and not interpretation.requires_clarification and not interpretation.requires_user_confirmation
            and _has_selected_cards(state.context)
            and _has_current_confirmation_summary(state.context)
            and _has_recorded_summary_acceptance(state.context, state.recent_messages)
            and patched_context.is_ready_for_confirmation
            and _same_trip_for_itinerary(state.context, patched_context)):
        patched_context = patched_context.model_copy(update={
            "stage": TravelContextStage.CONFIRMED, "is_confirmed": True,
            "confirmation_summary": build_confirmation_summary(patched_context),
        })

    created_at = datetime.now(timezone.utc)
    next_context_revision = state.context_revision + 1

    context_data = patched_context.model_dump(
        mode="python",
    )
    context_data["revision"] = next_context_revision
    if decision is not None:
        context_data["awaiting_trip_decision"] = False

    updated_context = with_destination_image(
        TravelContext.model_validate(context_data), interpretation.primary_destination_text,
    )

    if updated_context.is_confirmed and (
        not _has_current_confirmation_summary(updated_context)
        or (
            interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY
            and not _has_recorded_summary_acceptance(updated_context, state.recent_messages)
        )
    ):
        updated_context = updated_context.model_copy(update={
            "stage": TravelContextStage.COLLECTING,
            "is_confirmed": False,
            "confirmation_summary": None,
        })

    preference_problem = request_preference_problem(updated_context.request_groups) or constraint_problem(
        updated_context.custom_constraints,
        route_origin=(updated_context.starting_location is not None and updated_context.starting_location.is_route_ready)
        or updated_context.verified_booked_base is not None,
        mode=bool(updated_context.travel_modes),
        request_groups=updated_context.request_groups,
    )
    if preference_problem is not None:
        updated_context = updated_context.model_copy(update={
            "stage": TravelContextStage.COLLECTING,
            "is_confirmed": False,
            "confirmation_summary": None,
        })

    weather_card = []
    if interpretation.weather_query is not None:
        weather_evidence = await weather_answer_evidence(interpretation.weather_query, updated_context)
        worded = None
        if not weather_evidence.get("problem") == "locationNeeded":
            worded = await get_conversation_interpreter().word_weather_answer(
                traveller_message=planning_text, evidence=weather_evidence, current_context=updated_context,
                recent_messages=state.recent_messages, traveller_name=traveller_first_name,
            )
            worded = spoken_dates(worded) if worded else None
        weather_card = weather_card_data(weather_evidence)
        fallback = weather_card_text(weather_evidence) or weather_fallback_text(weather_evidence)
        reply = worded if worded and supported_prose(worded, json.dumps(weather_evidence), strict=True) == worded.strip() else fallback
        answers_message = True
    else:
        reply = None if (
            interpretation.assistant_reply is None and unverified_notice is None
            and (interpretation.proposed_next_question or interpretation.context_patch.model_dump(exclude_none=True))
        ) else grounded_reply(
            planning_text, interpretation.assistant_reply, interpretation.response_intent.value,
            json.dumps([displayed_cards(state.context, *saved_results) if saved_results else [],
                        updated_context.model_dump(mode="json", exclude_none=True)]),
        )
        if (reply is not None and "have verified information to answer that here" in reply
                and not updated_context.is_confirmed
                and re.search(r"\b(?:build|make|create|plan|show|give)\b.*\b(?:itinerary|route|schedule|plan)\b", planning_text, re.I)):
            reply = None
        answers_message = reply is not None and interpretation.response_intent.value in ANSWERING_INTENTS
        if reply is None and unverified_notice is not None:
            reply, answers_message = unverified_notice, True
        elif (answers_message and updated_context.request_groups and build_next_question(updated_context) is not None
                and all(part.endswith("?") for part in re.split(r"(?<=[.!?])\s+", reply))):
            answers_message = False
    memory_reply = None
    if re.search(r"\b(?:what|which|do|did|can)\b.*\b(?:remember|know|saved?)\b", planning_text, re.I) and not re.search(
        r"\b(?:forget|delete|erase|clear|wipe|remove)\b", planning_text, re.I,
    ):
        interpretation = interpretation.model_copy(update={"memory_updates": [
            item for item in interpretation.memory_updates if item.operation == "remember"
        ]})
    if interpretation.memory_updates and evidence_notice is None:
        try:
            await run_in_threadpool(update_memories, firestore_db, uid, interpretation.memory_updates)
            memory_reply = ("Got it, I'll keep that in mind."
                            if any(item.operation == "remember" for item in interpretation.memory_updates)
                            else "Done, I've forgotten that.")
        except GoogleAPICallError as error:
            logger.warning("TRIP_LOGIC_MEMORY error=%s", type(error).__name__)
            memory_reply = "I couldn't update what I remember just now. Please try that again."
            if any(item.explicit or item.operation != "remember" for item in interpretation.memory_updates):
                reply = None
        if any(item.explicit or item.operation != "remember" for item in interpretation.memory_updates):
            reply, answers_message = reply or memory_reply, True
    model_question = interpretation.proposed_next_question or safe_model_question(interpretation.assistant_reply)
    model_question_is_relevant = is_relevant_question(updated_context, model_question)
    next_question = build_next_question(updated_context, model_question)

    confirmation_accepted = False
    recommendation_groups: list[dict[str, Any]] = []
    selection_alternatives = False
    constraint_notice = None
    external_apis_called = False

    itinerary_text: str | None = None
    itinerary_data: dict[str, Any] | None = None
    explicit_stops = _has_selected_cards(updated_context)
    itinerary_notice = None
    route_warning = None
    accepted_overrun_details = None
    page_reply: str | None = None
    page_update = None

    selection_reply = None
    route_pages = None
    route_groups = []
    earlier_pages = None
    recompute_after_removal = False
    route_intent = interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY
    accepts_summary = (
        itinerary_notice is None
        and interpretation.action is ConversationInterpretationAction.CONFIRM_SUMMARY
        and not excluded_scope
        and (_is_explicit_summary_acceptance(request.text) or _is_natural_summary_acceptance(request.text))
        and state.context.stage is TravelContextStage.AWAITING_CONFIRMATION
        and _has_current_confirmation_summary(state.context)
        and not interpretation.requires_clarification
        and not interpretation.requires_user_confirmation
        and preference_problem is None
        and not confirmation_facts_changed
        and not updated_context.uncertainties
        and updated_context.is_ready_for_confirmation
    )
    can_reuse_confirmation = (
        itinerary_notice is None and route_intent
        and state.context.stage in {TravelContextStage.CONFIRMED, TravelContextStage.COMPLETED}
        and state.context.is_confirmed
        and _has_current_confirmation_summary(state.context)
        and _has_recorded_summary_acceptance(state.context, state.recent_messages)
        and _same_trip_for_itinerary(state.context, updated_context)
        and updated_context.is_confirmed
        and updated_context.is_ready_for_confirmation
        and not interpretation.requires_clarification
        and not interpretation.requires_user_confirmation
    )
    if (selection_text is None and page_target is None
            and (explicit_stops or (route_intent and state.context.is_confirmed))
            and interpretation.action is not ConversationInterpretationAction.START_NEW_TRIP
            and (route_intent or accepts_summary or context_key(state.context) != context_key(updated_context))
            and _route_pool_facts(state.context) == _route_pool_facts(updated_context)):
        saved = await run_in_threadpool(load_recommendation_pages, state)
        if saved is not None:
            route_pages, route_groups = saved
            if route_pages["contextKey"] != context_key(updated_context):
                page_update = (route_pages, _pages_for_context(route_pages, state.context, updated_context))
            if (accepts_summary or can_reuse_confirmation) and _searched_for_other_mode(route_pages, updated_context):
                earlier_pages, route_pages = route_pages, None

    if declined_overrun_page is not None:
        itinerary_notice = "I did not accept the overrun. Your selections are unchanged. Choose a removal or give a longer time window."
        page_update = (declined_overrun_page, {
            key: value for key, value in declined_overrun_page.items() if key != "pendingRouteOverrun"
        })
    elif accepts_overrun:
        saved = None
        if updated_context.is_confirmed and _has_current_confirmation_summary(updated_context):
            saved = await run_in_threadpool(load_recommendation_pages, state)
        accepted = None
        if saved is not None:
            page_state, saved_groups = saved
            try:
                if current_route_selections(updated_context, page_state, saved_groups):
                    accepted = accepted_itinerary(updated_context, page_state)
            except SelectionClarification:
                pass
        if accepted is None:
            itinerary_notice = (
                "There is no current verified overrun to accept. Ask me to build the route again "
                "to review the time required for your current selections."
            )
        else:
            itinerary_text, itinerary_data, accepted_overrun_details = accepted
            page_update = (page_state, {
                key: value for key, value in page_state.items()
                if key not in {"routeOverrun", "pendingRouteOverrun"}
            })
    elif card_acceptance is not None:
        saved = await run_in_threadpool(load_recommendation_pages, state) if _has_current_confirmation_summary(updated_context) else None
        if saved is None:
            selection_reply = "I need a current displayed recommendation before I can record your acceptance."
        else:
            try:
                cards = accepted_recommendations(card_acceptance, updated_context, *saved)
                group_kinds = {group.id: group.kind.value for group in updated_context.request_groups}
                learning_cards.extend((group_kinds[card.group_id], card.identity, "like", card.place) for card in cards)
                selection_reply = "Accepted " + ", ".join(card.name for card in cards) + "."
            except SelectionClarification as error:
                selection_reply = str(error)
    elif isinstance(card_dislike, str):
        selection_reply = card_dislike
    elif card_dislike is not None:
        card, page_state, saved_groups = card_dislike
        updated_context, selection_reply, selection_state = reject_card(card, updated_context, page_state, saved_groups)
        page_update = (page_state, selection_state)
    elif selection_text is not None:
        saved = None
        if (updated_context.is_confirmed and not updated_context.uncertainties
                and _has_current_confirmation_summary(updated_context)):
            saved = await run_in_threadpool(load_recommendation_pages, state)
        if saved is None:
            selection_reply = (
                "There are no places to choose from yet. Say yes to the trip details above and I'll find some."
                if updated_context.stage is TravelContextStage.AWAITING_CONFIRMATION else
                "There are no places to choose from yet. What kind of place would you like to find?")
        else:
            page_state, saved_groups = saved
            try:
                try:
                    applied = apply_selections(selection_text, updated_context, page_state, saved_groups)
                except SelectionClarification:
                    try:
                        if resolved_selection in (None, selection_text):
                            raise
                        applied = apply_selections(resolved_selection, updated_context, page_state, saved_groups)
                    except SelectionClarification:
                        applied = apply_selections(selection_text, updated_context, page_state, saved_groups, partial=True)
                updated_context, selection_reply, selection_state = applied
                asks_for_route = build_choice is not None and "?" not in selection_reply and _has_selected_cards(updated_context)
                builds_now = (asks_for_route and updated_context.requires_complete_itinerary
                              and updated_context.is_ready_for_confirmation
                              and _has_recorded_summary_acceptance(updated_context, state.recent_messages))
                if asks_for_route and not builds_now:
                    itinerary_notice = "Would you like me to build an itinerary with these places?"
                    # A request for places alone lacks route details, so ask for the first one that is missing.
                    route_context = refresh_missing_fields(updated_context.model_copy(update={
                        "requires_complete_itinerary": True, "stage": TravelContextStage.COLLECTING,
                        "is_confirmed": False, "confirmation_summary": None,
                    }))
                    if route_context.missing_fields and (question := build_next_question(route_context, None)):
                        selection_state = _pages_for_context(selection_state, updated_context, route_context)
                        updated_context, itinerary_notice = route_context, question
                    elif (not updated_context.requires_complete_itinerary and route_context.is_ready_for_confirmation
                            and _has_recorded_summary_acceptance(updated_context, state.recent_messages)):
                        route_context = route_context.model_copy(update={
                            "stage": TravelContextStage.CONFIRMED, "is_confirmed": True,
                            "confirmation_summary": build_confirmation_summary(route_context),
                        })
                        selection_state = _pages_for_context(selection_state, updated_context, route_context)
                        updated_context, itinerary_notice, builds_now = route_context, None, True
            except SelectionClarification as error:
                selection_reply = str(error)
            else:
                if builds_now and selection_state == page_state:
                    route_pages, route_groups, recompute_after_removal = page_state, saved_groups, True
                if selection_state != page_state:
                    page_update = (page_state, selection_state)
                    removed = set(state.context.selected_place_ids) - set(updated_context.selected_place_ids)
                    added = set(updated_context.selected_place_ids) - set(state.context.selected_place_ids)
                    group_kinds = {group.id: group.kind.value for group in updated_context.request_groups}
                    for group_id, cards in selection_state["selectedResults"].items():
                        earlier = page_state.get("selectedResults", {}).get(group_id, {})
                        learning_cards.extend((group_kinds[group_id], identity, "like", card)
                                              for identity, card in cards.items() if identity not in earlier)
                    if (page_state.get("routeOverrun") is True and removed and not added) or builds_now:
                        route_pages = page_state
                        route_groups = saved_groups
                        recompute_after_removal = True
                    elif len(added) == 1:
                        [identity] = added
                        anchors = [(group_id, cards[identity]) for group_id, cards in selection_state["selectedResults"].items()
                                   if identity in cards]
                        if len(anchors) == 1 and has_conflict(anchors[0][1]):
                            notice, recommendation_groups, alternative_state = offer_alternatives(
                                AlternativeRequest(None), updated_context, selection_state, saved_groups,
                                anchor_identity=(anchors[0][0], identity),
                            )
                            page_reply = notice
                            selection_alternatives = bool(recommendation_groups)
                            if alternative_state is not None:
                                page_update = (page_state, alternative_state)
    elif page_target is not None:
        saved = None
        if (updated_context.is_confirmed and not updated_context.uncertainties
                and _has_current_confirmation_summary(updated_context)):
            saved = await run_in_threadpool(load_recommendation_pages, state)
        if saved is None:
            page_reply = "There are no saved recommendations to show yet. Say yes to the trip details above and I'll find some."
        else:
            page_state, saved_groups = saved
            if alternatives is not None:
                page_reply, recommendation_groups, next_state = offer_alternatives(
                    alternatives, updated_context, page_state, saved_groups,
                )
            else:
                page_reply, recommendation_groups, next_state = next_page(
                    page_target, updated_context, page_state, saved_groups, rejection=rejected_group is not None,
                )
            if next_state is not None:
                page_update = (page_state, next_state)
    elif accepts_summary or can_reuse_confirmation:
        if accepts_summary:
            updated_context = confirm_travel_context(updated_context)
            confirmation_accepted = True
        if route_pages is None:
            if explicit_stops:
                updated_context = updated_context.model_copy(update={
                    "selected_place_ids": [],
                    "request_groups": [
                        group.model_copy(update={"selected_place_ids": []})
                        for group in updated_context.request_groups
                    ],
                })
                explicit_stops = False
            recommendation_started_at = perf_counter()
            try:
                if updated_context.request_groups:
                    preference_options = ({"traveller_preferences": profile}
                                          if profile and updated_context.use_usual_preferences else {})
                    if preference_options and profile.get("learningEnabled", True) is True:
                        from app.ml.fyp import authorized, released
                        if authorized(current_user) or released():
                            preference_options["fyp_demo"] = True
                    load_weather_early(updated_context)
                    recommendation_groups = await generate_conversation_recommendations(
                        updated_context, **preference_options,
                    )
                    external_apis_called = True
            except ConversationRecommendationAdapterError as error:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="These trip details could not be used to find places. Please check them and try again.",
                ) from error
            recommendation_seconds += perf_counter() - recommendation_started_at
            notices = list(dict.fromkeys(
                group["result"]["constraintNotice"] for group in recommendation_groups if group["result"].get("constraintNotice")
            ))
            if updated_context.avoidances and any(group["result"].get("count") for group in recommendation_groups):
                notices.append(f"You asked to avoid: {', '.join(updated_context.avoidances)}. "
                               "I can't check that for these places, so please ask them before you go.")
            if notices:
                constraint_notice = "\n".join(notices)
        if updated_context.requires_complete_itinerary and not explicit_stops:
            itinerary_notice = (
                ("Choose the places you want from the displayed cards by name or card number, "
                 "including a hotel for any accommodation you want to use, then ask me to build the itinerary."
                 if updated_context.is_multi_day else _SELECT_FOR_ROUTE)
                if route_pages is not None or recommendation_groups
                else "What kind of place would you like to find and select for the itinerary?"
            )
        if earlier_pages is not None and recommendation_groups and (kept := list(dict.fromkeys(
                place["name"] for group in updated_context.request_groups
                for place in earlier_pages.get("selectedResults", {}).get(group.id, {}).values()))):
            mode = updated_context.travel_modes[0] if updated_context.travel_modes else None
            searched_for = f" for travel {SPOKEN_MODES[route_mode(mode, updated_context.accessibility_needs)]}" if mode else ""
            offer = ("Would you like me to build an itinerary with these places?" if updated_context.requires_complete_itinerary
                     else "Ask me to build the itinerary when you're ready.")
            itinerary_notice = f"I searched again{searched_for} and kept your choices: {', '.join(kept)}. {offer}"
        else:
            earlier_pages = None

    if recompute_after_removal or (explicit_stops and updated_context.requires_complete_itinerary
                                  and (can_reuse_confirmation or accepts_summary)):
        itinerary_started_at = perf_counter()
        active_pages = page_update[1] if page_update is not None else (route_pages or {})
        try:
            itinerary_text, itinerary_data = await build_conversation_itinerary(
                context=updated_context,
                selected_results=current_route_selections(updated_context, active_pages, route_groups),
            )
            external_apis_called = True
        except SelectedRouteOverrun as error:
            route_warning = error
            external_apis_called = True
        except (ConversationItineraryBuilderError, SelectionClarification) as error:
            itinerary_notice = str(error)
        itinerary_seconds += perf_counter() - itinerary_started_at
        if route_pages is not None:
            revised_pages = {**active_pages}
            if route_warning is not None:
                revised_pages["routeOverrun"] = True
                revised_pages["pendingRouteOverrun"] = overrun_offer(route_warning, updated_context, active_pages)
            else:
                revised_pages.pop("routeOverrun", None)
                revised_pages.pop("pendingRouteOverrun", None)
            if revised_pages != route_pages:
                page_update = (route_pages, revised_pages)

    if (route_warning is None and accepted_overrun_details is None and _has_selected_cards(state.context)
            and (context_key(state.context) != context_key(updated_context)
                 or state.context.selected_place_ids != updated_context.selected_place_ids
                 or any(old.selected_place_ids != new.selected_place_ids
                        for old, new in zip(state.context.request_groups, updated_context.request_groups)))):
        if page_update is None and (saved := await run_in_threadpool(load_recommendation_pages, state)) is not None:
            page_update = (saved[0], saved[0])
        if page_update is not None:
            previous_page, next_page_state = page_update
            page_update = (previous_page, {
                key: value for key, value in next_page_state.items()
                if key not in {"routeOverrun", "pendingRouteOverrun"}
            })

    activity_question = None
    if (not uncovered and not question_only and not keep_current_facts and not confirmation_accepted
            and not updated_context.is_confirmed and gps_target is None and pending_location is None):
        activity_question = destination_question(planning_text, updated_context)

    if uncovered:
        reply = without_uncovered(reply, uncovered)
        answers_message = answers_message and reply is not None

    if coverage_reply is not None:
        assistant_text = coverage_reply
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif itinerary_text is not None:
        assistant_text = "\n\n".join(filter(None, (
            selection_reply, fitted_text(itinerary_text, 15000), TRIP_DECISION_QUESTION,
        )))
        message_type = ConversationMessageType.ITINERARY
        next_action = ConversationNextAction.ASK_MODIFY_OR_NEW_TRIP
        updated_context = updated_context.model_copy(update={
            "awaiting_trip_decision": True, "stage": TravelContextStage.COMPLETED,
        })

    elif route_warning is not None:
        assistant_text = "\n\n".join(filter(None, (selection_reply, str(route_warning))))
        message_type = ConversationMessageType.WARNING
        next_action = ConversationNextAction.RESOLVE_ROUTE_WARNING

    elif selection_reply is not None or page_reply is not None or itinerary_notice is not None:
        assistant_text = "\n\n".join(filter(None, (selection_reply, page_reply, itinerary_notice)))
        message_type = ConversationMessageType.TEXT
        next_action = (ConversationNextAction.ASK_QUESTION if "?" in assistant_text
                       else ConversationNextAction.NONE)

    elif evidence_notice is not None:
        assistant_text = evidence_notice
        message_type = ConversationMessageType.TEXT
        next_action = (
            ConversationNextAction.ASK_MODIFY_OR_NEW_TRIP
            if updated_context.awaiting_trip_decision
            else ConversationNextAction.NONE
        )

    elif question_only and answers_message and action_validation.explanation is None and decision_reply is None:
        assistant_text = reply
        message_type = ConversationMessageType.TEXT
        next_action = (
            ConversationNextAction.ASK_MODIFY_OR_NEW_TRIP if updated_context.awaiting_trip_decision
            else ConversationNextAction.ASK_QUESTION if interpretation.requires_user_confirmation
            else ConversationNextAction.NONE
        )

    elif gps_waiting:
        assistant_text = ("I need your phone's location for that. Please allow location and try again, or tell me a town. "
                          "Your saved places have not changed.")
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.NONE

    elif route_time_reply is not None:
        assistant_text = route_time_reply
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif action_validation.explanation is not None:
        assistant_text = action_validation.explanation
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif decision_reply is not None:
        assistant_text = decision_reply
        message_type = ConversationMessageType.TEXT
        next_action = (ConversationNextAction.NONE if kept_plan_reply is not None and not state.context.awaiting_trip_decision
                       else ConversationNextAction.ASK_MODIFY_OR_NEW_TRIP if decision is None
                       else ConversationNextAction.ASK_QUESTION)

    elif activity_question is not None:
        assistant_text = activity_question
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION
        updated_context = updated_context.model_copy(update={
            "stage": TravelContextStage.COLLECTING, "is_confirmed": False, "confirmation_summary": None,
        })

    elif confirmation_accepted:
        assistant_text = (_ACCEPTED_SUMMARY_TEXT if accepted_plan not in {"keep", "praise"}
                          else f"{_KEPT_PLAN_TEXT} Your recommendations are ready.")
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.NONE

    elif held_question is not None:
        assistant_text = _uncertainty_clarification_message(held_question)
        if assistant_text == UNCLEAR_DETAIL:
            assistant_text = reply or "Sorry, I'm not sure I got that. Could you say it another way?"
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif (
        pending_location is not None
        and pending_location.resolution.status
        is LocationResolutionStatus.AMBIGUOUS
    ):
        assistant_text = _location_clarification_message(pending_location)
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif (
        pending_location is not None
        and pending_location.resolution.status
        is LocationResolutionStatus.NOT_FOUND
    ):
        assistant_text = (
            f"I could not verify {pending_location.query} as a "
            "Sri Lankan location. Which Sri Lankan city "
            "or region should I use?"
        )
        if pending_location.query in {"Current location", "Approximate current location"}:
            assistant_text = ("Your phone's location looks outside Sri Lanka or is not exact enough to use. "
                              "Which Sri Lankan town should I use instead?")
        elif pending_location.role == "bookedBase":
            assistant_text = (f"I could not verify {pending_location.query} as a specific Sri Lankan hotel. "
                              "What is the booked hotel's exact name and city?")
        elif pending_location.role == "routeOrigin" and updated_context.starting_location.source is TravelLocationSource.FIXED_PLACE:
            assistant_text = (f"I could not verify {pending_location.query} as a specific Sri Lankan venue. "
                              "What is the venue's exact name and city?")
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif updated_context.unresolved_travel_mode is not None:
        assistant_text = mode_question(updated_context.unresolved_travel_mode)
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif preference_problem is not None:
        assistant_text = preference_problem
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif updated_context.uncertainties:
        assistant_text = next_question if model_question_is_relevant and next_question is not None and timing_problem is None else _uncertainty_clarification_message(
            updated_context.uncertainties[0]
        )
        if assistant_text == UNCLEAR_DETAIL:
            assistant_text = next_question or reply or "Sorry, I'm not sure I got that. Could you say it another way?"
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif (
        answers_message
        and (
            _confirmation_fact_snapshot(state.context) == _confirmation_fact_snapshot(updated_context)
            or not updated_context.request_groups
            or updated_context.is_confirmed
        )
    ):
        assistant_text = reply
        message_type = ConversationMessageType.TEXT
        next_action = (ConversationNextAction.ASK_QUESTION if interpretation.requires_user_confirmation
                       else ConversationNextAction.NONE)

    elif updated_context.is_ready_for_confirmation and (
        confirmation_facts_changed
        or (next_question is None and not updated_context.is_confirmed)
    ):
        updated_context = _awaiting_confirmation(updated_context)
        assistant_text = updated_context.confirmation_summary
        message_type = ConversationMessageType.CONFIRMATION
        next_action = ConversationNextAction.REQUEST_CONFIRMATION

    elif next_question is not None:
        assistant_text = next_question
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif reply is not None:
        assistant_text = reply
        message_type = ConversationMessageType.TEXT
        next_action = (
            ConversationNextAction.ASK_QUESTION
            if interpretation.requires_user_confirmation
            else ConversationNextAction.NONE
        )

    else:
        assistant_text = (
            "I've kept your current trip details as they are. What would you like to change or see next?"
            if memory_reply is None else f"{memory_reply} What would you like to plan?"
        )
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.NONE

    activity_note = None if activity_question is not None or question_only or uncovered else activity_notice(
        interpretation.unsupported_activity_texts, planning_text, updated_context,
    )
    lead_in = None
    if ((activity_note is None or "not known for" not in activity_note) and answers_message and assistant_text != reply and activity_question is None and evidence_notice is None and itinerary_text is None
            and action_validation.explanation is None and selection_reply is None and page_reply is None):
        lead_in = reply if reply != assistant_text and "have verified information to answer that here" not in reply else None
        if lead_in and message_type is not ConversationMessageType.CONFIRMATION and "?" in reply:
            lead_in = " ".join(part for part in re.split(r"(?<=[.!?])\s+", reply) if not part.endswith("?"))

    if ((message_type is ConversationMessageType.CONFIRMATION
         or message_type is ConversationMessageType.TEXT
         and assistant_text == build_request_preference_question(updated_context)) and profile
            and updated_context.use_usual_preferences is None and not excluded_scope
            and profile.get("alwaysUse") is not True
            and any(usual_preferences(profile, updated_context, group) for group in updated_context.request_groups)):
        assistant_text = REUSE_QUESTION
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.REQUEST_PREFERENCE_REUSE
        updated_context = updated_context.model_copy(update={
            "stage": TravelContextStage.COLLECTING, "is_confirmed": False, "confirmation_summary": None,
        })

    if (recommendation_groups and updated_context.requires_complete_itinerary
            and not explicit_stops and earlier_pages is None and not updated_context.awaiting_trip_decision):
        next_action = ConversationNextAction.REQUEST_PLACE_SELECTION
    elif (selection_text is not None and next_action is ConversationNextAction.NONE
          and updated_context.is_confirmed and _has_selected_cards(updated_context)):
        next_action = ConversationNextAction.REQUEST_ITINERARY

    location_verification_pending = _has_unverified_context_location(
        updated_context
    )

    if constraint_notice:
        if recommendation_groups and not any(group["result"]["count"] for group in recommendation_groups):
            assistant_text = constraint_notice
        else:
            assistant_text = f"{assistant_text}\n\n{constraint_notice}"

    if message_type is not ConversationMessageType.CONFIRMATION:
        assistant_text = _apply_conversation_punctuation_style(assistant_text)
    if lead_in:
        lead_in = fitted_text(_apply_conversation_punctuation_style(lead_in), 4000 - len(assistant_text) - 2)
        if len(lead_in) + len(assistant_text) + 2 <= 4000:
            assistant_text = f"{lead_in}\n\n{assistant_text}"

    known_stops, planned_stops = ({place.name for place in context.fixed_places if place.role is FixedTravelPlaceRole.REQUIRED_STOP}
                                  for context in (state.context, updated_context))
    new_route = planned_stops - known_stops and next_action is ConversationNextAction.ASK_QUESTION
    for search_notice in (
        route_sentence(updated_context) if new_route else None,
        left_out_stops_notice(left_out_stops, updated_context),
        near_landmark_notice(
            interpretation.near_landmark_texts, planning_text, assistant_text, updated_context.request_groups,
        ),
        activity_note,
        unsupported_activity_notice(
            [name for name in interpretation.unsupported_activity_texts if not activities_in(name)],
            planning_text, assistant_text, has_summary=message_type is ConversationMessageType.CONFIRMATION,
        ),
    ):
        if search_notice and len(search_notice) + len(assistant_text) + 2 <= 4000:
            assistant_text = f"{search_notice}\n\n{assistant_text}"

    if coverage_notice_text and len(coverage_notice_text) + len(assistant_text) + 2 <= 4000:
        assistant_text = f"{coverage_notice_text}\n\n{assistant_text}"

    if message_type is ConversationMessageType.CONFIRMATION and (plan_problem := await plan_notice(
            updated_context, coast_explained=activity_note is not None)) is not None:
        plan_problem = _apply_conversation_punctuation_style(plan_problem)
        if len(plan_problem) + len(assistant_text) + 2 <= 4000:
            assistant_text = f"{plan_problem}\n\n{assistant_text}"

    scope_notice_shown = excluded_scope and evidence_notice != SCOPE_NOTICE
    if scope_notice_shown and len(assistant_text) + len(SCOPE_NOTICE) + 2 <= 4000:
        assistant_text = f"{SCOPE_NOTICE}\n\n{assistant_text}"

    message_limit = 16000 if itinerary_data and itinerary_data.get("days") else 4000
    alternative_notices = ""
    assistant_id = f"assistant_{uuid4().hex}"
    if recommendation_groups and page_target is None and not selection_alternatives:
        recommendation_groups = ranked_groups(recommendation_groups)
        new_pages = new_recommendation_page_state(updated_context, assistant_id, recommendation_groups)
        if earlier_pages is not None:
            updated_context, new_pages = keep_choices(updated_context, earlier_pages, new_pages, recommendation_groups)
        for group in recommendation_groups:
            for place in group["result"]["topRecommendations"]:
                if not place.get("explicitlyRequested") or not has_conflict(place):
                    continue
                notice, _, alternative_state = offer_alternatives(
                    AlternativeRequest(None), updated_context, new_pages, recommendation_groups,
                    anchor_identity=(group["requestGroupId"], place.get("id")),
                )
                if notice:
                    if len(assistant_text) + len(alternative_notices) + len(notice) + 2 > message_limit:
                        continue
                    alternative_notices += "\n\n" + notice
                    page_reply = notice
                if alternative_state is not None:
                    new_pages = alternative_state
        page_update = (None, new_pages)

    forecast = await trip_period_forecast(updated_context, itinerary_data) if external_apis_called else []
    forecast_space = message_limit - len(assistant_text) - len(alternative_notices) - 2
    forecast_text = coverage_notice(forecast, limit=forecast_space)
    if not forecast_text and confirmation_accepted and any(group["result"].get("count") for group in recommendation_groups):
        forecast_text = await current_conditions_notice(updated_context)
        if len(forecast_text) > forecast_space:
            forecast_text = ""
    if forecast_text:
        assistant_text += "\n\n" + forecast_text
    assistant_text = fitted_text(
        assistant_text + alternative_notices, 16000 if message_type is ConversationMessageType.ITINERARY else 4000,
    )

    rejection_feedback = {}
    if ((rejected_group is not None or card_dislike is not None)
            and page_update is not None and page_update[0] is not None):
        prior, updated = page_update
        for group_id, identities in updated.get("rejectedResults", {}).items():
            new_identities = [identity for identity in identities
                              if identity not in prior.get("rejectedResults", {}).get(group_id, [])]
            if new_identities:
                rejection_feedback[group_id] = new_identities
                kind = next(group.kind.value for group in updated_context.request_groups if group.id == group_id)
                result = next(group["result"] for group in saved_groups if group["requestGroupId"] == group_id)
                learning_cards.extend(
                    (kind, identity, "avoid", place)
                    for place in [*result["topRecommendations"], *result["moreRecommendations"]]
                    if (identity := place.get("id")) in new_identities
                )

    navigation = (
        navigation_plan(updated_context, itinerary_data, next_context_revision)
        if itinerary_data is not None and message_type is ConversationMessageType.ITINERARY else None
    )
    assistant_message = AssistantConversationMessage(
        id=assistant_id,
        sequence=request.traveller_message_sequence + 1,
        type=message_type,
        text=assistant_text,
        created_at=created_at,
        data={
            **({"recommendationRejections": rejection_feedback} if rejection_feedback else {}),
            "openAiConnected": page_target is None and selection_text is None and not (simple_gps or gps_waiting),
            "structuredInterpretation": page_target is None and selection_text is None and not (simple_gps or gps_waiting),
            "interpretationAction": interpretation.action.value,
            "requestedInterpretationAction": requested_interpretation_action,
            "actionRejected": action_validation.explanation is not None,
            "proposedQuestionUsed": (
                next_question is not None
                and model_question_is_relevant
                and next_question == model_question
                and assistant_text == _apply_conversation_punctuation_style(next_question)
            ),
            "questionSource": (
                "proposedNextQuestion" if model_question_is_relevant and next_question == interpretation.proposed_next_question
                else "assistantReply" if model_question_is_relevant and next_question == interpretation.assistant_reply
                else "backend"
            ),
            "responseIntent": interpretation.response_intent.value,
            "suggestedTravelMode": (
                interpretation.suggested_travel_mode.value
                if interpretation.suggested_travel_mode is not None
                else None
            ),
            "requiresUserConfirmation": (interpretation.requires_user_confirmation),
            "trustedContextPatched": action_validation.explanation is None,
            "requiresClarification": (
                interpretation.requires_clarification
                or bool(updated_context.uncertainties)
                or itinerary_notice is not None
                or (page_reply is not None and page_reply.endswith("?"))
                or (selection_reply is not None and selection_reply.endswith("?"))
                or updated_context.unresolved_travel_mode is not None
                or (state.context.awaiting_trip_decision and decision is None and itinerary_text is None)
            ),
            "locationVerificationPending": location_verification_pending,
            "externalApisCalled": external_apis_called,
            "recommendationGroups": recommendation_groups,
            "showRecommendationNotice": (page_reply is not None or itinerary_notice is not None
                                         or bool(forecast_text) or scope_notice_shown or bool(constraint_notice)),
            "itinerary": itinerary_data,
            **({"planKept": True} if kept_plan_reply is not None and state.context.awaiting_trip_decision else {}),
            **({"navigationPlan": navigation} if navigation is not None else {}),
            **({"tripForecast": forecast} if forecast else {}),
            **({"weatherForecast": weather_card}
               if weather_card and not forecast and message_type is ConversationMessageType.TEXT else {}),
            **({"routeOverrun": route_warning.details()} if route_warning else {}),
            **({"routeOverrun": accepted_overrun_details} if accepted_overrun_details else {}),
            "firestoreMessageValidated": True,
        },
    )

    response = ConversationTurnResponse(
        request_id=request.request_id,
        chat_id=request.chat_id,
        turn_id=request.turn_id,
        accepted_traveller_message_id=request.traveller_message_id,
        context_revision=next_context_revision,
        next_action=next_action,
        context=updated_context,
        assistant_messages=[assistant_message],
        created_at=created_at,
        metadata={
            "operation": request.operation.value,
            "interpretationAction": interpretation.action.value,
            "openAiStructuredOutput": page_target is None and selection_text is None and not (simple_gps or gps_waiting),
            "externalApisCalled": external_apis_called,
            "recommendationGroupCount": len(recommendation_groups),
        },
    )

    persistence_started_at = perf_counter()

    if edit is not None:
        persisted_response = await run_in_threadpool(
            persist_historical_edit, edit, request, response, page_update,
        )
    else:
        persistence_options = {"recommendation_pages": page_update} if page_update is not None else {}
        if profile is not None and profile.get("learningEnabled", True):
            if events := collect_events(state.chat_id, learning_cards):
                persistence_options["learning_events"] = events
        if page_update is not None and page_update[0] is not None and saved_groups and takes_part(uid):
            if lists := changed_lists(state.chat_id, updated_context, *page_update, saved_groups):
                persistence_options["shared_lists"] = lists
        persisted_response = await run_in_threadpool(
            persist_conversation_response,
            state=state,
            request=request,
            response=response,
            **persistence_options,
        )

    persistence_seconds = perf_counter() - persistence_started_at

    total_seconds = perf_counter() - request_started_at

    other_seconds = max(
        0.0,
        total_seconds
        - load_state_seconds
        - interpret_seconds
        - recommendation_seconds
        - itinerary_seconds
        - persistence_seconds,
    )

    print(
        "TRIP_LOGIC_TIMING "
        f"load_state={load_state_seconds:.3f}s "
        f"interpret={interpret_seconds:.3f}s "
        f"recommendations={recommendation_seconds:.3f}s "
        f"itinerary={itinerary_seconds:.3f}s "
        f"persistence={persistence_seconds:.3f}s "
        f"other={other_seconds:.3f}s "
        f"total={total_seconds:.3f}s"
    )

    return persisted_response
