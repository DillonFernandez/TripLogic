"""Checks numbers and coordinates received from requests and providers."""

from typing import Any

from fastapi import HTTPException, status


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_coordinates(latitude: float, longitude: float) -> None:
    checks = (("Latitude", latitude, 90), ("Longitude", longitude, 180))
    problem = next((f"{label} must be a number." for label, value, _ in checks if not is_number(value)), None)
    problem = problem or next((f"{label} must be between -{limit} and {limit}."
                               for label, value, limit in checks if not -limit <= value <= limit), None)
    if problem is not None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=problem)
