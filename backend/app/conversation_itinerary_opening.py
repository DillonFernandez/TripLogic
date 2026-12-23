"""Find scheduled visit slots using the existing Open Places hours contract."""

from datetime import date, datetime, time, timedelta

from pydantic import ValidationError

from app.recommendation_models import RecommendationOpeningHours


def opening_windows(hours: object, day: date) -> list[tuple[datetime, datetime]] | None:
    """Return Sri Lankan local windows, or None when regular hours are unknown."""
    try:
        regular = RecommendationOpeningHours.model_validate(hours).regular
    except ValidationError:
        return None
    if not regular:
        return None
    day_start = datetime.combine(day, time.min)
    day_end = day_start + timedelta(days=1)
    windows = []
    for service_day in (day - timedelta(days=1), day):
        for interval in regular:
            if interval.day != service_day.isoweekday():
                continue
            midnight = datetime.combine(service_day, time.min)
            opens = midnight + _clock_offset(interval.opening_time)
            closes = midnight + _clock_offset(interval.closing_time)
            if interval.overnight:
                closes += timedelta(days=1)
            if opens < closes and day_start < closes and opens < day_end:
                windows.append((max(opens, day_start), min(closes, day_end)))
    merged: list[tuple[datetime, datetime]] = []
    for opens, closes in sorted(windows):
        if merged and opens <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(closes, merged[-1][1]))
        else:
            merged.append((opens, closes))
    return merged


def _clock_offset(value: str) -> timedelta:
    hour, minute = map(int, value.split(":"))
    return timedelta(hours=hour, minutes=minute)


def next_visit_start(
    earliest: datetime, duration: int, windows: list[tuple[datetime, datetime]] | None,
) -> datetime | None:
    if windows is None:
        return earliest
    for opens, closes in windows:
        visit = max(earliest, opens)
        if visit + timedelta(seconds=duration) <= closes:
            return visit
    return None
