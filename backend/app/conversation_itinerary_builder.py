from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from itertools import combinations, permutations
from typing import Any
from fastapi import HTTPException

from app.conversation_models import (
    FixedTravelPlaceRole,
    TravelContext,
)
from app.conversation_trip_window import sri_lanka_now
from app.conversation_itinerary_access import access_barrier, access_notices, access_order_penalty, fixed_place_access
from app.conversation_itinerary_opening import next_visit_start, opening_windows
from app.conversation_itinerary_timing import (
    STOP_BUFFER_SECONDS,
    leg_buffer_seconds,
    matrix_value,
    scheduled_travel_seconds,
    visit_duration,
)
from app.openrouteservice import WHEELCHAIR_ROUTE_NOTICE, get_route_matrix
from app.venue_accessibility import assess_venue_accessibility
from app.conversation_weather import forecast_coverage, forecast_observation_text, load_confirmed_forecasts, visit_weather
from app.sri_lanka_boundary import is_supported_coordinate
from app.trip_constraints import constraint_access_needs, evaluate_constraints, matching_constraints

MAXIMUM_ITINERARY_STOPS = 5
MAXIMUM_CANDIDATES = 8


class ConversationItineraryBuilderError(ValueError):
    """Raised when a trusted itinerary cannot be built."""


class ItineraryNotFeasible(ConversationItineraryBuilderError):
    """Keep valid recommendations visible when the route cannot be scheduled."""


class SelectedRouteOverrun(ItineraryNotFeasible):
    def __init__(
        self, required_seconds: int, available_seconds: int, suggestions: list[dict],
        itinerary_text: str, itinerary_data: dict,
    ):
        self.required_seconds = required_seconds
        self.available_seconds = available_seconds
        self.additional_seconds = required_seconds - available_seconds
        self.suggestions = suggestions
        self.itinerary_text = itinerary_text
        self.itinerary_data = itinerary_data
        summary = (
            f"The selected route needs at least {_format_duration(required_seconds)} including travel, "
            f"visits, extra time for delays and any wait for opening. Available time is {_format_duration(available_seconds)}. "
            f"You need {_format_duration(self.additional_seconds)} more."
        )
        if suggestions:
            lines = [
                f"Remove {' and '.join(option['stopNames'])} to save {_format_duration(option['secondsSaved'])}. "
                f"The best remaining order needs {_format_duration(option['requiredSeconds'])}, including "
                f"{_format_duration(option['travelSeconds'])} travel, "
                f"{_format_duration(option['visitSeconds'])} visits, "
                f"{_format_duration(option['bufferSeconds'])} extra time for delays and "
                f"{_format_duration(option['openingWaitSeconds'])} waiting."
                for option in suggestions
            ]
            summary += "\n\nRemoval options\n" + "\n".join(lines)
        else:
            summary += "\n\nNo removal option fits the time window while keeping the required stops and at least one selected place."
        super().__init__(
            summary + "\n\nYour selections are unchanged. Choose a removal, give a longer time window, "
            'or type "I accept the overrun" to keep this route and arrive after the agreed finish time.'
        )

    def details(self) -> dict:
        return {
            "requiredSeconds": self.required_seconds,
            "availableSeconds": self.available_seconds,
            "additionalSeconds": self.additional_seconds,
            "removalSuggestions": self.suggestions,
        }


def itinerary_stop_limit_problem(context: TravelContext) -> str | None:
    if not context.requires_complete_itinerary or context.is_multi_day:
        return None
    requested = sum(
        max(group.requested_count or 1, len(group.selected_place_ids)) for group in context.request_groups
        if group.required and group.kind.value in {"attraction", "restaurant"}
    )
    if requested > MAXIMUM_ITINERARY_STOPS:
        return (
            f"A single-day itinerary supports at most {MAXIMUM_ITINERARY_STOPS} stops. "
            f"Which {MAXIMUM_ITINERARY_STOPS} or fewer stops should I prioritize?"
        )
    return None


def itinerary_candidate_capacity(groups: list[dict[str, Any]]) -> tuple[str | None, bool]:
    candidates = _extract_candidates(groups, limit=None)
    if len(candidates) <= MAXIMUM_CANDIDATES:
        return None, False
    available = Counter(candidate["requestGroupId"] for candidate in candidates)
    represented = Counter(candidate["requestGroupId"] for candidate in candidates[:MAXIMUM_CANDIDATES])
    if any(
        group.get("required", True)
        and represented[group["requestGroupId"]] < min(
            available[group["requestGroupId"]],
            group.get("requestedCount") or 1,
        )
        for group in groups if "requestGroupId" in group
    ):
        return (
            f"Trip Logic can check at most {MAXIMUM_CANDIDATES} itinerary candidates "
            f"and schedule at most {MAXIMUM_ITINERARY_STOPS} stops. "
            "Which groups should I prioritize for the route?",
            True,
        )
    return None, True


async def build_conversation_itinerary(
    *,
    context: TravelContext,
    recommendation_groups: list[dict[str, Any]],
    selected_results: dict | None = None,
) -> tuple[str, dict[str, Any]]:
    if not context.is_confirmed:
        raise ConversationItineraryBuilderError(
            "The trip must be confirmed before building an itinerary."
        )

    if context.trip_start_date is None:
        raise ConversationItineraryBuilderError("A trip date is required.")

    if context.is_multi_day:
        from app.conversation_multi_day import build_multi_day_itinerary

        return await build_multi_day_itinerary(context, recommendation_groups, selected_results)

    if context.daily_start_time is None or context.daily_end_time is None:
        raise ConversationItineraryBuilderError(
            "A daily start and finish time are required."
        )

    if not context.travel_modes:
        raise ConversationItineraryBuilderError("A travel mode is required.")

    base_name, base_latitude, base_longitude = _route_anchor(context)
    endpoint = _route_endpoint(context, (base_name, base_latitude, base_longitude))
    if selected_results is None:
        raise ItineraryNotFeasible("Select at least one displayed place before building the final itinerary.")
    candidates = _explicit_candidates(context, selected_results)

    _prepare_visits(context, candidates)
    base_access = _accommodation_access(context)

    start = datetime.combine(context.trip_start_date, _parse_time(context.daily_start_time))
    deadline = datetime.combine(context.trip_start_date, _parse_time(context.daily_end_time))
    if deadline <= start:
        raise ConversationItineraryBuilderError("The finish time must be after the start time for this single-day itinerary.")
    allowance = int((deadline - start).total_seconds())

    locations = [(base_latitude, base_longitude),
                 *((candidate["latitude"], candidate["longitude"]) for candidate in candidates)]
    endpoint_index = 0
    if not _coordinates_match(*locations[0], *endpoint[1:]):
        endpoint_index = len(locations)
        locations.append(endpoint[1:])

    fixed_bases = _fixed_base_candidates(context)
    for base in fixed_bases:
        point = base["latitude"], base["longitude"]
        if point not in locations:
            locations.append(point)
    travel_mode = context.travel_modes[0]
    metrics = _reuse_route_metrics(recommendation_groups, locations, travel_mode=travel_mode)
    if metrics is None:
        try:
            matrix = await get_route_matrix(locations=locations, travel_mode=travel_mode)
        except HTTPException as error:
            label = "Wheelchair route" if travel_mode == "wheelchair" else "Route"
            raise ItineraryNotFeasible(f"{label} durations and distances are unavailable, so I could not verify a schedule.") from error
        metrics = matrix.get("durationsSeconds"), matrix.get("distancesMeters")
    if not all(isinstance(value, list) for value in metrics):
        raise ItineraryNotFeasible("Route durations or distances are unavailable, so I could not verify a schedule.")
    custom_notes = _verify_itinerary_constraints(context, [*candidates, *fixed_bases], metrics, locations, locations[0])

    schedule_args = (start, base_name, endpoint[0], travel_mode, candidates)
    positions = tuple(range(1, len(candidates) + 1))
    hours = [opening_windows(candidate.get("hours"), start.date()) for candidate in candidates]
    options = _route_options(schedule_args, positions, metrics, endpoint_index, hours, allowance)
    if not options:
        if not any(_route_legs(metrics[0], order, endpoint_index) is not None
                   and _route_legs(metrics[1], order, endpoint_index, rounded=False) is not None
                   for order in permutations(positions)):
            raise ItineraryNotFeasible("Route durations or distances are unavailable for a complete route through every selected and required stop.")
        raise ItineraryNotFeasible("I could not place every selected and required visit within its listed opening hours and the same Sri Lankan day. Your choices are unchanged.")
    shortest, route = options[0]
    overrun = shortest.seconds > allowance
    forecasts = await load_confirmed_forecasts(context, [locations[index] for index in positions])
    weather = _schedule_weather(route.stops, forecasts)
    baseline_score = _weather_score(weather)
    baseline_risk = (sum(visit["status"] == "high" for visit in weather),
                     sum(visit["status"] == "moderate" for visit in weather))
    baseline_coverage = sum(visit["complete"] for visit in weather)
    reordered = False
    access_reordered = False
    if not overrun and len(positions) > 1:
        key = (baseline_score or (0, 0), access_order_penalty(route.stops))
        baseline_access = key[1]
        for minimum, alternate in options[1:]:
            if minimum.seconds > allowance:
                break
            conditions = _schedule_weather(alternate.stops, forecasts)
            alternative_score = _weather_score(conditions)
            if baseline_score is not None and alternative_score is None:
                continue
            if baseline_score is None and (
                sum(visit["complete"] for visit in conditions) < baseline_coverage
                or (sum(visit["status"] == "high" for visit in conditions),
                    sum(visit["status"] == "moderate" for visit in conditions)) > baseline_risk
            ):
                continue
            score = (alternative_score if baseline_score is not None else (0, 0),
                     access_order_penalty(alternate.stops))
            if score < key:
                key, route, weather = score, alternate, conditions
        reordered = baseline_score is not None and key[0] < baseline_score
        access_reordered = key[1] < baseline_access

    text, stops, finish = route.text, route.stops, route.finish
    legs, visits, leg_buffers = route.legs, route.visits, route.leg_buffers
    buffer_seconds, total = route.buffer_seconds, route.seconds
    text += (
        f"\nPlanned time: {_format_duration(total)} "
        f"({_format_duration(sum(legs))} travel, {_format_duration(sum(visits))} visits, "
        f"{_format_duration(buffer_seconds)} extra time for delays"
        + (f", {_format_duration(route.wait_seconds)} waiting for opening" if route.wait_seconds else "")
        + ")."
    )
    if not overrun:
        text += f"\nTime remaining before {_format_time(deadline)}: {_format_duration(allowance - total)}."
    text += f"\nRoute distance: {route.distance / 1000:.2f} km."
    if unknown_hours := [stop["name"] for stop in stops if stop["openingStatus"] == "unknown"]:
        text += "\nOpening hours are unverified for " + ", ".join(unknown_hours) + "."
    if any(stop["openingStatus"] == "fitsListedHours" for stop in stops):
        text += "\nScheduled visits use listed regular hours where available. Confirm date-specific changes with each place."
    for notice in access_notices([*stops, *base_access]):
        text += f"\n{notice}"
    if access_reordered:
        text += "\nI scheduled stops with stronger venue accessibility evidence earlier."
    if custom_notes:
        text += "\n" + "\n".join(custom_notes)
    if travel_mode == "wheelchair":
        text += f"\n{WHEELCHAIR_ROUTE_NOTICE}"
    for stop, conditions in zip(stops, weather, strict=True):
        stop["visitWeather"] = conditions
    if reordered:
        text += "\nI reordered the same stops to reduce forecast risk during their scheduled visits."
    if forecasts:
        for stop in stops:
            conditions = stop["visitWeather"]
            if summary := forecast_observation_text(conditions):
                text += f'\n{stop["name"]}: Visit forecast — {summary}.'
            if conditions["status"] != "unknown":
                text += f'\n{stop["name"]}: {conditions["status"]} weather risk in available hourly forecasts during the visit.'
            if not conditions["complete"]:
                text += f'\n{stop["name"]}: hourly forecast coverage for the visit is incomplete.'
    itinerary = {
        "date": context.trip_start_date.isoformat(),
        "startTime": context.daily_start_time,
        "endTime": context.daily_end_time,
        "travelMode": travel_mode,
        "base": {"name": base_name, "latitude": base_latitude, "longitude": base_longitude},
        "endpoint": {"name": endpoint[0], "latitude": endpoint[1], "longitude": endpoint[2]},
        "stops": stops,
        "arrivalTime": finish.isoformat(),
        "travelSeconds": sum(legs),
        "routeDistanceMeters": round(route.distance, 3),
        "openingWaitSeconds": route.wait_seconds,
        "timezone": "Asia/Colombo",
        "visitSeconds": sum(visits),
        "reservedBufferSeconds": buffer_seconds,
        "totalDurationSeconds": total,
        "unusedTimeSeconds": max(0, allowance - total),
        "freeBufferMinutes": max(0, allowance - total) // 60,
        "finalLeg": {"travelSeconds": legs[-1], "bufferSeconds": leg_buffers[-1],
                     "distanceMeters": route.distances[-1]},
        "weatherReordered": reordered,
        **({"constraintNotes": custom_notes} if custom_notes else {}),
        **({"accessibilityReordered": access_reordered, "accommodationAccessibility": base_access}
           if base_access or any(stop["venueAccessibilityStatus"] for stop in stops) else {}),
        "stopForecastCoverage": [
            {"name": stop["name"], "latitude": point[0], "longitude": point[1],
             "days": forecast_coverage(context.trip_start_date, context.trip_end_date, forecasts[point])}
            for stop in stops if context.trip_end_date is not None
            and (point := (stop["latitude"], stop["longitude"])) in forecasts
        ],
    }
    if overrun:
        suggestions = _removal_suggestions(schedule_args, shortest, positions, metrics, endpoint_index, hours, allowance)
        raise SelectedRouteOverrun(total, allowance, suggestions, text, itinerary)
    return text, itinerary


def _route_legs(matrix: list, order: tuple[int, ...], endpoint: int, *, rounded: bool = True) -> list | None:
    legs = []
    for source, destination in zip((0, *order), (*order, endpoint), strict=True):
        value = matrix_value(matrix, source, destination)
        if value is None:
            return None
        legs.append(scheduled_travel_seconds(value) if rounded else value)
    return legs


def _route_options(schedule_args, positions, metrics, endpoint, hours, allowance):
    durations, distances = metrics
    candidates = schedule_args[-1]
    options = []
    for order in permutations(positions):
        legs = _route_legs(durations, order, endpoint)
        metres = _route_legs(distances, order, endpoint, rounded=False)
        if legs is None or metres is None:
            continue
        minimum_visits = [candidates[index - 1]["visit"].minimum for index in order]
        minimum = _build_schedule(*schedule_args, order, minimum_visits, legs, metres, hours)
        if minimum is None:
            continue
        available_for_visits = allowance - sum(legs) - minimum.buffer_seconds - minimum.wait_seconds
        visits = _allocate_visit_time(candidates, order, available_for_visits)
        preferred = (_build_schedule(*schedule_args, order, visits, legs, metres, hours)
                     if visits != minimum_visits else minimum)
        if preferred is None or preferred.seconds > allowance:
            preferred = minimum
        options.append((minimum, preferred))
    return sorted(options, key=lambda option: (option[0].seconds, option[0].distance, option[0].order))


def _removal_suggestions(schedule_args, original, positions, metrics, endpoint, hours, allowance):
    candidates = schedule_args[-1]
    removable = tuple(i for i in positions if not candidates[i - 1].get("required"))
    for count in range(1, len(removable) + 1):
        suggestions = []
        for dropped in combinations(removable, count):
            retained = tuple(i for i in positions if i not in dropped)
            if not any(candidates[i - 1]["requestGroupId"] is not None for i in retained):
                continue
            options = _route_options(schedule_args, retained, metrics, endpoint, hours, allowance)
            if not options or options[0][0].seconds > allowance:
                continue
            revised = options[0][0]
            removed = [candidates[i - 1] for i in dropped]
            suggestions.append({
                "stopIds": [stop["id"] for stop in removed],
                "stopNames": [stop["name"] for stop in removed],
                "secondsSaved": original.seconds - revised.seconds,
                "requiredSeconds": revised.seconds,
                "travelSeconds": sum(revised.legs),
                "visitSeconds": sum(revised.visits),
                "bufferSeconds": revised.buffer_seconds,
                "openingWaitSeconds": revised.wait_seconds,
            })
        if suggestions:
            return sorted(suggestions, key=lambda option: (-option["secondsSaved"], option["stopIds"]))[:3]
    return []


def _schedule_weather(stops: list[dict], forecasts: dict) -> list[dict]:
    return [visit_weather(forecasts.get((stop["latitude"], stop["longitude"]), {}),
                          datetime.fromisoformat(stop["visitStart"]), datetime.fromisoformat(stop["visitEnd"]))
            for stop in stops]


def _weather_score(weather: list[dict]) -> tuple[int, int] | None:
    if not all(visit["complete"] for visit in weather):
        return None
    return (sum(visit["status"] == "high" for visit in weather),
            sum(visit["status"] == "moderate" for visit in weather))


def _prepare_visits(context: TravelContext, candidates: list[dict]) -> None:
    groups = {group.id: group for group in context.request_groups}
    for candidate in candidates:
        group = groups.get(candidate["requestGroupId"])
        preferences = [*context.preferences, *([group.query, *group.preferences] if group else [])]
        if candidate.get("notes"):
            preferences.append(candidate["notes"])
        candidate["visit"] = visit_duration(candidate["recommendationType"], preferences, candidate["categories"])
        if problem := access_barrier(candidate["name"], candidate.get("venueAccessibility")):
            raise ItineraryNotFeasible(problem)


def _verify_itinerary_constraints(context, candidates, metrics, coordinates, origin) -> list[str]:
    if not context.custom_constraints:
        return []
    index = {coordinate: position for position, coordinate in enumerate(coordinates)}
    first = index[origin]
    groups = {group.id: group for group in context.request_groups}
    notes = []
    for candidate in candidates:
        group = groups.get(candidate.get("requestGroupId"))
        kinds = (group.query, *group.preferences) if group else tuple(candidate.get("categories", []))
        matched = matching_constraints(context.custom_constraints, candidate["recommendationType"], kinds)
        if not matched:
            continue
        point = candidate["latitude"], candidate["longitude"]
        target = index.get(point)
        seconds, metres = (0, 0) if point == origin else (
            tuple(matrix_value(metric, first, target) for metric in metrics) if target is not None else (None, None)
        )
        for check in evaluate_constraints(matched, candidate.get("constraintAccess"), seconds, metres,
                                          venue_categories=tuple(candidate.get("categories", []))):
            if check.requirement.strength == "required" and check.status != "met":
                problem = ("does not meet" if check.status == "conflict" else "cannot be verified against")
                raise ItineraryNotFeasible(
                    f"{candidate['name']} {problem} the required constraint “{check.requirement.wording}”. "
                    f"{check.evidence} Your choices are saved. Which constraint or stop would you like to change?"
                )
            notes.append(f"{candidate['name']} · {check.explanation()}")
    return notes


def _fixed_base_candidates(context) -> list[dict]:
    if not context.custom_constraints:
        return []
    needs = constraint_access_needs(matching_constraints(context.custom_constraints, "hotel"))
    return [
        {"name": place.name, "latitude": place.location.latitude, "longitude": place.location.longitude,
         "recommendationType": "hotel", "categories": place.location.provider_venue_categories,
         "constraintAccess": fixed_place_access(place, context, sri_lanka_now().date(),
                                               accommodation=True, specific_needs=needs)}
        for place in context.fixed_places
        if place.confirmed and place.location.is_route_ready
        and place.role in {FixedTravelPlaceRole.DAILY_BASE, FixedTravelPlaceRole.OVERNIGHT_STOP}
    ]


def _accommodation_access(context: TravelContext) -> list[dict]:
    results = []
    for place in context.fixed_places:
        if (place.role not in {FixedTravelPlaceRole.DAILY_BASE, FixedTravelPlaceRole.OVERNIGHT_STOP}
                or not place.confirmed or not place.location.is_route_ready):
            continue
        access = fixed_place_access(place, context, sri_lanka_now().date(), accommodation=True)
        if problem := access_barrier(place.name, access):
            raise ItineraryNotFeasible(problem)
        if access is not None:
            results.append({"name": place.name, "venueAccessibilityStatus": access["status"], "venueAccessibility": access})
    return results


def _explicit_candidates(
    context: TravelContext, selected_results: dict, *, limit: int | None = MAXIMUM_ITINERARY_STOPS,
) -> list[dict]:
    candidates = {}
    for group in context.request_groups:
        saved = selected_results.get(group.id, {})
        for identity in group.selected_place_ids:
            place = saved.get(identity)
            if (not isinstance(place, dict) or not place.get("name")
                    or not is_supported_coordinate(place.get("latitude"), place.get("longitude"))):
                raise ItineraryNotFeasible("A selected stop could not be verified against the saved results. Please select it again from the current cards.")
            access = assess_venue_accessibility(
                place, group.kind.value, tuple(context.accessibility_needs), context.travel_modes[0],
                today=sri_lanka_now().date(),
            )
            declared = constraint_access_needs(matching_constraints(
                context.custom_constraints, group.kind.value, (group.query, *group.preferences),
            ))
            constraint_access = (assess_venue_accessibility(place, group.kind.value, declared, None, today=sri_lanka_now().date())
                                 if declared else None)
            candidates.setdefault(identity, {
                "id": identity, "name": place["name"], "latitude": place["latitude"],
                "longitude": place["longitude"], "recommendationType": group.kind.value,
                "requestGroupId": group.id, "explanation": None,
                "categories": [entry["name"] for entry in place.get("categories", [])
                               if isinstance(entry, dict) and isinstance(entry.get("name"), str)],
                "hours": place.get("hours"),
                "venueAccessibility": access.payload() if access is not None else None,
                "constraintAccess": constraint_access.payload() if constraint_access is not None else None,
            })
    if set(context.selected_place_ids) != candidates.keys():
        raise ItineraryNotFeasible("Some selected stops could not be verified against the saved results. Please select them again from the current cards.")
    if not candidates:
        raise ItineraryNotFeasible("Select at least one displayed place before building the final itinerary.")
    for place in context.fixed_places:
        if place.role is not FixedTravelPlaceRole.REQUIRED_STOP:
            continue
        location = place.location
        if (not place.confirmed or not location.is_route_ready
                or not is_supported_coordinate(location.latitude, location.longitude)):
            raise ItineraryNotFeasible(f"I need a verified location for the required stop {place.name} before routing.")
        matching = next((candidate for candidate in candidates.values()
                         if (candidate["id"] == location.provider_place_id
                             or candidate["name"].casefold() == place.name.casefold()) and _coordinates_match(
            candidate["latitude"], candidate["longitude"], location.latitude, location.longitude,
        )), None)
        if matching is not None:
            matching["notes"] = place.notes
            matching["required"] = True
            continue
        candidates[f"fixed:{place.id}"] = {
            "id": place.id, "name": place.name, "latitude": location.latitude,
            "longitude": location.longitude, "recommendationType": "attraction",
            "requestGroupId": None, "explanation": None, "categories": location.provider_venue_categories,
            "notes": place.notes, "required": True,
            "venueAccessibility": fixed_place_access(place, context, sri_lanka_now().date()),
            "constraintAccess": fixed_place_access(
                place, context, sri_lanka_now().date(),
                specific_needs=constraint_access_needs(matching_constraints(
                    context.custom_constraints, "attraction", tuple(location.provider_venue_categories),
                )),
            ) if context.custom_constraints else None,
        }
    if limit is not None and len(candidates) > limit:
        raise ItineraryNotFeasible(
            f"All choices are saved. A single-day itinerary supports at most {MAXIMUM_ITINERARY_STOPS} stops, "
            "including required destinations. Which selected stops would you like to remove?"
        )
    if not candidates:
        raise ItineraryNotFeasible("No selected or required stops remain for this route.")
    return list(candidates.values())


def _route_endpoint(context: TravelContext, origin: tuple[str, float, float]) -> tuple[str, float, float]:
    endpoints = [place for place in context.fixed_places if place.role is FixedTravelPlaceRole.END_POINT]
    if not endpoints:
        if base := context.verified_booked_base:
            return base.name, float(base.location.latitude), float(base.location.longitude)
        return origin
    if len(endpoints) != 1 or not endpoints[0].confirmed or not endpoints[0].location.is_route_ready:
        raise ConversationItineraryBuilderError("One verified final destination is required.")
    place = endpoints[0]
    return place.name, float(place.location.latitude), float(place.location.longitude)


def _route_anchor(
    context: TravelContext,
) -> tuple[str, float, float]:
    location = context.starting_location

    if (
        location is not None
        and location.is_route_ready
        and location.latitude is not None
        and location.longitude is not None
    ):
        return (
            location.display_name,
            float(location.latitude),
            float(location.longitude),
        )

    if location is not None:
        raise ConversationItineraryBuilderError("The supplied starting location must be verified before planning.")

    if base := context.verified_booked_base:
        return base.name, float(base.location.latitude), float(base.location.longitude)

    for place in context.fixed_places:
        if (
            place.role is FixedTravelPlaceRole.DAILY_BASE
            and place.confirmed
            and place.location.is_route_ready
            and place.location.latitude is not None
            and place.location.longitude is not None
        ):
            return (
                place.name,
                float(place.location.latitude),
                float(place.location.longitude),
            )

    raise ConversationItineraryBuilderError(
        "A verified route-ready starting location is required."
    )


def _extract_candidates(
    recommendation_groups: list[dict[str, Any]],
    *,
    limit: int | None = MAXIMUM_CANDIDATES,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()

    for group in recommendation_groups:
        recommendation_type = group.get("recommendationType")

        if recommendation_type not in {
            "attraction",
            "restaurant",
        }:
            continue

        result = group.get("result")

        if not isinstance(result, dict):
            continue

        places: list[Any] = []

        top = result.get("topRecommendations")
        more = result.get("moreRecommendations")

        if isinstance(top, list):
            places.extend(top)

        if isinstance(more, list):
            places.extend(more)

        for place in places:
            if not isinstance(place, dict):
                continue

            name = place.get("name")
            latitude = _number_or_none(place.get("latitude"))
            longitude = _number_or_none(place.get("longitude"))

            if (
                not isinstance(name, str)
                or not name.strip()
                or latitude is None
                or longitude is None
            ):
                continue

            raw_id = (
                place.get("fsqId")
                or place.get("id")
                or (f"{name.strip().casefold()}:" f"{latitude:.6f}:{longitude:.6f}")
            )

            unique_id = str(raw_id)

            if unique_id in seen:
                continue

            seen.add(unique_id)

            candidates.append(
                {
                    "id": unique_id,
                    "name": name.strip(),
                    "latitude": latitude,
                    "longitude": longitude,
                    "recommendationType": recommendation_type,
                    "requestGroupId": group.get("requestGroupId"),
                    "explanation": place.get("explanation"),
                    "categories": [category["name"] for category in place.get("categories", [])
                                   if isinstance(category, dict) and isinstance(category.get("name"), str)],
                }
            )

            if limit is not None and len(candidates) >= limit:
                return candidates

    return candidates


def _reuse_route_metrics(
    recommendation_groups: list[dict[str, Any]], coordinates: list[tuple[float, float]],
    *, travel_mode: str,
) -> tuple[list, list] | None:
    for group in recommendation_groups:
        matrix = group.get("result", {}).get("_internalRouteMatrix")
        if not isinstance(matrix, dict):
            continue
        stored_mode = matrix.get("travelMode")
        if stored_mode != travel_mode and (stored_mode is not None or travel_mode == "wheelchair"):
            continue
        locations = matrix.get("locations")
        durations = matrix.get("durationsSeconds")
        distances = matrix.get("distancesMeters")
        if not all(isinstance(value, list) for value in (locations, durations, distances)):
            continue
        indexes = []
        for coordinates_pair in coordinates:
            index = next((
                i for i, location in enumerate(locations)
                if isinstance(location, dict)
                and _number_or_none(location.get("latitude")) is not None
                and _number_or_none(location.get("longitude")) is not None
                and _coordinates_match(*coordinates_pair, location["latitude"], location["longitude"])
            ), None)
            indexes.append(index)
        if all(index is not None for index in indexes):
            return tuple([[matrix_value(metric, i, j) for j in indexes] for i in indexes]
                         for metric in (durations, distances))
    return None


def _coordinates_match(
    first_latitude: float,
    first_longitude: float,
    second_latitude: float,
    second_longitude: float,
) -> bool:
    tolerance = 0.000001

    return (
        abs(first_latitude - second_latitude) <= tolerance
        and abs(first_longitude - second_longitude) <= tolerance
    )


def _allocate_visit_time(
    candidates: list[dict[str, Any]], selected: list[int], allowance: int,
) -> list[int]:
    durations = [candidates[index - 1]["visit"] for index in selected]
    visits = [duration.minimum for duration in durations]
    capacity = [duration.target - duration.minimum for duration in durations]
    total_capacity = sum(capacity)
    if total_capacity:
        extra = max(0, min(allowance - sum(visits), total_capacity))
        visits = [visit + extra * room // total_capacity for visit, room in zip(visits, capacity, strict=True)]
    return visits


@dataclass(frozen=True, slots=True)
class ScheduledRoute:
    order: tuple[int, ...]
    text: str
    stops: list[dict]
    finish: datetime
    legs: list[int]
    distances: list[float]
    leg_buffers: list[int]
    visits: list[int]
    wait_seconds: int

    @property
    def seconds(self) -> int:
        return sum(self.legs) + sum(self.visits) + self.buffer_seconds + self.wait_seconds

    @property
    def buffer_seconds(self) -> int:
        return sum(self.leg_buffers) + STOP_BUFFER_SECONDS * len(self.visits)

    @property
    def distance(self) -> float:
        return sum(self.distances)


def _build_schedule(start, origin, endpoint, mode, candidates, order, visits, legs, distances, hours):
    cursor = start
    lines = [f"Your itinerary for {start.strftime('%d %b %Y')}", f"{_format_time(start)} Start at {origin}"]
    stops = []
    wait_seconds = 0
    buffers = [leg_buffer_seconds(seconds) for seconds in legs]
    for position, (seconds, buffer) in enumerate(zip(legs, buffers, strict=True)):
        index = order[position] - 1 if position < len(order) else None
        candidate = candidates[index] if index is not None else None
        destination = candidate["name"] if candidate else endpoint
        departure = cursor
        travel_end = cursor + timedelta(seconds=seconds)
        arrival = travel_end + timedelta(seconds=buffer)
        lines.append(f"{_format_time(cursor)} to {_format_time(travel_end)} {_travel_label(mode)} to {destination}")
        lines.append(f"{_format_time(travel_end)} to {_format_time(arrival)} Extra time for delays ({_format_duration(buffer)})")
        cursor = arrival
        if candidate is None:
            lines.append(f"{_format_time(cursor)} Finish at {endpoint}")
            break
        earliest_start = arrival + timedelta(seconds=STOP_BUFFER_SECONDS)
        visit_start = next_visit_start(earliest_start, visits[position], hours[index])
        if visit_start is None:
            return None
        visit_end = visit_start + timedelta(seconds=visits[position])
        wait = int((visit_start - earliest_start).total_seconds())
        wait_seconds += wait
        basis = "your specified duration" if candidate["visit"].supplied else "estimated visit"
        lines.append(f"{_format_time(arrival)} to {_format_time(earliest_start)} Extra time for delays")
        if wait:
            lines.append(f"{_format_time(earliest_start)} to {_format_time(visit_start)} Wait for listed opening")
        lines.append(f"{_format_time(visit_start)} to {_format_time(visit_end)} {destination} ({basis})")
        stops.append({
            **{key: candidate[key] for key in ("id", "name", "recommendationType", "latitude", "longitude", "explanation")},
            "travelStart": departure.isoformat(),
            "travelEnd": travel_end.isoformat(),
            "arrivalTime": arrival.isoformat(),
            "visitStart": visit_start.isoformat(),
            "visitEnd": visit_end.isoformat(),
            "visitSeconds": visits[position],
            "visitMinutes": visits[position] / 60,
            "travelSeconds": seconds,
            "travelMinutes": seconds / 60,
            "travelDistanceMeters": distances[position],
            "legBufferSeconds": buffer,
            "stopBufferSeconds": STOP_BUFFER_SECONDS,
            "openingWaitSeconds": wait,
            "openingStatus": "unknown" if hours[index] is None else "fitsListedHours",
            "venueAccessibilityStatus": (candidate.get("venueAccessibility") or {}).get("status"),
            **({"venueAccessibility": candidate["venueAccessibility"]} if candidate.get("venueAccessibility") else {}),
            "visitDurationSource": "traveller" if candidate["visit"].supplied else "estimate",
        })
        cursor = visit_end
    if cursor.date() != start.date():
        return None
    return ScheduledRoute(order, "\n".join(lines), stops, cursor, legs, distances, buffers, visits, wait_seconds)


def _format_duration(value: int) -> str:
    minutes, seconds = divmod(value, 60)
    return f"{minutes} min {seconds} sec" if seconds else f"{minutes} min"


def _number_or_none(
    value: Any,
) -> float | None:
    if isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        return float(value)

    return None


def _parse_time(
    value: str,
) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError as error:
        raise ConversationItineraryBuilderError(
            f"Invalid itinerary time: {value}."
        ) from error


def _format_time(
    value: datetime,
) -> str:
    return value.strftime("%H:%M:%S" if value.second else "%H:%M")


def _travel_label(
    travel_mode: str,
) -> str:
    return {
        "driving": "Drive",
        "walking": "Walk",
        "cycling": "Cycle",
        "wheelchair": "Travel by wheelchair",
    }.get(
        travel_mode,
        "Travel",
    )
