"""Counts how often other places nearby are named after a sight, such as shops around "Galle Fort".

Run from backend/: python -m tools.build_place_mentions data/places-20261222
Reads only the two place indexes of the project and writes mentions.json beside them."""

import json
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from app.coordinates import distance_metres
from app.open_places import _town_words
from app.place_quality import _GENERIC, _fold, _latin_words, folded_words

NEARBY_METERS = 2500
FEWEST_MENTIONS = 2
_VAGUE = {"art", "gallery", "grand", "office", "ground", "car", "union", "bank", "food", "lk", "north", "south", "east", "west",
          "methodist", "catholic", "christian", "muslim", "silent", "happy", "star", "green", "blue", "golden", "royal"}
_SETTLEMENT = {"city", "town", "center", "centre", "junction", "village"}
_PERSON_LABELS = {"Monument", "Public Art"}
_PUBLIC_SERVICES = ("School", "Post Office", "Police", "Government", "Bus Station", "Train Station", "Railway Station",
                    "Hospital", "College", "Bank", "Community", "Marketplace")


# Counts the different names around every sight that contain all of its words. Names made only of general
# words, towns and statues of people prove nothing. A village filed as a sight is recognised by the
# schools and offices that carry the same single name.
def count_mentions(overture, osm):
    generic = {_fold(word) if len(word) > 3 else word for word in _GENERIC | _VAGUE}
    towns = {_fold(word) for word in _town_words(overture, osm)}
    by_word, sights = defaultdict(list), []
    for path in (overture, osm):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for uid, name, kind, label, y, x in db.execute("SELECT uid, name, kind, label, lat, lon FROM places"):
                words, plain = folded_words(name), set(_latin_words(name) or ())
                for word in words:
                    by_word[word].append((words, y, x, any(service in label for service in _PUBLIC_SERVICES)))
                if (kind == "attraction" and label not in _PERSON_LABELS and not plain & _SETTLEMENT
                        and any(len(word) > 4 and word not in _GENERIC | _VAGUE for word in plain)
                        and not words <= generic and not words <= towns):
                    sights.append((uid, words, label, y, x))
    counts = {}
    for uid, words, label, y, x in sights:
        rarest = min((by_word[word] for word in words), key=len)
        found, village = set(), False
        for other, a, b, service in rarest:
            if words < other and abs(a - y) < .03 and distance_metres(y, x, a, b) <= NEARBY_METERS:
                found.add(other)
                village = village or service
        if len(found) >= FEWEST_MENTIONS and not (village and len(words) == 1 and label != "Beach"):
            counts[uid] = len(found)
    return dict(sorted(counts.items()))


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    counts = count_mentions(folder / "overture.sqlite", folder / "osm.sqlite")
    (folder / "mentions.json").write_text(json.dumps(counts, separators=(",", ":")) + "\n", encoding="ascii", newline="\n")
    print(len(counts), "sights")
