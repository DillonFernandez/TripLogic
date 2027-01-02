"""Defines the chat messages, trip details and responses shared with the app."""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Annotated, Any

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StringConstraints,
    field_validator,
    model_validator,
    model_serializer,
)
from pydantic.alias_generators import to_camel
from app.conversation_scope import obsolete_scope_key, supported_planning_text, supported_preferences
from app.sri_lanka_boundary import is_supported_coordinate
from app.conversation_party import MAXIMUM_RECORDED_AGES
from app.conversation_legacy_fields import normalize_legacy_party, normalize_legacy_travel, strip_retired_card_data
from app.trip_constraints import TripConstraint

Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=160,
        pattern=r"^[^/]+$",
    ),
]

NonEmptyText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=4000,
    ),
]

ShortText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=200,
    ),
]

MAXIMUM_REQUESTED_RECOMMENDATIONS = 19
MAXIMUM_REQUEST_GROUPS = 20

LocalTimeText = Annotated[
    str,
    StringConstraints(
        pattern=r"^([01]\d|2[0-3]):([0-5]\d):([0-5]\d)$",
    ),
]


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
        validate_default=True,
    )


class ConversationTurnOperation(str, Enum):
    SEND_MESSAGE = "sendMessage"
    EDIT_MESSAGE = "editMessage"


class TravelContextStage(str, Enum):
    COLLECTING = "collecting"
    AWAITING_CONFIRMATION = "awaitingConfirmation"
    CONFIRMED = "confirmed"
    RECOMMENDING = "recommending"
    AWAITING_SELECTION = "awaitingSelection"
    PLANNING = "planning"
    COMPLETED = "completed"


class TravelRequestKind(str, Enum):
    ATTRACTION = "attraction"
    HOTEL = "hotel"
    RESTAURANT = "restaurant"


class TravellerType(str, Enum):
    SOLO_TRAVELLER = "soloTraveller"
    COUPLE = "couple"
    FAMILY = "family"
    FRIENDS_GROUP = "friendsGroup"
    SENIOR_TRAVELLERS = "seniorTravellers"


class TravelLocationSource(str, Enum):
    CURRENT = "current"
    SEARCHED = "searched"
    FIXED_PLACE = "fixedPlace"
    UNKNOWN = "unknown"


class FixedTravelPlaceRole(str, Enum):
    DAILY_BASE = "dailyBase"
    REQUIRED_STOP = "requiredStop"
    START_POINT = "startPoint"
    END_POINT = "endPoint"
    OVERNIGHT_STOP = "overnightStop"


class ConversationMessageType(str, Enum):
    TEXT = "text"
    CONFIRMATION = "confirmation"
    RECOMMENDATION_GROUP = "recommendationGroup"
    ITINERARY = "itinerary"
    WARNING = "warning"
    ERROR = "error"
    LOADING = "loading"


class ConversationNextAction(str, Enum):
    ASK_QUESTION = "askQuestion"
    REQUEST_CONFIRMATION = "requestConfirmation"
    REQUEST_PREFERENCE_REUSE = "requestPreferenceReuse"
    REQUEST_PLACE_SELECTION = "requestPlaceSelection"
    REQUEST_ITINERARY = "requestItinerary"
    RESOLVE_ROUTE_WARNING = "resolveRouteWarning"
    ASK_MODIFY_OR_NEW_TRIP = "askModifyOrNewTrip"
    NONE = "none"


class ConversationDeviceLocation(CamelModel):
    latitude: float = Field(ge=-90, le=90, strict=True)
    longitude: float = Field(ge=-180, le=180, strict=True)
    captured_at: AwareDatetime
    approximate: bool | None = None
    accuracy_metres: float | None = Field(
        default=None,
        ge=0,
        allow_inf_nan=False,
    )


class ConversationTurnRequest(CamelModel):
    _execution_token: str | None = PrivateAttr(default=None)
    request_id: Identifier
    operation: ConversationTurnOperation
    chat_id: Identifier
    traveller_message_id: Identifier
    turn_id: Identifier
    traveller_message_sequence: int = Field(ge=0)
    text: NonEmptyText
    client_created_at: AwareDatetime
    expected_context_revision: int = Field(ge=0)
    device_location: ConversationDeviceLocation | None = None
    waiting_location_text: NonEmptyText | None = None


class TravelLocation(CamelModel):
    display_name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=2,
            max_length=150,
        ),
    ]

    locality_name: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=2,
                max_length=150,
            ),
        ]
        | None
    ) = None

    source: TravelLocationSource

    latitude: float | None = Field(
        default=None,
        ge=-90,
        le=90,
    )

    longitude: float | None = Field(
        default=None,
        ge=-180,
        le=180,
    )

    provider_place_id: Identifier | None = None
    provider_venue_name: ShortText | None = None
    provider_venue_categories: list[ShortText] = Field(default_factory=list, max_length=30)
    country_code: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=2,
                max_length=2,
                to_upper=True,
            ),
        ]
        | None
    ) = None
    admin1: ShortText | None = None
    admin2: ShortText | None = None
    admin3: ShortText | None = None
    admin4: ShortText | None = None
    feature_code: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=20,
                to_upper=True,
            ),
        ]
        | None
    ) = None
    population: int | None = Field(
        default=None,
        ge=0,
    )
    verified: bool = False
    gps_accuracy_metres: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    gps_captured_at: AwareDatetime | None = None
    gps_approximate: bool | None = None
    verification_candidates: list[TravelLocation] = Field(default_factory=list, max_length=8)

    # Leaves out location fields that have no value. Saved results are checked against their
    # location, so one without GPS must keep its earlier shape.
    @model_serializer(mode="wrap")
    def serialize_location(self, handler):
        result = handler(self)
        for key in ("gps_accuracy_metres", "gps_captured_at", "gps_approximate",
                    "provider_venue_name", "provider_venue_categories"):
            if getattr(self, key) is None or (key == "provider_venue_categories" and not self.provider_venue_categories):
                result.pop(key, None)
                result.pop(to_camel(key), None)
        return result

    # Requires both coordinates or none, and always both for a verified location.
    @model_validator(mode="after")
    def validate_coordinate_pair(self) -> TravelLocation:
        has_latitude = self.latitude is not None
        has_longitude = self.longitude is not None

        if has_latitude != has_longitude:
            raise ValueError(
                "latitude and longitude must either both be "
                "provided or both be omitted"
            )

        if self.verified and not (has_latitude and has_longitude):
            raise ValueError(
                "a verified location must include latitude " "and longitude"
            )

        return self

    # Tells whether a route can be planned to this location, which must be verified, unambiguous and
    # inside Sri Lanka.
    @property
    def is_route_ready(self) -> bool:
        return (
            self.verified and self.latitude is not None and self.longitude is not None
            and not self.verification_candidates
            and self.country_code in (None, "LK")
            and (self.gps_approximate is not True or self.gps_accuracy_metres is not None)
            and is_supported_coordinate(self.latitude, self.longitude, uncertainty_metres=self.gps_accuracy_metres or 0)
        )


class TravelRequestGroup(CamelModel):
    # Removes retired limits from older searches. The search and its choices stay, even if its
    # wording only described such a limit.
    @model_validator(mode="before")
    @classmethod
    def normalize_planning_constraints(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        cleaned = {key: value for key, value in data.items() if not obsolete_scope_key(key)}
        query = cleaned.get("query")
        if isinstance(query, str):
            supported, excluded = supported_planning_text(query)
            if excluded:
                defaults = {"attraction": "attractions", "restaurant": "restaurants", "hotel": "hotels"}
                cleaned["query"] = supported or defaults.get(cleaned.get("kind"), query)
        for field in ("preferences", "cuisine_preferences", "dietary_requirements", "food_avoidances", "meal_intents"):
            for key in {field, to_camel(field)}:
                values = cleaned.get(key)
                if isinstance(values, list) and all(isinstance(value, str) for value in values):
                    cleaned[key] = supported_preferences(values)
        return cleaned

    id: Identifier
    kind: TravelRequestKind

    query: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=500,
        ),
    ]

    preferences: list[ShortText] = Field(
        default_factory=list,
        max_length=50,
    )

    cuisine_preferences: list[ShortText] = Field(
        default_factory=list,
        max_length=30,
    )

    dietary_requirements: list[ShortText] = Field(
        default_factory=list,
        max_length=30,
    )

    food_avoidances: list[ShortText] = Field(
        default_factory=list,
        max_length=30,
    )

    meal_intents: list[ShortText] = Field(
        default_factory=list,
        max_length=30,
    )

    requested_count: int | None = Field(
        default=None,
        ge=1,
        le=MAXIMUM_REQUESTED_RECOMMENDATIONS,
        strict=True,
    )

    search_location: TravelLocation | None = None

    required: bool = True

    selected_place_ids: list[Identifier] = Field(
        default_factory=list,
    )

    # Removes blanks and repeated values from the lists.
    @field_validator(
        "preferences",
        "cuisine_preferences",
        "dietary_requirements",
        "food_avoidances",
        "meal_intents",
        "selected_place_ids",
    )
    @classmethod
    def normalize_unique_string_list(
        cls,
        values: list[str],
    ) -> list[str]:
        return _unique_strings(values)


class FixedTravelPlace(CamelModel):
    id: Identifier

    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=150,
        ),
    ]

    role: FixedTravelPlaceRole
    location: TravelLocation

    notes: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=500,
            ),
        ]
        | None
    ) = None

    confirmed: bool = True


class TravelContext(CamelModel):
    # Leaves out optional parts that have no value, so older trips keep their saved shape.
    @model_serializer(mode="wrap")
    def serialize_context(self, handler):
        result = handler(self)
        if not self.custom_constraints:
            result.pop("custom_constraints", None)
            result.pop("customConstraints", None)
        if self.use_usual_preferences is None:
            result.pop("use_usual_preferences", None)
            result.pop("useUsualPreferences", None)
        if self.destination_image is None:
            result.pop("destination_image", None)
            result.pop("destinationImage", None)
        if not self.travel_mode_required:
            result.pop("travel_mode_required", None)
            result.pop("travelModeRequired", None)
        for key in ("walking_limit_metres", "walking_limit_minutes"):
            if getattr(self, key) is None:
                result.pop(key, None)
                result.pop(to_camel(key), None)
        return result

    # Ignores retired limits, so older chats load without being rewritten. If that changes
    # anything, the confirmation is withdrawn, because approving an outdated summary must not
    # authorise a new plan.
    @model_validator(mode="before")
    @classmethod
    def normalize_planning_scope(cls, data: Any) -> Any:
        """Retired limits are ignored here, so older saved chats still load without
        being rewritten.
        """
        if not isinstance(data, dict):
            return data

        cleaned = normalize_legacy_travel({key: value for key, value in data.items() if not obsolete_scope_key(key)})
        for field in ("preferences", "accessibility_needs", "avoidances", "uncertainties", "missing_fields"):
            for key in {field, to_camel(field)}:
                values = cleaned.get(key)
                if isinstance(values, list) and all(isinstance(value, str) for value in values):
                    cleaned[key] = supported_preferences([value for value in values if not obsolete_scope_key(value)])
        for key in ("requestGroups", "request_groups"):
            if isinstance(cleaned.get(key), list):
                cleaned[key] = [TravelRequestGroup.normalize_planning_constraints(group) for group in cleaned[key]]
        summary = cleaned.get("confirmationSummary", cleaned.get("confirmation_summary"))
        if cleaned != data or (isinstance(summary, str) and supported_planning_text(summary)[1]):
            for field in ("is_confirmed", "confirmation_summary"):
                cleaned.pop(to_camel(field), None)
                cleaned.pop(field, None)
            if cleaned.get("stage") in {TravelContextStage.AWAITING_CONFIRMATION, TravelContextStage.CONFIRMED}:
                cleaned["stage"] = TravelContextStage.COLLECTING
        return normalize_legacy_party(cleaned)

    schema_version: int = Field(
        default=1,
        ge=1,
    )

    revision: int = Field(
        default=0,
        ge=0,
    )

    stage: TravelContextStage = TravelContextStage.COLLECTING

    starting_location: TravelLocation | None = None

    trip_start_date: date | None = None
    trip_end_date: date | None = None

    daily_start_time: LocalTimeText | None = None
    daily_end_time: LocalTimeText | None = None

    available_time_description: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=500,
            ),
        ]
        | None
    ) = None

    traveller_type: TravellerType | None = None

    travel_party_description: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=300,
            ),
        ]
        | None
    ) = None

    traveller_ages: list[Annotated[int, Field(strict=True, ge=0)]] = Field(
        default_factory=list, max_length=MAXIMUM_RECORDED_AGES,
    )

    travel_modes: list[ShortText] = Field(
        default_factory=list,
        max_length=10,
    )

    unresolved_travel_mode: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
    travel_mode_required: bool = False
    walking_limit_metres: int | None = Field(default=None, ge=0, le=100_000)
    walking_limit_minutes: int | None = Field(default=None, ge=1, le=1440)
    awaiting_trip_decision: bool = False
    use_usual_preferences: bool | None = None
    destination_image: Annotated[str, StringConstraints(pattern=r"^[a-z_]{2,40}$")] | None = None

    request_groups: list[TravelRequestGroup] = Field(
        default_factory=list,
        max_length=MAXIMUM_REQUEST_GROUPS,
    )

    preferences: list[ShortText] = Field(
        default_factory=list,
        max_length=100,
    )

    accessibility_needs: list[ShortText] = Field(
        default_factory=list,
        max_length=50,
    )

    avoidances: list[ShortText] = Field(
        default_factory=list,
        max_length=50,
    )
    custom_constraints: list[TripConstraint] = Field(default_factory=list, max_length=20)

    fixed_places: list[FixedTravelPlace] = Field(
        default_factory=list,
        max_length=30,
    )

    selected_place_ids: list[Identifier] = Field(
        default_factory=list,
    )

    missing_fields: list[ShortText] = Field(
        default_factory=list,
        max_length=50,
    )

    uncertainties: list[ShortText] = Field(
        default_factory=list,
        max_length=50,
    )

    confirmation_summary: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=4000,
            ),
        ]
        | None
    ) = None

    is_confirmed: bool = False
    allow_overlong_route: bool = False
    requires_complete_itinerary: bool = False

    # Removes blanks and repeated values from the lists.
    @field_validator(
        "travel_modes",
        "preferences",
        "accessibility_needs",
        "avoidances",
        "selected_place_ids",
        "missing_fields",
        "uncertainties",
    )
    @classmethod
    def normalize_unique_string_list(
        cls,
        values: list[str],
    ) -> list[str]:
        return _unique_strings(values)

    # Checks that the dates are in order, the IDs are unique and a confirmed trip is complete.
    @model_validator(mode="after")
    def validate_context_consistency(
        self,
    ) -> TravelContext:
        if (
            self.trip_start_date is not None
            and self.trip_end_date is not None
            and self.trip_end_date < self.trip_start_date
        ):
            raise ValueError("tripEndDate cannot be before tripStartDate")

        _require_unique_ids(
            self.request_groups,
            "requestGroups",
        )

        _require_unique_ids(
            self.fixed_places,
            "fixedPlaces",
        )

        if self.is_confirmed and not self.is_ready_for_confirmation:
            raise ValueError(
                "a confirmed context must be complete, "
                "verified, and free of uncertainties"
            )

        return self

    # Finds the hotel that the traveller booked elsewhere.
    @property
    def booked_planning_base(self) -> FixedTravelPlace | None:
        return next((place for place in self.fixed_places if place.role is FixedTravelPlaceRole.DAILY_BASE
                     and place.id.startswith("booked-base-")), None)

    # Returns the booked hotel only when its location is verified.
    @property
    def verified_booked_base(self) -> FixedTravelPlace | None:
        base = self.booked_planning_base
        return base if base and base.confirmed and base.location.is_route_ready else None

    # Tells whether a daily base can be used for routes.
    @property
    def has_route_ready_daily_base(self) -> bool:
        return any(
            place.role is FixedTravelPlaceRole.DAILY_BASE
            and place.confirmed
            and place.location.is_route_ready
            for place in self.fixed_places
        )

    # Tells whether the end of the trip can be used for routes.
    @property
    def has_route_ready_final_ending_location(self) -> bool:
        return any(
            place.role is FixedTravelPlaceRole.END_POINT
            and place.confirmed
            and place.location.is_route_ready
            for place in self.fixed_places
        )

    # Tells whether every search has a usable area, either its own or the starting point.
    @property
    def has_route_ready_search_locations(self) -> bool:
        if not self.request_groups:
            return False

        has_fallback_search_location = (
            self.starting_location is not None
            and self.starting_location.is_route_ready
        ) or self.has_route_ready_daily_base

        return all(
            (
                group.search_location.is_route_ready
                if group.search_location is not None
                else has_fallback_search_location
            )
            for group in self.request_groups
        )

    # Tells whether both dates are known and in order.
    @property
    def has_valid_trip_period(self) -> bool:
        return (
            self.trip_start_date is not None
            and self.trip_end_date is not None
            and self.trip_end_date >= self.trip_start_date
        )

    # Tells whether the trip lasts more than one day.
    @property
    def is_multi_day(self) -> bool:
        return (self.trip_start_date is not None and self.trip_end_date is not None
                and self.trip_start_date < self.trip_end_date)

    # Tells whether a longer trip can start and end at a hotel, even one that is still to be chosen.
    @property
    def can_plan_overnight_base(self) -> bool:
        return self.is_multi_day and bool(
            self.verified_booked_base
            or any(place.confirmed and place.location.is_route_ready
                   and place.role in {FixedTravelPlaceRole.DAILY_BASE, FixedTravelPlaceRole.OVERNIGHT_STOP}
                   for place in self.fixed_places)
            or any(group.kind is TravelRequestKind.HOTEL for group in self.request_groups)
                and self.has_route_ready_search_locations
        )

    # Tells whether dates are needed. A simple search without any date or time does not need them.
    @property
    def requires_trip_period(self) -> bool:
        return (
            self.requires_complete_itinerary
            or not self.request_groups
            or any(value is not None for value in (
                self.trip_start_date, self.trip_end_date, self.daily_start_time,
                self.daily_end_time, self.available_time_description,
            ))
        )

    # Tells whether everything is known and verified, so the summary can be confirmed.
    @property
    def is_ready_for_confirmation(self) -> bool:
        if self.requires_complete_itinerary:
            location_roles_ready = (
                (self.starting_location.is_route_ready if self.starting_location is not None
                 else self.verified_booked_base is not None or self.can_plan_overnight_base)
                and (self.has_route_ready_final_ending_location if any(
                    place.role is FixedTravelPlaceRole.END_POINT for place in self.fixed_places
                ) else self.verified_booked_base is not None or self.can_plan_overnight_base)
            )
        else:
            location_roles_ready = self.has_route_ready_search_locations

        trip_period_ready = (
            self.has_valid_trip_period
            if self.requires_trip_period
            else True
        )

        return (
            bool(self.request_groups)
            and all(
                location.is_route_ready
                for location in [
                    *([self.starting_location] if self.starting_location is not None else []),
                    *(g.search_location for g in self.request_groups if g.search_location is not None),
                    *(p.location for p in self.fixed_places),
                ]
            )
            and location_roles_ready
            and trip_period_ready
            and not self.missing_fields
            and not self.uncertainties
            and self.unresolved_travel_mode is None
        )


class AssistantConversationMessage(CamelModel):
    id: Identifier
    sequence: int = Field(ge=0)
    type: ConversationMessageType
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16000)]
    created_at: AwareDatetime | None = None

    data: dict[str, Any] = Field(
        default_factory=dict,
    )

    # Cleans the cards of retired providers in older messages.
    @field_validator("data", mode="before")
    @classmethod
    def ignore_retired_card_data(cls, value: Any) -> Any:
        return strip_retired_card_data(value)

    # Limits the length of normal messages and refuses a loading message, which only the
    # app may create.
    @model_validator(mode="after")
    def reject_client_only_message_types(
        self,
    ) -> AssistantConversationMessage:
        if self.type is not ConversationMessageType.ITINERARY and len(self.text) > 4000:
            raise ValueError("non-itinerary assistant messages cannot exceed 4000 characters")
        if self.type is ConversationMessageType.LOADING:
            raise ValueError("the backend cannot return a loading message")

        return self


class ConversationTurnResponse(CamelModel):
    request_id: Identifier
    chat_id: Identifier
    turn_id: Identifier

    accepted_traveller_message_id: Identifier

    context_revision: int = Field(ge=0)

    next_action: ConversationNextAction
    context: TravelContext

    assistant_messages: list[AssistantConversationMessage] = Field(
        min_length=1,
        max_length=50,
    )

    suggested_chat_title: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=100,
            ),
        ]
        | None
    ) = None

    created_at: AwareDatetime

    metadata: dict[str, Any] = Field(
        default_factory=dict,
    )

    # Checks that the reply belongs to one revision and that its messages have unique IDs
    # and an order.
    @model_validator(mode="after")
    def validate_response_consistency(
        self,
    ) -> ConversationTurnResponse:
        if self.context.revision != self.context_revision:
            raise ValueError("context.revision must match " "contextRevision")

        _require_unique_ids(
            self.assistant_messages,
            "assistantMessages",
        )

        sequences = [message.sequence for message in self.assistant_messages]

        if len(sequences) != len(set(sequences)):
            raise ValueError("assistantMessages must use unique " "sequence values")

        self.assistant_messages.sort(key=lambda message: message.sequence)

        return self


# Removes blanks and repeats while keeping the order, ignoring upper and lower case.
def _unique_strings(
    values: list[str],
) -> list[str]:
    unique_values: list[str] = []
    seen: set[str] = set()

    for value in values:
        normalized = value.strip()
        comparison_value = normalized.casefold()

        if not normalized or comparison_value in seen:
            continue

        seen.add(comparison_value)
        unique_values.append(normalized)

    return unique_values


# Raises an error when two items share an ID.
def _require_unique_ids(
    items: list[Any],
    field_name: str,
) -> None:
    identifiers = [item.id for item in items]

    if len(identifiers) != len(set(identifiers)):
        raise ValueError(f"{field_name} must use unique identifiers")
