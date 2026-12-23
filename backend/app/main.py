from datetime import date
import math
import os
import re
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse
from app.sri_lanka_boundary import is_supported_coordinate
from pydantic import BaseModel, ConfigDict, Field

from app.account_deletion import router as account_router
from app.auth import get_current_user
from app.config import get_settings
from app.open_places import (
    DEFAULT_SEARCH_RADIUS_METERS,
    MAXIMUM_SEARCH_RADIUS_METERS,
    MAXIMUM_SEARCH_RESULTS,
    search_places,
)
from app.open_meteo import search_sri_lankan_locations
from app.openrouteservice import (
    MAXIMUM_MATRIX_LOCATIONS,
    get_route_matrix,
)
from app.recommendation_engine import (
    generate_recommendations,
)
from app.recommendation_models import (
    RecommendationRequest,
)
from app.weather import get_weather_forecast, provider_status
from app.conversation_router import router as conversation_router
from app.traveller_preference_store import router as traveller_preference_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=("Context-aware travel recommendation API " "for Trip Logic."),
)

app.include_router(conversation_router)
app.include_router(traveller_preference_router)
app.include_router(account_router)


@app.exception_handler(RequestValidationError)
async def coordinate_validation_error(request, error: RequestValidationError):
    # Pydantic rejects non-finite coordinates, but FastAPI's default error
    # response attempts to serialize the rejected infinity/NaN and returns 500.
    # Keep normal validation handling; make coordinate errors JSON-safe only.
    coordinate_fields = {"latitude", "longitude", "accuracyMetres", "accuracy_metres"}
    if not any(coordinate_fields.intersection(item["loc"]) for item in error.errors()):
        return await request_validation_exception_handler(request, error)
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(
        error.errors(), custom_encoder={float: lambda value: value if math.isfinite(value) else None},
    )})


class RouteLocation(BaseModel):
    latitude: float = Field(
        strict=True,
        ge=-90,
        le=90,
        description="Location latitude.",
    )

    longitude: float = Field(
        strict=True,
        ge=-180,
        le=180,
        description="Location longitude.",
    )


def _require_supported_coordinates(latitude: float, longitude: float) -> None:
    if not is_supported_coordinate(latitude, longitude):
        raise HTTPException(
            status_code=422,
            detail="The coordinates could not be verified inside Sri Lanka. "
            "Choose an unambiguous Sri Lankan location; coastal boundary points "
            "remain unverified.",
        )


class RouteMatrixRequest(BaseModel):
    locations: list[RouteLocation] = Field(
        min_length=2,
        max_length=MAXIMUM_MATRIX_LOCATIONS,
        description=("Locations used to calculate the route matrix."),
    )

    travel_mode: str = Field(
        alias="travelMode",
        min_length=1,
        max_length=30,
        description="Driving, walking, cycling, or wheelchair.",
    )

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
    )


@app.get("/health", tags=["System"])
async def health_check() -> dict[str, str]:
    revision = os.getenv("RENDER_GIT_COMMIT", "")
    return {
        **({"revision": revision} if re.fullmatch(r"[a-f0-9]{40}", revision) else {}),
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
        **provider_status,
    }


@app.get("/auth/me", tags=["Authentication"])
async def get_authenticated_user(
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
) -> dict[str, Any]:
    return {
        "uid": current_user["uid"],
        "email": current_user.get("email"),
        "emailVerified": current_user.get(
            "email_verified",
            False,
        ),
    }


@app.get("/locations/search", tags=["Locations"])
async def search_locations(
    query: Annotated[
        str,
        Query(
            min_length=2,
            max_length=80,
            description=("Sri Lankan city or region name."),
        ),
    ],
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
) -> dict[str, Any]:
    normalized_query = query.strip()

    locations = await search_sri_lankan_locations(
        normalized_query,
    )

    return {
        "query": normalized_query,
        "count": len(locations),
        "locations": locations,
    }


@app.get("/weather/forecast", tags=["Weather"])
async def weather_forecast(
    latitude: Annotated[
        float,
        Query(
            ge=-90,
            le=90,
            description="Destination latitude.",
        ),
    ],
    longitude: Annotated[
        float,
        Query(
            ge=-180,
            le=180,
            description="Destination longitude.",
        ),
    ],
    visit_date: Annotated[
        date,
        Query(
            description=("Visit date in YYYY-MM-DD format."),
        ),
    ],
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
) -> dict[str, Any]:
    _require_supported_coordinates(latitude, longitude)
    return await get_weather_forecast(
        latitude=latitude,
        longitude=longitude,
        visit_date=visit_date,
    )


@app.get("/places/search", tags=["Places"])
async def search_indexed_places(
    query: Annotated[
        str,
        Query(
            min_length=2,
            max_length=80,
            description=("Place name, category, or search term."),
        ),
    ],
    latitude: Annotated[
        float,
        Query(
            ge=-90,
            le=90,
            description="Search-centre latitude.",
        ),
    ],
    longitude: Annotated[
        float,
        Query(
            ge=-180,
            le=180,
            description="Search-centre longitude.",
        ),
    ],
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
    category_ids: Annotated[
        list[str] | None,
        Query(
            description=(
                "Optional Open Places category IDs. "
                "Repeat this parameter for multiple "
                "categories."
            ),
        ),
    ] = None,
    radius: Annotated[
        int,
        Query(
            ge=1,
            le=MAXIMUM_SEARCH_RADIUS_METERS,
            description="Search radius in metres.",
        ),
    ] = DEFAULT_SEARCH_RADIUS_METERS,
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=MAXIMUM_SEARCH_RESULTS,
            description="Maximum number of places.",
        ),
    ] = 6,
    sort: Annotated[
        str,
        Query(
            min_length=1,
            max_length=20,
            description="RELEVANCE or DISTANCE.",
        ),
    ] = "RELEVANCE",
) -> dict[str, Any]:
    _require_supported_coordinates(latitude, longitude)
    normalized_query = query.strip()

    places = await search_places(
        query=normalized_query,
        latitude=latitude,
        longitude=longitude,
        category_ids=category_ids,
        radius=radius,
        limit=limit,
        sort=sort,
    )

    return {
        "query": normalized_query,
        "count": len(places),
        "categoryIds": category_ids or [],
        "radiusMeters": radius,
        "sort": sort.strip().upper(),
        "places": places,
    }


@app.post("/routes/matrix", tags=["Routes"])
async def calculate_route_matrix(
    request: RouteMatrixRequest,
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
) -> dict[str, Any]:
    for location in request.locations:
        _require_supported_coordinates(location.latitude, location.longitude)
    locations = [
        (
            location.latitude,
            location.longitude,
        )
        for location in request.locations
    ]

    return await get_route_matrix(
        locations=locations,
        travel_mode=request.travel_mode,
    )


@app.post(
    "/recommendations/generate",
    tags=["Recommendations"],
)
async def create_recommendations(
    request: RecommendationRequest,
    current_user: Annotated[
        dict[str, Any],
        Depends(get_current_user),
    ],
) -> dict[str, Any]:
    _require_supported_coordinates(request.location.latitude, request.location.longitude)
    if request.location.country_code is not None and request.location.country_code.upper() != "LK":
        raise HTTPException(status_code=422, detail="Only Sri Lankan locations are supported.")
    return await generate_recommendations(
        request,
    )
