"""Turns chosen hotels into overnight points for multi-day plans."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re

from app.conversation_itinerary_builder import ItineraryNotFeasible
from app.conversation_models import FixedTravelPlaceRole, TravelContext
from app.conversation_time_parser import NUMBER_WORDS

Venue = tuple[str, float, float]
_MONTH = r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
_DATE = re.compile(rf"\b(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTH})(?:\s+\d{{4}})?|(?:{_MONTH})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?)\b", re.I)
_NIGHTS = re.compile(r"\b(\d+|[a-z]+)\s+nights?\b", re.I)
_CLOCK = re.compile(r"\bat\s+(\d{1,2}(?::\d{2})?\s*[ap]m|\d{1,2}:\d{2})\b", re.I)
_CHECK_IN = re.compile(r"\bcheck(?:ing)?[ -]?in\b", re.I)
_CHECK_OUT = re.compile(r"\bcheck(?:ing)?[ -]?out\b", re.I)
_STAY_WORDS = re.compile(r"\b(?:stay|nights?|check(?:ing)?[ -]?(?:in|out)|from|until)\b", re.I)


@dataclass(frozen=True, slots=True)
class Stay:
    identity: str
    venue: Venue
    source: str
    start: date
    end: date
    check_in: time | None
    check_out: time | None

    # Returns the stay in the form that is saved with the itinerary.
    def data(self) -> dict:
        return {"id": self.identity, "name": self.venue[0], "latitude": self.venue[1],
                "longitude": self.venue[2], "source": self.source, "firstNight": self.start.isoformat(),
                "checkoutDate": self.end.isoformat(),
                "requestedCheckInTime": self.check_in.isoformat() if self.check_in else None,
                "requestedCheckOutTime": self.check_out.isoformat() if self.check_out else None}


# Reads a date from a note. Without a year, it takes the year that fits the trip best.
def _dated(value: str, start: date, end: date) -> date:
    if value[0:4].isdigit():
        return date.fromisoformat(value)
    cleaned = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b|,", "", value, flags=re.I)
    pieces = cleaned.split()
    raw = " ".join(piece[:3] if piece.isalpha() else piece for piece in pieces)
    pattern = "%d %b" if pieces[0].isdigit() else "%b %d"
    if len(pieces) == 3:
        return datetime.strptime(raw, pattern + " %Y").date()
    options = [datetime.strptime(raw + f" {year}", pattern + " %Y").date()
               for year in {start.year, end.year}]
    return min(options, key=lambda day: max((start - day).days, (day - end).days, 0))


# Finds the check-in or check-out time and stops at the words for the other one, so the two cannot
# be mixed up.
def _requested_clock(notes: str, label, other) -> time | None:
    match = label.search(notes)
    if match is None:
        return None
    following = notes[match.end():]
    if (boundary := other.search(following)) is not None:
        following = following[:boundary.start()]
    value = _CLOCK.search(following)
    if value is None:
        return None
    clock = "".join(value[1].upper().split())
    pattern = ("%I:%M%p" if ":" in clock else "%I%p") if clock.endswith(("AM", "PM")) else "%H:%M"
    return datetime.strptime(clock, pattern).time()


# Reads the nights and times of a stay from its notes. Unclear or conflicting details raise an error
# instead of a guess.
def _parse_stay(notes: str, start: date, end: date) -> tuple[date, date, time | None, time | None] | None:
    if not notes:
        return None
    matches = list(_DATE.finditer(notes))
    dates = [_dated(match[0], start, end) for match in matches]
    counts = [int(value) if value.isdecimal() else NUMBER_WORDS.get(value.lower()) for value in _NIGHTS.findall(notes)]
    if len(dates) > 2 or len(counts) > 1 or counts and (counts[0] is None or counts[0] < 1):
        raise ValueError("Stay dates or durations are ambiguous.")
    duration = timedelta(days=counts[0]) if counts else None
    check_in = _requested_clock(notes, _CHECK_IN, _CHECK_OUT)
    check_out = _requested_clock(notes, _CHECK_OUT, _CHECK_IN)
    if len(dates) == 2:
        first, last = dates
        if duration is not None and last - first != duration:
            raise ValueError("The supplied nights conflict with the stay dates.")
    elif dates:
        [day] = dates
        prefix = notes[:matches[0].start()].casefold()
        if _CHECK_OUT.search(prefix) or "until" in prefix:
            first, last = day - duration if duration else start, day
        else:
            first, last = day, day + duration if duration else end
    elif duration is not None:
        first, last = start, start + duration
    elif (_CHECK_IN.search(notes) or _CHECK_OUT.search(notes)) and (check_in or check_out):
        first, last = start, end
    else:
        if _STAY_WORDS.search(notes):
            raise ValueError("The supplied stay needs exact check-in and check-out dates or a clear night count.")
        return None
    if first >= last:
        raise ValueError("Checkout must be after the first night.")
    return first, last, check_in, check_out


# Assigns a hotel to every night of the trip. Overlapping stays or nights without a hotel are
# reported to the traveller.
def accommodation_plan(context: TravelContext, selected: list[dict]) -> tuple[list[Stay], dict[date, Stay]]:
    start, end = context.trip_start_date, context.trip_end_date
    groups = {group.id: group for group in context.request_groups}
    raw = []
    for fixed in context.fixed_places:
        if fixed.role not in {FixedTravelPlaceRole.DAILY_BASE, FixedTravelPlaceRole.OVERNIGHT_STOP}:
            continue
        if not fixed.confirmed or not fixed.location.is_route_ready:
            raise ItineraryNotFeasible(f"The accommodation {fixed.name} still needs a verified location.")
        raw.append((fixed.id, (fixed.name, fixed.location.latitude, fixed.location.longitude),
                    "externallyArranged" if fixed.id.startswith("booked-base-") else "fixedBase", fixed.notes or ""))
    for hotel in selected:
        group = groups[hotel["requestGroupId"]]
        notes = " ".join(value for value in group.preferences if _STAY_WORDS.search(value)
                         and (_DATE.search(value) or _NIGHTS.search(value) or _CHECK_IN.search(value) or _CHECK_OUT.search(value)))
        raw.append((hotel["id"], (hotel["name"], hotel["latitude"], hotel["longitude"]), "selectedHotel", notes))
    stays = []
    undated = []
    nights = {}
    trip_nights = {start + timedelta(days=i) for i in range((end - start).days)}
    for identity, venue, source, notes in raw:
        try:
            dates = _parse_stay(notes, start, end)
        except ValueError as error:
            raise ItineraryNotFeasible(f"For {venue[0]}, {error} Your choices are saved.") from error
        if dates is None:
            undated.append((identity, venue, source))
            continue
        stay = Stay(identity, venue, source, *dates)
        active = {day for day in trip_nights if stay.start <= day < stay.end}
        if not active:
            raise ItineraryNotFeasible(f"{venue[0]}'s stay does not cover a night in this trip. Which stay dates should I use?")
        if active & nights.keys():
            raise ItineraryNotFeasible("Two stays overlap in this trip. Which hotel should I use for each night?")
        nights.update({day: stay for day in active})
        stays.append(stay)
    if undated:
        remaining = sorted(trip_nights - nights.keys())
        if len(undated) != 1 or not remaining or (remaining[-1] - remaining[0]).days + 1 != len(remaining):
            raise ItineraryNotFeasible("Which dates should each selected hotel cover? Your choices are saved.")
        stay = Stay(*undated[0], remaining[0], remaining[-1] + timedelta(days=1), None, None)
        nights.update({day: stay for day in remaining})
        stays.append(stay)
    if stays and nights.keys() != trip_nights:
        raise ItineraryNotFeasible("The supplied accommodation does not cover every overnight transition. Where should the remaining nights be based?")
    return stays, nights
