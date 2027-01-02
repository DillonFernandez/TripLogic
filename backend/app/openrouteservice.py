"""Gets travel times and distances from OpenRouteService."""

import logging
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.config import get_settings
from app.coordinates import is_number, validate_coordinates
from app.http_connections import send_lookup, shared_transport
from app.sri_lanka_boundary import is_supported_coordinate

logger = logging.getLogger(__name__)

OPENROUTESERVICE_BASE_URL = "https://api.heigit.org/openrouteservice"

MAXIMUM_MATRIX_LOCATIONS = 20
WHEELCHAIR_ROUTE_NOTICE = (
    "OpenRouteService estimated the journey using its wheelchair profile. "
    "Actual conditions and venue access are unverified."
)

TOWN_DRIVING_SECONDS = 20 * 60
TOWN_TRAFFIC_FACTOR = 1.5
OPEN_ROAD_TRAFFIC_FACTOR = 1.15
BUS_TIME_FACTOR = 1.3
BUS_WAIT_SECONDS = 15 * 60

# OpenRouteService has no bus, motorbike or tuk-tuk routes, so these use car routes as an estimate.
TRAVEL_MODE_PROFILES = {
    "driving": "driving-car",
    "tuk-tuk": "driving-car",
    "van": "driving-car",
    "truck": "driving-hgv",
    "bus": "driving-car",
    "motorbike": "driving-car",
    "walking": "foot-walking",
    "wheelchair": "wheelchair",
}


# Returns the route profile for a travel mode and refuses unsupported modes.
def _normalize_profile(
    travel_mode: str,
) -> str:
    normalized_mode = travel_mode.strip().lower()

    profile = TRAVEL_MODE_PROFILES.get(
        normalized_mode,
    )

    if profile is None:
        raise HTTPException(
            status_code=(status.HTTP_422_UNPROCESSABLE_CONTENT),
            detail="Travel mode must be driving, tuk-tuk, van, truck, bus, motorbike or walking.",
        )

    return profile


class RouteSearchTooLargeError(HTTPException):
    """The provider could not search this many journeys at once, but fewer may work."""


# Reads the error text of the route service, which can come in different forms.
def _extract_error_message(
    response: httpx.Response,
) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None

    if not isinstance(payload, dict):
        return None

    error = payload.get("error")
    nested = error.get("message") if isinstance(error, dict) else None
    for text in (error, nested, payload.get("message")):
        if isinstance(text, str) and text.strip():
            return text.strip()

    return None


# Checks the size of a route table and marks missing connections with None.
def _normalize_matrix(
    raw_matrix: Any,
    *,
    expected_size: int,
) -> list[list[float | None]]:
    if not isinstance(raw_matrix, list) or len(raw_matrix) != expected_size:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=("The route service returned an " "unexpected matrix."),
        )

    matrix: list[list[float | None]] = []

    for raw_row in raw_matrix:
        if not isinstance(raw_row, list) or len(raw_row) != expected_size:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=("The route service returned an " "unexpected matrix row."),
            )

        row: list[float | None] = []

        for raw_value in raw_row:
            if is_number(raw_value):
                row.append(float(raw_value))
            else:
                row.append(None)

        matrix.append(row)

    return matrix


# Adds usual traffic to a driving time, because the route service assumes empty roads. The first 20
# minutes get more, since short drives are mostly in towns.
def with_traffic_allowance(seconds: float) -> float:
    in_town = min(seconds, TOWN_DRIVING_SECONDS)
    return in_town * TOWN_TRAFFIC_FACTOR + (seconds - in_town) * OPEN_ROAD_TRAFFIC_FACTOR


# Turns a road time into a careful estimate for a bus, which stops on the way and has to be waited for.
def with_bus_allowance(seconds: float) -> float:
    return seconds * BUS_TIME_FACTOR + BUS_WAIT_SECONDS if seconds else 0


# Gets travel times and distances between the given places. OpenRouteService expects
# the longitude first.
async def get_route_matrix(
    *,
    locations: list[tuple[float, float]],
    travel_mode: str,
) -> dict[str, Any]:
    if len(locations) < 2:
        raise HTTPException(
            status_code=(status.HTTP_422_UNPROCESSABLE_CONTENT),
            detail=("At least two route locations " "are required."),
        )

    if len(locations) > MAXIMUM_MATRIX_LOCATIONS:
        raise HTTPException(
            status_code=(status.HTTP_422_UNPROCESSABLE_CONTENT),
            detail=("A maximum of twenty route locations " "can be processed."),
        )

    profile = _normalize_profile(
        travel_mode,
    )

    normalized_locations: list[dict[str, float]] = []

    request_locations: list[list[float]] = []

    for latitude, longitude in locations:
        validate_coordinates(
            latitude,
            longitude,
        )
        if profile == "wheelchair" and not is_supported_coordinate(latitude, longitude):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Wheelchair route locations must be within Sri Lanka.",
            )

        normalized_locations.append(
            {
                "latitude": float(latitude),
                "longitude": float(longitude),
            }
        )

        request_locations.append(
            [
                float(longitude),
                float(latitude),
            ]
        )

    settings = get_settings()

    api_key = settings.openrouteservice_api_key.get_secret_value().strip()

    matrix_url = f"{OPENROUTESERVICE_BASE_URL}" f"/v2/matrix/{profile}"

    request_body = {
        "locations": request_locations,
        "metrics": [
            "duration",
            "distance",
        ],
        "units": "m",
    }

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(
                timeout=20.0,
                connect=5.0,
            ),
            follow_redirects=True,
            transport=shared_transport,
        ) as client:
            response = await send_lookup(lambda: client.post(
                matrix_url,
                headers={
                    "Accept": "application/json",
                    "Authorization": api_key,
                    "Content-Type": "application/json",
                },
                json=request_body,
            ), seconds=25)

    except httpx.TimeoutException as error:
        logger.warning("The route service took too long to respond.")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=("The route service took too long " "to respond."),
        ) from error

    except httpx.RequestError as error:
        logger.warning("The route service could not be reached: %s", type(error).__name__)
        raise HTTPException(
            status_code=(status.HTTP_503_SERVICE_UNAVAILABLE),
            detail=("The route service is currently " "unavailable."),
        ) from error

    if response.status_code in {
        401,
        403,
    }:
        logger.error("The route service rejected the configured API key.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The route service is currently unavailable.",
        )

    if response.status_code == 429:
        logger.warning("The route service request limit has been reached.")
        raise HTTPException(
            status_code=(status.HTTP_503_SERVICE_UNAVAILABLE),
            detail=("The route service request limit " "has been reached."),
        )

    if response.status_code < 200 or response.status_code >= 300:
        message = _extract_error_message(response) or ""
        logger.warning("Route service error %s: %s", response.status_code, message)

        too_large = "limit of visited nodes" in message.casefold()
        raise (RouteSearchTooLargeError if too_large else HTTPException)(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The route service returned an error.",
        )

    try:
        payload = response.json()
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=("The route service returned " "invalid data."),
        ) from error

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=("The route service returned an " "unexpected response."),
        )

    if profile == "wheelchair":
        metadata = payload.get("metadata")
        query = metadata.get("query") if isinstance(metadata, dict) else None
        if not isinstance(query, dict) or query.get("profile") != profile:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="The route service did not confirm the requested wheelchair profile.",
            )

    location_count = len(normalized_locations)

    durations = _normalize_matrix(
        payload.get("durations"),
        expected_size=location_count,
    )

    distances = _normalize_matrix(
        payload.get("distances"),
        expected_size=location_count,
    )

    mode = travel_mode.strip().lower()
    if profile.startswith("driving"):
        durations = [[None if value is None else with_traffic_allowance(value) for value in row] for row in durations]
    if mode == "bus":
        durations = [[None if value is None else with_bus_allowance(value) for value in row] for row in durations]

    return {
        "travelMode": mode,
        "profile": profile,
        "locations": normalized_locations,
        "durationsSeconds": durations,
        "distancesMeters": distances,
    }
