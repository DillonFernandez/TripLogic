import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from time import perf_counter
from typing import Annotated, Any
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)

from app.auth import get_current_user
from app.conversation_claims import (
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
    activity_clarification_patch,
    apply_no_specific_preference_reply,
    request_preference_problem,
)
from app.conversation_party import COUNT_ISSUES, is_literal_party_correction
from app.conversation_gps import apply_gps_target, gps_location_target
from app.conversation_booked_base import (
    BOOKED_STATEMENT, NEGATED_STAY, is_booked_base_reference, literal_planning_details, refers_to_booked_base,
    requests_hotel_discovery,
)
from app.conversation_confirmation_builder import (
    build_confirmation_summary,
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
    ConversationItineraryBuilderError,
    ItineraryNotFeasible,
    SelectedRouteOverrun,
    MAXIMUM_CANDIDATES,
    MAXIMUM_ITINERARY_STOPS,
    build_conversation_itinerary,
    itinerary_candidate_capacity,
    itinerary_stop_limit_problem,
)
from app.conversation_recommendation_pages import (
    context_key,
    new_state as new_recommendation_page_state,
    next_page,
    pagination_target,
    ranked_groups,
)
from app.conversation_selections import SelectionClarification, apply_selections, selection_command
from app.conversation_weather import coverage_notice, trip_period_forecast
from app.conversation_location_verifier import (
    LocationResolution,
    LocationResolutionStatus,
    resolve_sri_lankan_location,
    resolve_sri_lankan_venue,
    choose_location_candidate,
)
from app.conversation_models import (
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
from app.conversation_trip_window import TIMING_FIELDS, window_problem
from app.conversation_time_parser import QUANTITY_PATTERN, parse_duration_seconds
from app.conversation_decisions import (
    MODE_QUESTION, TRIP_DECISION_QUESTION, trip_decision, validate_requested_action,
)
from app.conversation_store import (
    persist_conversation_failure,
    get_processed_response,
    load_conversation_state,
    load_recommendation_pages,
    persist_conversation_response,
    validate_traveller_message,
)

router = APIRouter(
    prefix="/conversation",
    tags=["Conversation"],
)


def _route_pool_facts(context: TravelContext) -> str:
    # A new window or endpoint does not invalidate verified selections from
    # the same trip. Changes to the search scope still require current cards.
    return context_key(context.model_copy(update={
        **dict.fromkeys(TIMING_FIELDS), "requires_complete_itinerary": False, "fixed_places": [],
    }))


def _has_explicit_stops(context: TravelContext) -> bool:
    return bool(context.selected_place_ids or any(group.selected_place_ids for group in context.request_groups)
                or any(place.role is FixedTravelPlaceRole.REQUIRED_STOP for place in context.fixed_places))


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


async def _build_capacity_checked_itinerary(
    *, context: TravelContext, recommendation_groups: list[dict[str, Any]],
) -> tuple[str | None, dict[str, Any] | None, str | None]:
    problem, limited_candidates = itinerary_candidate_capacity(recommendation_groups)
    if problem is not None:
        return None, None, problem
    try:
        text, data = await build_conversation_itinerary(
            context=context, recommendation_groups=recommendation_groups,
        )
    except ItineraryNotFeasible as error:
        return None, None, str(error)
    if limited_candidates:
        text += f"\n\nTrip Logic checked the first {MAXIMUM_CANDIDATES} itinerary candidates and can schedule up to {MAXIMUM_ITINERARY_STOPS} stops."
    elif len(data.get("stops", [])) == MAXIMUM_ITINERARY_STOPS:
        text += f"\n\nThis itinerary uses the maximum of {MAXIMUM_ITINERARY_STOPS} stops."
    return text, data, None


@dataclass(frozen=True, slots=True)
class PendingLocationVerification:
    role: str
    query: str
    resolution: LocationResolution
    request_kind: str | None = None


async def _verify_context_locations(
    context: TravelContext,
) -> tuple[TravelContext, PendingLocationVerification | None]:
    """Verify every supplied role; retain ambiguous candidates across turns."""
    data = context.model_dump(mode="python")
    cache: dict[tuple, LocationResolution] = {}
    pending = None
    for path, role, kind, location in _context_location_roles(context):
        if location.is_route_ready:
            continue
        if location.verification_candidates:
            resolution = LocationResolution(
                status=LocationResolutionStatus.AMBIGUOUS,
                candidates=tuple(c.display_name for c in location.verification_candidates),
                candidate_locations=tuple(location.verification_candidates),
            )
        elif location.source in {TravelLocationSource.SEARCHED, TravelLocationSource.FIXED_PLACE}:
            key = (location.source, role, " ".join(location.display_name.casefold().split()))
            if key not in cache:
                if location.source is TravelLocationSource.FIXED_PLACE:
                    cache[key] = await resolve_sri_lankan_venue(location.display_name, hotel=role == "bookedBase")
                else:
                    cache[key] = await resolve_sri_lankan_location(location.display_name)
            resolution = cache[key]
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


def _set_location_path(data: dict, path: tuple, location: TravelLocation) -> None:
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = location.model_dump(mode="python")


def _apply_saved_location_choice(context: TravelContext, text: str) -> TravelContext | None:
    for path, _, _, location in _context_location_roles(context):
        if not location.verification_candidates:
            continue
        choice = choose_location_candidate(location, text)
        if choice is None:
            return None
        data = context.model_dump(mode="python")
        _set_location_path(data, path, choice)
        data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
        return refresh_missing_fields(TravelContext.model_validate(data))
    return None


def _location_clarification_message(
    pending: PendingLocationVerification,
) -> str:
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
    else:
        question = "Which Sri Lankan location should the trip start from?"

    return f"{question}\n{candidate_text}" if candidate_text else question


def _has_unverified_context_location(context: TravelContext) -> bool:
    return any(not location.is_route_ready for _, _, _, location in _context_location_roles(context))


def _assistant_reply_contains_question(
    text: str,
) -> bool:
    return "?" in text.strip()


def _is_simple_confirmation(text: str) -> bool:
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


def _confirmation_fact_snapshot(
    context: TravelContext,
) -> dict[str, Any]:
    """Return only traveller facts relevant to confirmation review."""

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
    ):
        snapshot.pop(state_field, None)

    return snapshot


def _has_current_confirmation_summary(context: TravelContext) -> bool:
    return (
        context.is_ready_for_confirmation
        and window_problem(context.model_dump(mode="python")) is None
        and bool(context.confirmation_summary)
        and context.confirmation_summary == build_confirmation_summary(context)
    )


def _is_explicit_summary_acceptance(text: str) -> bool:
    if "?" in text:
        return False
    if _is_simple_confirmation(text):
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
        r"\bi (?:confirm|accept|approve) (?:the|this|that|your) (?:summary|trip details|plan)\b",
        r"\bi agree (?:with|to) (?:the|this|that|your) (?:summary|trip details|plan)\b",
        r"\b(?:everything|all (?:the )?details|(?:the|this|that|your) summary) "
        r"(?:is|are|looks) (?:correct|right|accurate|good)\b",
        r"\b(?:looks|sounds) good to me\b",
        r"\byes (?:thats|that is) (?:exactly )?(?:correct|right|what i want)\b",
    )
    return any(re.search(pattern, normalized) for pattern in acceptance_patterns)


def _has_recorded_summary_acceptance(
    context: TravelContext, recent_messages: tuple[str, ...],
) -> bool:
    # The former bypass could persist is_confirmed=True without a user reply.
    # Reuse it only with a recorded review/acceptance pair; otherwise re-review.
    shown = False
    for message in recent_messages:
        if message == f"Assistant: {context.confirmation_summary}":
            shown = True
        elif shown and message.startswith("Traveller: "):
            if _is_explicit_summary_acceptance(message.removeprefix("Traveller: ")):
                return True
    return False


def _apply_conversation_punctuation_style(
    text: str,
) -> str:
    time_colon_token = "\ue000"

    styled = re.sub(
        r"(?<=\d):(?=\d)",
        time_colon_token,
        text,
    )

    styled = styled.replace("—", " ")
    styled = styled.replace("–", " ")
    styled = styled.replace("-", " ")
    styled = styled.replace(";", ",")
    styled = styled.replace(":", " ")

    styled = styled.replace(
        time_colon_token,
        ":",
    )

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

    return f"Could you clarify this detail? {uncertainty}"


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


def _address_traveller(
    text: str,
    first_name: str | None,
) -> str:
    if first_name is None:
        return text

    normalized_name = first_name.strip()

    if not normalized_name:
        return text

    if normalized_name.casefold() in text.casefold():
        return text

    return f"{normalized_name}, {text}"


@router.post(
    "/turn",
    response_model=ConversationTurnResponse,
    response_model_by_alias=True,
)
async def conversation_turn_endpoint(
    request: ConversationTurnRequest,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> ConversationTurnResponse:
    try:
        return await process_conversation_turn(request, current_user)
    except Exception as error:
        # Unverified requests cannot write transcript outcomes. The store
        # validates the owner, request identity and existing reserved slot.
        try:
            persist_conversation_failure(
                uid=current_user["uid"],
                request=request,
                status_code=error.status_code if isinstance(error, HTTPException) else 500,
            )
        except Exception:
            # A failed failure write must not replace the original response.
            pass
        raise


async def process_conversation_turn(
    request: ConversationTurnRequest,
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
) -> ConversationTurnResponse:
    """
    Interpret, validate, update, and persist one conversation turn.

    OpenAI interprets natural language into a restricted schema.
    Deterministic backend logic applies the context patch, calculates
    missing fields, chooses the next question, and persists the trusted
    result.
    """

    request_started_at = perf_counter()

    load_state_seconds = 0.0
    interpret_seconds = 0.0
    recommendation_seconds = 0.0
    itinerary_seconds = 0.0

    uid = current_user["uid"]
    traveller_first_name = _first_name_from_user(current_user)

    stored_response = get_processed_response(
        uid=uid,
        request=request,
    )

    if stored_response is not None:
        return stored_response

    if request.operation is ConversationTurnOperation.EDIT_MESSAGE:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=(
                "Message editing is not connected yet. "
                "No conversation data was changed."
            ),
        )

    load_state_started_at = perf_counter()

    state = load_conversation_state(
        uid=uid,
        request=request,
    )

    load_state_seconds = perf_counter() - load_state_started_at

    validate_traveller_message(
        state=state,
        request=request,
    )

    evidence_notice = unverified_information_reply(request.text) or routing_capability_reply(request.text)
    planning_details = literal_planning_details(request.text, has_booked_base=state.context.booked_planning_base is not None)
    gps_target, simple_gps = gps_location_target(request.text)
    if request.device_location is not None and gps_target is None:
        # A payload alone is not permission to use coordinates on this turn.
        request = request.model_copy(update={"device_location": None})
    gps_waiting = gps_target is not None and request.device_location is None
    page_target = pagination_target(request.text, state.recent_messages)
    selection_text = selection_command(request.text) if page_target is None and evidence_notice is None else None
    extend_time = _EXTEND_ROUTE_TIME.fullmatch(request.text.strip()) if page_target is None and evidence_notice is None else None
    route_time_context, route_time_reply = None, None
    if extend_time is not None and state.context.is_confirmed and _has_current_confirmation_summary(state.context):
        saved = load_recommendation_pages(state)
        if saved is not None and saved[0].get("routeOverrun") is True:
            route_time_context, route_time_reply = _overrun_time_correction(state.context, extend_time)
            selection_text = None
    location_choice_context = _apply_saved_location_choice(state.context, request.text)
    clarified_activity = activity_clarification_patch(
        state.context, request.text, state.recent_messages
    )
    party_correction = not state.context.awaiting_trip_decision and is_literal_party_correction(
        request.text,
        expecting_count=(
            "travellerCount" in state.context.missing_fields
            or any(issue.startswith(COUNT_ISSUES) for issue in state.context.uncertainties)
        ),
    )
    unresolved_location_reply = (
        any(location.verification_candidates for _, _, _, location in _context_location_roles(state.context))
        and (request.text.strip().casefold().rstrip(".!?") in {"yes", "no", "maybe", "not sure", "okay", "ok"}
             or _is_explicit_summary_acceptance(request.text))
    )
    confirmation_fast_path = (
        state.context.stage is TravelContextStage.AWAITING_CONFIRMATION
        and _has_current_confirmation_summary(state.context)
        and _is_simple_confirmation(request.text)
    )
    confirmation_review_fast_path = (
        not confirmation_fast_path
        and not state.context.is_confirmed
        and state.context.is_ready_for_confirmation
        and _is_simple_confirmation(request.text)
    )

    interpret_started_at = perf_counter()

    try:
        if gps_waiting or (simple_gps and request.device_location is not None):
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CORRECT_INFORMATION)
        elif planning_details:
            interpretation = ConversationInterpretation.model_validate({"action": "correctInformation", "contextPatch": planning_details})
        elif selection_text is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.SELECT_RECOMMENDATION)
        elif route_time_context is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CORRECT_INFORMATION)
        elif page_target is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.SHOW_MORE)
        elif evidence_notice is not None:
            interpretation = ConversationInterpretation(
                action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST,
                response_intent="askTravelQuestion",
            )
        elif state.context.awaiting_trip_decision and _is_simple_confirmation(request.text):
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
            # Acceptance/rejection of a question cannot identify a candidate.
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        elif _is_simple_confirmation(request.text) and window_problem(state.context.model_dump(mode="python")) is not None:
            interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        elif confirmation_fast_path:
            interpretation = ConversationInterpretation(
                action=ConversationInterpretationAction.CONFIRM_SUMMARY,
            )
        elif confirmation_review_fast_path:
            # Q5 requires the complete summary to be shown before a clean
            # acceptance can dispatch any external recommendation work.
            interpretation = ConversationInterpretation(
                action=(
                    ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST
                ),
            )
        else:
            interpretation = await get_conversation_interpreter().interpret(
                traveller_message=request.text,
                current_context=state.context,
                recent_messages=state.recent_messages,
                traveller_name=traveller_first_name,
            )

        interpret_seconds = perf_counter() - interpret_started_at
    except ConversationInterpreterTimeoutError as error:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=(
                "Trip Logic could not interpret the message "
                "before the request timed out. Please try again."
            ),
        ) from error
    except ConversationInterpreterUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Trip Logic language understanding is temporarily "
                "unavailable. Please try again."
            ),
        ) from error
    except ConversationInterpreterOutputError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "Trip Logic received an invalid language "
                "interpretation. No conversation data was changed."
            ),
        ) from error

    interpretation = interpretation.model_copy(update={
        "uncertainties": safe_model_uncertainties(interpretation.uncertainties),
        "proposed_next_question": safe_model_question(interpretation.proposed_next_question),
    })
    if gps_target is not None and request.device_location is not None:
        interpretation = apply_gps_target(interpretation, gps_target)

    extracted = interpretation.context_patch
    supplied = " ".join(request.text.casefold().split())
    if not planning_details and (extracted.booked_hotel_name or extracted.booked_hotel_stay):
        hotel_name = extracted.booked_hotel_name
        literal_hotel = (hotel_name and hotel_name.casefold() in supplied
                         and BOOKED_STATEMENT.search(supplied) and not NEGATED_STAY.search(supplied))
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
    if (state.context.booked_planning_base is not None and refers_to_booked_base(request.text)
            and not requests_hotel_discovery(request.text)):
        group_patch = extracted.request_groups
        if group_patch and group_patch.operation in {PatchOperation.ADD, PatchOperation.REPLACE}:
            groups = [group for group in group_patch.groups if group.kind.value != "hotel"]
            if len(groups) != len(group_patch.groups):
                # Positional replacements require aligned groups and targets.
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
        if action is ConversationInterpretationAction.START_NEW_TRIP and trip_decision(request.text, interpretation) != "new":
            action = ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST
        interpretation = interpretation.model_copy(update={
            "action": action,
            "context_patch": extracted.model_copy(update={"request_groups": group_patch}),
        })
    extracted = interpretation.context_patch
    if (extracted.starting_location is not None and extracted.starting_location.source == "venue"
            and not all(part.strip().casefold() in supplied for part in extracted.starting_location.search_text.split(","))):
        interpretation = interpretation.model_copy(update={"context_patch": extracted.model_copy(update={"starting_location": None})})

    if (
        interpretation.action is ConversationInterpretationAction.CONFIRM_SUMMARY
        and interpretation.context_patch.model_dump(exclude_none=True)
    ):
        # A supplied detail is a correction/review, even when its extracted
        # value equals the stored value. Only acceptance of the whole summary
        # may dispatch recommendations; never infer it from a targeted update.
        interpretation = interpretation.model_copy(update={
            "action": ConversationInterpretationAction.CORRECT_INFORMATION,
        })

    decision_reply = None
    decision = None
    requested_interpretation_action = interpretation.action.value
    if selection_text is None and page_target is None and evidence_notice is None and (
        interpretation.action in {
            ConversationInterpretationAction.SELECT_RECOMMENDATION,
            ConversationInterpretationAction.REMOVE_RECOMMENDATION,
            ConversationInterpretationAction.REPLACE_RECOMMENDATION,
        }
        and not interpretation.context_patch.model_dump(exclude_none=True)
        and not interpretation.requires_clarification
    ):
        selection_text = selection_command(request.text, explicit_action=True)
    action_validation = validate_requested_action(
        interpretation, state.context, request.device_location, request.text,
        saved_page_request=page_target is not None,
        saved_selection_request=selection_text is not None,
    )
    if state.context.awaiting_trip_decision and action_validation.explanation is None and evidence_notice is None and page_target is None and selection_text is None:
        decision = trip_decision(request.text, interpretation)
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
        # Fail atomically: unsupported actions cannot smuggle context mutations
        # or provider work through an otherwise valid patch.
        interpretation = ConversationInterpretation(action=ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST)
        location_choice_context = None

    patch_needs_clarification = False
    try:
        keep_current_facts = (
            evidence_notice is not None
            or gps_waiting
            or page_target is not None
            or selection_text is not None
            or action_validation.explanation is not None
            or (state.context.awaiting_trip_decision and decision is None)
            or (decision == "modify" and decision_reply is not None)
        )
        patched_context = route_time_context or (state.context if keep_current_facts else apply_conversation_interpretation(
            current_context=location_choice_context or state.context,
            interpretation=interpretation,
            traveller_message=request.text,
            device_location=request.device_location,
        ))
    except ContextPatchClarificationRequired as error:
        # Reject an ambiguous patch atomically. Preserve all facts, but suspend
        # confirmation while an uncertainty prevents safe action dispatch.
        patched_data = state.context.model_dump(mode="python")
        patched_data["uncertainties"] = [str(error)]
        patched_data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
        patched_context = refresh_missing_fields(
            TravelContext.model_validate(patched_data)
        )
        patch_needs_clarification = True
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "The interpreted travel information could not " "be applied safely."
            ),
        ) from error

    pending_location = None
    if route_time_context is None and not keep_current_facts and not patch_needs_clarification:
        patched_context, pending_location = await _verify_context_locations(
            patched_context
        )
        if (
            interpretation.context_patch.request_groups is None
            or not state.context.request_groups
            or interpretation.action is ConversationInterpretationAction.START_NEW_TRIP
        ):
            # A structured update already identifies its affected groups. The
            # broad short-answer fallback must not change unrelated groups too.
            patched_context = apply_no_specific_preference_reply(
                patched_context,
                request.text,
            )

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
        # A redundant extraction patch must not lose the authoritative
        # confirmation state when no traveller fact actually changed.
        restored_context_data = patched_context.model_dump(mode="python")
        restored_context_data["stage"] = TravelContextStage.AWAITING_CONFIRMATION
        restored_context_data["is_confirmed"] = False
        restored_context_data["confirmation_summary"] = (
            state.context.confirmation_summary
        )
        patched_context = TravelContext.model_validate(restored_context_data)

    created_at = datetime.now(timezone.utc)
    next_context_revision = state.context_revision + 1

    context_data = patched_context.model_dump(
        mode="python",
    )
    context_data["revision"] = next_context_revision
    if decision is not None:
        context_data["awaiting_trip_decision"] = False

    updated_context = TravelContext.model_validate(context_data)

    if updated_context.is_confirmed and (
        not _has_current_confirmation_summary(updated_context)
        or (
            interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY
            and not _has_recorded_summary_acceptance(updated_context, state.recent_messages)
        )
    ):
        # A legacy/stale flag alone cannot prove the current facts were reviewed.
        updated_context = updated_context.model_copy(update={
            "stage": TravelContextStage.COLLECTING,
            "is_confirmed": False,
            "confirmation_summary": None,
        })

    preference_problem = request_preference_problem(updated_context.request_groups)
    if preference_problem is not None:
        updated_context = updated_context.model_copy(update={
            "stage": TravelContextStage.COLLECTING,
            "is_confirmed": False,
            "confirmation_summary": None,
        })

    reply = grounded_reply(request.text, interpretation.assistant_reply, interpretation.response_intent.value)
    model_question = interpretation.proposed_next_question or safe_model_question(interpretation.assistant_reply)
    model_question_is_relevant = is_relevant_question(updated_context, model_question)
    next_question = build_next_question(updated_context, model_question)

    confirmation_accepted = False
    recommendation_groups: list[dict[str, Any]] = []
    external_apis_called = False

    itinerary_text: str | None = None
    itinerary_data: dict[str, Any] | None = None
    explicit_stops = _has_explicit_stops(updated_context)
    itinerary_notice = None if explicit_stops else itinerary_stop_limit_problem(updated_context)
    route_warning = None
    page_reply: str | None = None
    page_update = None

    stored_chat_title = state.chat_data.get("title")

    normalized_stored_title = (
        stored_chat_title.strip() if isinstance(stored_chat_title, str) else ""
    )

    temporary_chat_title = (
        not normalized_stored_title
        or normalized_stored_title.lower()
        in {
            "new chat",
            "new trip",
        }
        or normalized_stored_title.lower().startswith("new chat ")
    )

    suggested_chat_title = (
        interpretation.suggested_chat_title if temporary_chat_title else None
    )

    selection_reply = None
    route_pages = None
    recompute_after_removal = False
    route_intent = interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY
    accepts_summary = (
        itinerary_notice is None
        and interpretation.action is ConversationInterpretationAction.CONFIRM_SUMMARY
        and _is_explicit_summary_acceptance(request.text)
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
        and state.context.stage is TravelContextStage.CONFIRMED
        and state.context.is_confirmed
        and _has_current_confirmation_summary(state.context)
        and _has_recorded_summary_acceptance(state.context, state.recent_messages)
        and _confirmation_fact_snapshot(state.context) == _confirmation_fact_snapshot(updated_context)
        and updated_context.is_confirmed
        and updated_context.is_ready_for_confirmation
        and not interpretation.requires_clarification
        and not interpretation.requires_user_confirmation
    )
    if (selection_text is None and page_target is None and explicit_stops
            and interpretation.action is not ConversationInterpretationAction.START_NEW_TRIP
            and (route_intent or accepts_summary or context_key(state.context) != context_key(updated_context))
            and _route_pool_facts(state.context) == _route_pool_facts(updated_context)):
        saved = load_recommendation_pages(state)
        if saved is not None:
            route_pages = saved[0]
            if route_pages["contextKey"] != context_key(updated_context):
                page_update = (route_pages, {**route_pages, "contextKey": context_key(updated_context)})

    if selection_text is not None:
        saved = None
        if (updated_context.is_confirmed and not updated_context.uncertainties
                and _has_current_confirmation_summary(updated_context)):
            saved = load_recommendation_pages(state)
        if saved is None:
            selection_reply = "The requested selection cannot run without a current verified recommendation list. Which place would you like to find in the current trip?"
        else:
            page_state, saved_groups = saved
            try:
                updated_context, selection_reply, selection_state = apply_selections(
                    selection_text, updated_context, page_state, saved_groups,
                )
            except SelectionClarification as error:
                selection_reply = str(error)
            else:
                if selection_state != page_state:
                    page_update = (page_state, selection_state)
                    removed = set(state.context.selected_place_ids) - set(updated_context.selected_place_ids)
                    added = set(updated_context.selected_place_ids) - set(state.context.selected_place_ids)
                    if page_state.get("routeOverrun") is True and removed and not added:
                        route_pages = page_state
                        recompute_after_removal = True
    elif page_target is not None:
        saved = None
        if (updated_context.is_confirmed and not updated_context.uncertainties
                and _has_current_confirmation_summary(updated_context)):
            saved = load_recommendation_pages(state)
        if saved is None:
            page_reply = "There are no saved recommendations to page through for the current trip. Confirm the current details to get recommendations first."
        else:
            page_state, saved_groups = saved
            page_reply, recommendation_groups, next_state = next_page(page_target, updated_context, page_state, saved_groups)
            if next_state is not None:
                page_update = (page_state, next_state)
    elif can_reuse_confirmation and not explicit_stops:
        # Reuse only a previously accepted, unchanged itinerary context.
        try:
            recommendation_started_at = perf_counter()

            itinerary_source_groups = await generate_conversation_recommendations(
                updated_context,
                include_internal_route_matrix=(
                    updated_context.requires_complete_itinerary
                ),
            )

            recommendation_seconds += perf_counter() - recommendation_started_at

            itinerary_started_at = perf_counter()

            if updated_context.requires_complete_itinerary:
                itinerary_text, itinerary_data, itinerary_notice = await _build_capacity_checked_itinerary(
                    context=updated_context,
                    recommendation_groups=itinerary_source_groups,
                )

                itinerary_seconds += perf_counter() - itinerary_started_at

                for group in itinerary_source_groups:
                    result = group.get("result")

                    if isinstance(result, dict):
                        result.pop("_internalRouteMatrix", None)

        except ConversationRecommendationAdapterError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    "The trip details could not be converted "
                    "into itinerary recommendations."
                ),
            ) from error

        except ConversationItineraryBuilderError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error

        external_apis_called = True
        recommendation_groups = itinerary_source_groups

    elif accepts_summary and not (explicit_stops and updated_context.requires_complete_itinerary):
        try:
            updated_context = confirm_travel_context(updated_context)
        except ValueError as error:
            raise HTTPException(
                status_code=(status.HTTP_422_UNPROCESSABLE_CONTENT),
                detail=(
                    "The trip details cannot be confirmed "
                    "at the current conversation stage."
                ),
            ) from error

        try:
            recommendation_started_at = perf_counter()

            itinerary_source_groups = await generate_conversation_recommendations(
                updated_context,
                include_internal_route_matrix=(
                    updated_context.requires_complete_itinerary
                ),
            )

            recommendation_seconds += perf_counter() - recommendation_started_at

            itinerary_started_at = perf_counter()

            if updated_context.requires_complete_itinerary:
                itinerary_text, itinerary_data, itinerary_notice = await _build_capacity_checked_itinerary(
                    context=updated_context,
                    recommendation_groups=itinerary_source_groups,
                )

                itinerary_seconds += perf_counter() - itinerary_started_at

                for group in itinerary_source_groups:
                    result = group.get("result")

                    if isinstance(result, dict):
                        result.pop("_internalRouteMatrix", None)
        except ConversationRecommendationAdapterError as error:
            raise HTTPException(
                status_code=(status.HTTP_422_UNPROCESSABLE_CONTENT),
                detail=(
                    "The confirmed trip details could not "
                    "be converted into recommendation "
                    "requests."
                ),
            ) from error
        except ConversationItineraryBuilderError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from error

        external_apis_called = True
        confirmation_accepted = True
        recommendation_groups = itinerary_source_groups

    if recompute_after_removal or (explicit_stops and updated_context.requires_complete_itinerary
                                  and (can_reuse_confirmation or accepts_summary)):
        itinerary_started_at = perf_counter()
        if accepts_summary:
            updated_context = confirm_travel_context(updated_context)
        active_pages = page_update[1] if page_update is not None else (route_pages or {})
        try:
            itinerary_text, itinerary_data = await build_conversation_itinerary(
                context=updated_context, recommendation_groups=[],
                selected_results=active_pages.get("selectedResults", {}),
            )
            external_apis_called = True
        except SelectedRouteOverrun as error:
            route_warning = error
            external_apis_called = True
        except ConversationItineraryBuilderError as error:
            itinerary_notice = str(error)
        itinerary_seconds += perf_counter() - itinerary_started_at
        if route_pages is not None:
            revised_pages = {**active_pages}
            if route_warning is not None:
                revised_pages["routeOverrun"] = True
            else:
                revised_pages.pop("routeOverrun", None)
            if revised_pages != route_pages:
                page_update = (route_pages, revised_pages)

    if itinerary_text is not None:
        assistant_text = "\n\n".join(filter(None, (selection_reply, itinerary_text, TRIP_DECISION_QUESTION)))
        message_type = ConversationMessageType.ITINERARY
        next_action = ConversationNextAction.ASK_MODIFY_OR_NEW_TRIP
        updated_context = updated_context.model_copy(update={"awaiting_trip_decision": True})

    elif route_warning is not None:
        assistant_text = "\n\n".join(filter(None, (selection_reply, str(route_warning))))
        message_type = ConversationMessageType.WARNING
        next_action = ConversationNextAction.NONE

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

    elif gps_waiting:
        assistant_text = "This GPS request needs a location from your device. I have kept your existing locations."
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
        next_action = (ConversationNextAction.ASK_MODIFY_OR_NEW_TRIP if decision is None
                       else ConversationNextAction.ASK_QUESTION)

    elif confirmation_accepted:
        assistant_text = (
            "Your trip details are confirmed. " "Your recommendations are ready."
        )
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.NONE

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
        if pending_location.role == "bookedBase":
            assistant_text = (f"I could not verify {pending_location.query} as a specific Sri Lankan hotel. "
                              "What is the booked hotel's exact name and city?")
        elif pending_location.role == "routeOrigin" and updated_context.starting_location.source is TravelLocationSource.FIXED_PLACE:
            assistant_text = (f"I could not verify {pending_location.query} as a specific Sri Lankan venue. "
                              "What is the venue's exact name and city?")
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif updated_context.unresolved_travel_mode is not None:
        assistant_text = f"That travel method is unsupported or unclear. {MODE_QUESTION}"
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
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif (
        reply is not None
        and interpretation.response_intent.value in {"requestAdvice", "askTravelQuestion", "socialChat"}
        and (
            "?" in request.text
            or re.search(r"^\s*(?:what|which|why|how|can|could|should|would|is|are|do|does|tell me|explain|recommend|hello|hi\b|hey|thanks|thank you)", request.text, re.I)
        )
    ):
        # Answer the actual message; resume collection on a later turn rather
        # than replacing useful advice with an unrelated missing-field prompt.
        assistant_text = reply
        message_type = ConversationMessageType.TEXT
        next_action = (ConversationNextAction.ASK_QUESTION if interpretation.requires_user_confirmation
                       else ConversationNextAction.NONE)

    elif (
        confirmation_facts_changed
        and updated_context.is_ready_for_confirmation
    ):
        confirmation_summary = build_confirmation_summary(updated_context)

        context_data = updated_context.model_dump(
            mode="python",
        )
        context_data["stage"] = TravelContextStage.AWAITING_CONFIRMATION
        context_data["is_confirmed"] = False
        context_data["confirmation_summary"] = confirmation_summary

        updated_context = TravelContext.model_validate(context_data)

        assistant_text = confirmation_summary
        message_type = ConversationMessageType.CONFIRMATION
        next_action = ConversationNextAction.REQUEST_CONFIRMATION

    elif confirmation_facts_changed and next_question is not None:
        assistant_text = next_question
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.ASK_QUESTION

    elif (
        updated_context.is_ready_for_confirmation
        and next_question is None
        and not updated_context.is_confirmed
    ):
        # The deterministic backend owns required-information decisions.
        # Once a request is complete and there is no canonical next question,
        # an optional GPT question must not delay the required Q5 summary.
        confirmation_summary = build_confirmation_summary(updated_context)

        context_data = updated_context.model_dump(
            mode="python",
        )
        context_data["stage"] = TravelContextStage.AWAITING_CONFIRMATION
        context_data["confirmation_summary"] = confirmation_summary

        updated_context = TravelContext.model_validate(context_data)

        assistant_text = confirmation_summary
        message_type = ConversationMessageType.CONFIRMATION
        next_action = ConversationNextAction.REQUEST_CONFIRMATION

    elif next_question is not None:
        # The backend owns which fact is relevant next. A fluent GPT reply
        # must not replace that deterministic question with an unrelated one.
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

    elif (
        updated_context.is_ready_for_confirmation
        and not updated_context.is_confirmed
    ):
        confirmation_summary = build_confirmation_summary(updated_context)

        context_data = updated_context.model_dump(
            mode="python",
        )
        context_data["stage"] = TravelContextStage.AWAITING_CONFIRMATION
        context_data["confirmation_summary"] = confirmation_summary

        updated_context = TravelContext.model_validate(context_data)

        assistant_text = confirmation_summary
        message_type = ConversationMessageType.CONFIRMATION
        next_action = ConversationNextAction.REQUEST_CONFIRMATION

    else:
        assistant_text = (
            "I understood your trip details, but I still need "
            "one required detail before preparing the "
            "confirmation summary."
        )
        message_type = ConversationMessageType.TEXT
        next_action = ConversationNextAction.NONE

    location_verification_pending = _has_unverified_context_location(
        updated_context
    )

    if message_type is not ConversationMessageType.CONFIRMATION:
        assistant_text = _apply_conversation_punctuation_style(assistant_text)

    forecast = await trip_period_forecast(updated_context, itinerary_data) if external_apis_called else []
    forecast_text = coverage_notice(forecast, limit=4000 - len(assistant_text) - 2)
    if forecast_text:
        assistant_text += "\n\n" + forecast_text

    assistant_id = f"assistant_{uuid4().hex}"
    if route_warning is not None and route_pages is None:
        page_update = (None, {**new_recommendation_page_state(updated_context, assistant_id, []), "routeOverrun": True})
    if recommendation_groups and page_target is None:
        recommendation_groups = ranked_groups(recommendation_groups)
        page_update = (None, new_recommendation_page_state(updated_context, assistant_id, recommendation_groups))

    assistant_message = AssistantConversationMessage(
        id=assistant_id,
        sequence=request.traveller_message_sequence + 1,
        type=message_type,
        text=assistant_text,
        created_at=created_at,
        data={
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
            "showRecommendationNotice": page_reply is not None or itinerary_notice is not None or bool(forecast_text),
            "itinerary": itinerary_data,
            **({"tripForecast": forecast} if forecast else {}),
            **({"routeOverrun": {"requiredSeconds": route_warning.required_seconds,
                                "availableSeconds": route_warning.available_seconds}} if route_warning else {}),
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
        suggested_chat_title=suggested_chat_title,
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

    persistence_options = {"recommendation_pages": page_update} if page_update is not None else {}
    persisted_response = persist_conversation_response(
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
