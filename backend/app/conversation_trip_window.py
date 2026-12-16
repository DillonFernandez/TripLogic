"""Overall trip-window arithmetic and the inclusive Sri Lankan planning period.

This validates active requests, not historical deserialization. Clock-dependent
rules must not make a saved chat unreadable after midnight or after its trip.
"""
from __future__ import annotations

import re
import math
from datetime import date, datetime, time, timedelta
from typing import Any, Mapping

from app.conversation_time_parser import NUMBER_WORDS, QUANTITY_PATTERN, parse_duration_seconds, is_ambiguous_duration
from app.recommendation_models import MAXIMUM_RECOMMENDATION_DAYS, SRI_LANKA_TIMEZONE

TIMING_FIELDS = {"trip_start_date", "trip_end_date", "daily_start_time", "daily_end_time", "available_time_description"}
DATE_REFERENCE = re.compile(
    r"\b(?:today|tomorrow|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}|\bin \w+ days?\b",
    re.I,
)
CLOCK_REFERENCE = re.compile(r"\b(?:\d{1,2}:\d{2}(?::\d{2})?|\d{1,2}\s*[ap]\.?m\.?|noon|midnight)\b", re.I)


def sri_lanka_now() -> datetime:
    return datetime.now(SRI_LANKA_TIMEZONE)


def window_problem(data: Mapping[str, Any], *, now: datetime | None = None) -> str | None:
    """Assess every supplied boundary, including optional hotel-only periods."""
    current = (now or sri_lanka_now()).astimezone(SRI_LANKA_TIMEZONE)
    first, last = current.date(), current.date() + timedelta(days=MAXIMUM_RECOMMENDATION_DAYS - 1)
    start, end = data.get("trip_start_date"), data.get("trip_end_date")
    for label, value in (("start", start), ("end", end)):
        if value is not None and not first <= value <= last:
            return (f"The trip {label} date must be from {first.strftime('%d %B %Y')} "
                    f"through {last.strftime('%d %B %Y')}, inclusive. Which {label} date should I use?")
    if start is not None and end is not None and end < start:
        return "The end date is before the start date. Which dates should I use?"
    start_time = _clock(data.get("daily_start_time"))
    end_time = _clock(data.get("daily_end_time"))
    if start == first:
        if start_time is None:
            return "What future start time should I use for today's trip in Sri Lankan time?"
        if datetime.combine(start, start_time, tzinfo=SRI_LANKA_TIMEZONE) <= current:
            return "Today's trip must start in the future in Sri Lankan time. What later start time should I use?"
    if start_time is not None and end_time is not None and end_time <= start_time:
        if start is None or end is None or end <= start:
            return "The finish time is not after the start time. Does the trip finish on a later date, or should a time change?"
    return None


def resolve_timing_details(
    data: dict[str, Any], *, previous: Mapping[str, Any], message: str, changed_fields: set[str],
    cleared_fields: set[str] | None = None,
) -> list[str]:
    """Fill only a missing boundary supported by explicit duration and anchors.

    Existing supplied boundaries win. Conflicts require clarification rather
    than moving a valid end/start to satisfy a newly extracted assumption.
    """
    issues: list[str] = []
    text = message.casefold()
    changed = TIMING_FIELDS & changed_fields
    may_derive = bool(changed) and not cleared_fields
    if not changed and not data.get("available_time_description"):
        return issues
    date_fields = {field for field in {"trip_start_date", "trip_end_date"} & changed if data.get(field) is not None}
    if date_fields and not DATE_REFERENCE.search(text):
        if any(data[field] != previous.get(field) for field in date_fields):
            issues.append("Which calendar date should I change? Please give the new date.")
        for field in date_fields:
            data[field] = previous.get(field)
    numeric_date = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/\d{2,4})?\b", text)
    if date_fields and numeric_date and int(numeric_date[1]) <= 12 and int(numeric_date[2]) <= 12 and numeric_date[1] != numeric_date[2]:
        for field in date_fields:
            data[field] = previous.get(field)
        issues.append("Which calendar date do you mean? Please write the month name to avoid day/month ambiguity.")
    if re.search(r"\b(?:start|starting|begin|begins) date\b", text) and not re.search(r"\b(?:end|ending|finish|until|through)\b", text):
        data["trip_end_date"] = previous.get("trip_end_date")
    if re.search(r"\b(?:end|ending|finish) date\b", text) and not re.search(r"\b(?:start|starting|begin)\b", text):
        data["trip_start_date"] = previous.get("trip_start_date")
    single_day = bool(re.search(r"\b(?:single[ -]day|one[ -]day|day trip)\b", text))
    explicit_end = bool(re.search(r"\b(?:end(?:ing|s)?|finish(?:es|ing)?|until|through)\b|\b\d{1,2}\s+to\s+\d{1,2}\b", text))
    if len(date_fields) == 2 and not single_day and not explicit_end and len(DATE_REFERENCE.findall(text)) < 2:
        data["trip_end_date"] = previous.get("trip_end_date")
    # A duration is not a clock anchor. In particular, an AM/PM-free "at 8"
    # must not become 08:00 or 20:00 merely because the model chose one.
    if not CLOCK_REFERENCE.search(text):
        for field in {"daily_start_time", "daily_end_time"} & changed:
            if data.get(field) is not None:
                data[field] = previous.get(field)
    if re.search(r"\bstart(?:ing)? time\b", text) and not re.search(r"\b(?:end|finish|until|duration|hours?|minutes?)\b", text):
        data["daily_end_time"] = previous.get("daily_end_time")
    if re.search(r"\b(?:end|finish)(?:ing)? time\b", text) and not re.search(r"\b(?:start|duration|hours?|minutes?)\b", text):
        data["daily_start_time"] = previous.get("daily_start_time")

    if may_derive and data.get("trip_start_date") is not None and data.get("trip_end_date") is None:
        if single_day:
            data["trip_end_date"] = data["trip_start_date"]
        elif len(CLOCK_REFERENCE.findall(text)) >= 2 and re.search(r"\b(?:from|to|until|finish|end)\b", text) and "daily" not in text:
            start, end = _clock(data.get("daily_start_time")), _clock(data.get("daily_end_time"))
            if start is not None and end is not None and end > start:
                data["trip_end_date"] = data["trip_start_date"]

    description = data.get("available_time_description")
    if "available_time_description" in changed and description and not re.search(r"\b(?:hours?|hrs?|minutes?|mins?|seconds?|secs?|days?|nights?)\b|\d\s*[hms]\b", text):
        data["available_time_description"] = previous.get("available_time_description")
        description = data.get("available_time_description")
    if not description:
        return issues
    if "available_time_description" in changed:
        day_count = _day_count(description)
        daily_wording = bool(re.search(r"\bdaily\b|\b(?:per|a|each) day\b", text))
        if day_count is not None and not day_count[1] and ("calendar" in text or daily_wording) and "calendar" not in description.casefold():
            description = re.sub(r"\bdays?\b", lambda match: "calendar " + match[0], description, flags=re.I)
        elif parse_duration_seconds(description) is not None and daily_wording and "daily" not in description.casefold():
            description += " daily"
        data["available_time_description"] = description
    # Inspect the supplied wording too: a model must not turn "2 or 3 hours"
    # into the exact description "2 hours".
    duration_text = text if "available_time_description" in changed and re.search(r"\b(?:hours?|minutes?|seconds?|days?|nights?)\b", text) else description
    if is_ambiguous_duration(duration_text):
        if "available_time_description" in changed:
            data["available_time_description"] = message[:500]
            for field in {"daily_start_time", "daily_end_time"} & changed:
                if not CLOCK_REFERENCE.search(text):
                    data[field] = previous.get(field)
        return [*issues, "How long is the trip available for exactly? The stated duration is ambiguous."]

    days = _day_count(description)
    if days is not None:
        count, nights = days
        if count + int(nights) > MAXIMUM_RECOMMENDATION_DAYS:
            return [*issues, f"The duration exceeds the supported {MAXIMUM_RECOMMENDATION_DAYS}-day trip period. Which shorter period should I use?"]
        if not nights and "calendar" not in description.casefold() and "calendar" not in text and "daily" not in text:
            return [*issues, "Does that duration mean calendar days or full 24-hour days? Please clarify the intended trip period."]
        if may_derive and data.get("trip_start_date") is not None and data.get("trip_end_date") is None:
            data["trip_end_date"] = data["trip_start_date"] + timedelta(days=count if nights else count - 1)
        elif may_derive and data.get("trip_end_date") is not None and data.get("trip_start_date") is None:
            data["trip_start_date"] = data["trip_end_date"] - timedelta(days=count if nights else count - 1)
        elif data.get("trip_start_date") is not None and data.get("trip_end_date") is not None:
            actual = (data["trip_end_date"] - data["trip_start_date"]).days
            if actual != (count if nights else count - 1):
                issues.append("The supplied duration conflicts with the start/end dates. Which dates or duration should I keep?")
        return issues
    seconds = parse_duration_seconds(description)
    start, end = _clock(data.get("daily_start_time")), _clock(data.get("daily_end_time"))
    if seconds is None:
        if start is not None and end is not None and not re.search(r"\b(?:hours?|minutes?|seconds?|days?|nights?)\b", description, re.I):
            return issues
        return [*issues, "How much time is available exactly? Please give a clear duration or a start and finish time."]
    if seconds > MAXIMUM_RECOMMENDATION_DAYS * 86400:
        return [*issues, f"The duration exceeds the supported {MAXIMUM_RECOMMENDATION_DAYS}-day trip period. Which shorter period should I use?"]
    if may_derive and start is not None and end is None:
        total = _seconds(start) + seconds
        if total >= 86400 and data.get("trip_start_date") is None:
            return [*issues, "What date does this time window start? I need it to determine the overnight finish."]
        data["daily_end_time"] = _time_text(total % 86400)
        if data.get("trip_start_date") is not None and data.get("trip_end_date") is None and "daily" not in description.casefold() and "daily" not in text:
            data["trip_end_date"] = data["trip_start_date"] + timedelta(days=total // 86400)
    elif may_derive and end is not None and start is None:
        total = _seconds(end) - seconds
        if total < 0 and data.get("trip_end_date") is None:
            return [*issues, "What date does this time window finish? I need it to determine the overnight start."]
        data["daily_start_time"] = _time_text(total % 86400)
        if data.get("trip_end_date") is not None and data.get("trip_start_date") is None:
            data["trip_start_date"] = data["trip_end_date"] + timedelta(days=total // 86400)
    elif start is not None and end is not None:
        actual = (_seconds(end) - _seconds(start)) % 86400 or 86400
        if actual != seconds:
            issues.append("The duration conflicts with the supplied start and finish times. Which time or duration should I change?")
        elif may_derive and data.get("trip_start_date") is not None and data.get("trip_end_date") is None and "daily" not in description.casefold() and "daily" not in text:
            data["trip_end_date"] = data["trip_start_date"] + timedelta(days=(_seconds(start) + seconds) // 86400)
        if data.get("trip_start_date") is not None and data.get("trip_end_date") is not None and "daily" not in description.casefold() and "per day" not in description.casefold():
            total = (data["trip_end_date"] - data["trip_start_date"]).days * 86400 + _seconds(end) - _seconds(start)
            if total != seconds and not issues:
                issues.append("The duration conflicts with the supplied dates. Is it the total trip duration or a daily time allowance?")
    return issues


def timing_question(data: Mapping[str, Any], missing: list[str]) -> str | None:
    """Prioritize only genuinely missing temporal anchors when timing was supplied."""
    if not any(data.get(field) is not None for field in TIMING_FIELDS):
        return None
    questions = {
        "tripStartDate": "What date will this trip or time window start?",
        "tripEndDate": "What date will this trip or time window finish?",
        "dailyStartTime": "What time should this trip or time window start? Please include AM/PM or use 24-hour time.",
        "dailyEndTime": "What time must this trip or time window finish?",
    }
    if (parse_duration_seconds(data.get("available_time_description")) is not None
            and data.get("trip_start_date") is not None
            and data.get("daily_start_time") is None and data.get("daily_end_time") is None):
        return questions["dailyStartTime"]
    return next((questions[field] for field in missing if field in questions), None)


def _clock(value: str | None) -> time | None:
    return time.fromisoformat(value) if value is not None else None


def _seconds(value: time) -> int:
    return value.hour * 3600 + value.minute * 60 + value.second


def _time_text(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def _day_count(value: str) -> tuple[int, bool] | None:
    match = re.fullmatch(rf"\s*({QUANTITY_PATTERN})\s*(?:calendar\s+)?(days?|nights?)\s*", value.casefold())
    if match is None:
        return None
    raw = match[1]
    number = NUMBER_WORDS.get(raw)
    if number is None:
        try:
            number = float(raw)
        except ValueError:
            return None
    return (int(number), match[2].startswith("night")) if math.isfinite(number) and number > 0 and int(number) == number else None
