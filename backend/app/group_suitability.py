"""Compares the recorded type of a sight with the traveller's group, as a general estimate only."""

from __future__ import annotations

import re
from typing import Any

from app.recommendation_models import RecommendationRequest

_GROUP_POINTS = 4.0
# A wish that a place fits is worth 2 points, so the group never outweighs one.
_GROUP_POINTS_BESIDE_WISHES = 1.5
_ADULT_AGE = 18
_HISTORIC_TYPES = frozenset({
    "Historic and Protected Site", "Monument", "Memorial Site", "Palace", "Castle", "Fort", "Lighthouse",
})
_CHILD_TYPES = frozenset({"Zoo", "Amusement Park", "Planetarium", "Science Museum", "Botanical Garden"})
# The types of sight that each group often looks for. Aquariums and water parks are left out, because
# the map data lists many fish shops and swimming pools under these types.
_GROUP_TYPES = {
    "soloTraveller": _HISTORIC_TYPES | {"Museum"},
    "couple": frozenset({"Scenic Lookout", "Botanical Garden", "Garden", "Waterfront", "Beach", "Lake"}),
    "family": _CHILD_TYPES,
    "friendsGroup": frozenset({"Beach", "Hiking Trail", "Mountain", "Amusement Park"}),
    "seniorTravellers": _HISTORIC_TYPES | {"Botanical Garden"},
}
_CHILDREN = re.compile(r"\b(?:child(?:ren)?|kids?|toddlers?|bab(?:y|ies)|infants?)\b", re.I)
_NO_CHILDREN = re.compile(r"\b(?:no|without(?: any| the| our| my)?)\s+(?:child(?:ren)?|kids?)\b", re.I)


# Returns the types of sight that suit the group. Children count when the traveller mentions them or
# gives their ages. A family that gives only adult ages is not treated as one with children.
def _suited_types(group: str | None, description: str | None, ages: tuple[int, ...]) -> frozenset[str]:
    suited = _GROUP_TYPES.get(group, frozenset())
    description = description or ""
    if any(age < _ADULT_AGE for age in ages) or _CHILDREN.search(_NO_CHILDREN.sub("", description)):
        return suited | _CHILD_TYPES
    if group == "family" and (ages or _NO_CHILDREN.search(description)):
        return frozenset()
    return suited


# Returns the recorded type of a sight that suits the group, or None when the data says nothing. The
# types of hotels and restaurants are too general to tell groups apart.
def group_type_match(
    candidate: dict[str, Any], recommendation_type: str, group: str | None,
    description: str | None, ages: tuple[int, ...],
) -> str | None:
    if recommendation_type != "attraction":
        return None
    suited = _suited_types(group, description, ages)
    for category in candidate.get("categories") or []:
        name = category.get("name") if isinstance(category, dict) else None
        if isinstance(name, str) and (name in suited or ("Museum" in suited and name.endswith(" Museum"))):
            return name
    return None


# Returns the points for a sight that suits the group. They are lower when the traveller stated wishes
# or uses saved preferences, because those come first.
def group_points(request: RecommendationRequest) -> float:
    wishes = request.place_preferences or request.custom_constraints or request.usual_preferences
    return _GROUP_POINTS_BESIDE_WISHES if wishes else _GROUP_POINTS
