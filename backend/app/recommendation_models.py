"""Defines the recommendation request and result data."""

import re
from datetime import date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)
from app.transport import WalkRule, route_mode
from app.trip_constraints import TripConstraint


SRI_LANKA_TIMEZONE = ZoneInfo("Asia/Colombo")
MAXIMUM_RECOMMENDATION_DAYS = 14
MAXIMUM_SELECTED_CATEGORIES = 3
MAXIMUM_CATEGORY_ID_LENGTH = 64

CATEGORY_ID_PATTERN = re.compile(r"^[A-Za-z0-9]+$")

RecommendationType = Literal[
    "attraction",
    "hotel",
    "restaurant",
]

TravelMode = Literal[
    "driving",
    "tuk-tuk",
    "van",
    "truck",
    "bus",
    "motorbike",
    "walking",
]

TravelPartner = Literal[
    "soloTraveller",
    "couple",
    "family",
    "friendsGroup",
    "seniorTravellers",
]

LocationSource = Literal[
    "current",
    "selected",
]


class RecommendationLocation(BaseModel):
    display_name: str = Field(
        alias="displayName",
        min_length=2,
        max_length=150,
        description=("Traveller-selected Sri Lankan location name."),
    )

    locality_name: str | None = Field(
        default=None,
        alias="localityName",
        min_length=2,
        max_length=150,
        description=("Verified canonical locality name used for place discovery."),
    )

    latitude: float = Field(
        ge=-90,
        le=90,
        description="Location latitude.",
    )

    longitude: float = Field(
        ge=-180,
        le=180,
        description="Location longitude.",
    )

    source: LocationSource = Field(
        description=("Whether the location came from GPS " "or manual selection."),
    )

    country_code: str | None = Field(
        default=None,
        alias="countryCode",
        min_length=2,
        max_length=2,
    )
    admin1: str | None = Field(default=None, max_length=200)
    admin2: str | None = Field(default=None, max_length=200)
    admin3: str | None = Field(default=None, max_length=200)
    admin4: str | None = Field(default=None, max_length=200)
    feature_code: str | None = Field(
        default=None,
        alias="featureCode",
        max_length=20,
    )

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
    )


class RecommendationCategory(BaseModel):
    id: str | None = Field(
        default=None,
        max_length=MAXIMUM_CATEGORY_ID_LENGTH,
        description=(
            "Legacy optional Open Places category identifier. "
            "Backend provider filters are preferred."
        ),
    )

    name: str = Field(
        min_length=2,
        max_length=100,
        description="Traveller-facing category name.",
    )

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    # Allows only letters and numbers in a category ID.
    @field_validator("id")
    @classmethod
    def validate_category_id(
        cls,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        normalized_value = value.strip()

        if not normalized_value:
            return None

        if CATEGORY_ID_PATTERN.fullmatch(normalized_value) is None:
            raise ValueError("Category IDs must contain letters or numbers only.")

        return normalized_value


class PlaceFilter(BaseModel):
    """Backend-only query and verified Open Places category group."""

    query: str | None = Field(
        default=None,
        min_length=2,
        max_length=100,
        description=(
            "Optional human-readable text sent to Open Places Place Search."
        ),
    )

    category_ids: tuple[str, ...] = Field(
        default_factory=tuple,
        alias="categoryIds",
        description="Verified backend-owned Open Places category identifiers.",
    )

    provenance_key: str | None = Field(
        default=None,
        alias="provenanceKey",
        min_length=1,
        max_length=100,
        description="Backend key identifying the group that produced a match.",
    )

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    # Removes extra spaces from the search text.
    @field_validator("query", mode="before")
    @classmethod
    def normalize_query(
        cls,
        value: object,
    ) -> object:
        if not isinstance(value, str):
            return value

        normalized_value = " ".join(value.split())

        return normalized_value or None

    # Checks the category IDs and keeps each only once.
    @field_validator("category_ids")
    @classmethod
    def validate_category_ids(
        cls,
        category_ids: tuple[str, ...],
    ) -> tuple[str, ...]:
        normalized_category_ids: list[str] = []

        for raw_category_id in category_ids:
            category_id = raw_category_id.strip()

            if (
                not category_id
                or len(category_id) > MAXIMUM_CATEGORY_ID_LENGTH
                or CATEGORY_ID_PATTERN.fullmatch(category_id) is None
            ):
                raise ValueError(
                    "Provider category IDs must contain letters or numbers only."
                )

            if category_id not in normalized_category_ids:
                normalized_category_ids.append(category_id)

        return tuple(normalized_category_ids)

    # Requires a search text or at least one category, because an empty filter would
    # match every place.
    @model_validator(mode="after")
    def validate_provider_constraint(
        self,
    ) -> "PlaceFilter":
        if self.query is None and not self.category_ids:
            raise ValueError(
                "A provider query or at least one category ID is required."
            )

        return self


class RecommendationRequest(BaseModel):
    _accessibility_needs: tuple[str, ...] = PrivateAttr(default=())
    _walk_rule: WalkRule | None = PrivateAttr(default=None)
    _custom_constraints: tuple[TripConstraint, ...] = PrivateAttr(default=())
    _usual_preferences: dict[str, str] = PrivateAttr(default_factory=dict)
    _usual_choices: dict[str, tuple[int, int]] = PrivateAttr(default_factory=dict)
    _fyp_demo: bool = PrivateAttr(default=False)
    _party_context: tuple[str | None, tuple[int, ...]] | None = PrivateAttr(default=None)
    _provider_filters: tuple[PlaceFilter, ...] = PrivateAttr(
        default=(),
    )
    _route_origin: RecommendationLocation | None = PrivateAttr(
        default=None,
    )
    _route_origin_attached: bool = PrivateAttr(default=False)
    _conversation_timing: tuple[int | None, RecommendationLocation | None, tuple[str, ...]] | None = PrivateAttr(default=None)
    _restaurant_cuisine_preferences: tuple[str, ...] = PrivateAttr(default=())
    _restaurant_dietary_requirements: tuple[str, ...] = PrivateAttr(default=())
    _restaurant_food_avoidances: tuple[str, ...] = PrivateAttr(default=())
    _restaurant_meal_intents: tuple[str, ...] = PrivateAttr(default=())
    _place_preferences: tuple[str, ...] = PrivateAttr(default=())

    recommendation_type: RecommendationType = Field(
        alias="recommendationType",
        description=("Attraction, hotel, or restaurant."),
    )

    location: RecommendationLocation

    travel_mode: TravelMode | None = Field(
        default=None,
        alias="travelMode",
        description=("Transport mode used for route calculations."),
    )

    travel_partner: TravelPartner | None = Field(
        default=None,
        alias="travelPartner",
        description=("Who the traveller is travelling with."),
    )

    categories: list[RecommendationCategory] = Field(
        min_length=1,
        max_length=MAXIMUM_SELECTED_CATEGORIES,
        description=("One to three selected place categories."),
    )

    visit_date: date | None = Field(
        default=None,
        alias="visitDate",
        description=(
            "Required for attractions and optional restaurant planning metadata."
        ),
    )

    start_time: time | None = Field(
        default=None,
        alias="startTime",
        description=("Planned local start time for the visit."),
    )

    visit_duration_minutes: int | None = Field(
        default=None,
        alias="visitDurationMinutes",
        ge=30,
        le=720,
        description=(
            "Optional explicit duration for one planned place visit. "
            "A trip's daily available window is a separate concept."
        ),
    )

    check_in_date: date | None = Field(
        default=None,
        alias="checkInDate",
        description="Optional hotel-stay planning metadata.",
    )

    check_out_date: date | None = Field(
        default=None,
        alias="checkOutDate",
        description="Optional hotel-stay planning metadata.",
    )

    model_config = ConfigDict(
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
    )

    # Removes repeated categories and checks how many are left.
    @field_validator("categories")
    @classmethod
    def validate_categories(
        cls,
        categories: list[RecommendationCategory],
    ) -> list[RecommendationCategory]:
        category_keys: set[str] = set()
        unique_categories: list[RecommendationCategory] = []

        for category in categories:
            category_key = (
                f"id:{category.id}"
                if category.id is not None
                else f"name:{category.name.casefold()}"
            )

            if category_key in category_keys:
                continue

            category_keys.add(category_key)

            unique_categories.append(category)

        if not unique_categories:
            raise ValueError("Select at least one category.")

        if len(unique_categories) > MAXIMUM_SELECTED_CATEGORIES:
            raise ValueError("A maximum of three categories " "can be selected.")

        return unique_categories

    # Refuses times with a time zone, because all times mean Sri Lankan time.
    @field_validator("start_time")
    @classmethod
    def validate_start_time(
        cls,
        value: time | None,
    ) -> time | None:
        if value is not None and value.tzinfo is not None:
            raise ValueError(
                "startTime must be a local time " "without a timezone offset."
            )

        return value

    # Refuses dates in the past or beyond the planning period.
    @staticmethod
    def _validate_supported_date(
        selected_date: date,
        *,
        field_name: str,
    ) -> None:
        today = datetime.now(
            SRI_LANKA_TIMEZONE,
        ).date()

        final_allowed_date = today + timedelta(
            days=MAXIMUM_RECOMMENDATION_DAYS,
        )

        if selected_date < today:
            raise ValueError(f"{field_name} cannot be in the past.")

        if selected_date > final_allowed_date:
            raise ValueError(
                f"{field_name} must be within the "
                f"next {MAXIMUM_RECOMMENDATION_DAYS} days."
            )

    # Refuses a start time that has already passed today.
    @staticmethod
    def _validate_future_visit_time(
        visit_date: date,
        start_time: time,
    ) -> None:
        current_datetime = datetime.now(
            SRI_LANKA_TIMEZONE,
        )

        if visit_date != current_datetime.date():
            return

        visit_datetime = datetime.combine(
            visit_date,
            start_time,
            tzinfo=SRI_LANKA_TIMEZONE,
        )

        if visit_datetime <= current_datetime:
            raise ValueError(
                "startTime must be in the future " "when visitDate is today."
            )

    # Checks that only the fields for this kind of place are used and that the dates and
    # times are possible.
    @model_validator(mode="after")
    def validate_request_type(
        self,
    ) -> "RecommendationRequest":
        if self.recommendation_type in {"attraction", "restaurant"} and self.visit_date is not None:
            self._validate_supported_date(
                self.visit_date,
                field_name="visitDate",
            )

            if self.start_time is not None:
                self._validate_future_visit_time(
                    self.visit_date,
                    self.start_time,
                )

        if self.recommendation_type == "attraction":
            if (
                self.check_in_date is not None
                or self.check_out_date is not None
            ):
                raise ValueError(
                    "Hotel-only fields cannot be used "
                    "for attraction or restaurant requests."
                )

            return self

        if self.recommendation_type == "restaurant":
            if (
                self.check_in_date is not None
                or self.check_out_date is not None
            ):
                raise ValueError(
                    "Hotel-only fields cannot be used for restaurant requests."
                )

            return self

        if self.check_in_date is not None:
            self._validate_supported_date(
                self.check_in_date,
                field_name="checkInDate",
            )

        if self.check_out_date is not None:
            self._validate_supported_date(
                self.check_out_date,
                field_name="checkOutDate",
            )

        if (
            self.check_in_date is not None
            and self.check_out_date is not None
            and self.check_out_date < self.check_in_date
        ):
            raise ValueError("checkOutDate cannot be before checkInDate.")

        if (
            self.visit_date is not None
            or self.start_time is not None
            or self.visit_duration_minutes is not None
        ):
            raise ValueError("Visit-time fields cannot be used " "for hotel requests.")

        return self

    # Returns the place types chosen by the backend.
    @property
    def provider_filters(
        self,
    ) -> tuple[PlaceFilter, ...]:
        return self._provider_filters

    # Adds the place types chosen by the backend. They are not part of the public request, so the
    # app cannot set them.
    def attach_provider_filters(
        self,
        provider_filters: list[PlaceFilter]
        | tuple[PlaceFilter, ...],
    ) -> None:
        self._provider_filters = tuple(provider_filters)

    # Returns where travel times start. Direct requests use the search location, while the chat
    # always supplies a starting point or None.
    @property
    def route_origin(
        self,
    ) -> RecommendationLocation | None:
        if self._route_origin_attached:
            return self._route_origin

        return self.location

    # Sets where travel times start. None means that the starting point is not known.
    def attach_route_origin(
        self,
        route_origin: RecommendationLocation | None,
    ) -> None:
        self._route_origin = route_origin
        self._route_origin_attached = True

    # Returns the time limit, end point and visit wishes from the chat.
    @property
    def conversation_timing(self) -> tuple[int | None, RecommendationLocation | None, tuple[str, ...]] | None:
        return self._conversation_timing

    # Adds the time limit, end point and visit wishes from the chat.
    def attach_conversation_timing(
        self, allowance: int | None, endpoint: RecommendationLocation | None, preferences: tuple[str, ...],
    ) -> None:
        self._conversation_timing = (allowance, endpoint, preferences)

    # Adds the food wishes from the chat.
    def attach_restaurant_preferences(
        self,
        *,
        cuisine_preferences: list[str] | tuple[str, ...] = (),
        dietary_requirements: list[str] | tuple[str, ...] = (),
        food_avoidances: list[str] | tuple[str, ...] = (),
        meal_intents: list[str] | tuple[str, ...] = (),
    ) -> None:
        self._restaurant_cuisine_preferences = tuple(cuisine_preferences)
        self._restaurant_dietary_requirements = tuple(dietary_requirements)
        self._restaurant_food_avoidances = tuple(food_avoidances)
        self._restaurant_meal_intents = tuple(meal_intents)

    # Returns the wanted cuisines.
    @property
    def restaurant_cuisine_preferences(self) -> tuple[str, ...]:
        return self._restaurant_cuisine_preferences

    # Returns the dietary needs.
    @property
    def restaurant_dietary_requirements(self) -> tuple[str, ...]:
        return self._restaurant_dietary_requirements

    # Returns the food to avoid.
    @property
    def restaurant_food_avoidances(self) -> tuple[str, ...]:
        return self._restaurant_food_avoidances

    # Returns the wanted meals.
    @property
    def restaurant_meal_intents(self) -> tuple[str, ...]:
        return self._restaurant_meal_intents

    # Adds the access needs from the chat.
    def attach_accessibility_needs(self, needs: list[str]) -> None:
        self._accessibility_needs = tuple(needs)

    # Adds the special requirements from the chat.
    def attach_custom_constraints(self, items: tuple[TripConstraint, ...]) -> None:
        self._custom_constraints = items

    # Adds the usual preferences, the choices behind them and whether this account may see the
    # demonstration.
    def attach_usual_preferences(
        self, values: dict[str, str], *, choices: dict[str, tuple[int, int]] | None = None, fyp_demo: bool = False,
    ) -> None:
        self._usual_preferences = values
        self._usual_choices = choices or {}
        self._fyp_demo = fyp_demo

    # Tells whether this account may see the demonstration.
    @property
    def fyp_demo(self) -> bool:
        return self._fyp_demo

    # Returns the usual preferences of the traveller.
    @property
    def usual_preferences(self) -> dict[str, str]:
        return self._usual_preferences

    # Returns how often each kind of place was liked and avoided, counted up to two.
    @property
    def usual_choices(self) -> dict[str, tuple[int, int]]:
        return self._usual_choices

    # Returns the special requirements.
    @property
    def custom_constraints(self) -> tuple[TripConstraint, ...]:
        return self._custom_constraints

    # Returns the access needs.
    @property
    def accessibility_needs(self) -> tuple[str, ...]:
        return self._accessibility_needs

    # Adds the interests from the chat.
    def attach_place_preferences(self, preferences: list[str]) -> None:
        self._place_preferences = tuple(preferences)

    # Adds how far the traveller may walk instead of taking a bus.
    def attach_walk_rule(self, rule: WalkRule | None) -> None:
        self._walk_rule = rule

    # Returns how far the traveller may walk instead of taking a bus.
    @property
    def walk_rule(self) -> WalkRule | None:
        return self._walk_rule

    # Returns the route profile, which is the wheelchair one for a wheelchair user on foot.
    @property
    def route_mode(self) -> str | None:
        return None if self.travel_mode is None else route_mode(self.travel_mode, self._accessibility_needs)

    # Adds who is travelling and their ages.
    def attach_party_context(self, description: str | None, ages: list[int]) -> None:
        self._party_context = description, tuple(ages)

    # Returns who is travelling, or None for a direct request without a chat.
    @property
    def party_context(self) -> tuple[str | None, tuple[int, ...]] | None:
        return self._party_context

    # Returns the interests of the traveller.
    @property
    def place_preferences(self) -> tuple[str, ...]:
        return self._place_preferences
