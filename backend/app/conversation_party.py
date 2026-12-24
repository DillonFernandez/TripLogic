"""Keeps who is travelling, how many were stated and their ages."""

from __future__ import annotations

import re

from app.conversation_time_parser import NUMBER_WORDS, QUANTITY_PATTERN

MAXIMUM_RECORDED_AGES = 50
_PARTY_NOUN = (r"(?:(?:adult |young |senior )?(?:travell?ers?|people|persons?|guests?|"
               r"friends?|colleagues?|coworkers?|co-workers?|families|parents?|siblings?|"
               r"children|kids?|adults?|teenagers?|seniors?|grandparents?|couples?)|of us)")
_CARDINAL = r"(?:[+-]?\d+(?:\.\d+)?|" + "|".join(word for word in NUMBER_WORDS if len(word) > 2) + r")"
_QUANTIFIED_PARTY = re.compile(
    rf"(?<![\w.]){_CARDINAL}(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?"
    rf"(?:\s+(?:or|to)\s+{_CARDINAL})?\s+(?={_PARTY_NOUN}\b)", re.I,
)
_GENERIC_PARTY = re.compile(
    r"(?:actually\s+)?(?:(?:we are|there are|make that|it is|just)\s+)?"
    r"(?:travell?ers?|people|persons?|guests?|of us)(?:\s+in total)?[.!]?", re.I,
)
_GROUP_SIZE = re.compile(rf"\b(?:a )?(?:group|party) of\s+{_CARDINAL}\b(?![ -](?:year|years)\b)", re.I)
_COUNT_QUESTION = re.compile(
    r"\b(?:headcount|(?:party|group) size|number of (?:travellers?|travelers?|people|guests?)|"
    r"how many (?:\w+ ){0,2}(?:travellers?|travelers?|people|guests?|adults?|children|friends?|colleagues?)|"
    r"how many (?:are |will be )?(?:in|joining) (?:your|the) (?:party|group))\b", re.I,
)
_AGE = re.compile(
    r"(?<![-\w])(?:age[ds]?\s+(\d{1,3}(?:\s*(?:,\s*(?:and\s+)?|and\s+)\d{1,3})*)"
    r"|(\d{1,3})[- ]years?[- ]old)\b",
    re.I,
)
_AGE_CHANGE = re.compile(
    r"\b(?:age|aged|age of)\s+(\d{1,3})\s+(?:to|should be|is now|is)\s+(\d{1,3})\b", re.I,
)

PARTY_ISSUES = ("The supplied ages ", "Which traveller's age ")


_STATED_PARTY = re.compile(
    rf"\b(?:(me|i|myself|us) and |with (?:my )?)?((?:family|group|party) of {_CARDINAL}(?! (?:year|day|night|hour))"
    rf"|(?<![\w.-]){_CARDINAL}\s+{_PARTY_NOUN}(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)(?:{_CARDINAL}|an?)\s+{_PARTY_NOUN})*)\b", re.I,
)


def stated_party(message: str) -> str | None:
    """The size of the party in the traveller's own words, such as "2 adults and 2 kids"."""
    match = _STATED_PARTY.search(message)
    if match is None or re.search(r"[-+.]\d|\d\.\d", match[2]):
        return None
    size = re.sub(r"\bof us\b", "people", re.sub(r"\btravell?ers?\b", "people", match[2].casefold()))
    return f"you and {size}" if match[1] else size


def _digits(number: str) -> str:
    return str(NUMBER_WORDS.get(number, number))


def _party_words(text: str) -> set[str]:
    words = {re.sub(r"s$", "", word) for word in re.findall(r"[a-z]+", text.casefold())}
    words = {"child" if word in {"kid", "children"} else word for word in words}
    return words - {"a", "an", "the", "and", "of", "my", "our", "with", "you", "u", "we", "are",
                    "group", "party", "people", "person", "guest", "traveller", "traveler"}


def party_description(value: str | None, message: str, current: str | None = None) -> str | None:
    """Keeps a number only when the traveller stated it."""
    stated = stated_party(message)
    if value and current and not _party_words(re.sub(_CARDINAL, "", value, flags=re.I)):
        value = None if stated else value
    if stated and value is None and current and not re.search(r"\b(?:no|not|only|just|without)\b", message, re.I) and not _party_words(re.sub(_CARDINAL, "", stated, flags=re.I)):
        # "There are six people" changes the size, not who they are.
        kept = composition_without_quantities(current)
        value = re.sub(r"^(?:you and )?(?:(?:people|persons?|guests?|group|party)\b[\s,]*(?:and\s+)?)?", "", kept or "", flags=re.I)
    if value is None or stated and not re.search(rf"\b{_CARDINAL}\b", value, re.I):
        # The size alone would drop who they are, such as a family or colleagues.
        if not (stated and value and _party_words(value) - _party_words(stated)):
            return stated or value
        value = value.strip()
        noun = stated.rsplit(" ", 1)[-1]
        if value.casefold().startswith(noun + " "):
            return stated + value[len(noun):]
        return f"{stated}, {value}"
    numbers = re.findall(rf"\b{_CARDINAL}\b", value.casefold())
    said = {_digits(number) for number in re.findall(rf"\b{_CARDINAL}\b", message.casefold())}
    if all(_digits(number) in said for number in numbers) and not re.fullmatch(
        QUANTITY_PATTERN, value.strip(), re.I,
    ):
        return re.sub(r"\btravell?ers\b", "people", value)
    return stated or composition_without_quantities(value)


def composition_without_quantities(description: str) -> str | None:
    cleaned = _QUANTIFIED_PARTY.sub("", _GROUP_SIZE.sub("group", description)).strip(" ,;")
    if not cleaned or _GENERIC_PARTY.fullmatch(cleaned):
        return None
    if re.fullmatch(rf"(?:actually\s+)?(?:make (?:it|that)\s+)?{QUANTITY_PATTERN}(?:\s+in total)?[.!]?", cleaned, re.I):
        return None
    return cleaned


def asks_for_headcount(text: str) -> bool:
    return bool(_COUNT_QUESTION.search(text))


def is_literal_age_correction(message: str) -> bool:
    return bool(re.fullmatch(r"change (?:the )?age (?:of )?\d{1,3} to \d{1,3}[.!]?", message.strip(), re.I))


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
    if len(ages) > MAXIMUM_RECORDED_AGES:
        return previous, "The supplied age list is too long. Which ages are relevant to this trip?"
    if re.search(r"\b(?:another|additional)\b", message, re.I):
        ages = [*previous, *ages]
    elif len(ages) == 1 and len(previous) > 1 and ages[0] not in previous:
        return previous, "Which traveller's age should change? Please provide the corrected ages."
    elif len(ages) == 1 and len(previous) > 1:
        return previous, None
    if len(ages) > MAXIMUM_RECORDED_AGES:
        return previous, "The supplied age list is too long. Which ages are relevant to this trip?"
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
