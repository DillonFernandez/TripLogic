"""Recognises clear requests for several place types in one message."""

import re

from app.conversation_time_parser import NUMBER_WORDS, QUANTITY_PATTERN

_DISCOVERY_CLAUSES = (
    (r"(?:(?:i want to )?visit |find )?temples?", {"kind": "attraction", "query": "temples", "preferences": ["temples"]}),
    (r"(?:eat at (?:a |some )?)?seafood restaurants?", {
        "kind": "restaurant", "query": "seafood restaurants", "cuisinePreferences": ["seafood"],
    }),
    (r"(?:spend time somewhere )?(?:(quiet) )?(?:in nature|nature(?: places?)?)", {
        "kind": "attraction", "query": "nature places", "preferences": ["nature"],
    }),
    (r"(?:stay at (?:a |some )?)?hotels?", {"kind": "hotel", "query": "hotels"}),
)
_MODIFY_WINDOW = re.compile(
    r"(?:modify|keep|update|change) (?:the |my |our )?(?:current |existing )?(?:trip|itinerary|plan)"
    r"[, ]+(?:and )?(?:(?:change|set|move|make|extend|update) )?(?:the |our |my )?"
    r"(?:finish(?: time)?|end(?: time)?|deadline|final arrival(?: deadline)?) (?:to |is |at )?"
    r"(\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)|\d{2}:\d{2})",
    re.I,
)


# Splits a message such as "temples, nature and hotels" into separate searches. If any part is not
# recognised, the AI reads the whole message.
def literal_combined_discovery(text: str) -> tuple[list[dict], bool] | None:
    normalized = " ".join(text.casefold().strip().rstrip(".!").split())
    clauses = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", normalized)
    if len(clauses) < 2:
        return None
    groups = []
    quiet = False
    for clause in clauses:
        for pattern, group in _DISCOVERY_CLAUSES:
            if match := re.fullmatch(pattern, clause):
                groups.append(group)
                quiet |= bool(match.groups() and match[1])
                break
        else:
            return None
    return (groups, quiet) if len({group["query"] for group in groups}) == len(groups) else None


# Reads one specific change that sets the number of days and swaps seafood restaurants
# for nature places.
def literal_duration_and_groups(text: str) -> tuple[int, bool] | None:
    match = re.fullmatch(
        rf"(?:please )?(?:change|make) the trip to ({QUANTITY_PATTERN}) (?:calendar )?days?"
        r",\s*remove (?:the )?seafood restaurants?,?\s+and add (quiet )?nature places?",
        " ".join(text.casefold().strip().rstrip(".!").split()),
    )
    if match is None:
        return None
    amount = int(match[1]) if match[1].isdigit() else NUMBER_WORDS.get(match[1])
    return (int(amount), bool(match[2])) if amount is not None and int(amount) == amount else None


# Reads a new finishing time for the current trip and returns it in 24-hour form.
def literal_modified_deadline(text: str) -> str | None:
    match = _MODIFY_WINDOW.fullmatch(" ".join(text.strip().rstrip(".!").split()))
    if not match:
        return None
    value = match[1].replace(".", "").casefold()
    if value.endswith(("am", "pm")):
        clock, suffix = value[:-2].strip(), value[-2:]
        hour, _, minute = clock.partition(":")
        if not 1 <= int(hour) <= 12 or minute and not 0 <= int(minute) < 60:
            return None
        return f"{int(hour) % 12 + (12 if suffix == 'pm' else 0):02d}:{int(minute or 0):02d}:00"
    hour, minute = map(int, value.split(":"))
    return f"{value}:00" if hour < 24 and minute < 60 else None
