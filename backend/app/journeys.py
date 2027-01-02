"""Chooses how to travel between each pair of places."""

from dataclasses import dataclass, field

from fastapi import HTTPException

from app.conversation_itinerary_timing import matrix_value
from app.coordinates import distance_metres
from app.openrouteservice import get_route_matrix
from app.transport import NEXT_DOOR_METRES, WalkRule

Pair = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Journeys:
    durations: list
    distances: list
    # The walks that are quicker than the bus, with their seconds and metres.
    walks: dict[Pair, tuple[float, float]] = field(default_factory=dict)

    # Returns the times, distances and walked legs, without the walks to or from places in bad
    # weather. Places next to each other stay walks.
    def metrics(self, wet: frozenset[int] = frozenset()) -> tuple[list, list, frozenset[Pair]]:
        walks = {pair: value for pair, value in self.walks.items()
                 if value[1] <= NEXT_DOOR_METRES or not wet & set(pair)}
        if not walks:
            return self.durations, self.distances, frozenset()
        durations, distances = [list(row) for row in self.durations], [list(row) for row in self.distances]
        for (source, target), (seconds, metres) in walks.items():
            durations[source][target], distances[source][target] = seconds, metres
        return durations, distances, frozenset(walks)


# Loads the times and distances between all places. For a bus trip, walking routes are requested only when
# two places are close enough, and a walk is used only when it is allowed and quicker. Places on the same spot of
# a road need no bus at all.
async def load_journeys(points: list[tuple[float, float]], mode: str, rule: WalkRule | None = None) -> Journeys:
    matrix = await get_route_matrix(locations=points, travel_mode=mode)
    durations, distances = matrix.get("durationsSeconds"), matrix.get("distancesMeters")
    unchanged = Journeys(durations, distances)
    if rule is None or not isinstance(durations, list) or not isinstance(distances, list):
        return unchanged
    near = [(a, b) for a in range(len(points)) for b in range(len(points))
            if a != b and distance_metres(*points[a], *points[b]) <= rule.metres]
    walks = {pair: (0, 0) for pair in near if matrix_value(durations, *pair) == 0}
    near = [pair for pair in near if pair not in walks]
    if not near:
        return Journeys(durations, distances, walks)
    try:
        on_foot = await get_route_matrix(locations=points, travel_mode="walking")
    except HTTPException:
        return Journeys(durations, distances, walks)
    for pair in near:
        seconds, metres = (matrix_value(on_foot[key], *pair) for key in ("durationsSeconds", "distancesMeters"))
        by_bus = matrix_value(durations, *pair)
        if seconds is not None and metres is not None and rule.allows(seconds, metres) and (by_bus is None or seconds <= by_bus):
            walks[pair] = seconds, metres
    return Journeys(durations, distances, walks)
