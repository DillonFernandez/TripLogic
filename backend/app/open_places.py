"""Searches the offline place data for Sri Lanka."""

import asyncio
import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing
from statistics import median
from functools import lru_cache
from threading import Lock
from typing import Any

from fastapi import HTTPException

from app.config import get_settings
from app.coordinates import distance_metres
from app.place_address import display_address, town_names
from app.place_quality import (
    _fold,
    confirmed_metres, confirmed_names, disputed_attraction, disputed_eatery, disputed_place, distinct_words,
    folded_words, kept_apart, plain_name,
    repeated_name_metres, same_place, same_place_metres, sight_key, spelling_key, temple_label, true_label,
    known_words, vague_sight, without_town,
)
from app.sri_lanka_boundary import is_near_coast
from app.supported_destinations import destination_words, far_from_landmark

DEFAULT_SEARCH_RADIUS_METERS = 15000
MISPLACED_COPY_METERS = 5000
DEFAULT_PIN_RECORDS = 10
FAR_PIN_METERS = 25000
FAR_COPY_METERS = 60000
FEWEST_PARK_COPIES = 4
_ONE_OF_A_KIND = re.compile(r"\b(?:national park|elephant orphanage)\b", re.IGNORECASE)
MAXIMUM_SEARCH_RADIUS_METERS = 100000
MAXIMUM_SEARCH_RESULTS = 50
NAMED_VENUE_RADIUS_METERS = 10000
SAME_NAME_METERS = 2500
_AGE_WORDS = folded_words("old dutch")
MENTION_POINTS = 2.0
MAXIMUM_MENTION_POINTS = 10.0
BOTH_MAPS_POINTS = 2.0
VAGUE_NAME_POINTS = -4.0
SAME_SIGHT_METERS = 1500
KNOWN_FOR_POINTS = 2.0
LANDMARK_POINTS = 6.0
INTEREST_POINTS_PER_KM = 0.7
ATTRIBUTION = ("Overture Maps Foundation · © OpenStreetMap contributors · "
               "https://www.openstreetmap.org/copyright · "
               "https://github.com/DillonFernandez/TripLogic/tree/main/backend/data/places-20261222")


# Reduces a name to plain lower-case words.
def _key(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


# Turns a type name into its ID.
def _category(label):
    return re.sub("[^a-z0-9]", "", label.lower())


# Returns all type IDs a record answers to, so a Buddhist temple is also found as
# a spiritual center.
def _parents(kind, label):
    keys = {_category(label), kind, 'kind' + kind}
    if label.endswith(" Museum"):
        keys.add("museum")
    if label in {"Monastery", "Hindu Temple", "Buddhist Temple", "Temple", "Church", "Mosque", "Shrine"}:
        keys.add("spiritualcenter")
    if label in {"Castle", "Fort", "Lighthouse"}:
        keys.add("historicandprotectedsite")
    if label in {"Park", "Garden"}:
        keys.add("naturalpark")
    return keys


# Simplifies a beach name, because beaches are often spelled in several ways.
def _beach_key(name):
    text = re.sub(r"\bmt\b", "mount", _key(name).removesuffix(" sri lanka"))
    text = re.sub(r" beach$", "", text.strip())
    return re.sub(r"h\b", "", re.sub(r"(.)\1", r"\1", text))


# Finds the beaches in both place files. This reads every record, so it is done only once.
@lru_cache(maxsize=1)
def _beaches(*indexes):
    """Finding the few hundred beaches reads every record, so they are found only once."""
    beaches = []
    for path in indexes:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            beaches.append(sorted(db.execute(
                "SELECT uid,name,lon,lat,locality FROM places WHERE kind='attraction' AND label='Beach'"), key=lambda row: row[0]))
    return beaches


# Finds beaches by name that really lie on the coast. Many unrelated records on one spot mark a
# default town pin, so such a beach is left out.
def _mapped_beaches(name):
    wanted, settings, clusters = _beach_key(name), get_settings(), []
    indexes = settings.osm_index, settings.overture_index
    for path, beaches in zip(indexes, _beaches(*indexes)):
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            for uid,found,lon,lat,locality in beaches:
                if not wanted or _beach_key(found) != wanted or not is_near_coast(lat,lon,1000):
                    continue
                if db.execute("""SELECT count(*) FROM spatial s JOIN places p ON p.rowid=s.id
                        WHERE s.minx<=? AND s.maxx>=? AND s.miny<=? AND s.maxy>=? AND p.lon=? AND p.lat=?""",
                        (lon+1e-4,lon-1e-4,lat+1e-4,lat-1e-4,lon,lat)).fetchone()[0] > 10:
                    continue
                record = dict(id=uid,name=found,latitude=lat,longitude=lon,locality=locality or None)
                near = next((c for c in clusters if distance_metres(lat,lon,c[0]["latitude"],c[0]["longitude"]) <= 3000), None)
                if near is None:
                    clusters.append([record])
                else:
                    near.append(record)
    return [dict(c[0], locality=next((r["locality"] for r in c if r["locality"]), None)) for c in clusters]


# Looks up beaches without blocking other requests. A problem with the place data only means that no
# beach is found.
async def mapped_beaches(name: str) -> list[dict]:
    try:
        return await asyncio.to_thread(_mapped_beaches, name)
    except (sqlite3.Error, OSError, ValueError):
        return []


# Collects words that are used as town names often enough to be reliable.
@lru_cache(maxsize=1)
def _town_words(*indexes):
    counts = Counter()
    for path in indexes:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            for town, count in db.execute("SELECT locality, count(*) FROM places GROUP BY locality"):
                counts.update(dict.fromkeys(_key(town or "").split(), count))
    return frozenset(word for word, count in counts.items() if count >= 20 and len(word) > 3)


# Finds records whose rounded pin is a less exact copy of another record. Only a name used by
# exactly two records counts, so chains and common names stay.
@lru_cache(maxsize=1)
def _misplaced_copies(*indexes):
    """Only a name used by exactly two records counts, so chains and common names
    stay.
    """
    names, spots = {}, Counter()
    for path in indexes:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            for uid, name, kind, y, x in db.execute("SELECT uid, name, kind, lat, lon FROM places"):
                names.setdefault((_key(name), kind), []).append((uid, y, x))
                if all(abs(v*60-round(v*60)) < .006 for v in (y,x)):
                    spots[round(y,5), round(x,5)] += 1
    copies = set()
    for pair in names.values():
        if len(pair) == 2:
            rounded = [spots[round(y,5), round(x,5)] >= 5 for _,y,x in pair]
            if rounded[0] != rounded[1] and distance_metres(*pair[0][1:], *pair[1][1:]) <= MISPLACED_COPY_METERS:
                copies.add(pair[rounded.index(True)][0])
    return frozenset(copies)


# Removes words such as "mountain" or "rock" from a name before it is compared.
def _peak_key(name):
    return re.sub(r"\b(?:mountain|rock|kanda|peak|hill)\b", "", _key(name)).strip()


# Finds sights whose whole address is the name of one well-known town far from the pin, and
# mountains that OpenStreetMap maps only somewhere else.
def _pins_far_from_address(overture, osm):
    """Sights whose whole address is the name of one well-known town far from the pin,
    and mountains that OpenStreetMap maps only somewhere else.
    """
    towns, sights, peaks = {}, [], {}
    for path in (overture, osm):
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            for uid, name, kind, label, y, x, locality, address in db.execute(
                    "SELECT uid, name, kind, label, lat, lon, locality, address FROM places"):
                if locality:
                    towns.setdefault(_key(locality), []).append((y, x))
                if kind == "attraction" or label == "Mountain":
                    sights.append((uid, name, label, y, x, _key(locality or ""), _key(address or "")))
                if path == osm and label == "Mountain" and _peak_key(name):
                    peaks.setdefault(_peak_key(name), []).append((y, x))
    wrong = set()
    for uid, name, label, y, x, locality, address in sights:
        if (label == "Mountain" and (spots := peaks.get(_peak_key(name)))
                and min(distance_metres(y, x, *spot) for spot in spots) > 10_000):
            wrong.add(uid)
            continue
        pins = towns.get(address, ())
        if len(pins) < 20 or address in {locality, "new town"}:
            continue
        centre = median(pin[0] for pin in pins), median(pin[1] for pin in pins)
        if (sum(distance_metres(*centre, *pin) < 12_000 for pin in pins) >= len(pins) * 0.7
                and min(distance_metres(y, x, *pin) for pin in pins) > 15_000):
            wrong.add(uid)
    return wrong


# Writes a name as one word, so "Uda Walawe" and "Udawalawe" are the same park.
def _joined(name):
    return "".join(_fold(word) for word in _key(name).split() if word not in {"sri", "lanka", "srilanka", "the"})


# Finds Overture records that sit on a default town pin or that OpenStreetMap maps
# elsewhere. National parks are left out of that comparison, because they are too large for
# two pins to be compared.
@lru_cache(maxsize=1)
def _wrong_pins(overture, osm):
    """Overture records on a default town pin, and those that OpenStreetMap maps
    elsewhere. A national park is too large for its two pins to be compared.
    """
    wrong, mapped, towns, parks = set(), {}, _town_words(overture, osm), {}
    with closing(sqlite3.connect(osm.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        for name, y, x in db.execute("SELECT name, lat, lon FROM places WHERE kind='attraction'"):
            if words := distinct_words(name):
                mapped.setdefault(words, []).append((y, x))
            if _ONE_OF_A_KIND.search(name):
                parks.setdefault(_joined(name), []).append((y, x))
    with closing(sqlite3.connect(overture.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
        pins = {(y, x): count for y, x, count in db.execute(
            "SELECT lat, lon, count(*) FROM places GROUP BY lat, lon HAVING count(*) > ?", (DEFAULT_PIN_RECORDS,))}
        copies = {}
        for uid, name, y, x in db.execute("SELECT uid, name, lat, lon FROM places WHERE name LIKE '%national park%'"):
            copies.setdefault(_joined(name), []).append((uid, y, x))
        for key, found in copies.items():
            spots = parks.get(key, ())
            if len(spots) != 1 and len(found) < FEWEST_PARK_COPIES:
                continue
            centre = spots[0] if len(spots) == 1 else (median(y for _, y, _ in found), median(x for _, _, x in found))
            reach = FAR_PIN_METERS if len(spots) == 1 else FAR_COPY_METERS
            wrong.update(uid for uid, y, x in found if distance_metres(y, x, *centre) > reach)
        busiest = [pin for pin, count in pins.items() if count >= 100]
        for uid, name, kind, label, y, x in db.execute("SELECT uid, name, kind, label, lat, lon FROM places"):
            if (y, x) in pins or any(abs(y-a) < 2e-4 and abs(x-b) < 2e-4 for a, b in busiest):
                wrong.add(uid)
            elif kind == "attraction" and label not in {"National Park", "Nature Preserve"}:
                spots = mapped.get(distinct_words(name), ())
                if len(spots) == 1 and 150 < distance_metres(y, x, *spots[0]) <= MISPLACED_COPY_METERS:
                    wrong.add(uid)
                elif (len(spots) == 1 and distance_metres(y, x, *spots[0]) > FAR_PIN_METERS
                        and (_ONE_OF_A_KIND.search(name) or label == "Beach" and towns & set(_key(name).split()))):
                    wrong.add(uid)
            elif (_ONE_OF_A_KIND.search(name) and len(spots := mapped.get(distinct_words(name), ())) == 1
                    and distance_metres(y, x, *spots[0]) > FAR_PIN_METERS):
                wrong.add(uid)
    return frozenset(wrong | _pins_far_from_address(overture, osm))


_STREET_WORDS = {"road", "street", "mawatha", "lane", "lanka", "place", "main"}


# Finds places that are mapped twice. The same street address at both pins is the proof, because a
# second pin may otherwise be a branch.
@lru_cache(maxsize=1)
def _pinned_twice(*indexes):
    """The same street address at both pins shows one place mapped twice. Without
    that proof, a second pin may be a branch.
    """
    towns, names = _town_words(*indexes), {}
    for path in indexes:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            for name, kind, address, y, x in db.execute("SELECT name, kind, address, lat, lon FROM places"):
                names.setdefault((_key(name), kind), []).append((name, address or "", y, x))
    twice = {}
    for (key, kind), pair in names.items():
        if len(pair) != 2 or spelling_key(pair[0][0]) is None:
            continue
        one, other = (_key(address) for _,address,_,_ in pair)
        streets = [{w for w in text.split() if len(w) > 3} - towns - _STREET_WORDS for text in (one, other)]
        if one and one == other and streets[0]:
            metres = 10_000
        elif streets[0] and streets[1] and not streets[0] & streets[1]:
            continue
        else:
            metres = {"restaurant": 500, "hotel": 10_000}.get(kind, 5000)
        if distance_metres(*pair[0][2:], *pair[1][2:]) <= metres:
            twice[key, kind] = metres
    return twice


# Lists every kind and label in the place files with the type IDs they answer to.
@lru_cache(maxsize=1)
def _place_types(*indexes):
    """Every kind and label in each index, with the category IDs they answer to."""
    types = []
    for path in indexes:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            types.append([(kind, label, _parents(kind, label))
                          for kind, label in db.execute("SELECT DISTINCT kind, label FROM places")])
    return types


# Loads how many places around a sight are named after it. Without the file every sight counts the same.
@lru_cache(maxsize=1)
def _mentions(overture):
    try:
        counts = json.loads(overture.with_name("mentions.json").read_text(encoding="ascii"))
        return {uid: count for uid, count in counts.items() if type(count) is int and count > 0}
    except (OSError, ValueError, AttributeError):
        return {}


# Adds a repeated record to the one that is kept. The record most places around it are named after is shown,
# so "Weligama Beach" is chosen over "Waligama Beach". After a tie the name with more known words wins.
def _join(known, row, dist, mentions, priority, towns):
    if (mentions, known_words(row[1], towns)) > (known["mentions"], known_words(known["shown"][2][1], towns)):
        known.update(mentions=mentions, shown=(priority, row[0], row, dist))


# Drops a sight when a closer one with the same name is already listed.
def _without_same_names(unique):
    kept, seen = [], {}
    for item in sorted(unique, key=lambda item: item[1]):
        _,_,_,_,row,note = item
        spots = seen.setdefault(_key(row[1]), [])
        same = next((other for y,x,other in spots if distance_metres(row[5],row[4],y,x) <= SAME_NAME_METERS), None)
        if same is None or vague_sight(row[1], frozenset()):
            spots.append((row[5],row[4],note))
            kept.append(item)
        else:
            same["mentions"] = max(same["mentions"], note["mentions"])
            same["sources"] |= note["sources"]
    return kept


# Returns the points for a sight that is well known where it stands: nearby places are named after it,
# both maps list it, or the destination is known for this kind of
# place. A sight without a name of its own loses points.
def _interest(mentions, sources, label, known_for, vague):
    return (min(MAXIMUM_MENTION_POINTS, MENTION_POINTS * math.log2(1 + mentions) * (not vague))
            + (BOTH_MAPS_POINTS if sources > 1 else 0)
            + (VAGUE_NAME_POINTS if vague else 0)
            + (KNOWN_FOR_POINTS if label in known_for else 0))


_preparing = Lock()


# Prepares the name lists before the first search. Searches that arrive in the meantime wait for it
# instead of repeating it.
def prepare_place_names():
    """Searches that arrive during the first preparation wait for it instead of repeating it."""
    settings = get_settings()
    indexes = settings.overture_index, settings.osm_index
    with _preparing:
        _town_words(*indexes)
        _misplaced_copies(*indexes)
        _wrong_pins(*indexes)
        _pinned_twice(*indexes)
        town_names(*indexes)
        _place_types(*indexes)
        _beaches(settings.osm_index, settings.overture_index)
        _mentions(settings.overture_index)


class _KeptPlaces:
    # Prepares the lists that make it quick to recognise a place again. Lists that join several
    # searches also compare the names of sights.
    def __init__(self, kind, sights=False):
        indexes = get_settings().overture_index, get_settings().osm_index
        self._spelled, self._cells, self._names, self._bare = {}, {}, {}, {}
        self._kind, self._towns, self._twice = kind, _town_words(*indexes), _pinned_twice(*indexes)
        self._sights = {} if sights and kind == "attraction" else None
        self._sight_towns = self._towns | destination_words() if self._sights is not None else None

    # Finds a kept place with the same name, or one confirmed as the same business. How far apart
    # the two may be depends on the kind of place.
    def _named_alike(self, name, label, y, x):
        reach = {plain_name(name): self._twice.get((_key(name), self._kind), 0),
                 **dict.fromkeys(confirmed_names(name), confirmed_metres(label))}
        for other, metres in reach.items():
            for a,b,value in self._names.get(other, ()):
                if distance_metres(y,x,a,b) <= metres:
                    return value
        if bare := without_town(name, self._towns):
            for a,b,metres,record,value,town in self._bare.get(bare[0], ()):
                if (distance_metres(y,x,a,b) <= min(repeated_name_metres(name, label), metres)
                        and (not town or not bare[1] or town == bare[1]) and not kept_apart(name, record[0])):
                    return value
        return None

    # Finds a kept place that is the same as this one, first by name, then by spelling and at last
    # among its neighbours.
    def find(self, name, label, y, x):
        label = true_label(name, label)
        if (value := self._named_alike(name, label, y, x)) is not None:
            return value
        for a,b,metres,record,value in self._spelled.get(spelling_key(name) or (), ()):
            if distance_metres(y,x,a,b) <= min(same_place_metres(label), metres) and not kept_apart(name, record[0]):
                return value
        for cell in self._around(label, y, x):
            for a,b,_,record,value in self._cells.get(cell, ()):
                if same_place((name,label), record, distance_metres(y,x,a,b), self._towns):
                    return value
        for named, metres in self._sight_names(name):
            for a,b,value in self._sights.get(named, ()):
                if distance_metres(y,x,a,b) <= metres:
                    return value
        return None

    # Returns the names a sight is recognised by and how far apart two records of it may be.
    def _sight_names(self, name):
        if self._sights is None:
            return []
        names = [(sight_key(name, self._sight_towns), SAME_SIGHT_METERS)]
        if not vague_sight(name, frozenset()):
            names.append((_key(name), SAME_NAME_METERS))
        return [item for item in names if item[0]]

    # Remembers a place for later comparisons.
    def add(self, name, label, y, x, value):
        label = true_label(name, label)
        entry = (y,x,same_place_metres(label),(name,label),value)
        for named, _ in self._sight_names(name):
            self._sights.setdefault(named, []).append((y,x,value))
        if spelled := spelling_key(name):
            self._spelled.setdefault(spelled, []).append(entry)
        self._cells.setdefault(self._around(label, y, x)[4], []).append(entry)
        if plain := plain_name(name):
            self._names.setdefault(plain, []).append((y,x,value))
        if bare := without_town(name, self._towns):
            self._bare.setdefault(bare[0], []).append((y,x,repeated_name_metres(name, label),(name,label),value,bare[1]))

    # Returns the map cells around a point. Beaches use larger cells, because their pins can
    # lie far apart.
    @staticmethod
    def _around(label, y, x):
        beach = label == "Beach"
        size = .035 if beach else .001
        row, column = math.floor(y/size), math.floor(x/size)
        return [(beach,row+i,column+j) for i in (-1,0,1) for j in (-1,0,1)]


# Removes repeated places and adds their matched types to the one that is kept.
def without_repeats(places, kind):
    kept, seen = [], _KeptPlaces(kind, sights=True)
    for place in places:
        label = (place.get("categories") or [{}])[0].get("name") or ""
        y, x = place.get("latitude"), place.get("longitude")
        if y is not None and x is not None:
            first = seen.find(place["name"], label, y, x)
            if first is not None:
                first["matchedCategories"] = [*first.get("matchedCategories", []), *(
                    match for match in place.get("matchedCategories", []) if match not in first.get("matchedCategories", []))]
                continue
            seen.add(place["name"], label, y, x, place)
        kept.append(place)
    return kept


# Shares places between several rankings in turn, so every group gets good results and no
# place appears twice.
def share_places(rankings, kind):
    seen, shared = _KeptPlaces(kind, sights=True), [[] for _ in rankings]
    waiting = [iter(places) for places in rankings]
    while waiting_lists := [i for i, places in enumerate(waiting) if places is not None]:
        for i in waiting_lists:
            for place in waiting[i]:
                label = (place.get("categories") or [{}])[0].get("name") or ""
                y, x, name = place.get("latitude"), place.get("longitude"), place.get("name")
                if name and y is not None and x is not None:
                    if seen.find(name, label, y, x) is not None:
                        continue
                    seen.add(name, label, y, x, place)
                shared[i].append(place)
                break
            else:
                waiting[i] = None
    return shared


_STATION = re.compile(r"\b(?:railway|train) station\b")
_COMMON_VENUE_WORDS = {"the", "of", "hotel", "resort", "railway", "train", "station", "sri", "lanka"}


# Finds places whose name contains every important word. OpenStreetMap comes first, because its
# places are drawn on the map.
def _venues(name, lat, lon, radius):
    prepare_place_names()
    settings = get_settings()
    indexes = settings.overture_index, settings.osm_index
    # Simplifies a name and drops its apostrophes, so names match with or without them.
    def spoken(text):
        return _key(re.sub(r"['\u2018\u2019`]", "", text))

    wanted = set(spoken(name).split()) - _COMMON_VENUE_WORDS
    if not wanted:
        return []
    station = _STATION.search(_key(name))
    clue = max(wanted, key=lambda word: (not word.endswith("s"), len(word)))
    clue = clue[:-1] if clue.endswith("s") and len(clue) > 3 else clue
    left_out = _misplaced_copies(*indexes) | _wrong_pins(*indexes)
    rows = []
    for priority, path in enumerate(indexes):
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            for row in db.execute("SELECT * FROM places WHERE name LIKE ?", (f"%{clue}%",)):
                uid,found,kind,label,x,y,*_ = row
                key = spoken(found)
                if (not wanted <= set(key.split()) or uid in left_out or disputed_place(uid, found, label)
                        or station and "station" not in key):
                    continue
                if lat is not None and distance_metres(y, x, lat, lon) > radius:
                    continue
                rows.append((len(key), -priority, uid, row))
    groups = {}
    for _,_,uid,row in sorted(rows, key=lambda r: r[:3])[:40]:
        _,found,kind,label,x,y,locality,address,*_ = row
        label = temple_label(found, label)
        groups.setdefault(kind, []).append(dict(
            id=uid, name=found, latitude=y, longitude=x, categories=[dict(id=_category(label) or None, name=label)],
            location=dict(address=address or None, locality=locality or None, country="Sri Lanka",
                          displayAddress=display_address(address, locality, y, x, indexes, uid))))
    return [place for kind, places in groups.items() for place in without_repeats(places, kind)]


# Finds places whose names hold every distinct word asked for, anywhere in Sri Lanka or
# around one point.
async def named_venues(name, *, latitude=None, longitude=None):
    """Places whose names hold every distinct word asked for, anywhere in Sri Lanka
    or around one point.
    """
    try:
        return await asyncio.to_thread(_venues, name, latitude, longitude, NAMED_VENUE_RADIUS_METERS)
    except (sqlite3.Error,OSError) as exc:
        raise HTTPException(503, "Places are unavailable right now. Please try again.") from exc


# Searches both place files around a point and joins records of the same place. SQLite picks the
# wanted types itself, because handing every nearby row to Python made parallel searches hold
# each other up. Among several spellings of one place, the one searched for wins, then the area's
# own spelling, then the record with the right type. Details from OpenStreetMap are never added
# to a different record.
def _search(lat, lon, radius, limit, sort, near, query, ids, known_for=None):
    prepare_place_names()
    settings = get_settings()
    dy = radius/110000
    dx = dy/max(.01, math.cos(math.radians(abs(lat)+dy)))
    plurals = {"restaurants": "restaurant", "museums": "museum", "hotels": "hotel",
               "beaches": "beach", "attractions": "attraction", "parks": "park", "temples": "temple",
               "gardens": "garden", "lakes": "lake", "waterfalls": "waterfall", "viewpoints": "viewpoint",
               "churches": "church", "mosques": "mosque", "cafes": "cafe", "mountains": "mountain"}
    wanted_name = _key(query)
    terms = {plurals.get(word, word) for word in wanted_name.split()} - {"the", "in", "and"}
    rows = []
    indexes = settings.overture_index, settings.osm_index
    left_out = _misplaced_copies(*indexes) | _wrong_pins(*indexes)
    for priority, (path, types) in enumerate(zip(indexes, _place_types(*indexes))):
        wanted = [value for kind, label, parents in types if ids & parents for value in (kind, label)]
        of_wanted_type = f"AND (p.kind, p.label) IN (VALUES {','.join(['(?,?)'] * (len(wanted) // 2))})" if ids else ""
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            if db.execute("PRAGMA user_version").fetchone() != (1,):
                raise sqlite3.DatabaseError("Invalid index version")
            if ids and not wanted:
                continue
            for row in db.execute(f"""
                SELECT p.* FROM spatial s JOIN places p ON p.rowid=s.id
                WHERE s.minx<=? AND s.maxx>=? AND s.miny<=? AND s.maxy>=? {of_wanted_type}
            """, (lon+dx,lon-dx,lat+dy,lat-dy,*wanted)):
                row = (*row[:3], temple_label(row[1], row[3]), *row[4:])
                uid,name,kind,label,x,y,locality,address,_,cuisine,access,sources = row
                if uid in left_out or disputed_place(uid, name, label):
                    continue
                if sort == "INTEREST" and _ONE_OF_A_KIND.search(name) and far_from_landmark(name, y, x):
                    continue
                if (kind == "attraction" and disputed_attraction(uid, name, label)
                        or kind == "restaurant" and disputed_eatery(name, label)):
                    continue
                dist = distance_metres(y,x,lat,lon)
                if dist > radius:
                    continue
                words = {plurals.get(word, word)
                         for word in _key(" ".join((name,label,kind,cuisine.replace("_"," ")))).split()}
                matches = len(terms & words)
                if not ids and (not terms or matches != len(terms)):
                    continue
                # The town of a sight is often a village, such as Thisawewa for Isurumuniya, so sights go by distance.
                if near and sort != "INTEREST" and _has_conflicting_locality({"locality":locality}, expected_locality=near):
                    continue
                identity = _key(name)
                relevance = (int(wanted_name != identity), -matches) if sort == "RELEVANCE" else ()
                rows.append((priority, relevance, dist, uid, identity, row))

    town = _key(near) if near else ""
    seen, places = {}, {}
    unique, well_known = [], []
    mentions = _mentions(settings.overture_index) if sort == "INTEREST" else {}
    towns, sights = _town_words(*indexes) | destination_words(), {}
    for priority, relevance, dist, uid, identity, row in sorted(
            rows, key=lambda r: (r[1][:1], bool(town) and town not in r[4],
                                r[5][3] != true_label(r[5][1], r[5][3]), *r)):
        _,name,kind,label,x,y,locality,address,_,cuisine,access,sources = row
        nearby = seen.setdefault((identity,kind), [])
        family = "attraction" if kind == "other" else kind
        same = places.get(family) or places.setdefault(family, _KeptPlaces(family))
        known = next((note for a,b,note in nearby if distance_metres(y,x,a,b) <= 35), None) or same.find(name, label, y, x)
        if known:
            _join(known, row, dist, mentions.get(uid, 0), priority, towns)
            known["sources"].add(priority)
            continue
        others = confirmed_names(name) if sort == "INTEREST" else ()
        notable = sort == "INTEREST" and (others or mentions.get(uid) or _ONE_OF_A_KIND.search(name))
        if notable:
            alike, reach = folded_words(name) - _AGE_WORDS, FAR_PIN_METERS if _ONE_OF_A_KIND.search(name) else SAME_NAME_METERS
            known = next((note for words,other,a,b,note in well_known
                          if (alike == words or other in others) and distance_metres(y,x,a,b) <= reach), None)
            if known:
                _join(known, row, dist, mentions.get(uid, 0), priority, towns)
                known["sources"].add(priority)
                continue
        named = sight_key(name, towns) if sort == "INTEREST" else None
        if named:
            known = next((note for a,b,note in sights.get(named, ()) if distance_metres(y,x,a,b) <= SAME_SIGHT_METERS), None)
            if known:
                _join(known, row, dist, mentions.get(uid, 0), priority, towns)
                known["sources"].add(priority)
                continue
        note = dict(mentions=mentions.get(uid, 0), sources={priority}, shown=(priority, uid, row, dist))
        if named:
            sights.setdefault(named, []).append((y,x,note))
        if notable:
            well_known.append((alike,plain_name(name),y,x,note))
        nearby.append((y,x,note))
        same.add(name, label, y, x, note)
        unique.append((relevance, dist, priority, uid, row, note))
    interest = {}
    if sort == "INTEREST":
        labels, landmarks = known_for
        unique = [(relevance, note["shown"][3], note["shown"][0], note["shown"][1], note["shown"][2], note)
                  for relevance,_,_,_,_,note in unique]
        unique = _without_same_names(unique)
        interest = {uid: _interest(note["mentions"], len(note["sources"]), row[3], labels,
                                   vague_sight(row[1], towns))
                    for _,_,_,uid,row,note in unique}
        for landmark in landmarks:
            wanted = re.compile(rf"\b{re.escape(_key(landmark))}s?\b")
            found = [(-interest[uid], dist, uid) for _,dist,_,uid,row,_ in unique
                     if wanted.search(re.sub(r"\W+", " ", re.sub(r"['\u2018\u2019`]", "", row[1].casefold())))]
            if found:
                interest[min(found)[2]] += LANDMARK_POINTS
        unique = [((INTEREST_POINTS_PER_KM*dist/1000 - interest[uid],), dist, priority, uid, row, note)
                  for _,dist,priority,uid,row,note in unique]
    results = []
    for _,dist,priority,uid,row,_ in sorted(unique, key=lambda item: item[:4])[:limit]:
        _,name,kind,label,x,y,locality,address,_,cuisine,access,sources = row
        labels = [label]
        if kind == "restaurant":
            labels.extend(part.replace("_"," ").title()+" Restaurant" for part in cuisine.split(";")
                          if re.fullmatch("[a-z_]{2,36}",part))
        location = dict(address=address or None, locality=locality or None, region=None, country="Sri Lanka",
                        displayAddress=display_address(address, locality, y, x, indexes, uid))
        results.append(dict(id=uid,name=name,latitude=y,longitude=x,distanceMeters=round(dist),
                            categories=[dict(id=_category(c) or None,name=c) for c in dict.fromkeys(labels)],
                            location=location, telephone=None, website=None,
                            source="OpenStreetMap" if priority else "Overture Maps", attribution=ATTRIBUTION,
                            **({"interest": round(interest[uid], 2)} if uid in interest else {})))
    return results


# Checks a search and runs it without blocking other requests.
async def search_places(*, latitude, longitude, query=None, near=None, category_ids=None,
                        radius=DEFAULT_SEARCH_RADIUS_METERS, limit=6, sort="RELEVANCE", known_for=None):
    if (any(type(v) not in (int,float) for v in (latitude,longitude)) or
            not -90 <= latitude <= 90 or not -180 <= longitude <= 180 or
            type(radius) is not int or not 1 <= radius <= MAXIMUM_SEARCH_RADIUS_METERS or
            type(limit) is not int or not 1 <= limit <= MAXIMUM_SEARCH_RESULTS):
        raise HTTPException(422, "Invalid coordinates, radius or place limit.")
    if any(v is not None and (not isinstance(v,str) or not v.isprintable()) for v in (query,near)):
        raise HTTPException(422, "Invalid search text.")
    query = (query or "").strip()
    near = (near or "").split(",")[0].strip()
    if (query and not 2 <= len(query) <= 80) or (not query and not category_ids):
        raise HTTPException(422, "Supply a category or a query of 2 to 80 characters.")
    if category_ids is not None and (not isinstance(category_ids,list) or len(category_ids)>80 or any(
            not isinstance(i,str) or not re.fullmatch("[a-zA-Z0-9]{1,64}",i) for i in category_ids)):
        raise HTTPException(422, "Invalid place category.")
    sort = sort.strip().upper() if isinstance(sort,str) else ""
    if sort not in ("RELEVANCE","DISTANCE") and (sort != "INTEREST" or known_for is None):
        raise HTTPException(422, "Unknown place sort.")
    try:
        return await asyncio.to_thread(_search,latitude,longitude,radius,limit,sort,near,query,
                                       {i.lower() for i in category_ids or []}, known_for)
    except (sqlite3.Error,OSError) as exc:
        raise HTTPException(503, "Places are unavailable right now. Please try again.") from exc


# Simplifies a town name and removes endings such as "city". One search compares the same towns
# thousands of times, so the results are kept.
@lru_cache(maxsize=4096)
def _normalize_locality_text(
    value: str,
) -> str:
    normalized = unicodedata.normalize(
        "NFKC",
        value,
    ).casefold()
    normalized = re.sub(r"[^\w]+", " ", normalized, flags=re.UNICODE).strip()
    words = normalized.split()

    while words and words[-1] in {
        "city",
        "municipality",
        "town",
    }:
        words.pop()

    return " ".join(words)


# Tells whether two words differ by one letter at most.
def _is_one_edit_apart(
    first: str,
    second: str,
) -> bool:
    if abs(len(first) - len(second)) > 1:
        return False

    if len(first) > len(second):
        first, second = second, first

    first_index = 0
    second_index = 0
    differences = 0

    while first_index < len(first) and second_index < len(second):
        if first[first_index] == second[second_index]:
            first_index += 1
            second_index += 1
            continue

        differences += 1

        if differences > 1:
            return False

        if len(first) == len(second):
            first_index += 1

        second_index += 1

    return differences + (len(second) - second_index) <= 1


# Tells whether two town names mean the same town. Longer names may differ by one letter.
def _locality_names_match(
    expected: str,
    actual: str,
) -> bool:
    normalized_expected = _normalize_locality_text(expected).replace(" ", "")
    normalized_actual = _normalize_locality_text(actual).replace(" ", "")

    if not normalized_expected or not normalized_actual:
        return False

    if normalized_expected == normalized_actual:
        return True

    return min(len(normalized_expected), len(normalized_actual)) >= 5 and (
        _is_one_edit_apart(
            normalized_expected,
            normalized_actual,
        )
    )


# Tells whether a place belongs to another town than the one searched for. Names without Latin
# letters cannot be compared and do not count.
def _has_conflicting_locality(
    raw_location: Any,
    *,
    expected_locality: str,
) -> bool:
    if not isinstance(raw_location, dict):
        return False

    locality_values = [
        value
        for field in (
            "locality",
            "post_town",
        )
        if isinstance((value := raw_location.get(field)), str) and value.strip()
    ]

    if not locality_values:
        return False

    if any(
        _locality_names_match(
            expected_locality,
            locality_value,
        )
        for locality_value in locality_values
    ):
        return False

    return any(
        re.search(
            r"[a-z]",
            _normalize_locality_text(locality_value),
        )
        is not None
        for locality_value in locality_values
    )
