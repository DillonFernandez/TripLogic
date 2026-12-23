"""Resolve selection commands against confirmed, server-saved results."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Any

from app.conversation_models import TravelContext
from app.conversation_itinerary_builder import MAXIMUM_ITINERARY_STOPS
from app.conversation_recommendation_pages import _normalize, _terms
from app.recommendation_models import SRI_LANKA_TIMEZONE
from app.recommendation_warnings import suitability_warnings
from app.sri_lanka_boundary import is_supported_coordinate
from app.venue_accessibility import assess_venue_accessibility

_COMMAND = re.compile(r"^(?:please\s+)?(choose|select|pick|include|add|remove|drop|replace|swap|keep)\s+(.+)$", re.I)
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
             "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
             "eighteenth", "nineteenth")
_NUMBER = re.compile(r"^(?:(?:number|option|rank|card) )?(\d{1,3})(?:st|nd|rd|th)?(?:\s+|$)")
_KIND_WORDS = {
    "hotel": "hotel", "accommodation": "hotel",
    "restaurant": "restaurant", "food": "restaurant",
    "attraction": "attraction", "activity": "attraction",
}
_OLD = re.compile(r"\b(?:earlier|previous|old|original|prior) (?:list|page|results|recommendations)\b", re.I)
_LATEST = re.compile(r"\b(?:from|on|in) (?:the )?(?:latest|current) (?:list|results|recommendations)\b", re.I)


@dataclass(frozen=True)
class Result:
    group_id: str
    identity: str
    place: dict[str, Any]
    displayed: bool

    @property
    def name(self) -> str:
        return self.place["name"]


class SelectionClarification(ValueError):
    """The complete selection command needs a clearer reference."""


def selection_command(text: str, *, explicit_action: bool = False) -> str | None:
    if "?" in text:
        return None
    command = re.sub(r"^(?:i(?:'d| would) like to|i want to|let's)\s+", "", text.strip(), flags=re.I)
    match = _COMMAND.fullmatch(command)
    if not match:
        return None
    operation = match[1].casefold()
    reference = _normalize(match[2]).removeprefix("the ")
    if (re.fullmatch(r"(?:(?:this|the|same|current|existing) )?(?:trip|itinerary|plan)", reference)
            or (operation in {"add", "include", "remove", "drop", "replace", "keep"}
                and re.match(r"(?:\w+ )?(?:(?:request|recommendation) )?group\b", reference))
            or re.search(r"\b(?:and|but) (?:change|update) (?:my|our|the)\b", reference)):
        return None
    if operation in {"add", "include", "remove", "drop"} and not explicit_action:
        if not _NUMBER.match(reference) and reference.partition(" ")[0] not in {*_ORDINALS, "both", "all"}:
            return None
    return command


def _commands(text: str, results: list[Result]) -> list[tuple[str, str]]:
    full = _COMMAND.fullmatch(text)
    if full and any(_normalize(full[2]) == _normalize(result.name) for result in results):
        return [(full[1].casefold(), full[2])]
    # A comma or conjunction can carry forward the current operation.
    clauses = re.split(r'(?:,\s*|\s+but\s+|\s+and\s+)(?=(?:[^"]*"[^"]*")*[^"]*$)', text.strip(), flags=re.I)
    operation = ""
    commands = []
    for clause in clauses:
        clause = re.sub(r"^(?:and|then)\s+", "", clause.strip(), flags=re.I)
        if not clause:
            continue
        if match := _COMMAND.fullmatch(clause):
            operation, clause = match[1].casefold(), match[2]
        commands.append((operation, clause))
    return commands


def _available_results(state: dict, groups: list[dict[str, Any]]) -> list[Result]:
    results = []
    for group in groups:
        key = group["requestGroupId"]
        result = group["result"]
        places = [*result["topRecommendations"], *result["moreRecommendations"]]
        for index, place in enumerate(places):
            identity = place.get("id")
            if isinstance(identity, str) and isinstance(place.get("name"), str):
                results.append(Result(key, identity, place, index < state["cursors"][key]
                                      or identity in state.get("alternativeDisplays", {}).get(key, ())))
    return results


def displayed_cards(context: TravelContext, state: dict, groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Describe the visible cards using only stored provider facts."""
    by_id = {group.id: group for group in context.request_groups}
    cards = []
    for result in _available_results(state, groups):
        group = by_id.get(result.group_id)
        if group is None or not result.displayed:
            continue
        place = result.place
        route, weather = place.get("route") or {}, place.get("weather") or {}
        distance = place.get("distanceMeters")
        facts = {
            "number": place.get("rank"), "name": result.name, "group": group.query, "kind": group.kind.value,
            "categories": [item["name"] for item in place.get("categories") or [] if item.get("name")],
            "address": (place.get("location") or {}).get("displayAddress"),
            "straightLineKmFromSearchArea": round(distance / 1000, 1) if isinstance(distance, (int, float)) else None,
            "travelMinutesOneWay": route.get("durationMinutes") if route.get("available") else None,
            "travelKmOneWay": route.get("distanceKilometres") if route.get("available") else None,
            "forecastConditions": weather.get("conditions"),
            "forecastAverageC": weather.get("temperatureAverageC"),
            "website": place.get("website"),
            "selected": True if result.identity in group.selected_place_ids else None,
        }
        cards.append({key: value for key, value in facts.items() if value not in (None, [], "")})
    return cards[-12:]


def structured_command(actions: list) -> str | None:
    """Express model-resolved card actions in the validated selection grammar."""
    clauses = []
    for item in actions:
        operation = {"select": "choose", "keep": "keep", "remove": "remove", "replace": "replace"}.get(item.action.value)
        if operation is None:
            return None
        names = [f'"{name.replace(chr(34), "")}"' for name in item.place_names] or [f"number {n}" for n in item.selection_numbers]
        if not names:
            return None
        if operation == "replace":
            clauses.append(f"replace {names[0]}" + (f" with {names[1]}" if len(names) > 1 else ""))
        else:
            clauses.append(f"{operation} " + ", ".join(names))
    return ", ".join(clauses) or None


def accepted_recommendations(text: str, context: TravelContext, state: dict, groups: list[dict]) -> list[Result]:
    available = _available_results(state, groups)
    generic = re.fullmatch(r"(?:these|the displayed|the current) (?:recommendations|options|places|restaurants|hotels|attractions)", text)
    if not generic:
        return _reference(text, available, context, require_latest=bool(state.get("hasPreviousResults")) and not _LATEST.search(text))
    noun = text.split()[-1].removesuffix("s")
    kinds = {group.id: group.kind.value for group in context.request_groups}
    targets = [group for group in groups if noun not in _KIND_WORDS or kinds[group["requestGroupId"]] == _KIND_WORDS[noun]]
    if len(targets) != 1:
        raise SelectionClarification("Which recommendation group should I use? Give its name or one displayed card.")
    group_id = targets[0]["requestGroupId"]
    cursor = state["cursors"][group_id]
    first = state.get("pageStarts", {}).get(group_id, max(0, cursor - 3))
    cards = [card for card in available if card.group_id == group_id][first:cursor]
    if not cards:
        raise SelectionClarification("There are no displayed cards in that group.")
    return cards


def current_route_selections(
    context: TravelContext, state: dict, groups: list[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    """Resolve the persisted choices against the same displayed, server-owned result version."""
    displayed = {(result.group_id, result.identity): result.place
                 for result in _available_results(state, groups) if result.displayed}
    persisted = state.get("selectedResults", {})
    verified = {}
    for group in context.request_groups:
        for identity in group.selected_place_ids:
            saved = persisted.get(group.id, {}).get(identity)
            place = displayed.get((group.id, identity))
            if (saved is None or place is None or any(saved.get(field) != place.get(field)
                    for field in ("latitude", "longitude"))
                    or not is_supported_coordinate(place.get("latitude"), place.get("longitude"))):
                raise SelectionClarification("A selection is stale or unverified. Choose the places again from the current displayed cards.")
            verified.setdefault(group.id, {})[identity] = place
    return verified


def _reference(
    raw: str, results: list[Result], context: TravelContext, *,
    include_exact_hidden: bool = False, require_latest: bool = False,
) -> list[Result]:
    cleaned = _normalize(_LATEST.sub("", raw)).removesuffix(" please")
    without_article = cleaned.removeprefix("the ")
    group_by_id = {group.id: group for group in context.request_groups}
    exact = [
        result for result in results
        if result.displayed or include_exact_hidden
        if any(
            without_article == name.removeprefix("the ")
            for name in (
                _normalize(result.name),
                _normalize(f"{result.name} in {group_by_id[result.group_id].search_location.display_name}")
                if group_by_id[result.group_id].search_location else "",
                _normalize(f"{result.name} from {group_by_id[result.group_id].query}"),
            ) if name
        )
    ]
    if exact:
        if len(exact) != 1:
            raise SelectionClarification("Several cards have that name. Which group and card number do you mean?")
        return exact

    cleaned = without_article
    count = None
    rank = None
    if match := _NUMBER.match(cleaned):
        rank, cleaned = int(match[1]), cleaned[match.end():]
    else:
        first, _, rest = cleaned.partition(" ")
        if first in _ORDINALS:
            rank, cleaned = _ORDINALS.index(first) + 1, rest
        elif first in {"both", "all"}:
            count, cleaned = first, rest
    if (rank is not None or count is not None) and require_latest:
        raise SelectionClarification("The saved list has changed. Which exact place name or card number from the latest list do you mean?")
    terms = _terms(cleaned)
    kinds = {word for word in terms if word in _KIND_WORDS}
    matched_groups = {
        group.id for group in context.request_groups
        if all(_KIND_WORDS[word] == group.kind.value for word in kinds)
        and terms - kinds <= _terms(" ".join((
            group.query, *group.preferences, *group.cuisine_preferences,
            group.search_location.display_name if group.search_location else "",
        )))
    }
    matches = [
        result for result in results if result.displayed and result.group_id in matched_groups
        and (rank is None or result.place.get("rank") == rank)
    ]
    if count is not None and len({result.group_id for result in matches}) == 1:
        if matches and (count == "all" or len(matches) == 2):
            return matches
    elif len(matches) == 1 and count is None:
        return matches
    if not matches:
        raise SelectionClarification("I could not match that to an available saved card. Which displayed place name or card number should I use?")
    raise SelectionClarification("Several saved cards match. Which group and card number or exact place name do you mean?")


def apply_selections(
    text: str, context: TravelContext, state: dict, groups: list[dict[str, Any]],
) -> tuple[TravelContext, str, dict]:
    if _OLD.search(text):
        raise SelectionClarification("I can use the current saved results. Which place name or number from the latest list do you mean?")
    require_latest = bool(state.get("hasPreviousResults")) and not _LATEST.search(text)
    available = _available_results(state, groups)
    retained = state.get("selectedResults", {})
    chosen = {}
    for group in context.request_groups:
        saved_ids = retained.get(group.id, {})
        # Firestore map field order is immaterial. Preserve presentation order
        # from the previous context while using protected state for membership.
        chosen[group.id] = list(dict.fromkeys([
            *(identity for identity in group.selected_place_ids if identity in saved_ids),
            *saved_ids,
        ]))
    current_pairs = {(result.group_id, result.identity) for result in available}
    available.extend(
        Result(key, identity, place, False)
        for key, ids in retained.items() if key in chosen
        for identity, place in ids.items() if (key, identity) not in current_pairs
    )
    acknowledged = []
    concerns = {}
    group_kinds = {group.id: group.kind.value for group in context.request_groups}
    mode = context.travel_modes[0] if context.travel_modes else None
    today = datetime.now(SRI_LANKA_TIMEZONE).date()
    coastal = []
    for operation, raw in _commands(text, available):
        raw = raw.strip().strip(".!")
        target, separator, replacement = re.split(r"(\s+(?:with|for)\s+)", raw, maxsplit=1, flags=re.I) if operation in {"replace", "swap"} and re.search(r"\s+(?:with|for)\s+", raw, re.I) else (raw, "", "")
        modifying = operation in {"replace", "swap", "keep", "remove", "drop"}
        eligible = available if not modifying else [
            result for result in available if result.identity in chosen[result.group_id]
        ]
        matches = _reference(target, eligible, context, include_exact_hidden=modifying, require_latest=require_latest)
        for result in matches:
            ids = chosen[result.group_id]
            if not modifying and not is_supported_coordinate(result.place.get("latitude"), result.place.get("longitude")):
                coastal.append(result.name)
                continue
            if operation in {"remove", "drop"}:
                ids.remove(result.identity)
                acknowledged.append(f"Removed {result.name}")
                concerns.pop(result.identity, None)
                continue
            if operation in {"replace", "swap"}:
                options = [candidate for candidate in available if candidate.group_id == result.group_id
                           and candidate.displayed and candidate.identity not in ids]
                if not options:
                    raise SelectionClarification(
                        f"No other displayed card is available to replace {result.name}. "
                        "Your choice is still saved. Would you like to see more options for this group?"
                    )
                if separator:
                    replacements = _reference(replacement, options, context, require_latest=require_latest)
                    if len(replacements) != 1:
                        raise SelectionClarification("Which one displayed card should replace the current selection?")
                    [new] = replacements
                elif len(options) == 1:
                    [new] = options
                else:
                    raise SelectionClarification(
                        f"Which displayed card should replace {result.name}? Give its name or card number in the replacement request."
                    )
                ids[ids.index(result.identity)] = new.identity
                concerns.pop(result.identity, None)
                acknowledged.append(f"Replaced {result.name} with {new.name}")
                result = new
            else:
                if result.identity not in ids:
                    ids.append(result.identity)
                acknowledged.append(f"Selected {result.name}" if not modifying else f"Kept {result.name}")
            if not is_supported_coordinate(result.place.get("latitude"), result.place.get("longitude")):
                raise SelectionClarification("I could not verify that card's location in Sri Lanka. Which verified displayed place should I use?")
            notices = [
                f"{item['message'].rstrip('.')} ({item['evidence']})"
                for item in suitability_warnings(result.place)
            ]
            if "suitabilityWarnings" not in result.place:
                access = assess_venue_accessibility(
                    result.place, group_kinds[result.group_id], tuple(context.accessibility_needs), mode, today=today,
                )
                if access is not None and access.status != "supported":
                    notices.append(access.explanation())
            if notices:
                concerns[result.identity] = f"{result.name}: " + ". ".join(notices).rstrip(".") + "."

    updated_groups = [group.model_copy(update={"selected_place_ids": chosen[group.id]}) for group in context.request_groups]
    total = list(dict.fromkeys(identity for ids in chosen.values() for identity in ids))
    if coastal:
        names = " and ".join(dict.fromkeys(coastal))
        verb = "sit" if len(set(coastal)) > 1 else "sits"
        notice = (f"{names} {verb} right on the coastline, too close for me to plan a verified route there, "
                  "though you can still visit on your own.")
        # A multi-place choice is all or nothing, so say that nothing was saved.
        raise SelectionClarification(f"{notice} Nothing was changed. Which other displayed places in Sri Lanka should I use?")
    reply = ". ".join(acknowledged) + "."
    if concerns:
        reply += "\n\nWorth checking before you go\n" + "\n".join(concerns.values())
    if not context.is_multi_day and len(total) > MAXIMUM_ITINERARY_STOPS:
        reply += (
            f" All {len(total)} choices are saved. A single-day itinerary supports up to "
            f"{MAXIMUM_ITINERARY_STOPS} stops. Which stops should I prioritize when planning the route?"
        )
    by_group = {}
    lookup = {(result.group_id, result.identity): result.place for result in available}
    for key, ids in chosen.items():
        if ids:
            by_group[key] = {
                identity: {k: value for k, value in lookup[key, identity].items()
                           if k in {"name", "latitude", "longitude", "location", "weatherSuitability", "categories", "hours",
                                    "suitabilityWarnings", "constraintEvidence", "venueAccessibility", "route"}}
                for identity in ids
            }
    return (
        context.model_copy(update={"request_groups": updated_groups, "selected_place_ids": total}),
        reply,
        {**state, "selectedResults": by_group},
    )
