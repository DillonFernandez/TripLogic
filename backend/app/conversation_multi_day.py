"""Builds one confirmed itinerary across several days."""

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException

from app.conversation_itinerary_builder import (
    ItineraryNotFeasible, MAXIMUM_ITINERARY_STOPS, ORDER_CHANGED, _explicit_candidates, _format_duration,
    _accommodation_access, _fixed_base_candidates, _format_time, _prepare_visits,
    _route_anchor, _route_endpoint, _verify_itinerary_constraints, over_walking_limit, travel_notices, wet_places,
    within_walking_limit,
)
from app.conversation_itinerary_access import access_notices, access_order_penalty
from app.conversation_itinerary_stays import Stay, accommodation_plan
from app.conversation_itinerary_timing import (
    MEALS, REST_AFTER_SECONDS, REST_SECONDS, STOP_BUFFER_SECONDS, leg_buffer_seconds, matrix_value, missing_meals,
    scheduled_travel_seconds, shortened_notice, visit_seconds,
)
from app.conversation_models import FixedTravelPlaceRole, TravelContext, TravelRequestKind
from app.conversation_trip_window import window_problem
from app.conversation_weather import (
    forecast_coverage, forecast_observation_text, load_confirmed_forecasts, load_weather_early, visit_weather,
)
from app.journeys import Journeys, load_journeys
from app.openrouteservice import MAXIMUM_MATRIX_LOCATIONS, WHEELCHAIR_ROUTE_NOTICE
from app.sri_lanka_boundary import is_supported_coordinate
from app.transport import ROUTE_BASIS, TRAVEL_STEPS, WalkRule, route_mode, short_walks

Point = tuple[float, float]
Venue = tuple[str, float, float]
_DAY_START = time(9)
_DAY_END = time(18)
_PLANNED_CHECK_IN = time(14)
_ACCOMMODATION_SECONDS = 10 * 60
_SEARCH_WIDTH = 48
_MAXIMUM_REMEMBERED_ROUTES = 10_000


@dataclass(frozen=True, slots=True)
class Day:
    number: int
    start: datetime
    deadline: datetime
    origin: Venue
    end: Venue
    overnight: Stay | None
    check_in: Stay | None
    check_out: Stay | None


@dataclass(frozen=True, slots=True)
class Route:
    finish: datetime
    distance: float = 0
    events: tuple[dict, ...] = ()
    visits: tuple[dict, ...] = ()
    mask: int = 0
    work_seconds: int = 0


# Sets the hours, start, end and hotels of every day. A late arrival or early departure can leave no
# visiting time on the first or last day.
def _days(context: TravelContext, origin: Venue, end: Venue, nights: dict[date, Stay]) -> list[Day]:
    start_date, end_date = context.trip_start_date, context.trip_end_date
    count = (end_date - start_date).days + 1
    first = time.fromisoformat(context.daily_start_time) if context.daily_start_time else None
    last = time.fromisoformat(context.daily_end_time) if context.daily_end_time else None
    recurring = first is not None and last is not None and first < last
    days = []
    for number in range(count):
        day = start_date + timedelta(days=number)
        start = first if first and (recurring or number == 0) else _DAY_START
        finish = last if last and (recurring or number == count - 1) else _DAY_END
        if finish < start:
            if number == count - 1:
                start = finish
            else:
                finish = start
        previous, tonight = nights.get(day - timedelta(days=1)), nights.get(day)
        morning, evening = previous or tonight, tonight or previous
        starts = (origin if number == 0 or morning is None else morning.venue)
        ends = end if number == count - 1 else evening.venue if evening else origin
        checkout = previous if previous and previous.end == day else None
        checkin = tonight if tonight and tonight.start == day else None
        days.append(Day(number, datetime.combine(day, start), datetime.combine(day, finish), starts,
                        ends, tonight, checkin, checkout))
    return days


# Returns the coordinates of a place in either of its two forms.
def _point(venue: Venue | dict) -> Point:
    return (venue["latitude"], venue["longitude"]) if isinstance(venue, dict) else venue[1:]


# Returns a place with named fields for the saved itinerary.
def _location(venue: Venue) -> dict:
    return dict(zip(("name", "latitude", "longitude"), venue, strict=True))


# Loads the travel times and distances between all places. A failed or incomplete answer keeps the
# choices and asks what to do next.
async def _matrices(points, mode, rule: WalkRule | None = None) -> Journeys:
    if len(points) > MAXIMUM_MATRIX_LOCATIONS:
        raise ItineraryNotFeasible(
            f"This route has {len(points)} distinct locations. The current route calculation supports "
            f"{MAXIMUM_MATRIX_LOCATIONS} locations at a time, including accommodation and endpoints. "
            "All choices are saved. Which stops should I plan in this trip?"
        )
    if len(points) == 1:
        return Journeys([[0]], [[0]])
    try:
        journeys = await load_journeys(points, mode, rule)
    except HTTPException as error:
        label = "Wheelchair route" if mode == "wheelchair" else "Route"
        raise ItineraryNotFeasible(
            f"{label} durations and distances are unavailable. Your selections are unchanged. "
            "Would you like to try again or change a route point?"
        ) from error
    if not all(isinstance(matrix, list) for matrix in (journeys.durations, journeys.distances)):
        raise ItineraryNotFeasible("The route service did not supply both distances and times. Your selections are unchanged.")
    return journeys


@dataclass(slots=True)
class Schedule:
    candidates: list[dict]
    mode: str
    # The times, distances and walked legs of each day, because the weather can rule out a walk.
    travel: dict[date, tuple[list, list, frozenset]]
    indexes: dict[Point, int]
    forecasts: dict | None = None
    keep_order: bool = True
    _ratings: dict[tuple, tuple[int, int, int]] = field(default_factory=dict)

    # Adds check-in or checkout, with waiting time until the room is ready. A requested time that is
    # already missed makes this route impossible.
    def _accommodation(self, route: Route, day: Day, stay: Stay | None, *, check_in: bool) -> Route | None:
        if stay is None:
            return route
        label = "check-in" if check_in else "checkout"
        requested = stay.check_in if check_in else stay.check_out
        earliest = requested or (_PLANNED_CHECK_IN if check_in else None)
        if earliest:
            slot = datetime.combine(day.start.date(), earliest)
            if requested and route.finish > slot:
                return None
            route = self._append(route, "waiting", max(0, int((slot - route.finish).total_seconds())))
        return self._append(route, "accommodation", _ACCOMMODATION_SECONDS,
                            name=stay.venue[0], activity=label, stayId=stay.identity,
                            timingSource="traveller" if requested else "planningEstimate")

    # Adds one step to the timeline. Free time as long as a rest also counts as a rest.
    def _append(self, route: Route, kind: str, seconds: int, **detail) -> Route:
        if not seconds and kind != "travel":
            return route
        finish = route.finish + timedelta(seconds=seconds)
        event = {"type": kind, "startTime": route.finish.isoformat(),
                 "endTime": finish.isoformat(), "seconds": seconds, **detail}
        free = kind == "rest" or kind in {"waiting", "mealWait"} and seconds >= REST_SECONDS
        work = 0 if free else route.work_seconds + seconds
        return Route(finish, route.distance, (*route.events, event), route.visits, route.mask, work)

    # Adds the journey to the next place with its buffer, and a rest first when the traveller has
    # been active for too long.
    def _leg(self, route: Route, origin: Point, destination: Point, name: str) -> Route | None:
        if origin == destination:
            return route
        i, j = self.indexes[origin], self.indexes[destination]
        *metrics, walks = self.travel[route.finish.date()]
        duration, distance = (matrix_value(metric, i, j) for metric in metrics)
        if duration is None or distance is None:
            return None
        seconds = scheduled_travel_seconds(duration)
        buffer = leg_buffer_seconds(seconds)
        if route.work_seconds and route.work_seconds + seconds + buffer > REST_AFTER_SECONDS:
            route = self._append(route, "rest", REST_SECONDS)
        route = self._append(route, "travel", seconds, destination=name, distanceMeters=distance,
                             travelMode="walking" if (i, j) in walks else self.mode)
        route = self._append(route, "buffer", buffer)
        return Route(route.finish, route.distance + distance, route.events, route.visits, route.mask, route.work_seconds)

    # Adds a visit with its journey. A restaurant must fit a mealtime that is still free. If it
    # comes first, the traveller leaves later instead of waiting there.
    def visit(self, route: Route, origin: Point, index: int, day: Day, share: float) -> Route | None:
        candidate, before = self.candidates[index], route
        route = self._leg(route, origin, _point(candidate), candidate["name"])
        if route is None:
            return None
        duration = visit_seconds(candidate["visit"], share)
        if route.work_seconds and route.work_seconds + STOP_BUFFER_SECONDS + duration > REST_AFTER_SECONDS:
            route = self._append(route, "rest", REST_SECONDS)
        route = self._append(route, "buffer", STOP_BUFFER_SECONDS)
        visit, meal = route.finish, None
        if candidate["recommendationType"] == "restaurant":
            used = {stop.get("meal") for stop in route.visits}
            options = []
            for label, (earliest, latest) in MEALS.items():
                if label in used or label not in candidate["mealOptions"]:
                    continue
                slot = max(route.finish, datetime.combine(day.start.date(), earliest))
                if slot + timedelta(seconds=duration) <= datetime.combine(day.start.date(), latest):
                    options.append((slot, label))
            if not options:
                return None
            visit, meal = min(options)
            if visit > route.finish and not before.visits:
                wait = int((visit - route.finish).total_seconds())
                return self.visit(self._append(before, "mealWait", wait), origin, index, day, share)
            route = self._append(route, "mealWait", int((visit - route.finish).total_seconds()))
        route = self._append(route, "visit", duration, name=candidate["name"], id=candidate["id"], meal=meal,
                             visitDurationSource="traveller" if candidate["visit"].supplied else "estimate",
                             shortened=duration < candidate["visit"].target)
        if route.finish > day.deadline:
            return None
        stop = {key: candidate[key] for key in ("id", "name", "latitude", "longitude", "recommendationType")}
        stop.update(visitStart=visit.isoformat(), visitEnd=route.finish.isoformat(), visitSeconds=duration,
                    visitDurationSource="traveller" if candidate["visit"].supplied else "estimate",
                    venueAccessibilityStatus=(candidate.get("venueAccessibility") or {}).get("status"),
                    meal=meal)
        if candidate.get("venueAccessibility"):
            stop["venueAccessibility"] = candidate["venueAccessibility"]
        return Route(route.finish, route.distance, route.events, (*route.visits, stop), route.mask | (1 << index),
                     route.work_seconds)

    # Finishes the day with the journey to its end and the check-in there.
    def _finished(self, route: Route, last: Point, day: Day) -> Route | None:
        complete = self._leg(route, last, _point(day.end), day.end[0])
        if complete is not None:
            complete = self._accommodation(complete, day, day.check_in, check_in=True)
        return complete if complete is not None and complete.finish <= day.deadline else None

    # Finds the best route of a day for each set of places. Only the most promising partial routes
    # are kept, so many stops do not take too long. Many sets share the same partial routes, so
    # these are remembered by the order of their stops, up to a limit that protects the memory.
    def options(self, day: Day, remaining: int, share: float, remembered: dict | None = None) -> list[Route]:
        remembered = {} if remembered is None else remembered
        departure = self._accommodation(Route(day.start), day, day.check_out, check_in=False)
        if departure is None or departure.finish > day.deadline:
            return []

        # Returns a longer or finished route with its score, or None when it does not work.
        def scored(order: tuple, extend) -> tuple[Route, tuple] | None:
            if order in remembered:
                return remembered[order]
            route = extend()
            result = None if route is None else (route, self.score(route))
            if len(remembered) < _MAXIMUM_REMEMBERED_ROUTES:
                remembered[order] = result
            return result

        partial = [(departure, None, _point(day.origin), ())]
        best: dict[int, tuple[Route, tuple]] = {}
        for depth in range(MAXIMUM_ITINERARY_STOPS + 1):
            successors: dict[tuple, tuple[Route, tuple, Point, tuple]] = {}
            for route, _, last, order in partial:
                complete = scored((*order, None), lambda: self._finished(route, last, day))
                if complete is not None and (route.mask not in best or complete[1] < best[route.mask][1]):
                    best[route.mask] = complete
                if depth == MAXIMUM_ITINERARY_STOPS:
                    continue
                for index, candidate in enumerate(self.candidates):
                    bit = 1 << index
                    if not remaining & bit or route.mask & bit or self._earlier(index) & remaining & ~route.mask:
                        continue
                    extended = (*order, index)
                    appended = scored(extended, lambda: self.visit(route, last, index, day, share))
                    if appended is None:
                        continue
                    key = (appended[0].mask, index, tuple(sorted(s["meal"] for s in appended[0].visits if s["meal"])))
                    if key not in successors or appended[1] < successors[key][1]:
                        successors[key] = (*appended, _point(candidate), extended)
            if not successors:
                break
            partial = sorted(successors.values(), key=lambda item: item[1])[:_SEARCH_WIDTH]
        return [route for route, _ in best.values()]

    # Returns the stops on the way that the traveller wants to reach before this one.
    def _earlier(self, index: int) -> int:
        rank = self.candidates[index].get("ordered")
        if not self.keep_order or rank is None:
            return 0
        return sum(1 << other for other, candidate in enumerate(self.candidates)
                   if (before := candidate.get("ordered")) is not None and before < rank)

    # Counts visits with a missing forecast, high risk or moderate risk, in that
    # order of importance.
    def risk(self, routes: tuple[Route, ...]) -> tuple[int, int, int]:
        if self.forecasts is None:
            return (0, 0, 0)
        missing = high = moderate = 0
        for route in routes:
            for stop in route.visits:
                rating = self._rating(stop)
                missing, high, moderate = missing + rating[0], high + rating[1], moderate + rating[2]
        return missing, high, moderate

    # Counts one visit for the risk. The same visit is part of many routes, so its rating is kept.
    def _rating(self, stop: dict) -> tuple[int, int, int]:
        key = (stop["latitude"], stop["longitude"], stop["visitStart"], stop["visitEnd"])
        if key not in self._ratings:
            period = self.conditions(stop)
            self._ratings[key] = (int(not period["complete"]), int(period["status"] == "high"),
                                  int(period["status"] == "moderate"))
        return self._ratings[key]

    # Returns the expected weather during one visit.
    def conditions(self, stop: dict) -> dict:
        return visit_weather((self.forecasts or {}).get(_point(stop), {}),
                             datetime.fromisoformat(stop["visitStart"]), datetime.fromisoformat(stop["visitEnd"]))

    # Ranks routes of a day by weather, access information, finish time and distance.
    def score(self, route: Route) -> tuple:
        return (self.risk((route,)), access_order_penalty(route.visits), route.finish, route.distance, route.mask)

    # Spreads the places over the days. An even spread keeps every day in use, and filling the early
    # days first is only for tight trips.
    def allocate(self, days: list[Day], share: float) -> tuple[Route, ...] | None:
        return self._allocate(days, share, even=True) or self._allocate(days, share, even=False)

    # Builds the trip day by day and keeps the most promising combinations. Combinations that leave
    # too many places for the remaining days are dropped.
    def _allocate(self, days: list[Day], share: float, *, even: bool) -> tuple[Route, ...] | None:
        all_stops = (1 << len(self.candidates)) - 1
        paths = {0: ()}
        for day in days:
            next_paths, ranks, remembered = {}, {}, {}
            capacity_remaining = (len(days) - day.number - 1) * MAXIMUM_ITINERARY_STOPS
            for used, previous in paths.items():
                for route in self.options(day, all_stops ^ used, share, remembered):
                    visited = used | route.mask
                    if (all_stops ^ visited).bit_count() > capacity_remaining:
                        continue
                    proposal = (*previous, route)
                    rank = self.rank(days, proposal)
                    if visited not in next_paths or rank < ranks[visited]:
                        next_paths[visited], ranks[visited] = proposal, rank
            expected = len(self.candidates) * (day.number + 1) / len(days)
            chosen = sorted(next_paths, key=lambda mask: (
                abs(mask.bit_count() - expected) if even else -mask.bit_count(), ranks[mask]))
            paths = {mask: next_paths[mask] for mask in chosen[:_SEARCH_WIDTH]}
            if not paths:
                return None
        return paths.get(all_stops)

    # Ranks whole trips. A more even load per day wins when the difference in travel or
    # waiting is small.
    def rank(self, days, routes):
        load_penalty = 600 * sum(max(0, route.mask.bit_count() - 1) ** 2 for route in routes)
        empty_days = sum(not route.mask for route in routes)
        return (
            empty_days,
            self.risk(routes),
            access_order_penalty([stop for route in routes for stop in route.visits]),
            sum((route.finish - day.start).total_seconds() for day, route in zip(days, routes)) + load_penalty,
            sum(route.distance for route in routes),
            tuple(-route.mask.bit_count() for route in routes),
            tuple(route.mask for route in routes),
        )


# Returns one day with its times and totals in the form that is saved and shown on the map.
def _day_data(day: Day, route: Route) -> dict:
    totals = {key: sum(event["seconds"] for event in route.events if event["type"] == category)
              for key, category in (("travelSeconds", "travel"), ("visitSeconds", "visit"), ("restSeconds", "rest"),
                                    ("reservedBufferSeconds", "buffer"),
                                    ("accommodationSeconds", "accommodation"), ("stayWaitSeconds", "waiting"),
                                    ("mealWaitSeconds", "mealWait"))}
    modes = (event["travelMode"] for event in route.events if event["type"] == "travel")
    points = [_point(day.origin), *(_point(stop) for stop in route.visits), _point(day.end)]
    leg_modes = [next(modes) if source != target else None for source, target in zip(points, points[1:])]
    return {"date": day.start.date().isoformat(), "startTime": day.start.isoformat(),
            "arrivalTime": route.finish.isoformat(), "endTime": day.deadline.isoformat(),
            "base": _location(day.origin), "endpoint": _location(day.end), "stops": list(route.visits),
            "events": list(route.events), "totalDurationSeconds": sum(totals.values()),
            **({"legModes": leg_modes} if "walking" in leg_modes else {}),
            "routeDistanceMeters": round(route.distance, 3),
            "overnightBase": day.overnight.data() if day.overnight else None, **totals}


# Writes the itinerary as text, with weather and access notes at the end. Neighbouring buffers
# become one line.
def _text(context, days, routes, weather_shift, scheduler, bases, walks) -> str:
    lines = ["Your multi-day itinerary (Sri Lanka local time)"]
    for day, route in zip(days, routes, strict=True):
        lines.extend(("", f"{day.start:%d %b %Y} · {_format_time(day.start)} {day.origin[0]} → "
                      f"{_format_time(route.finish)} {day.end[0]} (limit {_format_time(day.deadline)})"))
        events = []
        for event in route.events:
            if event["type"] == "buffer" and events and events[-1]["type"] == "buffer":
                events[-1] = {**events[-1], "endTime": event["endTime"]}
            else:
                events.append(event)
        for event in events:
            kind = event["type"]
            label = event.get("name") or {
                "rest": "Rest", "buffer": "Extra time for delays", "waiting": "Free time before the hotel",
                "mealWait": "Free time before the meal",
                "travel": f"{TRAVEL_STEPS.get(event.get('travelMode'), 'Travel')} to {event.get('destination')}",
            }.get(kind, kind)
            if meal := event.get("meal"):
                label = f"{meal.capitalize()} at {label}"
            if kind == "visit":
                basis = "your specified duration" if event.get("visitDurationSource") == "traveller" else (
                    "estimated visit, shortened to fit" if event.get("shortened") else "estimated visit")
                label = f"{label} ({basis})"
            if kind == "accommodation":
                basis = "your specified time" if event.get("timingSource") == "traveller" else "planning estimate, hotel time unverified"
                label = f"Planned {event['activity']} at {label} ({basis})"
            start, finish = (datetime.fromisoformat(event[key]) for key in ("startTime", "endTime"))
            lines.append(f"{_format_time(start)} to {_format_time(finish)} {label}")
        lines.append(f"{_format_time(route.finish)} Finish at {day.end[0]}")
        if day.overnight:
            lines.append(f"Overnight planning base: {day.overnight.venue[0]}.")
        if not route.events:
            lines.append("Free day. No travel or visits scheduled.")
        totals = _day_data(day, route)
        lines.append(" · ".join(f"{_format_duration(seconds)} {label}" for seconds, label in (
            (totals["totalDurationSeconds"], "scheduled"), (totals["travelSeconds"], "travel"),
            (totals["visitSeconds"], "visits"), (totals["restSeconds"], "rest"),
            (totals["reservedBufferSeconds"], "extra time for delays"),
            (totals["stayWaitSeconds"] + totals["mealWaitSeconds"], "free time"),
            (totals["accommodationSeconds"], "accommodation"),
        ) if seconds or label == "scheduled"))
    elapsed = sum((route.finish - day.start).total_seconds() for day, route in zip(days, routes, strict=True))
    lines.append(f"\nTotal scheduled time across {len(days)} days: {_format_duration(int(elapsed))}.")
    if notices := access_notices([*(stop for route in routes for stop in route.visits), *bases]):
        lines.extend(["", *notices])
    visits = {candidate["id"]: candidate["visit"] for candidate in scheduler.candidates}
    lines.extend(notice for route in routes for stop in route.visits
                 if (notice := shortened_notice(stop["name"], stop["visitSeconds"], visits[stop["id"]])))
    skipped = {}
    for day, route in zip(days, routes, strict=True):
        for meal in missing_meals(day.start, route.finish, {stop.get("meal") for stop in route.visits}) if route.visits else ():
            skipped.setdefault(meal, []).append(f"{day.start:%d %b}")
    for meal, dates in skipped.items():
        lines.append(f"No {meal} stop is planned on {', '.join(dates)}. Choose a restaurant if you'd like one added.")
    legs = [[event for event in route.events if event["type"] == "travel"] for route in routes]
    travelled = [
        ([leg["travelMode"] for leg in day_legs], [day.origin[0], *(leg["destination"] for leg in day_legs)],
         [leg["distanceMeters"] for leg in day_legs])
        for day, day_legs in zip(days, legs, strict=True)
    ]
    spots = {name: scheduler.indexes[point] for name, point in (
        *((place[0], _point(place)) for day in days for place in (day.origin, day.end)),
        *((stop["name"], _point(stop)) for stop in scheduler.candidates))}
    # Only bad weather keeps the bus on a leg that is walkable.
    weather_kept_bus = any(mode == "bus" and (spots.get(source), spots.get(target)) in walks
                           for modes, stops, _ in travelled for mode, source, target in zip(modes, stops[:-1], stops[1:], strict=True))
    lines.extend(travel_notices(context, travelled, weather_kept_bus))
    if any(leg["travelMode"] in ROUTE_BASIS for day_legs in legs for leg in day_legs):
        lines.append("I can't confirm that you'll arrive by your finish times, because the travel times are estimates.")
    if scheduler.mode == "wheelchair":
        lines.append(WHEELCHAIR_ROUTE_NOTICE)
    if any(day.overnight for day in days):
        lines.append("Accommodation times are for planning. Confirm the actual check-in and checkout times with the hotel.")
    if weather_shift:
        lines.append("\nI moved some visits to times with better weather. Your stops are the same.")
    partial = False
    for route in routes:
        for stop in route.visits:
            weather = scheduler.conditions(stop)
            if summary := forecast_observation_text(weather):
                lines.append(f"{stop['name']}, {date.fromisoformat(stop['visitStart'][:10]):%a %d %b}: {summary}.")
            if weather["status"] in {"high", "moderate"}:
                likely = "is likely to" if weather["status"] == "high" else "may"
                lines.append(f"The weather {likely} affect your visit to {stop['name']}.")
            partial |= not weather["complete"]
    if partial:
        lines.append("There's no full forecast yet for some of these visits.")
    return "\n".join(lines)


# Builds an itinerary for several days. Visits are shortened step by step until everything fits. A
# short morning may leave no lunch or dinner time, so breakfast is used instead. The search runs in a
# thread, because a long trip can take seconds and other travellers must not wait for it.
async def build_multi_day_itinerary(
    context: TravelContext, selected_results: dict | None,
) -> tuple[str, dict]:
    if problem := window_problem(context.model_dump(mode="python")):
        raise ItineraryNotFeasible(problem)
    if not context.travel_modes or selected_results is None:
        raise ItineraryNotFeasible("Select at least one verified displayed place and confirm the travel mode before routing.")
    choices = _explicit_candidates(context, selected_results, limit=None)
    _prepare_visits(context, choices)
    hotels = [choice for choice in choices if choice["recommendationType"] == "hotel"]
    base_access = [*_accommodation_access(context), *(
        {"name": hotel["name"], "venueAccessibility": hotel["venueAccessibility"],
         "venueAccessibilityStatus": hotel["venueAccessibility"]["status"]}
        for hotel in hotels if hotel.get("venueAccessibility")
    )]
    candidates = [choice for choice in choices if choice["recommendationType"] != "hotel"]
    stays, nights = accommodation_plan(context, hotels)
    if not stays and any(group.required and group.kind is TravelRequestKind.HOTEL for group in context.request_groups):
        raise ItineraryNotFeasible("Which displayed hotel should be the overnight planning base? Your other selections are saved.")
    if context.starting_location is not None or not nights:
        origin = _route_anchor(context)
    else:
        origin = nights[context.trip_start_date].venue
    if not nights or any(place.role is FixedTravelPlaceRole.END_POINT for place in context.fixed_places):
        end = _route_endpoint(context, origin)
    else:
        end = nights[context.trip_end_date - timedelta(days=1)].venue
    destinations = _days(context, origin, end, nights)
    for day in destinations:
        for stay, label, check_in in ((day.check_in, "check-in", True), (day.check_out, "checkout", False)):
            if stay is None:
                continue
            supplied_time = stay.check_in if check_in else stay.check_out
            if supplied_time is None:
                continue
            appointment = datetime.combine(day.start.date(), supplied_time)
            if appointment < day.start or appointment + timedelta(seconds=_ACCOMMODATION_SECONDS) > day.deadline:
                raise ItineraryNotFeasible(
                    f"The {label} time you supplied for {stay.venue[0]} is {_format_time(appointment)} on "
                    f"{day.start:%d %b}. The visit needs ten minutes and cannot fit between "
                    f"{_format_time(day.start)} and {_format_time(day.deadline)}. "
                    "Your selections are unchanged. Which timing should I adjust?"
                )
    if len(candidates) > len(destinations) * MAXIMUM_ITINERARY_STOPS:
        raise ItineraryNotFeasible(
            f"There are {len(candidates)} stops across {len(destinations)} days. "
            f"Each day can include up to {MAXIMUM_ITINERARY_STOPS} stops. "
            "Your selections are unchanged. Would you like to extend the trip or remove particular stops?"
        )
    points = list(dict.fromkeys([_point(origin), *(_point(stop) for stop in candidates),
                                *(_point(place) for day in destinations for place in (day.origin, day.end))]))
    if not all(is_supported_coordinate(*point) for point in points):
        raise ItineraryNotFeasible("I could not verify every route point in Sri Lanka. Which location should I correct?")
    mode = route_mode(context.travel_modes[0], context.accessibility_needs)
    load_weather_early(context, points)
    journeys = await _matrices(points, mode, short_walks(context))
    wet = await wet_places(context, journeys, points, [(day.start, day.deadline) for day in destinations])
    metrics = journeys.durations, journeys.distances
    names = {_point(place): place[0] for day in destinations for place in (day.origin, day.end)}
    names.update({_point(stop): stop["name"] for stop in candidates})
    custom_notes = _verify_itinerary_constraints(context, [*choices, *_fixed_base_candidates(context)], metrics, points, _point(origin))
    allowed = within_walking_limit(context, journeys, [names[point] for point in points])
    scheduler = Schedule(candidates, mode, {day: allowed.metrics(places) for day, places in wet.items()},
                         {point: index for index, point in enumerate(points)})
    routes = None
    ordered = sum(candidate.get("ordered") is not None for candidate in candidates) > 1
    for any_meal, keep_order in ((False, True), (True, True), *(((True, False),) if ordered else ())):
        scheduler.keep_order = keep_order
        if any_meal:
            for candidate in candidates:
                if len(candidate.get("mealOptions", ())) > 1:
                    candidate["mealOptions"] = set(MEALS)
        for share in (1, 0.5, 0):
            routes = await asyncio.to_thread(scheduler.allocate, destinations, share)
            if routes is not None:
                break
        if routes is not None:
            break
    if routes is None:
        if allowed is not journeys:
            raise ItineraryNotFeasible(f"I could not fit every stop into your days. {over_walking_limit(context)}")
        some_missing = any(
            matrix_value(matrix, i, j) is None
            for matrix in metrics for i in range(len(points)) for j in range(len(points)) if i != j
        )
        evidence = "Some directed route estimates are unavailable. " if some_missing else ""
        raise ItineraryNotFeasible(
            evidence + "I could not find a complete multi-day schedule using the verified route legs and daily limits. "
            "All selections are unchanged. Would you like to adjust the trip window, remove a stop, or clarify a location?"
        )
    scheduler.forecasts = await load_confirmed_forecasts(context, points)
    baseline = scheduler.risk(routes)
    weather_shift = False
    if baseline[0] == 0 and baseline[1:] != (0, 0):
        alternative = await asyncio.to_thread(scheduler.allocate, destinations, share)
        if alternative is not None and scheduler.risk(alternative) < baseline:
            routes, weather_shift = alternative, True
    daily = [_day_data(day, route) for day, route in zip(destinations, routes, strict=True)]
    for day in daily:
        for stop in day["stops"]:
            stop["visitWeather"] = scheduler.conditions(stop)
    totals = {key: sum(day[key] for day in daily) for key in (
        "travelSeconds", "visitSeconds", "restSeconds", "reservedBufferSeconds",
        "accommodationSeconds", "stayWaitSeconds", "mealWaitSeconds",
        "totalDurationSeconds", "routeDistanceMeters",
    )}
    totals["routeDistanceMeters"] = round(totals["routeDistanceMeters"], 3)
    itinerary = {"date": context.trip_start_date.isoformat(), "endDate": context.trip_end_date.isoformat(),
                 "timezone": "Asia/Colombo", "travelMode": context.travel_modes[0], "days": daily,
                 **({"wheelchairRoute": True} if mode == "wheelchair" else {}),
                 "overnightStays": [stay.data() for stay in stays], "weatherReordered": weather_shift,
                 **({"accommodationAccessibility": base_access} if base_access else {}),
                 **({"constraintNotes": custom_notes} if custom_notes else {}),
                 "stopForecastCoverage": [
                     {"name": name, "latitude": point[0], "longitude": point[1],
                      "days": forecast_coverage(context.trip_start_date, context.trip_end_date,
                                                scheduler.forecasts.get(point, {}))}
                     for point, name in {
                         **{_point(stop): stop["name"] for stop in choices},
                         **{_point(place): place[0] for day in destinations for place in (day.origin, day.end)},
                     }.items()
                 ], **totals}
    text = _text(context, destinations, routes, weather_shift, scheduler, base_access, journeys.walks)
    if not scheduler.keep_order:
        text += f"\n\n{ORDER_CHANGED}"
    if custom_notes:
        text += "\n\n" + "\n".join(custom_notes)
    return text, itinerary
