"""Checks that a location is inside Sri Lanka without using the network."""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

COASTAL_ALLOWANCE_METERS = 2500.0


# Loads the coastline once.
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


# Tells whether a point is in Sri Lanka. The mapped coastline cuts through beaches and leaves out
# islets such as Pigeon Island, which is 2.1 km out, so points up to 2.5 km past it are accepted.
# The nearest foreign land, Dhanushkodi in India, is more than 27 km away. The whole circle of
# uncertainty must fit inside, and missing boundary data never counts as a match.
def is_supported_coordinate(
    latitude: object, longitude: object, *, uncertainty_metres: float = 0,
) -> bool:
    """The whole uncertainty circle, such as GPS accuracy, must fit inside the area.
    Missing boundary data never counts as a match.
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
        _polygons()
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return _fits_inside(latitude, longitude, COASTAL_ALLOWANCE_METERS - uncertainty_metres)


# Tells whether a point fits inside the coastline with the given allowance. The result is
# kept, because one message checks the same few places again and again and each check walks
# the whole coastline.
@lru_cache(maxsize=4096)
def _fits_inside(latitude: float, longitude: float, allowance: float) -> bool:
    polygons = _polygons()
    for polygon in polygons:
        if _inside_ring(latitude, longitude, polygon[0]) and not any(
            _inside_ring(latitude, longitude, hole) for hole in polygon[1:]
        ):
            return allowance >= 0 or not any(_near_ring(latitude, longitude, ring, -allowance) for ring in polygon)
    return allowance > 0 and any(
        _near_ring(latitude, longitude, ring, allowance) for polygon in polygons for ring in polygon
    )


# Tells whether a point is close to the sea.
def is_near_coast(latitude: float, longitude: float, metres: float) -> bool:
    return any(_near_ring(latitude, longitude, ring, metres) for polygon in _polygons() for ring in polygon)


# Tells whether a point is inside a closed line by counting the borders to its right.
def _inside_ring(lat: float, lon: float, ring: list) -> bool:
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


# Tells whether a point is close to a line. The map is treated as flat, which is exact enough for a
# few kilometres of coast but not for routes.
def _near_ring(lat: float, lon: float, ring: list, margin: float) -> bool:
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
