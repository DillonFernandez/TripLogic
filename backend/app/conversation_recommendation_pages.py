"""Shows more saved results without searching again."""

from __future__ import annotations

from hashlib import sha256
import json
import re
from typing import Any

from pydantic.alias_generators import to_camel

from app.conversation_models import MAXIMUM_REQUESTED_RECOMMENDATIONS, TravelContext
from app.conversation_legacy_fields import RETIRED_COUNT_KEYS, strip_retired_card_data
from app.traveller_preferences import _normalize

PAGE_SIZE = 3
GROUP_QUESTION = "Which recommendation group would you like to see more of?"
_MORE = re.compile(
    r"^(?:(?:please )?(?:(?:can|could|would) you )?"
    r"(?:show|find|give|list|see)(?: me)? |(?:i (?:want|would like) (?:to see )?)?)"
    r"(?:(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|some|a few) )?"
    r"(?:more|different|additional|next)(?: (.+))?$"
)
_GENERIC = {"", "option", "options", "recommendation", "recommendations", "result", "results", "places"}
_KIND = {
    "hotel": "hotel", "accommodation": "hotel", "resort": "hotel",
    "restaurant": "restaurant", "food": "restaurant", "dining": "restaurant",
    "attraction": "attraction", "activity": "attraction", "activities": "attraction",
    "temple": "attraction", "nature": "attraction",
}
_IGNORED = {"the", "please", "option", "options", "recommendation", "recommendations", "result", "results", "place", "places", "group", "in", "for"}
_REJECTION_GROUP_QUESTION = f"{GROUP_QUESTION} I have not recorded a rejection yet."
_REJECTION = re.compile(
    r"(?:i (?:do not|don t|dont) (?:really )?like (?:these|those|them|any of (?:these|those|them))(?: (.+))?"
    r"|none of (?:these|those)(?: (.+?))? (?:suits?|works? for) me"
    r"|reject (?:these|those)(?: (.+))?)"
)
_ASKS_FOR_OTHERS = re.compile(
    r" (?:(?:so|and|please|can you|could you) )*(?:show|give|find|suggest)(?: me)?"
    r"(?: some| the)?(?: (?:other|others|different|more|new)(?: (?:ones|options))?| something (?:else|different))$"
)


# Returns the meaningful words in singular form, so "temple" and "temples" match.
def _terms(value: str) -> set[str]:
    return {
        "activity" if word == "activities" else word.removesuffix("s") if len(word) > 3 else word
        for word in _normalize(value).split() if word not in _IGNORED
    }


# Finds what the traveller wants to see more of, or returns None for any other message.
# Combined commands and new requirements go through the full message check, because saved
# results cannot answer them.
def pagination_target(text: str, recent_messages: tuple[str, ...]) -> str | None:
    normalized = _normalize(text).removeprefix("please ").removesuffix(" please")
    match = _MORE.fullmatch(normalized)
    if match:
        target = match[1] or ""
        if not re.search(r"\b(?:and|or|but|instead|cheaper|quieter|closer|nearby|replace|remove|add|with|without)\b", target):
            return target
    if recent_messages and recent_messages[-1].startswith(f"Assistant: {GROUP_QUESTION}"):
        if len(normalized.split()) <= 8 and _terms(normalized).intersection(_KIND):
            if not re.search(r"\b(?:no|not|new|change|replace|add|remove|book|and|or|but)\b", normalized):
                return normalized
    return None


# Finds what the traveller rejects in a message such as "I don't like these".
def rejection_target(text: str, recent_messages: tuple[str, ...]) -> str | None:
    if "?" in text:
        return None
    normalized = _normalize(text).removeprefix("please ").removesuffix(" please")
    if match := _REJECTION.fullmatch(_ASKS_FOR_OTHERS.sub("", normalized)):
        target = next((value for value in match.groups() if value), "")
        if not re.search(r"\b(?:and|but|unless|if|because|instead|except)\b", target):
            return target
    target = pagination_target(text, recent_messages)
    if target is not None and (
        re.search(r"\bdifferent\b", normalized)
        or (recent_messages and recent_messages[-1].startswith(f"Assistant: {_REJECTION_GROUP_QUESTION}"))
    ):
        return target
    return None


# Creates a check value for saved data.
def _digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


# Returns the trip details that affect a search, without choices and status. The empty lists stay
# because older saved results included them in their check value.
def _context_facts(context: TravelContext) -> dict:
    facts = context.model_dump(mode="json", exclude={
        "selected_place_ids",
        "revision", "awaiting_trip_decision", "stage", "missing_fields", "uncertainties",
        "confirmation_summary", "is_confirmed", "destination_image",
    })
    for group in facts["request_groups"]:
        group["selected_place_ids"] = []
    facts["selected_place_ids"] = []
    return facts


# Creates a check value that shows whether saved results still fit the trip.
def context_key(context: TravelContext) -> str:
    return _digest(_context_facts(context))


# Returns the page state if it still fits the trip. Results saved before the traveller details
# changed are recognised and updated.
def restore_page_context(paging: dict, context: TravelContext, saved_context: dict | None) -> dict | None:
    current_key = context_key(context)
    old_key = paging.get("contextKey")
    if old_key == current_key:
        return paging
    if not isinstance(saved_context, dict):
        return None
    facts = _context_facts(context)
    for key in RETIRED_COUNT_KEYS & saved_context.keys():
        facts["traveller_count"] = saved_context[key]
    if {"cycling", "wheelchair"} & set(saved_context.get("travelModes", saved_context.get("travel_modes")) or ()):
        for key in ("travel_modes", "accessibility_needs", "unresolved_travel_mode"):
            facts[key] = saved_context.get(to_camel(key), saved_context.get(key, facts[key]))
    facts["travel_party_description"] = saved_context.get("travelPartyDescription", saved_context.get("travel_party_description"))
    if _digest(facts) != old_key:
        return None
    migrated = {**paging, "contextKey": current_key}
    if migrated.get("alternativeEvidenceKey") == old_key:
        migrated["alternativeEvidenceKey"] = current_key
    if "cycling" in facts["travel_modes"]:
        migrated.setdefault("searchedModes", facts["travel_modes"])
    return strip_retired_card_data(migrated)


# Prepares the results for paging without repeated places or more than the traveller asked for.
def ranked_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for group in groups:
        result = group["result"]
        unique = {}
        for place in [*result.get("topRecommendations", []), *result.get("moreRecommendations", [])]:
            if identity := place.get("id"):
                unique.setdefault(identity, place)
        places = list(unique.values())
        count = group.get("requestedCount")
        if count is not None:
            places = places[:count]
        normalized.append({**group, "result": {
            **result, "count": len(places),
            "topRecommendations": places[:PAGE_SIZE], "moreRecommendations": places[PAGE_SIZE:],
        }, "paged": True})
    return normalized


# Creates the page state for new results.
def new_state(context: TravelContext, assistant_id: str, groups: list[dict[str, Any]]) -> dict[str, Any]:
    facts_key = context_key(context)
    return {
        "contextKey": facts_key, "alternativeEvidenceKey": facts_key, "assistantMessageId": assistant_id,
        "poolDigest": _digest(groups),
        "cursors": {group["requestGroupId"]: len(group["result"]["topRecommendations"]) for group in groups},
        **({"constraintRankingKey": key} if (key := constraint_ranking_key(context)) else {}),
    }


# Creates a check value for access needs and special requirements, which change the order
# of the results.
def constraint_ranking_key(context: TravelContext) -> str | None:
    if context.custom_constraints or context.accessibility_needs:
        return _digest([context.accessibility_needs, [item.model_dump(mode="json") for item in context.custom_constraints]])
    return None


# Tells whether the saved results are unchanged and hold no data of retired providers.
def matches_pool(state: dict, groups: Any) -> bool:
    return (isinstance(groups, list) and _digest(groups) == state.get("poolDigest")
            and groups == strip_retired_card_data(groups))


# Finds the group that is meant and returns its next cards. A general word such as "hotels" can name
# a group, but a specific interest, cuisine or town must match the saved search, and the group's own
# town counts first. "These" means every group in the last reply.
def next_page(
    target: str, context: TravelContext, state: dict, groups: list[dict[str, Any]],
    *, rejection: bool = False,
) -> tuple[str, list[dict[str, Any]], dict | None]:
    if "constraintRankingKey" in state and state["constraintRankingKey"] != constraint_ranking_key(context):
        return ("The saved recommendations were ranked for earlier constraints. "
                "Ask for fresh recommendations before choosing more places.", [], None)
    terms = _terms(target)
    generic = _normalize(target) in _GENERIC or not terms
    candidates = []
    context_groups = {group.id: group for group in context.request_groups}
    for group in groups:
        request_group = context_groups.get(group["requestGroupId"])
        if request_group is None:
            continue
        labels = [request_group.query, *request_group.preferences, *request_group.cuisine_preferences]
        if request_group.search_location is not None:
            labels.append(request_group.search_location.display_name)
        if generic:
            candidates.append((group, request_group))
            continue
        label_terms = _terms(" ".join(labels))
        kind = request_group.kind.value
        generic_kinds = {word for word in terms if word in _KIND and word not in {"temple", "nature", "resort"}}
        if all(_KIND[word] == kind for word in generic_kinds) and terms - generic_kinds <= label_terms:
            candidates.append((group, request_group))

    if len(candidates) > 1 and not generic:
        own_town = [pair for pair in candidates if (place := pair[1].search_location) is not None
                    and (town := _terms(place.locality_name or place.display_name.split(",")[0])) and town <= terms]
        candidates = own_town or candidates
    if rejection and generic and len(candidates) > 1:
        latest = state.get("latestGroups", [])
        return _pages_of([pair for pair in candidates if pair[1].id in latest] or candidates, state, rejection=True)
    if len(candidates) != 1:
        return (_REJECTION_GROUP_QUESTION if rejection else GROUP_QUESTION), [], None
    return _page_of(*candidates[0], state, rejection=rejection)


# Returns the next saved cards of each group without rejecting the ones on screen.
def next_pages(
    group_ids: list[str], context: TravelContext, state: dict, groups: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]], dict | None]:
    """The next saved cards of each group, without rejecting the ones on screen."""
    wanted = {group.id: group for group in context.request_groups if group.id in group_ids}
    return _pages_of([(group, wanted[group["requestGroupId"]]) for group in groups
                      if group["requestGroupId"] in wanted], state, rejection=False)


# Combines the next cards of several groups in one reply and names the groups that have none left.
def _pages_of(pairs: list[tuple], state: dict, *, rejection: bool) -> tuple[str, list[dict[str, Any]], dict | None]:
    updated, pages, finished, final = state, [], [], None
    for group, request_group in pairs:
        text, page, changed = _page_of(group, request_group, updated, rejection=rejection)
        updated = changed or updated
        if page:
            pages.extend(page)
        else:
            finished.append(request_group.query)
            final = text
    if not pages:
        return final or GROUP_QUESTION, [], updated if updated is not state else None
    text = "Here are the next ranked options for each group."
    if len(pages) == 1:
        text = "Here are the next ranked recommendations."
    if rejection:
        text = f"I won't show those again. {text}"
    if finished:
        text += f" There are no other saved recommendations for {' or '.join(finished)}."
    return text, pages, {**updated, "latestGroups": [page["requestGroupId"] for page in pages]}


# Returns the next cards of one group. After a rejection, the cards on screen are remembered so they
# are not shown again.
def _page_of(
    group: dict[str, Any], request_group: Any, state: dict, *, rejection: bool,
) -> tuple[str, list[dict[str, Any]], dict | None]:
    key = request_group.id
    result = group["result"]
    places = [*result["topRecommendations"], *result["moreRecommendations"]]
    cursor = state["cursors"][key]
    if rejection:
        window_start = state.get("pageStarts", {}).get(key, max(0, cursor - PAGE_SIZE))
        displayed = [place.get("id") for place in places[window_start:cursor]]
        previous_rejections = state.get("rejectedResults", {})
        known = previous_rejections.get(key, [])
        rejected = list(dict.fromkeys([*known, *(identity for identity in displayed if identity)]))
    else:
        rejected = known = []
    page = places[cursor:cursor + PAGE_SIZE]
    updated = state
    if rejection and rejected != known:
        updated = {**state, "rejectedResults": {**previous_rejections, key: rejected}}
    if not page:
        if rejection:
            message = "I recorded that rejection. " if updated is not state else ""
            return (message + f"There are no other saved recommendations for {request_group.query}. "
                    "What should change about the search for this group?", [], updated if updated is not state else None)
        message = f"There are no more saved recommendations for {request_group.query}."
        if (request_group.requested_count or MAXIMUM_REQUESTED_RECOMMENDATIONS) < MAXIMUM_REQUESTED_RECOMMENDATIONS:
            message += f" You asked for {request_group.requested_count}, so tell me a higher number and I can look further."
        return message, [], None

    updated = {
        **updated,
        "cursors": {**state["cursors"], key: cursor + len(page)},
        "pageStarts": {**state.get("pageStarts", {}), key: cursor},
        "latestGroups": [key],
    }
    page_group = {**group, "result": {
        **result, "topRecommendations": page, "moreRecommendations": [], "count": len(page),
    }}
    if cursor + len(page) == len(places):
        text = "These are the last saved recommendations for this group."
    else:
        text = "Here are the next ranked recommendations."
    if rejection and rejected != known:
        text = "I recorded that rejection for this group. " + text
    return text, [page_group], updated
