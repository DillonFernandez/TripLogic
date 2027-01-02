"""Applies place choices to the results saved in the chat."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Any

from app.conversation_models import TravelContext
from app.conversation_itinerary_builder import MAXIMUM_ITINERARY_STOPS
from app.conversation_recommendation_pages import _terms
from app.coordinates import is_number
from app.place_quality import plain_name
from app.recommendation_models import SRI_LANKA_TIMEZONE
from app.recommendation_warnings import suitability_warnings
from app.sri_lanka_boundary import is_supported_coordinate
from app.traveller_preferences import _normalize
from app.venue_accessibility import assess_venue_accessibility

_COMMAND = re.compile(r"^(?:please\s+)?(choose|select|pick|include|add|remove|drop|replace|swap|keep)\s+(.+)$", re.I)
_REMOVE = re.compile(r"^(please\s+)?(?:leave out|take out|take off|get rid of|skip)\s+(?=\S)", re.I)
_DISLIKE = re.compile(
    r"(?:(?:sorry|no|hmm)[,.]?\s+)?(?:i\s+)?(?:really\s+)?"
    r"(?:(?:do\s+not|don['’]?t)\s+(?:really\s+)?(?:like|want|fancy)|dislike|hate)\s+([^,?]+?)[\s.!]*", re.I)
_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
             "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
             "eighteenth", "nineteenth")
_BUILD = (r"(?:(?:please|now|then)\s+)*(?:build|make|create|plan|generate|prepare)\s+(?:me\s+)?(?:(?:the|my|our|an|a)\s+)?"
          r"(?:(?:full|complete|day)\s+)?(?:itinerary|route|schedule|plan)")
_CHOOSE_THEN_BUILD = re.compile(
    rf"(.+?)(?:\s*[,.;]\s*(?:and\s+)?|\s+and\s+|\s+then\s+){_BUILD}(?:\s+(?:with|from|using)\s+(?:them|these|those|it|both))?", re.I)
_BUILD_WITH = re.compile(rf"{_BUILD}\s+(?:with|using|including)\s+(.+)", re.I)
_TAKE = re.compile(r"^(?:(?:i(?:'d| would) like|i(?:'ll| will)?|let's)\s+)?(?:(?:take|have|want|like|go with)\s+)?", re.I)
_NUMBERS_ONLY = re.compile(r"(?:(?:number|option|card)s? )?\d{1,2}(?:(?:\s*[,&]\s*|\s+and\s+|\s*,\s*and\s+)\d{1,2})*", re.I)
_NUMBER = re.compile(r"^(?:(?:number|option|rank|card)s? )?(\d{1,3})(?:st|nd|rd|th)?(?:\s+|$)")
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

    # Returns the name on the card.
    @property
    def name(self) -> str:
        return self.place["name"]


class SelectionClarification(ValueError):
    """The selection command needs a clearer reference."""


# Returns the message if it chooses, removes or replaces cards. Commands about the whole trip or a
# search group are left to the AI, and so are "add" and "remove" without a card number.
def selection_command(text: str, *, explicit_action: bool = False) -> str | None:
    if "?" in text:
        return None
    command = re.sub(r"^(?:i(?:'d| would) like to|i want to|let's|i(?:'ll| will)?)\s+", "", text.strip(), flags=re.I)
    command = re.sub(r"^(please\s+)?(?:leave|take)\s+(.+?)\s+out([.!]*)$", r"\1leave out \2\3", command, flags=re.I)
    command = _REMOVE.sub(lambda found: f"{found[1] or ''}remove ", command)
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
        if not _NUMBER.match(reference) and reference.partition(" ")[0] not in {*_ORDINALS, "last", "both", "all"}:
            return None
    return command


# Returns the choice in a message that also asks for the itinerary, such as "I choose 1 and 2, please
# build the itinerary" or "Build an itinerary with the lake and the temple".
def selection_with_itinerary(text: str) -> str | None:
    request = re.sub(r"^(?:(?:can|could|would) you (?=.*\?$)|please\s+)", "", text.strip(), flags=re.I)
    request = re.sub(r"[\s,]*(?:please)?[\s.!?]*$", "", request, flags=re.I)
    if match := _CHOOSE_THEN_BUILD.fullmatch(request):
        numbers = _TAKE.sub("", match[1])
        chosen = f"choose {numbers}" if _NUMBERS_ONLY.fullmatch(numbers) else match[1]
        return selection_command(chosen, explicit_action=True)
    if match := _BUILD_WITH.fullmatch(request):
        return None if _normalize(match[1]) in {"them", "these", "those", "it"} else f"choose {match[1]}"
    return None


# Splits a message into single commands, but not inside quotes or inside a place name
# that contains "and".
def _commands(text: str, results: list[Result]) -> list[tuple[str, str]]:
    text = re.sub(r"(?<=\d)\s*&\s*(?=\d)", " and ", text)
    full = _COMMAND.fullmatch(text)
    if full and any(_normalize(full[2]) == _normalize(result.name) for result in results):
        return [(full[1].casefold(), full[2])]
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


# Lists all saved cards and marks the ones the traveller has seen.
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


# Describes the cards on screen for the AI, so it can tell which one is meant. Only the last
# twelve are sent. The way there and the whole journey are kept apart, because the way back can
# take another road.
def displayed_cards(context: TravelContext, state: dict, groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {group.id: group for group in context.request_groups}
    cards = []
    for result in _available_results(state, groups):
        group = by_id.get(result.group_id)
        if group is None or not result.displayed:
            continue
        place = result.place
        route, weather = place.get("route") or {}, place.get("weather") or {}
        distance = place.get("distanceMeters")
        seconds, metres, whole_seconds, whole_metres = (
            route.get(field) if route.get("available") and is_number(route.get(field)) else None
            for field in ("outboundDurationSeconds", "outboundDistanceMeters", "durationSeconds", "distanceMeters"))
        whole = {} if group.kind.value == "hotel" or whole_seconds is None or whole_metres is None else {
            "wholeJourney": f"there and then on to {route['endpointName'].split(',')[0]}" if route.get("endpointName") else "there and back",
            "wholeJourneyKm": round(whole_metres / 1000, 1), "wholeJourneyMinutes": round(whole_seconds / 60),
        }
        facts = {
            "number": place.get("rank"), "name": result.name, "group": group.query, "kind": group.kind.value,
            "categories": [item["name"] for item in place.get("categories") or [] if item.get("name")],
            "address": (place.get("location") or {}).get("displayAddress"),
            "straightLineKmFromSearchArea": round(distance / 1000, 1) if isinstance(distance, (int, float)) else None,
            "travelFrom": (route.get("originName") or "").split(",")[0] if seconds is not None else None,
            "travelMinutesOneWay": seconds / 60 if seconds is not None else None,
            "travelKmOneWay": round(metres / 1000, 1) if metres is not None else None,
            **whole,
            "forecastConditions": weather.get("conditions"),
            "forecastAverageC": weather.get("temperatureAverageC"),
            "website": place.get("website"),
            "selected": True if result.identity in group.selected_place_ids else None,
        }
        cards.append({key: value for key, value in facts.items() if value not in (None, [], "")})
    return cards[-12:]


# Turns the AI's reading of a choice into a command, so both ways use the same checks.
def structured_command(actions: list) -> str | None:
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


# Finds the cards the traveller accepts. "These hotels" means the cards on screen of the
# only matching group.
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


# Returns the card in a message such as "I don't like cafe 1", or None for any other message. A dislike
# without a card, such as "I don't like temples", is left to the AI.
def disliked_reference(text: str) -> str | None:
    match = _DISLIKE.fullmatch(text.strip())
    return match[1] if match else None


# Finds the disliked card. Part of a name is enough when it has two words and fits one card. Returns
# None when the words name no displayed card.
def disliked_card(raw: str, context: TravelContext, state: dict, groups: list[dict[str, Any]]) -> Result | None:
    shown = [result for result in _available_results(state, groups) if result.displayed]
    reference = _normalize(raw).removeprefix("the ")
    numbered = (re.search(r"(?:^| )\d{1,3}$|^\d{1,3}(?:st|nd|rd|th)\b", reference)
                or reference.partition(" ")[0] in {*_ORDINALS, "last"})
    same_name = [result for result in shown if reference in {
        name.removeprefix("the ") for name in (_normalize(result.name), plain_name(result.name))}]
    if len(same_name) == 1:
        return same_name[0]
    try:
        [card] = _reference(raw, shown, context, require_latest=bool(state.get("hasPreviousResults")))
    except SelectionClarification as error:
        if str(error).startswith("I could not match") or not (numbered or same_name):
            return None
        raise
    words = set(reference.split())
    return card if numbered or len(words) > 1 and words <= set(plain_name(card.name).split()) else None


# Notes that the traveller does not want this card and removes it from the choices.
def reject_card(
    card: Result, context: TravelContext, state: dict, groups: list[dict[str, Any]],
) -> tuple[TravelContext, str, dict]:
    reply = f"Okay, I've noted that you don't like {card.name}."
    if any(card.identity in group.selected_place_ids for group in context.request_groups if group.id == card.group_id):
        context, _, state = apply_selections(f'remove "{card.name}"', context, state, groups)
        reply += " I also removed it from your choices."
    rejected = state.get("rejectedResults", {})
    state = {**state, "rejectedResults": {
        **rejected, card.group_id: list(dict.fromkeys([*rejected.get(card.group_id, []), card.identity])),
    }}
    return context, f'{reply} Say "show me more" to see other options.', state


# Returns the chosen cards for planning and stops if one is no longer shown or its
# coordinates have changed.
def current_route_selections(
    context: TravelContext, state: dict, groups: list[dict[str, Any]],
) -> dict[str, dict[str, dict[str, Any]]]:
    displayed = {(result.group_id, result.identity): result.place
                 for result in _available_results(state, groups) if result.displayed}
    persisted = state.get("selectedResults", {})
    verified = {}
    for group in context.request_groups:
        for identity in group.selected_place_ids:
            saved = persisted.get(group.id, {}).get(identity)
            place = displayed.get((group.id, identity))
            if place is None and identity in state.get("keptChoices", {}).get(group.id, []):
                place = saved
            if (saved is None or place is None or any(saved.get(field) != place.get(field)
                    for field in ("latitude", "longitude"))
                    or not is_supported_coordinate(place.get("latitude"), place.get("longitude"))):
                raise SelectionClarification("A selection is stale or unverified. Choose the places again from the current displayed cards.")
            verified.setdefault(group.id, {})[identity] = place
    return verified


# Returns the saved facts of a chosen card.
def _saved_choice(place: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in place.items()
            if key in {"name", "latitude", "longitude", "location", "weatherSuitability", "categories",
                       "suitabilityWarnings", "constraintEvidence", "venueAccessibility", "route"}}


# Keeps the chosen places when a new travel mode needs a new search. A place that is found again gets
# its new travel times. Any other one stays chosen without the travel times of the old mode.
def keep_choices(
    context: TravelContext, earlier: dict, state: dict, groups: list[dict[str, Any]],
) -> tuple[TravelContext, dict]:
    found = {(result.group_id, result.identity): result.place for result in _available_results(state, groups)}
    chosen, shown, kept = {}, {}, {}
    for group in context.request_groups:
        for identity, place in earlier.get("selectedResults", {}).get(group.id, {}).items():
            fresh = found.get((group.id, identity))
            if fresh is None or any(fresh.get(field) != place.get(field) for field in ("latitude", "longitude")):
                kept.setdefault(group.id, []).append(identity)
                fresh = {key: value for key, value in place.items() if key not in {"route", "suitabilityWarnings"}}
            else:
                shown.setdefault(group.id, []).append(identity)
            chosen.setdefault(group.id, {})[identity] = _saved_choice(fresh)
    groups_with_choices = [group.model_copy(update={"selected_place_ids": list(chosen.get(group.id, {}))})
                           for group in context.request_groups]
    total = list(dict.fromkeys(identity for group in groups_with_choices for identity in group.selected_place_ids))
    context = context.model_copy(update={"request_groups": groups_with_choices, "selected_place_ids": total})
    return context, {**state, "selectedResults": chosen, "alternativeDisplays": shown, "keptChoices": kept}


# Finds the cards that a name, number or group means and asks when several fit. "Museum 2" is card 2
# in the museum list, and "the temple" means the temple list before a temple in another list. A
# group with several kinds of place is narrowed to the kind asked for.
def _reference(
    raw: str, results: list[Result], context: TravelContext, *,
    include_exact_hidden: bool = False, require_latest: bool = False,
    chosen_order: list[tuple[str, str]] | None = None,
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
    counted = False
    trailing = re.fullmatch(r"(\D+?) (?:card |number |no )?([1-9]\d?)", cleaned)
    if trailing and not _NUMBER.match(cleaned) and _terms(trailing[1]) - {"card", "number", "no", "option"}:
        rank, cleaned, counted = int(trailing[2]), trailing[1], True
    elif match := _NUMBER.match(cleaned):
        rank, cleaned = int(match[1]), cleaned[match.end():]
    else:
        first, _, rest = cleaned.partition(" ")
        if first in _ORDINALS or first == "last":
            rank, cleaned, counted = (0 if first == "last" else _ORDINALS.index(first) + 1), rest, True
        elif first in {"both", "all"}:
            count, cleaned = first, rest
    if (rank is not None or count is not None) and require_latest and chosen_order is None:
        raise SelectionClarification("The saved list has changed. Which exact place name or card number from the latest list do you mean?")
    terms = _terms(cleaned) - {"one", "stop", "card", "of", "them", "my"}
    kinds = {word for word in terms if word in _KIND_WORDS}
    described = terms - kinds
    shown = [result for result in results if (result.displayed or chosen_order is not None)
             and all(_KIND_WORDS[word] == group_by_id[result.group_id].kind.value for word in kinds)]
    by_type = False
    matches, others = [], []
    for group in context.request_groups:
        cards = [result for result in shown if result.group_id == group.id]
        labels = _terms(" ".join((
            group.query, *group.preferences, *group.cuisine_preferences,
            group.search_location.display_name if group.search_location else "",
        )))
        own = {word for word in described if word not in labels
               or len(group.preferences) > 1 and any(_fits(result.place, word) for result in cards)}
        fitting = [result for result in cards if all(_fits(result.place, word) for word in own)]
        by_type = by_type or bool(own and fitting)
        (matches if described <= labels else others).extend(fitting)
    matches = matches or others
    if chosen_order is not None:
        matches.sort(key=lambda result: chosen_order.index((result.group_id, result.identity)))
    # The chosen places of several groups have no order the traveller can see, so a bare "second place" is asked about.
    if chosen_order is not None and counted and not terms and len({result.group_id for result in matches}) > 1:
        raise SelectionClarification(f"You have chosen {_listed([result.name for result in matches])}. Which one do you mean?")
    if rank is not None:
        ranked = [result for result in matches if result.place.get("rank") == rank]
        position = matches[rank - 1:rank] if rank else matches[-1:]
        one_group = len({result.group_id for result in matches}) == 1
        if chosen_order is not None and counted:
            if kinds and len(ranked) == 1 and position and ranked != position:
                raise SelectionClarification(
                    f"Do you mean {position[0].name} or card {rank}, {ranked[0].name}?")
            matches = position or ranked
        elif counted and one_group and (by_type or rank == 0):
            matches = position
        else:
            matches = ranked or (position if by_type and one_group else [])
    if count is not None and len({result.group_id for result in matches}) == 1:
        if matches and (count == "all" or len(matches) == 2):
            return matches
        if len(matches) > 2:
            names = _listed([result.name for result in matches[:6]])
            raise SelectionClarification(
                f"There are {len(matches)} {cleaned or 'places'} to choose from: {names}. Which two would you like?")
    elif len(matches) == 1 and count is None:
        return matches
    if len(matches) == 1:
        raise SelectionClarification(
            f"{matches[0].name} is the only one like that on screen. Should I choose it, or would you like to see more first?")
    if not matches:
        raise SelectionClarification("I could not match that to an available saved card. Which displayed place name or card number should I use?")
    if 1 < len(matches) <= 6 and len({result.name for result in matches}) == len(matches):
        raise SelectionClarification(f"That could be {_listed([result.name for result in matches], 'or')}. Which one do you mean?")
    raise SelectionClarification("Several saved cards match. Which group and card number or exact place name do you mean?")


_RELATED = {
    "nature": {"nature", "natural", "park", "garden", "lake", "waterfall", "mountain", "forest", "preserve", "beach",
               "river", "scenic", "lookout", "trail", "hiking", "botanical", "island", "cave", "farm"},
    "temple": {"temple", "shrine", "monastery", "kovil", "vihara", "viharaya", "spiritual"},
    "seafood": {"seafood"}, "café": {"café", "cafe", "coffee"}, "cafe": {"café", "cafe", "coffee"},
}


# Tells whether a card fits a word such as "nature", using its name and place types.
def _fits(place: dict[str, Any], word: str) -> bool:
    own = _terms(" ".join((place["name"], *(
        item["name"] for item in place.get("categories") or [] if isinstance(item, dict) and item.get("name")))))
    return word in own or bool(_RELATED.get(word, set()) & own)


# Joins names into one readable list.
def _listed(names: list[str], joiner: str = "and") -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {joiner} {names[-1]}"


# Chooses the next card after one that was replaced. It prefers cards without access conflicts, then
# those on screen, then the next ones in the ranking.
def _next_choice(current: Result, options: list[Result], rejected: list[str]) -> Result | None:
    """The best remaining card after the one being replaced, starting with those on screen."""
    usable = [option for option in options if option.identity not in rejected
              and is_supported_coordinate(option.place.get("latitude"), option.place.get("longitude"))]
    rank = current.place.get("rank") or 0
    return min(usable, key=lambda option: (
        any(item.get("status") == "conflict" for item in option.place.get("suitabilityWarnings") or []),
        not option.displayed, (option.place.get("rank") or 0) < rank, option.place.get("rank") or 0,
    ), default=None)


# Applies all choices of a message to the trip. Normally it saves all of them or none and says so,
# but with partial it keeps the clear ones and asks about the rest. The order comes from the
# previous trip details, because Firestore does not keep the order of a map.
def apply_selections(
    text: str, context: TravelContext, state: dict, groups: list[dict[str, Any]], *, partial: bool = False,
) -> tuple[TravelContext, str, dict]:
    """With partial, the clear choices are saved and the unclear one is asked about."""
    if _OLD.search(text):
        raise SelectionClarification("I can use the current saved results. Which place name or number from the latest list do you mean?")
    require_latest = bool(state.get("hasPreviousResults")) and not _LATEST.search(text)
    available = _available_results(state, groups)
    retained = state.get("selectedResults", {})
    chosen = {}
    for group in context.request_groups:
        saved_ids = retained.get(group.id, {})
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
    questions = []
    newly_shown = {}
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
        try:
            matches = _reference(
                target, eligible, context, include_exact_hidden=modifying, require_latest=require_latest,
                chosen_order=[(key, identity) for key, ids in chosen.items() for identity in ids] if modifying else None,
            )
            replacements = []
            if separator:
                replacements = _reference(
                    replacement, [option for option in available if option.displayed
                                  and option.group_id == matches[0].group_id and option.identity not in chosen[option.group_id]],
                    context, require_latest=require_latest)
                if len(replacements) != 1:
                    raise SelectionClarification("Which one displayed card should replace the current selection?")
        except SelectionClarification as error:
            if modifying and str(error).startswith("I could not match"):
                names = list(dict.fromkeys(result.name for result in eligible))
                error = SelectionClarification(
                    f"You have chosen {_listed(names)}. Which one do you mean?" if len(names) > 1
                    else f"{names[0]} is the only place you have chosen so far. Do you mean that one?" if names
                    else "You haven't chosen that yet. Which displayed place would you like to choose?")
            if not partial:
                raise error
            if str(error).startswith("I could not match"):
                name = re.sub(r"^the\s+", "", target.strip(' "'), flags=re.I)
                error = SelectionClarification(f'I couldn\'t find "{name}" among the places shown. Which displayed place did you mean?')
            questions.append(str(error))
            continue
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
                           and candidate.identity not in ids and (candidate.group_id, candidate.identity) in current_pairs]
                new = replacements[0] if separator else _next_choice(
                    result, options, state.get("rejectedResults", {}).get(result.group_id, []))
                if new is None:
                    raise SelectionClarification(
                        f"No other saved card is available to replace {result.name}. "
                        "Your choice is still saved. Would you like me to search again for this group?"
                    )
                if not new.displayed:
                    newly_shown.setdefault(new.group_id, []).append(new.identity)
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
                item["message"].rstrip(".") + (f" ({item['evidence']})" if item.get("evidence") else "")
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

    if questions and not acknowledged:
        raise SelectionClarification(questions[0])
    updated_groups = [group.model_copy(update={"selected_place_ids": chosen[group.id]}) for group in context.request_groups]
    total = list(dict.fromkeys(identity for ids in chosen.values() for identity in ids))
    if coastal:
        names = " and ".join(dict.fromkeys(coastal))
        verb = "sit" if len(set(coastal)) > 1 else "sits"
        notice = f"{names} {verb} outside the area I can plan routes in."
        raise SelectionClarification(f"{notice} Nothing was changed. Which other displayed places in Sri Lanka should I use?")
    reply = ". ".join(dict.fromkeys(acknowledged)) + "."
    if concerns:
        reply += "\n\nWorth checking before you go\n" + "\n".join(concerns.values())
    if questions:
        reply += f"\n\n{questions[0]}"
    if not context.is_multi_day and len(total) > MAXIMUM_ITINERARY_STOPS:
        reply += (
            f" All {len(total)} choices are saved. A single-day itinerary supports up to "
            f"{MAXIMUM_ITINERARY_STOPS} stops. Which stops should I prioritize when planning the route?"
        )
    by_group = {}
    lookup = {(result.group_id, result.identity): result.place for result in available}
    for key, ids in chosen.items():
        if ids:
            by_group[key] = {identity: _saved_choice(lookup[key, identity]) for identity in ids}
    return (
        context.model_copy(update={"request_groups": updated_groups, "selected_place_ids": total}),
        reply,
        {**state, "selectedResults": by_group, **({"alternativeDisplays": {
            **state.get("alternativeDisplays", {}),
            **{key: list(dict.fromkeys([*state.get("alternativeDisplays", {}).get(key, []), *ids]))
               for key, ids in newly_shown.items()},
        }} if newly_shown else {})},
    )
