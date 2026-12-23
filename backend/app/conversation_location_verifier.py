from __future__ import annotations

import math
import asyncio
import re
import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.conversation_models import (
    TravelLocation,
    TravelLocationSource,
)
from app.open_meteo import search_sri_lankan_locations
from app.open_places import mapped_beaches, search_places
from app.sri_lanka_boundary import is_near_coast, is_supported_coordinate


ADMINISTRATIVE_SEAT_FEATURE_PREFIXES = (
    "PPLC",
    "PPLA",
)

GENERIC_LOCALITY_SUFFIXES = (
    " city",
    " municipality",
    " town",
)


class LocationResolutionStatus(str, Enum):
    VERIFIED = "verified"
    AMBIGUOUS = "ambiguous"
    NOT_FOUND = "notFound"


@dataclass(frozen=True, slots=True)
class LocationResolution:
    status: LocationResolutionStatus
    location: TravelLocation | None = None
    candidates: tuple[str, ...] = ()
    candidate_locations: tuple[TravelLocation, ...] = ()

    @property
    def is_verified(self) -> bool:
        return (
            self.status is LocationResolutionStatus.VERIFIED
            and self.location is not None
            and self.location.is_route_ready
        )


async def resolve_sri_lankan_location(
    query: str,
) -> LocationResolution:
    resolution = await _resolve_town(query)
    if resolution.is_verified or "," in query:
        return resolution
    # The town lookup misses some beaches, and knows only an inland namesake of others.
    beaches = [TravelLocation(
        display_name=", ".join(dict.fromkeys(filter(None, (beach["name"].strip(" ."), beach["locality"]))))[:150],
        locality_name=re.sub(r"\s+beach$", "", beach["name"].strip(" ."), flags=re.I),
        source=TravelLocationSource.SEARCHED, provider_place_id=beach["id"], country_code="LK",
        latitude=beach["latitude"], longitude=beach["longitude"], verified=True,
    ) for beach in await mapped_beaches(query)
        if is_supported_coordinate(beach["latitude"], beach["longitude"])]

    def beside(town: TravelLocation, beach: TravelLocation) -> bool:
        return max(abs(town.latitude - beach.latitude), abs(town.longitude - beach.longitude)) < 0.05

    towns = resolution.candidate_locations
    if re.search(r"\bbeach$", query.strip(), re.I):
        # "Unawatuna Beach" cannot mean the inland Unawatuna.
        coastal = ([town for town in towns if any(beside(town, beach) for beach in beaches)] or beaches
                   or [town for town in towns if is_near_coast(town.latitude, town.longitude, 2000)])
        if len(coastal) == 1:
            return LocationResolution(LocationResolutionStatus.VERIFIED, location=coastal[0])
    extra = [beach for beach in beaches if not any(beside(town, beach) for town in towns)]
    if not extra:
        return resolution
    if not towns and len(extra) == 1:
        return LocationResolution(LocationResolutionStatus.VERIFIED, location=extra[0])
    choices = (*extra, *towns)[:8]
    return LocationResolution(LocationResolutionStatus.AMBIGUOUS,
                              candidates=tuple(choice.display_name for choice in choices), candidate_locations=choices)


async def _resolve_town(
    query: str,
) -> LocationResolution:
    # "Galle, Galle District" adds nothing to the town's own name.
    normalized_query = re.sub(r"^([^,]+?),\s*\1 district$", r"\1", query.strip(), flags=re.I)

    if len(normalized_query) < 2:
        return LocationResolution(
            status=LocationResolutionStatus.NOT_FOUND,
        )

    results = await search_sri_lankan_locations(
        normalized_query.split(",", 1)[0].strip(),
        limit=8,
    )

    resolution = resolve_location_results(
        query=normalized_query,
        results=results,
    )
    if resolution.status is LocationResolutionStatus.NOT_FOUND:
        # "Mirissa Beach" and "Galle town" name the locality they belong to.
        name, comma, qualifiers = normalized_query.partition(",")
        town = re.sub(r"\s+(?:beach|town|city|area|village|side)$", "", name.strip(), flags=re.I)
        if town != name.strip():
            return await _resolve_town(town + comma + qualifiers)
    return resolution


async def resolve_sri_lankan_venue(query: str, *, hotel: bool = False) -> LocationResolution:
    name, _, locality = query.partition(",")
    name, locality = name.strip(), locality.strip()
    if not 2 <= len(name) <= 80:
        return LocationResolution(LocationResolutionStatus.NOT_FOUND)
    if locality:
        scope = await resolve_sri_lankan_location(locality)
        if not scope.is_verified:
            return LocationResolution(LocationResolutionStatus.NOT_FOUND)
        anchor = scope.location
        pools = [await search_places(query=name, latitude=anchor.latitude, longitude=anchor.longitude,
                                    radius=10000, limit=12)]
    else:
        # The established provider API bounds a search to 100 km. Search
        # overlapping Sri Lankan regions without assuming a venue's locality.
        pools = await asyncio.gather(*(search_places(query=name, latitude=lat, longitude=lon,
            radius=100000, limit=12) for lat, lon in ((7.2906, 80.6337), (6.9271, 79.8612),
                (6.0535, 80.2210), (8.3114, 80.4037), (8.5874, 81.2152), (9.6615, 80.0255),
                (7.7102, 81.6924), (6.1241, 81.1185), (8.0243, 79.8283))))
    return resolve_venue_results(name, [place for pool in pools for place in pool], hotel=hotel)


def _road_name(address: object) -> str:
    """The street without its house number, so "77 Galle Rd" equals "Galle Road"."""
    text = _normalize_location_text(str(address or "")).split(",")
    road = next((part.strip() for part in text if re.search(r"[a-z]", part)), "")
    return re.sub(r"\brd\b", "road", re.sub(r"^[\d/ ]+[a-z]?\s+", "", road)).strip()


def resolve_venue_results(name: str, places: list[dict[str, Any]], *, hotel: bool = False) -> LocationResolution:
    def identity(value: str) -> str:
        return _normalize_location_text(value).removeprefix("the ")

    def hotel_identity(value: str) -> str:
        return re.sub(r" (?:hotel|resort)$", "", identity(value))

    matches = {}
    for place in places:
        address = place.get("location") or {}
        categories = {str(item.get("name", "")).casefold() for item in place.get("categories", [])}
        is_hotel = any(re.search(r"\b(?:hotel|resort|motel|guest house|bed and breakfast|hostel|lodging)\b", label) for label in categories)
        provider_id, venue_name = place.get("id"), place.get("name")
        if not provider_id or not venue_name or not categories or (hotel and not is_hotel):
            continue
        if address.get("country") not in ("LK", "Sri Lanka") or not is_supported_coordinate(place.get("latitude"), place.get("longitude")):
            continue
        primary_name = re.sub(r"\s+\([^()]+\)$", "", venue_name)
        if identity(name) not in {identity(venue_name), identity(primary_name)} and not (
            hotel and hotel_identity(name) == hotel_identity(primary_name)
        ):
            continue
        if provider_id in matches:
            continue
        road = _road_name(address.get("address"))
        if any(hotel_identity(re.sub(r"\s+\([^()]+\)$", "", known.provider_venue_name or "")) == hotel_identity(primary_name)
               and max(abs(known.latitude - place["latitude"]), abs(known.longitude - place["longitude"]))
               < (0.01 if road and road in _normalize_location_text(known.display_name) else 0.004)
               for known in matches.values()):
            continue  # Several source records describe the same building.
        locality = _optional_text(address.get("locality"))
        street = _optional_text(address.get("address"))
        label = ", ".join(dict.fromkeys(filter(None, (venue_name, street.rstrip(", ") if street else None, locality))))
        matches[provider_id] = TravelLocation(display_name=label[:150], locality_name=locality,
            source=TravelLocationSource.FIXED_PLACE, provider_place_id=provider_id, country_code="LK",
            provider_venue_name=venue_name[:200],
            provider_venue_categories=sorted({value[:200] for value in categories if value})[:30],
            latitude=place["latitude"], longitude=place["longitude"], verified=True)
    if len(matches) == 1:
        return LocationResolution(LocationResolutionStatus.VERIFIED, location=next(iter(matches.values())))
    if not matches:
        return LocationResolution(LocationResolutionStatus.NOT_FOUND)
    candidates = tuple(list(matches.values())[:8])
    labels = [item.display_name for item in candidates]
    candidates = tuple(item.model_copy(update={"display_name": f"{item.display_name[:110]} ({item.latitude:.5f}, {item.longitude:.5f})"})
                       if labels.count(item.display_name) > 1 else item for item in candidates)
    return LocationResolution(LocationResolutionStatus.AMBIGUOUS, candidates=tuple(p.display_name for p in candidates), candidate_locations=candidates)


def resolve_location_results(
    *,
    query: str,
    results: list[dict[str, Any]],
) -> LocationResolution:
    normalized_query = _normalize_location_text(query)
    locality_query, qualifiers = _query_parts(normalized_query)

    valid_results = [
        result
        for result in results
        if _is_valid_result(result) and _is_sri_lankan_result(result)
    ]

    if not valid_results:
        return LocationResolution(
            status=LocationResolutionStatus.NOT_FOUND,
        )

    scored_results = [
        (result, evidence)
        for result in valid_results
        if (
            evidence := _match_evidence(
                locality_query=locality_query,
                qualifiers=qualifiers,
                result=result,
            )
        )
        is not None
    ]

    # A place that merely starts with the requested name ("Sigiriya Airport")
    # is not a competing reading of an exact match ("Sigiriya").
    if any(evidence[2] >= 3 for _, evidence in scored_results):
        exact_districts = {result.get("admin2") for result, evidence in scored_results if evidence[2] >= 3}
        # Likewise a suburb inside the named town does not compete with the town.
        scored_results = [(result, evidence) for result, evidence in scored_results
                          if evidence[2] >= 3 or evidence[2] == 2 and result.get("admin2") not in exact_districts]

    # Rank is not disambiguation: an exact village and a populous town can both
    # be plausible. Collapse only duplicate records for the same nearby locality.
    distinct_results = []
    for result, evidence in sorted(scored_results, key=lambda item: item[1], reverse=True):
        if not any(_same_locality(result, existing) for existing in distinct_results):
            distinct_results.append(result)

    if len(distinct_results) == 1 and any(e[0] > 0 for _, e in scored_results):
        return LocationResolution(
            status=LocationResolutionStatus.VERIFIED,
            location=_build_travel_location(distinct_results[0]),
        )

    candidate_results = (
        distinct_results
        if scored_results
        else valid_results
    )

    candidate_locations = [_build_travel_location(r) for r in candidate_results]
    labels = [location.display_name for location in candidate_locations]
    candidate_locations = [
        location.model_copy(update={"display_name": (
            f"{location.display_name[:110]} ({location.latitude:.5f}, {location.longitude:.5f})"
        )}) if labels.count(location.display_name) > 1 else location
        for location in candidate_locations
    ]
    return LocationResolution(
        status=LocationResolutionStatus.AMBIGUOUS,
        candidates=tuple(location.display_name for location in candidate_locations),
        candidate_locations=tuple(candidate_locations),
    )


def _build_travel_location(
    result: dict[str, Any],
) -> TravelLocation:
    provider_id = result.get("id")

    return TravelLocation(
        display_name=str(result["displayName"]),
        locality_name=_optional_text(result.get("name")),
        source=TravelLocationSource.SEARCHED,
        latitude=float(result["latitude"]),
        longitude=float(result["longitude"]),
        provider_place_id=(str(provider_id) if provider_id is not None else None),
        country_code="LK",
        admin1=_optional_text(result.get("admin1")),
        admin2=_optional_text(result.get("admin2")),
        admin3=_optional_text(result.get("admin3")),
        admin4=_optional_text(result.get("admin4")),
        feature_code=_optional_text(
            result.get("featureCode") or result.get("feature_code")
        ),
        population=_population_or_none(result.get("population")),
        verified=True,
    )


def _is_valid_result(
    result: dict[str, Any],
) -> bool:
    display_name = str(result.get("displayName") or "").strip()

    latitude = result.get("latitude")
    longitude = result.get("longitude")

    return (
        bool(display_name)
        and isinstance(latitude, (int, float))
        and not isinstance(latitude, bool)
        and isinstance(longitude, (int, float))
        and not isinstance(longitude, bool)
        and math.isfinite(float(latitude))
        and math.isfinite(float(longitude))
        and -90 <= float(latitude) <= 90
        and -180 <= float(longitude) <= 180
        and is_supported_coordinate(latitude, longitude)
    )


def _is_sri_lankan_result(
    result: dict[str, Any],
) -> bool:
    country_code = str(
        result.get("countryCode") or result.get("country_code") or ""
    ).strip()

    return country_code.upper() == "LK"


def _match_evidence(
    *,
    locality_query: str,
    qualifiers: tuple[str, ...],
    result: dict[str, Any],
) -> tuple[int, int, int] | None:
    if not locality_query:
        return None

    name = _normalize_location_text(str(result.get("name") or ""))
    admin_values = tuple(
        value
        for field in ("admin1", "admin2", "admin3", "admin4")
        if (value := _normalize_location_text(str(result.get(field) or "")))
    )

    if qualifiers and not all(
        any(_admin_identity(qualifier) == _admin_identity(value) for value in admin_values)
        or qualifier == "sri lanka"
        for qualifier in qualifiers
    ):
        return None

    if name == locality_query:
        name_evidence = 4
    elif _without_generic_locality_suffix(name) == locality_query:
        name_evidence = 3
    elif locality_query in admin_values:
        name_evidence = 2
    elif name.startswith(f"{locality_query} "):
        name_evidence = 1
    else:
        return None

    exact_admin_match = locality_query in admin_values
    feature_code = str(
        result.get("featureCode") or result.get("feature_code") or ""
    ).strip().upper()
    administrative_seat = feature_code.startswith(
        ADMINISTRATIVE_SEAT_FEATURE_PREFIXES
    )
    population = _population_or_none(result.get("population"))

    if qualifiers:
        corroboration = 4
    elif exact_admin_match:
        corroboration = 3
    elif administrative_seat:
        corroboration = 2
    elif population is not None and population > 0:
        corroboration = 1
    else:
        corroboration = 0

    return (
        corroboration,
        1 if population is not None and population > 0 else 0,
        name_evidence,
    )


def _admin_identity(value: str) -> str:
    return re.sub(r"\s+(?:district|province|division)$", "", value).strip()


def _same_locality(first: dict, second: dict) -> bool:
    name1 = _without_generic_locality_suffix(_normalize_location_text(str(first.get("name") or "")))
    name2 = _without_generic_locality_suffix(_normalize_location_text(str(second.get("name") or "")))
    administration = [(first.get(key), second.get(key)) for key in ("admin1", "admin2", "admin3", "admin4")]
    if any(a and b and a != b for a, b in administration):
        return False
    # A record that lacks district details describes the same-named town beside it.
    reach = 0.0005 if all(a == b for a, b in administration) else 0.03
    return name1 == name2 and (
        (float(first["latitude"]) - float(second["latitude"])) ** 2
        + (float(first["longitude"]) - float(second["longitude"])) ** 2
    ) < reach ** 2


def choose_location_candidate(location: TravelLocation, text: str) -> TravelLocation | None:
    """Resolve only an explicit unique reference to the saved, displayed set."""
    candidates = location.verification_candidates
    if not candidates:
        return None
    reply = _normalize_location_text(text)
    ordinal = re.fullmatch(
        r"(?:(?:use|choose|select|i mean) )?(?:the )?"
        r"(first|second|third|fourth|fifth|sixth|seventh|eighth|[1-8])"
        r"(?: (?:one|option|location))?(?: please)?", reply,
    )
    if ordinal:
        token = ordinal.group(1)
        names = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth")
        index = int(token) - 1 if token.isdigit() else names.index(token)
        return candidates[index] if index < len(candidates) and candidates[index].is_route_ready else None
    tokens = set(re.sub(r"\b(?:use|choose|select|please|the|one|in|location|district|province|division)\b", " ", reply).replace(",", " ").split())
    if not tokens or tokens & {"not", "no", "maybe", "or", "except", "but"}:
        return None
    matches = [c for c in candidates if tokens <= set(_normalize_location_text(c.display_name).replace(",", " ").split()) and c.is_route_ready]
    return matches[0] if len(matches) == 1 else None


def _query_parts(
    normalized_query: str,
) -> tuple[str, tuple[str, ...]]:
    parts = tuple(
        part.strip()
        for part in normalized_query.split(",")
        if part.strip()
    )

    if not parts:
        return "", ()

    return parts[0], parts[1:]


def _without_generic_locality_suffix(
    value: str,
) -> str:
    for suffix in GENERIC_LOCALITY_SUFFIXES:
        if value.endswith(suffix):
            return value[: -len(suffix)].strip()

    return value


def _optional_text(
    value: Any,
) -> str | None:
    normalized = str(value or "").strip()

    return normalized or None


def _population_or_none(
    value: Any,
) -> int | None:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < 0
    ):
        return None

    return value


def _unique_candidate_labels(
    results: list[dict[str, Any]],
) -> tuple[str, ...]:
    labels: list[str] = []
    seen: set[str] = set()

    for result in results:
        label = str(result.get("displayName") or "").strip()

        comparison_value = label.casefold()

        if not label or comparison_value in seen:
            continue

        seen.add(comparison_value)
        labels.append(label)

    return tuple(labels)


def _normalize_location_text(
    value: str,
) -> str:
    normalized = unicodedata.normalize(
        "NFKC",
        value,
    ).casefold()

    normalized = re.sub(
        r"[^\w\s,]",
        " ",
        normalized,
    )

    return re.sub(r"\s+", " ", normalized).strip()
