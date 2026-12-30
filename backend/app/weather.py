"""Gets hourly weather through the traveller's own phone."""

import asyncio
import logging
import math
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from time import monotonic
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.auth import get_current_user
from app.coordinates import is_number, validate_coordinates
from app.recommendation_models import SRI_LANKA_TIMEZONE

logger = logging.getLogger(__name__)

FORECAST_DAYS_AHEAD = 14

_CACHE_SECONDS = 1800
_MAXIMUM_CACHED = 256
_MAXIMUM_RELAYS = 500
_MAXIMUM_IDLE_RELAYS_PER_TRAVELLER = 5
_LOOKUP_SECONDS = 14.0
_POLL_SECONDS = 20.0
_BATCH_SECONDS = 0.03
_SEARCH_SECONDS = 1.0

_HOURLY_FIELDS = (
    "temperature_2m", "apparent_temperature", "precipitation_probability", "precipitation",
    "rain", "showers", "weather_code", "visibility", "wind_speed_10m", "wind_gusts_10m",
)
_CURRENT_FIELDS = (
    "temperature_2m", "apparent_temperature", "precipitation", "rain", "showers",
    "weather_code", "wind_speed_10m", "wind_gusts_10m",
)
_LOCAL_TIME = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")

_CONDITIONS = {
    "Clear sky": {0}, "Mainly clear": {1}, "Partly cloudy": {2}, "Overcast": {3},
    "Fog": {45, 48}, "Drizzle": {51, 53, 55}, "Freezing drizzle": {56, 57},
    "Rain": {61, 63, 65}, "Freezing rain": {66, 67}, "Snow": {71, 73, 75, 77},
    "Rain showers": {80, 81, 82}, "Snow showers": {85, 86},
    "Thunderstorms": {95}, "Thunderstorms with hail": {96, 99},
}
WMO_CODES = set().union(*_CONDITIONS.values())


# Returns the names of the given weather codes.
def forecast_conditions(codes: set[int]) -> list[str]:
    return [name for name, values in _CONDITIONS.items() if values & codes]


# Refuses dates outside the forecast period.
def _validate_dates(first: date, last: date) -> None:
    today = datetime.now(SRI_LANKA_TIMEZONE).date()
    if last < first:
        raise HTTPException(status_code=422, detail="The forecast end date cannot precede its start date.")
    if first < today or last > today + timedelta(days=FORECAST_DAYS_AHEAD):
        raise HTTPException(
            status_code=422,
            detail=f"Weather covers today and the next {FORECAST_DAYS_AHEAD} days.",
        )


class WeatherRelay:
    """Everything the phone sends back is untrusted, so results are used only for the
    traveller who sent them.
    """
    # Prepares the exchange of weather with one traveller's phone.
    def __init__(self, uid: str) -> None:
        self.uid = uid
        self.turns = 0
        self.closed = False
        self.unreachable = False
        self.searches = 0
        self.created_at = monotonic()
        self._lookups: dict[str, tuple[dict[str, Any], asyncio.Future]] = {}
        self._unsent: list[str] = []
        self._changed = asyncio.Event()

    # Asks the phone for one forecast and waits for it. If the phone does not answer in time, later
    # lookups for this reply do not wait either.
    async def lookup(self, latitude: float, longitude: float, first: date, last: date) -> Any:
        if self.closed or self.unreachable:
            return None
        lookup_id = str(len(self._lookups) + 1)
        future = asyncio.get_running_loop().create_future()
        self._lookups[lookup_id] = ({
            "id": lookup_id, "latitude": latitude, "longitude": longitude,
            "startDate": first.isoformat(), "endDate": last.isoformat(),
        }, future)
        self._unsent.append(lookup_id)
        self._changed.set()
        try:
            return await asyncio.wait_for(future, _LOOKUP_SECONDS)
        except asyncio.TimeoutError:
            self.unreachable = True
            return None

    # Returns the lookups the phone should load next. It waits a moment, because lookups for
    # one reply start together and places still being searched need weather too, so one request
    # can load everything.
    async def next_lookups(self) -> list[dict[str, Any]]:
        if not self._unsent and not self.closed:
            try:
                await asyncio.wait_for(self._changed.wait(), _POLL_SECONDS)
            except asyncio.TimeoutError:
                return []
        limit = monotonic() + _SEARCH_SECONDS
        while self.searches and not self.closed and monotonic() < limit:
            await asyncio.sleep(_BATCH_SECONDS)
        await asyncio.sleep(_BATCH_SECONDS)
        sent, self._unsent = self._unsent, []
        if not self.closed:
            self._changed.clear()
        return [self._lookups[lookup_id][0] for lookup_id in sent]

    # Hands a loaded forecast to the part that is waiting for it.
    def resolve(self, lookup_id: str, weather: dict[str, Any] | None) -> None:
        entry = self._lookups.get(lookup_id)
        if entry is not None and not entry[1].done():
            entry[1].set_result(weather)

    # Ends the exchange and releases everything that is still waiting.
    def close(self) -> None:
        self.closed = True
        self._changed.set()
        for _, future in self._lookups.values():
            if not future.done():
                future.set_result(None)


_relays: dict[tuple[str, str], WeatherRelay] = {}
_active_relay: ContextVar[WeatherRelay | None] = ContextVar("weather_relay", default=None)
_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
_pending: dict[tuple, asyncio.Future] = {}


# Finds the exchange for one message or starts it. The number is limited, so unused ones cannot
# fill the memory. Each traveller can keep only a few unused ones, so nobody can take up the
# places of others.
def _relay_for(uid: str, request_id: str) -> WeatherRelay:
    key = (uid, request_id)
    if key not in _relays:
        idle = [item for item, relay in _relays.items() if item[0] == uid and not relay.turns]
        for old in idle[:max(0, len(idle) + 1 - _MAXIMUM_IDLE_RELAYS_PER_TRAVELLER)]:
            _relays.pop(old).close()
        if len(_relays) >= _MAXIMUM_RELAYS:
            cutoff = monotonic() - 180
            for old in [item for item, relay in _relays.items() if not relay.turns and relay.created_at < cutoff]:
                _relays.pop(old).close()
        if len(_relays) >= _MAXIMUM_RELAYS:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Please try again shortly.")
        _relays[key] = WeatherRelay(uid)
    return _relays[key]


# Makes weather available while one message is handled. Older apps that cannot load weather
# go without it, and so does a message for which no exchange is free.
@contextmanager
def weather_relay(uid: str, request_id: str, *, supported: bool) -> Iterator[None]:
    try:
        relay = _relay_for(uid, request_id) if supported else None
    except HTTPException:
        logger.warning("TRIP_LOGIC_WEATHER outcome=no_free_exchange")
        relay = None
    if relay is None:
        yield
        return
    relay.turns += 1
    token = _active_relay.set(relay)
    try:
        yield
    finally:
        _active_relay.reset(token)
        relay.turns -= 1
        if not relay.turns:
            relay.close()
            _relays.pop((uid, request_id), None)


# Makes weather lookups wait a moment while places are searched, so the phone gets them together.
@contextmanager
def searching_places() -> Iterator[None]:
    """Weather lookups wait a moment while this runs, so the phone gets them together."""
    if (relay := _active_relay.get()) is None:
        yield
        return
    relay.searches += 1
    try:
        yield
    finally:
        relay.searches -= 1


# Returns the hourly forecast from the memory or the phone. Neighbouring places share a lookup,
# because the weather model is much coarser than 0.01 degrees. The memory is separate for each
# traveller, because data from a phone is only trusted for its owner.
async def get_weather_forecast(
    *,
    latitude: float,
    longitude: float,
    visit_date: date,
    end_date: date | None = None,
) -> dict[str, Any]:
    validate_coordinates(latitude, longitude)
    last = end_date or visit_date
    _validate_dates(visit_date, last)

    relay = _active_relay.get()
    if relay is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Weather is loaded by the Trip Logic app, which is not connected.",
        )
    key = (relay.uid, round(latitude, 2), round(longitude, 2), visit_date, last)
    cached = _cache.get(key)
    if cached is not None and cached[0] > monotonic():
        return cached[1]
    pending_key = (id(relay), *key)
    if (task := _pending.get(pending_key)) is None:
        task = asyncio.ensure_future(relay.lookup(key[1], key[2], visit_date, last))
        _pending[pending_key] = task
        task.add_done_callback(lambda _: _pending.pop(pending_key, None))
    result = _clean_weather(await asyncio.shield(task), key[1], key[2], visit_date, last)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The phone could not load the weather.",
        )
    if len(_cache) >= _MAXIMUM_CACHED:
        now = monotonic()
        for old in [item for item, value in _cache.items() if value[0] <= now] or list(_cache)[:_MAXIMUM_CACHED // 4]:
            _cache.pop(old, None)
    _cache[key] = (monotonic() + _CACHE_SECONDS, result)
    return result


# Returns a plausible number, or None.
def _finite(value: Any) -> int | float | None:
    return value if is_number(value) and math.isfinite(value) and abs(value) < 1_000_000 else None


# Copies only known fields with valid values from the phone's data, because anything sent by a phone
# could be wrong.
def _clean_weather(payload: Any, latitude: float, longitude: float, first: date, last: date) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or payload.get("timezone") != "Asia/Colombo":
        return None
    hourly = payload.get("hourly")
    times = hourly.get("time") if isinstance(hourly, dict) else None
    if not isinstance(times, list):
        return None
    columns = {field: values for field in _HOURLY_FIELDS if isinstance(values := hourly.get(field), list)}
    hours = []
    for index, stamp in enumerate(times[: (FORECAST_DAYS_AHEAD + 1) * 24]):
        if (isinstance(stamp, str) and _LOCAL_TIME.fullmatch(stamp)
                and first.isoformat() <= stamp[:10] <= last.isoformat()):
            hours.append({"time": stamp, **{
                field: _finite(columns[field][index]) if index < len(columns.get(field, ())) else None
                for field in _HOURLY_FIELDS
            }})
    if not hours:
        return None
    current = payload.get("current")
    observed = current.get("time") if isinstance(current, dict) else None
    return {
        "latitude": latitude,
        "longitude": longitude,
        "timezone": "Asia/Colombo",
        "visitDate": first.isoformat(),
        "currentAtRequestTime": {
            "time": observed, **{field: _finite(current.get(field)) for field in _CURRENT_FIELDS},
        } if isinstance(observed, str) and _LOCAL_TIME.fullmatch(observed) else {},
        "hourly": hours,
    }


class WeatherRelayResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=8)
    weather: dict[str, Any] | None = None


class WeatherRelayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(alias="requestId", min_length=1, max_length=160)
    results: list[WeatherRelayResult] = Field(default_factory=list, max_length=60)


router = APIRouter(prefix="/weather", tags=["Weather"])


# Receives the weather the phone has loaded and answers with the next lookups. It returns the
# exchange as finished once the reply no longer needs weather.
@router.post("/relay")
async def relay_weather(
    request: WeatherRelayRequest,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> dict[str, Any]:
    """Accept weather the phone loaded, then wait for the turn's next lookups."""
    key = (current_user["uid"], request.request_id)
    if request.results and key not in _relays:
        return {"done": True, "lookups": []}
    relay = _relay_for(*key)
    for result in request.results:
        relay.resolve(result.id, result.weather)
    lookups = await relay.next_lookups()
    return {"done": relay.closed, "lookups": lookups}
