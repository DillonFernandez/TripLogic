"""Select pages from the previously ranked, confirmed conversation results."""
from __future__ import annotations

from hashlib import sha256
import json
import re
from typing import Any

from app.conversation_models import TravelContext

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


def _normalize(value: str) -> str:
    return " ".join(re.findall(r"[\w]+", value.casefold()))


def _terms(value: str) -> set[str]:
    return {
        "activity" if word == "activities" else word.removesuffix("s") if len(word) > 3 else word
        for word in _normalize(value).split() if word not in _IGNORED
    }


def pagination_target(text: str, recent_messages: tuple[str, ...]) -> str | None:
    normalized = _normalize(text).removeprefix("please ").removesuffix(" please")
    match = _MORE.fullmatch(normalized)
    if match:
        target = match[1] or ""
        # Keep composite commands and new discovery requirements in the normal
        # action validator rather than treating them as a saved-results read.
        if not re.search(r"\b(?:and|or|but|instead|cheaper|quieter|closer|nearby|replace|remove|add|with|without)\b", target):
            return target
    if recent_messages and recent_messages[-1].startswith(f"Assistant: {GROUP_QUESTION}"):
        if len(normalized.split()) <= 8 and _terms(normalized).intersection(_KIND):
            if not re.search(r"\b(?:no|not|new|change|replace|add|remove|book|and|or|but)\b", normalized):
                return normalized
    return None


def _digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def context_key(context: TravelContext) -> str:
    facts = context.model_dump(mode="json", exclude={
        "selected_place_ids",
        "revision", "awaiting_trip_decision", "stage", "missing_fields", "uncertainties",
        "confirmation_summary", "is_confirmed",
    })
    for group in facts["request_groups"]:
        # Empty legacy selection fields are part of existing IB08 digests.
        group["selected_place_ids"] = []
    facts["selected_place_ids"] = []
    return _digest(facts)


def ranked_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for group in groups:
        result = group["result"]
        unique = {}
        for place in [*result.get("topRecommendations", []), *result.get("moreRecommendations", [])]:
            if identity := place.get("fsqId") or place.get("id"):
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


def new_state(context: TravelContext, assistant_id: str, groups: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "contextKey": context_key(context), "assistantMessageId": assistant_id,
        "poolDigest": _digest(groups),
        "cursors": {group["requestGroupId"]: len(group["result"]["topRecommendations"]) for group in groups},
    }


def matches_pool(state: dict, groups: Any) -> bool:
    return isinstance(groups, list) and _digest(groups) == state.get("poolDigest")


def next_page(
    target: str, context: TravelContext, state: dict, groups: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]], dict | None]:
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
        # Generic kinds can identify a group; a specific interest, cuisine or
        # locality must actually match the saved request.
        generic_kinds = {word for word in terms if word in _KIND and word not in {"temple", "nature", "resort"}}
        if all(_KIND[word] == kind for word in generic_kinds) and terms - generic_kinds <= label_terms:
            candidates.append((group, request_group))

    if len(candidates) != 1:
        return GROUP_QUESTION, [], None
    group, request_group = candidates[0]
    key = request_group.id
    result = group["result"]
    places = [*result["topRecommendations"], *result["moreRecommendations"]]
    cursor = state["cursors"][key]
    page = places[cursor:cursor + PAGE_SIZE]
    if not page:
        return f"There are no more saved recommendations for {request_group.query}.", [], None

    updated = {**state, "cursors": {**state["cursors"], key: cursor + len(page)}}
    page_group = {**group, "result": {
        **result, "topRecommendations": page, "moreRecommendations": [], "count": len(page),
    }}
    if cursor + len(page) == len(places):
        text = "These are the last saved recommendations for this group."
    else:
        text = "Here are the next ranked recommendations."
    return text, [page_group], updated
