"""Hourly weather, looked up by the traveller's own phone.

The server never contacts the weather provider. While a chat turn runs it queues
the places and dates it needs, the app collects them from /weather/relay, loads
them itself and sends the numbers back. Everything received is untrusted: only
expected numbers and timestamps are kept, and they are used and cached for that
traveller alone.
"""
import asyncio
import math
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from time import monotonic
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.auth import get_current_user

SRI_LANKA_TIMEZONE = ZoneInfo("Asia/Colombo")
FORECAST_DAYS_AHEAD = 14

_CACHE_SECONDS = 1800
_MAXIMUM_CACHED = 256
_MAXIMUM_RELAYS = 500
_LOOKUP_SECONDS = 14.0
_POLL_SECONDS = 20.0
# Lookups for one reply start together, so a short pause lets the phone load
# them in one request.
_BATCH_SECONDS = 0.03

_HOURLY_FIELDS = (
    "temperature_2m", "apparent_temperature", "precipitation_probability", "precipitation",
    "rain", "showers", "weather_code", "cloud_cover", "visibility", "wind_speed_10m", "wind_gusts_10m",
)
_CURRENT_FIELDS = (
    "temperature_2m", "apparent_temperature", "precipitation", "rain", "showers",
    "weather_code", "cloud_cover", "wind_speed_10m", "wind_gusts_10m",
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


def forecast_conditions(codes: set[int]) -> list[str]:
    return [name for name, values in _CONDITIONS.items() if values & codes]


def _is_number(value: Any) -> bool:
    """Return true for integer and float values, excluding booleans."""
    return isinstance(value, (int, float)) and not isinstance(
        value,
        bool,
    )


def _validate_coordinates(
    latitude: float,
    longitude: float,
) -> None:
    if not _is_number(latitude):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Latitude must be a number.",
        )

    if not _is_number(longitude):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Longitude must be a number.",
        )

    if not -90 <= latitude <= 90:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Latitude must be between -90 and 90.",
        )

    if not -180 <= longitude <= 180:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Longitude must be between -180 and 180.",
        )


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
    """Lookups one chat turn is waiting for its own phone to load."""

    def __init__(self, uid: str) -> None:
        self.uid = uid
        self.turns = 0
        self.closed = False
        self.unreachable = False
        self.created_at = monotonic()
        self._lookups: dict[str, tuple[dict[str, Any], asyncio.Future]] = {}
        self._unsent: list[str] = []
        self._changed = asyncio.Event()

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
            # The phone is gone, so later lookups in this turn should not wait too.
            self.unreachable = True
            return None

    async def next_lookups(self) -> list[dict[str, Any]]:
        if not self._unsent and not self.closed:
            try:
                await asyncio.wait_for(self._changed.wait(), _POLL_SECONDS)
            except asyncio.TimeoutError:
                return []
        await asyncio.sleep(_BATCH_SECONDS)
        sent, self._unsent = self._unsent, []
        if not self.closed:
            self._changed.clear()
        return [self._lookups[lookup_id][0] for lookup_id in sent]

    def resolve(self, lookup_id: str, weather: dict[str, Any] | None) -> None:
        entry = self._lookups.get(lookup_id)
        if entry is not None and not entry[1].done():
            entry[1].set_result(weather)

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


def _relay_for(uid: str, request_id: str) -> WeatherRelay:
    key = (uid, request_id)
    if key not in _relays:
        if len(_relays) >= _MAXIMUM_RELAYS:
            cutoff = monotonic() - 180
            for old in [item for item, relay in _relays.items() if not relay.turns and relay.created_at < cutoff]:
                _relays.pop(old).close()
        if len(_relays) >= _MAXIMUM_RELAYS:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Please try again shortly.")
        _relays[key] = WeatherRelay(uid)
    return _relays[key]


@contextmanager
def weather_relay(uid: str, request_id: str, *, supported: bool) -> Iterator[None]:
    """Let this turn ask the phone that sent it for weather."""
    if not supported:
        yield
        return
    relay = _relay_for(uid, request_id)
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


async def get_weather_forecast(
    *,
    latitude: float,
    longitude: float,
    visit_date: date,
    end_date: date | None = None,
) -> dict[str, Any]:
    """Return hourly local weather for an inclusive, supported date range."""

    _validate_coordinates(latitude, longitude)
    last = end_date or visit_date
    _validate_dates(visit_date, last)

    relay = _active_relay.get()
    if relay is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Weather is loaded by the Trip Logic app, which is not connected.",
        )
    # The model grid is far coarser than 0.01 degrees, so neighbours share a lookup.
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


def _finite(value: Any) -> int | float | None:
    return value if _is_number(value) and math.isfinite(value) and abs(value) < 1_000_000 else None


def _clean_weather(payload: Any, latitude: float, longitude: float, first: date, last: date) -> dict[str, Any] | None:
    """Keep only the requested hours and the numbers this app understands."""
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
