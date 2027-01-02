"""Applies the changes found in a message to the saved trip details."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy
from uuid import uuid4
from app.conversation_booked_base import apply_booked_base

from app.conversation_context_requirements import (
    refresh_missing_fields,
)
from app.conversation_extraction_models import (
    ConversationInterpretation,
    ConversationInterpretationAction,
    DateFieldPatch,
    ExtractedLocationSource,
    ExtractedRequestGroup,
    PatchOperation,
    RequestGroupReference,
    RequestGroupsPatch,
    StartingLocationPatch,
    TextFieldPatch,
    TextListPatch,
    TimeFieldPatch,
    TravelContextPatch,
    TravellerTypeFieldPatch,
)
from app.conversation_models import (
    ConversationDeviceLocation,
    FixedTravelPlace,
    FixedTravelPlaceRole,
    MAXIMUM_REQUEST_GROUPS,
    MAXIMUM_REQUESTED_RECOMMENDATIONS,
    TravelContext,
    TravelContextStage,
    TravelLocation,
    TravelLocationSource,
    TravelRequestGroup,
    TravelRequestKind,
    _unique_strings,
)
from app.sri_lanka_boundary import is_supported_coordinate
from app.conversation_trip_window import TIMING_FIELDS, booked_nights_end, booked_nights_start, resolve_timing_details
from app.conversation_time_parser import NUMBER_WORDS
from app.conversation_party import (
    PARTY_ISSUES,
    asks_for_headcount,
    correct_description_age,
    literal_ages,
    composition_without_quantities,
)
from app.conversation_decisions import (
    is_mode_advice, leaves_wheelchair, requests_wheelchair_mode, travel_choice,
)
from app.conversation_preference_rules import activity_presets
from app.conversation_scope import supported_preferences
from app.transport import allows_walking, clears_walking_limit, mentioned_modes, mode_is_mandatory, uses_wheelchair, walking_limit
from app.trip_constraints import ConstraintConflict, TripConstraint, update_constraints
from app.conversation_combined_requests import literal_combined_discovery, literal_duration_and_groups
from app.venue_accessibility import accessibility_attribute


class ContextPatchClarificationRequired(ValueError):
    """A patch cannot identify the traveller's intended change safely."""


_TEMPLE_AND_NATURE = ("temples", "nature")


# Splits temples and nature into two searches when the AI merged them into one, because the
# traveller asked for both. A targeted replacement keeps its own meaning.
def _separate_explicit_attraction_groups(
    patch: RequestGroupsPatch, message: str
) -> RequestGroupsPatch:
    text = _normalize_text_for_matching(message)
    if (
        patch.operation is not PatchOperation.ADD
        or not re.search(r"\btemples?\b", text)
        or not re.search(r"\bnature(?:\s+(?:places?|attractions?))?\b", text)
        or _contains_negative_scope_language(message)
    ):
        return patch

    groups = []
    for group in patch.groups:
        signals = activity_presets((group.query, *(group.preferences or [])))
        if group.kind is not TravelRequestKind.ATTRACTION or not all(
            item in signals for item in _TEMPLE_AND_NATURE
        ):
            groups.append(group)
            continue
        for item in _TEMPLE_AND_NATURE:
            noun = r"temples?" if item == "temples" else r"nature(?:\s+(?:places?|attractions?))?"
            count = re.search(rf"\b(\d{{1,5}}|one|two|three|four|five)\s+{noun}\b", text)
            quantity = None
            if count:
                word = count[1]
                quantity = int(word) if word.isdecimal() else ("one", "two", "three", "four", "five").index(word) + 1
            preferences = [
                preference for preference in group.preferences or []
                if not set(activity_presets((preference,))).intersection(_TEMPLE_AND_NATURE)
            ]
            groups.append(group.model_copy(update={
                "query": "nature places" if item == "nature" else item,
                "preferences": [item, *preferences],
                "requested_count": quantity,
            }))
    return patch.model_copy(update={"groups": groups})


# Simplifies text to lower-case letters, digits and hyphens, so patterns need only one spelling.
def _normalize_text_for_matching(text: str) -> str:
    normalized = text.casefold().replace("’", "'").replace("–", "-").replace("—", "-")
    normalized = normalized.replace("'", "")
    normalized = re.sub(r"[^a-z0-9\s-]", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


# Simplifies a place name for comparison but keeps letters of every language.
def _normalize_location_identity(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = re.sub(r"[^\w]+", " ", normalized, flags=re.UNICODE)
    return " ".join(normalized.split())


# Returns the search wording in a form that can be compared.
def _request_group_query_identity(group: TravelRequestGroup) -> str:
    return " ".join(group.query.casefold().split())


# Returns the names a search location is known by.
def _request_group_location_identities(
    group: TravelRequestGroup,
) -> set[str]:
    location = group.search_location

    if location is None:
        return set()

    identities = {
        _normalize_location_identity(value)
        for value in (location.display_name, location.locality_name)
        if isinstance(value, str) and value.strip()
    }
    identities.discard("")
    return identities


# Tells whether a search is about the named place.
def _request_group_matches_location_text(
    group: TravelRequestGroup,
    location_text: str,
) -> bool:
    normalized_target = _normalize_location_identity(location_text)
    return bool(
        normalized_target
        and normalized_target in _request_group_location_identities(group)
    )


# Tells whether two searches are about the same place.
def _request_group_locations_match(
    first: TravelRequestGroup,
    second: TravelRequestGroup,
) -> bool:
    first_identities = _request_group_location_identities(first)
    second_identities = _request_group_location_identities(second)
    return bool(
        first_identities
        and second_identities
        and first_identities & second_identities
    )


# Tells whether the message says who is travelling.
def _message_explicitly_mentions_party(
    traveller_message: str,
) -> bool:
    normalized = _normalize_text_for_matching(traveller_message)

    if not normalized:
        return False

    if re.search(
        r"\b(?:travellers?|travelers?|persons?|people|friends?|family|couple|partner|solo|colleagues?|coworkers?|business|children|adults?|kids?|grandparents?|aged?|years? old|gf|bf|girlfriend|boyfriend|wife|husband|hubby|wifey|fianc[eé]e?|mum|mom|dad|parents?|sons?|daughters?|sisters?|brothers?|cousins?|mates?|buddies|fam|squad|alone|myself|just me|honeymoon)\b",
        normalized,
    ):
        return True

    if re.search(r"\b(?:with|and)\s+my\b", normalized):
        return True

    if re.search(r"\bof us\b", normalized):
        return True

    return False


# Allows a change to the travellers only when the message is about them, so the AI cannot change
# them by mistake.
def _should_allow_party_patch(
    *,
    current_value: object,
    traveller_message: str,
    interpretation: ConversationInterpretation,
) -> bool:
    if current_value is None:
        return True

    if interpretation.action in {
        ConversationInterpretationAction.CORRECT_INFORMATION,
        ConversationInterpretationAction.MODIFY_CURRENT_TRIP,
    }:
        return True

    if _message_explicitly_mentions_party(traveller_message):
        return True

    raise ContextPatchClarificationRequired(
        "Did you mean to change the travel party? Please specify who is travelling "
        "and which party detail should change."
    )


# Finds the kinds of place the message names directly.
def _latest_explicit_request_scope_kinds(message: str) -> set[TravelRequestKind]:
    normalized = _normalize_text_for_matching(message)
    if not normalized:
        return set()

    kinds: set[TravelRequestKind] = set()

    if re.search(r"\b(?:restaurant|restaurants)\b", normalized):
        kinds.add(TravelRequestKind.RESTAURANT)

    if re.search(r"\b(?:attraction|attractions)\b", normalized) or _explicit_hike_request(message):
        kinds.add(TravelRequestKind.ATTRACTION)

    if re.search(r"\b(?:hotel|hotels)\b", normalized):
        kinds.add(TravelRequestKind.HOTEL)

    return kinds


_COUNTED_HIKE = re.compile(
    r"\b(?P<count>[1-9]\d*|one|two|three|a|an)\s+"
    r"(?P<activity>(?:(?:short|easy|scenic|guided|moderate|challenging)\s+)*"
    r"(?:hikes?|hiking trails?))\b",
    re.I,
)
_WHEELCHAIR_USER = re.compile(
    r"(?<!not )(?<!n't )(?<!no longer )\b(?:(?:am|is|are|'s|'m|who|father|mother|dad|mum|mom|grand\w+|gran|wife|husband|partner|friend|son|daughter)"
    r"(?: is)? in a|uses? a|using a|needs? a|has a|have a|with a) wheelchair\b(?![- ]accessib)", re.I,
)
WHEELCHAIR_NEED = "Wheelchair access"
_VENUES_TO_AVOID = re.compile(
    r"(?<!don't )(?<!do not )(?<!don’t )\bavoid(?:ing)?\s+((?:any\s+)?(?:places?|venues?|restaurants?|hotels?|spots?|bars?|caf[eé]s?)\s+"
    r"(?:that|which|who|where|with|serving|selling|playing|near|full of)\b[^.,;!?\n]*?)(?=\s+(?:and|but)\s|[.,;!?\n]|$)", re.I)
_COUNTED_RESORT = re.compile(r"\b(?:[1-9]\d*|one|two|three|a|an)\s+(resort)\s+hotels?\b", re.I)


# Finds a request such as "two easy hikes", unless it says to avoid them.
def _explicit_hike_request(message: str) -> re.Match[str] | None:
    match = _COUNTED_HIKE.search(message)
    if match and not re.search(r"\b(?:avoid|exclude|not|without)\s*$", message[:match.start()], re.I):
        return match
    return None


# Tells whether the message adds to the searches instead of replacing them.
def _contains_additive_scope_language(message: str) -> bool:
    normalized = _normalize_text_for_matching(message)
    if not normalized:
        return False

    additive_patterns = (
        r"\b(?:also|add|include|plus|as well)\b",
        r"\bkeep those and\b",
        r"\bkeep .* and .* show\b",
    )

    return any(re.search(pattern, normalized) for pattern in additive_patterns)


# Tells whether the message leaves out a kind of place or asks for one kind only.
def _contains_negative_scope_language(message: str) -> bool:
    normalized = _normalize_text_for_matching(message)
    if not normalized:
        return False

    negative_patterns = (
        r"\b(?:no|without|not)\s+(?:hotel|hotels|restaurant|restaurants|attraction|attractions)\b",
        r"\b(?:hotel|hotels|restaurant|restaurants|attraction|attractions)\s+(?:only|just)\b",
    )

    return any(re.search(pattern, normalized) for pattern in negative_patterns)


# Collects the distinctive words of the given texts and ignores a plural "s".
def _distinctive_words(*values: str | None) -> set[str]:
    return {word.removesuffix("s") for value in values if value for word in re.findall(r"\w+", value.casefold())
            if word not in _GENERIC_REQUEST_WORDS}


# Keeps only the kinds of place named in the latest message, unless it adds to the earlier ones. A
# search the AI just read from the message also stays when the message uses its own words for it, as
# "temples" in "temples and hotels". Words that only say where, as in "near the lake", do not count.
def _filter_request_groups_by_latest_explicit_scope(
    *,
    groups: list[dict],
    traveller_message: str,
    latest: set[tuple[TravelRequestKind, str]] = frozenset(),
) -> list[dict]:
    if not groups or not traveller_message:
        return groups

    normalized = _normalize_text_for_matching(traveller_message)
    if not normalized:
        return groups

    explicit_kinds = _latest_explicit_request_scope_kinds(normalized)
    if not explicit_kinds:
        return groups

    additive = _contains_additive_scope_language(normalized)
    negative_kinds = {
        (
            TravelRequestKind.HOTEL
            if re.search(r"\b(?:no|without|not)\s+hotels?\b", normalized)
            else None
        ),
        (
            TravelRequestKind.RESTAURANT
            if re.search(r"\b(?:no|without|not)\s+restaurants?\b", normalized)
            else None
        ),
        (
            TravelRequestKind.ATTRACTION
            if re.search(r"\b(?:no|without|not)\s+attractions?\b", normalized)
            else None
        ),
    }
    negative_kinds = {kind for kind in negative_kinds if kind is not None}

    parsed_groups = [TravelRequestGroup.model_validate(group) for group in groups]

    if additive:
        filtered = [
            group for group in parsed_groups if group.kind not in negative_kinds
        ]
        return [group.model_dump(mode="python") for group in filtered]

    if explicit_kinds & {group.kind for group in parsed_groups}:
        keep_kinds = explicit_kinds - negative_kinds
        said = _distinctive_words(re.sub(
            r"\b(?:near|nearby|close to|next to|beside|around|by|from|in|at)\b.*?(?=\band\b|[,.;!?\n]|$)",
            " ", traveller_message, flags=re.I))
        filtered = [
            group for group in parsed_groups
            if group.kind in keep_kinds
            or group.kind not in negative_kinds and (group.kind, group.query) in latest
            and said & (_distinctive_words(group.query) - _distinctive_words(
                group.search_location.display_name if group.search_location else None))
        ]

        if filtered:
            return [group.model_dump(mode="python") for group in filtered]

    if negative_kinds:
        filtered = [
            group for group in parsed_groups if group.kind not in negative_kinds
        ]
        return [group.model_dump(mode="python") for group in filtered]

    return groups


# Reads a number written directly before the kind of place, such as "5 hotels".
def _explicit_requested_count(
    message: str,
    kind: TravelRequestKind,
) -> int | None:
    normalized = _normalize_text_for_matching(message)
    kind_word = {
        TravelRequestKind.ATTRACTION: r"attractions?",
        TravelRequestKind.RESTAURANT: r"restaurants?",
        TravelRequestKind.HOTEL: r"hotels?",
    }[kind]
    match = re.search(rf"\b(\d+)\s+{kind_word}\b", normalized)

    if match is None:
        return None

    count = int(match.group(1))
    return (
        count
        if 1 <= count <= MAXIMUM_REQUESTED_RECOMMENDATIONS
        else None
    )


# Adds searches the traveller named but the AI left out, using the shared location when there
# is only one.
def _restore_omitted_explicit_scope_groups(
    *,
    groups: list[dict],
    traveller_message: str,
) -> list[dict]:
    if not groups or _contains_negative_scope_language(traveller_message):
        return groups

    explicit_kinds = _latest_explicit_request_scope_kinds(traveller_message)
    parsed_groups = [TravelRequestGroup.model_validate(group) for group in groups]
    present_kinds = {group.kind for group in parsed_groups}
    missing_kinds = explicit_kinds - present_kinds

    locations = [
        group.search_location
        for group in parsed_groups
        if group.search_location is not None
    ]
    location_identities = {
        tuple(sorted(_request_group_location_identities(group)))
        for group in parsed_groups
        if group.search_location is not None
    }
    shared_location = (
        locations[0].model_copy(deep=True)
        if locations and len(location_identities) == 1
        else None
    )
    query_by_kind = {
        TravelRequestKind.ATTRACTION: "attractions",
        TravelRequestKind.RESTAURANT: "restaurants",
        TravelRequestKind.HOTEL: "hotels",
    }

    hike = _explicit_hike_request(traveller_message)
    explicit_shared_location = re.search(
        r"\bfor all (?:three|groups|searches)\b", traveller_message, re.I
    )
    for kind in TravelRequestKind:
        if kind not in missing_kinds:
            continue

        hike_group = hike if kind is TravelRequestKind.ATTRACTION else None
        requested_count = _explicit_requested_count(traveller_message, kind)
        if hike_group:
            raw_count = hike_group["count"].casefold()
            if raw_count.isdecimal() and len(raw_count) <= 4:
                count = int(raw_count)
                requested_count = count if count <= MAXIMUM_REQUESTED_RECOMMENDATIONS else None
            else:
                requested_count = {"one": 1, "two": 2, "three": 3, "a": 1, "an": 1}.get(raw_count)
        parsed_groups.append(
            TravelRequestGroup(
                id=f"request-group-{uuid4().hex}",
                kind=kind,
                query=hike_group["activity"] if hike_group else query_by_kind[kind],
                preferences=[hike_group["activity"]] if hike_group else [],
                requested_count=requested_count,
                search_location=shared_location.model_copy(deep=True)
                if shared_location is not None and (not hike_group or explicit_shared_location)
                else None,
                required=True,
            )
        )

    resort = _COUNTED_RESORT.search(traveller_message)
    hotels = [group for group in parsed_groups if group.kind is TravelRequestKind.HOTEL]
    if resort and len(hotels) == 1 and not re.search(
        r"\b(?:avoid|exclude|not|without)\s*$", traveller_message[:resort.start()], re.I
    ):
        hotel = hotels[0]
        if not any(re.search(r"\bresort\b", value, re.I) for value in hotel.preferences):
            hotel.preferences = [resort[1], *hotel.preferences]

    return [group.model_dump(mode="python") for group in parsed_groups]


# Keeps the dates and times that fill a gap when another detail of the message needs a question, so
# "tomorrow from 25:00" still sets the day. Facts the trip already has never change here.
def _new_timing_only(patch: TravelContextPatch, current_context: TravelContext) -> TravelContextPatch | None:
    if current_context.is_confirmed:
        return None
    fields = {
        name: value for name in ("trip_start_date", "trip_end_date", "daily_start_time", "daily_end_time")
        if (value := getattr(patch, name)) is not None and value.value is not None
        and getattr(current_context, name) is None
    }
    return TravelContextPatch(**fields) if fields else None


# Saves the chosen way to travel and whether it is a rule. An unclear choice is kept as a question.
def _apply_travel_choice(data: dict, text: str, interpretation: ConversationInterpretation, before: TravelContext) -> None:
    mode, unclear = travel_choice(text, interpretation, before.unresolved_travel_mode)
    patch = interpretation.context_patch.travel_modes
    if unclear is not None:
        data.update(unresolved_travel_mode=unclear, stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
        return
    if mode == "walking" and before.travel_modes and allows_walking(text):
        mode = None
    if mode is not None:
        if data.get("travel_modes") != [mode]:
            data["travel_mode_required"] = False
        data.update(travel_modes=[mode], unresolved_travel_mode=None)
    elif patch is not None and patch.operation is PatchOperation.CLEAR:
        data.update(travel_modes=[], unresolved_travel_mode=None, travel_mode_required=False)
    elif before.unresolved_travel_mode is not None and patch is None:
        data["unresolved_travel_mode"] = None
    named = mentioned_modes(text)
    if data.get("travel_modes") and not is_mode_advice(text):
        required = mode_is_mandatory(text)
        if required is False or (required and named):
            data["travel_mode_required"] = required
        elif data["travel_modes"] == ["bus"] and "walking" in named:
            data["travel_mode_required"] = False


# Saves a wheelchair as an access need, whatever the way to travel, and how far the traveller wants to walk.
def _apply_wheelchair_and_walking(data: dict, text: str) -> None:
    needs = data.get("accessibility_needs") or []
    if leaves_wheelchair(text):
        needs = [need for need in needs if not uses_wheelchair([need])]
    elif (requests_wheelchair_mode(text) and not is_mode_advice(text) or _WHEELCHAIR_USER.search(text)) and not uses_wheelchair(needs):
        needs = [*needs, WHEELCHAIR_NEED]
    limit = None if is_mode_advice(text) else walking_limit(text)
    if limit is not None and limit.metres != 0:
        needs = [need for need in needs if walking_limit(need) is None]
    data["accessibility_needs"] = needs = [need for need in needs if not allows_walking(need)]
    data["preferences"] = [value for value in data.get("preferences") or [] if not allows_walking(value)]
    if clears_walking_limit(text) or (limit is not None and limit.metres == 0 and uses_wheelchair(needs)):
        data.update(walking_limit_metres=None, walking_limit_minutes=None)
    elif limit is not None:
        data.update(walking_limit_metres=limit.metres, walking_limit_minutes=limit.minutes)
        if limit.metres == 0 and data.get("travel_modes") == ["walking"]:
            data.update(travel_modes=[], unresolved_travel_mode=limit.wording)


# Removes a walking limit from the text, so it is not read as a limit on every journey too.
def _without_walking_limit(text: str) -> str:
    limit = walking_limit(text)
    return text.replace(limit.wording, " ") if limit is not None and limit.metres != 0 else text


# Applies everything the AI understood to a copy of the trip and checks the result. A duration
# replaces the old dates but keeps the first day and the daily times, and booked hotel nights count
# until checkout. Ages belong to the group they were given for. Travel mode is asked only when a
# route needs it, and any change withdraws the earlier confirmation, because it may name a place
# that is not verified yet.
def apply_conversation_interpretation(
    *,
    current_context: TravelContext,
    interpretation: ConversationInterpretation,
    traveller_message: str,
    device_location: ConversationDeviceLocation | None = None,
    confirmed_question: str | None = None,
) -> TravelContext:
    if interpretation.action is ConversationInterpretationAction.START_NEW_TRIP:
        context_data = TravelContext(
            schema_version=current_context.schema_version,
            revision=current_context.revision,
        ).model_dump(mode="python")
    else:
        context_data = deepcopy(current_context.model_dump(mode="python"))

    patch = interpretation.context_patch
    if (
        interpretation.action in {
            ConversationInterpretationAction.CORRECT_INFORMATION,
            ConversationInterpretationAction.MODIFY_CURRENT_TRIP,
        }
        and (interpretation.requires_clarification or interpretation.uncertainties)
    ):
        _, unresolved_mode = travel_choice(traveller_message, interpretation, current_context.unresolved_travel_mode)
        if unresolved_mode is not None:
            context_data.update(unresolved_travel_mode=unresolved_mode,
                stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None,
                uncertainties=list(interpretation.uncertainties))
            return refresh_missing_fields(TravelContext.model_validate(context_data))
        question = (next(iter(interpretation.uncertainties), None) or interpretation.proposed_next_question
                    or "Which details should I change? Please clarify the intended correction.")
        patch = _new_timing_only(patch, current_context)
        if patch is None:
            raise ContextPatchClarificationRequired(question)
        interpretation = interpretation.model_copy(update={"context_patch": patch, "uncertainties": [question[:200]]})

    base = current_context.verified_booked_base
    both_at_base = (
        base is not None
        and interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY
        and re.search(
            r"\b(?:start|starting) and (?:end|ending|finish|finishing) at "
            r"(?:the|my|our|that) (?:already[- ]?)?booked (?:hotel|accommodation)[.!?]?\s*$",
            traveller_message, re.I,
        )
    )
    if both_at_base:
        if current_context.starting_location is not None:
            context_data["starting_location"] = base.location.model_dump(mode="python")
    elif patch.starting_location is not None:
        starting_location = _apply_location_patch(
            current_value=context_data.get("starting_location"),
            patch=patch.starting_location,
            device_location=device_location,
        )
        context_data["starting_location"] = (
            starting_location.model_dump(mode="python") if starting_location is not None else None
        )

    if patch.booked_hotel_name is not None or patch.booked_hotel_stay is not None:
        context_data["fixed_places"] = apply_booked_base(context_data["fixed_places"],
            name=patch.booked_hotel_name, stay=patch.booked_hotel_stay)
        context_data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)

    if both_at_base:
        context_data["fixed_places"] = [
            {**place, "name": base.name, "location": base.location.model_dump(mode="python"), "confirmed": True}
            if place["role"] is FixedTravelPlaceRole.END_POINT else place
            for place in context_data["fixed_places"]
        ]
    elif patch.final_ending_location is not None:
        context_data["fixed_places"] = _apply_final_ending_location_patch(
            current_places=context_data.get("fixed_places", []),
            patch=patch.final_ending_location,
            device_location=device_location,
        )

    prior = current_context.model_dump(mode="python")
    if any(context_data[field] != prior[field] for field in ("starting_location", "fixed_places")):
        context_data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)

    if device_location is not None and any(
        item is not None and item.source is ExtractedLocationSource.CURRENT
        for item in (patch.starting_location, patch.final_ending_location)
    ):
        context_data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)

    if patch.required_stop_names:
        places = [FixedTravelPlace.model_validate(place) for place in context_data["fixed_places"]]
        known_names = {" ".join(place.name.casefold().split())
                       for place in places if place.role is FixedTravelPlaceRole.REQUIRED_STOP}
        supplied_text = " ".join(traveller_message.casefold().split())
        route = [name for name in patch.required_stop_names if _names_place(name, supplied_text)]
        lists_route = len(route) == len(patch.required_stop_names) and re.search(
            r"\b(?:via|through|pass(?:ing)? by|stop(?:ping|s|over)|on the way|en route|along the way|then|(?:from )?\w+ to [\w ]+ to \w+|visit|cover)\b|->|→", supplied_text,
        )
        if not lists_route and not re.search(r"\b(?:must|mandatory|required|fixed|definitely|make sure|stop at|stop in|have to|need to|gotta|got to|don'?t skip|can'?t miss|stop by)\b", supplied_text):
            raise ContextPatchClarificationRequired("Which places must stay in the route as fixed stops?")
        for name in patch.required_stop_names:
            key = " ".join(name.casefold().split())
            if not _names_place(name, supplied_text):
                raise ContextPatchClarificationRequired("Which exact Sri Lankan place must the route visit?")
            if key not in known_names:
                known_names.add(key)
                places.append(FixedTravelPlace(
                    id=f"required-stop-{uuid4().hex}", name=name, role=FixedTravelPlaceRole.REQUIRED_STOP,
                    location=TravelLocation(display_name=name, source=TravelLocationSource.SEARCHED),
                ))
                context_data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
        context_data["fixed_places"] = [place.model_dump(mode="python") for place in places]

    if patch.trip_start_date is not None:
        context_data["trip_start_date"] = _apply_scalar_patch(
            patch=patch.trip_start_date,
        )

    if patch.trip_end_date is not None:
        context_data["trip_end_date"] = _apply_scalar_patch(
            patch=patch.trip_end_date,
        )

    if patch.daily_start_time is not None:
        context_data["daily_start_time"] = _apply_scalar_patch(
            patch=patch.daily_start_time,
        )

    if patch.daily_end_time is not None:
        context_data["daily_end_time"] = _apply_scalar_patch(
            patch=patch.daily_end_time,
        )

    if patch.available_time_description is not None:
        context_data["available_time_description"] = _apply_scalar_patch(
            patch=patch.available_time_description,
        )

    compound = literal_duration_and_groups(traveller_message)
    if compound is not None:
        context_data["trip_end_date"] = None
        if compound[0] < 1:
            raise ContextPatchClarificationRequired("How many calendar days should the trip cover? Use one day or more.")

    timing_issues = resolve_timing_details(
        context_data,
        previous=(TravelContext().model_dump(mode="python") if interpretation.action is ConversationInterpretationAction.START_NEW_TRIP else current_context.model_dump(mode="python")),
        message=f"{traveller_message} ({confirmed_question})" if confirmed_question else traveller_message,
        finding_places=bool(context_data.get("request_groups") or patch.request_groups),
        asks_weather=interpretation.weather_query is not None,
        changed_fields={field for field in TIMING_FIELDS if getattr(patch, field) is not None},
        cleared_fields={field for field in TIMING_FIELDS if getattr(patch, field) is not None and getattr(patch, field).operation is PatchOperation.CLEAR},
    )
    start_date, end_date = context_data.get("trip_start_date"), context_data.get("trip_end_date")
    stay = next((place["notes"] for place in context_data["fixed_places"] if place["id"].startswith("booked-base-")), None)
    if start_date is None and end_date is None and patch.booked_hotel_stay is not None and booked_nights_end(
            first := booked_nights_start(stay) or booked_nights_start(traveller_message), stay):
        start_date = context_data["trip_start_date"] = first
    if (end_date is None or end_date == start_date) and (
        patch.booked_hotel_stay is not None or start_date != current_context.trip_start_date
    ) and not re.search(r"\b(?:one|single|same)[ -]day\b|\bday trip\b", traveller_message, re.I):
        end_date = booked_nights_end(start_date, stay) or end_date
        context_data["trip_end_date"] = end_date
    if start_date is not None and end_date is not None and end_date < start_date:
        raise ContextPatchClarificationRequired(
            "The end date would be before the start date. Which dates should I use?"
        )

    for field in ("traveller_type", "travel_party_description"):
        party_patch = getattr(patch, field)
        if party_patch is None:
            continue
        current_value = context_data.get(field)
        new_value = _apply_scalar_patch(patch=party_patch)
        if field == "travel_party_description" and new_value is not None:
            new_value = composition_without_quantities(new_value)
            if new_value is None:
                continue
        if new_value != current_value and _should_allow_party_patch(
            current_value=current_value,
            traveller_message=traveller_message,
            interpretation=interpretation,
        ):
            context_data[field] = new_value

    previous_party_issue = next(
        (issue for issue in context_data["uncertainties"] if issue.startswith(PARTY_ISSUES)), None
    )
    ages, age_issue = literal_ages(traveller_message, context_data["traveller_ages"])
    if (current_context.traveller_type is not None
            and context_data["traveller_type"] != current_context.traveller_type):
        if ages == current_context.traveller_ages:
            ages = []
        if context_data["travel_party_description"] == current_context.travel_party_description:
            context_data["travel_party_description"] = None
    context_data["traveller_ages"] = ages

    _apply_travel_choice(context_data, traveller_message, interpretation, current_context)

    if patch.request_groups is not None:
        group_patch = _separate_explicit_attraction_groups(patch.request_groups, traveller_message)
        if any(
            (group.requested_count or 0) > MAXIMUM_REQUESTED_RECOMMENDATIONS
            for group in group_patch.groups
        ):
            raise ContextPatchClarificationRequired(
                f"Trip Logic can rank up to {MAXIMUM_REQUESTED_RECOMMENDATIONS} results per item. "
                "What smaller result count should I use?"
            )
        replace_scope = (
            patch.request_groups.operation is PatchOperation.REPLACE
            and interpretation.action not in {
                ConversationInterpretationAction.CORRECT_INFORMATION,
                ConversationInterpretationAction.MODIFY_CURRENT_TRIP,
            }
            and all(
                target.kind is not None
                and target.ordinal is None
                and target.query is None
                and target.search_location_text is None
                for target in patch.request_groups.targets
            )
        )
        context_data["request_groups"] = _apply_request_groups_patch(
            current_groups=context_data.get(
                "request_groups",
                [],
            ),
            patch=group_patch,
            replace_scope=replace_scope,
            correction_text=traveller_message if interpretation.action in {
                ConversationInterpretationAction.CORRECT_INFORMATION,
                ConversationInterpretationAction.MODIFY_CURRENT_TRIP,
            } else None,
        )
        if (
            interpretation.action
            not in {
                ConversationInterpretationAction.CORRECT_INFORMATION,
                ConversationInterpretationAction.MODIFY_CURRENT_TRIP,
            }
            and current_context.stage
            is not TravelContextStage.AWAITING_CONFIRMATION
            and (
                interpretation.action
                is ConversationInterpretationAction.START_NEW_TRIP
                or replace_scope
                or (
                    not current_context.request_groups
                    and (
                        _explicit_hike_request(traveller_message) is not None
                        or _COUNTED_RESORT.search(traveller_message) is not None
                    )
                )
            )
        ):
            context_data["request_groups"] = (
                _filter_request_groups_by_latest_explicit_scope(
                    groups=context_data.get("request_groups", []),
                    traveller_message=traveller_message,
                    latest={(group.kind, group.query) for group in map(_create_request_group, group_patch.groups)},
                )
            )
            context_data["request_groups"] = (
                _restore_omitted_explicit_scope_groups(
                    groups=context_data.get("request_groups", []),
                    traveller_message=traveller_message,
                )
            )

    if compound is not None:
        existing = [TravelRequestGroup.model_validate(group) for group in context_data["request_groups"]]
        kept = [
            group for group in existing
            if not (group.kind is TravelRequestKind.RESTAURANT
                    and (re.fullmatch(r"seafood(?: restaurants?)?", _request_group_query_identity(group))
                         or {item.casefold() for item in group.cuisine_preferences} == {"seafood"}))
        ]
        nature = _create_request_group(ExtractedRequestGroup.model_validate({
            "kind": "attraction", "query": "nature places", "preferences": ["nature"],
        }))
        context_data["request_groups"] = [
            group.model_dump(mode="python") for group in _merge_request_groups(kept, [nature])
        ]
        context_data["selected_place_ids"] = list(dict.fromkeys(
            identity for group in context_data["request_groups"] for identity in group["selected_place_ids"]
        ))

    _share_current_location(context_data["request_groups"], current_context)

    if len(context_data["request_groups"]) > MAXIMUM_REQUEST_GROUPS:
        raise ContextPatchClarificationRequired(
            f"Trip Logic can keep up to {MAXIMUM_REQUEST_GROUPS} recommendation groups in one trip. "
            f"Which {MAXIMUM_REQUEST_GROUPS} groups should I keep?"
        )

    if patch.preferences is not None:
        context_data["preferences"] = _apply_text_list_patch(
            current_values=context_data.get("preferences", []),
            patch=patch.preferences,
        )

    if patch.accessibility_needs is not None:
        context_data["accessibility_needs"] = _apply_text_list_patch(
            current_values=context_data.get(
                "accessibility_needs",
                [],
            ),
            patch=patch.accessibility_needs,
        )

    _apply_wheelchair_and_walking(context_data, traveller_message)

    if patch.avoidances is not None:
        context_data["avoidances"] = _apply_text_list_patch(
            current_values=context_data.get("avoidances", []),
            patch=patch.avoidances,
        )

    if avoided := _VENUES_TO_AVOID.search(traveller_message):
        kept = " ".join(avoided[1].split()).strip(" .")
        current = context_data.get("avoidances") or []
        if len(kept) <= 100 and not any(kept.casefold() in value.casefold() or value.casefold() in kept.casefold() for value in current):
            context_data["avoidances"] = [*current, kept]
        for group in context_data.get("request_groups") or []:
            group["food_avoidances"] = [value for value in group.get("food_avoidances") or []
                                        if value.casefold() not in kept.casefold() or " " not in value]

    try:
        custom = update_constraints(
            [] if interpretation.action is ConversationInterpretationAction.START_NEW_TRIP else current_context.custom_constraints,
            _without_walking_limit(traveller_message),
            [quote for quote in patch.custom_constraint_quotes or [] if walking_limit(quote) is None],
            hotel_is_origin=current_context.starting_location is None and base is not None,
        )
    except ConstraintConflict as error:
        raise ContextPatchClarificationRequired(str(error)) from error
    combined = literal_combined_discovery(traveller_message)
    if (combined and combined[1]) or (compound and compound[1]):
        quiet = re.search(r"quiet(?: in nature| nature places?)", traveller_message, re.I)
        if quiet:
            preference = TripConstraint(kind="unverified", scope="attraction", strength="preferred",
                                        value="quiet nature places", wording=quiet[0])
            if not any(item.key == preference.key for item in custom):
                custom.append(preference)
    scoped_attributes = {item.value for item in custom if item.kind == "venueAccess"}
    previously_scoped = {item.value for item in current_context.custom_constraints if item.kind == "venueAccess"}
    context_data["accessibility_needs"] = [
        value for value in context_data.get("accessibility_needs", [])
        if accessibility_attribute(value) not in scoped_attributes | previously_scoped
        or value in current_context.accessibility_needs or (value == WHEELCHAIR_NEED and requests_wheelchair_mode(traveller_message))
    ]
    if custom:
        context_data["custom_constraints"] = [item.model_dump(mode="python") for item in custom]
    else:
        context_data.pop("custom_constraints", None)

    party_issue = age_issue
    if previous_party_issue and patch.travel_party_description is None and ages == current_context.traveller_ages:
        party_issue = party_issue or previous_party_issue

    if context_data["travel_party_description"] and context_data["traveller_ages"] != current_context.traveller_ages:
        context_data["travel_party_description"] = correct_description_age(
            context_data["travel_party_description"], traveller_message,
        )

    issues = [*(issue for issue in interpretation.uncertainties if not asks_for_headcount(issue)
                and not (context_data.get("travel_modes") and re.search(r"\b(?:walking|route mode|travel mode|transport)\b", issue, re.I))),
              *timing_issues]
    if party_issue:
        issues.insert(0, party_issue)
    context_data["uncertainties"] = list(dict.fromkeys(issues))
    context_data["missing_fields"] = []

    if interpretation.action is ConversationInterpretationAction.REQUEST_ITINERARY:
        context_data["requires_complete_itinerary"] = True

    if (
        context_data["uncertainties"]
        or context_data["request_groups"] != prior["request_groups"]
        or timing_issues
        or context_data["requires_complete_itinerary"] != current_context.requires_complete_itinerary
        or any(context_data.get(field) != getattr(current_context, field) for field in TIMING_FIELDS)
    ):
        context_data.update(stage=TravelContextStage.COLLECTING, is_confirmed=False, confirmation_summary=None)
    context_data = TravelContext.model_validate(context_data).model_dump(mode="python")
    derived_fields = {
        "stage",
        "is_confirmed",
        "confirmation_summary",
        "allow_overlong_route",
        "missing_fields",
        "uncertainties",
        "destination_image",
    }
    changed = (
        party_issue is not None
        or interpretation.action is ConversationInterpretationAction.START_NEW_TRIP
        or {
            key: value
            for key, value in context_data.items()
            if key not in derived_fields
        } != current_context.model_dump(mode="python", exclude=derived_fields)
    )
    if changed:
        context_data["stage"] = TravelContextStage.COLLECTING
        context_data["is_confirmed"] = False
        context_data["confirmation_summary"] = None
        context_data["allow_overlong_route"] = False

    updated_context = TravelContext.model_validate(context_data)

    return refresh_missing_fields(updated_context)


# Fills in the traveller's own location for later searches that name no other area.
def _share_current_location(groups: list[dict], before: TravelContext) -> None:
    """A later request in a chat about places near the traveller uses that same location."""
    areas = [group.search_location for group in before.request_groups if group.search_location is not None]
    if not areas or any(area.source is not TravelLocationSource.CURRENT for area in areas):
        return
    for group in groups:
        area = group.get("search_location")
        if area is None or not area.get("verified") and re.fullmatch(
                r"(?:my |our |the )?(?:approximate )?(?:current )?(?:location|area)|nearby|here|near me", (area.get("display_name") or "").strip(), re.I):
            group["search_location"] = areas[0].model_dump(mode="python")


# Returns the new value of a single field, or nothing when it is cleared.
def _apply_scalar_patch(
    *,
    patch: (
        TextFieldPatch
        | DateFieldPatch
        | TimeFieldPatch
        | TravellerTypeFieldPatch
    ),
) -> object:
    if patch.operation is PatchOperation.CLEAR:
        return None

    return patch.value


# Sets or clears a location. The same place keeps its verified details, and a new one waits
# to be verified.
def _apply_location_patch(
    *,
    current_value: object,
    patch: StartingLocationPatch,
    device_location: ConversationDeviceLocation | None,
) -> TravelLocation | None:
    if patch.operation is PatchOperation.CLEAR:
        return None

    if patch.source in {ExtractedLocationSource.SEARCHED, ExtractedLocationSource.VENUE}:
        source = TravelLocationSource.FIXED_PLACE if patch.source is ExtractedLocationSource.VENUE else TravelLocationSource.SEARCHED
        if current_value is not None:
            existing = TravelLocation.model_validate(current_value)
            if existing.source is source and _normalize_location_identity(existing.display_name) == (
                _normalize_location_identity(patch.search_text or "")
            ):
                return existing
        return TravelLocation(
            display_name=patch.search_text or "Unknown location",
            source=source,
            verified=False,
        )

    if device_location is not None:
        return current_device_location(device_location)

    return TravelLocation(
        display_name="Current location",
        source=TravelLocationSource.CURRENT,
        verified=False,
    )


# Turns the phone's position into a location, which counts as verified only inside Sri Lanka. An
# approximate position must say how rough it is.
def current_device_location(device_location: ConversationDeviceLocation) -> TravelLocation:
    supported = (device_location.approximate is not True or device_location.accuracy_metres is not None) and is_supported_coordinate(
        device_location.latitude, device_location.longitude,
        uncertainty_metres=device_location.accuracy_metres or 0,
    )
    return TravelLocation(
        display_name="Approximate current location" if device_location.approximate else "Current location",
        source=TravelLocationSource.CURRENT,
        latitude=device_location.latitude,
        longitude=device_location.longitude,
        verified=supported,
        country_code="LK" if supported else None,
        gps_accuracy_metres=device_location.accuracy_metres,
        gps_captured_at=device_location.captured_at,
        gps_approximate=device_location.approximate,
    )


# Sets or removes the place where the trip ends and leaves all other fixed places alone.
def _apply_final_ending_location_patch(
    *,
    current_places: list[dict],
    patch: StartingLocationPatch,
    device_location: ConversationDeviceLocation | None,
) -> list[dict]:
    places = [FixedTravelPlace.model_validate(place) for place in current_places]

    retained_places = [
        place
        for place in places
        if place.role is not FixedTravelPlaceRole.END_POINT
    ]

    if patch.operation is PatchOperation.CLEAR:
        return [place.model_dump(mode="python") for place in retained_places]

    existing_end_point = next(
        (
            place
            for place in places
            if place.role is FixedTravelPlaceRole.END_POINT
        ),
        None,
    )

    location = _apply_location_patch(
        current_value=(
            existing_end_point.location.model_dump(mode="python")
            if existing_end_point is not None
            else None
        ),
        patch=patch,
        device_location=device_location,
    )

    if location is None:
        return [place.model_dump(mode="python") for place in retained_places]

    end_point = FixedTravelPlace(
        id=(
            existing_end_point.id
            if existing_end_point is not None
            else f"final-end-{uuid4().hex}"
        ),
        name=location.display_name,
        role=FixedTravelPlaceRole.END_POINT,
        location=location,
        notes=existing_end_point.notes if existing_end_point is not None else None,
        confirmed=True,
    )

    if existing_end_point is not None:
        if existing_end_point.location == location:
            end_point = existing_end_point
        return [
            (end_point if place.id == existing_end_point.id else place).model_dump(mode="python")
            for place in places
        ]

    return [
        *[place.model_dump(mode="python") for place in retained_places],
        end_point.model_dump(mode="python"),
    ]


# Adds, replaces or removes values in a list of preferences, ignoring ones the app does not support.
def _apply_text_list_patch(
    *,
    current_values: list[str],
    patch: TextListPatch,
) -> list[str]:
    values = list(current_values)

    if patch.operation is PatchOperation.CLEAR:
        return []

    supported = supported_preferences(patch.values)
    if not supported:
        return values

    if patch.operation is PatchOperation.REPLACE:
        return _unique_strings(supported)

    if patch.operation is PatchOperation.ADD:
        return _unique_strings([*values, *supported])

    remove_values = {value.casefold() for value in supported}

    return [value for value in values if value.casefold() not in remove_values]


# Adds, replaces or removes searches. "Hiking and good coffee" refines one search and adds another.
# A correction replaces its targets in order, never merging it into a similar search or reordering
# the others, while a new request may change how many there are.
def _apply_request_groups_patch(
    *,
    current_groups: list[dict],
    patch: RequestGroupsPatch,
    replace_scope: bool = False,
    correction_text: str | None = None,
) -> list[dict]:
    groups = [TravelRequestGroup.model_validate(group) for group in current_groups]

    if patch.operation is PatchOperation.CLEAR:
        return []

    if patch.operation is PatchOperation.ADD:
        additions = [_create_request_group(group) for group in patch.groups]
        if correction_text and len(additions) == 1:
            addition = additions[0]
            if (index := _literal_count_target(groups, addition, correction_text)) is not None:
                groups[index] = groups[index].model_copy(update={"requested_count": addition.requested_count})
                return [group.model_dump(mode="python") for group in groups]

        return [
            group.model_dump(mode="python")
            for group in _merge_request_groups(
                groups,
                additions,
            )
        ]

    target_indexes = _resolve_target_indexes(
        groups=groups,
        targets=patch.targets,
        allow_kind_targets=patch.operation is PatchOperation.REMOVE or replace_scope,
    )

    if patch.operation is PatchOperation.REMOVE:
        return [
            group.model_dump(mode="python")
            for index, group in enumerate(groups)
            if index not in target_indexes
        ]

    if replace_scope:
        replacements = [_create_request_group(group) for group in patch.groups]
        if len(target_indexes) == 1 and len(replacements) == 1:
            existing = groups[next(iter(target_indexes))]
            if existing.kind is replacements[0].kind:
                replacements[0] = _merge_same_kind_replacement(
                    existing=existing,
                    replacement=replacements[0],
                    extracted=patch.groups[0],
                )
        retained = [
            group for index, group in enumerate(groups) if index not in target_indexes
        ]
        return [
            group.model_dump(mode="python")
            for group in _merge_request_groups(retained, replacements)
        ]

    if len(target_indexes) != len(patch.groups):
        same_kind = [[index for index, group in enumerate(groups) if group.kind is item.kind] for item in patch.groups]
        if all(len(indexes) == 1 for indexes in same_kind) and len({indexes[0] for indexes in same_kind}) == len(same_kind):
            for [index], item in zip(same_kind, patch.groups, strict=True):
                groups[index] = _merge_same_kind_replacement(
                    existing=groups[index], replacement=_create_request_group(item), extracted=item,
                )
            return [group.model_dump(mode="python") for group in groups]
        if all(len(indexes) <= 1 for indexes in same_kind) and len({item.kind for item in patch.groups}) == len(patch.groups):
            for indexes, item in zip(same_kind, patch.groups, strict=True):
                replacement = _create_request_group(item)
                if indexes:
                    groups[indexes[0]] = _merge_same_kind_replacement(existing=groups[indexes[0]], replacement=replacement, extracted=item)
                else:
                    if replacement.search_location is None and groups:
                        replacement = replacement.model_copy(update={"search_location": groups[0].search_location})
                    groups.append(replacement)
            return [group.model_dump(mode="python") for group in groups]
        raise ContextPatchClarificationRequired(
            "Which of your searches should that apply to? Tell me its place type or town."
        )

    ordered_indexes: list[int] = []
    for target in patch.targets:
        index = next(iter(_resolve_target_indexes(groups=groups, targets=[target])))
        if index not in ordered_indexes:
            ordered_indexes.append(index)
    for index, extracted in zip(ordered_indexes, patch.groups, strict=True):
        replacement = _create_request_group(extracted)
        if groups[index].kind is replacement.kind:
            replacement = _merge_same_kind_replacement(
                existing=groups[index],
                replacement=replacement,
                extracted=extracted,
            )
        groups[index] = replacement
    return [group.model_dump(mode="python") for group in groups]


# Tells whether the traveller wrote this place name. The first five letters or more are enough, so
# short forms count.
def _names_place(name: str, supplied_text: str) -> bool:
    key = " ".join(name.casefold().split())
    return bool(re.search(rf"(?<!\w){re.escape(key)}(?!\w)", supplied_text)) or any(
        len(word) >= 5 and key.startswith(word) for word in re.findall(r"\w+", supplied_text)
    )


# Creates a search from what the AI extracted. A cuisine is not repeated as a general preference.
def _create_request_group(
    extracted_group,
) -> TravelRequestGroup:
    search_location = (
        TravelLocation(
            display_name=extracted_group.search_location_text,
            source=TravelLocationSource.SEARCHED,
            verified=False,
        )
        if extracted_group.search_location_text is not None
        else None
    )

    return TravelRequestGroup(
        id=f"request-group-{uuid4().hex}",
        kind=extracted_group.kind,
        query=extracted_group.query,
        preferences=[
            value for value in extracted_group.preferences or []
            if value.casefold() not in {cuisine.casefold() for cuisine in extracted_group.cuisine_preferences or []}
        ],
        cuisine_preferences=extracted_group.cuisine_preferences or [],
        dietary_requirements=extracted_group.dietary_requirements or [],
        food_avoidances=extracted_group.food_avoidances or [],
        meal_intents=extracted_group.meal_intents or [],
        requested_count=extracted_group.requested_count,
        search_location=search_location,
        required=True,
    )


_GENERIC_REQUEST_WORDS = frozenset(
    "place places spot spots attraction attractions activity activities thing things option options result results "
    "restaurant restaurants food hotel hotels stay stays to do see visit eat the a an some in near of and for".split()
)


# Tells whether a reference could mean this search, by comparing towns and distinctive words.
def _shares_request_wording(target: RequestGroupReference, group: TravelRequestGroup) -> bool:
    place = group.search_location
    town = _distinctive_words((target.search_location_text or "").split(",")[0])
    saved_town = _distinctive_words(place.display_name if place else "", place.locality_name if place else "")
    if town and saved_town and not town <= saved_town:
        return False
    query = _distinctive_words(target.query)
    return not query or bool(query & (_distinctive_words(group.query, *group.preferences, *group.cuisine_preferences) | saved_town))


# Finds the searches a change refers to. The wording may differ from the saved search, but it must
# point at exactly one of them, otherwise the traveller is asked.
def _resolve_target_indexes(
    *,
    groups: list[TravelRequestGroup],
    targets: list[RequestGroupReference],
    allow_kind_targets: bool = False,
) -> set[int]:
    matched_indexes: set[int] = set()

    for target in targets:
        target_indexes: set[int] = set()
        for index, group in enumerate(groups):
            kind_matches = target.kind is None or group.kind is target.kind

            query_matches = (
                target.query is None
                or target.query.casefold() in group.query.casefold()
            )

            location_matches = (
                target.search_location_text is None
                or _request_group_matches_location_text(
                    group,
                    target.search_location_text,
                )
            )

            ordinal_matches = target.ordinal is None or index == target.ordinal - 1
            if kind_matches and query_matches and location_matches and ordinal_matches:
                target_indexes.add(index)

        category_target = (
            allow_kind_targets
            and target.kind is not None
            and target.query is None
            and target.search_location_text is None
            and target.ordinal is None
        )
        if not target_indexes:
            loose = {
                index for index, group in enumerate(groups)
                if (target.kind is None or group.kind is target.kind)
                and (target.ordinal is None or index == target.ordinal - 1)
                and _shares_request_wording(target, group)
            }
            target_indexes = loose if len(loose) == 1 else set()
        if not target_indexes or (len(target_indexes) != 1 and not category_target):
            raise ContextPatchClarificationRequired(
                "Could you clarify which search should change? Tell me its place type or town."
            )
        matched_indexes.update(target_indexes)

    return matched_indexes


# Adds new searches and merges those that repeat an existing one.
def _merge_request_groups(
    existing: list[TravelRequestGroup],
    additions: list[TravelRequestGroup],
) -> list[TravelRequestGroup]:
    merged = list(existing)

    for addition in additions:
        duplicate_index = _request_group_merge_index(
            groups=merged,
            addition=addition,
        )

        if duplicate_index is None:
            merged.append(addition)
            continue

        existing_group = merged[duplicate_index]

        merged[duplicate_index] = existing_group.model_copy(
            update={
                "preferences": _unique_strings(
                    [
                        *existing_group.preferences,
                        *addition.preferences,
                    ]
                ),
                "cuisine_preferences": _unique_strings(
                    [
                        *existing_group.cuisine_preferences,
                        *addition.cuisine_preferences,
                    ]
                ),
                "dietary_requirements": _unique_strings(
                    [
                        *existing_group.dietary_requirements,
                        *addition.dietary_requirements,
                    ]
                ),
                "food_avoidances": _unique_strings(
                    [
                        *existing_group.food_avoidances,
                        *addition.food_avoidances,
                    ]
                ),
                "meal_intents": _unique_strings(
                    [
                        *existing_group.meal_intents,
                        *addition.meal_intents,
                    ]
                ),
                "requested_count": (
                    addition.requested_count
                    if addition.requested_count is not None
                    else existing_group.requested_count
                ),
                "search_location": (
                    _merge_search_location(
                        existing_group,
                        addition,
                    )
                ),
                "required": True,
            }
        )

    return merged


# Finds the saved search that an addition belongs to, and asks when several would fit.
def _request_group_merge_index(
    *,
    groups: list[TravelRequestGroup],
    addition: TravelRequestGroup,
) -> int | None:
    exact_query_indexes = [
        index
        for index, group in enumerate(groups)
        if (
            group.kind is addition.kind
            and _request_group_query_identity(group)
            == _request_group_query_identity(addition)
        )
    ]

    addition_has_location = bool(
        _request_group_location_identities(addition)
    )

    if addition_has_location:
        exact_location_indexes = [
            index
            for index in exact_query_indexes
            if _request_group_locations_match(groups[index], addition)
        ]

        if len(exact_location_indexes) == 1:
            return exact_location_indexes[0]
        if len(exact_location_indexes) > 1:
            raise ContextPatchClarificationRequired(
                "Several searches match that. "
                "Which one do you mean, the first or a later one?"
            )

        unlocated_indexes = [
            index
            for index in exact_query_indexes
            if not _request_group_location_identities(groups[index])
        ]

        if len(unlocated_indexes) == 1:
            return unlocated_indexes[0]

        if _is_count_only_group_update(addition):
            same_kind_location_indexes = [
                index
                for index, group in enumerate(groups)
                if (
                    group.kind is addition.kind
                    and _request_group_locations_match(group, addition)
                )
            ]

            if len(same_kind_location_indexes) == 1:
                return same_kind_location_indexes[0]
            if len(same_kind_location_indexes) > 1:
                raise ContextPatchClarificationRequired(
                    "Several searches match that town. "
                    "Which place type should that number apply to?"
                )

        return None

    if len(exact_query_indexes) == 1:
        return exact_query_indexes[0]

    if len(exact_query_indexes) > 1:
        raise ContextPatchClarificationRequired(
            "Which town should that apply to?"
        )

    if _is_count_only_group_update(addition):
        same_kind_indexes = [
            index
            for index, group in enumerate(groups)
            if group.kind is addition.kind
        ]

        if len(same_kind_indexes) == 1:
            return same_kind_indexes[0]

        if len(same_kind_indexes) > 1:
            raise ContextPatchClarificationRequired(
                "Which town should that number apply to?"
            )

    return None


# Updates a search with a correction of the same kind and keeps every detail the correction
# does not mention.
def _merge_same_kind_replacement(
    *,
    existing: TravelRequestGroup,
    replacement: TravelRequestGroup,
    extracted: ExtractedRequestGroup,
) -> TravelRequestGroup:
    return existing.model_copy(
        update={
            "query": replacement.query,
            "preferences": (
                replacement.preferences
                if extracted.preferences is not None
                else existing.preferences
            ),
            "cuisine_preferences": (
                replacement.cuisine_preferences
                if extracted.cuisine_preferences is not None
                else existing.cuisine_preferences
            ),
            "dietary_requirements": (
                replacement.dietary_requirements
                if extracted.dietary_requirements is not None
                else existing.dietary_requirements
            ),
            "food_avoidances": (
                replacement.food_avoidances
                if extracted.food_avoidances is not None
                else existing.food_avoidances
            ),
            "meal_intents": (
                replacement.meal_intents
                if extracted.meal_intents is not None
                else existing.meal_intents
            ),
            "requested_count": (
                replacement.requested_count
                if replacement.requested_count is not None
                else existing.requested_count
            ),
            "search_location": _merge_search_location(existing, replacement),
            "required": True,
        }
    )


# Chooses the location after a change, keeping a verified one when both name the same place.
def _merge_search_location(
    existing: TravelRequestGroup,
    addition: TravelRequestGroup,
) -> TravelLocation | None:
    existing_location = existing.search_location
    addition_location = addition.search_location

    if addition_location is None:
        return existing_location

    if existing_location is None:
        return addition_location

    if (
        _request_group_locations_match(existing, addition)
        and existing_location.verified
        and not addition_location.verified
    ):
        return existing_location

    return addition_location


# Tells whether a change only sets the number of results.
def _is_count_only_group_update(
    group: TravelRequestGroup,
) -> bool:
    generic_queries = {
        TravelRequestKind.ATTRACTION: {"attraction", "attractions", "activity", "activities"},
        TravelRequestKind.RESTAURANT: {"restaurant", "restaurants", "food"},
        TravelRequestKind.HOTEL: {"hotel", "hotels", "accommodation"},
    }
    return (
        group.requested_count is not None
        and _request_group_query_identity(group) in generic_queries[group.kind]
        and not group.preferences
        and not group.cuisine_preferences
        and not group.dietary_requirements
        and not group.food_avoidances
        and not group.meal_intents
    )


# Finds the search that a short count change such as "make it 3 hotels" means, and asks when it is
# unclear. The words only identify a kind, so a place name added by the AI is not trusted.
def _literal_count_target(
    groups: list[TravelRequestGroup], addition: TravelRequestGroup, message: str,
) -> int | None:
    if addition.requested_count is None or not groups:
        return None
    text = " ".join(message.casefold().strip().rstrip(".! ").split())
    noun = {
        TravelRequestKind.ATTRACTION: "attractions?",
        TravelRequestKind.RESTAURANT: "restaurants?",
        TravelRequestKind.HOTEL: "hotels?",
    }[addition.kind]
    prefix = (r"(?:(?:okay|ok|yes)\s*,?\s+but\s+|looks good except\s+)?"
              r"(?:actually\s+)?(?:please\s+)?(?:make|set|change)\s+(?:the\s+)?")
    counts = "|".join(word for word, number in NUMBER_WORDS.items() if len(word) > 2 and number != 0.5)
    quantity = rf"(?:\d+|{counts})"
    place = addition.search_location
    locality = re.escape(" ".join(place.display_name.casefold().split())) if place else None
    if locality and (match := re.fullmatch(
        rf"{prefix}{locality}\s+(?:(?:count|to)\s+)?({quantity})(?:\s+please)?", text,
    )):
        candidates = [i for i, group in enumerate(groups) if _request_group_locations_match(group, addition)]
        if len(candidates) == 1 and groups[candidates[0]].kind is not addition.kind:
            candidates = []
    elif match := re.fullmatch(
        rf"{prefix}(?:(?:it\s+)?({quantity})\s+{noun}|{noun}\s+(?:to\s+)?({quantity}))(?:\s+please)?", text,
    ):
        candidates = [i for i, group in enumerate(groups) if group.kind is addition.kind]
    elif locality and (match := re.fullmatch(
        rf"{prefix}(?:{noun}\s+in\s+{locality}|{locality}\s+{noun})"
        rf"\s+(?:(?:count|to)\s+)?({quantity})(?:\s+please)?", text,
    )):
        candidates = [
            i for i, group in enumerate(groups)
            if group.kind is addition.kind and _request_group_locations_match(group, addition)
        ]
    else:
        return None

    count_text = next(part for part in match.groups() if part is not None)
    count = int(count_text) if count_text.isdecimal() else NUMBER_WORDS[count_text]
    if not 1 <= count <= MAXIMUM_REQUESTED_RECOMMENDATIONS:
        raise ContextPatchClarificationRequired(
            f"Trip Logic can rank up to {MAXIMUM_REQUESTED_RECOMMENDATIONS} results per item. What smaller result count should I use?"
        )
    if count != addition.requested_count:
        raise ContextPatchClarificationRequired("How many results would you like for that search?")
    if len(candidates) != 1:
        raise ContextPatchClarificationRequired(
            "Which search should that number apply to? Tell me its place type or town."
        )
    return candidates[0]
