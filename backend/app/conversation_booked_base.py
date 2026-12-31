"""Records a stay booked elsewhere as a fixed point for planning."""

import re
from uuid import uuid4

from app.conversation_models import FixedTravelPlace, FixedTravelPlaceRole, TravelLocation, TravelLocationSource

BOOKED_STATEMENT = re.compile(r"\b(?:already (?:booked|reserved)|have (?:already )?booked|'ve (?:already )?booked|(?:our|my|the) (?:already )?booked (?:hotel|accommodation) is|(?:change|correct|update) (?:my |our |the )?booked (?:hotel|accommodation) to)\s+(?:a (?:room|stay) at |at )?(.+)", re.I)
_INTAKE_PREFIX = re.compile(r"^(?:actually,? |please )?(?:i|we)?\s*$", re.I)
_HOTEL_LOCALITY = re.compile(r"^(.+\b(?:hotel|resort|hostel|guest house))\s+in\s+([^,;]+)$", re.I)
STAY_STATEMENT = re.compile(r"\b(?:i|we)(?: have|'ve)?(?: just| already)? (?:booked|reserved)\b|\bstaying (?:at|in)\b|\b(?:my|our) hotel is\b", re.I)
NEGATED_STAY = re.compile(r"\b(?:not|never|haven't|hasn't|didn't|hypothetically|if)\b", re.I)
_DETAILS = re.compile(r"\s+((?:for|from|until|checking in|check-in|check-out)\s+.+)$", re.I)
_NEXT_CLAUSE = re.compile(r"(?:[.!?;]\s+|,\s+)(?=(?:i|we)\s+(?:already booked|have booked|booked)\b)", re.I)
_BOOKED_REFERENCE = re.compile(r"\b(?:the|my|our|that) (?:already[- ]?)?booked (?:hotel|accommodation)\b", re.I)
_HOTEL_DISCOVERY = re.compile(r"\b(?:find|suggest|recommend|show|need|looking for)\b[^.;!?]*\b(?:hotels?|accommodation|lodging|resorts?)\b", re.I)
_STAY_CORRECTION = re.compile(r"^(?:(?:actually|correction)[:,]?\s+|(?:(?:we(?:'re| are) staying|(?:change|update) (?:the |our |my )?(?:hotel )?stay(?: to)?|(?:our|my|the) hotel stay is)\s+))(.+?)[.!]?$", re.I)
_NAMED_ORIGIN = re.compile(r"^(?:please )?(?:start (?:at|from)|depart from|(?:our|my|the) starting point is)\s+(.+(?:temple|museum|station|airport|park|gardens|fort|tower|hotel|landmark|palace|monument|lighthouse|terminal|bridge|market)(?:\s*,\s*.+)?)[.!]?$", re.I)


# Reads a booked hotel, a changed stay or a named starting point from clear wording. Anything that
# also contains another request is left to the AI.
def literal_planning_details(text: str, *, has_booked_base: bool) -> dict:
    text = " ".join(text.replace("’", "'").split()).rstrip(".!?")
    if NEGATED_STAY.search(text):
        return {}
    if (match := BOOKED_STATEMENT.search(text)) and _INTAKE_PREFIX.fullmatch(text[:match.start()]):
        name = match[1].strip()
        if clause := _NEXT_CLAUSE.search(name):
            following = BOOKED_STATEMENT.search(name[clause.end():])
            stay = _DETAILS.search(following[1]) if following else None
            name = name[:clause.start()].strip() + (f" {stay[1]}" if stay else "")
        if not re.search(r"[;]|(?:[.!?,]|\band|\bbut)\s+(?:please\s+|then\s+|also\s+|can you\s+|could you\s+)*"
                         r"(?:find|plan|recommend|suggest|show|give|get|list|build|make|start|end|what|which|where|how|"
                         r"(?:i|we)(?:'d| would)? (?:want|need|like)|looking for)\b", name, re.I):
            stay = None
            if details := _DETAILS.search(name):
                name, stay = name[:details.start()].strip(), details[1]
            if locality := _HOTEL_LOCALITY.fullmatch(name):
                name = f"{locality[1]}, {locality[2]}"
            if 2 <= len(name) <= 150 and (stay is None or len(stay) <= 500):
                return {"bookedHotelName": name, "bookedHotelStay": stay}
    if has_booked_base and (match := _STAY_CORRECTION.fullmatch(text)):
        if len(match[1]) <= 500 and (re.fullmatch(r"(?:for )?\w+(?: \w+)? nights?", match[1], re.I)
                or re.match(r"(?:from|until|check[ -]?(?:in|out))\b", match[1], re.I)):
            return {"bookedHotelStay": match[1]}
    if (match := _NAMED_ORIGIN.fullmatch(text)) and len(match[1]) <= 150:
        return {"startingLocation": {"operation": "set", "source": "venue", "searchText": match[1]}}
    return {}


# Tells whether the message calls this hotel the traveller's own, such as "near my booked hotel, the X"
# or "near the X, our booked hotel".
def names_booked_hotel(text: str, hotel_name: str) -> bool:
    name = re.escape(re.sub(r"^the\s+", "", hotel_name.strip(), flags=re.I))
    own = r"(?:(?:my|our|the) (?:already[- ]?)?booked|my|our) (?:hotel|accommodation)"
    return bool(re.search(
        rf"\b{own}\b[\s,:(]*(?:(?:called|named|at|is|which is)\s+)?(?:the\s+)?{name}\b|\b{name}[\s,(]+(?:which is\s+)?{own}\b",
        text, re.I,
    ))


# Tells whether the message mentions the hotel that is already booked.
def refers_to_booked_base(text: str) -> bool:
    return bool(_BOOKED_REFERENCE.search(text))


# Tells whether the whole text only refers to the booked hotel.
def is_booked_base_reference(text: str) -> bool:
    return bool(_BOOKED_REFERENCE.fullmatch(text.strip()))


# Tells whether the traveller wants hotel suggestions, not counting words about the
# hotel already booked.
def requests_hotel_discovery(text: str) -> bool:
    return bool(_HOTEL_DISCOVERY.search(_BOOKED_REFERENCE.sub("", text)))


# Adds or updates the booked hotel in the fixed places. The same hotel keeps its verified location
# and only gets the new stay dates.
def apply_booked_base(places: list[dict], *, name: str | None, stay: str | None) -> list[dict]:
    current = next((p for p in places if p["role"] == FixedTravelPlaceRole.DAILY_BASE
                    and p["id"].startswith("booked-base-")), None)
    if name is None and current is None:
        return places
    existing = FixedTravelPlace.model_validate(current) if current else None
    same_venue = False
    if existing and name:
        venue, _, locality = name.casefold().partition(",")
        known_venue = existing.name.casefold().partition(",")[0]
        known_locality = (existing.location.locality_name or "").casefold()
        same_venue = (venue.strip().removeprefix("the ") == known_venue.strip().removeprefix("the ")
                      and (not locality or locality.strip() == known_locality))
    if name is None or same_venue:
        base = existing.model_copy(update={"notes": stay or existing.notes})
    else:
        base = FixedTravelPlace(id=existing.id if existing else f"booked-base-{uuid4().hex}", name=name,
            role=FixedTravelPlaceRole.DAILY_BASE, location=TravelLocation(display_name=name, source=TravelLocationSource.FIXED_PLACE),
            notes=stay or (existing.notes if existing else None), confirmed=True)
    return [*(p for p in places if p is not current), base.model_dump(mode="python")]
