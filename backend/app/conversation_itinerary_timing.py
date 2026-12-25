"""Holds the visit lengths and travel buffers used in schedules."""

from dataclasses import dataclass
from datetime import datetime, time
from math import ceil, isfinite
import re

from app.conversation_time_parser import parse_duration_seconds

_VISIT_TIMING = re.compile(
    r"\b(?:visit|stop|spend|stay|each)\b.*\b(?:minutes?|hours?|seconds?|mins?|hrs?)\b"
    r"|\b(?:minutes?|hours?|seconds?|mins?|hrs?)\b.*\b(?:visit|stop|spend|stay|each)\b",
    re.I,
)
_QUICK_VISIT = re.compile(r"\b(?:quick|brief|short) (?:visit|stop)|\bphoto stop\b", re.I)


# Tells whether a preference is about the length of a visit.
def is_visit_timing_preference(preference: str) -> bool:
    return bool(_VISIT_TIMING.search(preference) or _QUICK_VISIT.fullmatch(preference.strip()))


# Reads a visit length, also when it is written with a hyphen as in "30-minute".
def _explicit_duration(preference: str) -> int | None:
    return parse_duration_seconds(
        re.sub(r"(?<=\w)-(?=(?:minutes?|hours?|seconds?)\b)", " ", preference, flags=re.I)
    )


# Tells whether the wanted visit lengths are unreadable or contradict each other.
def visit_timing_is_ambiguous(preferences: list[str]) -> bool:
    durations = {_explicit_duration(value) for value in preferences if _VISIT_TIMING.search(value)}
    return None in durations or len(durations) > 1


# Works out the time available per day from the start and finish, or from the description when one
# of them is missing.
def overall_allowance_seconds(start: str | None, end: str | None, description: str | None) -> int | None:
    if start is not None and end is not None:
        first, last = time.fromisoformat(start), time.fromisoformat(end)
        seconds = ((last.hour - first.hour) * 3600 + (last.minute - first.minute) * 60
                   + last.second - first.second)
        return seconds if seconds > 0 else None
    return parse_duration_seconds(description)


@dataclass(frozen=True)
class VisitDuration:
    minimum: int
    target: int
    supplied: bool = False


# Chooses the shortest and the usual length of a visit. A length given by the traveller
# is never changed.
def visit_duration(kind: str, preferences: list[str] | tuple[str, ...], categories: list[str]) -> VisitDuration:
    supplied = {
        duration for preference in preferences
        if _VISIT_TIMING.search(preference)
        if (duration := _explicit_duration(preference)) is not None
    }
    if len(supplied) == 1:
        duration = supplied.pop()
        return VisitDuration(duration, duration, supplied=True)
    signals = " ".join([*preferences, *categories]).casefold()
    if _QUICK_VISIT.search(signals):
        return VisitDuration(15 * 60, 30 * 60)
    if re.search(r"\b(?:hike|hiking|trek|trekking|nature trail)\b", signals):
        return VisitDuration(60 * 60, 120 * 60)
    if re.search(r"\b(?:temples?|shrines?|viewpoints?)\b", signals):
        return VisitDuration(30 * 60, 45 * 60)
    return VisitDuration(30 * 60, (60 if kind == "restaurant" else 75) * 60)


# Allows five minutes for delays on short legs and ten on legs of half an hour or more.
def leg_buffer_seconds(travel_seconds: float) -> int:
    return (10 if travel_seconds >= 30 * 60 else 5) * 60


STOP_BUFFER_SECONDS = 5 * 60


# Reads one value from the route table and treats anything unusable as no route.
def matrix_value(matrix: list, source: int, destination: int) -> float | None:
    if source >= len(matrix) or not isinstance(matrix[source], list) or destination >= len(matrix[source]):
        return None
    value = matrix[source][destination]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
        return None
    return value


# Rounds travel time up to whole minutes, so the itinerary shows times such as 09:05.
def scheduled_travel_seconds(raw_seconds: float) -> int:
    """Whole minutes, so the itinerary shows times such as 09:05."""
    return ceil(raw_seconds / 60) * 60


REST_AFTER_SECONDS = 150 * 60
REST_SECONDS = 20 * 60
MEALS = {"breakfast": (time(7), time(11)), "lunch": (time(11, 30), time(15)),
         "dinner": (time(17), time(21))}
_MORNING_PLACES = re.compile(r"\b(?:caf[eé]|coffee|bakery|breakfast|brunch|tea)\b", re.I)


# Lists the meals a restaurant suits. A morning visit needs a café or a request for breakfast.
def meal_options(preferences: list[str] | tuple[str, ...], categories: list[str]) -> set[str]:
    """The meals a restaurant suits. A morning visit needs a café or a request for breakfast."""
    wanted = set(re.findall(r"\b(?:breakfast|lunch|dinner)\b", " ".join(preferences).casefold()))
    if wanted:
        return wanted
    return set(MEALS) if _MORNING_PLACES.search(" ".join([*preferences, *categories])) else {"lunch", "dinner"}


# Finds lunch or dinner times that fall inside the plan without a place to eat.
def missing_meals(start: datetime, finish: datetime, planned: set[str]) -> list[str]:
    """Lunch or dinner that falls inside the plan without a place to eat."""
    return [meal for meal, begins, ends in (("lunch", time(12, 30), time(13)), ("dinner", time(19), time(19, 30)))
            if meal not in planned and start.time() <= begins and finish.time() >= ends]


# Chooses a visit length between the shortest and the usual one in steps of five minutes.
def visit_seconds(visit: VisitDuration, share: float) -> int:
    """The visit length between the shortest and the usual one, in steps of five minutes."""
    return visit.minimum + int((visit.target - visit.minimum) * share) // 300 * 300


# Tells the traveller when a visit was made shorter than usual, unless they chose the length.
def shortened_notice(name: str, seconds: int, visit: VisitDuration) -> str | None:
    if visit.supplied or seconds >= visit.target:
        return None
    return (f"I shortened {name} to {seconds // 60} min so everything fits. "
            f"The usual visit is about {visit.target // 60} min.")
