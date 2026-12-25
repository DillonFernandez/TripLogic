"""Assesses recorded accessibility information for a venue."""

import json
import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.sri_lanka_boundary import is_supported_coordinate

Status = Literal["supported", "limited", "unsuitable", "unknown"]
VENUE_ACCESS_UNKNOWN = "Venue accessibility is unknown. Confirm the entrance and any required facilities with the venue."
ACCESS_ORDER = {"supported": 0, "limited": 1, "unknown": 2, "unsuitable": 3}
MAX_EVIDENCE_AGE_DAYS = 365

_ATTRIBUTES = {
    "wheelchairAccess": ("wheelchair access", r"wheelchairs?|wheelchair (?:access|accessib(?:le|ility)|friendly)|(?:general |venue )?accessibility|mobility access"),
    "accessibleEntrance": ("accessible public entrance", r"(?:wheelchair[- ]accessible|accessible) (?:public )?entrances?"),
    "stepFreeEntrance": ("step-free public entrance", r"step[- ]free (?:public )?(?:entrances?|access|entry)|step[- ]free|no (?:stairs|steps)(?: at the entrance)?"),
    "accessibleToilet": ("wheelchair-accessible toilet", r"(?:wheelchair[- ]accessible|accessible) (?:toilets?|restrooms?|washrooms?|bathrooms?)"),
    "accessibleLift": ("wheelchair-accessible lift", r"(?:wheelchair[- ]accessible|accessible) (?:lifts?|elevators?)"),
    "stepFreeSummit": ("step-free access to the summit", r"step[- ]free (?:summit|(?:access|route|ascent) (?:to (?:the )?)?summit)"),
}


# Reduces a name to plain lower-case words.
def _identity(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


# Finds the access feature that a wording means.
def accessibility_attribute(text: str) -> str | None:
    return next((key for key, (_, pattern) in _ATTRIBUTES.items() if re.fullmatch(pattern, text.strip(), re.I)), None)


# Returns the readable name of an access feature.
def accessibility_label(key: str) -> str:
    return _ATTRIBUTES[key][0]


@dataclass(frozen=True)
class Evidence:
    attribute: str
    status: Literal["supported", "limited", "unsuitable"]
    source: str
    url: str
    date: str | None
    date_kind: Literal["operator page checked", "surveyed", "map record checked"]
    limitation: str

    # Tells whether the information is recent enough to rely on. The date of a map record does not
    # count, because nobody visited the place for it.
    def is_current(self, today: date) -> bool:
        return (
            self.date is not None
            and self.date_kind != "map record checked"
            and 0 <= (today - date.fromisoformat(self.date)).days <= MAX_EVIDENCE_AGE_DAYS
        )


@dataclass(frozen=True)
class Venue:
    key: str
    names: tuple[str, ...]
    localities: tuple[str, ...]
    category_names: tuple[str, ...]
    kind: str
    latitude: float
    longitude: float
    radius_metres: int
    evidence: tuple[Evidence, ...]

    # Tells whether a record is about this place. Name, town, type and position must all fit, so
    # information never reaches a similar place nearby.
    def matches(self, candidate: dict[str, Any], kind: str) -> bool:
        location = candidate.get("location")
        lat, lon = candidate.get("latitude"), candidate.get("longitude")
        categories = candidate.get("categories")
        if (
            kind != self.kind or not isinstance(location, dict)
            or not isinstance(location.get("locality"), str)
            or _identity(location["locality"]) not in self.localities
            or not isinstance(candidate.get("name"), str)
            or _identity(candidate["name"]) not in self.names
            or _identity(str(location.get("country") or "")) not in {"", "lk", "sri lanka"}
            or not isinstance(categories, list)
            or not any(
                isinstance(category, dict)
                and isinstance(category.get("name"), str)
                and _identity(category["name"]) in self.category_names
                for category in categories
            )
            or not is_supported_coordinate(lat, lon)
        ):
            return False
        dlat = math.radians(lat - self.latitude)
        dlon = math.radians(lon - self.longitude)
        h = math.sin(dlat / 2) ** 2 + (
            math.cos(math.radians(lat)) * math.cos(math.radians(self.latitude)) * math.sin(dlon / 2) ** 2
        )
        return 12_742_000 * math.asin(math.sqrt(min(h, 1))) <= self.radius_metres


# Loads the access records once.
@lru_cache(maxsize=1)
def venue_catalog() -> tuple[Venue, ...]:
    directory = Path(__file__).with_name("venue_evidence")
    records = []
    for filename in ("sri_lanka_osm.json", "sri_lanka_operators.json"):
        for row in json.loads((directory / filename).read_text(encoding="utf-8")):
            records.append(Venue(
                key=row["key"],
                kind=row["kind"],
                latitude=row["latitude"],
                longitude=row["longitude"],
                radius_metres=row["radius_metres"],
                names=tuple(_identity(value) for value in row["names"]),
                localities=tuple(_identity(value) for value in row["localities"]),
                category_names=tuple(_identity(value) for value in row["category_names"]),
                evidence=tuple(Evidence(**entry) for entry in row["evidence"]),
            ))
    return tuple(records)


@dataclass(frozen=True)
class AttributeAssessment:
    attribute: str | None
    label: str
    status: Status
    reason: str
    sources: tuple[Evidence, ...] = ()

    # Writes the result for one access feature with its sources.
    def explanation(self) -> str:
        sources = []
        for item in self.sources:
            checked = f", {item.date_kind} {item.date}" if item.date else ", survey date unknown"
            sources.append(f"{item.source}{checked}, {item.url}. {item.limitation}")
        return f"{self.label.capitalize()} — {self.status}. {self.reason} {' '.join(sources)}".strip()


@dataclass(frozen=True)
class AccessibilityAssessment:
    status: Status
    attributes: tuple[AttributeAssessment, ...]

    # Returns the result in the form that is saved with the card.
    def payload(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "attributes": [
                {
                    "attribute": attribute.attribute, "label": attribute.label,
                    "status": attribute.status, "reason": attribute.reason,
                    "sources": [asdict(source) for source in attribute.sources],
                }
                for attribute in self.attributes
            ],
        }

    # Writes the result for the whole place as text.
    def explanation(self) -> str:
        heading = {
            "supported": "Venue evidence supports the requested accessibility attributes.",
            "limited": "Venue accessibility evidence is limited or only covers some requested attributes.",
            "unsuitable": "Venue evidence identifies a barrier for a requested accessibility attribute.",
            "unknown": VENUE_ACCESS_UNKNOWN,
        }[self.status]
        return " ".join([heading, *(attribute.explanation() for attribute in self.attributes)])


# Judges one access feature. Old records or sources that disagree count as unknown.
def _assess_attribute(
    key: str | None, label: str, evidence: tuple[Evidence, ...], today: date,
) -> AttributeAssessment:
    if key is None:
        return AttributeAssessment(key, label, "unknown", "I couldn't check this. Ask the place before you go.")
    claims = tuple(item for item in evidence if item.attribute == key)
    current = tuple(item for item in claims if item.is_current(today))
    if not current:
        reason = "The records I have are too old to rely on. Ask the place before you go." if claims else "I couldn't find any information about this. Ask the place before you go."
        return AttributeAssessment(key, label, "unknown", reason, claims)
    statuses = {item.status for item in current}
    if len(statuses) != 1:
        return AttributeAssessment(key, label, "unknown", "The sources disagree. Ask the place before you go.", current)
    return AttributeAssessment(key, label, current[0].status, "", current)


# Judges the access of a place for the traveller's needs. If records of several places match,
# nothing is claimed, and one barrier makes the place unsuitable.
def assess_venue_accessibility(
    candidate: dict[str, Any], kind: str, needs: tuple[str, ...], mode: str | None, *, today: date,
) -> AccessibilityAssessment | None:
    if not needs and mode != "wheelchair":
        return None
    requested = [("wheelchairAccess", _ATTRIBUTES["wheelchairAccess"][0])] if mode == "wheelchair" else []
    for need in needs:
        if not isinstance(need, str) or not need.strip():
            continue
        key = accessibility_attribute(need)
        requested.append((key, _ATTRIBUTES[key][0] if key is not None else need.strip()))
    if not requested:
        return None

    matches = [venue for venue in venue_catalog() if venue.matches(candidate, kind)]
    ambiguous = len({venue.key for venue in matches}) > 1
    evidence = tuple(item for venue in matches for item in venue.evidence) if not ambiguous else ()
    attributes = tuple(
        AttributeAssessment(key, label, "unknown", "I couldn't tell which records are for this place. Ask the place before you go.")
        if ambiguous else _assess_attribute(key, label, evidence, today)
        for key, label in dict.fromkeys(requested)
    )
    statuses = {attribute.status for attribute in attributes}
    if "unsuitable" in statuses:
        status = "unsuitable"
    elif statuses == {"supported"}:
        status = "supported"
    elif "supported" in statuses or "limited" in statuses:
        status = "limited"
    else:
        status = "unknown"
    return AccessibilityAssessment(status, attributes)
