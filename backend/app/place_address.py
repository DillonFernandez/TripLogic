"""Describe where a place is, using only what the place data records.

Street addresses are shown as recorded. Many map records have neither an address nor a town.
Those are described by the town that the addresses of the places around them name.
"""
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


def _distance(a, b, c, d):
    y = math.radians(c-a)
    x = math.radians(d-b)*math.cos(math.radians((a+c)/2))
    return 6371000*math.hypot(x, y)


def _connect(path):
    return closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1))


def _town_key(text):
    # "Colombo 03" and "Kandy 20000" name Colombo and Kandy.
    return re.sub(r"[\W\d_]+", " ", text.casefold()).strip()


def _same_name(where, locality):
    """Whether the area only repeats the recorded town, as in Katharagama and Kataragama."""
    known, recorded = spelling_key(where.removeprefix("Near ")), spelling_key(locality)
    return bool(known and recorded) and (known in recorded or recorded in known)


def _is_garbled(text):
    return any(mark in text for mark in ("\u00e0\u00b6", "\u00e0\u00b7", "\u00e0\u00ae", "\u00e0\u00af", "\ufffd"))


def _parts(address):
    return [part.strip() for part in re.split(r"[,\n]", address or "") if part.strip()]


def _is_rounded(lat, lon):
    """Whole-minute positions stand for a town, not for the place itself."""
    return all(abs(value*60-round(value*60)) < .006 for value in (lat, lon))


@lru_cache(maxsize=1)
def town_names(*indexes):
    """Towns that people write in addresses, with their usual spelling and middle point."""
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
            # A name shared by towns in different areas has no single middle point.
            if sum(_distance(y, x, *point) <= 10000 for point in points[key]) >= .8*count:
                name = max(spellings[key], key=lambda text: (text != text.lower(), spellings[key][text]))
                towns[key] = name, y, x
    return towns


def _named_towns(address, locality, towns):
    return {key for key in map(_town_key, (locality or "", *_parts(address))) if key in towns}


def _neighbours(lat, lon, indexes, towns, ignore):
    """The nearest places whose own address or town is known, as (metres, towns)."""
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


@lru_cache(maxsize=20_000)
def area(lat, lon, indexes, ignore=None):
    """"Weligama" when the places around agree on it, otherwise how far the nearest town is."""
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


def display_address(address, locality, lat, lon, indexes, uid=None):
    """The recorded address, completed with the area where the record names no known town."""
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
