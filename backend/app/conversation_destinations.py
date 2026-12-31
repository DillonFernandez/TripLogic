"""Keeps a trip to the covered destinations and chooses the destination of its photo."""

import re
from dataclasses import dataclass

from app.conversation_context_requirements import refresh_missing_fields
from app.conversation_extraction_models import ConversationInterpretation
from app.conversation_location_verifier import LocationResolutionStatus, resolve_sri_lankan_location
from app.conversation_models import (
    FixedTravelPlace, FixedTravelPlaceRole, TravelContext, TravelContextStage, TravelLocation, TravelLocationSource,
    TravelRequestGroup, TravelRequestKind,
)
from app.conversation_preference_rules import known_for_sentence
from app.supported_destinations import (
    Destination, alternatives_for, covering_destination, describe_alternative, destination_misspelled, destination_named,
    activities_in, destinations_in, has_name, image_key, mentioned_themes, offers_destinations, popular_destinations,
    suits_activity,
)

_STOP_ROLES = {FixedTravelPlaceRole.REQUIRED_STOP, FixedTravelPlaceRole.OVERNIGHT_STOP}
_TRANSIT = "Transit point"
_ON_THE_WAY = "Stop on the way"
ORDERED_STOPS = {_TRANSIT, _ON_THE_WAY}
_PASSES = r"(?:via|through|by way of|pass(?:ing)? by|transit(?:ing)? (?:in|at)|chang(?:e|ing) (?:trains?|buses|bus) (?:in|at))"
_STOPS = r"(?:stop(?:ping|s|overs?)?(?: off| over| by)? (?:at|in)|stop(?:ping)? by)"
_NOT_PASSING = re.compile(r"\b(?:not?|don'?t|without|avoid\w*|skip\w*|remove|drop|instead of|rather than)\b[^,.;!?]*$", re.I)
_NEXT_NAME = r"(?:\s*,\s*(?:and\s+|then\s+)?|\s+(?:and then|and|then)\s+|\s*&\s*)"
MAXIMUM_NEW_STOPS = 5
_DECLINES = re.compile(r"^(?:no|nope|nah|none|neither|skip|leave|drop|remove|forget|without|just|only)\b", re.I)


@dataclass(frozen=True, slots=True)
class UncoveredPlace:
    location: TravelLocation
    alternatives: tuple[Destination, ...]

    # Names the place as the traveller wrote it.
    @property
    def name(self) -> str:
        if self.location.source is TravelLocationSource.CURRENT:
            return "your current area"
        return re.sub(r"\s+\([\d., ]+\)$", "", self.location.display_name.split(",")[0]).strip()


# Takes foreign places out of the trip details and asks for a Sri Lankan town instead, so that they are
# never matched to a local place with a similar name. Only names in the latest message count.
def without_foreign_places(interpretation: ConversationInterpretation, message: str) -> ConversationInterpretation:
    text = message.casefold()
    names = [name for name in interpretation.foreign_place_texts if name.casefold() in text and destination_named(name) is None]
    if not names:
        return interpretation

    def is_foreign(value: str | None) -> bool:
        return value is not None and any(re.search(rf"\b{re.escape(name)}\b", value, re.I) for name in names)

    patch, changes = interpretation.context_patch, {}
    for field in ("starting_location", "final_ending_location"):
        location = getattr(patch, field)
        if location is not None and is_foreign(location.search_text):
            changes[field] = None
    if patch.required_stop_names:
        changes["required_stop_names"] = [name for name in patch.required_stop_names if not is_foreign(name)] or None
    if patch.request_groups is not None:
        changes["request_groups"] = patch.request_groups.model_copy(update={"groups": [
            group.model_copy(update={"search_location_text": None}) if is_foreign(group.search_location_text) else group
            for group in patch.request_groups.groups
        ]})
    question = (f"Trip Logic only covers places in Sri Lanka. Which Sri Lankan town should I use instead of "
                f"{' and '.join(name[:40] for name in names[:2])}?")
    return interpretation.model_copy(update={
        "context_patch": patch.model_copy(update=changes), "uncertainties": [question], "weather_query": None,
        "assistant_reply": None, "proposed_next_question": None, "suggested_travel_mode": None,
        "unsupported_destination_texts": [name for name in interpretation.unsupported_destination_texts if not is_foreign(name)],
    })


# Recommends where to go for an activity when the traveller has not chosen a town yet, such as "I want
# to go surfing in Sri Lanka". A start that is known for it is enough.
def destination_question(message: str, context: TravelContext) -> str | None:
    activities = activities_in(message)
    groups = [group for group in context.request_groups if group.kind is TravelRequestKind.ATTRACTION]
    if (not activities or destinations_in(message) or any(group.search_location is not None for group in groups)
            or context.booked_planning_base is not None or any(_is_visited(place) for place in context.fixed_places)
            or len(groups) > len(activities) or not groups and context.request_groups):
        return None
    start = covering_destination(context.starting_location) if context.starting_location is not None else None
    if start is not None and all(suits_activity(start, activity) for activity in activities):
        return None
    lines = [known_for_sentence(activity, popular_destinations(activity)) for activity in activities[:3]]
    several = len({place.key for activity in activities[:3] for place in popular_destinations(activity)}) > 1
    return f"{' '.join(lines)} Would you like me to plan a trip to {'one of them' if several else 'it'}?"


# Adds covered places that the message passes through or stops at when the AI left them out, so that no
# requested stop is lost without a word. Places it already used in another role are not repeated.
def with_places_on_the_way(interpretation: ConversationInterpretation, message: str) -> ConversationInterpretation:
    patch = interpretation.context_patch
    if not patch.model_dump(exclude_none=True):
        return interpretation
    used = [item.search_text for item in (patch.starting_location, patch.final_ending_location) if item is not None]
    used += [group.search_location_text for group in (patch.request_groups.groups if patch.request_groups else ())]
    known = {place.key for name in (*used, *(patch.required_stop_names or [])) if name
             and (place := destination_named(name, wider=True)) is not None}
    missing = []
    for match in re.finditer(rf"\b(?:{_PASSES}|{_STOPS})\s+", message, re.I):
        if _NOT_PASSING.search(message[:match.start()]):
            continue
        for part in re.split(_NEXT_NAME, re.split(r"[.;!?\n]", message[match.end():])[0], flags=re.I):
            words = part.split()[:4]
            found = next(((name, place) for size in range(len(words), 0, -1)
                          if (place := destination_named(name := " ".join(words[:size]), wider=True)) is not None), None)
            if found is None:
                break
            if found[1].key not in known:
                known.add(found[1].key)
                missing.append(found[0])
            if len(found[0].split()) < len(part.split()):
                break
    if not missing:
        return interpretation
    text = message.casefold()
    names = sorted([*(patch.required_stop_names or []), *missing],
                   key=lambda name: at if (at := text.find(name.casefold())) >= 0 else len(text))
    return interpretation.model_copy(update={"context_patch": patch.model_copy(update={"required_stop_names": names})})


# Keeps the first five new required stops of a message and returns the names of the others.
def limit_required_stops(
    interpretation: ConversationInterpretation, context: TravelContext, message: str,
) -> tuple[ConversationInterpretation, list[str]]:
    patch, text = interpretation.context_patch, message.casefold()
    known = {place.name.casefold() for place in context.fixed_places if place.role is FixedTravelPlaceRole.REQUIRED_STOP}
    new = [name for name in dict.fromkeys(patch.required_stop_names or []) if name.casefold() not in known]
    if len(new) <= MAXIMUM_NEW_STOPS:
        return interpretation, []
    patch = patch.model_copy(update={"required_stop_names": new[:MAXIMUM_NEW_STOPS]})
    return (interpretation.model_copy(update={"context_patch": patch}),
            [name for name in new[MAXIMUM_NEW_STOPS:] if name.casefold() in text])


# Names the required stops that were left out and says how to include them. Says nothing when the kept
# stops did not reach the trip either.
def left_out_stops_notice(left_out: list[str], context: TravelContext) -> str | None:
    if not left_out or not any(place.role is FixedTravelPlaceRole.REQUIRED_STOP for place in context.fixed_places):
        return None
    names = " and ".join(filter(None, [", ".join(name[:60] for name in left_out[:-1]), left_out[-1][:60]]))
    if context.trip_start_date is not None and context.trip_start_date == context.trip_end_date:
        return (f"A one-day trip can have up to {MAXIMUM_NEW_STOPS} stops, so I left out {names}. "
                "You could add more days or plan a separate trip for the rest.")
    return (f"I can add up to {MAXIMUM_NEW_STOPS} required stops from one message, so I left out {names}. "
            "Send them in another message to add them, or plan a separate trip for them.")


# Tells whether the traveller plans to visit this place. A start, an end, a booked hotel or a town on
# the way is only somewhere to leave from, arrive at or pass through.
def _is_visited(place: FixedTravelPlace) -> bool:
    return place.role in _STOP_ROLES and place.notes != _TRANSIT


# Marks a stop as a transit point when the message only travels through it, such as "via Kilinochchi",
# and other stops on the way, because these keep the order in which they were given.
def _with_transit(place: FixedTravelPlace, message: str) -> FixedTravelPlace:
    name = re.escape(place.name.split(",")[0].strip())
    if place.role is not FixedTravelPlaceRole.REQUIRED_STOP or place.notes is not None:
        return place
    earlier = rf"(?:(?:(?!\b(?:to|in|at|with|for|from|on)\b)[\w'’ ]){{2,40}}?{_NEXT_NAME}){{0,5}}"
    note = next((note for verb, note in ((_PASSES, _TRANSIT), (_STOPS, _ON_THE_WAY))
                 if re.search(rf"\b{verb}\s+{earlier}{name}\b", message, re.I)), None)
    return place.model_copy(update={"notes": note}) if note else place


# Returns the area of a search. Without one of its own, it uses the start or the booked hotel. A
# covered hotel comes first when the start is only a place to leave from.
def _search_area(context: TravelContext, group: TravelRequestGroup) -> TravelLocation | None:
    if group.search_location is not None:
        return group.search_location
    start, base = context.starting_location, context.verified_booked_base
    if base is not None and (start is None or start.is_route_ready and covering_destination(start) is None
                             and covering_destination(base.location) is not None):
        return base.location
    return start


# Lists the places the traveller plans to visit, searches first and in the order they were given.
def _visited_locations(context: TravelContext) -> list[TravelLocation]:
    areas = [_search_area(context, group) for group in context.request_groups]
    return [location for location in (
        *areas, *(place.location for place in context.fixed_places if _is_visited(place)),
    ) if location is not None]


# Settles a name that the usual lookup left open. It finds a covered destination by its spelling or
# picks the covered one of several places with the same name. When none of them is covered, the first
# one is enough to say so, but a start or end still has to be chosen by the traveller.
def settled_choice(name: str, candidates: tuple[TravelLocation, ...], *, visited: bool) -> TravelLocation | None:
    named = [choice for choice in candidates if has_name(choice, name)]
    if not named:
        place = destination_named(name, wider=True) or destination_misspelled(name)
        return place.location if place is not None else None
    if not visited:
        return None
    covered = {place.key: choice for choice in named if (place := covering_destination(choice)) is not None}
    if not covered:
        return named[0]
    return next(iter(covered.values())) if len(covered) == 1 else None


# Marks every planned place outside the covered destinations, so nothing is searched there until
# the traveller has chosen another one. The supported parts of the trip stay as they are.
def hold_uncovered_places(context: TravelContext, message: str) -> tuple[TravelContext, list[UncoveredPlace]]:
    context = context.model_copy(update={"fixed_places": [_with_transit(place, message) for place in context.fixed_places]})
    planned = frozenset(place.key for location in _visited_locations(context)
                        if location.is_route_ready and (place := covering_destination(location)) is not None)
    held: list[UncoveredPlace] = []

    # Returns the location with its alternatives, or None when it needs no change. New interests in the
    # message lead to new alternatives.
    def hold(location: TravelLocation | None, interests: str) -> TravelLocation | None:
        if location is None:
            return None
        if offers_destinations(location) and not mentioned_themes(message):
            choices = tuple(place for choice in location.verification_candidates
                            if (place := covering_destination(choice)) is not None)
            uncovered = UncoveredPlace(location, choices)
        elif offers_destinations(location) or location.is_route_ready and covering_destination(location) is None:
            uncovered = UncoveredPlace(location, tuple(alternatives_for(location, interests, planned=planned)))
        else:
            return None
        if not any(uncovered.name == other.name for other in held):
            held.append(uncovered)
        return location.model_copy(update={
            "verified": not uncovered.alternatives, "verification_candidates": [place.location for place in uncovered.alternatives],
        })

    groups, places = [], []
    for group in context.request_groups:
        interests = message if len(context.request_groups) == 1 and mentioned_themes(message) else " ".join(
            (group.query, *group.preferences, *context.preferences))
        area = _search_area(context, group)
        replaced = hold(area, interests)
        if replaced is None and group.search_location is None and area not in (None, context.starting_location):
            replaced = area
        groups.append(group if replaced is None else group.model_copy(update={"search_location": replaced}))
    for place in context.fixed_places:
        replaced = hold(place.location, " ".join((message, *context.preferences))) if _is_visited(place) else None
        places.append(place if replaced is None else place.model_copy(update={"location": replaced}))
    if not held:
        return (context if groups == context.request_groups else context.model_copy(update={"request_groups": groups})), []
    return refresh_missing_fields(TravelContext.model_validate(context.model_copy(update={
        "request_groups": groups, "fixed_places": places, "stage": TravelContextStage.COLLECTING,
        "is_confirmed": False, "confirmation_summary": None,
    }).model_dump(mode="python"))), held


# Looks up places the AI found to be outside the destination list. Only a real place in Sri Lanka
# that is truly not covered counts.
async def confirm_uncovered(names: list[str], message: str, context: TravelContext) -> list[UncoveredPlace]:
    ends = [context.starting_location, *(place.location for place in context.fixed_places if not _is_visited(place))]
    known = {location.display_name.split(",")[0].casefold() for location in ends if location is not None}
    planned = frozenset(place.key for location in _visited_locations(context)
                        if (place := covering_destination(location)) is not None)
    found: list[UncoveredPlace] = []
    for name in dict.fromkeys(names):
        if name.split(",")[0].strip().casefold() in known or destination_named(name, wider=True) is not None:
            continue
        resolution = await resolve_sri_lankan_location(name)
        choices = [resolution.location] if resolution.is_verified else list(resolution.candidate_locations)
        if (resolution.status is LocationResolutionStatus.NOT_FOUND or not choices
                or any(covering_destination(choice) is not None for choice in choices)):
            continue
        location = choices[0].model_copy(update={"display_name": name.split(",")[0].strip()})
        found.append(UncoveredPlace(location, tuple(alternatives_for(location, message, planned=planned))))
    return found


# Explains which places are not covered yet and offers the ones that fit instead. A traveller who
# turned all of them down is asked for another place. Kept places are named only when the trip
# itself holds the uncovered ones.
def coverage_message(
    uncovered: list[UncoveredPlace], context: TravelContext, *, ask: bool = True, planned: bool = True, declined: bool = False,
) -> str:
    names = " and ".join(place.name for place in uncovered)
    if declined:
        return (f"No problem. Which other place would you like instead of {names}? You can name a town, or tell me what you "
                "enjoy, such as beaches, wildlife, temples or hiking.")
    several = len(uncovered) > 1
    lines = [f"{names[0].upper()}{names[1:]} {'are' if several else 'is'} not covered by Trip Logic yet, "
             "but we are expanding our destination coverage."]
    for place in uncovered:
        if not place.alternatives:
            continue
        lines.append(f"Covered places that fit instead{f' of {place.name}' if several else ''}, with straight-line distances:")
        lines.extend(f"{number}. {describe_alternative(place.location, choice)}"
                     for number, choice in enumerate(place.alternatives, 1))
    kept = list(dict.fromkeys(place.name for location in _visited_locations(context)
                              if location.is_route_ready and (place := covering_destination(location)) is not None)) if planned else []
    if kept and ask:
        lines.append(f"I have kept {' and '.join(kept)} in your trip.")
    if ask:
        first = next((place for place in uncovered if place.alternatives), None)
        without = [place.name for place in uncovered if not place.alternatives]
        if first is None:
            lines.append(f"I do not have a covered place that clearly fits instead. What matters most to you, such as "
                         f"beaches, wildlife, temples or hiking{', or should I leave it out' if kept else ''}?")
        else:
            if without:
                lines.append(f"I found no close match for {' and '.join(without)}.")
            other = " or another one from the list" if len(first.alternatives) > 1 else ""
            lines.append(f"Would you like {first.alternatives[0].name}{other}"
                         f"{f' instead of {first.name}' if several else ' instead'}"
                         f"{', or should I leave it out' if kept else ''}?")
    return "\n".join(lines)


# Removes the sentences of a reply that talk about a place that is not covered.
def without_uncovered(reply: str | None, uncovered: list[UncoveredPlace]) -> str | None:
    names = [place.name.casefold() for place in uncovered]
    kept = [part for part in re.split(r"(?<=[.!?])\s+", reply or "") if not any(name in part.casefold() for name in names)]
    return " ".join(kept).strip() or None


# Finds the one offered destination that a short reply names, such as "ok let's do Mihintale".
def named_alternative(location: TravelLocation, text: str) -> TravelLocation | None:
    if not offers_destinations(location) or len(text.split()) > 8 or _DECLINES.match(text.strip()):
        return None
    named = destinations_in(text)
    offered = {choice.provider_place_id: choice for choice in location.verification_candidates}
    return offered.get(f"destination:{named[0].key}") if len(named) == 1 else None


# Tells whether a short reply turns down what was offered without naming something else.
def declines_offer(text: str) -> bool:
    return bool(_DECLINES.match(text.strip())) and len(text.split()) <= 8 and not destinations_in(text)


# Drops the uncovered parts when the traveller declines the alternatives. A trip with nothing else
# keeps them, so it does not lose what the traveller asked for.
def decline_alternatives(context: TravelContext, text: str) -> TravelContext | None:
    if not _DECLINES.match(text.strip()) or len(text.split()) > 8:
        return None

    # Tells whether a place is still waiting for another destination.
    def waits(location: TravelLocation | None) -> bool:
        return location is not None and (
            offers_destinations(location) or location.is_route_ready and covering_destination(location) is None)

    waiting = [location for location in _visited_locations(context) if waits(location)]
    named = {place.key for place in destinations_in(text)}
    offered = {place.key for location in waiting for choice in location.verification_candidates
               if (place := covering_destination(choice)) is not None}
    groups = [group for group in context.request_groups if not waits(group.search_location)]
    places = [place for place in context.fixed_places if not (_is_visited(place) and waits(place.location))]
    if not waiting or named & offered or not groups and not any(_is_visited(place) for place in places):
        return None
    return refresh_missing_fields(TravelContext.model_validate(context.model_copy(update={
        "request_groups": groups, "fixed_places": places, "stage": TravelContextStage.COLLECTING,
        "is_confirmed": False, "confirmation_summary": None,
    }).model_dump(mode="python")))


# Chooses the destination whose photo stands for the trip. The saved one stays while it is still
# planned, unless the traveller names a main destination. Otherwise it is the first planned one.
def with_destination_image(context: TravelContext, primary: str | None = None) -> TravelContext:
    planned = [image_key(location) for location in _visited_locations(context) if location.is_route_ready]
    main = destination_named(primary, wider=True) if primary else None
    if main is not None and main.key in planned:
        chosen = main.key
    elif not planned or context.destination_image in planned:
        chosen = context.destination_image
    else:
        chosen = planned[0]
    return context if chosen == context.destination_image else context.model_copy(update={"destination_image": chosen})
