"""Creates the FastAPI application and its public endpoints."""

import logging
import math
import os
import re
import threading
from contextlib import asynccontextmanager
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
from app.conversation_interpreter import get_conversation_interpreter
from app.firebase import firestore_db
from app.open_places import (
    DEFAULT_SEARCH_RADIUS_METERS,
    MAXIMUM_SEARCH_RADIUS_METERS,
    MAXIMUM_SEARCH_RESULTS,
    prepare_place_names,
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
    TravelMode,
)
from app.request_size import RequestSizeLimit
from app.weather import router as weather_router
from app.conversation_router import router as conversation_router
from app.traveller_preference_store import router as traveller_preference_router
from app.shared_choices import router as shared_choices_router
from app.supported_destinations import is_covered_point

settings = get_settings()


# Sends the app's own information lines to the server log. Other libraries stay quiet, because they
# would log web addresses.
def _configure_logging() -> None:
    app_logger = logging.getLogger("app")
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
    app_logger.addHandler(handler)
    app_logger.setLevel(logging.INFO)
    app_logger.propagate = False


_configure_logging()


# Prepares the slow parts in advance, so the first traveller does not wait for them. The AI comes
# first, because every new chat needs it. A failure is only logged, because each part is prepared
# again when needed.
def _open_connections() -> None:
    for prepare in (
        lambda: get_conversation_interpreter().prepare(),
        lambda: firestore_db.collection("users").document("startup").get(),
        prepare_place_names,
    ):
        try:
            prepare()
        except Exception as error:
            logging.getLogger(__name__).warning("TRIP_LOGIC_STARTUP outcome=%s", type(error).__name__)


# Prepares the connections in the background, so the server can answer at once.
@asynccontextmanager
async def _lifespan(_: FastAPI):
    threading.Thread(target=_open_connections, daemon=True).start()
    yield


app = FastAPI(
    lifespan=_lifespan,
    title=settings.app_name,
    version="1.0.0",
    docs_url="/docs" if settings.is_development else None,
    redoc_url="/redoc" if settings.is_development else None,
    openapi_url="/openapi.json" if settings.is_development else None,
    description=("Context-aware travel recommendation API " "for Trip Logic."),
)

app.add_middleware(RequestSizeLimit)
app.include_router(conversation_router)
app.include_router(traveller_preference_router)
app.include_router(shared_choices_router)
app.include_router(account_router)
app.include_router(weather_router)


# Returns a readable error for invalid coordinates. The default reply of FastAPI fails on infinity
# and NaN, so these values are replaced first.
@app.exception_handler(RequestValidationError)
async def coordinate_validation_error(request, error: RequestValidationError):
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


# Refuses coordinates outside Sri Lanka.
def _require_supported_coordinates(latitude: float, longitude: float) -> None:
    if not is_supported_coordinate(latitude, longitude):
        raise HTTPException(
            status_code=422,
            detail="The coordinates could not be verified inside Sri Lanka. "
            "Choose a location in Sri Lanka.",
        )


# Rejects places outside the destinations that Trip Logic covers.
def _require_covered_destination(latitude: float, longitude: float) -> None:
    if not is_covered_point(latitude, longitude):
        raise HTTPException(
            status_code=422,
            detail="This area is not covered yet, but we are expanding our destination coverage.",
        )


class RouteMatrixRequest(BaseModel):
    locations: list[RouteLocation] = Field(
        min_length=2,
        max_length=MAXIMUM_MATRIX_LOCATIONS,
        description=("Locations used to calculate the route matrix."),
    )

    travel_mode: TravelMode = Field(
        alias="travelMode",
        description="Driving (car), tuk-tuk, van, truck, bus, motorbike or walking.",
    )

    wheelchair: bool = Field(
        default=False,
        description="Uses wheelchair routes for a traveller on foot.",
    )

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
    )


# Reports that the server is running and which version it runs.
@app.get("/health", tags=["System"])
async def health_check() -> dict[str, str]:
    revision = os.getenv("RENDER_GIT_COMMIT", "")
    return {
        **({"revision": revision} if re.fullmatch(r"[a-f0-9]{40}", revision) else {}),
        "status": "ok",
        "app": settings.app_name,
        "environment": settings.environment,
    }


# Returns the account of the signed-in traveller.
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


# Finds Sri Lankan towns by name.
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


# Searches the place data around a location.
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
    _require_covered_destination(latitude, longitude)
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


# Returns travel times and distances between several places.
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
        travel_mode="wheelchair" if request.wheelchair and request.travel_mode == "walking" else request.travel_mode,
    )


# Returns recommendations for one kind of place around a location.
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
    _require_covered_destination(request.location.latitude, request.location.longitude)
    return await generate_recommendations(
        request,
    )
