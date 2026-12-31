"""Learns travel preferences from repeated choices and applies them."""

from dataclasses import dataclass
from hashlib import sha256
import re

from app.place_quality import disputed_attraction


@dataclass(frozen=True)
class PreferenceFacet:
    group: str
    label: str
    categories: tuple[str, ...]


FACETS = {
    "museums": PreferenceFacet("attraction", "Museums", ("museum", "history museum", "art museum", "science museum")),
    "parks": PreferenceFacet("attraction", "Parks and gardens", ("park", "garden", "botanical garden", "national park")),
    "temples": PreferenceFacet("attraction", "Temples", ("buddhist temple", "hindu temple", "temple")),
    "galleries": PreferenceFacet("attraction", "Art galleries", ("art gallery",)),
    "beaches": PreferenceFacet("attraction", "Beaches", ("beach",)),
    "seafood": PreferenceFacet("restaurant", "Seafood", ("seafood restaurant",)),
    "sriLankan": PreferenceFacet("restaurant", "Sri Lankan cuisine", ("sri lankan restaurant",)),
    "indian": PreferenceFacet("restaurant", "Indian cuisine", ("indian restaurant", "south indian restaurant", "north indian restaurant")),
    "italian": PreferenceFacet("restaurant", "Italian cuisine", ("italian restaurant",)),
    "cafes": PreferenceFacet("restaurant", "Cafés", ("café", "cafe", "coffee shop")),
    "resorts": PreferenceFacet("hotel", "Resorts", ("resort", "beach resort")),
    "guestHouses": PreferenceFacet("hotel", "Guest houses", ("guest house", "guesthouse", "bed and breakfast")),
    "hostels": PreferenceFacet("hotel", "Hostels", ("hostel",)),
}
REUSE_QUESTION = "Would you like me to use your usual travel preferences for this request?"
_GENERIC_QUERIES = {
    "attraction": {"attractions", "places", "things to do", "sightseeing", "activities", "tourist attractions", "places to visit"},
    "restaurant": {"restaurants", "food", "places to eat", "dining", "food places", "restaurant"},
    "hotel": {"hotels", "hotel", "accommodation", "places to stay", "lodging"},
}


# Reduces text to plain lower-case words.
def _normalize(value: str) -> str:
    return " ".join(re.findall(r"\w+", value.casefold()))


# Returns the kinds of preference a card stands for, using only its recorded types. A search word or
# a venue name proves nothing about food, facilities or access. Older cards with a wrong label stay
# readable, but nothing is learned from them.
def card_facets(place: dict, group: str) -> set[str]:
    if group == "attraction" and any(
        isinstance(item, dict) and disputed_attraction(place.get("id"), place.get("name"), item.get("name"))
        for item in place.get("categories", [])
    ):
        return set()
    names = {_normalize(item["name"]) for item in place.get("categories", [])
             if isinstance(item, dict) and isinstance(item.get("name"), str)}
    if group == "attraction" and any(name.endswith(" museum") for name in names):
        names.add("museum")
    return {key for key, facet in FACETS.items() if facet.group == group and names.intersection(facet.categories)}


# Returns the learned preferences. A choice counts after two occasions and only if it does
# not contradict itself.
def activated(learning: dict) -> dict[str, str]:
    result = {}
    for key in FACETS:
        choices = learning.get(key, {})
        like, avoid = (len(choices.get(polarity, [])) >= 2 for polarity in ("like", "avoid"))
        if like != avoid:
            result[key] = "like" if like else "avoid"
    return result


# Counts the likes and avoidances behind the learned preferences. A single choice is not a preference yet,
# but the category ranking may use it.
def choice_counts(profile: dict) -> dict[str, tuple[int, int]]:
    if not profile.get("learningEnabled", True):
        return {}
    return {key: tuple(min(len(choices.get(polarity, [])), 2) for polarity in ("like", "avoid"))
            for key, choices in profile.get("learning", {}).items() if key in FACETS}


# Adds new choices to the learned ones. One message counts once for each kind, and two are enough,
# which also limits the data that is kept.
def aggregate_events(profile: dict, events: list[tuple[str, str, tuple[str, ...]]]) -> dict | None:
    if not profile.get("learningEnabled", True):
        return None
    previous = profile.get("learning", {})
    learned = {key: dict(value) for key, value in previous.items() if key in FACETS}
    for key, polarity, identities in events:
        choices = learned.setdefault(key, {})
        occurrences = choices.get(polarity, [])
        seen = {value for occurrence in occurrences for value in occurrence["cards"]}
        novel = sorted(set(identities) - seen)
        if novel and len(occurrences) < 2:
            choices[polarity] = [*occurrences, {"cards": novel}]
    return learned if learned != previous else None


# Turns chosen and rejected cards into learning events. The cards are saved only as hashed IDs.
def collect_events(chat_id: str, cards: list[tuple[str, str, str, dict]]) -> list[tuple[str, str, tuple[str, ...]]]:
    events: dict[tuple[str, str], set[str]] = {}
    for group, identity, polarity, place in cards:
        from app.conversation_legacy_fields import legacy_card
        if legacy_card(place):
            continue
        card = sha256(f"{chat_id}/{identity}".encode()).hexdigest()
        for key in card_facets(place, group):
            events.setdefault((key, polarity), set()).add(card)
    return [(key, polarity, tuple(sorted(cards))) for (key, polarity), cards in sorted(events.items())]


# Returns the usual preferences for a general search. A traveller who asks for something specific
# gets exactly that.
def usual_preferences(profile: dict, context, group) -> dict[str, str]:
    if not profile or _normalize(group.query) not in _GENERIC_QUERIES.get(group.kind.value, set()):
        return {}
    if (context.preferences or context.avoidances
            or any(_normalize(value) != "no specific preference" for value in group.preferences)
            or group.cuisine_preferences
            or group.dietary_requirements or group.food_avoidances):
        return {}
    learned = (activated(profile.get("learning", {}))
               if profile.get("learningEnabled", True) else {})
    merged = {**learned, **profile.get("manual", {})}
    return {key: value for key, value in merged.items() if key in FACETS and FACETS[key].group == group.kind.value}


# Writes the preferences as short sentences for the AI.
def preference_labels(profile: dict | None) -> list[str]:
    if not profile:
        return []
    learned = activated(profile.get("learning", {})) if profile.get("learningEnabled", True) else {}
    return [f"{'Avoids' if value == 'avoid' else 'Likes'} {FACETS[key].label}"
            for key, value in {**learned, **profile.get("manual", {})}.items() if key in FACETS]


# Tells whether the traveller asks what the app knows about them. Only then does the AI see the saved
# preferences, so it cannot use them for a trip before the traveller agreed.
def asks_about_preferences(text: str) -> bool:
    return bool(re.search(r"\b(?:prefer\w*|remember\w*|learn\w*|saved|usual\w*|know (?:about|of) me|my (?:likes|dislikes|taste|profile)|(?:do|did) i (?:usually )?(?:like|dislike|avoid|enjoy))\b", text, re.I))


# Reads whether the traveller wants to use their usual preferences. A plain yes or no counts only
# after that question was asked.
def reuse_reply(text: str, pending: bool) -> bool | None:
    normalized = _normalize(text)
    if normalized in {"use my usual preferences", "use my saved preferences"}:
        return True
    if normalized in {"skip my usual preferences", "ignore my saved preferences"}:
        return False
    if pending and "?" not in text:
        if normalized in {"yes", "yes please", "sure", "use them", "yes use them", "yes use my usual preferences"}:
            return True
        if normalized in {"no", "no thanks", "skip them", "not this time", "no skip them"}:
            return False
    return None


# Finds what the traveller accepts, as in "I accept the temple". Accepting the summary or the plan
# is not about a card.
def explicit_card_acceptance(text: str) -> str | None:
    if "?" in text:
        return None
    match = re.fullmatch(r"(?:i )?(?:accept|approve) (.+)", _normalize(text))
    if not match or match[1] in {"the summary", "the trip details", "the plan", "the overrun", "the route",
                                "this summary", "this plan", "these trip details"}:
        return None
    return match[1]
