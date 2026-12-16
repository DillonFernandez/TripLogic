"""Forecast evidence for confirmed trips and scheduled visits."""
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite

from fastapi import HTTPException

from app.conversation_models import TravelContext
from app.conversation_trip_window import window_problem
from app.recommendation_engine import _weather_risk_level
from app.sri_lanka_boundary import is_supported_coordinate
from app.weather import SRI_LANKA_TIMEZONE, WMO_CODES, forecast_conditions, get_weather_forecast

Coordinate = tuple[float, float]


@dataclass(frozen=True)
class ForecastHour:
    risk: str | None = None
    code: int | None = None
    temperature: float | None = None
    probability: float | None = None


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value >= 0


def _hourly_risk(payload: dict) -> dict[datetime, str]:
    if payload.get("timezone") != "Asia/Colombo":
        return {}
    hours: dict[datetime, dict] = {}
    for row in payload.get("hourly", []):
        try:
            stamp = datetime.fromisoformat(row["time"])
        except (KeyError, TypeError, ValueError):
            continue
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(SRI_LANKA_TIMEZONE).replace(tzinfo=None)
        if stamp.minute or stamp.second or stamp.microsecond:
            continue
        instant = hours.setdefault(stamp, {})
        for source, target in (("wind_speed_10m", "windSpeedMaxKmh"), ("visibility", "visibilityMinMeters")):
            if _number(row.get(source)):
                instant[target] = row[source]
        code = row.get("weather_code")
        if _number(code) and code in WMO_CODES:
            instant["weatherCodes"] = [code]

        # Open-Meteo timestamps these measurements at the end of the hour they describe.
        previous = hours.setdefault(stamp - timedelta(hours=1), {})
        for source, target in (("precipitation", "precipitationTotalMm"), ("wind_gusts_10m", "windGustsMaxKmh")):
            if _number(row.get(source)):
                previous[target] = row[source]
        probability = row.get("precipitation_probability")
        if _number(probability) and probability <= 100:
            previous["precipitationProbabilityMax"] = probability
    return {stamp: _weather_risk_level(values) for stamp, values in hours.items() if values}


def _hourly_forecast(payload: dict) -> dict[datetime, ForecastHour]:
    if payload.get("timezone") != "Asia/Colombo":
        return {}
    values = {stamp: {"risk": risk} for stamp, risk in _hourly_risk(payload).items()}
    for row in payload.get("hourly", []):
        try:
            stamp = datetime.fromisoformat(row["time"])
        except (KeyError, TypeError, ValueError):
            continue
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(SRI_LANKA_TIMEZONE).replace(tzinfo=None)
        if stamp.minute or stamp.second or stamp.microsecond:
            continue
        code, temperature, probability = (row.get(key) for key in (
            "weather_code", "temperature_2m", "precipitation_probability",
        ))
        if _number(code) and code in WMO_CODES:
            values.setdefault(stamp, {})["code"] = int(code)
        if type(temperature) in (int, float) and isfinite(temperature):
            values.setdefault(stamp, {})["temperature"] = temperature
        if _number(probability) and probability <= 100:
            values.setdefault(stamp - timedelta(hours=1), {})["probability"] = probability
    return {stamp: ForecastHour(**value) for stamp, value in values.items()}


def _observations(hours: list[ForecastHour]) -> dict:
    temperatures = [hour.temperature for hour in hours if hour.temperature is not None]
    chances = [hour.probability for hour in hours if hour.probability is not None]
    codes = {hour.code for hour in hours if hour.code is not None}
    return {
        **({"conditions": forecast_conditions(codes)} if codes else {}),
        **({"temperatureMinC": round(min(temperatures), 1), "temperatureMaxC": round(max(temperatures), 1)} if temperatures else {}),
        **({"precipitationProbabilityMax": max(chances)} if chances else {}),
    }


def forecast_observation_text(evidence: dict) -> str:
    parts = [", ".join(evidence.get("conditions", []))]
    low, high = evidence.get("temperatureMinC"), evidence.get("temperatureMaxC")
    if low is not None and high is not None:
        parts.append(f"{low:g} °C" if low == high else f"{low:g} to {high:g} °C")
    if (chance := evidence.get("precipitationProbabilityMax")) is not None:
        parts.append(f"up to {chance:g}% precipitation chance")
    return " · ".join(filter(None, parts))


async def load_confirmed_forecasts(context: TravelContext, coordinates: list[Coordinate]) -> dict[Coordinate, dict[datetime, ForecastHour]]:
    if (not context.is_confirmed or context.trip_start_date is None or context.trip_end_date is None
            or window_problem(context.model_dump(mode="python")) is not None):
        return {}
    checked = [point for point in dict.fromkeys(coordinates) if is_supported_coordinate(*point)]
    capacity = asyncio.Semaphore(6)

    async def load(point):
        async with capacity:
            try:
                return _hourly_forecast(await get_weather_forecast(latitude=point[0], longitude=point[1],
                    visit_date=context.trip_start_date, end_date=context.trip_end_date))
            except HTTPException:
                return {}

    return dict(zip(checked, await asyncio.gather(*(load(point) for point in checked)), strict=True))


def forecast_coverage(start: date, end: date, hours: dict[datetime, ForecastHour]) -> list[dict]:
    days = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        available = [hours[stamp] for hour in range(24) if (stamp := datetime.combine(day, time(hour))) in hours]
        days.append({"date": day.isoformat(), "availableHours": len(available),
                     "elevatedRiskHours": sum(hour.risk in {"high", "moderate"} for hour in available),
                     **_observations(available)})
    return days


async def trip_period_forecast(context: TravelContext, itinerary: dict | None) -> list[dict]:
    if not context.is_confirmed or context.trip_start_date is None or context.trip_end_date is None:
        return []
    locations = [context.starting_location, *(place.location for place in context.fixed_places),
                 *(group.search_location for group in context.request_groups)]
    labels = {(place.latitude, place.longitude): place.display_name
              for place in locations if place is not None and place.is_route_ready}
    existing = {(item["latitude"], item["longitude"]): item for item in (itinerary or {}).get("stopForecastCoverage", [])}
    hours = await load_confirmed_forecasts(context, [point for point in labels if point not in existing])
    return [*existing.values(), *({"name": labels[point], "latitude": point[0], "longitude": point[1],
             "days": forecast_coverage(context.trip_start_date, context.trip_end_date, stamps)}
             for point, stamps in hours.items())]


def coverage_notice(coverage: list[dict], *, limit: int) -> str:
    lines = []
    for item in coverage:
        days = item["days"]
        if not days:
            continue
        missing = [day["date"] for day in days if day["availableHours"] == 0]
        partial = [day["date"] for day in days if 0 < day["availableHours"] < 24]
        elevated = [day["date"] for day in days if day["elevatedRiskHours"]]
        span = days[0]["date"] if len(days) == 1 else f'{days[0]["date"]} through {days[-1]["date"]}'
        summary = f'{item["name"]}: {span}'
        if missing:
            summary += ". Unavailable: " + ", ".join(missing)
        if partial:
            summary += ". Partial hourly data: " + ", ".join(partial)
        if elevated:
            summary += ". Elevated forecast risk: " + ", ".join(elevated)
        lines.append(summary + ".")
    if not lines:
        return ""
    heading = "Trip forecast (Sri Lanka local dates)"
    notice = "\n".join([heading, *lines])
    if len(notice) <= limit:
        return notice
    fallback = "Coverage may vary by location. Some forecast details could not fit in this message."
    if len(heading) + len(fallback) + 1 > limit:
        return ""
    visible_lines = [heading]
    remaining = limit - len(heading) - len(fallback) - 1
    for line in lines:
        if len(line) + 1 > remaining:
            break
        visible_lines.append(line)
        remaining -= len(line) + 1
    return "\n".join([*visible_lines, fallback])


def visit_weather(hours: dict[datetime, ForecastHour], start: datetime, finish: datetime) -> dict:
    cursor = start.replace(minute=0, second=0, microsecond=0)
    risks = []
    observations = []
    while cursor < finish:
        hour = hours.get(cursor)
        risks.append(hour.risk if hour else None)
        if hour:
            observations.append(hour)
        cursor += timedelta(hours=1)
    status = "high" if "high" in risks else "moderate" if "moderate" in risks else "low" if all(risks) else "unknown"
    return {"status": status, "complete": all(risks), "timezone": "Asia/Colombo", **_observations(observations)}
