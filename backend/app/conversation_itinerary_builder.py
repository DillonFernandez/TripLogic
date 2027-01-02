"""Builds a timed single-day itinerary from verified places and routes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from itertools import combinations, permutations
from typing import Any
from fastapi import HTTPException

from app.conversation_models import (
    FixedTravelPlaceRole,
    TravelContext,
)
from app.conversation_destinations import ORDERED_STOPS
from app.conversation_trip_window import sri_lanka_now
from app.conversation_itinerary_access import access_barrier, access_notices, access_order_penalty, fixed_place_access
from app.conversation_itinerary_timing import (
    MEALS,
    REST_AFTER_SECONDS,
    REST_SECONDS,
    STOP_BUFFER_SECONDS,
    leg_buffer_seconds,
    matrix_value,
    meal_options,
    missing_meals,
    scheduled_travel_seconds,
    shortened_notice,
    visit_duration,
    visit_seconds,
)
from app.journeys import Journeys, load_journeys
from app.openrouteservice import WHEELCHAIR_ROUTE_NOTICE
from app.transport import (
    LONG_WALK_METRES, MODE_QUESTION, ROUTE_BASIS, ROUTE_NOTICES, SPOKEN_MODES, TRAVEL_STEPS, route_mode, short_walks,
    walking_limit_text,
)
from app.venue_accessibility import assess_venue_accessibility
from app.conversation_weather import (
    forecast_coverage, forecast_observation_text, load_confirmed_forecasts, load_weather_early, visit_weather,
)
from app.sri_lanka_boundary import is_supported_coordinate
from app.trip_constraints import constraint_access_needs, evaluate_constraints, matching_constraints

MAXIMUM_ITINERARY_STOPS = 5
class ConversationItineraryBuilderError(ValueError):
    """Raised when a trusted itinerary cannot be built."""


class ItineraryNotFeasible(ConversationItineraryBuilderError):
    """Keep valid recommendations visible when the route cannot be scheduled."""


class SelectedRouteOverrun(ItineraryNotFeasible):
    # Explains how much time is missing and which places could be removed to fit the plan.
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
            f"visits and extra time for delays. Available time is {_format_duration(available_seconds)}. "
            f"You need {_format_duration(self.additional_seconds)} more."
        )
        if suggestions:
            lines = [
                f"Remove {' and '.join(option['stopNames'])} to save {_format_duration(option['secondsSaved'])}. "
                f"The best remaining order needs {_format_duration(option['requiredSeconds'])}, including "
                f"{_format_duration(option['travelSeconds'])} travel, "
                f"{_format_duration(option['visitSeconds'])} visits and "
                f"{_format_duration(option['bufferSeconds'])} extra time for delays."
                for option in suggestions
            ]
            summary += "\n\nRemoval options\n" + "\n".join(lines)
        else:
            summary += "\n\nNo removal option fits the time window while keeping the required stops and at least one selected place."
        super().__init__(
            summary + "\n\nYour selections are unchanged. Choose a removal, give a longer time window, "
            'or type "I accept the overrun" to keep this route and arrive after the agreed finish time.'
        )

    # Returns the figures that are saved with the message.
    def details(self) -> dict:
        return {
            "requiredSeconds": self.required_seconds,
            "availableSeconds": self.available_seconds,
            "additionalSeconds": self.additional_seconds,
            "removalSuggestions": self.suggestions,
        }


# Builds the itinerary for one day, or passes longer trips to the multi-day planner. Among the
# possible orders, meals at mealtimes come first, then full visits with little travel and waiting. A
# route that takes too long is reported with ways to shorten it. The orders are compared in a thread,
# so other travellers do not wait.
async def build_conversation_itinerary(
    *,
    context: TravelContext,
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

        return await build_multi_day_itinerary(context, selected_results)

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
    travel_mode = route_mode(context.travel_modes[0], context.accessibility_needs)
    load_weather_early(context, locations[1:len(candidates) + 1])
    try:
        journeys = await load_journeys(locations, travel_mode, short_walks(context))
    except HTTPException as error:
        label = "Wheelchair route" if travel_mode == "wheelchair" else "Route"
        raise ItineraryNotFeasible(f"{label} durations and distances are unavailable, so I could not verify a schedule.") from error
    if not all(isinstance(value, list) for value in (journeys.durations, journeys.distances)):
        raise ItineraryNotFeasible("Route durations or distances are unavailable, so I could not verify a schedule.")
    wet = await wet_places(context, journeys, locations, [(start, deadline)])
    *metrics, walks = journeys.metrics(wet[start.date()])
    custom_notes = _verify_itinerary_constraints(context, [*candidates, *fixed_bases], metrics, locations, locations[0])
    if walking_limit_text(context) and context.travel_modes[0] == "walking":
        names = [base_name, *(candidate["name"] for candidate in candidates), *([endpoint[0]] if endpoint_index else [])]
        *metrics, walks = within_walking_limit(context, journeys, names).metrics()

    schedule_args = (start, base_name, endpoint[0], (travel_mode, walks, endpoint_index), candidates)
    positions = tuple(range(1, len(candidates) + 1))
    options = await asyncio.to_thread(_route_options, schedule_args, positions, metrics, endpoint_index, allowance)
    requested = [option for option in options if keeps_requested_order(option[0].order, candidates)]
    order_changed = bool(options) and not any(option[0].seconds <= allowance for option in requested) and any(
        option[0].seconds <= allowance for option in options)
    if requested and not order_changed:
        options = requested
    if not options:
        if not any(_route_legs(metrics[0], order, endpoint_index) is not None
                   and _route_legs(metrics[1], order, endpoint_index, rounded=False) is not None
                   for order in permutations(positions)):
            if travel_mode == "walking" and walking_limit_text(context):
                raise ItineraryNotFeasible(f"No order of your stops keeps every walk short enough. {over_walking_limit(context)}")
            raise ItineraryNotFeasible("Route durations or distances are unavailable for a complete route through every selected and required stop.")
        raise ItineraryNotFeasible("I could not place every selected and required visit within the same Sri Lankan day. Your choices are unchanged.")
    shortest, route = options[0]
    overrun = shortest.seconds > allowance
    if not overrun:
        options = sorted((option for option in options if option[0].seconds <= allowance),
                         key=lambda option: (option[1].missed_meals, _route_cost(option[1], candidates),
                                             option[1].distance, option[1].order))
        _, route = options[0]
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
        for _, alternate in options[1:]:
            if alternate.missed_meals > options[0][1].missed_meals:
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
        + (f", {_format_duration(route.rest_seconds)} rest" if route.rest_seconds else "")
        + (f", {_format_duration(route.wait_seconds)} free time" if route.wait_seconds else "")
        + ")."
    )
    leg_modes = _leg_modes((travel_mode, walks, endpoint_index), route.order)
    if not overrun:
        estimated = not ROUTE_BASIS.keys().isdisjoint(leg_modes)
        text += (f"\n{'Estimated time' if estimated else 'Time'} remaining before {_format_time(deadline)}: "
                 f"{_format_duration(allowance - total)}.")
        if estimated:
            text += f"\nI can't confirm that you'll be back by {_format_time(deadline)}, because the travel times are estimates."
    text += f"\nRoute distance: {route.distance / 1000:.1f} km."
    for stop, seconds in zip(route.order, visits, strict=True):
        if notice := shortened_notice(candidates[stop - 1]["name"], seconds, candidates[stop - 1]["visit"]):
            text += f"\n{notice}"
    if skipped := missing_meals(start, finish, {stop.get("meal") for stop in stops}):
        text += f"\nNo {' or '.join(skipped)} stop is planned. Choose a restaurant if you'd like one added."
    leg_names = [base_name, *(stop["name"] for stop in stops), endpoint[0]]
    # Only bad weather keeps the bus on a leg that is walkable.
    weather_kept_bus = any(pair in journeys.walks and pair not in walks
                           for pair in zip((0, *route.order), (*route.order, endpoint_index), strict=True))
    for notice in travel_notices(context, [(leg_modes, leg_names, route.distances)], weather_kept_bus):
        text += f"\n{notice}"
    for notice in access_notices([*stops, *base_access]):
        text += f"\n{notice}"
    if order_changed:
        text += f"\n{ORDER_CHANGED}"
    if access_reordered:
        text += "\nI scheduled stops with stronger venue accessibility evidence earlier."
    if custom_notes:
        text += "\n" + "\n".join(custom_notes)
    if travel_mode == "wheelchair":
        text += f"\n{WHEELCHAIR_ROUTE_NOTICE}"
    for stop, conditions in zip(stops, weather, strict=True):
        stop["visitWeather"] = conditions
    if reordered:
        text += "\nI changed the order of your stops so the visits have better weather."
    if forecasts:
        for stop in stops:
            conditions = stop["visitWeather"]
            if summary := forecast_observation_text(conditions):
                text += f'\n{stop["name"]}: {summary}.'
            if conditions["status"] in {"high", "moderate"}:
                likely = "is likely to" if conditions["status"] == "high" else "may"
                text += f'\nThe weather {likely} affect your visit to {stop["name"]}.'
            if not conditions["complete"]:
                text += f'\n{stop["name"]}: hourly forecast coverage for the visit is incomplete.'
    itinerary = {
        "date": context.trip_start_date.isoformat(),
        "startTime": context.daily_start_time,
        "endTime": context.daily_end_time,
        "travelMode": context.travel_modes[0],
        **({"wheelchairRoute": True} if travel_mode == "wheelchair" else {}),
        **({"legModes": leg_modes} if walks else {}),
        "base": {"name": base_name, "latitude": base_latitude, "longitude": base_longitude},
        "endpoint": {"name": endpoint[0], "latitude": endpoint[1], "longitude": endpoint[2]},
        "stops": stops,
        "arrivalTime": finish.isoformat(),
        "travelSeconds": sum(legs),
        "routeDistanceMeters": round(route.distance, 3),
        "timezone": "Asia/Colombo",
        "visitSeconds": sum(visits),
        "reservedBufferSeconds": buffer_seconds,
        "restSeconds": route.rest_seconds,
        "mealWaitSeconds": route.wait_seconds,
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
        suggestions = await asyncio.to_thread(
            _removal_suggestions, schedule_args, shortest, positions, metrics, endpoint_index, allowance,
        )
        raise SelectedRouteOverrun(total, allowance, suggestions, text, itinerary)
    return text, itinerary


# Finds the places where bad weather is likely on each day, so the traveller is not sent there on foot. The
# forecast is only needed when a walk could replace a bus.
async def wet_places(context, journeys: Journeys, points, days) -> dict:
    wet = {start.date(): frozenset() for start, _ in days}
    if journeys.walks:
        used = sorted({index for pair in journeys.walks for index in pair})
        forecasts = await load_confirmed_forecasts(context, [points[index] for index in used])
        for start, finish in days:
            wet[start.date()] = frozenset(
                index for index in used if visit_weather(forecasts.get(points[index], {}), start, finish)["status"] == "high")
    return wet


# Leaves out the walks of a walking trip that are longer than the traveller wants, so no plan uses them. A place
# that no allowed walk reaches is named at once.
def within_walking_limit(context, journeys: Journeys, names) -> Journeys:
    limit = walking_limit_text(context)
    if context.travel_modes[0] != "walking" or limit is None:
        return journeys
    metres, minutes = context.walking_limit_metres, context.walking_limit_minutes
    size = range(len(names))
    seconds, distances = ([[matrix_value(matrix, i, j) for j in size] for i in size] for matrix in (journeys.durations, journeys.distances))
    for i in size:
        for j in size:
            if seconds[i][j] is None or distances[i][j] is None or (
                    distances[i][j] > metres if metres is not None else seconds[i][j] > minutes * 60):
                seconds[i][j] = distances[i][j] = None
    for index, name in enumerate(names[1:], 1):
        if all(seconds[other][index] is None for other in size if other != index):
            raise ItineraryNotFeasible(f"{name} can't be reached within your walking limit. {over_walking_limit(context)}")
    return replace(journeys, durations=seconds, distances=distances)


# Explains that the walking limit rules out a plan and what the traveller can do.
def over_walking_limit(context) -> str:
    limit = walking_limit_text(context)
    return (f"I kept to your limit ({limit[0].lower()}{limit[1:]}) and your choices are saved. You could change the limit, "
            f"remove a stop or travel another way. {MODE_QUESTION}")


# Explains what the travel times rest on, where walking replaces a bus and which walks are long.
def travel_notices(context, routes, weather_kept_bus: bool) -> list[str]:
    mode = context.travel_modes[0]
    notices = [ROUTE_NOTICES[mode]] if mode in ROUTE_NOTICES else []
    legs = [(leg_mode, source, target, metres) for modes, names, distances in routes
            for leg_mode, source, target, metres in zip(modes, names[:-1], names[1:], distances, strict=True) if metres > 0]
    if mode == "bus":
        walked = sum(leg_mode == "walking" for leg_mode, *_ in legs)
        if walked and context.travel_mode_required:
            notices.append("Some of the stops are next to each other, so you don't need a bus between them.")
        elif walked and walked == len(legs):
            notices[:] = ["All the stops are close together, so you can walk and need no bus. Ask for \"bus only\" if you'd rather not walk."]
        elif walked:
            notices.append("I suggest walking between the stops that are close together, because it's quicker than waiting for a bus. "
                           "Ask for \"bus only\" if you'd rather not walk.")
        if weather_kept_bus:
            notices.append("I kept the bus for some short distances, because bad weather is likely there.")
        if context.accessibility_needs:
            notices.append("I can't confirm that the buses or their stops suit your accessibility needs, so ask the operator first.")
    if mode == "walking" and not context.travel_mode_required:
        travelling = SPOKEN_MODES[route_mode(mode, context.accessibility_needs)]
        notices += [f"{source} to {target} is {metres / 1000:.1f} km {travelling}. Tell me if you'd rather go by bus or vehicle."
                    for _, source, target, metres in legs if metres >= LONG_WALK_METRES]
    return notices


ORDER_CHANGED = "The stops on the way did not fit in the order you gave, so I changed their order."


# Tells whether an order of stops visits the places on the way in the order the traveller gave.
def keeps_requested_order(order: tuple[int, ...], candidates: list[dict]) -> bool:
    given = [rank for index in order if (rank := candidates[index - 1].get("ordered")) is not None]
    return given == sorted(given)


# Reads the travel times or distances for one order of stops. Returns None when any leg
# has no route.
def _route_legs(matrix: list, order: tuple[int, ...], endpoint: int, *, rounded: bool = True) -> list | None:
    legs = []
    for source, destination in zip((0, *order), (*order, endpoint), strict=True):
        value = matrix_value(matrix, source, destination)
        if value is None:
            return None
        legs.append(scheduled_travel_seconds(value) if rounded else value)
    return legs


# Plans every order of the stops with the shortest visits, starting with the fastest.
def _shortest_routes(schedule_args, positions, metrics, endpoint):
    durations, distances = metrics
    candidates = schedule_args[-1]
    routes = []
    for order in permutations(positions):
        legs = _route_legs(durations, order, endpoint)
        metres = _route_legs(distances, order, endpoint, rounded=False)
        if legs is None or metres is None:
            continue
        minimum_visits = [candidates[index - 1]["visit"].minimum for index in order]
        minimum = _build_schedule(*schedule_args, order, minimum_visits, legs, metres)
        if minimum is not None:
            routes.append(minimum)
    return sorted(routes, key=lambda route: (route.seconds, route.distance, route.order))


# Pairs the shortest plan of every order with a more comfortable one, starting with the fastest.
def _route_options(schedule_args, positions, metrics, endpoint, allowance):
    return [(minimum, _comfortable_schedule(schedule_args, minimum, allowance) or minimum)
            for minimum in _shortest_routes(schedule_args, positions, metrics, endpoint)]


# Finds the fullest version of a plan that fits. It gives up a rest first, then visit time and at
# last the mealtimes. Rests and mealtimes only add time, so visits that are already too long
# are skipped.
def _comfortable_schedule(schedule_args, minimum, allowance):
    """The fullest version that fits, giving up a rest first, then visit time, then mealtimes."""
    candidates = schedule_args[-1]
    for meals in (True, False):
        for share in (1, 0.75, 0.5, 0.25, 0):
            visits = [visit_seconds(candidates[index - 1]["visit"], share) for index in minimum.order]
            if minimum.seconds + sum(visits) - sum(minimum.visits) > allowance:
                continue
            for rest in (True, False):
                route = _build_schedule(*schedule_args, minimum.order, visits, minimum.legs, minimum.distances,
                                        meals=meals, rest=rest)
                if route is not None and route.seconds <= allowance and not (meals and route.missed_meals):
                    return route
    return None


# Compares orders by travel, buffers, waiting and visit time that had to be cut.
def _route_cost(route, candidates) -> int:
    shortage = sum(candidates[index - 1]["visit"].target - seconds
                   for index, seconds in zip(route.order, route.visits, strict=True))
    return sum(route.legs) + route.buffer_seconds + route.wait_seconds + shortage


# Finds the fewest places to remove so that the route fits, and offers up to three choices. At least
# one chosen place always stays.
def _removal_suggestions(schedule_args, original, positions, metrics, endpoint, allowance):
    candidates = schedule_args[-1]
    removable = tuple(i for i in positions if not candidates[i - 1].get("required"))
    for count in range(1, len(removable) + 1):
        suggestions = []
        for dropped in combinations(removable, count):
            retained = tuple(i for i in positions if i not in dropped)
            if not any(candidates[i - 1]["requestGroupId"] is not None for i in retained):
                continue
            routes = _shortest_routes(schedule_args, retained, metrics, endpoint)
            if not routes or routes[0].seconds > allowance:
                continue
            revised = routes[0]
            removed = [candidates[i - 1] for i in dropped]
            suggestions.append({
                "stopIds": [stop["id"] for stop in removed],
                "stopNames": [stop["name"] for stop in removed],
                "secondsSaved": original.seconds - revised.seconds,
                "requiredSeconds": revised.seconds,
                "travelSeconds": sum(revised.legs),
                "visitSeconds": sum(revised.visits),
                "bufferSeconds": revised.buffer_seconds,
            })
        if suggestions:
            return sorted(suggestions, key=lambda option: (-option["secondsSaved"], option["stopIds"]))[:3]
    return []


# Matches each visit with the forecast for its own hours.
def _schedule_weather(stops: list[dict], forecasts: dict) -> list[dict]:
    return [visit_weather(forecasts.get((stop["latitude"], stop["longitude"]), {}),
                          datetime.fromisoformat(stop["visitStart"]), datetime.fromisoformat(stop["visitEnd"]))
            for stop in stops]


# Counts visits with a high or moderate weather risk. Returns None when a forecast is incomplete,
# because the orders could not be compared fairly.
def _weather_score(weather: list[dict]) -> tuple[int, int] | None:
    if not all(visit["complete"] for visit in weather):
        return None
    return (sum(visit["status"] == "high" for visit in weather),
            sum(visit["status"] == "moderate" for visit in weather))


# Adds the visit length and suitable meals to each stop and refuses a stop with a
# known access barrier.
def _prepare_visits(context: TravelContext, candidates: list[dict]) -> None:
    groups = {group.id: group for group in context.request_groups}
    for candidate in candidates:
        group = groups.get(candidate["requestGroupId"])
        preferences = [*context.preferences, *([group.query, *group.preferences] if group else [])]
        if candidate.get("notes"):
            preferences.append(candidate["notes"])
        candidate["visit"] = visit_duration(candidate["recommendationType"], preferences, candidate["categories"])
        if candidate["recommendationType"] == "restaurant":
            candidate["mealOptions"] = meal_options(
                [*preferences, *(group.meal_intents if group else [])], candidate["categories"])
        if problem := access_barrier(candidate["name"], candidate.get("venueAccessibility")):
            raise ItineraryNotFeasible(problem)


# Checks the special requirements against every stop. A required one that fails or cannot be checked
# stops the plan, and other results become notes.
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
                                          venue_categories=tuple(candidate.get("categories", [])),
                                          basis=ROUTE_BASIS.get(context.travel_modes[0], "")):
            if check.requirement.strength == "required" and check.status != "met":
                problem = ("does not meet" if check.status == "conflict" else "cannot be verified against")
                raise ItineraryNotFeasible(
                    f"{candidate['name']} {problem} the required constraint “{check.requirement.wording}”. "
                    f"{check.evidence} Your choices are saved. Which constraint or stop would you like to change?"
                )
            notes.append(f"{candidate['name']} · {check.explanation()}")
    return notes


# Prepares the fixed hotels for the same check of special requirements.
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


# Checks the access information of the fixed hotels. A known barrier stops the plan.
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


# Collects the stops from the traveller's choices and the required places. Every choice must match a
# saved result, so an unknown place can never enter the plan.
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
                place, group.kind.value, tuple(context.accessibility_needs),
                today=sri_lanka_now().date(),
            )
            declared = constraint_access_needs(matching_constraints(
                context.custom_constraints, group.kind.value, (group.query, *group.preferences),
            ))
            constraint_access = (assess_venue_accessibility(place, group.kind.value, declared, today=sri_lanka_now().date())
                                 if declared else None)
            candidates.setdefault(identity, {
                "id": identity, "name": place["name"], "latitude": place["latitude"],
                "longitude": place["longitude"], "recommendationType": group.kind.value,
                "requestGroupId": group.id, "explanation": None,
                "categories": [entry["name"] for entry in place.get("categories", [])
                               if isinstance(entry, dict) and isinstance(entry.get("name"), str)],
                "venueAccessibility": access.payload() if access is not None else None,
                "constraintAccess": constraint_access.payload() if constraint_access is not None else None,
            })
    if set(context.selected_place_ids) != candidates.keys():
        raise ItineraryNotFeasible("Some selected stops could not be verified against the saved results. Please select them again from the current cards.")
    if not candidates:
        raise ItineraryNotFeasible("Select at least one displayed place before building the final itinerary.")
    ordered = {place.id: number for number, place in enumerate(context.fixed_places)
               if place.role is FixedTravelPlaceRole.REQUIRED_STOP and place.notes in ORDERED_STOPS}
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
            matching["ordered"] = ordered.get(place.id)
            matching["required"] = True
            continue
        candidates[f"fixed:{place.id}"] = {
            "id": place.id, "name": place.name, "latitude": location.latitude,
            "longitude": location.longitude, "recommendationType": "attraction",
            "requestGroupId": None, "explanation": None, "categories": location.provider_venue_categories,
            "notes": place.notes, "required": True, "ordered": ordered.get(place.id),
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


# Chooses where the trip ends, which is the booked hotel or the starting point when nothing
# else was given.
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


# Chooses where the trip starts, using the booked hotel or another daily base when no starting
# point was given.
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


# Compares coordinates with a tiny tolerance, because decimal numbers are rarely exactly equal.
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
    rest_seconds: int = 0
    wait_seconds: int = 0
    missed_meals: int = 0

    # Adds up the whole day with travel, visits, buffers, rests and waiting.
    @property
    def seconds(self) -> int:
        return sum(self.legs) + sum(self.visits) + self.buffer_seconds + self.rest_seconds + self.wait_seconds

    # Adds up the extra time for delays on the way and at each stop.
    @property
    def buffer_seconds(self) -> int:
        return sum(self.leg_buffers) + STOP_BUFFER_SECONDS * len(self.visits)

    # Adds up the distance of all legs.
    @property
    def distance(self) -> float:
        return sum(self.distances)


# Finds the first mealtime this restaurant visit can start in, and which meal it is.
def _meal_slot(candidate, used, arrival, seconds):
    """The first mealtime this restaurant visit can start in, and which meal it is."""
    slots = []
    for label, (earliest, latest) in MEALS.items():
        if label in used or label not in candidate["mealOptions"]:
            continue
        begin = max(arrival, datetime.combine(arrival.date(), earliest))
        if begin + timedelta(seconds=seconds) <= datetime.combine(arrival.date(), latest):
            slots.append((begin, label))
    return min(slots) if slots else None


# Returns how each leg of a route is travelled, which is on foot for the walked ones.
def _leg_modes(travel: tuple, order: tuple[int, ...]) -> list[str]:
    mode, walks, endpoint = travel
    return ["walking" if pair in walks else mode for pair in zip((0, *order), (*order, endpoint), strict=True)]


# Writes the timeline for one order of stops with rests and meals. If a restaurant comes first, the
# traveller leaves later instead of waiting there. A plan that runs past midnight is refused.
def _build_schedule(
    start, origin, endpoint, travel, candidates, order, visits, legs, distances, *, meals=False, rest=False,
):
    cursor = start
    worked = resting = waiting = missed = 0
    used_meals = set()
    lines = [f"Your itinerary for {start.strftime('%d %b %Y')}", f"{_format_time(start)} Start at {origin}"]
    stops = []
    buffers = [leg_buffer_seconds(seconds) for seconds in legs]
    modes = _leg_modes(travel, order)
    for position, (seconds, buffer) in enumerate(zip(legs, buffers, strict=True)):
        index = order[position] - 1 if position < len(order) else None
        candidate = candidates[index] if index is not None else None
        destination = candidate["name"] if candidate else endpoint
        if rest and worked and worked + seconds + buffer + (visits[position] if candidate else 0) > REST_AFTER_SECONDS:
            rested = cursor + timedelta(seconds=REST_SECONDS)
            lines.append(f"{_format_time(cursor)} to {_format_time(rested)} Rest")
            cursor, worked, resting = rested, 0, resting + REST_SECONDS
        if meals and position == 0 and candidate and candidate["recommendationType"] == "restaurant":
            ready = cursor + timedelta(seconds=seconds + buffer + STOP_BUFFER_SECONDS)
            slot = _meal_slot(candidate, used_meals, ready, visits[position])
            if slot is not None and slot[0] > ready:
                leave = cursor + (slot[0] - ready)
                lines.append(f"{_format_time(cursor)} to {_format_time(leave)} Free time before {slot[1]}")
                waiting += int((leave - cursor).total_seconds())
                cursor = leave
        departure = cursor
        travel_end = cursor + timedelta(seconds=seconds)
        arrival = travel_end + timedelta(seconds=buffer)
        lines.append(f"{_format_time(cursor)} to {_format_time(travel_end)} {TRAVEL_STEPS[modes[position]]} to {destination}")
        slack = buffer + (STOP_BUFFER_SECONDS if candidate else 0)
        lines.append(f"{_format_time(travel_end)} to {_format_time(travel_end + timedelta(seconds=slack))} "
                     f"Extra time for delays ({_format_duration(slack)})")
        cursor = arrival
        if candidate is None:
            lines.append(f"{_format_time(cursor)} Finish at {endpoint}")
            break
        settled = visit_start = arrival + timedelta(seconds=STOP_BUFFER_SECONDS)
        meal = None
        if candidate["recommendationType"] == "restaurant":
            slot = _meal_slot(candidate, used_meals, settled, visits[position])
            if slot is None or not meals and slot[0] != settled:
                missed += 1
            else:
                visit_start, meal = slot
                used_meals.add(meal)
        if visit_start != settled:
            lines.append(f"{_format_time(settled)} to {_format_time(visit_start)} Free time before {meal}")
            waiting += int((visit_start - settled).total_seconds())
        visit_end = visit_start + timedelta(seconds=visits[position])
        worked = visits[position] + (worked + seconds + buffer if visit_start == settled else 0)
        basis = ("your specified duration" if candidate["visit"].supplied
                 else "estimated visit, shortened to fit" if visits[position] < candidate["visit"].target else "estimated visit")
        title = f"{meal.capitalize()} at {destination}" if meal else destination
        lines.append(f"{_format_time(visit_start)} to {_format_time(visit_end)} {title} ({basis})")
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
            "venueAccessibilityStatus": (candidate.get("venueAccessibility") or {}).get("status"),
            **({"venueAccessibility": candidate["venueAccessibility"]} if candidate.get("venueAccessibility") else {}),
            "visitDurationSource": "traveller" if candidate["visit"].supplied else "estimate",
            **({"meal": meal} if meal else {}),
        })
        cursor = visit_end
    if cursor.date() != start.date():
        return None
    return ScheduledRoute(order, "\n".join(lines), stops, cursor, legs, distances, buffers, visits,
                          resting, waiting, missed)


# Writes a duration in hours and minutes, or with seconds when they matter.
def _format_duration(value: int) -> str:
    if value >= 3600 and value % 60 == 0:
        hours, minutes = divmod(value // 60, 60)
        return f"{hours} hr {minutes} min" if minutes else f"{hours} hr"
    minutes, seconds = divmod(value, 60)
    return f"{minutes} min {seconds} sec" if seconds else f"{minutes} min"


# Reads a saved time and reports a clear error when it is damaged.
def _parse_time(
    value: str,
) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError as error:
        raise ConversationItineraryBuilderError(
            f"Invalid itinerary time: {value}."
        ) from error


# Writes a clock time and shows seconds only when there are any.
def _format_time(
    value: datetime,
) -> str:
    return value.strftime("%H:%M:%S" if value.second else "%H:%M")
