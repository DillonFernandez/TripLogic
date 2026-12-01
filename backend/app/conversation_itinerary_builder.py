from __future__ import annotations

from collections import Counter
from datetime import datetime, time, timedelta
from itertools import permutations
from typing import Any
from fastapi import HTTPException

from app.conversation_models import (
    FixedTravelPlaceRole,
    TravelContext,
)
from app.conversation_itinerary_timing import (
    STOP_BUFFER_SECONDS,
    leg_buffer_seconds,
    matrix_value,
    scheduled_travel_seconds,
    visit_duration,
)
from app.openrouteservice import get_route_matrix
from app.conversation_weather import forecast_coverage, load_confirmed_forecasts, visit_weather
from app.sri_lanka_boundary import is_supported_coordinate

MAXIMUM_ITINERARY_STOPS = 5
MAXIMUM_CANDIDATES = 8


class ConversationItineraryBuilderError(ValueError):
    """Raised when a trusted itinerary cannot be built."""


class ItineraryNotFeasible(ConversationItineraryBuilderError):
    """Keep valid recommendations visible when the route cannot be scheduled."""


class SelectedRouteOverrun(ItineraryNotFeasible):
    def __init__(self, required_seconds: int, available_seconds: int):
        self.required_seconds = required_seconds
        self.available_seconds = available_seconds
        super().__init__(
            f"The selected route needs at least {_format_duration(required_seconds)} including travel, "
            f"visits and buffers. The available time is {_format_duration(available_seconds)}. "
            "You can ask me to remove a selected stop or specify a longer time window."
        )


def itinerary_stop_limit_problem(context: TravelContext) -> str | None:
    if not context.requires_complete_itinerary:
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

    if context.daily_start_time is None or context.daily_end_time is None:
        raise ConversationItineraryBuilderError(
            "A daily start and finish time are required."
        )

    if not context.travel_modes:
        raise ConversationItineraryBuilderError("A travel mode is required.")

    base_name, base_latitude, base_longitude = _route_anchor(context)
    endpoint = _route_endpoint(context, (base_name, base_latitude, base_longitude))
    explicit_route = selected_results is not None
    candidates = (_explicit_candidates(context, selected_results) if explicit_route
                  else _extract_candidates(recommendation_groups))
    if not candidates:
        raise ConversationItineraryBuilderError("No attraction or restaurant candidates are available for the itinerary.")

    groups = {group.id: group for group in context.request_groups}
    for candidate in candidates:
        group = groups.get(candidate["requestGroupId"])
        preferences = [*context.preferences, *([group.query, *group.preferences] if group else [])]
        if candidate.get("notes"):
            preferences.append(candidate["notes"])
        candidate["visit"] = visit_duration(candidate["recommendationType"], preferences, candidate["categories"])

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

    durations = _reuse_route_durations(recommendation_groups, locations)
    if durations is None:
        try:
            matrix = await get_route_matrix(locations=locations, travel_mode=context.travel_modes[0])
        except HTTPException as error:
            raise ItineraryNotFeasible("Route durations are unavailable, so I could not verify a schedule.") from error
        durations = matrix.get("durationsSeconds")
        if not isinstance(durations, list):
            raise ItineraryNotFeasible("Route durations are unavailable, so I could not verify a schedule.")

    if explicit_route:
        selected = _order_all_stops(candidates, durations, endpoint_index, allowance)
    else:
        selected = _select_route(candidates, durations, allowance, endpoint_index)
    if not selected:
        if not any(matrix_value(durations, 0, i) is not None
                   and matrix_value(durations, i, endpoint_index) is not None
                   for i in range(1, len(candidates) + 1)):
            raise ItineraryNotFeasible("Route durations to the visits or final destination are unavailable.")
        raise ItineraryNotFeasible("No visit fits the time window after travel and required buffers.")

    legs = _route_legs(durations, selected, endpoint_index)
    if legs is None:
        raise ItineraryNotFeasible("Route durations are unavailable, so I could not verify a schedule.")
    leg_buffers = [leg_buffer_seconds(seconds) for seconds in legs]
    buffer_seconds = sum(leg_buffers) + STOP_BUFFER_SECONDS * len(selected)
    visits = _allocate_visit_time(candidates, selected, allowance - sum(legs) - buffer_seconds)
    travel_mode = context.travel_modes[0]
    forecasts = await load_confirmed_forecasts(context, [locations[index] for index in selected])
    schedule_args = (start, base_name, endpoint[0], travel_mode, candidates)
    text, stops, finish = _build_schedule(
        *schedule_args, selected, visits, legs, leg_buffers,
    )
    weather = _schedule_weather(stops, forecasts)
    score = _weather_score(weather)
    reordered = False
    if score and score > (0, 0) and len(selected) > 1:
        visit_by_index = dict(zip(selected, visits, strict=True))
        for order in permutations(selected):
            alternate_legs = _route_legs(durations, order, endpoint_index)
            if alternate_legs is None:
                continue
            alternate_buffers = [leg_buffer_seconds(seconds) for seconds in alternate_legs]
            alternate_visits = [visit_by_index[index] for index in order]
            total_buffers = sum(alternate_buffers) + STOP_BUFFER_SECONDS * len(order)
            if sum(alternate_legs) + sum(alternate_visits) + total_buffers > allowance:
                continue
            alternative = _build_schedule(*schedule_args, order, alternate_visits, alternate_legs, alternate_buffers)
            alternative_weather = _schedule_weather(alternative[1], forecasts)
            alternative_score = _weather_score(alternative_weather)
            if alternative_score is not None and alternative_score < score:
                score = alternative_score
                text, stops, finish = alternative
                weather = alternative_weather
                legs, visits, leg_buffers = alternate_legs, alternate_visits, alternate_buffers
                buffer_seconds = total_buffers
                reordered = True
    total = int((finish - start).total_seconds())
    if total > allowance:
        raise ConversationItineraryBuilderError("The itinerary exceeds the available time window.")
    text += (
        f"\nPlanned time: {_format_duration(total)} "
        f"({_format_duration(sum(legs))} travel, {_format_duration(sum(visits))} visits, "
        f"{_format_duration(buffer_seconds)} reserved buffers)."
        f"\nTime remaining before {_format_time(deadline)}: {_format_duration(allowance - total)}."
    )
    for stop, conditions in zip(stops, weather, strict=True):
        stop["visitWeather"] = conditions
    if reordered:
        text += "\nI reordered the same stops to reduce forecast risk during their scheduled visits."
    if forecasts:
        for stop in stops:
            conditions = stop["visitWeather"]
            if conditions["status"] != "unknown":
                text += f'\n{stop["name"]}: {conditions["status"]} weather risk in available hourly forecasts during the visit.'
            if not conditions["complete"]:
                text += f'\n{stop["name"]}: hourly forecast coverage for the visit is incomplete.'
    return text, {
        "date": context.trip_start_date.isoformat(),
        "startTime": context.daily_start_time,
        "endTime": context.daily_end_time,
        "travelMode": travel_mode,
        "base": {"name": base_name, "latitude": base_latitude, "longitude": base_longitude},
        "endpoint": {"name": endpoint[0], "latitude": endpoint[1], "longitude": endpoint[2]},
        "stops": stops,
        "arrivalTime": finish.isoformat(),
        "travelSeconds": sum(legs),
        "visitSeconds": sum(visits),
        "reservedBufferSeconds": buffer_seconds,
        "totalDurationSeconds": total,
        "unusedTimeSeconds": allowance - total,
        "freeBufferMinutes": (allowance - total) // 60,
        "finalLeg": {"travelSeconds": legs[-1], "bufferSeconds": leg_buffers[-1]},
        "weatherReordered": reordered,
        "stopForecastCoverage": [
            {"name": stop["name"], "latitude": point[0], "longitude": point[1],
             "days": forecast_coverage(context.trip_start_date, context.trip_end_date, forecasts[point])}
            for stop in stops if context.trip_end_date is not None
            and (point := (stop["latitude"], stop["longitude"])) in forecasts
        ],
    }


def _route_legs(durations: list, order: list[int] | tuple[int, ...], endpoint: int) -> list[int] | None:
    legs = []
    for source, destination in zip([0, *order], [*order, endpoint], strict=True):
        seconds = matrix_value(durations, source, destination)
        if seconds is None:
            return None
        legs.append(scheduled_travel_seconds(seconds))
    return legs


def _schedule_weather(stops: list[dict], forecasts: dict) -> list[dict]:
    return [visit_weather(forecasts.get((stop["latitude"], stop["longitude"]), {}),
                          datetime.fromisoformat(stop["visitStart"]), datetime.fromisoformat(stop["visitEnd"]))
            for stop in stops]


def _weather_score(weather: list[dict]) -> tuple[int, int] | None:
    if not all(visit["complete"] for visit in weather):
        return None
    return (sum(visit["status"] == "high" for visit in weather),
            sum(visit["status"] == "moderate" for visit in weather))


def _explicit_candidates(context: TravelContext, selected_results: dict) -> list[dict]:
    candidates = {}
    for group in context.request_groups:
        saved = selected_results.get(group.id, {})
        for identity in dict.fromkeys([*group.selected_place_ids, *saved]):
            place = saved.get(identity)
            if place is None or not is_supported_coordinate(place.get("latitude"), place.get("longitude")):
                raise ItineraryNotFeasible("A selected stop could not be verified against the saved results. Please select it again from the current cards.")
            candidates.setdefault(identity, {
                "id": identity, "name": place["name"], "latitude": place["latitude"],
                "longitude": place["longitude"], "recommendationType": group.kind.value,
                "requestGroupId": group.id, "explanation": None,
                "categories": [entry["name"] for entry in place.get("categories", [])
                               if isinstance(entry, dict) and isinstance(entry.get("name"), str)],
            })
    if set(context.selected_place_ids) - candidates.keys():
        raise ItineraryNotFeasible("Some selected stops could not be verified against the saved results. Please select them again from the current cards.")
    for place in context.fixed_places:
        if place.role is not FixedTravelPlaceRole.REQUIRED_STOP:
            continue
        location = place.location
        if (not place.confirmed or not location.is_route_ready
                or not is_supported_coordinate(location.latitude, location.longitude)):
            raise ItineraryNotFeasible(f"I need a verified location for the required stop {place.name} before routing.")
        if any(candidate["name"].casefold() == place.name.casefold() and _coordinates_match(
            candidate["latitude"], candidate["longitude"], location.latitude, location.longitude,
        ) for candidate in candidates.values()):
            continue
        candidates[f"fixed:{place.id}"] = {
            "id": place.id, "name": place.name, "latitude": location.latitude,
            "longitude": location.longitude, "recommendationType": "attraction",
            "requestGroupId": None, "explanation": None, "categories": [], "notes": place.notes,
        }
    if len(candidates) > MAXIMUM_ITINERARY_STOPS:
        raise ItineraryNotFeasible(
            f"All choices are saved. A single-day itinerary supports at most {MAXIMUM_ITINERARY_STOPS} stops, "
            "including required destinations. Which selected stops would you like to remove?"
        )
    if not candidates:
        raise ItineraryNotFeasible("No selected or required stops remain for this route.")
    return list(candidates.values())


def _order_all_stops(candidates: list[dict], durations: list, endpoint: int, allowance: int) -> list[int]:
    best = None
    for order in permutations(range(1, len(candidates) + 1)):
        legs = [matrix_value(durations, source, destination)
                for source, destination in zip((0, *order), (*order, endpoint), strict=True)]
        if any(leg is None for leg in legs):
            continue
        scheduled = [scheduled_travel_seconds(leg) for leg in legs]
        candidate = (sum(leg + leg_buffer_seconds(leg) for leg in scheduled), order)
        if best is None or candidate < best:
            best = candidate
    if best is None:
        raise ItineraryNotFeasible("Route durations are unavailable for a complete route through every selected and required stop.")
    travel_and_buffers, order = best
    required = travel_and_buffers + sum(stop["visit"].minimum + STOP_BUFFER_SECONDS for stop in candidates)
    if required > allowance:
        raise SelectedRouteOverrun(required, allowance)
    return list(order)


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


def _reuse_route_durations(
    recommendation_groups: list[dict[str, Any]], coordinates: list[tuple[float, float]],
) -> list[Any] | None:
    for group in recommendation_groups:
        matrix = group.get("result", {}).get("_internalRouteMatrix")
        if not isinstance(matrix, dict):
            continue
        locations = matrix.get("locations")
        durations = matrix.get("durationsSeconds")
        if not isinstance(locations, list) or not isinstance(durations, list):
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
            return [[matrix_value(durations, i, j) for j in indexes] for i in indexes]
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


def _select_route(
    candidates: list[dict[str, Any]], durations: list[Any], allowance: int, endpoint: int,
) -> list[int]:
    remaining = set(range(1, len(candidates) + 1))
    selected = []
    current = elapsed = 0
    while remaining and len(selected) < MAXIMUM_ITINERARY_STOPS:
        feasible = []
        for index in remaining:
            inbound = matrix_value(durations, current, index)
            final = matrix_value(durations, index, endpoint)
            if inbound is None or final is None:
                continue
            next_elapsed = (elapsed + scheduled_travel_seconds(inbound) + leg_buffer_seconds(inbound)
                            + STOP_BUFFER_SECONDS + candidates[index - 1]["visit"].minimum)
            if next_elapsed + scheduled_travel_seconds(final) + leg_buffer_seconds(final) <= allowance:
                feasible.append((inbound, index, next_elapsed))
        if not feasible:
            break
        _, current, elapsed = min(feasible)
        selected.append(current)
        remaining.remove(current)
    return selected


def _allocate_visit_time(
    candidates: list[dict[str, Any]], selected: list[int], allowance: int,
) -> list[int]:
    durations = [candidates[index - 1]["visit"] for index in selected]
    visits = [duration.minimum for duration in durations]
    capacity = [duration.target - duration.minimum for duration in durations]
    total_capacity = sum(capacity)
    if total_capacity:
        extra = min(allowance - sum(visits), total_capacity)
        visits = [visit + extra * room // total_capacity for visit, room in zip(visits, capacity, strict=True)]
    return visits


def _build_schedule(start, origin, endpoint, mode, candidates, selected, visits, legs, leg_buffers):
    cursor = start
    lines = [f"Your itinerary for {start.strftime('%d %b %Y')}", f"{_format_time(start)} Start at {origin}"]
    stops = []
    for position, (seconds, buffer) in enumerate(zip(legs, leg_buffers, strict=True)):
        candidate = candidates[selected[position] - 1] if position < len(selected) else None
        destination = candidate["name"] if candidate else endpoint
        departure = cursor
        travel_end = cursor + timedelta(seconds=seconds)
        arrival = travel_end + timedelta(seconds=buffer)
        lines.append(f"{_format_time(cursor)} to {_format_time(travel_end)} {_travel_label(mode)} to {destination}")
        lines.append(f"{_format_time(travel_end)} to {_format_time(arrival)} Travel buffer ({_format_duration(buffer)})")
        cursor = arrival
        if candidate is None:
            lines.append(f"{_format_time(cursor)} Finish at {endpoint}")
            break
        visit_start = arrival + timedelta(seconds=STOP_BUFFER_SECONDS)
        visit_end = visit_start + timedelta(seconds=visits[position])
        basis = "your specified duration" if candidate["visit"].supplied else "estimated visit"
        lines.append(f"{_format_time(arrival)} to {_format_time(visit_start)} Stop buffer")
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
            "legBufferSeconds": buffer,
            "stopBufferSeconds": STOP_BUFFER_SECONDS,
            "visitDurationSource": "traveller" if candidate["visit"].supplied else "estimate",
        })
        cursor = visit_end
    return "\n".join(lines), stops, cursor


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
    }.get(
        travel_mode,
        "Travel",
    )
