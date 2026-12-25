"""Describes where a place is using only recorded place data."""

import math
import re
import sqlite3
import statistics
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache

from app.place_quality import spelling_key

COUNTRY = "Sri Lanka"
MINIMUM_TOWN_RECORDS = 20
MINIMUM_TIMES_WRITTEN = 10
NEIGHBOURS = 15
IN_TOWN_METERS = 4000
NEAR_TOWN_METERS = 5000


# Returns the distance in metres. The simple formula is exact enough for the short distances here.
def _distance(a, b, c, d):
    y = math.radians(c-a)
    x = math.radians(d-b)*math.cos(math.radians((a+c)/2))
    return 6371000*math.hypot(x, y)


# Opens a place file for reading only.
def _connect(path):
    return closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1))


# Reduces a town name to its letters for comparison.
def _town_key(text):
    return re.sub(r"[\W\d_]+", " ", text.casefold()).strip()


# Tells whether the found area and the recorded town have the same name.
def _same_name(where, locality):
    known, recorded = spelling_key(where.removeprefix("Near ")), spelling_key(locality)
    return bool(known and recorded) and (known in recorded or recorded in known)


# Recognises Sinhala or Tamil text that was damaged by a wrong encoding.
def _is_garbled(text):
    return any(mark in text for mark in ("\u00e0\u00b6", "\u00e0\u00b7", "\u00e0\u00ae", "\u00e0\u00af", "\ufffd"))


# Splits an address at commas and line breaks.
def _parts(address):
    return [part.strip() for part in re.split(r"[,\n]", address or "") if part.strip()]


# Tells whether a pin is rounded to whole minutes, which means its position is only rough.
def _is_rounded(lat, lon):
    return all(abs(value*60-round(value*60)) < .006 for value in (lat, lon))


# Finds the towns with enough records and calculates their middle. A name shared by towns in
# different areas has no single middle and is left out.
@lru_cache(maxsize=1)
def town_names(*indexes):
    localities, written, spellings, points = Counter(), Counter(), defaultdict(Counter), defaultdict(list)
    for path in indexes:
        with _connect(path) as db:
            for address, locality, lat, lon in db.execute("SELECT address, locality, lat, lon FROM places"):
                key = _town_key(locality) if locality and locality.isascii() else ""
                if key and not key.endswith((" district", " province")):
                    localities[key] += 1
                    spellings[key][re.sub(r"[\s\d.]+$", "", locality)] += 1
                    points[key].append((lat, lon))
                written.update({_town_key(part) for part in _parts(address)})
    towns = {}
    for key, count in localities.items():
        if len(key) > 3 and count >= MINIMUM_TOWN_RECORDS and written[key] >= MINIMUM_TIMES_WRITTEN:
            y, x = (statistics.median(values) for values in zip(*points[key]))
            if sum(_distance(y, x, *point) <= 10000 for point in points[key]) >= .8*count:
                name = max(spellings[key], key=lambda text: (text != text.lower(), spellings[key][text]))
                towns[key] = name, y, x
    return towns


# Finds known towns in an address.
def _named_towns(address, locality, towns):
    return {key for key in map(_town_key, (locality or "", *_parts(address))) if key in towns}


# Finds the nearest records that name a town and searches further out until there are enough.
def _neighbours(lat, lon, indexes, towns, ignore):
    found = []
    for reach in (300, 1000, 3000):
        dy = reach/110000
        dx = dy/math.cos(math.radians(lat))
        found = []
        for path in indexes:
            with _connect(path) as db:
                for uid, address, locality, y, x in db.execute("""
                    SELECT p.uid, p.address, p.locality, p.lat, p.lon FROM spatial s JOIN places p ON p.rowid=s.id
                    WHERE s.minx<=? AND s.maxx>=? AND s.miny<=? AND s.maxy>=?
                """, (lon+dx, lon-dx, lat+dy, lat-dy)):
                    if uid != ignore and not _is_rounded(y, x) and (named := _named_towns(address, locality, towns)):
                        found.append((_distance(lat, lon, y, x), sorted(named)))
        if len(found) >= NEIGHBOURS:
            break
    return sorted(found)[:NEIGHBOURS]


# Describes the area from the towns its neighbours name, or by the distance to the nearest town when
# they do not agree.
@lru_cache(maxsize=20_000)
def area(lat, lon, indexes, ignore=None):
    towns = town_names(*indexes)
    around = _neighbours(lat, lon, indexes, towns, ignore)
    if len(around) >= 5:
        votes = Counter(town for _, named in around for town in named)
        town, count = max(votes.items(), key=lambda vote: (vote[1], vote[0]))
        name, y, x = towns[town]
        away = _distance(lat, lon, y, x)
        if count >= .8*len(around) and around[-1][0] <= 1000 and away <= IN_TOWN_METERS:
            return name
        if count >= .5*len(around) and away <= NEAR_TOWN_METERS:
            return f"Near {name}"
    if not towns:
        return None
    away, name = min((_distance(lat, lon, y, x), name) for name, y, x in towns.values())
    return f"Near {name}" if away <= NEAR_TOWN_METERS else f"{away/1000:.0f} km from {name}"


# Builds the address on the card from recorded data only and adds the area when no known
# town is named.
def display_address(address, locality, lat, lon, indexes, uid=None):
    address = "" if _is_garbled(address or "") else address or ""
    locality = "" if _is_garbled(locality or "") else (locality or "").strip(" .,-")
    if locality.islower():
        locality = locality.title()
    parts, seen = [], {_town_key(COUNTRY), "srilanka"}
    for part in [*(piece.strip(" .") for piece in re.split(r"[,\n]", address)), locality]:
        key = re.sub(r"\W+", " ", part.casefold()).strip()
        if key and key not in seen:
            seen.add(key)
            parts.append(part)
    if not _named_towns(address, locality, town_names(*indexes)):
        where = area(lat, lon, indexes, uid)
        recorded = bool(locality) and not locality.casefold().endswith((" district", " province"))
        if where and not (recorded and (" km from " in where or _same_name(where, locality))):
            if parts and where.startswith("Near "):
                where = "near " + where[5:]
            district = parts and parts[-1].casefold().endswith(" district")
            parts.insert(len(parts)-1 if district else len(parts), where)
            parts[0] = parts[0][:1].upper() + parts[0][1:]
    return ", ".join([*parts, COUNTRY])
