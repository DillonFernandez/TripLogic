"""Compares traveller preferences with the recorded place types."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from app.conversation_preference_rules import activity_presets, food_cuisine_key, food_exclusion_key
from app.place_categories import INTENT_CATEGORY_PRESETS
from app.recommendation_models import RecommendationRequest

_ACCESSIBILITY_TERMS = re.compile(
    r"\b(?:wheelchair\w*|accessib\w*|step[- ]free|curb cuts?|kerb cuts?|"
    r"wide (?:doors?|doorways?)|braille|hearing loops?|mobility access)\b", re.I,
)

@dataclass(frozen=True)
class PreferenceEvidence:
    matched: tuple[str, ...]
    unverified: tuple[str, ...]

    # Writes which wishes the place data supports and which it cannot confirm.
    def explanation(self) -> str:
        parts = []
        if self.matched:
            parts.append(f"Provider category evidence relevant to your preferences: {', '.join(self.matched)}.")
        if self.unverified:
            parts.append(
                f"Could not verify these requested details: {', '.join(self.unverified)}. "
                "Confirm directly with the venue if they are essential."
            )
        return " ".join(parts)


# Returns the usable categories of a place.
def _categories(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    raw = candidate.get("categories")
    if not isinstance(raw, list):
        return []
    return [
        category for category in raw
        if isinstance(category, dict) and isinstance(category.get("name"), str)
    ]


# Tells whether a place is listed for food the traveller wants to avoid.
def has_excluded_food_category(request: RecommendationRequest, candidate: dict[str, Any]) -> bool:
    excluded = {food_exclusion_key(value) for value in request.restaurant_food_avoidances} - {""}
    return bool(excluded and any(
        food_cuisine_key(category["name"]) in excluded for category in _categories(candidate)
    ))


# Splits text into words in singular form.
def _words(value: str) -> list[str]:
    irregular = {"galleries": "gallery", "monasteries": "monastery", "beaches": "beach", "churches": "church",
                 "historical": "historic"}
    words = re.findall(r"\w+", value.casefold())
    return [irregular.get(word, word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word)
            for word in words]


# Tells whether a wish names a category. All its words must appear in the category and the last word
# must be the same, so "museum" fits "History Museum".
def _names_category(value: str, category: str) -> bool:
    wanted, actual = _words(value), _words(category)
    wanted = {"historic place": ["historic", "site"], "viewpoint": ["scenic", "lookout"],
              "view point": ["scenic", "lookout"]}.get(" ".join(wanted), wanted)
    return bool(wanted and actual) and wanted[-1] == actual[-1] and set(wanted) <= set(actual)


_NATURE = re.compile(r"(?:quiet |peaceful |calm )?(?:nature|natural)(?: (?:places?|spots?|sites?|attractions?))?", re.I)
_NATURAL_PLACE = re.compile(
    r"\b(?:parks?|gardens?|lakes?|lagoons?|beach(?:es)?|forests?|nature|mountains?|waterfalls?|rivers?|wildlife|trails?)\b", re.I)
_KIND = r"(?: (?:places?|spots?|sites?|trails?|attractions?))?"
_BROAD_WISH = re.compile(rf"(?:wildlife|scenic|histor(?:y|ic|ical)|heritage){_KIND}", re.I)
_HIKING = re.compile(rf"(?:hik(?:es?|ing)|treks?|trekking){_KIND}", re.I)
_QUIET = re.compile(r"\b(?:quiet\w*|peaceful|calm|uncrowded|not (?:too )?(?:busy|crowded))\b", re.I)
_SPECIAL_MENU = re.compile(r"\b(?:fast food|pizza|burgers?|desserts?|ice cream|bakery|juice|tea|coffee|caf[eé]|bubble tea)\b", re.I)


_CLOCK_MEALS = {"breakfast", "brunch", "lunch", "dinner", "supper", "snack", "snacks", "meal"}


# Simplifies the name of a food, so accents and plural forms do not matter.
def _food_key(value: str) -> str:
    plain = "".join(letter for letter in unicodedata.normalize("NFKD", value) if not unicodedata.combining(letter))
    return re.sub(r"(?<=\w\w\w)s$", "", food_cuisine_key(plain))


# Returns the kinds of food or eatery asked for. A mealtime such as lunch is neither.
def _foods(request: RecommendationRequest) -> list[str]:
    """The kinds of food or eatery asked for. A mealtime such as lunch is neither."""
    return [value for value in (*request.restaurant_cuisine_preferences, *request.restaurant_meal_intents)
            if value.casefold().strip() not in _CLOCK_MEALS]


# Tells whether no place is listed for the wanted food.
def lacks_food_match(request: RecommendationRequest, candidates: list[dict[str, Any]]) -> bool:
    return bool(_foods(request)) and not any(food_match(request, candidate) == 0 for candidate in candidates)


# Returns 0 when the map data lists the wanted food, 1 when it says nothing and 2 when it
# lists something else.
def food_match(request: RecommendationRequest, candidate: dict[str, Any]) -> int:
    """0 when the map data lists the food asked for, 1 when it says nothing, 2 when it lists something else."""
    wanted = {_food_key(value) for value in _foods(request)}
    names = [category["name"] for category in _categories(candidate)]
    if not wanted or wanted & {_food_key(name) for name in names}:
        return 0
    return 2 if any(_SPECIAL_MENU.search(name) for name in names) else 1


_STAY_KINDS = {
    "hostel": "hostel", "resort": "resort", "guest house": "guesthouse", "guesthouse": "guesthouse",
    "villa": "villa", "homestay": "homestay", "home stay": "homestay", "bungalow": "bungalow",
    "bed and breakfast": "bed and breakfast", "motel": "motel",
}
_STAY_KIND = re.compile(rf"\b(?:{'|'.join(_STAY_KINDS)})s?\b", re.I)


# Returns the kind of stay that a wording names, such as "hostel". A plain "hotel" names no special kind.
def stay_kinds(*values: str) -> set[str]:
    return {_STAY_KINDS[match[0].casefold().removesuffix("s")] for value in values for match in _STAY_KIND.finditer(value)}


# Returns 0 when a place to stay is listed as the wanted kind and 1 when it is not.
def stay_match(request: RecommendationRequest, candidate: dict[str, Any]) -> int:
    wanted = stay_kinds(*request.place_preferences) if request.recommendation_type == "hotel" else set()
    return int(bool(wanted) and not wanted & stay_kinds(*(category["name"] for category in _categories(candidate))))


# Says plainly which wishes the map data cannot confirm for the places shown.
def unconfirmed_wishes_notice(
    request: RecommendationRequest, candidates: list[dict[str, Any]], query: str | None = None,
) -> str | None:
    """Says plainly which wishes the map data cannot confirm for the places shown."""
    notices = []
    if candidates and request.recommendation_type == "restaurant" and _foods(request):
        food = " or ".join(re.sub(r"\s+(?:restaurants?|cuisine)$", "", value, flags=re.I)
                           for value in dict.fromkeys(_foods(request)))
        listed = [candidate["name"] for candidate in candidates if food_match(request, candidate) == 0]
        if not listed:
            notices.append(f"I couldn't find a place listed for {food} here. These are other places to eat nearby, "
                           "so ask about the menu before you go.")
        elif len(listed) < len(candidates):
            names = " and ".join(listed) if len(listed) < 3 else f"The first {len(listed)}"
            notices.append(f"{names} {'is' if len(listed) == 1 else 'are'} listed for {food}. "
                           "The others are places to eat nearby, so ask about the menu before you go.")
    if candidates and request.recommendation_type == "hotel" and (kinds := stay_kinds(*request.place_preferences)):
        kind = " or ".join(sorted(kinds))
        listed = [candidate["name"] for candidate in candidates if stay_match(request, candidate) == 0]
        if not listed:
            notices.append(f"I couldn't find a place listed as a {kind} here. These are other places to stay nearby.")
        elif len(listed) < len(candidates):
            names = " and ".join(listed) if len(listed) < 3 else f"The first {len(listed)}"
            notices.append(f"{names} {f'is listed as a {kind}' if len(listed) == 1 else f'are listed as {kind}s'}. "
                           "The others are other places to stay nearby.")
    wishes = " ".join([query or "", *(category.name for category in request.categories), *request.place_preferences])
    if candidates and _QUIET.search(wishes):
        notices.append("The map data doesn't say how quiet a place is, so I can't promise these are quiet.")
    return " ".join(notices) or None


# Compares the wishes with the recorded categories. A category never proves access, a certificate,
# ingredients or allergy safety, nor how difficult an activity is, so such wishes stay unconfirmed.
def evaluate_preferences(
    request: RecommendationRequest,
    candidate: dict[str, Any],
) -> PreferenceEvidence:
    matched: list[str] = []
    unverified: list[str] = []
    needs = {value.casefold() for value in request.accessibility_needs}
    categories = [
        category for category in _categories(candidate)
        if category["name"].casefold() not in needs and not _ACCESSIBILITY_TERMS.search(category["name"])
    ]
    if request.recommendation_type == "restaurant":
        positive = (*request.restaurant_cuisine_preferences, *request.restaurant_meal_intents,
                    *request.place_preferences)
        for value in positive:
            evidence = next(
                (category["name"] for category in categories
                 if _food_key(category["name"]) == _food_key(value)),
                None,
            )
            if evidence:
                matched.append(evidence)
            else:
                unverified.append(value)
        dietary = request.restaurant_dietary_requirements
        for value in dietary:
            key = food_cuisine_key(value)
            matched.extend(
                category["name"] for category in categories
                if food_cuisine_key(category["name"]) == key
                or (key in {"vegan", "vegetarian"}
                    and food_cuisine_key(category["name"]) == "vegan and vegetarian")
            )
        unverified.extend(dietary)
        unverified.extend(f"exclusion of {value}" for value in request.restaurant_food_avoidances)
    elif request.recommendation_type == "hotel":
        for value in request.place_preferences:
            evidence = next(
                (category["name"] for category in categories
                 if _names_category(value, category["name"])),
                None,
            )
            if evidence:
                matched.append(evidence)
            else:
                unverified.append(value)
    else:
        other_kinds = []
        for value in request.place_preferences:
            ids = {
                category_id
                for preset in activity_presets((value,))
                for category_id in INTENT_CATEGORY_PRESETS[preset]
            }
            relevant_names = [
                category["name"] for category in categories
                if category.get("id") in ids or ids and _names_category(value, category["name"])
            ]
            if _NATURE.fullmatch(value.strip()):
                relevant_names = list(dict.fromkeys([
                    *relevant_names, *(category["name"] for category in categories if _NATURAL_PLACE.search(category["name"]))]))
            matched.extend(relevant_names)
            plain = value.strip()
            if relevant_names and (_NATURE.fullmatch(plain) or _BROAD_WISH.fullmatch(plain)
                                   or _HIKING.fullmatch(plain) and "Hiking Trail" in relevant_names):
                continue
            if ids and not relevant_names:
                other_kinds.append(value)
            if not any(_names_category(value, name) for name in relevant_names):
                unverified.append(value)
        # A search for temples and nature wants either, so a lake is not expected to be a temple as well.
        if matched:
            unverified = [value for value in unverified if value not in other_kinds]
    return PreferenceEvidence(tuple(dict.fromkeys(matched)), tuple(dict.fromkeys(unverified)))
