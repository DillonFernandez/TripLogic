"""Adds forecasts to trips and answers weather questions."""

import asyncio
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import isfinite

from fastapi import HTTPException

from app.conversation_extraction_models import WeatherQuery
from app.conversation_location_verifier import LocationResolutionStatus, resolve_sri_lankan_location
from app.conversation_models import TravelContext, TravelLocation
from app.conversation_trip_window import sri_lanka_now, window_problem
from app.recommendation_engine import _weather_risk_level
from app.sri_lanka_boundary import is_supported_coordinate
from app.weather import FORECAST_DAYS_AHEAD, SRI_LANKA_TIMEZONE, WMO_CODES, forecast_conditions, get_weather_forecast

Coordinate = tuple[float, float]


@dataclass(frozen=True)
class ForecastHour:
    risk: str | None = None
    code: int | None = None
    temperature: float | None = None
    probability: float | None = None


# Tells whether a weather value is usable.
def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value >= 0


# Returns each full hour of a forecast in Sri Lankan time with its values.
def _hour_rows(payload: dict) -> Iterable[tuple[datetime, dict]]:
    if payload.get("timezone") != "Asia/Colombo":
        return
    for row in payload.get("hourly", []):
        try:
            stamp = datetime.fromisoformat(row["time"])
        except (KeyError, TypeError, ValueError):
            continue
        if stamp.tzinfo is not None:
            stamp = stamp.astimezone(SRI_LANKA_TIMEZONE).replace(tzinfo=None)
        if stamp.minute or stamp.second or stamp.microsecond:
            continue
        yield stamp, row


# Works out the weather risk for every hour. Open-Meteo gives rain and gusts for the hour that has
# just ended, so they belong to the hour before their time stamp.
def _hourly_risk(payload: dict) -> dict[datetime, str]:
    hours: dict[datetime, dict] = {}
    for stamp, row in _hour_rows(payload):
        instant = hours.setdefault(stamp, {})
        for source, target in (("wind_speed_10m", "windSpeedMaxKmh"), ("visibility", "visibilityMinMeters")):
            if _number(row.get(source)):
                instant[target] = row[source]
        code = row.get("weather_code")
        if _number(code) and code in WMO_CODES:
            instant["weatherCodes"] = [code]

        previous = hours.setdefault(stamp - timedelta(hours=1), {})
        for source, target in (("precipitation", "precipitationTotalMm"), ("wind_gusts_10m", "windGustsMaxKmh")):
            if _number(row.get(source)):
                previous[target] = row[source]
        probability = row.get("precipitation_probability")
        if _number(probability) and probability <= 100:
            previous["precipitationProbabilityMax"] = probability
    return {stamp: _weather_risk_level(values) for stamp, values in hours.items() if values}


# Returns the risk, conditions, temperature and chance of rain for every hour. The chance of rain
# also belongs to the hour before its time stamp.
def _hourly_forecast(payload: dict) -> dict[datetime, ForecastHour]:
    values = {stamp: {"risk": risk} for stamp, risk in _hourly_risk(payload).items()}
    for stamp, row in _hour_rows(payload):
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


# Sums up several hours into conditions, temperature range and highest chance of rain.
def _observations(hours: list[ForecastHour]) -> dict:
    temperatures = [hour.temperature for hour in hours if hour.temperature is not None]
    chances = [hour.probability for hour in hours if hour.probability is not None]
    codes = {hour.code for hour in hours if hour.code is not None}
    return {
        **({"conditions": forecast_conditions(codes)} if codes else {}),
        **({"temperatureMinC": round(min(temperatures), 1), "temperatureMaxC": round(max(temperatures), 1)} if temperatures else {}),
        **({"precipitationProbabilityMax": max(chances)} if chances else {}),
    }


# Writes the weather as one short line.
def forecast_observation_text(evidence: dict) -> str:
    parts = [", ".join(evidence.get("conditions", []))]
    low, high = evidence.get("temperatureMinC"), evidence.get("temperatureMaxC")
    if low is not None and high is not None:
        parts.append(f"{low:g} °C" if low == high else f"{low:g} to {high:g} °C")
    if (chance := evidence.get("precipitationProbabilityMax")) is not None:
        parts.append(f"up to {chance:g}% precipitation chance")
    return " · ".join(filter(None, parts))


# Loads the forecast for the places of a confirmed trip. The last days of a trip can lie after the
# forecast and then simply have none. Places asked for together reach the phone in one request.
async def load_confirmed_forecasts(context: TravelContext, coordinates: list[Coordinate]) -> dict[Coordinate, dict[datetime, ForecastHour]]:
    if (not context.is_confirmed or context.trip_start_date is None or context.trip_end_date is None
            or window_problem(context.model_dump(mode="python")) is not None):
        return {}
    checked = [point for point in dict.fromkeys(coordinates) if is_supported_coordinate(*point)]
    final = min(context.trip_end_date, sri_lanka_now().date() + timedelta(days=FORECAST_DAYS_AHEAD))
    if context.trip_start_date > final:
        return {}
    capacity = asyncio.Semaphore(30)

    # Loads one place and returns no hours when that fails, so the other places still count.
    async def load(point):
        async with capacity:
            try:
                return _hourly_forecast(await get_weather_forecast(latitude=point[0], longitude=point[1],
                    visit_date=context.trip_start_date, end_date=final))
            except HTTPException:
                return {}

    return dict(zip(checked, await asyncio.gather(*(load(point) for point in checked)), strict=True))


# Lists for every day how many hours have a forecast and how many are risky.
def forecast_coverage(start: date, end: date, hours: dict[datetime, ForecastHour]) -> list[dict]:
    days = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        available = [hours[stamp] for hour in range(24) if (stamp := datetime.combine(day, time(hour))) in hours]
        days.append({"date": day.isoformat(), "availableHours": len(available),
                     "elevatedRiskHours": sum(hour.risk in {"high", "moderate"} for hour in available),
                     **_observations(available)})
    return days


# Returns all verified places of the trip with their names.
def _trip_places(context: TravelContext) -> dict[Coordinate, str]:
    locations = [context.starting_location, *(place.location for place in context.fixed_places),
                 *(group.search_location for group in context.request_groups)]
    return {(place.latitude, place.longitude): place.display_name
            for place in locations if place is not None and place.is_route_ready}


_early_loads: set[asyncio.Task] = set()


# Lets the phone load the weather while places and travel times are being looked up. The later steps
# still ask for it themselves and find it loaded or on its way.
def load_weather_early(context: TravelContext, stops: Iterable[Coordinate] = ()) -> None:
    """Lets the phone load the weather while places and travel times are being looked up.

    The later steps still ask for it themselves, and find it loaded or on its way.
    """
    loading = (current_conditions_notice(context) if context.trip_start_date is None
               else load_confirmed_forecasts(context, [*stops, *_trip_places(context)]))
    task = asyncio.create_task(loading)
    _early_loads.add(task)
    task.add_done_callback(_early_loads.discard)


# Collects the forecast for the whole trip and reuses what the itinerary already loaded.
async def trip_period_forecast(context: TravelContext, itinerary: dict | None) -> list[dict]:
    if not context.is_confirmed or context.trip_start_date is None or context.trip_end_date is None:
        return []
    labels = _trip_places(context)
    existing = {(item["latitude"], item["longitude"]): item for item in (itinerary or {}).get("stopForecastCoverage", [])}
    hours = await load_confirmed_forecasts(context, [point for point in labels if point not in existing])
    return [*existing.values(), *({"name": labels[point], "latitude": point[0], "longitude": point[1],
             "days": forecast_coverage(context.trip_start_date, context.trip_end_date, stamps)}
             for point, stamps in hours.items())]


# Keeps the lines that fit into a limit and ends with a note when some were left out.
def fitted_text(text: str, limit: int, note: str = "Some details could not fit in this message.") -> str:
    if len(text) <= limit:
        return text
    remaining = limit - len(note)
    lines = []
    for line in text.split("\n"):
        if len(line) + 1 > remaining:
            break
        lines.append(line)
        remaining -= len(line) + 1
    return "\n".join([*lines, note])


# Writes the forecast of the trip for the chat and shortens it when it gets too long.
def coverage_notice(coverage: list[dict], *, limit: int) -> str:
    reach, final = _forecast_reach(coverage)
    lines = [reach] if reach else []
    for item in coverage:
        days = item["days"]
        if not days:
            continue
        missing = [day["date"] for day in days if day["availableHours"] == 0]
        partial = [day["date"] for day in days if 0 < day["availableHours"] < 24]
        elevated = [day["date"] for day in days if day["elevatedRiskHours"] >= 3]
        lines.append(item["name"].split(",")[0])
        for day in days:
            if final and day["date"] > final and day["date"] in missing:
                continue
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
    fallback = "Coverage may vary by location. Some forecast details could not fit in this message."
    if len(notice) > limit and len(heading) + len(fallback) + 1 > limit:
        return ""
    return fitted_text(notice, limit, fallback)


# Explains which days have no forecast yet and returns the last day that has one.
def _forecast_reach(coverage: list[dict]) -> tuple[str, str | None]:
    available = [max(dates) for item in coverage if (dates := [day["date"] for day in item["days"] if day["availableHours"]])]
    ends = [item["days"][-1]["date"] for item in coverage if item["days"]]
    if not ends:
        return "", None
    if not available:
        return "The weather couldn't be loaded on your phone. Check your connection, then ask me about the weather.", None
    final, end = max(available), max(ends)
    if final >= end:
        return "", None
    return f"{_reach_text(final)} There's no forecast yet for {_period(date.fromisoformat(final) + timedelta(days=1), date.fromisoformat(end))}.", final


# Says how far ahead the weather can be checked.
def _reach_text(final: str) -> str:
    ahead = (date.fromisoformat(final) - sri_lanka_now().date()).days
    days = "for today" if ahead <= 0 else f"{ahead} day{'s' if ahead != 1 else ''} ahead, up to {_day_label(final)}"
    return f"The weather can only be checked {days}."


# Writes a date or a range of dates.
def _period(first: date, last: date) -> str:
    first_label, last_label = _day_label(first.isoformat()), _day_label(last.isoformat())
    return first_label if first == last else f"{first_label} to {last_label}"


# Writes a date such as "Fri 25 Dec".
def _day_label(value: str) -> str:
    day = date.fromisoformat(value)
    return f"{day:%a} {day.day} {day:%b}"


# Returns the rain for every hour, moved to the hour in which it falls.
def _hourly_rain(payload: dict) -> dict[datetime, float]:
    return {datetime.fromisoformat(row["time"]) - timedelta(hours=1): row["precipitation"]
            for row in payload.get("hourly", []) if _number(row.get("precipitation"))}


# Replaces dates such as 2026-12-25 in the text with "25 December".
def spoken_dates(text: str) -> str:
    # Writes one date in words and leaves numbers that are no date.
    def spoken(match):
        try:
            day = date.fromisoformat(match[0])
        except ValueError:
            return match[0]
        return f"{day.day} {day:%B}"
    return re.sub(r"\b\d{4}-\d{2}-\d{2}\b", spoken, text)


_DAY_PARTS = (("morning", 6, 12), ("afternoon", 12, 18), ("evening", 18, 23))


# Lists the places whose weather matters, starting with the areas that are searched.
def trip_weather_locations(context: TravelContext) -> list[TravelLocation]:
    locations = [group.search_location for group in context.request_groups]
    if context.booked_planning_base is not None:
        locations.append(context.booked_planning_base.location)
    locations.append(context.starting_location)
    ready = {(place.latitude, place.longitude): place for place in locations if place is not None and place.is_route_ready}
    return list(ready.values())


# Collects checked weather data for a question. Without dates in the question it uses the trip, and
# without a trip it uses today. The provider can return fewer days than usual, so the answer names
# the last day that was really loaded.
async def weather_answer_evidence(query: WeatherQuery, context: TravelContext) -> dict:
    now = sri_lanka_now()
    today, last = now.date(), now.date() + timedelta(days=FORECAST_DAYS_AHEAD)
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
        "forecastDaysAhead": FORECAST_DAYS_AHEAD,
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
        # Finds a named place among those of the trip first and looks it up otherwise.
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
            ambiguous = result.status is LocationResolutionStatus.AMBIGUOUS
            return name, None, list(result.candidates[:4]) if ambiguous else []
        resolved = list(await asyncio.gather(*(locate(name) for name in dict.fromkeys(query.location_texts))))
    else:
        resolved = [(place.display_name, place, []) for place in trip_weather_locations(context)[:3]]
        if not resolved:
            evidence["problem"] = "locationNeeded"
            return evidence

    # Loads one place and returns its current weather, its days and its driest and wettest
    # day. Today does not take part in that comparison once it is partly over, because fewer
    # hours look drier.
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
        rain = _hourly_rain(payload)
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

            # Sums up part of a day without the hours that are already over.
            def window(begin, finish):
                stamps = (datetime.combine(day, time(hour)) for hour in range(begin, finish))
                floor = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
                return _observations([hours[stamp] for stamp in stamps if stamp in hours and stamp >= floor])

            whole = window(6, 23)
            if not whole:
                continue
            floor = now.replace(minute=0, second=0, microsecond=0, tzinfo=None)
            amounts = [amount for stamp, amount in rain.items() if stamp.date() == day and stamp >= floor]
            if amounts:
                whole["expectedRainMm"] = round(sum(amounts), 1)
            parts = {label: values for label, begin, finish in _DAY_PARTS if (values := window(begin, finish))}
            entry["days"].append({"date": day.isoformat(), "weekday": f"{day:%A}", **whole,
                                  **({"parts": parts} if (final - first).days < 5 else {})})
        if not entry["days"] and "now" not in entry:
            return {"name": place.display_name, "problem": "providerUnavailable"}
        ranked = sorted((day for day in entry["days"] if "expectedRainMm" in day and (day["date"] != today.isoformat() or now.hour < 6)),
                        key=lambda day: (day["expectedRainMm"], day.get("precipitationProbabilityMax", 100)))
        if len(ranked) > 1:
            entry["driestDay"], entry["wettestDay"] = ranked[0]["date"], ranked[-1]["date"]
        return entry

    evidence["places"] = list(await asyncio.gather(*(load(*item) for item in resolved)))
    reached = [place["days"][-1]["date"] for place in evidence["places"] if place.get("days")]
    if reached and max(reached) < final.isoformat():
        evidence["forecastAvailableThrough"] = max(reached)
        evidence["forecastDaysAhead"] = (date.fromisoformat(max(reached)) - today).days
        evidence["partlyOutsideForecastRange"] = True
    return evidence


# Returns the daily figures of a weather answer, which the app shows as a card.
def weather_card_data(evidence: dict) -> list[dict]:
    keys = ("date", "conditions", "temperatureMinC", "temperatureMaxC", "precipitationProbabilityMax")
    return [{"name": place["name"], "days": [{key: day[key] for key in keys if key in day} for day in place["days"]]}
            for place in evidence["places"] if place.get("days")]


# Writes the sentence above the card when the AI gives none. It returns nothing when a place has no
# figures, because the full answer then explains why.
def weather_card_text(evidence: dict) -> str | None:
    places = evidence["places"]
    if not places or not all(place.get("days") for place in places):
        return None
    text = f"Here's the weather for {' and '.join(place['name'].split(',')[0] for place in places)}."
    if evidence.get("partlyOutsideForecastRange"):
        text += " " + _reach_text(evidence["forecastAvailableThrough"])
    return text


# Writes a weather answer from the checked data when the AI gives none.
def weather_fallback_text(evidence: dict) -> str:
    last = _day_label(evidence["forecastAvailableThrough"])
    problem = evidence.get("problem")
    if problem == "locationNeeded":
        return "Which town or area in Sri Lanka should I check the weather for?"
    if problem == "datesPassed":
        return f"Those dates have passed. I can check any day from today through {last}."
    if problem == "beyondForecastRange":
        return (f"That's too far ahead for a weather forecast. I can only check up to {FORECAST_DAYS_AHEAD} days ahead, "
                f"which is {last} right now. Ask me again closer to the date.")
    lines = []
    for place in evidence["places"]:
        name = place["name"]
        issue = place.get("problem")
        if issue == "ambiguousLocation":
            lines.append(f"Which {name} do you mean? " + " or ".join(place["options"]))
        elif issue == "locationNotVerified":
            lines.append(f"I couldn't find {name} in Sri Lanka. Which nearby town should I check?")
        elif issue == "providerUnavailable":
            lines.append(f"I couldn't load the weather for {name} on your phone just now. Check your connection and ask again.")
        else:
            lines.append(f"{name.split(',')[0]} forecast")
            if now := place.get("now"):
                parts = [", ".join(now.get("conditions", [])), f"{now['temperatureC']:g} °C" if "temperatureC" in now else ""]
                lines.append("Now: " + " · ".join(filter(None, parts)))
            lines.extend(f"{_day_label(day['date'])}: {forecast_observation_text(day)}" for day in place["days"])
            if "driestDay" in place:
                lines.append(f"Driest: {_day_label(place['driestDay'])}. Wettest: {_day_label(place['wettestDay'])}.")
    if evidence.get("partlyOutsideForecastRange"):
        lines.append(_reach_text(evidence["forecastAvailableThrough"]))
    return fitted_text("\n".join(lines), 3900)


# Shows today's weather while the visit date is still unknown.
async def current_conditions_notice(context: TravelContext) -> str:
    places = trip_weather_locations(context)[:2]
    if context.trip_start_date is not None or not places:
        return ""
    evidence = await weather_answer_evidence(WeatherQuery(current=True), context)
    lines = [f"{place['name'].split(',')[0]}: {text}" for place in evidence["places"][:2]
             if place.get("days") and (text := forecast_observation_text(place["days"][0]))]
    if not lines:
        return ""
    return "Today's weather\n" + "\n".join(lines) + "\nTell me your visit date and I'll check the forecast for that day."


# Finds the risk for the hours of one visit and tells whether all of them have a forecast.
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
