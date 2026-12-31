"""Checks trip dates and times against the supported planning period."""

from __future__ import annotations

import re
import math
from datetime import datetime, time, timedelta
from typing import Any, Mapping

from app.conversation_time_parser import NUMBER_WORDS, QUANTITY_PATTERN, parse_duration_seconds, is_ambiguous_duration
from app.recommendation_models import MAXIMUM_RECOMMENDATION_DAYS, SRI_LANKA_TIMEZONE

_DAY_TOTAL = re.compile(rf"\b{QUANTITY_PATTERN}\s*(?:-\s*)?(?:calendar\s+)?(?:days?|nights?)\b", re.I)
_OPEN_ENDED = re.compile(
    r"\b(?:start\w*|begin\w*|depart\w*|leav\w*|arriv\w*|land\w*|trip|holiday|vacation|week|days|(?<!day )(?<!tomorrow )(?<!tmrw )(?<!fri )(?<!sat )(?<!sun )nights?|until|till)\b|"
    r"\b(?:from|to)\s+(?:the\s+)?(?:\d|today|tonight|tom|tmr|tmw|mon|tue|wed|thu|fri|sat|sun|next|this|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|new year|christmas)", re.I,
)
TIMING_FIELDS = {"trip_start_date", "trip_end_date", "daily_start_time", "daily_end_time", "available_time_description"}
# Today, tomorrow, the day after and the weekdays in Sinhala and Tamil, in English letters and in their
# own scripts.
_LOCAL_DAYS = (
    r"\b(?:(?:ada|heta|anidda|sanduda|angaharu?wada|badada|brahas?pathinda|sikurada|senasurada|irida)(?:ta)?|"
    r"in(?:dru|naikk?u|nikk?u)|na+lai(?:k+[ui])?|na+lann?ikk?u|"
    r"(?:thingal|sevvai|budhan|puthan|viya+[lz]h?an|velli|sani|nya+yiru)(?:\s*k?ki(?:zh|l)amai)?)\b|"
    r"(?<![\u0d80-\u0dff])(?:අද|හෙට|අනිද්දා|සඳුදා|අඟහරුවාදා|බදාදා|බ්\u200d?රහස්පතින්දා|සිකුරාදා|සෙනසුරාදා|ඉරිදා)ට?(?![\u0d80-\u0dff])|"
    r"(?<![\u0b80-\u0bff])(?:இன்று|இன்னைக்கு|நாளை|திங்கள்|திங்கட்|செவ்வாய்|புதன்|வியாழன்|வியாழக்|வெள்ளி|சனி|ஞாயிறு|ஞாயிற்றுக்)"
)
DATE_REFERENCE = re.compile(
    r"\b(?:today|tonight|tonite|2nite|2night|tomorrow|tomoz|tomo|tmrw?|tmro|tmw|that (?:same )?day|same day|(?:driest|sunniest|best) day|2moro|2mrw|yesterday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"mon|tues?|wed|thu(?:rs?)?|fri|sat|sun|weekend|christmas|xmas|boxing day|new year(?:'?s)?|nye|poya|"
    r"day after|next (?:day|week)|this week|\d{1,2}(?:st|nd|rd|th)|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}|\bin \w+ days?\b|" + _LOCAL_DAYS,
    re.I,
)
CLOCK_REFERENCE = re.compile(
    r"\b(?:\d{1,2}:\d{2}(?::\d{2})?|\d{1,2}(?:[.:]\d{2})?\s*(?:ish\s*)?[ap]\.?m\.?|noon|midnight|midday|sunrise|sunset|"
    r"\d{1,2}(?:[.:]\d{2})?\s*(?:ish\s*)?(?:o'?clock\s*)?(?:in the (?:morning|afternoon|evening)|at night)|"
    r"(?:early |late )?(?:morning|afternoon|evening)|half past \w+|quarter (?:past|to) \w+)\b", re.I,
)

_VAGUE_PERIOD = re.compile(r"\b(?:(?:next|this) week|sometime soon|some ?day soon|one of these days)\b", re.I)
_WHOLE_PERIOD = re.compile(r"\b(?:all|whole|entire|full|every day)(?: of| during)?(?: the)?(?: next| this)? week\b", re.I)
_ANY_DAY = re.compile(r"\b(?:any|whichever|whatever) (?:day|date)\b|\bwhenever\b|\bflexible\b", re.I)


# Returns the current time in Sri Lanka, whatever the time zone of the server.
def sri_lanka_now() -> datetime:
    return datetime.now(SRI_LANKA_TIMEZONE)


# Asks for the day when a message only names a loose period, such as "next week". A named day, the
# whole week or "any day" needs no question. "May" counts as a month only next to a number.
def vague_date_question(message: str) -> str | None:
    period = _VAGUE_PERIOD.search(message)
    if period is None or _WHOLE_PERIOD.search(message) or _ANY_DAY.search(message):
        return None
    others = re.sub(r"(?<!\d )(?<!\dth )(?<!of )\bmay\b(?! \d)", " ", _VAGUE_PERIOD.sub(" ", message), flags=re.I)
    if DATE_REFERENCE.search(others):
        return None
    named = period[0].casefold()
    return f"Which day {named} should your trip start?" if named.endswith("week") else "Which day should your trip start?"


# Finds a problem with the dates or times, such as a start in the past or beyond the forecast
# period, and words it as a question.
def window_problem(data: Mapping[str, Any]) -> str | None:
    current = sri_lanka_now().astimezone(SRI_LANKA_TIMEZONE)
    first, last = current.date(), current.date() + timedelta(days=MAXIMUM_RECOMMENDATION_DAYS)
    start, end = data.get("trip_start_date"), data.get("trip_end_date")
    for label, value in (("start", start), ("end", end)):
        if value is not None and not first <= value <= last:
            return (f"I can only plan trips up to {MAXIMUM_RECOMMENDATION_DAYS} days ahead. The trip {label} date must be from {first.strftime('%d %B %Y')} "
                    f"through {last.strftime('%d %B %Y')}, inclusive. Which {label} date should I use?")
    if start is not None and end is not None and end < start:
        return "The end date is before the start date. Which dates should I use?"
    if start is not None and end is not None and (end - start).days >= MAXIMUM_RECOMMENDATION_DAYS:
        return f"I can only plan trips of up to {MAXIMUM_RECOMMENDATION_DAYS} days. Which shorter dates should I use?"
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


# Fills in dates and times that follow clearly from the traveller's words. Supplied values always
# win, and conflicts become a question instead of being moved to fit. "Temples tomorrow" is one day
# out, while "starting tomorrow" stays open-ended. "At 8" does not become 08:00 or 20:00 just
# because the AI chose one, and "2 or 3 hours" does not become two hours.
def resolve_timing_details(
    data: dict[str, Any], *, previous: Mapping[str, Any], message: str, changed_fields: set[str],
    cleared_fields: set[str] | None = None, finding_places: bool = False, asks_weather: bool = False,
) -> list[str]:
    """Supplied dates and times always win. Conflicts are raised as a question
    instead of being moved to fit.
    """
    issues: list[str] = []
    text = message.casefold()
    changed = TIMING_FIELDS & changed_fields
    if not asks_weather and (day_question := vague_date_question(text)) is not None:
        for field in ("trip_start_date", "trip_end_date"):
            data[field] = previous.get(field)
        changed -= {"trip_start_date", "trip_end_date"}
        issues.append(day_question)
    may_derive = bool(changed) and not cleared_fields
    if (re.search(r"\b(?:finish|trip to end|trip finish|trip end)\b[^?]*\?\)$", text) and data.get("trip_start_date") is not None
            and data.get("trip_end_date") is None):
        data["trip_end_date"] = data["trip_start_date"]
        return issues
    if not changed and not data.get("available_time_description"):
        if (finding_places and data.get("trip_start_date") is not None and data.get("trip_end_date") is None
                and not data.get("requires_complete_itinerary") and data.get("daily_start_time") is None and not _OPEN_ENDED.search(text)):
            data["trip_end_date"] = data["trip_start_date"]
        return issues
    stated_days = _DAY_TOTAL.search(text)
    if (stated_days and "available_time_description" in changed and "trip_end_date" not in _named_boundaries(text)
            and (count := _day_count(stated_days[0].replace("-", " "))) is not None
            and data.get("trip_start_date") is not None and not DATE_REFERENCE.search(text)
            and previous.get("trip_start_date") is not None and previous.get("trip_end_date") is not None):
        data["trip_end_date"] = data["trip_start_date"] + timedelta(days=count[0] if count[1] else count[0] - 1)
        return issues
    parts = [_day_count(f"{amount} days") for amount in re.findall(rf"\b({QUANTITY_PATTERN})\s*(?:days?|nights?)?\s+in\s+[a-z]", text)]
    if len(parts) > 1 and all(parts) and data.get("trip_start_date") is not None and "trip_start_date" in changed:
        total = sum(part[0] for part in parts)
        if total <= MAXIMUM_RECOMMENDATION_DAYS:
            data["trip_end_date"] = data["trip_start_date"] + timedelta(days=total - 1)
            data["available_time_description"] = f"{total} days"
            return issues
    date_fields = {field for field in {"trip_start_date", "trip_end_date"} & changed if data.get(field) is not None}
    named_days = {int(value) for value in re.findall(r"(?<![\d:.])\d{1,2}(?![\d:.])(?!\s*(?:[ap]\.?m\b|hours?|hrs?|min|days?|nights?|people))", text)}
    answers_open_date = all(data[field].day in named_days for field in date_fields if data[field] != previous.get(field))
    if date_fields and not DATE_REFERENCE.search(text) and not answers_open_date and not _ANY_DAY.search(text):
        if any(data[field] != previous.get(field) for field in date_fields) and (
            re.search(r"\d|\b(?:dates?|days?|weeks?|later|earlier|sooner|move|change|push|postpone|delay|bring|shift|resched\w*)\b", text)
        ):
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
    single_day = bool(re.search(r"\b(?:single[ -]day|one[ -]day|day trip|that (?:same )?day|(?:driest|sunniest|best) day)\b", text))
    explicit_end = bool(re.search(r"\b(?:end(?:ing|s)?|finish(?:es|ing)?|until|through)\b|\b\d{1,2}\s+to\s+\d{1,2}\b", text))
    spans_days = "weekend" in text or bool(re.search(r"\b\d{1,2}(?:st|nd|rd|th)?\s*(?:-|–|&|and|n|to|till?)\s*\d{1,2}", text))
    old_start, old_end = previous.get("trip_start_date"), previous.get("trip_end_date")
    moves_trip = (len(date_fields) == 2 and old_start is not None and old_end is not None
                  and data["trip_end_date"] - data["trip_start_date"] == old_end - old_start)
    one_named_day = data["trip_start_date"] == data["trip_end_date"] and not _OPEN_ENDED.search(text) if len(date_fields) == 2 else False
    if len(date_fields) == 2 and not one_named_day and not moves_trip and not single_day and not explicit_end and not spans_days and not _DAY_TOTAL.search(text) and len(DATE_REFERENCE.findall(text)) < 2:
        data["trip_end_date"] = previous.get("trip_end_date")
    if not CLOCK_REFERENCE.search(text):
        for field in {"daily_start_time", "daily_end_time"} & changed:
            if data.get(field) is not None and not _bare_hour_is_clear(field, data, previous, text):
                data[field] = previous.get(field)
    if re.search(r"\bstart(?:ing)? time\b", text) and not re.search(r"\b(?:end|finish|until|duration|hours?|minutes?)\b", text):
        data["daily_end_time"] = previous.get("daily_end_time")
    if re.search(r"\b(?:end|finish)(?:ing)? time\b", text) and not re.search(r"\b(?:start|duration|hours?|minutes?)\b", text):
        data["daily_start_time"] = previous.get("daily_start_time")

    if may_derive and data.get("trip_start_date") is not None and data.get("trip_end_date") is None:
        named_day = (
            "trip_start_date" in changed and len(DATE_REFERENCE.findall(text)) == 1 and finding_places
            and parse_duration_seconds(data.get("available_time_description") or "") is None
            and _day_count(data.get("available_time_description") or "") is None
            and not _OPEN_ENDED.search(text)
        )
        if single_day or named_day:
            data["trip_end_date"] = data["trip_start_date"]
        elif len(CLOCK_REFERENCE.findall(text)) >= 2 and re.search(r"\b(?:from|to|until|till?|finish|end|lands?|arriv\w+)\b", text) and "daily" not in text:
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
    duration_text = text if "available_time_description" in changed and re.search(r"\b(?:hours?|minutes?|seconds?|days?|nights?)\b", text) else description
    if is_ambiguous_duration(duration_text):
        if "available_time_description" in changed:
            data["available_time_description"] = message[:500]
            for field in {"daily_start_time", "daily_end_time"} & changed:
                if not CLOCK_REFERENCE.search(text):
                    data[field] = previous.get(field)
        return [*issues, "How long is the trip available for exactly? The stated duration is ambiguous."]

    days = _day_count(description)
    if days is None and parse_duration_seconds(description) is None and len(stated := _DAY_TOTAL.findall(description)) == 1:
        description = re.sub(r"\s*-\s*", " ", stated[0])
        description = re.sub(r"\b(day|night)$", r"\1s", description, flags=re.I) if not re.match(r"(?:1|one)\b", description, re.I) else description
        if (days := _day_count(description)) is not None:
            data["available_time_description"] = description
    if days is not None:
        count, nights = days
        if count + int(nights) > MAXIMUM_RECOMMENDATION_DAYS:
            return [*issues, f"I can only plan trips of up to {MAXIMUM_RECOMMENDATION_DAYS} days. How many days should I plan instead?"]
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
        if data.get("trip_start_date") is not None and not re.search(r"\b(?:hours?|minutes?|seconds?)\b", description, re.I):
            data["available_time_description"] = None
            if data.get("trip_end_date") is None and finding_places:
                data["trip_end_date"] = data["trip_start_date"]
            return issues
        return [*issues, "How much time is available exactly? Please give a clear duration or a start and finish time."]
    if seconds > MAXIMUM_RECOMMENDATION_DAYS * 86400:
        return [*issues, f"I can only plan trips of up to {MAXIMUM_RECOMMENDATION_DAYS} days. How many days should I plan instead?"]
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


# Tells whether the message names the end of the trip, as in "until Sunday".
def _named_boundaries(text: str) -> set[str]:
    return {"trip_end_date"} if re.search(r"\b(?:until|till|through|ending|end on|to the)\b", text) else set()


# Tells whether an hour without AM or PM can only mean one time, judged by the other end of the day.
def _bare_hour_is_clear(field: str, data: Mapping[str, Any], previous: Mapping[str, Any], text: str) -> bool:
    value = _clock(data[field])
    start, end = _clock(data.get("daily_start_time")), _clock(data.get("daily_end_time"))
    for first, last in re.findall(r"(?<![\d:./])(\d{1,2})\s*(?:-|–|to|till?|until)\s*(\d{1,2})(?![\d:./])", text):
        if start is not None and end is not None and (start.hour - int(first)) % 12 == 0 and (end.hour - int(last)) % 12 == 0:
            return True
    if not any((value.hour - int(hour)) % 12 == 0 for hour in re.findall(r"\bat (\d{1,2})(?![\d:./])", text)):
        return False
    other = value.replace(hour=(value.hour + 12) % 24)
    if field == "daily_start_time" and (limit := _clock(previous.get("daily_end_time"))) is not None:
        return value < limit <= other
    if field == "daily_end_time" and (limit := _clock(previous.get("daily_start_time"))) is not None:
        return other <= limit < value
    return False


# Asks for the next missing date or time once the traveller has started to give them.
def timing_question(data: Mapping[str, Any], missing: list[str]) -> str | None:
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


# Turns a saved time into a time value.
def _clock(value: str | None) -> time | None:
    return time.fromisoformat(value) if value is not None else None


# Returns a time as seconds since midnight.
def _seconds(value: time) -> int:
    return value.hour * 3600 + value.minute * 60 + value.second


# Writes seconds since midnight as a clock time.
def _time_text(seconds: int) -> str:
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


# Finds the first night of a stay such as "two nights from tomorrow".
def booked_nights_start(stay: str | None):
    """The first night of a stay such as "two nights from tomorrow"."""
    match = re.search(r"\b(?:from|starting|beginning)\s+(today|tonight|tomorrow|(?:the )?day after tomorrow)\b", stay or "", re.I)
    if match is None:
        return None
    word = match[1].casefold()
    return sri_lanka_now().date() + timedelta(days=2 if "after" in word else 1 if word == "tomorrow" else 0)


# Finds the checkout date of a hotel that is booked for a number of nights.
def booked_nights_end(start, stay: str | None):
    """The checkout date of a hotel booked for a stated number of nights."""
    stated = [match[0] for match in _DAY_TOTAL.finditer(stay or "") if "night" in match[0].casefold()]
    count = _day_count(stated[0].replace("-", " ")) if len(stated) == 1 else None
    return start + timedelta(days=count[0]) if start is not None and count else None


# Reads a number of days or nights and tells which of them was meant.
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
