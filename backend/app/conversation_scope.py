"""Keeps booking, price and crowd requests out of the trip details."""

import re

SCOPE_NOTICE = (
    "Trip Logic plans trips and finds places. It does not handle crowds, budgets, prices, "
    "bookings, payments or room availability."
)

# The currency must be a word of its own, or "numbers 1" would read as "Rs 1".
_AMOUNT = (r"(?:[$€£]\s*\d[\d,.]*|(?<![a-z])(?:lkr|usd|eur|gbp|rs\.?|rupees?)\s*\d[\d,.]*|"
           r"\d[\d,.]*\s*(?:lkr|usd|eur(?:os?)?|gbp|rupees?)(?![a-z]))")
_PRICE_MODIFIER = re.compile(
    r"\b(?:(?:with|on|within) (?:a |our |my |the )?budget (?:of|around|under|up to)|"
    r"(?:that )?costs? (?:under|below|up to|less than|at most)|costing|"
    rf"under|below|over|up to|less than|more than|at most|for|around|at|within)\s+{_AMOUNT}"
    r"(?:\s*(?:a|per)\s+(?:day|night|person|room))?(?=$|[\s,;.!?])", re.I,
)
_CROWD = r"crowds?|crowded|crowding|overcrowded|uncrowded|crowd[- ](?:levels?|predictions?|suitability)|(?:live|venue|hotel|room) occupancy"
_COST = r"prices?|pricing|affordab\w*|cheap(?:er|est)?|inexpensive|low[- ]cost|entry fees?|admission fees?|ticket costs?|(?:room|hotel|nightly) rates?|free (?:entry|admission|of charge)|spend(?:ing)? limits?|currency(?! museum)"
_SCOPE_TERMS = re.compile(
    rf"\b(?:{_CROWD}|{_COST}|budgets?|exchange rates?|(?:(?:actual|live) )?(?:room|hotel|table|ticket) availability|(?:available|vacant) rooms?|rooms? (?:available|left)|"
    r"vacanc\w*|sold out|room inventory|room counts?|(?:how many|number of) (?:hotel )?rooms?|(?:need|want|require) (?:\d+|one|two|three|four|five) (?:hotel )?rooms?|"
    r"how much[^?!.;]*\b(?:costs?|pay|charge|spend)|(?:pay|spend)\s+(?:less|more|up to|at most|no more)|"
    r"(?:is|are) (?:this|the|that) (?:room|hotel|table|ticket)s? available|"
    r"(?:make|manage|cancel|change|confirm) (?:a |an |my |our |the )?(?:booking|reservation|payment)|"
    r"(?:want|need|request) (?:a |an |to make a )?(?:(?:hotel|room|table) )?(?:booking|reservation)|"
    r"(?:book|reserve|buy|purchase|pay for) (?:(?:me|us) )?(?:(?:a|an|the|my|our|some|one|two|three|\d+)\s+|(?:this|that|it|hotel|restaurant|table|ticket|room)s?\b)|"
    r"(?:process|take|accept|support) (?:a )?payments?|(?:card|deposit) payments?|payment methods?|refunds?|"
    r"(?:check|compare|show) (?:the )?(?:ticket|room|hotel) (?:rates?|fares?|fees?))\b"
    rf"|{_AMOUNT}",
    re.I,
)
_MODIFIERS = re.compile(
    r"\b(?:budget(?:[- ]friendly)?|cheap|inexpensive|affordable|low[- ]cost|uncrowded|less crowded)\s+"
    r"(?=(?:hotels?|resorts?|lodging|accommodation|restaurants?|meals?|attractions?|places?|venues?|options?|temples?)\b)",
    re.I,
)
_NON_FINANCIAL_BUDGET = re.compile(r"\b(?:(?:time|request|result|token) budgets?|budgets? of \d+ (?:minutes?|hours?))\b", re.I)
_INVENTORY_MODIFIER = re.compile(
    r"\b(?:with (?:available|vacant) rooms?|that (?:has|have) rooms? available)\b", re.I,
)
_SPLIT = re.compile(r"(;\s*|,(?!\d)\s*|(?<=[.!?])(?<!rs\.)\s+|\s+(?:and|plus|but|also)\s+)", re.I)

OBSOLETE_SCOPE_KEYS = frozenset({
    "budget", "budgetamount", "budgetcurrency", "budgetpreferences", "budgetrange",
    "budgetrequirements", "currency", "spendinglimit", "price", "prices",
    "pricerange", "pricelevel", "maxprice", "minprice", "affordability",
    "crowd", "crowdlevel", "crowdprediction", "crowdsuitability", "occupancy",
    "booking", "bookingid", "bookingstatus", "reservation", "reservationid",
    "payment", "paymentstatus", "purchase", "roomcount", "roominventory",
    "roomavailability", "availablerooms",
})


# Recognises field names for retired subjects such as budgets, prices, crowds and bookings.
def obsolete_scope_key(value: str) -> bool:
    return re.sub(r"[_\- ]", "", value.casefold()) in OBSOLETE_SCOPE_KEYS


# Tells whether the text is about a subject the app does not handle. "Budget" in another
# sense is allowed.
def _contains_excluded(text: str) -> bool:
    return bool(_SCOPE_TERMS.search(_NON_FINANCIAL_BUDGET.sub("", text)))


# Removes unsupported wishes from a message and keeps the rest. The original separators stay,
# because a venue name followed by its town is still one input.
def supported_planning_text(text: str) -> tuple[str, bool]:
    if not _contains_excluded(text):
        return text, False
    parts = _SPLIT.split(text)
    kept: list[str] = []
    for index in range(0, len(parts), 2):
        candidate = _PRICE_MODIFIER.sub("", parts[index])
        candidate = _INVENTORY_MODIFIER.sub("", candidate)
        candidate = _MODIFIERS.sub("", candidate).strip(" ,;")
        if not candidate or _contains_excluded(candidate) or re.fullmatch(r"[.!?]+", candidate):
            continue
        if kept:
            kept.append(parts[index - 1])
        kept.append(candidate)
    remaining = "".join(kept).strip()
    return remaining, True


# Removes unsupported wishes from a list. A general word such as "hotel" that is left over says
# nothing and is removed too.
def supported_preferences(values: list[str]) -> list[str]:
    kept = []
    for value in values:
        if obsolete_scope_key(value):
            continue
        supported, excluded = supported_planning_text(value)
        if supported and not (excluded and re.fullmatch(
            r"(?:(?:a|an|the) )?(?:hotels?|resorts?|lodging|accommodation|restaurants?|meals?|attractions?|places?|venues?|options?)",
            supported, re.I,
        )):
            kept.append(supported)
    return kept
