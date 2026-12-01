"""Offline country evidence; a bounding box is never proof of membership."""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

# The source coastline is not survey-grade. Fail closed near it rather than
# converting uncertain coastal/GPS positions into verified planning locations.
COASTAL_UNCERTAINTY_METERS = 100.0


@lru_cache(maxsize=1)
def _polygons() -> tuple:
    data = json.loads((Path(__file__).parent / "data/sri_lanka.geojson").read_text())
    polygons = []
    for feature in data["features"]:
        geometry = feature["geometry"]
        if geometry["type"] == "Polygon":
            polygons.append(geometry["coordinates"])
        elif geometry["type"] == "MultiPolygon":
            polygons.extend(geometry["coordinates"])
        else:
            raise ValueError("Unsupported Sri Lanka boundary geometry")
    if not polygons:
        raise ValueError("Sri Lanka boundary geometry is empty")
    return tuple(polygons)


def is_supported_coordinate(
    latitude: object, longitude: object, *, uncertainty_metres: float = COASTAL_UNCERTAINTY_METERS,
) -> bool:
    """Require an interior point, outside holes and the coastline uncertainty band.

    Uses the pinned full-resolution ADM0 polygon (including islands). No reverse
    geocoder, nearest-city approximation, network request or rectangular fallback.
    Missing/corrupt boundary data cannot confer verification.
    """
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in (latitude, longitude)):
        return False
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        return False
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        return False
    if not isinstance(uncertainty_metres, (int, float)) or not math.isfinite(uncertainty_metres) or uncertainty_metres < 0:
        return False
    try:
        polygons = _polygons()
    except (OSError, ValueError, KeyError, TypeError):
        return False
    for polygon in polygons:
        if not _inside_ring(latitude, longitude, polygon[0]):
            continue
        if any(_inside_ring(latitude, longitude, hole) for hole in polygon[1:]):
            continue
        if any(_near_ring(latitude, longitude, ring, max(COASTAL_UNCERTAINTY_METERS, uncertainty_metres)) for ring in polygon):
            return False
        return True
    return False


def _inside_ring(lat: float, lon: float, ring: list) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _near_ring(lat: float, lon: float, ring: list, margin: float) -> bool:
    # Local equirectangular projection is sufficient for a conservative 100 m
    # exclusion around these small coastline segments, not for route distances.
    xscale = 111_000 * math.cos(math.radians(lat))
    yscale = 111_000
    limit = margin ** 2
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        ax, ay = (x1 - lon) * xscale, (y1 - lat) * yscale
        bx, by = (x2 - lon) * xscale, (y2 - lat) * yscale
        dx, dy = bx - ax, by - ay
        length = dx * dx + dy * dy
        t = max(0.0, min(1.0, -(ax * dx + ay * dy) / length)) if length else 0.0
        if (ax + t * dx) ** 2 + (ay + t * dy) ** 2 <= limit:
            return True
    return False
