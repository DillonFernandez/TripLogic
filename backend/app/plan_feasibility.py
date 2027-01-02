"""Tells the traveller when a plan is unrealistic, why, and which plans would work instead."""

import asyncio
import logging
import math
import re
from dataclasses import dataclass
from datetime import time
from itertools import combinations

from fastapi import HTTPException

from app.conversation_destinations import _visited_locations
from app.conversation_itinerary_timing import matrix_value, overall_allowance_seconds, scheduled_travel_seconds
from app.conversation_models import (
    FixedTravelPlaceRole, TravelContext, TravelLocation, TravelLocationSource, TravelRequestKind,
)
from app.coordinates import distance_metres
from app.openrouteservice import get_route_matrix
from app.recommendation_models import MAXIMUM_RECOMMENDATION_DAYS
from app.sri_lanka_boundary import is_near_coast
from app.supported_destinations import alternatives_for, covering_destination, describe_alternative
from app.transport import ROUTE_BASIS, route_mode

_DAY_START, _DAY_END = time(9), time(18)
_SAME_STOP_METERS = 3000
_TOWN_VISIT_SECONDS = 90 * 60
_MOST_TRAVEL_SHARE = 0.6
_MOST_STOPS = 8
_ROUTE_TIMEOUT_SECONDS = 12
_FASTEST_KMH = {"driving": 70, "tuk-tuk": 50, "van": 70, "truck": 60, "bus": 50, "motorbike": 70, "walking": 5, "wheelchair": 5}
_MODE_WORDS = {
    "driving": "driving", "tuk-tuk": "travel by tuk-tuk", "van": "driving", "truck": "driving", "bus": "travel by bus",
    "motorbike": "travel by motorbike", "walking": "walking", "wheelchair": "wheelchair travel",
}
_SEA_REACH_METERS = 25_000
_SEA = {
    "beaches": r"beach(?:es)?|seaside", "surfing": r"(?:kite\s?)?surf\w*", "snorkelling": r"snorkel\w*|scuba\w*|coral reefs?",
    "whale watching": r"whales?", "dolphin watching": r"dolphins?",
}
_NEGATIVE = re.compile(r"\b(?:avoid\w*|do\s+not|don['’]?t|no|not|without)\b", re.I)


@dataclass(frozen=True, slots=True)
class _Stop:
    name: str
    location: TravelLocation

    # Returns the coordinates.
    @property
    def point(self) -> tuple[float, float]:
        return self.location.latitude, self.location.longitude


# Joins names the way they are written in a sentence.
def _joined(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# Writes a time in hours, rounded to a quarter of an hour, because it is an estimate.
def _hours(seconds: float) -> str:
    quarters = max(1, round(seconds / 900))
    hours, minutes = quarters // 4, quarters % 4 * 15
    parts = [f"{hours} hour{'s' if hours != 1 else ''}"] if hours else []
    return " ".join([*parts, *([f"{minutes} minutes"] if minutes else [])])


# Names a location by the destination it belongs to.
def _stop(location: TravelLocation) -> _Stop:
    place = covering_destination(location) if not (location.provider_place_id or "").startswith(("osm:", "ov:")) else None
    name = "your current location" if location.source is TravelLocationSource.CURRENT else (
        place.name if place is not None else location.display_name.split(",")[0].strip())
    return _Stop(name, location)


# Collects the start, the different towns to visit and the end. Places next to each other count once.
def _stops(context: TravelContext) -> tuple[_Stop | None, list[_Stop], _Stop | None]:
    start = context.starting_location
    first = _stop(start) if start is not None and start.is_route_ready else None
    ends = [place.location for place in context.fixed_places
            if place.role is FixedTravelPlaceRole.END_POINT and place.location is not None and place.location.is_route_ready]
    last = _stop(ends[0]) if ends else None
    visited: list[_Stop] = []
    for location in _visited_locations(context):
        if not location.is_route_ready:
            continue
        stop = _stop(location)
        if all(distance_metres(*stop.point, *other.point) > _SAME_STOP_METERS for other in visited):
            visited.append(stop)
    return first, visited, last


# Returns the hours for travel and visits on each day, using the same daily hours as the itinerary.
def _windows(context: TravelContext) -> list[int]:
    start, end = context.trip_start_date, context.trip_end_date
    count = (end - start).days + 1 if start is not None and end is not None else 1
    whole = overall_allowance_seconds(_DAY_START.isoformat(), _DAY_END.isoformat(), None)
    if count == 1:
        return [overall_allowance_seconds(
            context.daily_start_time, context.daily_end_time, context.available_time_description) or whole]
    first = context.daily_start_time or _DAY_START.isoformat()
    last = context.daily_end_time or _DAY_END.isoformat()
    if context.daily_start_time and context.daily_end_time and (daily := overall_allowance_seconds(first, last, None)):
        return [daily] * count
    return [overall_allowance_seconds(first, _DAY_END.isoformat(), None) or 0, *[whole] * (count - 2),
            overall_allowance_seconds(_DAY_START.isoformat(), last, None) or 0]


# Finds the shortest route from the start through all the towns to the end. Returns its total time and
# its longest single journey, or None when the towns cannot be connected.
def _best_route(times, start: int | None, towns: tuple[int, ...], end: int | None) -> tuple[float, float] | None:
    routes = {(frozenset((town,)), town): (0.0, 0.0) if start is None else (times[start][town],) * 2 for town in towns}
    for size in range(1, len(towns)):
        for (seen, at), (total, longest) in [item for item in routes.items() if len(item[0][0]) == size]:
            for town in towns:
                if town not in seen:
                    key, value = (seen | {town}, town), (total + times[at][town], max(longest, times[at][town]))
                    if key not in routes or value < routes[key]:
                        routes[key] = value
    whole = frozenset(towns)
    finished = [(total + (times[at][end] if end is not None else 0), max(longest, times[at][end] if end is not None else 0))
                for (seen, at), (total, longest) in routes.items() if seen == whole]
    best = min(finished, default=(math.inf, math.inf))
    return best if math.isfinite(best[0]) else None


# Tells whether the days leave enough time for the journeys and a short look at every town.
def _fits(route: tuple[float, float] | None, towns: int, windows: list[int]) -> bool:
    if route is None:
        return False
    total, longest = route
    available = sum(windows)
    return (total + towns * _TOWN_VISIT_SECONDS <= available and total <= _MOST_TRAVEL_SHARE * available
            and longest <= max(windows))


# Gets the travel times between all points. Pairs without a route become infinite.
async def _travel_times(points, mode: str) -> list[list[float]] | None:
    try:
        async with asyncio.timeout(_ROUTE_TIMEOUT_SECONDS):
            table = (await get_route_matrix(locations=points, travel_mode=mode)).get("durationsSeconds")
    except (HTTPException, TimeoutError):
        return None
    if not isinstance(table, list):
        return None
    values = [[matrix_value(table, a, b) for b in range(len(points))] for a in range(len(points))]
    times = [[math.inf if value is None else scheduled_travel_seconds(value) for value in row] for row in values]
    return times if any(math.isfinite(times[a][b]) for a in range(len(points)) for b in range(len(points)) if a != b) else None


# Finds the largest part of the plan that fits, with the least travel. Towns listed earlier win ties.
def _largest_part(times, start, towns, end, windows) -> tuple[tuple[int, ...], float] | None:
    for size in range(len(towns) - 1, 0, -1):
        fitting = [(route[0], part) for part in combinations(towns, size)
                   if _fits(route := _best_route(times, start, part, end), size, windows)]
        if fitting:
            total, part = min(fitting)
            return part, total
    return None


# Suggests covered destinations near the part of the plan that stays.
def _nearby(context: TravelContext, around: _Stop, visited: list[_Stop], windows: list[int], mode: str) -> list[str]:
    planned = frozenset(place.key for stop in (around, *visited) if (place := covering_destination(stop.location)) is not None)
    interests = " ".join(value for group in context.request_groups if group.kind is TravelRequestKind.ATTRACTION
                         for value in (group.query, *group.preferences) if not _NEGATIVE.search(value))
    reach = _FASTEST_KMH[mode] * 1000 * sum(windows) / 3600 / 5
    near = [(distance_metres(*around.point, place.latitude, place.longitude), place.name)
            for place in alternatives_for(around.location, interests, planned=planned)]
    return [f"{name} (about {round(metres / 1000)} km away)" for metres, name in sorted(near) if _SAME_STOP_METERS < metres <= reach]


# Explains a plan with more travel than its days allow and suggests plans that fit, or returns None.
# The map service is asked only when the plain distances already look demanding.
async def _travel_problem(context: TravelContext) -> str | None:
    mode = route_mode(context.travel_modes[0], context.accessibility_needs) if context.travel_modes else None
    first, visited, last = _stops(context)
    if mode not in _MODE_WORDS or not visited or len(visited) > _MOST_STOPS or len(visited) == 1 and first is None:
        return None
    windows = _windows(context)
    stops = [*([first] if first else []), *visited, *([last] if last else [])]
    start, end = 0 if first else None, len(stops) - 1 if last else None
    towns = tuple(range(1 if first else 0, len(stops) - (1 if last else 0)))
    points = [stop.point for stop in stops]
    speed = _FASTEST_KMH[mode] / 3.6
    fastest = [[distance_metres(*a, *b) / speed for b in points] for a in points]
    quickest = _best_route(fastest, start, towns, end)
    if _fits((quickest[0] * 2.5, quickest[1] * 2.5), len(towns), windows):
        return None
    times = await _travel_times(points, mode)
    if times is None:
        return None
    route = _best_route(times, start, towns, end)
    if _fits(route, len(towns), windows):
        return None

    days, names = len(windows), _joined(stop.name for stop in visited)
    span = f"{days} days" if days > 1 else "one day"
    origin = f" from {first.name}" if first and all(first.name != stop.name for stop in visited) else ""
    finish = f", and ending in {last.name}," if last and all(last.name != stop.name for stop in visited) else ""
    if route is None:
        return (f"This plan may not work. OpenRouteService found no {'road' if mode in ROUTE_BASIS else _MODE_WORDS[mode]} route that connects {names}{origin}. "
                "You could choose another way to travel or leave out the place that cannot be reached.")
    total, longest = route
    lines = [f"This plan looks unrealistic for {span}. Visiting {names}{origin}{finish} takes about {_hours(total)} of "
             f"{_MODE_WORDS[mode]} in the quickest order, and you have about {_hours(sum(windows))} in total."]
    spare = sum(windows) - total
    if spare < len(towns) * _TOWN_VISIT_SECONDS:
        lines.append("That leaves no time for the visits." if spare < 1800 else
                     f"That leaves only about {_hours(spare / len(towns))} for each place." if len(towns) > 1 else
                     f"That leaves only about {_hours(spare)} for the visit.")
    else:
        lines.append("Most of the trip would be spent travelling.")

    choices = []
    full = overall_allowance_seconds(_DAY_START.isoformat(), _DAY_END.isoformat(), None)
    for more in range(days + 1, MAXIMUM_RECOMMENDATION_DAYS + 1):
        if _fits(route, len(towns), [full] * more):
            choices.append(f"Take {more} days instead, travelling between 9:00 AM and 6:00 PM.")
            break
    part = _largest_part(times, start, towns, end, windows)
    if part is not None:
        kept = [stops[index] for index in part[0]]
        choices.append(f"Keep {span if days > 1 else 'the same day'} and visit only {_joined(stop.name for stop in kept)}, "
                       f"with about {_hours(part[1])} of {_MODE_WORDS[mode]}." if part[1] >= 450 else
                       f"Keep {span if days > 1 else 'the same day'} and visit only {_joined(stop.name for stop in kept)}.")
    if mode in {"bus", "walking", "wheelchair"} and not context.travel_mode_required:
        by_car = await _travel_times(points, "driving")
        if by_car and _fits(drive := _best_route(by_car, start, towns, end), len(towns), windows):
            choices.append(f"Go by car instead, which takes about {_hours(drive[0])}.")
    around = stops[part[0][0]] if part is not None else first or visited[0]
    if near := _nearby(context, around, visited, windows, mode):
        choices.append(f"Choose covered places closer to {around.name} instead, such as {_joined(near)}.")
    if choices:
        lines.append("\n".join(["What would work better:", *(f"• {choice}" for choice in choices)]))
    return "\n\n".join([" ".join(lines[:2]), *lines[2:]])


# Explains an activity by the sea that was asked for in an inland destination and names covered ones
# on the coast that offer it, or returns None.
def _inland_problem(context: TravelContext) -> str | None:
    for group in context.request_groups:
        location = group.search_location or context.starting_location
        if group.kind is not TravelRequestKind.ATTRACTION or location is None or not location.is_route_ready:
            continue
        wishes = " ".join(value for value in (group.query, *group.preferences) if not _NEGATIVE.search(value))
        asked = [name for name, pattern in _SEA.items() if re.search(rf"\b(?:{pattern})\b", wishes, re.I)]
        if not asked or is_near_coast(location.latitude, location.longitude, _SEA_REACH_METERS):
            continue
        name = _stop(location).name
        lines = [f"{name[0].upper()}{name[1:]} is inland, more than {_SEA_REACH_METERS // 1000} km from the sea, so it cannot offer "
                 f"{_joined(asked)}."]
        choices = [place for place in alternatives_for(location, " ".join(asked))
                   if is_near_coast(place.latitude, place.longitude, 5000)]
        if choices:
            lines.append("\n".join(["Covered places that fit, with straight-line distances:",
                                    *(f"• {describe_alternative(location, place)}" for place in choices)]))
        return "\n\n".join(lines)
    return None


# Checks a complete plan before the traveller confirms it. It only advises, so the traveller may still
# keep the plan, and a problem in this check never stops the chat. The coast is left out when another
# notice already names better places for the activity.
async def plan_notice(context: TravelContext, *, coast_explained: bool = False) -> str | None:
    try:
        problems = [None if coast_explained else _inland_problem(context), await _travel_problem(context)]
    except (ValueError, TypeError, ArithmeticError, LookupError):
        logging.getLogger(__name__).warning("Plan check unavailable")
        return None
    found = [problem for problem in problems if problem]
    if not found:
        return None
    return "\n\n".join([*found, "Tell me which change you prefer, or confirm the details below to keep your plan as it is."])
