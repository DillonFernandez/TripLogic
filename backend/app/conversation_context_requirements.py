"""Works out which trip details are still missing."""

from __future__ import annotations
import re

from app.conversation_models import (
    FixedTravelPlaceRole,
    TravelContext,
    TravelRequestKind,
)

MISSING_REQUEST_GROUPS = "requestGroups"
MISSING_STARTING_LOCATION = "startingLocation"
MISSING_SEARCH_LOCATION = "searchLocation"
MISSING_FINAL_ENDING_LOCATION = "finalEndingLocation"
MISSING_TRIP_START_DATE = "tripStartDate"
MISSING_TRIP_END_DATE = "tripEndDate"
MISSING_AVAILABLE_TIME = "availableTime"
MISSING_DAILY_START_TIME = "dailyStartTime"
MISSING_DAILY_END_TIME = "dailyEndTime"
MISSING_TRAVELLER_TYPE = "travellerType"
MISSING_TRAVEL_MODE = "travelMode"


# Lists what is still needed before the summary can be shown. A complete itinerary needs more than
# a simple search.
def compute_missing_fields(
    context: TravelContext,
) -> list[str]:
    missing_fields: list[str] = []

    if not context.request_groups:
        missing_fields.append(MISSING_REQUEST_GROUPS)

    if context.requires_complete_itinerary:
        if not _has_supplied_route_anchor(context):
            missing_fields.append(MISSING_STARTING_LOCATION)

        if not _has_supplied_final_ending_location(context):
            missing_fields.append(MISSING_FINAL_ENDING_LOCATION)

    elif not _has_supplied_search_location(context):
        missing_fields.append(MISSING_SEARCH_LOCATION)

    if context.requires_trip_period:
        if context.trip_start_date is None:
            missing_fields.append(MISSING_TRIP_START_DATE)

        if context.trip_end_date is None:
            missing_fields.append(MISSING_TRIP_END_DATE)

    has_start_time = context.daily_start_time is not None
    has_end_time = context.daily_end_time is not None

    only_hotels = bool(context.request_groups) and all(group.kind is TravelRequestKind.HOTEL for group in context.request_groups)
    clock_duration = bool(re.search(r"\b(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)\b|\d\s*[hms]\b", context.available_time_description or "", re.I))
    has_clock_window = has_end_time or clock_duration or (has_start_time and not only_hotels)
    default_multi_day_hours = context.requires_complete_itinerary and context.is_multi_day and not clock_duration
    if (context.requires_complete_itinerary or has_clock_window) and not default_multi_day_hours:
        if not has_start_time:
            missing_fields.append(MISSING_DAILY_START_TIME)

        if not has_end_time and (context.requires_complete_itinerary or clock_duration):
            missing_fields.append(MISSING_DAILY_END_TIME)

    simple_route_independent_discovery = (
        _is_simple_route_independent_discovery(context)
    )

    if (
        context.traveller_type is None
        and not context.travel_party_description
        and not simple_route_independent_discovery
    ):
        missing_fields.append(MISSING_TRAVELLER_TYPE)

    if not context.travel_modes and not simple_route_independent_discovery:
        missing_fields.append(MISSING_TRAVEL_MODE)

    return missing_fields


# Tells whether the trip only asks for places to be listed. Such a search needs no travel mode
# or traveller type.
def _is_simple_route_independent_discovery(
    context: TravelContext,
) -> bool:
    return (
        not context.requires_complete_itinerary
        and bool(context.request_groups)
        and all(
            group.kind
            in {
                TravelRequestKind.ATTRACTION,
                TravelRequestKind.HOTEL,
                TravelRequestKind.RESTAURANT,
            }
            for group in context.request_groups
        )
    )


# Returns the trip with an updated list of missing details.
def refresh_missing_fields(
    context: TravelContext,
) -> TravelContext:
    context_data = context.model_dump(mode="python")

    context_data["missing_fields"] = compute_missing_fields(context)

    return TravelContext.model_validate(context_data)


# Tells whether there is a place to start from, which can also be a booked or chosen hotel.
def _has_supplied_route_anchor(
    context: TravelContext,
) -> bool:
    if context.starting_location is not None:
        return True
    if context.can_plan_overnight_base:
        return True

    return any(
        place.role is FixedTravelPlaceRole.DAILY_BASE and place.confirmed
        for place in context.fixed_places
    )


# Tells whether every search has an area, either its own or the starting point.
def _has_supplied_search_location(
    context: TravelContext,
) -> bool:
    if not context.request_groups:
        return False

    has_fallback_location = _has_supplied_route_anchor(context)

    return all(
        group.search_location is not None or has_fallback_location
        for group in context.request_groups
    )


# Tells whether the end of the trip is known. Trips with a hotel can end there when nothing
# else was said.
def _has_supplied_final_ending_location(
    context: TravelContext,
) -> bool:
    endpoints = [place for place in context.fixed_places if place.role is FixedTravelPlaceRole.END_POINT]
    return (any(place.confirmed for place in endpoints) if endpoints
            else context.booked_planning_base is not None or context.can_plan_overnight_base)
