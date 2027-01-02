"""Finds, checks and ranks recommended places."""

import asyncio
import math
import re
from datetime import datetime, time, timedelta
from typing import Any

from fastapi import HTTPException

from app.coordinates import is_number
from app.open_places import (
    MAXIMUM_SEARCH_RESULTS as PLACE_MAXIMUM_SEARCH_RESULTS,
    search_places,
    without_repeats,
)
from app.openrouteservice import (
    MAXIMUM_MATRIX_LOCATIONS, WHEELCHAIR_ROUTE_NOTICE, RouteSearchTooLargeError, get_route_matrix,
)
from app.recommendation_models import (
    PlaceFilter,
    RecommendationCategory,
    RecommendationRequest,
    SRI_LANKA_TIMEZONE,
)
from app.recommendation_preferences import evaluate_preferences, food_match, lacks_food_match, has_excluded_food_category, stay_match, unconfirmed_wishes_notice
from app.sri_lanka_boundary import is_supported_coordinate
from app.conversation_itinerary_timing import (
    STOP_BUFFER_SECONDS, leg_buffer_seconds, matrix_value, scheduled_travel_seconds, visit_duration,
)
from app.weather import WMO_CODES, forecast_conditions, get_weather_forecast, searching_places
from app.venue_accessibility import ACCESS_ORDER, AccessibilityAssessment, assess_venue_accessibility
from app.journeys import Journeys, load_journeys
from app.transport import ROUTE_BASIS, SPOKEN_MODES
from app.trip_constraints import constraint_access_needs, evaluate_constraints
from app.group_suitability import group_points, group_type_match
from app.recommendation_warnings import has_conflict, suitability_warnings
from app.supported_destinations import known_sights
from app.traveller_preferences import FACETS, card_facets

DEFAULT_RECOMMENDATION_RESULTS = 6
TOP_RECOMMENDATION_RESULTS = 3

MAXIMUM_ROUTE_MATRIX_CANDIDATES = MAXIMUM_MATRIX_LOCATIONS - 1

SEARCH_RADIUS_BY_TYPE = {
    "attraction": 25_000,
    "hotel": 20_000,
    "restaurant": 12_000,
}

DEFAULT_HOTEL_WEATHER_TIME = time(
    hour=15,
    minute=0,
)

OUTDOOR_KEYWORDS = {
    "adventure",
    "beach",
    "botanical",
    "camp",
    "garden",
    "hiking",
    "lake",
    "landmark",
    "mountain",
    "nature",
    "outdoor",
    "park",
    "river",
    "scenic",
    "trail",
    "viewpoint",
    "waterfall",
    "wildlife",
    "zoo",
}

INDOOR_KEYWORDS = {
    "aquarium",
    "art gallery",
    "cafe",
    "cinema",
    "gallery",
    "hotel",
    "library",
    "mall",
    "museum",
    "restaurant",
    "shopping",
    "spa",
    "theatre",
}

TRAVEL_PARTNER_KEYWORDS = {
    "soloTraveller": {
        "cafe",
        "gallery",
        "historic",
        "library",
        "museum",
        "park",
    },
    "couple": {
        "beach",
        "cafe",
        "garden",
        "restaurant",
        "scenic",
        "spa",
        "viewpoint",
    },
    "family": {
        "aquarium",
        "botanical",
        "family",
        "garden",
        "museum",
        "park",
        "wildlife",
        "zoo",
    },
    "friendsGroup": {
        "adventure",
        "bar",
        "beach",
        "cycling",
        "hiking",
        "nightlife",
        "park",
        "sports",
    },
    "seniorTravellers": set(),
}


# Returns a number, or None for anything else.
def _number_or_none(
    value: Any,
) -> float | None:
    if not is_number(value):
        return None

    return float(value)


# Collects the recorded and matched types of a place as one lower-case text for a keyword search.
def _candidate_category_text(
    candidate: dict[str, Any],
) -> str:
    category_names: list[str] = []

    for field in ("categories", "matchedCategories"):
        raw_categories = candidate.get(field)

        if isinstance(raw_categories, list):
            category_names.extend(
                category["name"]
                for category in raw_categories
                if isinstance(category, dict) and isinstance(category.get("name"), str)
            )

    return " ".join(name.strip().lower() for name in category_names if name.strip())


# Decides from its types whether a place is indoors, outdoors, both or unknown. The words of one
# search can cover several interests, so an attraction found for "museums and beaches" is judged by
# its own types first.
def _classify_place_environment(
    candidate: dict[str, Any],
    *,
    attraction: bool = False,
) -> str:
    if attraction and candidate.get("matchedCategories"):
        own = _classify_place_environment({"categories": candidate.get("categories")})
        if own != "neutral":
            return own

    category_text = _candidate_category_text(candidate)

    outdoor_match = any(keyword in category_text for keyword in OUTDOOR_KEYWORDS)

    indoor_match = any(keyword in category_text for keyword in INDOOR_KEYWORDS)

    if outdoor_match and not indoor_match:
        return "outdoor"

    if indoor_match and not outdoor_match:
        return "indoor"

    if outdoor_match:
        return "mixed"

    return "neutral"


# Returns the time that the forecast is needed for. Without a start time it uses the morning, or the
# current hour if the visit is today.
def _selected_visit_datetime(
    request: RecommendationRequest,
) -> datetime:
    if request.recommendation_type in {
        "attraction",
        "restaurant",
    }:
        if request.visit_date is None:
            raise ValueError("Visit date is unavailable.")

        if request.start_time is None:
            now = datetime.now(SRI_LANKA_TIMEZONE).replace(tzinfo=None)
            morning = datetime.combine(request.visit_date, time(9))
            hour = now.replace(minute=0, second=0, microsecond=0)
            return max(morning, hour) if request.visit_date == now.date() else morning

        return datetime.combine(
            request.visit_date,
            request.start_time,
        )

    if request.check_in_date is None:
        raise ValueError("Hotel check-in date is unavailable.")

    return datetime.combine(
        request.check_in_date,
        DEFAULT_HOTEL_WEATHER_TIME,
    )


# Returns how many minutes of weather matter. A visit without a set time covers the rest of the day
# until the evening.
def _visit_window_minutes(
    request: RecommendationRequest,
) -> int:
    if (
        request.recommendation_type
        in {
            "attraction",
            "restaurant",
        }
        and request.visit_duration_minutes is not None
    ):
        return request.visit_duration_minutes

    if (request.recommendation_type in {"attraction", "restaurant"}
            and request.visit_date is not None and request.start_time is None):
        evening = datetime.combine(request.visit_date, time(18))
        return max(60, int((evening - _selected_visit_datetime(request)).total_seconds() // 60))

    return 60


# Reads the time of a forecast entry, or returns None when it is damaged.
def _parse_hourly_time(
    value: Any,
) -> datetime | None:
    if not isinstance(value, str):
        return None

    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


# Finds the forecast entry closest to a time.
def _closest_weather_hour(
    hourly_data: list[dict[str, Any]],
    target_datetime: datetime,
) -> dict[str, Any] | None:
    closest_entry: dict[str, Any] | None = None
    closest_difference: float | None = None

    for entry in hourly_data:
        entry_datetime = _parse_hourly_time(entry.get("time"))

        if entry_datetime is None:
            continue

        difference = abs((entry_datetime - target_datetime).total_seconds())

        if closest_difference is None or difference < closest_difference:
            closest_difference = difference
            closest_entry = entry

    return closest_entry


# Returns the forecast for the visit. Short visits can lie between two entries, so the entry of the
# same hour is used then, but never one of another hour.
def _weather_entries_for_window(
    hourly_data: list[dict[str, Any]],
    *,
    start_datetime: datetime,
    duration_minutes: int,
) -> list[dict[str, Any]]:
    end_datetime = start_datetime + timedelta(
        minutes=duration_minutes,
    )

    selected_entries: list[dict[str, Any]] = []

    for entry in hourly_data:
        entry_datetime = _parse_hourly_time(entry.get("time"))

        if entry_datetime is None:
            continue

        if start_datetime <= entry_datetime <= end_datetime:
            selected_entries.append(entry)

    if selected_entries:
        return selected_entries

    closest_entry = _closest_weather_hour(
        hourly_data,
        start_datetime,
    )

    if (closest_entry is None or _parse_hourly_time(closest_entry.get("time"))
            != start_datetime.replace(minute=0, second=0, microsecond=0)):
        return []

    return [
        closest_entry,
    ]


# Collects the numbers recorded in one field.
def _field_values(
    entries: list[dict[str, Any]],
    field_name: str,
) -> list[float]:
    return [
        float(value) for entry in entries if is_number(value := entry.get(field_name))
    ]


# Returns the highest value of a field and ignores missing ones.
def _maximum_value(
    entries: list[dict[str, Any]],
    field_name: str,
) -> float | None:
    values = _field_values(entries, field_name)
    return max(values) if values else None


# Returns the lowest value of a field and ignores missing ones.
def _minimum_value(
    entries: list[dict[str, Any]],
    field_name: str,
) -> float | None:
    values = _field_values(entries, field_name)
    return min(values) if values else None


# Returns the average of a field and ignores missing values.
def _average_value(
    entries: list[dict[str, Any]],
    field_name: str,
) -> float | None:
    values = _field_values(entries, field_name)
    return sum(values) / len(values) if values else None


# Adds up a field and ignores missing values.
def _sum_values(
    entries: list[dict[str, Any]],
    field_name: str,
) -> float | None:
    values = _field_values(entries, field_name)
    return sum(values) if values else None


# Sums up the forecast for the visit. Returns None when there is no usable data.
def _build_weather_summary(
    forecast: dict[str, Any] | None,
    request: RecommendationRequest,
) -> dict[str, Any] | None:
    if not isinstance(forecast, dict):
        return None

    raw_hourly = forecast.get("hourly")

    if not isinstance(raw_hourly, list):
        return None

    hourly_data = [entry for entry in raw_hourly if isinstance(entry, dict)]

    if not hourly_data:
        return None

    start_datetime = _selected_visit_datetime(request)

    duration_minutes = _visit_window_minutes(request)

    selected_entries = _weather_entries_for_window(
        hourly_data,
        start_datetime=start_datetime,
        duration_minutes=duration_minutes,
    )

    if not selected_entries:
        return None

    weather_codes = sorted(
        {
            int(weather_code)
            for entry in selected_entries
            if is_number(weather_code := entry.get("weather_code")) and weather_code in WMO_CODES
        }
    )

    return {
        "available": True,
        "startDateTime": (start_datetime.isoformat()),
        "durationMinutes": duration_minutes,
        "temperatureAverageC": (
            _average_value(
                selected_entries,
                "temperature_2m",
            )
        ),
        "apparentTemperatureAverageC": (
            _average_value(
                selected_entries,
                "apparent_temperature",
            )
        ),
        "precipitationProbabilityMax": (
            _maximum_value(
                selected_entries,
                "precipitation_probability",
            )
        ),
        "precipitationTotalMm": (
            _sum_values(
                selected_entries,
                "precipitation",
            )
        ),
        "rainTotalMm": _sum_values(
            selected_entries,
            "rain",
        ),
        "showersTotalMm": _sum_values(
            selected_entries,
            "showers",
        ),
        "windSpeedMaxKmh": (
            _maximum_value(
                selected_entries,
                "wind_speed_10m",
            )
        ),
        "windGustsMaxKmh": (
            _maximum_value(
                selected_entries,
                "wind_gusts_10m",
            )
        ),
        "visibilityMinMeters": (
            _minimum_value(
                selected_entries,
                "visibility",
            )
        ),
        "weatherCodes": weather_codes,
        "conditions": forecast_conditions(set(weather_codes)),
    }


# Rates the weather as low, moderate or high risk by rain, wind, visibility and thunderstorms.
# Without data the risk is unknown, not low.
def _weather_risk_level(
    weather_summary: dict[str, Any] | None,
) -> str:
    if weather_summary is None:
        return "unknown"

    precipitation_probability = _number_or_none(
        weather_summary.get("precipitationProbabilityMax")
    )

    precipitation_total = _number_or_none(weather_summary.get("precipitationTotalMm"))

    wind_speed = _number_or_none(weather_summary.get("windSpeedMaxKmh"))

    wind_gusts = _number_or_none(weather_summary.get("windGustsMaxKmh"))

    visibility = _number_or_none(weather_summary.get("visibilityMinMeters"))

    raw_codes = weather_summary.get("weatherCodes")

    weather_codes = raw_codes if isinstance(raw_codes, list) else []

    severe_weather_code = any(
        is_number(code) and int(code) >= 95 for code in weather_codes
    )

    heavy_rain_code = any(
        is_number(code)
        and int(code)
        in {
            65,
            67,
            75,
            77,
            82,
            86,
        }
        for code in weather_codes
    )

    if (
        severe_weather_code
        or heavy_rain_code
        or (precipitation_probability is not None and precipitation_probability >= 75)
        or (precipitation_total is not None and precipitation_total >= 3)
        or (wind_gusts is not None and wind_gusts >= 50)
        or (visibility is not None and visibility < 2500)
    ):
        return "high"

    rainy_weather_code = any(
        is_number(code)
        and int(code)
        in {
            51,
            53,
            55,
            56,
            57,
            61,
            63,
            66,
            71,
            73,
            80,
            81,
            85,
        }
        for code in weather_codes
    )

    if (
        rainy_weather_code
        or (precipitation_probability is not None and precipitation_probability >= 45)
        or (precipitation_total is not None and precipitation_total >= 0.5)
        or (wind_speed is not None and wind_speed >= 30)
        or (wind_gusts is not None and wind_gusts >= 40)
        or (visibility is not None and visibility < 7000)
    ):
        return "moderate"

    return "low"


# Rates how well the weather suits the place. Rain counts most outdoors, and an unknown forecast is
# never shown as good.
def _assess_weather_suitability(
    candidate: dict[str, Any],
    weather_summary: dict[str, Any] | None,
    *,
    attraction: bool = False,
) -> dict[str, Any]:
    environment = _classify_place_environment(candidate, attraction=attraction)

    risk_level = _weather_risk_level(weather_summary)

    if risk_level == "unknown":
        return {
            "status": "unknown",
            "environment": environment,
            "riskLevel": risk_level,
            "score": 10.0,
            "message": ("Weather information is currently " "unavailable."),
        }

    if environment == "outdoor":
        if risk_level == "high":
            return {
                "status": "unsuitable",
                "environment": environment,
                "riskLevel": risk_level,
                "score": 0.0,
                "message": (
                    "Poor weather may significantly " "affect this outdoor visit."
                ),
            }

        if risk_level == "moderate":
            return {
                "status": "warning",
                "environment": environment,
                "riskLevel": risk_level,
                "score": 9.0,
                "message": (
                    "Rain, wind, or reduced visibility "
                    "may affect this outdoor visit."
                ),
            }

        return {
            "status": "suitable",
            "environment": environment,
            "riskLevel": risk_level,
            "score": 20.0,
            "message": ("The forecast is suitable for this " "outdoor visit."),
        }

    if environment == "indoor":
        if risk_level == "high":
            return {
                "status": "warning",
                "environment": environment,
                "riskLevel": risk_level,
                "score": 14.0,
                "message": (
                    "The place is mainly indoors, "
                    "but travelling conditions may be poor."
                ),
            }

        return {
            "status": "suitable",
            "environment": environment,
            "riskLevel": risk_level,
            "score": (20.0 if risk_level == "low" else 18.0),
            "message": (
                "The indoor setting reduces the " "effect of the forecast conditions."
            ),
        }

    if risk_level == "high":
        return {
            "status": "warning",
            "environment": environment,
            "riskLevel": risk_level,
            "score": 8.0,
            "message": ("Weather may affect travel or parts " "of the visit."),
        }

    if risk_level == "moderate":
        return {
            "status": "warning",
            "environment": environment,
            "riskLevel": risk_level,
            "score": 14.0,
            "message": ("Some rain or wind is possible " "during the visit."),
        }

    return {
        "status": "suitable",
        "environment": environment,
        "riskLevel": risk_level,
        "score": 18.0,
        "message": ("No major weather issue is expected " "for the visit."),
    }


# Gives a small bonus to places that often suit this type of traveller.
def _partner_score(
    candidate: dict[str, Any],
    travel_partner: str | None,
) -> tuple[float, bool]:
    if travel_partner is None:
        return 0.0, False

    category_text = _candidate_category_text(candidate)

    partner_keywords = TRAVEL_PARTNER_KEYWORDS.get(
        travel_partner,
        set(),
    )

    matched = any(keyword in category_text for keyword in partner_keywords)

    if matched:
        return 10.0, True

    return 6.0, False


# Uses the traveller's group only where the data says something about it. A planned meeting can make
# a meeting venue relevant. Otherwise a sight gets points if its recorded type suits the group, it is
# known locally and no stated access need is unconfirmed.
def _conversation_party_evidence(
    candidate: dict[str, Any], request: RecommendationRequest, accessibility: AccessibilityAssessment | None,
    locally_known: bool,
) -> tuple[float, str]:
    description, ages = request.party_context or (None, ())
    if not (description or ages or request.travel_partner):
        return 0.0, ""

    categories = candidate.get("categories")
    meeting_category = None
    if description and re.search(r"\b(?:conference|convention|business meetings?|corporate meetings?)\b", description, re.I):
        meeting_category = next((
            category["name"] for category in (categories if isinstance(categories, list) else [])
            if isinstance(category, dict) and str(category.get("name", "")).casefold()
            in {"conference center", "convention center", "meeting room"}
        ), None)
    group_type = None
    if locally_known and (accessibility is None or accessibility.status == "supported"):
        group_type = group_type_match(candidate, request.recommendation_type, request.travel_partner, description, ages)
    score = 0.0
    reasons = []
    if group_type:
        score = group_points(request)
        reasons.append(f"The place is listed as {group_type}, a type that often suits your group.")
    if meeting_category:
        score = 4.0
        reasons.append(f"The provider lists {meeting_category} as a category relevant to your stated meeting plans.")
    if ages:
        reasons.append("Suitability for the supplied ages is unverified.")
    elif description or request.travel_partner:
        reasons.append("Suitability for your group composition is unverified.")
    return score, " ".join(reasons)


# Scores a place by its journey, with more points for shorter ones. A wheelchair journey without a
# route or a visit that does not fit gets none.
def _route_score(
    *,
    route: dict[str, Any],
) -> float:
    if route.get("wheelchairRoute") and route.get("available") is not True:
        return 0.0
    if route.get("timeFeasible") is False and route.get("plannedVisitSeconds") is not None:
        return 0.0
    duration_seconds = _number_or_none(route.get("durationSeconds"))

    distance_meters = _number_or_none(route.get("distanceMeters"))

    if duration_seconds is not None:
        duration_minutes = duration_seconds / 60

        return max(
            0.0,
            30.0
            * (
                1.0
                - min(
                    duration_minutes,
                    180.0,
                )
                / 180.0
            ),
        )

    if distance_meters is not None:
        distance_kilometres = distance_meters / 1000

        return max(
            0.0,
            20.0
            * (
                1.0
                - min(
                    distance_kilometres,
                    80.0,
                )
                / 80.0
            ),
        )

    return 5.0


# Scores how many of the wanted types a place matches.
def _category_score(
    candidate: dict[str, Any],
) -> float:
    raw_matched_categories = candidate.get("matchedCategories")

    if not isinstance(
        raw_matched_categories,
        list,
    ):
        return 25.0

    match_count = len(raw_matched_categories)

    return min(
        35.0,
        25.0 + match_count * 5.0,
    )


# Gives a few points to places near the top of the search results.
def _search_rank_score(
    candidate: dict[str, Any],
) -> float:
    raw_search_position = candidate.get("bestSearchPosition")

    if not isinstance(
        raw_search_position,
        int,
    ):
        return 1.0

    denominator = max(
        1,
        DEFAULT_RECOMMENDATION_RESULTS - 1,
    )

    return max(
        0.0,
        5.0
        * (
            1.0
            - min(
                raw_search_position,
                denominator,
            )
            / denominator
        ),
    )


# Tells whether a forecast contains any real measurement.
def _forecast_evidence(weather: object) -> bool:
    if not isinstance(weather, dict):
        return False
    measurements = (
        "precipitationProbabilityMax", "precipitationTotalMm",
        "windSpeedMaxKmh", "windGustsMaxKmh", "visibilityMinMeters",
    )
    codes = weather.get("weatherCodes")
    return any(_nonnegative_finite(weather.get(key)) for key in measurements) or (
        isinstance(codes, list) and any(_nonnegative_finite(code) for code in codes)
    )


# Tells whether a value is a real number of zero or more.
def _nonnegative_finite(value: Any) -> bool:
    return is_number(value) and math.isfinite(value) and value >= 0


# Tells whether the date of the visit or stay is known.
def _has_visit_date(request: RecommendationRequest) -> bool:
    return (request.check_in_date if request.recommendation_type == "hotel" else request.visit_date) is not None


# Writes one sentence about the weather and says when there is no date or forecast yet.
def _weather_evidence_message(
    weather: object, assessment: dict[str, Any], request: RecommendationRequest | None = None,
) -> str:
    if not _forecast_evidence(weather):
        if request is not None and not _has_visit_date(request):
            return "Choose a visit date to see the forecast."
        return "There's no forecast for this visit yet."
    if assessment.get("riskLevel") in {"moderate", "high"}:
        return "The weather may affect this visit."
    return "The forecast looks fine for this visit."


# Writes minutes for a sentence and never shows zero.
def _minutes_text(minutes: float) -> str:
    rounded = max(1, round(minutes))
    return f"about {rounded} minute{'' if rounded == 1 else 's'}"


# Explains why a place is recommended and names everything that could not be checked.
def _build_explanation(
    *,
    candidate: dict[str, Any],
    request: RecommendationRequest,
    route: dict[str, Any],
    weather_assessment: dict[str, Any],
    partner_match: bool,
    accessibility: AccessibilityAssessment | None = None,
) -> str:
    explanation_parts: list[str] = []

    if request.restaurant_dietary_requirements or request.restaurant_food_avoidances:
        explanation_parts.append("The map data can't confirm dietary suitability or allergy safety, so check with the restaurant.")

    if accessibility is not None:
        explanation_parts.append(accessibility.explanation())
    if request.route_mode == "wheelchair":
        if route.get("available") is not True:
            explanation_parts.append("A wheelchair route estimate is unavailable for this journey.")
        elif accessibility is not None and accessibility.status != "unknown":
            explanation_parts.append(
                "OpenRouteService estimated the journey using its wheelchair profile. "
                "This estimate does not verify the conditions along the route or at the venue."
            )
        else:
            explanation_parts.append(WHEELCHAIR_ROUTE_NOTICE)

    duration_seconds = _number_or_none(route.get("durationSeconds"))

    if route.get("available") is True and duration_seconds is not None and _nonnegative_finite(duration_seconds):
        duration_minutes = duration_seconds / 60
        walked = route.get("suggestedMode") == "walking"
        travelling = SPOKEN_MODES["walking" if walked else request.route_mode]

        if request.recommendation_type == "hotel":
            explanation_parts.append(
                (
                    f"The trip takes {_minutes_text(duration_minutes)} "
                    f"one way {travelling}."
                )
            )
        elif route.get("endpointName"):
            explanation_parts.append(
                f"The trip takes {_minutes_text(duration_minutes)} via this stop "
                f"to {route['endpointName']}."
            )
        else:
            explanation_parts.append(
                "The round trip takes "
                f"{_minutes_text(duration_minutes)} "
                f"{travelling}."
            )
        if walked:
            explanation_parts.append("That is quicker than waiting for a bus.")
        elif basis := ROUTE_BASIS.get(request.travel_mode):
            explanation_parts.append(basis)

    remaining_visit_minutes = _number_or_none(route.get("remainingVisitMinutes"))

    if request.conversation_timing is not None and request.conversation_timing[0] is not None:
        feasible = route.get("timeFeasible")
        if feasible is None:
            explanation_parts.append("Travel evidence for the full route is unavailable, so time feasibility is unknown.")
        else:
            visit = route["plannedVisitSeconds"] / 60
            duration_label = "your" if route["visitDurationSource"] == "traveller" else "an estimated"
            explanation_parts.append(
                f"With {duration_label} {visit:g}-minute visit and extra time for delays, "
                + (f"this stop {'should fit' if request.travel_mode in ROUTE_BASIS else 'fits'} the supplied time allowance." if feasible
                   else "this stop exceeds the supplied time allowance.")
            )
    elif (
        request.recommendation_type
        in {
            "attraction",
            "restaurant",
        }
        and route.get("available") is True
        and _nonnegative_finite(duration_seconds)
        and _nonnegative_finite(remaining_visit_minutes)
    ):
        explanation_parts.append(
            "Within the supplied time window, "
            f"about {remaining_visit_minutes:.0f} "
            "minutes remain after estimated travel."
        )

    explanation_parts.append(_weather_evidence_message(candidate.get("weather"), weather_assessment, request))

    if partner_match:
        explanation_parts.append(
            "The ranking uses a category-based estimate for your traveller type. "
            "Individual suitability has not been verified."
        )

    return " ".join(explanation_parts)


# Returns the searches of a request, using the types chosen by the backend if there are any.
def _provider_searches(
    request: RecommendationRequest,
) -> tuple[tuple[PlaceFilter, RecommendationCategory], ...]:
    if request.provider_filters:
        return tuple(
            (
                provider_filter,
                RecommendationCategory(
                    name=(
                        request.categories[0].name
                        if request.recommendation_type == "restaurant"
                        else (
                            provider_filter.query
                            or request.categories[0].name
                        )
                    )
                ),
            )
            for provider_filter in request.provider_filters
        )

    return tuple(
        (
            PlaceFilter(
                query=category.name,
                categoryIds=((category.id,) if category.id is not None else ()),
            ),
            category,
        )
        for category in request.categories
    )


# Records which search found a place.
def _provider_match(
    provider_filter: PlaceFilter,
    category: RecommendationCategory,
) -> dict[str, Any]:
    match: dict[str, Any] = {
        "id": category.id,
        "name": category.name,
    }

    if provider_filter.provenance_key is not None:
        match["providerFilterKey"] = provider_filter.provenance_key

    return match


# Shares the number of results between the searches, so none of them uses up all the places.
def _provider_search_result_limit(provider_search_count: int) -> int:
    if provider_search_count < 1:
        return 1

    fair_share = (
        MAXIMUM_ROUTE_MATRIX_CANDIDATES + provider_search_count - 1
    ) // provider_search_count

    return min(
        fair_share,
        PLACE_MAXIMUM_SEARCH_RESULTS,
    )


# Tells whether the traveller named no particular kind of attraction.
def _uses_generic_attraction_discovery(
    provider_searches: tuple[
        tuple[PlaceFilter, RecommendationCategory],
        ...,
    ],
) -> bool:
    return bool(provider_searches) and all(
        provider_filter.provenance_key is not None
        and provider_filter.provenance_key.startswith("generic:")
        for provider_filter, _ in provider_searches
    )


# Takes places from each search in turn, so every interest is represented.
def _fair_candidate_ids(
    search_place_ids: list[list[str]],
) -> list[str]:
    candidate_ids: list[str] = []
    selected_ids: set[str] = set()
    maximum_search_size = max(
        (len(place_ids) for place_ids in search_place_ids),
        default=0,
    )

    for position in range(maximum_search_size):
        for place_ids in search_place_ids:
            if position >= len(place_ids):
                continue

            place_id = place_ids[position]

            if place_id in selected_ids:
                continue

            selected_ids.add(place_id)
            candidate_ids.append(place_id)

    return candidate_ids


# Collects suitable places from all searches and removes wrong records and repeats. Equal searches,
# which can differ only in their words and types, are sent once. Some searches may fail as long as
# another one finds places.
async def _collect_candidates(
    request: RecommendationRequest, *, any_town: bool = False,
) -> list[dict[str, Any]]:
    radius = SEARCH_RADIUS_BY_TYPE[request.recommendation_type]
    provider_searches = _provider_searches(request)
    provider_result_limit = _provider_search_result_limit(len(provider_searches))
    locality_name = None if any_town else request.location.locality_name
    near = None

    if locality_name is not None:
        near = (
            f"{locality_name}, Sri Lanka"
            if request.location.country_code == "LK"
            else locality_name
        )

    unique_provider_filters: list[PlaceFilter] = []
    unique_search_index_by_identity: dict[tuple[Any, ...], int] = {}
    logical_to_unique_search_indexes: list[int] = []

    for provider_filter, _ in provider_searches:
        search_identity = (provider_filter.query, tuple(sorted(provider_filter.category_ids)))
        unique_search_index = unique_search_index_by_identity.get(search_identity)

        if unique_search_index is None:
            unique_search_index = len(unique_provider_filters)
            unique_search_index_by_identity[search_identity] = unique_search_index
            unique_provider_filters.append(provider_filter)

        logical_to_unique_search_indexes.append(unique_search_index)

    by_interest = request.recommendation_type == "attraction"
    unique_search_results = await asyncio.gather(
        *(
            search_places(
                query=provider_filter.query,
                latitude=request.location.latitude,
                longitude=request.location.longitude,
                category_ids=(
                    list(provider_filter.category_ids)
                    if provider_filter.category_ids
                    else None
                ),
                radius=radius,
                limit=provider_result_limit,
                **({"sort": "INTEREST", "known_for": known_sights(request.location.latitude, request.location.longitude)}
                   if by_interest and provider_filter.category_ids else {"sort": "RELEVANCE"}),
                **({"near": near} if near is not None else {}),
            )
            for provider_filter in unique_provider_filters
        ),
        return_exceptions=True,
    )

    search_results = [
        unique_search_results[unique_search_index]
        for unique_search_index in logical_to_unique_search_indexes
    ]

    candidates_by_id: dict[
        str,
        dict[str, Any],
    ] = {}

    matched_search_indexes_by_place_id: dict[str, set[int]] = {}

    search_place_ids: list[list[str]] = [
        [] for _ in provider_searches
    ]

    search_errors: list[Exception] = []
    excluded_place_ids: set[str] = set()

    for search_index, ((provider_filter, category), result) in enumerate(
        zip(
            provider_searches,
            search_results,
            strict=True,
        )
    ):
        if isinstance(result, HTTPException):
            search_errors.append(result)
            continue

        if isinstance(result, BaseException):
            raise result

        for position, raw_place in enumerate(result):
            if not isinstance(raw_place, dict):
                continue

            place_id = raw_place.get("id")

            if not isinstance(place_id, str) or not place_id.strip():
                continue

            if has_excluded_food_category(request, raw_place):
                excluded_place_ids.add(place_id)
                continue

            if place_id not in search_place_ids[search_index]:
                search_place_ids[search_index].append(place_id)

            existing_candidate = candidates_by_id.get(place_id)

            if existing_candidate is None:
                candidate = dict(raw_place)

                candidate["matchedCategories"] = [
                    _provider_match(provider_filter, category)
                ]

                candidate["bestSearchPosition"] = position

                candidates_by_id[place_id] = candidate
                matched_search_indexes_by_place_id[place_id] = {search_index}

                continue

            raw_matched_categories = existing_candidate.get("matchedCategories")

            if not isinstance(
                raw_matched_categories,
                list,
            ):
                raw_matched_categories = []

                existing_candidate["matchedCategories"] = raw_matched_categories

            matched_search_indexes = matched_search_indexes_by_place_id.setdefault(
                place_id,
                set(),
            )

            if search_index not in matched_search_indexes:
                provider_match = _provider_match(provider_filter, category)

                if provider_match not in raw_matched_categories:
                    raw_matched_categories.append(provider_match)

                matched_search_indexes.add(search_index)

            current_position = existing_candidate.get("bestSearchPosition")

            if (
                not isinstance(
                    current_position,
                    int,
                )
                or position < current_position
            ):
                existing_candidate["bestSearchPosition"] = position

    if _uses_generic_attraction_discovery(provider_searches):
        candidates = [
            candidates_by_id[place_id]
            for place_id in _fair_candidate_ids(search_place_ids)
        ]
    else:
        candidates = list(candidates_by_id.values())

        candidates.sort(
            key=lambda candidate: (
                candidate.get(
                    "bestSearchPosition",
                    PLACE_MAXIMUM_SEARCH_RESULTS,
                ),
                candidate.get("name", ""),
            )
        )

    if candidates:
        return without_repeats([
            candidate for candidate in candidates if candidate["id"] not in excluded_place_ids
        ], request.recommendation_type)[:MAXIMUM_ROUTE_MATRIX_CANDIDATES]

    if search_errors:
        first_error = search_errors[0]

        if isinstance(
            first_error,
            HTTPException,
        ):
            raise first_error

    return []


# Adds the journey to every place. Only the journeys that are needed are requested, because a full
# wheelchair table can exceed the provider's limits.
async def _load_route_information(
    request: RecommendationRequest,
    candidates: list[dict[str, Any]],
) -> None:
    if not candidates:
        return

    route_origin = request.route_origin
    on_wheels = request.route_mode == "wheelchair"
    wheelchair = {"wheelchairRoute": True} if on_wheels else {}

    if route_origin is None or request.travel_mode is None:
        for candidate in candidates:
            candidate["route"] = {
                "available": False,
                "travelMode": request.travel_mode,
                **wheelchair,
                "outboundDurationSeconds": None,
                "returnDurationSeconds": None,
                "roundTripDurationSeconds": None,
                "durationSeconds": None,
                "durationMinutes": None,
                "outboundDistanceMeters": None,
                "returnDistanceMeters": None,
                "roundTripDistanceMeters": None,
                "distanceMeters": None,
                "distanceKilometres": None,
                "availableTimeMinutes": None,
                "remainingVisitMinutes": None,
                "timeFeasible": None,
                "totalPlannedMinutes": None,
            }

        return

    route_locations = [
        (
            route_origin.latitude,
            route_origin.longitude,
        )
    ]

    routable_candidates: list[tuple[dict[str, Any], int]] = []

    for candidate in candidates:
        latitude = candidate.get("latitude")
        longitude = candidate.get("longitude")

        if (
            not is_number(latitude) or not is_number(longitude)
            or (on_wheels and not is_supported_coordinate(latitude, longitude))
        ):
            candidate["route"] = {
                "available": False,
                "travelMode": request.travel_mode,
                **wheelchair,
                "outboundDurationSeconds": None,
                "returnDurationSeconds": None,
                "roundTripDurationSeconds": None,
                "durationSeconds": None,
                "durationMinutes": None,
                "outboundDistanceMeters": None,
                "returnDistanceMeters": None,
                "roundTripDistanceMeters": None,
                "distanceMeters": None,
                "distanceKilometres": None,
                "totalPlannedMinutes": None,
            }
            continue

        route_locations.append(
            (
                float(latitude),
                float(longitude),
            )
        )

        routable_candidates.append(
            (
                candidate,
                len(route_locations) - 1,
            )
        )

    if not routable_candidates:
        return

    timing = request.conversation_timing
    endpoint = timing[1] if timing is not None else None
    final_index = 0
    overflow = None
    if endpoint is not None and (endpoint.latitude, endpoint.longitude) != route_locations[0]:
        if len(route_locations) == MAXIMUM_MATRIX_LOCATIONS:
            overflow, _ = routable_candidates.pop()
            route_locations.pop()
        final_index = len(route_locations)
        route_locations.append((endpoint.latitude, endpoint.longitude))

    try:
        journeys = await load_journeys(route_locations, request.route_mode, request.walk_rule)
    except HTTPException as error:
        journeys = None
        if (on_wheels and len(routable_candidates) > 4
                and any(item.kind in {"travelTimeLimit", "travelDistanceLimit"} for item in request.custom_constraints)
                and isinstance(error, RouteSearchTooLargeError)):
            journeys = await _wheelchair_constraint_legs(route_locations, routable_candidates, final_index)
    if journeys is None:
        for candidate in candidates:
            fallback_distance = (
                None if on_wheels
                else _number_or_none(candidate.get("distanceMeters"))
            )

            if final_index:
                journey_distance = None
                fallback_distance = None
            elif request.recommendation_type == "hotel":
                journey_distance = fallback_distance
            else:
                journey_distance = (
                    fallback_distance * 2 if fallback_distance is not None else None
                )

            candidate["route"] = {
                "available": False,
                "travelMode": request.travel_mode,
                **wheelchair,
                "outboundDurationSeconds": None,
                "returnDurationSeconds": None,
                "roundTripDurationSeconds": None,
                "durationSeconds": None,
                "durationMinutes": None,
                "outboundDistanceMeters": fallback_distance,
                "returnDistanceMeters": None,
                "roundTripDistanceMeters": None,
                "distanceMeters": journey_distance,
                "distanceKilometres": (
                    journey_distance / 1000 if journey_distance is not None else None
                ),
                "totalPlannedMinutes": None,
            }

        return

    durations = journeys.durations if isinstance(journeys.durations, list) else []
    distances = journeys.distances if isinstance(journeys.distances, list) else []

    for candidate, matrix_index in routable_candidates:
        there, back = (0, matrix_index), (matrix_index, final_index)
        walked = there in journeys.walks and (request.recommendation_type == "hotel" or back in journeys.walks)
        outbound_duration = matrix_value(durations, 0, matrix_index)
        return_duration = matrix_value(durations, matrix_index, final_index)
        outbound_distance = matrix_value(distances, 0, matrix_index)
        return_distance = matrix_value(distances, matrix_index, final_index)

        if walked:
            outbound_duration, outbound_distance = journeys.walks[there]
            return_duration, return_distance = journeys.walks.get(back, (return_duration, return_distance))

        round_trip_duration = (
            outbound_duration + return_duration
            if outbound_duration is not None and return_duration is not None
            else None
        )

        round_trip_distance = (
            outbound_distance + return_distance
            if outbound_distance is not None and return_distance is not None
            else None
        )

        if request.recommendation_type == "hotel":
            journey_duration = outbound_duration
            journey_distance = outbound_distance
        else:
            journey_duration = round_trip_duration
            journey_distance = round_trip_distance

        available_time_minutes = None
        remaining_visit_minutes = None
        time_feasible = None
        total_planned_minutes = None

        if (
            request.recommendation_type
            in {
                "attraction",
                "restaurant",
            }
            and request.visit_duration_minutes is not None
        ):
            available_time_minutes = float(request.visit_duration_minutes)
            total_planned_minutes = available_time_minutes

            if journey_duration is not None:
                journey_minutes = journey_duration / 60

                remaining_visit_minutes = max(
                    0.0,
                    available_time_minutes - journey_minutes,
                )

                time_feasible = remaining_visit_minutes > 0

        candidate["route"] = {
            "available": (
                journey_duration is not None and journey_distance is not None
            ),
            "directedEstimateSource": "OpenRouteService",
            "originName": route_origin.display_name,
            "travelMode": request.travel_mode,
            **wheelchair,
            **({"suggestedMode": "walking"} if walked else {}),
            "outboundDurationSeconds": outbound_duration,
            "returnDurationSeconds": return_duration,
            "roundTripDurationSeconds": round_trip_duration if final_index == 0 else None,
            "endpointName": endpoint.display_name if final_index and endpoint is not None else None,
            "durationSeconds": journey_duration,
            "durationMinutes": (
                journey_duration / 60 if journey_duration is not None else None
            ),
            "outboundDistanceMeters": outbound_distance,
            "returnDistanceMeters": return_distance,
            "roundTripDistanceMeters": round_trip_distance if final_index == 0 else None,
            "distanceMeters": journey_distance,
            "distanceKilometres": (
                journey_distance / 1000 if journey_distance is not None else None
            ),
            "availableTimeMinutes": (available_time_minutes),
            "remainingVisitMinutes": (remaining_visit_minutes),
            "timeFeasible": time_feasible,
            "totalPlannedMinutes": total_planned_minutes,
        }
        if timing is not None and timing[0] is not None:
            _assess_conversation_time(candidate, request, timing[0], timing[2], outbound_duration, return_duration)

    if overflow is not None:
        await _load_route_information(request, [overflow])


# Loads wheelchair journeys in groups of four, because the provider allows only small searches. A
# failed group leaves its places without a route.
async def _wheelchair_constraint_legs(locations, candidates, endpoint: int) -> Journeys:
    results = {metric: [[None] * len(locations) for _ in locations]
               for metric in ("durationsSeconds", "distancesMeters")}
    candidate_indexes = [index for _, index in candidates]
    for start in range(0, len(candidate_indexes), 4):
        indexes = [0, *candidate_indexes[start:start + 4]]
        if endpoint:
            indexes.append(endpoint)
        try:
            response = await get_route_matrix(locations=[locations[index] for index in indexes],
                                              travel_mode="wheelchair")
        except HTTPException:
            continue
        local_end = len(indexes) - 1 if endpoint else 0
        for metric, target in results.items():
            values = response.get(metric)
            if not isinstance(values, list):
                continue
            for local_index, index in enumerate(indexes[1:local_end] if endpoint else indexes[1:], 1):
                target[0][index] = matrix_value(values, 0, local_index)
                target[index][endpoint] = matrix_value(values, local_index, local_end)
    return Journeys(results["durationsSeconds"], results["distancesMeters"])


# Works out whether the visit fits the traveller's time with both journeys and extra
# time for delays.
def _assess_conversation_time(candidate, request, allowance, preferences, outbound, final):
    route = candidate["route"]
    route["availableTimeMinutes"] = allowance / 60
    if outbound is None or final is None:
        return
    categories = [
        category["name"] for category in candidate.get("categories", [])
        if isinstance(category, dict) and isinstance(category.get("name"), str)
    ]
    visit = visit_duration(request.recommendation_type, preferences, categories)
    reserved = leg_buffer_seconds(outbound) + leg_buffer_seconds(final) + STOP_BUFFER_SECONDS
    remaining = allowance - scheduled_travel_seconds(outbound) - scheduled_travel_seconds(final) - reserved
    chosen = min(visit.target, max(visit.minimum, remaining))
    route.update(
        remainingVisitMinutes=max(0, remaining) / 60,
        timeFeasible=remaining >= visit.minimum,
        totalPlannedMinutes=(allowance - remaining + chosen) / 60,
        plannedVisitSeconds=chosen,
        reservedBufferSeconds=reserved,
        visitDurationSource="traveller" if visit.supplied else "estimate",
    )


# Loads the forecast for one point. Without a date or an answer, the place simply has none.
async def _load_weather_summary_for_coordinates(
    request: RecommendationRequest,
    *,
    latitude: float,
    longitude: float,
) -> dict[str, Any] | None:
    if (
        request.recommendation_type == "hotel"
        and request.check_in_date is None
    ):
        return None

    if (
        request.recommendation_type in {"attraction", "restaurant"}
        and request.visit_date is None
    ):
        return None

    selected_datetime = _selected_visit_datetime(request)

    try:
        forecast = await get_weather_forecast(
            latitude=latitude,
            longitude=longitude,
            visit_date=selected_datetime.date(),
        )
    except HTTPException:
        return None

    return _build_weather_summary(
        forecast,
        request,
    )


# Loads the forecast of all places at the same time.
async def _load_candidate_weather_information(
    request: RecommendationRequest,
    candidates: list[dict[str, Any]],
) -> None:
    weather_tasks = []
    weather_candidates = []

    for candidate in candidates:
        latitude = candidate.get("latitude")
        longitude = candidate.get("longitude")

        if not is_number(latitude) or not is_number(longitude):
            candidate["weather"] = None
            continue

        weather_candidates.append(candidate)
        weather_tasks.append(
            _load_weather_summary_for_coordinates(
                request,
                latitude=float(latitude),
                longitude=float(longitude),
            )
        )

    if not weather_tasks:
        return

    weather_results = await asyncio.gather(
        *weather_tasks,
        return_exceptions=True,
    )

    for candidate, result in zip(
        weather_candidates,
        weather_results,
        strict=True,
    ):
        candidate["weather"] = result if isinstance(result, dict) else None


# Scores all places and puts them in order. Access information, the wanted food and the traveller's
# usual preferences come before the score.
def _score_candidates(
    request: RecommendationRequest,
    candidates: list[dict[str, Any]],
) -> None:
    today = datetime.now(SRI_LANKA_TIMEZONE).date()
    usual_order = {}
    for candidate in candidates:
        route = candidate.get("route")

        if not isinstance(route, dict):
            route = {}

        candidate_weather = candidate.get("weather")

        weather_summary = (
            candidate_weather if isinstance(candidate_weather, dict) else None
        )

        weather_assessment = _assess_weather_suitability(
            candidate,
            weather_summary,
            attraction=request.recommendation_type == "attraction",
        )

        category_score = _category_score(candidate)
        route_score = _route_score(route=route)

        weather_score = _number_or_none(weather_assessment.get("score"))

        if weather_score is None:
            weather_score = 0.0

        search_score = _search_rank_score(candidate)
        interest_score = _number_or_none(candidate.pop("interest", None)) or 0.0
        preference_evidence = evaluate_preferences(request, candidate)
        preference_score = min(len(preference_evidence.matched), 3) * 2
        accessibility = assess_venue_accessibility(
            candidate, request.recommendation_type, request.accessibility_needs, today=today,
        )
        if accessibility is not None:
            candidate["venueAccessibility"] = accessibility.payload()
        party_explanation = ""
        if request.party_context is None:
            partner_score, partner_match = _partner_score(candidate, request.travel_partner)
        else:
            partner_score, party_explanation = _conversation_party_evidence(
                candidate, request, accessibility, locally_known=interest_score > 0,
            )
            partner_match = False
        checks = []
        if request.custom_constraints:
            declared = constraint_access_needs(request.custom_constraints)
            custom_access = (assess_venue_accessibility(candidate, request.recommendation_type, declared, today=today)
                             if declared else None)
            verified = route.get("directedEstimateSource") == "OpenRouteService" and route.get("travelMode") == request.travel_mode
            checks = evaluate_constraints(request.custom_constraints, custom_access.payload() if custom_access else None,
                                          route.get("outboundDurationSeconds") if verified else None,
                                          route.get("outboundDistanceMeters") if verified else None,
                                          basis="" if route.get("suggestedMode") else ROUTE_BASIS.get(request.travel_mode, ""),
                                          venue_categories=tuple(category["name"] for category in candidate.get("categories", [])
                                                                 if isinstance(category, dict) and isinstance(category.get("name"), str)))
            candidate["constraintEvidence"] = [
                {"requirement": check.requirement.wording, "kind": check.requirement.kind, "strength": check.requirement.strength,
                 "status": check.status, "evidence": check.evidence} for check in checks
            ]

        total_score = (
            category_score + route_score + weather_score + partner_score + search_score + interest_score
            + preference_score
            + min(6, 2 * sum(check.status == "met" and check.requirement.strength == "preferred" for check in checks))
        )

        candidate["weatherSuitability"] = {
            **weather_assessment,
            "status": weather_assessment["status"] if _forecast_evidence(weather_summary) else "unknown",
            "message": _weather_evidence_message(weather_summary, weather_assessment, request),
            **({"needsDate": True} if not _has_visit_date(request) else {}),
        }
        candidate["score"] = round(total_score, 2)

        candidate["scoreBreakdown"] = {
            "category": round(category_score, 2),
            "route": round(route_score, 2),
            "weather": round(weather_score, 2),
            "travelPartner": round(partner_score, 2),
            "searchRelevance": round(search_score, 2),
        }
        if interest_score:
            candidate["scoreBreakdown"]["localInterest"] = round(interest_score, 2)
        if preference_score:
            candidate["scoreBreakdown"]["preferences"] = preference_score

        candidate["explanation"] = _build_explanation(
            candidate=candidate,
            request=request,
            route=route,
            weather_assessment=weather_assessment,
            partner_match=partner_match,
            accessibility=accessibility,
        )
        preference_explanation = preference_evidence.explanation()
        if preference_explanation:
            candidate["explanation"] += f" {preference_explanation}"
        if party_explanation:
            candidate["explanation"] += f" {party_explanation}"
        if checks:
            candidate["explanation"] += " " + " ".join(check.explanation() for check in checks)
        candidate["suitabilityWarnings"] = suitability_warnings(candidate, request, preference_evidence.unverified)
        if request.usual_preferences:
            overlap = card_facets(candidate, request.recommendation_type) & request.usual_preferences.keys()
            matches = sorted(key for key in overlap if request.usual_preferences[key] == "like")
            avoidances = sorted(overlap - set(matches))
            usual_order[id(candidate)] = (has_conflict(candidate), bool(avoidances), -len(matches))
            if matches or avoidances:
                candidate["usualPreferenceEvidence"] = {
                    "matches": [FACETS[key].label for key in matches],
                    "avoidances": [FACETS[key].label for key in avoidances],
                }
                candidate["explanation"] += " Saved preferences were compared with the venue's listed categories."

    # Returns the travel time for sorting and puts places without a route last.
    def sort_duration(candidate: dict[str, Any]) -> float:
        route = candidate.get("route")

        if not isinstance(route, dict):
            return float("inf")

        duration = _number_or_none(route.get("durationSeconds"))

        return duration if duration is not None else float("inf")

    # Returns the facts that must decide before the score does.
    def eligibility_tier(candidate):
        return (
            ACCESS_ORDER.get(candidate.get("venueAccessibility", {}).get("status"), 0),
            food_match(request, candidate),
            stay_match(request, candidate),
            usual_order.get(id(candidate), (False, False, 0)),
        )

    candidates.sort(
        key=lambda candidate: (
            eligibility_tier(candidate),
            -float(candidate.get("score", 0)),
            sort_duration(candidate),
            str(candidate.get("name", "")),
        )
    )

    from app.ml.open_ranking import rank_open_peers

    rank_open_peers(candidates, request, eligibility_tier)
    for index, candidate in enumerate(candidates, start=1):
        candidate["rank"] = index


# Finds, checks and ranks places for one request. If a town has no place listed for the wanted food,
# one just outside it is better than a guess. A place the traveller named stays on the first page,
# and wishes that could not be confirmed are stated openly, unless the caller still changes the list
# and does that itself.
async def generate_recommendations(
    request: RecommendationRequest,
    *,
    requested_count: int | None = None,
    explicit_place_name: str | None = None,
    describe_wishes: bool = True,
) -> dict[str, Any]:
    if requested_count is not None and not (
        1 <= requested_count <= MAXIMUM_ROUTE_MATRIX_CANDIDATES
    ):
        raise ValueError(
            "requested_count must be between 1 and "
            f"{MAXIMUM_ROUTE_MATRIX_CANDIDATES}."
        )

    output_count = (
        DEFAULT_RECOMMENDATION_RESULTS
        if requested_count is None
        else requested_count
    )

    with searching_places():
        candidates = await _collect_candidates(request)
        if request.location.locality_name is not None and lacks_food_match(request, candidates):
            listed = [candidate for candidate in await _collect_candidates(request, any_town=True)
                      if food_match(request, candidate) == 0]
            candidates = without_repeats([*listed, *candidates], request.recommendation_type)[:MAXIMUM_ROUTE_MATRIX_CANDIDATES]

    if not candidates:
        return {
            "recommendationType": request.recommendation_type,
            "location": request.location.model_dump(by_alias=True),
            "weather": None,
            "count": 0,
            "topRecommendations": [],
            "moreRecommendations": [],
            "message": (
                "No places were found for these categories and food exclusions. "
                "Provider categories cannot verify ingredients or allergy safety."
                if request.restaurant_food_avoidances
                else "No matching places were found for the selected categories."
            ),
        }

    route_task = _load_route_information(
        request,
        candidates,
    )

    location_weather_task = _load_weather_summary_for_coordinates(
        request,
        latitude=request.location.latitude,
        longitude=request.location.longitude,
    )

    candidate_weather_task = _load_candidate_weather_information(
        request,
        candidates,
    )

    _, location_weather, _ = await asyncio.gather(
        route_task,
        location_weather_task,
        candidate_weather_task,
    )

    _score_candidates(
        request,
        candidates,
    )

    constraint_notice = None
    if request.custom_constraints:
        rejected = [candidate for candidate in candidates if any(
            check["strength"] == "required" and check["status"] != "met"
            for check in candidate.get("constraintEvidence", [])
        )]
        if rejected:
            candidates = [candidate for candidate in candidates if candidate not in rejected]
            for rank, candidate in enumerate(candidates, 1):
                candidate["rank"] = rank
            unknown = any(check["strength"] == "required" and check["status"] == "unknown"
                          for candidate in rejected for check in candidate.get("constraintEvidence", []))
            constraint_notice = (
                "Some places did not meet the required constraints or lacked the evidence needed to check them."
                if unknown else "Places that exceeded a required limit or had a documented barrier were excluded."
            )
            if not candidates:
                constraint_notice += " No verified options remain. Would you like to adjust a requirement or keep searching?"

    if explicit_place_name:
        exact_name = " ".join(explicit_place_name.casefold().split())
        exact_matches = [
            candidate for candidate in candidates
            if isinstance(candidate.get("name"), str)
            and " ".join(candidate["name"].casefold().split()) == exact_name
            and is_supported_coordinate(candidate.get("latitude"), candidate.get("longitude"))
        ]
        if len(exact_matches) == 1:
            preferred = exact_matches[0]
            preferred["explicitlyRequested"] = True
            candidates = [preferred, *(candidate for candidate in candidates if candidate is not preferred)]
            for rank, candidate in enumerate(candidates, 1):
                candidate["rank"] = rank

    selected_candidates = candidates[:output_count]

    top_recommendations = selected_candidates[:TOP_RECOMMENDATION_RESULTS]

    more_recommendations = selected_candidates[TOP_RECOMMENDATION_RESULTS:]

    result = {
        "recommendationType": request.recommendation_type,
        "location": request.location.model_dump(by_alias=True),
        "travelMode": request.travel_mode,
        "travelPartner": request.travel_partner,
        "selectedCategories": [
            category.model_dump() for category in request.categories
        ],
        "weather": location_weather,
        "count": len(selected_candidates),
        "topRecommendations": top_recommendations,
        "moreRecommendations": more_recommendations,
    }
    if constraint_notice:
        result["constraintNotice"] = constraint_notice

    return with_wishes_notice(result, request, explicit_place_name) if describe_wishes else result


# Adds which wishes could not be confirmed for the places that the result really shows.
def with_wishes_notice(
    result: dict[str, Any], request: RecommendationRequest, query: str | None,
) -> dict[str, Any]:
    places = [*result["topRecommendations"], *result["moreRecommendations"]]
    notices = [notice for notice in (
        result.get("constraintNotice"), unconfirmed_wishes_notice(request, places, query),
    ) if notice]
    return {**result, "constraintNotice": " ".join(notices)} if notices else result
