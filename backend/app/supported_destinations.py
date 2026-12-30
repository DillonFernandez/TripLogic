"""Holds the 100 destinations Trip Logic covers and finds fitting ones for places it does not cover."""

import difflib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.conversation_models import TravelLocation, TravelLocationSource
from app.sri_lanka_boundary import is_near_coast

SAME_NAME_KM = 15.0
TOWN_KM = 2.5
SURROUNDINGS_KM = 10.0
LANDMARK_KM = 40
LANDMARK_KM = 60.0
IMAGE_KM = 6.0
ALTERNATIVE_KM = 60.0
THEMED_ALTERNATIVE_KM = 100.0
FARTHEST_ALTERNATIVE_KM = 200.0
ALTERNATIVE_SPREAD_KM = 40.0
MAXIMUM_ALTERNATIVES = 3
_ID_PREFIX = "destination:"

_THEME_WORDS = {
    "beach": (r"beach\w*|coast\w*|seaside|swim\w*|sunbath\w*", {"beach"}),
    "surfing": (r"surf\w*", {"surfing"}),
    "kitesurfing": (r"kite\w*", {"kitesurfing"}),
    "snorkelling": (r"snorkel\w*|diving|dive|reefs?|corals?", {"snorkelling"}),
    "whales": (r"whales?", {"whales"}),
    "dolphins": (r"dolphins?", {"dolphins", "whales"}),
    "turtles": (r"turtles?", {"turtles"}),
    "wildlife": (r"wildlife|safaris?|elephants?|leopards?|animals?", {"wildlife"}),
    "birdwatching": (r"birds?|birdwatch\w*|birding", {"birdwatching", "wildlife"}),
    "temple": (r"temples?|kovils?|shrines?|pilgrim\w*|religious|buddhis\w*|hindu", {"temple"}),
    "heritage": (r"histor\w*|heritage|ancient|ruins?|archaeolog\w*|forts?|cultur\w*|colonial", {"heritage"}),
    "museum": (r"museums?|galler\w*", {"museum"}),
    "tea": (r"tea", {"tea"}),
    "scenic": (r"scenic|scenery|views?|viewpoints?|landscapes?|mountains?|hills?", {"scenic"}),
    "hiking": (r"hik\w*|trek\w*|climb\w*", {"hiking"}),
    "nature": (r"nature|natural|forests?|jungles?|rainforests?", {"nature", "rainforest"}),
    "waterfall": (r"waterfalls?", {"waterfall"}),
    "garden": (r"gardens?|botanical?", {"garden"}),
    "rafting": (r"raft\w*", {"rafting"}),
    "adventure": (r"adventur\w*", {"rafting", "hiking", "surfing"}),
    "lake": (r"lakes?|lagoons?|boat\w*", {"lake", "lagoon", "boating"}),
    "family": (r"famil\w*|kids?|child\w*|zoos?", {"family", "zoo"}),
    "city": (r"shopping|nightlife", {"city"}),
}


_TEMPLES = {"Buddhist Temple", "Hindu Temple", "Temple"}
_KNOWN_FOR = {
    "heritage": {"Historic and Protected Site", "Fort", "Castle", "Palace"},
    "temple": _TEMPLES, "beach": {"Beach"}, "surfing": {"Beach"}, "snorkelling": {"Beach"},
    "museum": {"Museum", "History Museum"}, "masks": {"Museum"}, "garden": {"Botanical Garden", "Garden"},
    "zoo": {"Zoo"}, "turtles": {"Zoo"}, "wildlife": {"National Park", "Nature Preserve", "Zoo"},
    "birdwatching": {"Nature Preserve", "National Park"}, "waterfall": {"Waterfall"},
    "lake": {"Lake"}, "lagoon": {"Lake"}, "scenic": {"Scenic Lookout", "Mountain"},
    "hiking": {"Hiking Trail", "Mountain"}, "nature": {"Nature Preserve", "National Park", "Forest", "Waterfall"},
    "rainforest": {"Nature Preserve", "National Park", "Forest", "Waterfall"},
}


@dataclass(frozen=True, slots=True)
class Destination:
    key: str
    name: str
    district: str
    province: str
    latitude: float
    longitude: float
    draw: str
    themes: frozenset[str] = frozenset()
    aliases: tuple[str, ...] = ()
    areas: tuple[str, ...] = ()
    landmarks: tuple[str, ...] = ()
    sights: tuple[str, ...] = ()

    # Returns the destination as a verified location of a trip.
    @property
    def location(self) -> TravelLocation:
        return TravelLocation(
            display_name=f"{self.name}, {self.district} District, {self.province} Province",
            locality_name=self.name.split(" (")[0], source=TravelLocationSource.SEARCHED,
            latitude=self.latitude, longitude=self.longitude, provider_place_id=f"{_ID_PREFIX}{self.key}",
            country_code="LK", admin1=f"{self.province} Province", admin2=f"{self.district} District", verified=True,
        )


# Loads the destinations once, in order of priority.
@lru_cache(maxsize=1)
def destinations() -> tuple[Destination, ...]:
    records = json.loads((Path(__file__).parent / "data/destinations.json").read_text(encoding="utf-8"))
    return tuple(Destination(**{
        name: frozenset(value) if name == "themes" else tuple(value) if isinstance(value, list) else value
        for name, value in record.items()
    }) for record in records)


# Writes a name in lower case without accents, punctuation or endings such as "town" and "beach".
def _plain(value: str) -> str:
    latin = unicodedata.normalize("NFKD", re.sub(r"['‘’`]", "", value.casefold()))
    words = " ".join(re.findall(r"[^\W_]+", "".join(c for c in latin if not unicodedata.combining(c))))
    return re.sub(r"(?<=\w) (?:town|city|area|village|side|beach|district)$", "", words)


# Lists the destinations by every spelling of their names, by the areas inside them and by landmarks.
@lru_cache(maxsize=1)
def _names() -> tuple[dict[str, Destination], dict[str, Destination], dict[str, Destination]]:
    names, areas, landmarks = {}, {}, {}
    for place in destinations():
        names |= {_plain(name): place for name in (place.name, *place.aliases)}
        areas |= {_plain(name): place for name in place.areas}
        landmarks |= {_plain(name): place for name in place.landmarks}
    return names, areas, landmarks


# Measures the straight distance between two points in kilometres.
def _distance(latitude: float, longitude: float, place: Destination) -> float:
    north = math.radians(place.latitude - latitude)
    east = math.radians(place.longitude - longitude) * math.cos(math.radians((place.latitude + latitude) / 2))
    return 6371 * math.hypot(north, east)


# Finds the closest destination and its distance.
def _nearest(latitude: float, longitude: float) -> tuple[float, Destination]:
    return min(((_distance(latitude, longitude, place), place) for place in destinations()), key=lambda item: item[0])


# Tells whether a district, province or neighbouring town given after a comma fits the destination.
# Without this check, a village in another district could pass for a destination of the same name.
def _fits_qualifiers(place: Destination, qualifiers: list[str]) -> bool:
    known = {_plain(value) for value in (place.name, place.district, place.province, *place.aliases, "Sri Lanka")}
    known |= {f"{_plain(place.province)} province"}
    if place.district == "Monaragala":
        known.add("moneragala")
    names, areas, _ = _names()

    # Tells whether one of the words after the comma is the region or a town beside it.
    def fits(value: str) -> bool:
        beside = names.get(value) or areas.get(value)
        return value in known or beside is not None and _distance(beside.latitude, beside.longitude, place) <= SAME_NAME_KM

    return all(fits(_plain(value)) for value in qualifiers if _plain(value))


# Finds the destination with this name, including other spellings. Areas and landmarks count
# only on request, because they have a position of their own.
def destination_named(text: str, *, wider: bool = False) -> Destination | None:
    name, *qualifiers = text.split(",")
    names, areas, landmarks = _names()
    plain = _plain(name)
    place = names.get(plain)
    if place is None and wider:
        place = areas.get(plain) or _landmark_destination(plain)
    return place if place is not None and _fits_qualifiers(place, qualifiers) else None


# Finds the destination that a landmark is visited from. Longer names win, so Little Adam's Peak
# is not mistaken for Adam's Peak.
def _landmark_destination(plain: str) -> Destination | None:
    landmarks = _names()[2]
    found = [name for name in landmarks if re.search(rf"\b{re.escape(name)}\b", plain)]
    return landmarks[max(found, key=len)] if found else None


# Finds the destination for a name with a small spelling mistake.
def destination_misspelled(text: str) -> Destination | None:
    name, *qualifiers = text.split(",")
    names = _names()[0]
    close = difflib.get_close_matches(_plain(name), [value for value in names if len(value) >= 6], n=2, cutoff=0.88)
    places = {names[value].key: names[value] for value in close}
    if len(_plain(name)) < 6 or len(places) != 1:
        return None
    [place] = places.values()
    return place if _fits_qualifiers(place, qualifiers) else None


# Finds the destination a verified location belongs to, or None when Trip Logic does not cover it.
# A town counts by its name or when it lies in the middle of a destination. A venue, beach or phone
# location counts when it lies in the surroundings.
def covering_destination(location: TravelLocation, *, reach: float = SURROUNDINGS_KM) -> Destination | None:
    if location.latitude is None or location.longitude is None:
        return None
    provider_id = location.provider_place_id or ""
    if provider_id.startswith(_ID_PREFIX):
        return next((place for place in destinations() if provider_id == f"{_ID_PREFIX}{place.key}"), None)
    names, areas, _ = _names()
    is_town = location.source is TravelLocationSource.SEARCHED and not provider_id.startswith(("osm:", "ov:"))
    for value in (location.display_name.split(",")[0], location.locality_name or ""):
        plain = _plain(value)
        place = names.get(plain) or areas.get(plain)
        if place is not None and _distance(location.latitude, location.longitude, place) <= SAME_NAME_KM:
            return place
    if location.source is not TravelLocationSource.CURRENT:
        place = _landmark_destination(_plain(location.display_name.split(",")[0]))
        if place is not None and _distance(location.latitude, location.longitude, place) <= LANDMARK_KM:
            return place
    distance, place = _nearest(location.latitude, location.longitude)
    return place if distance <= min(reach, TOWN_KM if is_town else reach) else None


# Tells whether a point lies in or around a destination.
def is_covered_point(latitude: float, longitude: float) -> bool:
    return _nearest(latitude, longitude)[0] <= SURROUNDINGS_KM


# Lists the kinds of sight and the landmarks the destination around a point is known for. Sights only
# raise a suggestion. Unlike landmarks they never decide which destination a name belongs to.
def known_sights(latitude: float, longitude: float) -> tuple[frozenset[str], tuple[str, ...]]:
    distance, place = _nearest(latitude, longitude)
    if distance > SURROUNDINGS_KM:
        return frozenset(), ()
    return frozenset().union(*(_KNOWN_FOR.get(theme, ()) for theme in place.themes)), (*place.landmarks, *place.sights)


# Returns the words of all destination names, such as "arugam" and "talpe".
@lru_cache(maxsize=1)
def destination_words() -> frozenset[str]:
    return frozenset(word for place in destinations() for name in (place.name, *place.aliases)
                     for word in _plain(name).split() if len(word) > 3)


# Tells whether a record carries the name of a landmark but lies far from every destination known for it,
# such as a pin for Pigeon Island National Park at Habarana.
def far_from_landmark(name: str, latitude: float, longitude: float) -> bool:
    words = f" {_plain(name)} "
    known = [place for place in destinations() if any(f" {_plain(value)} " in words for value in place.landmarks)]
    return bool(known) and all(_distance(latitude, longitude, place) > LANDMARK_KM for place in known)


# Names the photo of the destination a location belongs to. A phone or venue farther out gets none,
# so the app never shows a photo of another place.
def image_key(location: TravelLocation) -> str | None:
    place = covering_destination(location, reach=IMAGE_KM)
    return place.key if place is not None else None


# Finds the interests a traveller mentioned.
def mentioned_themes(text: str) -> list[set[str]]:
    return [themes for pattern, themes in _THEME_WORDS.values() if re.search(rf"\b(?:{pattern})\b", text, re.I)]


# Finds covered destinations that fit a place Trip Logic does not cover. They must be close by and
# offer at least one of the interests. An interest that nothing nearby offers is looked for farther
# away, and the distance is always shown. Without an interest, a coastal place gets coastal ones
# first. Destinations much farther away than the closest and towns only used in transit are left out.
def alternatives_for(location: TravelLocation, interests: str, *, planned: frozenset[str] = frozenset()) -> list[Destination]:
    if location.latitude is None or location.longitude is None:
        return []
    wanted = mentioned_themes(interests)
    coastal = not wanted and is_near_coast(location.latitude, location.longitude, 3000)
    scored = []
    for place in destinations():
        distance = _distance(location.latitude, location.longitude, place)
        matches = sum(bool(themes & place.themes) for themes in wanted)
        if (place.key in planned or not place.themes or wanted and not matches
                or distance > (FARTHEST_ALTERNATIVE_KM if wanted else ALTERNATIVE_KM)):
            continue
        inland = coastal and not is_near_coast(place.latitude, place.longitude, 3000)
        scored.append((distance - 25 * matches + (40 if inland else 0), distance, place))
    if any(distance <= THEMED_ALTERNATIVE_KM for _, distance, _ in scored):
        scored = [item for item in scored if item[1] <= THEMED_ALTERNATIVE_KM]
    closest = min((distance for _, distance, _ in scored), default=0)
    return [place for _, distance, place in sorted(scored, key=lambda item: item[0])
            if distance <= closest + ALTERNATIVE_SPREAD_KM][:MAXIMUM_ALTERNATIVES]


# Tells whether the open question about a location offers covered destinations.
def offers_destinations(location: TravelLocation) -> bool:
    return bool(location.verification_candidates) and all(
        (choice.provider_place_id or "").startswith(_ID_PREFIX) for choice in location.verification_candidates)


# Describes an alternative by its distance and what it is known for.
def describe_alternative(location: TravelLocation, place: Destination) -> str:
    distance = max(1, round(_distance(location.latitude, location.longitude, place)))
    return f"{place.name}, about {distance} km away. {place.draw}"


# Lists the names of all destinations for the AI.
def destination_names() -> str:
    return ", ".join(place.name for place in destinations())


# Tells whether a location carries the name the traveller used, so it is not just a guess.
def has_name(location: TravelLocation, text: str) -> bool:
    wanted, found = (_plain(value.split(",")[0]) for value in (text, location.display_name))
    return found.startswith(wanted) or difflib.SequenceMatcher(None, wanted, found).ratio() >= 0.88


# Finds every destination named in a message.
def destinations_in(text: str) -> list[Destination]:
    names = _names()[0]
    plain = f" {_plain(text)} "
    return list({place.key: place for name, place in names.items() if f" {name} " in plain}.values())
