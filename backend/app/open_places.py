"""Read-only, offline place retrieval. No network fallback or provider credentials."""
import asyncio
import math
import re
import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing, nullcontext
from functools import lru_cache
from typing import Any

from fastapi import HTTPException

from app.config import get_settings
from app.place_address import display_address, town_names
from app.place_quality import (
    confirmed_metres, confirmed_names, disputed_attraction, kept_apart, plain_name, repeated_name_metres, same_place,
    same_place_metres, spelling_key, true_label, without_town,
)
from app.sri_lanka_boundary import is_near_coast

DEFAULT_SEARCH_RADIUS_METERS = 15000
MISPLACED_COPY_METERS = 5000
MAXIMUM_SEARCH_RADIUS_METERS = 100000
MAXIMUM_SEARCH_RESULTS = 50
ATTRIBUTION = ("Overture Maps Foundation · © OpenStreetMap contributors · "
               "https://www.openstreetmap.org/copyright · "
               "https://github.com/DillonFernandez/TripLogic/tree/main/backend/data/places-20261222")


def create_search_client():
    # The existing caller scopes a batch of searches with an async context.
    return nullcontext()


def _key(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def _category(label):
    return re.sub("[^a-z0-9]", "", label.lower())


def _distance(y, x, lat, lon):
    dy, dx = math.radians(y-lat), math.radians(x-lon)
    a = math.sin(dy/2)**2 + math.cos(math.radians(y))*math.cos(math.radians(lat))*math.sin(dx/2)**2
    return 12742000 * math.asin(min(1, math.sqrt(a)))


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


def _beach_key(name):
    """Fold common spellings, so Passikudah equals Pasikuda and Mt Lavinia equals Mount Lavinia."""
    text = re.sub(r"\bmt\b", "mount", _key(name).removesuffix(" sri lanka"))
    text = re.sub(r" beach$", "", text.strip())
    return re.sub(r"h\b", "", re.sub(r"(.)\1", r"\1", text))


def _mapped_beaches(name):
    wanted, settings, clusters = _beach_key(name), get_settings(), []
    for path in (settings.osm_index, settings.overture_index):
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            for uid,found,lon,lat,locality in db.execute(
                    "SELECT uid,name,lon,lat,locality FROM places WHERE kind='attraction' AND label='Beach' ORDER BY uid"):
                if not wanted or _beach_key(found) != wanted or not is_near_coast(lat,lon,1000):
                    continue
                # Many unrelated records on one spot mark a default town pin, not the beach.
                if db.execute("""SELECT count(*) FROM spatial s JOIN places p ON p.rowid=s.id
                        WHERE s.minx<=? AND s.maxx>=? AND s.miny<=? AND s.maxy>=? AND p.lon=? AND p.lat=?""",
                        (lon+1e-4,lon-1e-4,lat+1e-4,lat-1e-4,lon,lat)).fetchone()[0] > 10:
                    continue
                record = dict(id=uid,name=found,latitude=lat,longitude=lon,locality=locality or None)
                near = next((c for c in clusters if _distance(lat,lon,c[0]["latitude"],c[0]["longitude"]) <= 3000), None)
                if near is None:
                    clusters.append([record])
                else:
                    near.append(record)
    return [dict(c[0], locality=next((r["locality"] for r in c if r["locality"]), None)) for c in clusters]


async def mapped_beaches(name: str) -> list[dict]:
    """Beaches in the place data with this name, one per physical beach."""
    try:
        return await asyncio.to_thread(_mapped_beaches, name)
    except (sqlite3.Error, OSError, ValueError):
        return []


@lru_cache(maxsize=1)
def _town_words(*indexes):
    """Words the place data uses as town names, which do not tell two places apart."""
    counts = Counter()
    for path in indexes:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            for town, count in db.execute("SELECT locality, count(*) FROM places GROUP BY locality"):
                counts.update(dict.fromkeys(_key(town or "").split(), count))
    return frozenset(word for word, count in counts.items() if count >= 20 and len(word) > 3)


@lru_cache(maxsize=1)
def _misplaced_copies(*indexes):
    """Second records of a place that carry a rounded town position instead of its own.

    Only a name used by exactly two records counts, so chains and common names stay.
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
            if rounded[0] != rounded[1] and _distance(*pair[0][1:], *pair[1][1:]) <= MISPLACED_COPY_METERS:
                copies.add(pair[rounded.index(True)][0])
    return frozenset(copies)


_STREET_WORDS = {"road", "street", "mawatha", "lane", "lanka", "place", "main"}


@lru_cache(maxsize=1)
def _pinned_twice(*indexes):
    """Names that two records in the whole country share, with how far apart they may be.

    The same street address at both pins shows one place that was mapped twice. Different
    addresses show two places. A restaurant without that proof may be a branch.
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
        if _distance(*pair[0][2:], *pair[1][2:]) <= metres:
            twice[key, kind] = metres
    return twice


def prepare_place_names():
    indexes = get_settings().overture_index, get_settings().osm_index
    _town_words(*indexes)
    _misplaced_copies(*indexes)
    _pinned_twice(*indexes)
    town_names(*indexes)


class _KeptPlaces:
    """Places already shown, to recognise another record of the same one."""

    def __init__(self, kind):
        indexes = get_settings().overture_index, get_settings().osm_index
        self._spelled, self._cells, self._names, self._bare = {}, {}, {}, {}
        self._kind, self._towns, self._twice = kind, _town_words(*indexes), _pinned_twice(*indexes)

    def _named_alike(self, name, label, y, x):
        """The same name mapped twice, with and without its town, or confirmed as one place."""
        reach = {plain_name(name): self._twice.get((_key(name), self._kind), 0),
                 **dict.fromkeys(confirmed_names(name), confirmed_metres(label))}
        for other, metres in reach.items():
            for a,b,value in self._names.get(other, ()):
                if _distance(y,x,a,b) <= metres:
                    return value
        if bare := without_town(name, self._towns):
            for a,b,metres,record,value,town in self._bare.get(bare[0], ()):
                if (_distance(y,x,a,b) <= min(repeated_name_metres(name, label), metres)
                        and (not town or not bare[1] or town == bare[1]) and not kept_apart(name, record[0])):
                    return value
        return None

    def find(self, name, label, y, x):
        label = true_label(name, label)
        if (value := self._named_alike(name, label, y, x)) is not None:
            return value
        for a,b,metres,record,value in self._spelled.get(spelling_key(name) or (), ()):
            if _distance(y,x,a,b) <= min(same_place_metres(label), metres) and not kept_apart(name, record[0]):
                return value
        for cell in self._around(label, y, x):
            for a,b,_,record,value in self._cells.get(cell, ()):
                if same_place((name,label), record, _distance(y,x,a,b), self._towns):
                    return value
        return None

    def add(self, name, label, y, x, value):
        label = true_label(name, label)
        entry = (y,x,same_place_metres(label),(name,label),value)
        if spelled := spelling_key(name):
            self._spelled.setdefault(spelled, []).append(entry)
        self._cells.setdefault(self._around(label, y, x)[4], []).append(entry)
        if plain := plain_name(name):
            self._names.setdefault(plain, []).append((y,x,value))
        if bare := without_town(name, self._towns):
            self._bare.setdefault(bare[0], []).append((y,x,repeated_name_metres(name, label),(name,label),value,bare[1]))

    @staticmethod
    def _around(label, y, x):
        beach = label == "Beach"
        size = .035 if beach else .001
        row, column = math.floor(y/size), math.floor(x/size)
        return [(beach,row+i,column+j) for i in (-1,0,1) for j in (-1,0,1)]


def without_repeats(places, kind):
    """Drop later copies of a place that separate searches returned under other records."""
    kept, seen = [], _KeptPlaces(kind)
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


def share_places(rankings, kind):
    """Give each place to one of several lists. The lists take turns, each with its best place left."""
    seen, shared = _KeptPlaces(kind), [[] for _ in rankings]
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


def _search(lat, lon, radius, limit, sort, near, query, ids):
    settings = get_settings()
    dy = radius/110000
    dx = dy/max(.01, math.cos(math.radians(abs(lat)+dy)))
    plurals = {"restaurants": "restaurant", "museums": "museum", "hotels": "hotel",
               "beaches": "beach", "attractions": "attraction", "parks": "park"}
    terms = {plurals.get(word, word) for word in _key(query).split()} - {"the", "in", "and"}
    rows = []
    misplaced = _misplaced_copies(settings.overture_index, settings.osm_index)
    for priority, path in enumerate((settings.overture_index, settings.osm_index)):
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            if db.execute("PRAGMA user_version").fetchone() != (1,):
                raise sqlite3.DatabaseError("Invalid index version")
            for row in db.execute("""
                SELECT p.* FROM spatial s JOIN places p ON p.rowid=s.id
                WHERE s.minx<=? AND s.maxx>=? AND s.miny<=? AND s.maxy>=?
            """, (lon+dx,lon-dx,lat+dy,lat-dy)):
                uid,name,kind,label,x,y,locality,address,_,cuisine,access,sources = row
                if uid in misplaced:
                    continue
                if kind == "attraction" and disputed_attraction(uid, name, label):
                    continue
                if ids and not ids.intersection(_parents(kind,label)):
                    continue
                dist = _distance(y,x,lat,lon)
                if dist > radius:
                    continue
                if near and _has_conflicting_locality({"locality":locality}, expected_locality=near):
                    continue
                identity = _key(name)
                words = set(_key(" ".join((name,label,kind,cuisine.replace("_"," ")))).split())
                matches = len(terms & words)
                if not ids and (not terms or matches != len(terms)):
                    continue
                relevance = (int(_key(query) != identity), -matches) if sort == "RELEVANCE" else ()
                rows.append((priority, relevance, dist, uid, identity, row))

    # Select the primary record before sorting. Never attach OSM assertions to a different record.
    # Among respellings of one place, keep the name searched for, then the area's own spelling,
    # then the record filed under the right type.
    town = _key(near) if near else ""
    seen, places = {}, {}
    unique = []
    for priority, relevance, dist, uid, identity, row in sorted(
            rows, key=lambda r: (r[1][:1], bool(town) and town not in r[4],
                                r[5][3] != true_label(r[5][1], r[5][3]), *r)):
        _,name,kind,label,x,y,locality,address,_,cuisine,access,sources = row
        nearby = seen.setdefault((identity,kind), [])
        if any(_distance(y,x,a,b) <= 35 for a,b in nearby):
            continue
        same = places.get(kind) or places.setdefault(kind, _KeptPlaces(kind))
        if same.find(name, label, y, x):
            continue
        nearby.append((y,x))
        same.add(name, label, y, x, True)
        unique.append((relevance, dist, priority, uid, row))
    indexes = settings.overture_index, settings.osm_index
    results = []
    for _,dist,priority,uid,row in sorted(unique)[:limit]:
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
                            source="OpenStreetMap" if priority else "Overture Maps", attribution=ATTRIBUTION))
    return results


async def search_places(*, latitude, longitude, query=None, near=None, category_ids=None,
                        radius=DEFAULT_SEARCH_RADIUS_METERS, limit=6, sort="RELEVANCE", client=None):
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
    if sort not in ("RELEVANCE","DISTANCE"):
        raise HTTPException(422, "Unknown place sort.")
    try:
        return await asyncio.to_thread(_search,latitude,longitude,radius,limit,sort,near,query,
                                       {i.lower() for i in category_ids or []})
    except (sqlite3.Error,OSError) as exc:
        raise HTTPException(503, "The local place index is unavailable.") from exc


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
