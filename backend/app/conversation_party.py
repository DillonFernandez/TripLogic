"""Keeps who is travelling and their ages, never how many there are."""

from __future__ import annotations

import re

from app.conversation_time_parser import NUMBER_WORDS, QUANTITY_PATTERN

MAXIMUM_RECORDED_AGES = 50
_PARTY_NOUN = (r"(?:(?:adult |young |senior )?(?:travell?ers?|people|persons?|guests?|"
               r"friends?|colleagues?|coworkers?|co-workers?|families|parents?|siblings?|"
               r"child(?:ren)?|kids?|adults?|teenagers?|teens?|seniors?|grandparents?|couples?|toddlers?|babies|infants?|"
               r"sons?|daughters?|sisters?|brothers?|cousins?|mates?|batchmates?|classmates?|roommates?|buddies|students?|"
               r"women|men|girls?|boys?|ladies|relatives?|members?|partners?|staff|employees?|teammates?|pax)|of us)")
_CARDINAL = (r"(?:[+-]?\d+(?:\.\d+)?|(?:a )?(?:couple|pair|dozen)(?: of)?(?= \w+s\b| people| children)|"
             + "|".join(word for word in NUMBER_WORDS if len(word) > 2) + r")")
_QUANTIFIED_PARTY = re.compile(
    rf"(?<![\w.]){_CARDINAL}(?:[ -](?:one|two|three|four|five|six|seven|eight|nine))?"
    rf"(?:\s+(?:or|to)\s+{_CARDINAL})?(?:\s+(?={_PARTY_NOUN}\b|(?:other|close|more|of my|of our)\b)|[- ](?:person|member|people|strong)\s+(?:of\s+)?)", re.I,
)
_GENERIC_PARTY = re.compile(
    r"(?:actually\s+)?(?:(?:we are|there are|make that|it is|just)\s+)?"
    r"(?:travell?ers?|people|persons?|guests?|of us)(?:\s+in total)?[.!]?", re.I,
)
_GROUP_SIZE = re.compile(rf"\b((?:group|party|family|team|bunch)) of\s+{_CARDINAL}\b(?![ -](?:year|years)\b)", re.I)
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
# Ages straight after a word for children, such as "kids 5 and 8" or "my son is 7". What follows must
# not turn the numbers into a count, a time or a date.
_CHILD_AGE = re.compile(
    r"\b(?:child(?:ren)?|kids?|sons?|daughters?|boys?|girls?|toddlers?|teen(?:ager)?s?)"
    r"(?:\s+(?:who\s+)?(?:is|are)|'s)?\s*[(:,]?\s*"
    r"((?:1[0-7]|\d)(?:\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)(?:1[0-7]|\d))*)"
    r"(?=\s*(?:$|[);!?]|[.,](?!\s*\d)|(?:and|&)(?!\s*\d)|years?[- ]old\b|"
    r"(?:who|with|for|today|tomorrow|this|next|on)\b|in\s+(?!the\s+(?:morning|afternoon|evening)|\d)))",
    re.I,
)
_AGE_CHANGE = re.compile(
    r"\b(?:age|aged|age of)\s+(\d{1,3})\s+(?:to|should be|is now|is)\s+(\d{1,3})\b", re.I,
)

PARTY_ISSUES = ("The supplied ages ", "Which traveller's age ")


# Keeps who is travelling, such as "family and colleagues", without how many there are. Ages
# stay as given.
def composition_without_quantities(description: str) -> str | None:
    """Keeps who is travelling, such as "family and colleagues". Ages stay as given."""
    cleaned = _GROUP_SIZE.sub(r"\1", _QUANTIFIED_PARTY.sub("", description))
    cleaned = re.sub(r"^(?:just|only|about|around|we are|we're|there are)\s+", "", cleaned.strip(" ,;:"), flags=re.I)
    cleaned = re.sub(r"^(?:me|i|myself|us)\s+and\b", "you and", cleaned, flags=re.I)
    cleaned = re.sub(r"^(?:people|persons?|guests?|travell?ers?|of us)\s*[,:;]\s*(?:and\s+)?(?:an?\s+)?", "", cleaned, flags=re.I).strip(" ,;")
    cleaned = re.sub(r"^of\s+(?=my\b|our\b)", "", cleaned, flags=re.I)
    if not cleaned or _GENERIC_PARTY.fullmatch(cleaned) or cleaned.casefold() in {"group", "a group", "party", "a party"}:
        return None
    if re.fullmatch(rf"(?:actually\s+)?(?:make (?:it|that)\s+)?{QUANTITY_PATTERN}(?:\s+in total)?[.!]?", cleaned, re.I):
        return None
    return cleaned


# Tells whether a question asks for the number of travellers, which the app never needs.
def asks_for_headcount(text: str) -> bool:
    return bool(_COUNT_QUESTION.search(text))


# Tells whether the message does nothing but correct an age.
def is_literal_age_correction(message: str) -> bool:
    return bool(re.fullmatch(r"change (?:the )?age (?:of )?\d{1,3} to \d{1,3}[.!]?", message.strip(), re.I))


# Reads ages from the traveller's own words. If it is unclear whose age changes, it keeps the old
# ages and returns a question.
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
    children = list(_CHILD_AGE.finditer(message))
    others = [match for match in _AGE.finditer(message)
              if not any(child.start() < match.end() and match.start() < child.end() for child in children)]
    ages = [int(value) for match in sorted([*children, *others], key=lambda match: match.start())
            for value in re.findall(r"\d+", match[0])]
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


# Applies a corrected age to the description of the travellers.
def correct_description_age(description: str, message: str) -> str:
    correction = _AGE_CHANGE.search(message)
    if not correction:
        return description
    old, new = correction.groups()
    return _AGE.sub(
        lambda match: re.sub(rf"\b{old}\b", new, match[0]),
        description,
    )
