"""Forecast evidence for confirmed trips, scheduled visits and weather questions."""
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite

from fastapi import HTTPException

from app.conversation_extraction_models import WeatherQuery
from app.conversation_location_verifier import LocationResolutionStatus, resolve_sri_lankan_location
from app.conversation_models import TravelContext, TravelLocation
from app.conversation_trip_window import sri_lanka_now, window_problem
from app.open_meteo import search_sri_lankan_locations
from app.recommendation_engine import _weather_risk_level
from app.sri_lanka_boundary import is_supported_coordinate
from app.weather import MAXIMUM_FORECAST_DAYS, SRI_LANKA_TIMEZONE, WMO_CODES, forecast_conditions, get_weather_forecast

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
        elevated = [day["date"] for day in days if day["elevatedRiskHours"] >= 3]
        lines.append(item["name"].split(",")[0])
        for day in days:
            details = forecast_observation_text(day) or ("no forecast available" if day["date"] in missing else "no detailed forecast")
            if day["date"] in partial:
                details += " · some hours missing"
            if day["date"] in elevated:
                details += " · may affect outdoor plans"
            lines.append(f"{_day_label(day['date'])}: {details}")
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


def _day_label(value: str) -> str:
    day = date.fromisoformat(value)
    return f"{day:%a} {day.day} {day:%b}"


_DAY_PARTS = (("morning", 6, 12), ("afternoon", 12, 18), ("evening", 18, 23))


def trip_weather_locations(context: TravelContext) -> list[TravelLocation]:
    """Places the traveller is already asking about, most specific first."""
    locations = [group.search_location for group in context.request_groups]
    if context.booked_planning_base is not None:
        locations.append(context.booked_planning_base.location)
    locations.append(context.starting_location)
    ready = {(place.latitude, place.longitude): place for place in locations if place is not None and place.is_route_ready}
    return list(ready.values())


@dataclass(frozen=True)
class _ForecastPoint:
    display_name: str
    latitude: float
    longitude: float


async def coastal_town(name: str) -> _ForecastPoint | None:
    try:
        rows = await search_sri_lankan_locations(name.split(",")[0].strip(), include_coastal=True)
    except HTTPException:
        return None
    rows = [row for row in rows if row["name"].casefold() == name.split(",")[0].strip().casefold()
            and str(row["featureCode"] or "").startswith("PPL")]
    return _ForecastPoint(rows[0]["displayName"], rows[0]["latitude"], rows[0]["longitude"]) if len(rows) == 1 else None


async def weather_answer_evidence(query: WeatherQuery, context: TravelContext) -> dict:
    """Collect only provider-returned facts for a question about the weather."""
    now = sri_lanka_now()
    today, last = now.date(), now.date() + timedelta(days=MAXIMUM_FORECAST_DAYS - 1)
    start, end = query.start_date, query.end_date
    if start is None and end is None and not query.current:
        start, end = context.trip_start_date, context.trip_end_date
    if start is None and end is None:
        start = end = today
    start, end = start or end, end or start
    if end < start:
        start, end = end, start
    evidence = {
        "source": "Open-Meteo", "today": today.isoformat(), "forecastAvailableThrough": last.isoformat(),
        "requestedStart": start.isoformat(), "requestedEnd": end.isoformat(), "places": [],
    }
    first, final = max(start, today), min(end, last)
    if first > final:
        evidence["problem"] = "datesPassed" if end < today else "beyondForecastRange"
        return evidence
    if (first, final) != (start, end):
        evidence["partlyOutsideForecastRange"] = True

    resolved: list[tuple[str, TravelLocation | None, list[str]]] = []
    if query.location_texts:
        async def locate(name):
            for known in trip_weather_locations(context):
                if name.casefold() in {known.display_name.casefold(), (known.locality_name or "").casefold(),
                                       known.display_name.split(",")[0].casefold()}:
                    return name, known, []
            try:
                result = await resolve_sri_lankan_location(name)
            except HTTPException:
                return name, None, []
            if result.is_verified:
                return name, result.location, []
            if result.status is LocationResolutionStatus.NOT_FOUND and (town := await coastal_town(name)):
                return name, town, []
            ambiguous = result.status is LocationResolutionStatus.AMBIGUOUS
            return name, None, list(result.candidates[:4]) if ambiguous else []
        resolved = list(await asyncio.gather(*(locate(name) for name in dict.fromkeys(query.location_texts))))
    else:
        resolved = [(place.display_name, place, []) for place in trip_weather_locations(context)[:3]]
        if not resolved:
            evidence["problem"] = "locationNeeded"
            return evidence

    async def load(name, place, candidates):
        if place is None:
            return {"name": name, "problem": "ambiguousLocation" if candidates else "locationNotVerified",
                    **({"options": candidates} if candidates else {})}
        try:
            payload = await get_weather_forecast(latitude=place.latitude, longitude=place.longitude,
                                                 visit_date=first, end_date=final)
        except HTTPException:
            return {"name": place.display_name, "problem": "providerUnavailable"}
        hours = _hourly_forecast(payload)
        entry = {"name": place.display_name, "days": []}
        current = payload.get("currentAtRequestTime") or {}
        if first == today and current.get("time"):
            code = current.get("weather_code")
            entry["now"] = {
                "observedAt": current["time"],
                **({"conditions": forecast_conditions({code})} if code in WMO_CODES else {}),
                **{label: current[key] for key, label in (
                    ("temperature_2m", "temperatureC"), ("apparent_temperature", "feelsLikeC"),
                    ("precipitation", "precipitationMm"), ("wind_speed_10m", "windKmh"),
                ) if type(current.get(key)) in (int, float)},
            }
        for offset in range((final - first).days + 1):
            day = first + timedelta(days=offset)

            def window(begin, finish):
                stamps = (datetime.combine(day, time(hour)) for hour in range(begin, finish))
                # Hours already over today do not help someone planning ahead.
                floor = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
                return _observations([hours[stamp] for stamp in stamps if stamp in hours and stamp >= floor])

            whole = window(6, 23)
            if not whole:
                continue
            parts = {label: values for label, begin, finish in _DAY_PARTS if (values := window(begin, finish))}
            entry["days"].append({"date": day.isoformat(), "weekday": f"{day:%A}", **whole,
                                  **({"parts": parts} if (final - first).days < 5 else {})})
        if not entry["days"] and "now" not in entry:
            return {"name": place.display_name, "problem": "providerUnavailable"}
        return entry

    evidence["places"] = list(await asyncio.gather(*(load(*item) for item in resolved)))
    return evidence


def weather_fallback_text(evidence: dict) -> str:
    """State the evidence plainly when generated wording is unavailable."""
    last = _day_label(evidence["forecastAvailableThrough"])
    problem = evidence.get("problem")
    if problem == "locationNeeded":
        return "Which town or area in Sri Lanka should I check the weather for?"
    if problem == "datesPassed":
        return f"Those dates have passed. I can check any day from today through {last}."
    if problem == "beyondForecastRange":
        return f"Forecasts only reach {last}, so I can't check those dates yet. I can check any day up to then."
    lines = []
    for place in evidence["places"]:
        name = place["name"]
        issue = place.get("problem")
        if issue == "ambiguousLocation":
            lines.append(f"Which {name} do you mean? " + " or ".join(place["options"]))
        elif issue == "locationNotVerified":
            lines.append(f"I couldn't find {name} in Sri Lanka. Which nearby town should I check?")
        elif issue == "providerUnavailable":
            lines.append(f"The weather service didn't return a forecast for {name} just now. Please ask again in a moment.")
        else:
            lines.append(f"{name.split(',')[0]} forecast")
            if now := place.get("now"):
                parts = [", ".join(now.get("conditions", [])), f"{now['temperatureC']:g} °C" if "temperatureC" in now else ""]
                lines.append("Now: " + " · ".join(filter(None, parts)))
            lines.extend(f"{_day_label(day['date'])}: {forecast_observation_text(day)}" for day in place["days"])
    if evidence.get("partlyOutsideForecastRange"):
        lines.append(f"Forecasts only reach {last}.")
    return "\n".join(lines)


async def current_conditions_notice(context: TravelContext) -> str:
    """Offer today's real outlook when recommendations have no visit date yet."""
    places = trip_weather_locations(context)[:2]
    if context.trip_start_date is not None or not places:
        return ""
    evidence = await weather_answer_evidence(WeatherQuery(current=True), context)
    lines = [f"{place['name'].split(',')[0]}: {text}" for place in evidence["places"][:2]
             if place.get("days") and (text := forecast_observation_text(place["days"][0]))]
    if not lines:
        return ""
    return "Today's weather\n" + "\n".join(lines) + "\nTell me your visit date and I'll check the forecast for that day."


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
