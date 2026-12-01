from __future__ import annotations

import re
from datetime import time
import math

NUMBER_WORDS: dict[str, float] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "half": 0.5,
    "an": 1,
    "a": 1,
}

NUMBER_PATTERN = r"(?:\d+(?:\.\d+)?|" + "|".join(NUMBER_WORDS) + r")"
QUANTITY_PATTERN = rf"{NUMBER_PATTERN}(?:\s+(?:one|two|three|four|five|six|seven|eight|nine))?(?:\s+and\s+(?:a\s+)?half)?"
UNITS = r"(?:hours?|hrs?|minutes?|mins?|seconds?|secs?|days?|nights?)"


def is_ambiguous_duration(value: str) -> bool:
    return bool(re.search(
        rf"\b(?:about|around|roughly|approximately|maybe|at least|at most|more than|less than)\s+{QUANTITY_PATTERN}\s*{UNITS}\b"
        rf"|\b(?:a few|few|several)\s+{UNITS}\b"
        rf"|\b(?:between\s+)?{QUANTITY_PATTERN}\s*(?:or|to|and|[-–])\s*{QUANTITY_PATTERN}\s*{UNITS}\b"
        rf"|\b{QUANTITY_PATTERN}\s*{UNITS}\s+or\s+{QUANTITY_PATTERN}\s*{UNITS}\b",
        value, re.I,
    ))


def parse_duration_minutes(
    value: str | None,
) -> int | None:
    seconds = parse_duration_seconds(value)
    return seconds // 60 if seconds is not None and seconds % 60 == 0 else None


def parse_duration_seconds(value: str | None) -> int | None:
    if value is None:
        return None

    normalized = value.strip().casefold()

    if not normalized:
        return None
    if is_ambiguous_duration(normalized) or re.search(r"(?<!\w)-\s*\d", normalized):
        return None
    normalized = re.sub(r"(?<!\w)\.(\d)", r"0.\1", normalized)
    normalized = re.sub(rf"\b({NUMBER_PATTERN})\s+hours?\s+and\s+(?:a\s+)?half\b", r"\1 and a half hours", normalized)
    normalized = re.sub(r"(?<=\d)(?=[hms])|(?<=[hms])(?=\d)", " ", normalized)
    if any(len(re.findall(rf"\b(?:{unit})\b", normalized)) > 1 for unit in (r"hours?|hrs?|h",r"minutes?|mins?|m",r"seconds?|secs?|s")):
        return None

    hours = _extract_quantity(
        normalized,
        unit_pattern=r"hours?|hrs?|h",
    )

    minutes = _extract_quantity(
        normalized,
        unit_pattern=r"minutes?|mins?|m",
    )

    seconds = _extract_quantity(normalized, unit_pattern=r"seconds?|secs?|s")
    if hours is None and minutes is None and seconds is None:
        return None

    total = (hours or 0) * 3600 + (minutes or 0) * 60 + (seconds or 0)
    if not math.isfinite(total) or total <= 0 or int(total) != total:
        return None
    return int(total)


def calculate_time_window_minutes(
    *,
    start_time: time | None,
    end_time: time | None,
) -> int | None:
    if start_time is None or end_time is None:
        return None

    start_minutes = start_time.hour * 60 + start_time.minute

    end_minutes = end_time.hour * 60 + end_time.minute

    duration = end_minutes - start_minutes

    if duration <= 0:
        raise ValueError("dailyEndTime must be after dailyStartTime.")

    return duration


def _extract_quantity(
    value: str,
    *,
    unit_pattern: str,
) -> float | None:
    matches = list(re.finditer(rf"\b({QUANTITY_PATTERN})(?:\s+(?:a|an))?\s*(?:{unit_pattern})\b", value))

    if len(matches) != 1:
        return None

    raw_quantity = matches[0].group(1)
    extra_half = 0.0
    if " and " in raw_quantity:
        raw_quantity = raw_quantity.split(" and ")[0]
        extra_half = 0.5

    if raw_quantity in NUMBER_WORDS:
        return NUMBER_WORDS[raw_quantity] + extra_half
    words = raw_quantity.split()
    if len(words) == 2 and all(word in NUMBER_WORDS for word in words):
        return sum(NUMBER_WORDS[word] for word in words) + extra_half

    try:
        return float(raw_quantity) + extra_half
    except ValueError:
        return None
