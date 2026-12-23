"""Read-only, offline place retrieval. No network fallback or provider credentials."""
import asyncio
import math
import re
import sqlite3
import unicodedata
from contextlib import closing, nullcontext
from typing import Any

from fastapi import HTTPException

from app.config import get_settings
from app.place_quality import disputed_attraction, same_place_metres, spelling_key
from app.sri_lanka_boundary import is_near_coast

DEFAULT_SEARCH_RADIUS_METERS = 15000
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


def without_repeats(places):
    """Drop later copies of a place that separate searches returned under other records."""
    kept, seen = [], {}
    for place in places:
        spelled, label = spelling_key(place["name"]), (place.get("categories") or [{}])[0].get("name")
        same = seen.setdefault(spelled, [])
        y, x = place.get("latitude"), place.get("longitude")
        if spelled and y is not None and x is not None:
            first = next((other for a,b,metres,other in same
                          if _distance(y,x,a,b) <= min(same_place_metres(label), metres)), None)
            if first is not None:
                first["matchedCategories"] = [*first.get("matchedCategories", []), *(
                    match for match in place.get("matchedCategories", []) if match not in first.get("matchedCategories", []))]
                continue
            same.append((y,x,same_place_metres(label),place))
        kept.append(place)
    return kept


def _search(lat, lon, radius, limit, sort, near, query, ids):
    settings = get_settings()
    dy = radius/110000
    dx = dy/max(.01, math.cos(math.radians(abs(lat)+dy)))
    plurals = {"restaurants": "restaurant", "museums": "museum", "hotels": "hotel",
               "beaches": "beach", "attractions": "attraction", "parks": "park"}
    terms = {plurals.get(word, word) for word in _key(query).split()} - {"the", "in", "and"}
    rows = []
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
    # Among respellings of one place, keep the name searched for, then the area's own spelling.
    town = _key(near) if near else ""
    seen, places = {}, {}
    unique = []
    for priority, relevance, dist, uid, identity, row in sorted(
            rows, key=lambda r: (r[1][:1], bool(town) and town not in r[4], *r)):
        _,name,kind,label,x,y,locality,address,_,cuisine,access,sources = row
        nearby = seen.setdefault((identity,kind), [])
        if any(_distance(y,x,a,b) <= 35 for a,b in nearby):
            continue
        spelled = spelling_key(name)
        same = places.setdefault((spelled,kind), [])
        if spelled and any(_distance(y,x,a,b) <= min(same_place_metres(label), metres) for a,b,metres in same):
            continue
        nearby.append((y,x))
        same.append((y,x,same_place_metres(label)))
        unique.append((relevance, dist, priority, uid, row))
    results = []
    for _,dist,priority,uid,row in sorted(unique)[:limit]:
        _,name,kind,label,x,y,locality,address,_,cuisine,access,sources = row
        labels = [label]
        if kind == "restaurant":
            labels.extend(part.replace("_"," ").title()+" Restaurant" for part in cuisine.split(";")
                          if re.fullmatch("[a-z_]{2,36}",part))
        location = dict(address=address or None, locality=locality or None, region=None, country="Sri Lanka",
                        displayAddress=", ".join(dict.fromkeys(filter(None,(address,locality,"Sri Lanka")))))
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
