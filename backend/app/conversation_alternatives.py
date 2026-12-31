"""Suggests alternatives from the results the traveller has already confirmed."""

from dataclasses import dataclass
from math import asin, cos, isfinite, radians, sin, sqrt
import re

from app.conversation_recommendation_pages import (
    PAGE_SIZE, _KIND, _terms, constraint_ranking_key, context_key, next_page, next_pages,
)
from app.conversation_selections import SelectionClarification, _available_results, _fits, _reference
from app.sri_lanka_boundary import is_supported_coordinate

_ALTERNATIVE = re.compile(
    r"^(?:please )?(?:(?:show|suggest|find|give)(?: me)? )?"
    r"(?:(?:some|any|more|other|better|different|practical|suitable) )*alternatives?"
    r"(?: (?:to|for) (.+))?$", re.I,
)
_NEARBY = re.compile(
    r"^(?:please )?(?:add|find|show|suggest|give)(?: me)? (?:another|one more|an extra) "
    r"(?:(quiet|peaceful|calm) )?((?:[\w-]+ ){0,2}?[\w-]+) (?:nearby|close by|near here)(?: (?:to|near) (.+))?$", re.I,
)
NEARBY_DISTANCE_KM = 2
FARTHEST_NEARBY_KM = 10
SAME_VENUE_DISTANCE_KM = 0.1
REFERENCE_QUESTION = "Which displayed place should I use as the reference? Please give its exact name."


@dataclass(frozen=True)
class AlternativeRequest:
    target: str | None
    nearby: bool = False
    quiet: bool = False
    kind: str = ""

    # Finds the searches that fit the wanted kind of place, using the search wording and the
    # interests as well as the type.
    def group_ids(self, context) -> list[str]:
        """The groups that hold the kind of place asked for. A quiet place usually means nature."""
        words = _terms(self.kind) - {"spot", "stop", "one"}
        if not words and self.quiet:
            quiet = [group.id for group in context.request_groups
                     if _terms(" ".join((group.query, *group.preferences))) & {"nature", "quiet", "peaceful", "park", "garden"}]
            return quiet or [group.id for group in context.request_groups if group.kind.value == "attraction"]
        return [group.id for group in context.request_groups if all(
            word in _terms(" ".join((group.query, *group.preferences, *group.cuisine_preferences)))
            or word not in {"temple", "nature"} and _KIND.get(word) == group.kind.value for word in words)]


# Recognises a request for an alternative or for another place nearby. It also joins a bare place
# name to the question that asked for the reference.
def alternative_request(text: str, recent_messages: tuple[str, ...] = ()) -> AlternativeRequest | None:
    text = text.strip().rstrip(".!")
    if match := _NEARBY.fullmatch(text):
        return AlternativeRequest(match[3], nearby=True, quiet=bool(match[1]), kind=match[2])
    if match := _ALTERNATIVE.fullmatch(text):
        return AlternativeRequest(match[1])
    if len(recent_messages) >= 2 and recent_messages[-1] == f"Assistant: {REFERENCE_QUESTION}":
        previous = recent_messages[-2].removeprefix("Traveller: ")
        pending = alternative_request(previous)
        reference = re.sub(r"^(?:near|for|to)\s+", "", text, flags=re.I)
        if pending and pending.target is None and re.fullmatch(r"[\w .’'-]{2,120}", reference):
            return AlternativeRequest(reference, nearby=pending.nearby, quiet=pending.quiet, kind=pending.kind)
    return None


# Returns the travel time only when it comes from OpenRouteService for the same travel mode, because
# other figures cannot be compared.
def _duration(place: dict, mode: str | None) -> float | None:
    route = place.get("route") or {}
    seconds = route.get("durationSeconds")
    if (mode and route.get("travelMode") == mode and route.get("available") is True
            and route.get("directedEstimateSource") == "OpenRouteService"
            and type(seconds) in (float, int) and isfinite(seconds) and seconds >= 0):
        return seconds
    return None


# Measures the straight distance between two places in kilometres.
def _nearby_km(a: dict, b: dict) -> float:
    lat_a, lat_b = radians(a["latitude"]), radians(b["latitude"])
    delta = radians(b["longitude"] - a["longitude"])
    arc = sin((lat_b - lat_a) / 2) ** 2 + cos(lat_a) * cos(lat_b) * sin(delta / 2) ** 2
    return 12742 * asin(sqrt(min(1, arc)))


# Tells whether two records are the same venue. Nearby records with the same distinctive name of
# several words should not be counted as separate suggestions.
def _same_venue(a: dict, b: dict) -> bool:
    normalized = [
        set(re.findall(r"[\w]+", place["name"].casefold())) - {"the", "of", "at", "and"}
        for place in (a, b)
    ]
    left, right = normalized
    return min(len(left), len(right)) >= 2 and (left <= right or right <= left) and _nearby_km(a, b) <= SAME_VENUE_DISTANCE_KM


# Rules out places that miss a requirement, conflict with the traveller's needs, take too long or do
# not suit the weather.
def _can_offer(place: dict, *, any_weather: bool = False) -> bool:
    return (is_supported_coordinate(place.get("latitude"), place.get("longitude"))
            and not any(item.get("strength") == "required" and item.get("status") != "met"
                        for item in place.get("constraintEvidence", []))
            and not any(item["status"] == "conflict" for item in place.get("suitabilityWarnings", []))
            and (place.get("route") or {}).get("timeFeasible") is not False
            and (any_weather or (place.get("weatherSuitability") or {}).get("status") != "unsuitable")
            and (place.get("venueAccessibility") or {}).get("status") != "unsuitable")


# Lists access features that the candidate supports and the earlier place lacks, but only with
# a dated source.
def _access_improvements(previous: dict, candidate: dict) -> list[str]:
    before = (previous.get("venueAccessibility") or {}).get("attributes", [])
    barriers = {item["attribute"] for item in before if item.get("status") in {"limited", "unsuitable"}}
    return [item["label"] for item in (candidate.get("venueAccessibility") or {}).get("attributes", [])
            if item.get("status") == "supported" and item["attribute"] in barriers
            and any(source.get("date") for source in item.get("sources", []))]


# Compares saved results with one place and offers the better ones without a new search. When there
# is no single place to compare with, the next ranked cards are the alternatives.
def offer_alternatives(request, context, state, groups, *, anchor_identity=None):
    if state.get("alternativeEvidenceKey") != context_key(context):
        return "The saved comparisons use earlier trip details. Please request fresh recommendations for the confirmed trip.", [], None
    if state.get("constraintRankingKey") != constraint_ranking_key(context):
        return "The saved results were ranked for earlier constraints. Please confirm fresh recommendations first.", [], None
    results = _available_results(state, groups)
    selected = {(group.id, identity) for group in context.request_groups for identity in group.selected_place_ids}
    if anchor_identity is not None:
        anchors = [result for result in results if (result.group_id, result.identity) == anchor_identity]
        if len(anchors) != 1:
            return "", [], None
        [anchor] = anchors
    elif request.target:
        try:
            [anchor] = _reference(request.target, results, context, require_latest=bool(state.get("hasPreviousResults")))
        except (SelectionClarification, ValueError) as error:
            if not request.nearby:
                text, pages, updated = next_page(request.target, context, state, groups)
                if pages:
                    return f"{text} Your choices are unchanged.", pages, updated
            return str(error) or REFERENCE_QUESTION, [], None
    else:
        chosen = [result for identity in reversed(context.selected_place_ids) for result in results
                  if result.identity == identity and (result.group_id, identity) in selected]
        shown = [result for result in results if result.displayed]
        if not request.nearby and len(chosen) != 1:
            text, pages, updated = next_pages([group.id for group in context.request_groups], context, state, groups)
            return f"{text} Your choices are unchanged.", pages, updated
        if not chosen and not shown:
            return REFERENCE_QUESTION, [], None
        anchor = (chosen or shown)[0]
    if not is_supported_coordinate(anchor.place.get("latitude"), anchor.place.get("longitude")):
        return "I could not verify the reference location. Which verified displayed place should I use?", [], None
    mode = context.travel_modes[0] if context.travel_modes else None
    reference_seconds = _duration(anchor.place, mode)
    previously_rejected = {identity for ids in state.get("rejectedResults", {}).values() for identity in ids}
    wanted = set(request.group_ids(context)) if request.nearby else {anchor.group_id}
    choices = []
    any_weather = request.nearby and not any(
        result.group_id in wanted and result.identity != anchor.identity and (result.group_id, result.identity) not in selected
        and _can_offer(result.place) for result in results)
    for result in results:
        if (result.group_id not in wanted or result.identity == anchor.identity
                or result.identity in previously_rejected or (result.group_id, result.identity) in selected
                or not _can_offer(result.place, any_weather=any_weather) or _same_venue(result.place, anchor.place)):
            continue
        seconds = _duration(result.place, mode)
        if request.nearby:
            distance = _nearby_km(anchor.place, result.place)
            if distance <= FARTHEST_NEARBY_KM:
                choices.append((distance, (
                    f"about {max(10, round(distance * 100) * 10)} m away from {anchor.name}" if distance < 1
                    else f"about {distance:.1f} km away from {anchor.name}"), result))
        else:
            reasons = []
            if seconds is not None and reference_seconds is not None and seconds < reference_seconds:
                reasons.append(
                    f"Estimated travel {seconds / 60:.1f} min versus {reference_seconds / 60:.1f} min "
                    f"for {anchor.name}, using the same start, end and travel mode"
                )
            access = _access_improvements(anchor.place, result.place)
            if access:
                reasons.append(f"Dated venue evidence supports {', '.join(access)}")
            if reasons:
                choices.append((seconds if seconds is not None else float("inf"), "; ".join(reasons), result))
    if request.quiet and (green := [item for item in choices if _fits(item[2].place, "nature")]):
        choices = green
    quiet = " I can't check how quiet a place is, so ask locally before you go." if request.quiet else ""
    if not choices and not request.nearby and anchor_identity is None:
        text, pages, updated = next_pages([anchor.group_id], context, state, groups)
        return (f"No saved option is clearly closer or more accessible than {anchor.name}. {text} "
                "Your choices are unchanged."), pages, updated
    if not choices and anchor_identity is not None:
        return (f"Look at the warning on the card for {anchor.name} before you go. "
                "I couldn't find a better option nearby in these results."), [], None
    if not choices:
        return (f"I couldn't find another suitable place near {anchor.name} in these results. Your choices are unchanged. "
                "Tell me what kind of place you'd like, such as parks or lakes, and I'll search for it."), [], None
    choices.sort(key=lambda item: (item[0], item[2].identity))
    comparison = []
    for choice in choices:
        if any(_same_venue(choice[2].place, previous[2].place) for previous in comparison):
            continue
        comparison.append(choice)
        if len(comparison) == (1 if request.nearby else PAGE_SIZE):
            break
    reasons = " ".join(f"{result.name}: {reason}." for _, reason, result in comparison)
    shown_group = comparison[0][2].group_id
    source = next(group for group in groups if group["requestGroupId"] == shown_group)
    page = {**source, "result": {**source["result"], "count": len(comparison),
            "topRecommendations": [result.place for _, _, result in comparison], "moreRecommendations": []}}
    shown = state.get("alternativeDisplays", {})
    identities = list(dict.fromkeys([*shown.get(shown_group, []), *(result.identity for _, _, result in comparison)]))
    updated = {**state, "alternativeDisplays": {**shown, shown_group: identities}}
    if request.nearby:
        [(distance, _, result)] = comparison
        lead = "" if distance <= NEARBY_DISTANCE_KM else f"Nothing saved is within {NEARBY_DISTANCE_KM} km, so this is the closest. "
        if (result.place.get("weatherSuitability") or {}).get("status") == "unsuitable":
            quiet = f" The weather may affect a visit there.{quiet}"
        return f"{lead}{reasons}{quiet} Would you like me to add {result.name}?", [page], updated
    return f"{reasons} Your choices are unchanged.{quiet}", [page], updated
