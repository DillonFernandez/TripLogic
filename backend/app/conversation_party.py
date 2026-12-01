"""Validation and literal facts for traveller composition in chat."""
from __future__ import annotations

import re

from app.traveller_limits import MAXIMUM_HOTEL_TRAVELLERS, MAXIMUM_TRIP_TRAVELLERS

_WORDS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMBER = (
    r"(?:[+-]?\d+(?:\.\d+)?|(?:" + "|".join(_TENS)
    + r")(?:[ -](?:" + "|".join(_WORDS[1:10]) + r"))?|"
    + "|".join(_WORDS) + ")"
)
_PEOPLE = r"travell?ers?|people|persons?|guests?|of us"
_COUNT = re.compile(rf"(?<![\w.])(?P<count>{_NUMBER})\s+(?:{_PEOPLE})\b", re.I)
_COUNT_RANGE = re.compile(rf"(?<![\w.]){_NUMBER}\s+(?:or|to)\s+{_NUMBER}\s+(?:{_PEOPLE})\b", re.I)
_SHORT_COUNT = re.compile(
    rf"(?:actually\s+)?(?:make (?:it|that)\s+)?(?P<count>{_NUMBER})(?:\s+in total)?[.!]?",
    re.I,
)
_AGE = re.compile(
    r"(?<![-\w])(?:age[ds]?\s+(\d{1,3}(?:\s*(?:,\s*(?:and\s+)?|and\s+)\d{1,3})*)"
    r"|(\d{1,3})[- ]years?[- ]old)\b",
    re.I,
)
_AGE_CHANGE = re.compile(
    r"\b(?:age|aged|age of)\s+(\d{1,3})\s+(?:to|should be|is now|is)\s+(\d{1,3})\b", re.I,
)
COUNT_ISSUES = (
    "The traveller count ", "Hotel recommendations support ",
    "The stated total ", "The supplied ages outnumber ",
)
PARTY_ISSUES = (*COUNT_ISSUES, "The supplied ages ", "Which traveller's age ")


def _count_number(value: str) -> int | None:
    value = value.casefold()
    if re.fullmatch(r"[+-]?\d{1,6}", value):
        return int(value)
    parts = value.replace("-", " ").split()
    if value in _WORDS:
        return _WORDS.index(value)
    if parts and parts[0] in _TENS:
        return 20 + _TENS.index(parts[0]) * 10 + (_WORDS.index(parts[1]) if len(parts) == 2 else 0)
    return None


def count_problem(count: int | None, *, hotel: bool) -> str | None:
    if count is None:
        return None
    if not 1 <= count <= MAXIMUM_TRIP_TRAVELLERS:
        return f"The traveller count must be a whole number from 1 to {MAXIMUM_TRIP_TRAVELLERS}. How many people are travelling?"
    if hotel and count > MAXIMUM_HOTEL_TRAVELLERS:
        return f"Hotel recommendations support up to {MAXIMUM_HOTEL_TRAVELLERS} travellers. What is the correct count, or should I leave hotels out?"
    return None


def literal_count(message: str, *, expecting_count: bool) -> tuple[int | None, str | None]:
    if _COUNT_RANGE.search(message):
        return None, "The stated total has more than one value. How many people are travelling in total?"
    matches = list(_COUNT.finditer(message))
    short = _SHORT_COUNT.fullmatch(message.strip()) if expecting_count else None
    if short:
        matches.append(short)
    if not matches:
        return None, None
    # For an explicit correction, compare the new count only.
    if len(matches) > 1 and re.search(r"\b(?:instead|actually|make it|make that)\b", message, re.I):
        matches = matches[-1:]
    numbers = {_count_number(match["count"]) for match in matches}
    if None in numbers:
        return None, count_problem(0, hotel=False)
    if len(numbers) > 1:
        return None, "The stated total has more than one value. How many people are travelling in total?"
    return numbers.pop(), None


def composition_problem(message: str, explicit_total: int | None) -> str | None:
    if explicit_total is None:
        return None
    # Only add disjoint, explicitly enumerated adult/child counts. Colleagues,
    # relatives and ages can overlap with those counts.
    implied_total = None
    if re.search(r"\b(?:just me|travelling alone|traveling alone)\b", message, re.I):
        implied_total = 1
    elif re.search(r"\b(?:as a couple|just the two of us)\b", message, re.I):
        implied_total = 2
    if implied_total is not None and implied_total != explicit_total:
        return "The stated total conflicts with your party description. How many people are travelling?"
    parts = re.search(rf"\b({_NUMBER})\s+adults?\s+and\s+({_NUMBER})\s+(?:children|kids?)\b", message, re.I)
    if parts:
        adults, children = map(_count_number, parts.groups())
        if adults is not None and children is not None and adults + children != explicit_total:
            return "The stated total differs from the number of adults and children. What is the correct total and breakdown?"
    return None


def is_literal_party_correction(message: str, *, expecting_count: bool) -> bool:
    message = message.strip().rstrip(".!")
    if expecting_count and _SHORT_COUNT.fullmatch(message):
        return True
    return bool(
        re.fullmatch(rf"(?:actually\s+)?(?:we are|there are|make that)\s+{_NUMBER}\s+(?:{_PEOPLE})", message, re.I)
        or re.fullmatch(r"change (?:the )?age (?:of )?\d{1,3} to \d{1,3}", message, re.I)
    )


def literal_ages(message: str, previous: list[int]) -> tuple[list[int], str | None]:
    correction = _AGE_CHANGE.search(message)
    if correction:
        old, new = map(int, correction.groups())
        if previous.count(old) != 1:
            return previous, "Which traveller's age should change? Please provide the corrected ages."
        return [new if age == old else age for age in previous], None
    if not re.search(
        r"\b(?:I am|I'm|we|party|group|us|child(?:ren)?|kids?|adults?|travell?ers?|"
        r"grandparents?|grandma|grandpa|daughter|son|parents?|colleagues?|friend|family|our)\b",
        message, re.I,
    ) and not (
        previous and re.fullmatch(r"(?:ages?|aged)\s+[\d,\s]+(?:and\s+\d+)?[.!]?", message.strip(), re.I)
    ):
        return previous, None
    ages = [int(value) for match in _AGE.finditer(message)
            for value in re.findall(r"\d+", match[1] or match[2])]
    if not ages:
        return previous, None
    if len(ages) > MAXIMUM_TRIP_TRAVELLERS:
        return previous, "The supplied ages exceed the supported group size. Which ages should I use?"
    if re.search(r"\b(?:another|additional)\b", message, re.I):
        ages = [*previous, *ages]
    elif len(ages) == 1 and len(previous) > 1 and ages[0] not in previous:
        return previous, "Which traveller's age should change? Please provide the corrected ages."
    elif len(ages) == 1 and len(previous) > 1:
        return previous, None
    if len(ages) > MAXIMUM_TRIP_TRAVELLERS:
        return previous, "The supplied ages exceed the supported group size. Which ages should I use?"
    return ages, None


def correct_description_age(description: str, message: str) -> str:
    correction = _AGE_CHANGE.search(message)
    if not correction:
        return description
    old, new = correction.groups()
    return _AGE.sub(
        lambda match: re.sub(rf"\b{old}\b", new, match[0]),
        description,
    )
