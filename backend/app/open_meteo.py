"""Looks up Sri Lankan towns through Open-Meteo."""

import logging
import math
from typing import Any

import httpx
from fastapi import HTTPException, status
from app.coordinates import is_number
from app.http_connections import send_lookup, shared_transport
from app.sri_lanka_boundary import is_supported_coordinate

logger = logging.getLogger(__name__)

OPEN_METEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
_MAXIMUM_REMEMBERED_SEARCHES = 512
_remembered: dict[tuple[str, int], list[dict[str, Any]]] = {}


# Finds towns by name and returns only usable results in Sri Lanka. Towns do not move, so found ones
# are remembered while the server runs.
async def search_sri_lankan_locations(
    query: str,
    limit: int = 8,
) -> list[dict[str, Any]]:
    normalized_query = query.strip()

    if len(normalized_query) < 2:
        return []

    safe_limit = max(1, min(limit, 20))
    key = (normalized_query, safe_limit)
    if key in _remembered:
        return [dict(location) for location in _remembered[key]]

    params = {
        "name": normalized_query,
        "count": safe_limit,
        "language": "en",
        "format": "json",
        "countryCode": "LK",
    }

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(
                timeout=10.0,
                connect=5.0,
            ),
            follow_redirects=True,
            transport=shared_transport,
        ) as client:
            response = await send_lookup(lambda: client.get(
                OPEN_METEO_GEOCODING_URL,
                params=params,
            ), seconds=15)

            response.raise_for_status()

    except httpx.TimeoutException as error:
        logger.warning("The location service took too long to respond.")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="The location service took too long to respond.",
        ) from error

    except httpx.HTTPStatusError as error:
        logger.warning("Location service error %s", error.response.status_code)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The location service is currently unavailable.",
        ) from error

    except httpx.RequestError as error:
        logger.warning("The location service could not be reached: %s", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The location service is currently unavailable.",
        ) from error

    try:
        payload = response.json()
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The location service is currently unavailable.",
        ) from error

    if not isinstance(payload, dict):
        return []

    results = payload.get("results", [])

    if not isinstance(results, list):
        return []

    locations: list[dict[str, Any]] = []

    for result in results:
        if not isinstance(result, dict):
            continue

        if str(result.get("country_code") or "").upper() != "LK":
            continue

        latitude = result.get("latitude")
        longitude = result.get("longitude")

        if (
            not is_number(latitude)
            or not is_number(longitude)
            or not math.isfinite(float(latitude))
            or not math.isfinite(float(longitude))
            or not -90 <= float(latitude) <= 90
            or not -180 <= float(longitude) <= 180
            or not is_supported_coordinate(latitude, longitude)
        ):
            continue

        name = str(result.get("name") or "").strip()
        admin1 = str(result.get("admin1") or "").strip()
        admin2 = str(result.get("admin2") or "").strip()
        admin3 = str(result.get("admin3") or "").strip()
        admin4 = str(result.get("admin4") or "").strip()
        feature_code = str(result.get("feature_code") or "").strip()
        population = result.get("population")

        if not name:
            continue

        label_parts = list(
            dict.fromkeys(
                part
                for part in [
                    name,
                    admin4,
                    admin3,
                    admin2,
                    admin1,
                ]
                if part
            )
        )

        locations.append(
            {
                "id": result.get("id"),
                "name": name,
                "displayName": ", ".join(label_parts),
                "admin1": admin1 or None,
                "admin2": admin2 or None,
                "admin3": admin3 or None,
                "admin4": admin4 or None,
                "featureCode": feature_code or None,
                "population": (
                    int(population)
                    if isinstance(population, int)
                    and not isinstance(population, bool)
                    and population >= 0
                    else None
                ),
                "latitude": float(latitude),
                "longitude": float(longitude),
                "timezone": result.get("timezone"),
                "country": str(result.get("country") or "Sri Lanka"),
                "countryCode": "LK",
            }
        )

    if locations:
        if len(_remembered) >= _MAXIMUM_REMEMBERED_SEARCHES:
            _remembered.pop(next(iter(_remembered)))
        _remembered[key] = [dict(location) for location in locations]
    return locations
