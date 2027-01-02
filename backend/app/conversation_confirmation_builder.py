"""Writes the trip summary that the traveller is asked to confirm."""

from __future__ import annotations

from datetime import date, time

from app.conversation_models import (
    FixedTravelPlaceRole,
    TravelContext,
    TravelLocation,
    TravelLocationSource,
    TravelRequestGroup,
    TravelRequestKind,
    TravellerType,
)
from app.conversation_preference_rules import (
    NO_SPECIFIC_PREFERENCE,
)
from app.transport import MODE_LABELS, route_mode, short_walks, walking_limit_text

TRAVELLER_TYPE_LABELS: dict[TravellerType, str] = {
    TravellerType.SOLO_TRAVELLER: "Solo traveller",
    TravellerType.COUPLE: "Couple",
    TravellerType.FAMILY: "Family",
    TravellerType.FRIENDS_GROUP: "Friends group",
    TravellerType.SENIOR_TRAVELLERS: "Senior travellers",
}

GROUP_SINGULAR_LABELS: dict[TravelRequestKind, str] = {
    TravelRequestKind.ATTRACTION: "Attraction",
    TravelRequestKind.RESTAURANT: "Restaurant",
    TravelRequestKind.HOTEL: "Hotel",
}

GROUP_PLURAL_LABELS: dict[TravelRequestKind, str] = {
    TravelRequestKind.ATTRACTION: "Attractions",
    TravelRequestKind.RESTAURANT: "Restaurants",
    TravelRequestKind.HOTEL: "Hotels",
}

FIXED_PLACE_LABELS: dict[FixedTravelPlaceRole, str] = {
    FixedTravelPlaceRole.DAILY_BASE: "Daily base",
    FixedTravelPlaceRole.REQUIRED_STOP: "Required stop",
    FixedTravelPlaceRole.START_POINT: "Fixed start point",
    FixedTravelPlaceRole.OVERNIGHT_STOP: "Overnight stop",
}

MAXIMUM_CONFIRMATION_LENGTH = 4000


# Writes the summary the traveller is asked to confirm. A summary that is too long is an error,
# because a shortened one could hide a detail.
def build_confirmation_summary(
    context: TravelContext,
) -> str:
    if not context.is_ready_for_confirmation:
        raise ValueError("The travel context is not ready for confirmation.")

    sections = ["Please confirm these trip details:"]

    if context.request_groups:
        sections.append(_recommendation_section(context.request_groups))

    trip_lines = _trip_detail_lines(context)
    if context.use_usual_preferences:
        trip_lines.append("• Saved preferences: Use where relevant. Details supplied in this chat take priority.")

    if trip_lines:
        sections.append("\n".join(["Trip details", "", *trip_lines]))

    sections.append(
        "Please confirm these details or tell me what you would like to change."
    )

    summary = "\n\n".join(sections)

    if len(summary) > MAXIMUM_CONFIRMATION_LENGTH:
        raise ValueError(
            "The confirmation summary exceeds "
            f"{MAXIMUM_CONFIRMATION_LENGTH} characters."
        )

    return summary


# Lists the searches, with a simpler layout when there is only one.
def _recommendation_section(
    groups: list[TravelRequestGroup],
) -> str:
    if len(groups) == 1:
        group = groups[0]
        title = f"{GROUP_SINGULAR_LABELS[group.kind]} recommendations"
        details = _request_group_detail_lines(group)

        return "\n".join(
            [
                title,
                "",
                *[f"• {detail}" for detail in details],
            ]
        )

    lines = ["Recommendations"]

    for group in groups:
        lines.extend(
            [
                "",
                f"• {GROUP_PLURAL_LABELS[group.kind]}",
                *[
                    f"  {detail}"
                    for detail in _request_group_detail_lines(group)
                ],
            ]
        )

    return "\n".join(lines)


# Lists what one search will look for. Without a preference it says that Trip Logic chooses.
def _request_group_detail_lines(
    group: TravelRequestGroup,
) -> list[str]:
    lines: list[str] = []

    if group.search_location is not None:
        lines.append(f"Location: {group.search_location.display_name}")

    if group.requested_count is not None:
        lines.append(f"Number requested: {group.requested_count}")

    generic_preference = any(
        value.casefold() == NO_SPECIFIC_PREFERENCE.casefold()
        for value in group.preferences
    )
    specific_preferences = [
        value
        for value in group.preferences
        if value.casefold() != NO_SPECIFIC_PREFERENCE.casefold()
    ]

    if group.kind is TravelRequestKind.RESTAURANT:
        if group.cuisine_preferences:
            lines.append(
                "Cuisine: "
                f"{_format_values(group.cuisine_preferences)}"
            )
        elif generic_preference:
            lines.append("Cuisine: No preference — Trip Logic chooses")

        if group.meal_intents:
            lines.append(f"Meal: {_format_values(group.meal_intents)}")

        if group.dietary_requirements:
            lines.append(
                "Dietary requirements: "
                f"{_format_values(group.dietary_requirements)}"
            )

        if group.food_avoidances:
            lines.append(
                "Food avoidances: "
                f"{_format_values(group.food_avoidances)}"
            )

    elif generic_preference:
        lines.append("Preferences: No preference — Trip Logic chooses")

    if specific_preferences:
        lines.append(f"Preferences: {_format_values(specific_preferences)}")

    return lines


# Describes the route in one sentence when the traveller named places on the way, such as "Your trip
# starts in Colombo, passes through Nuwara Eliya and ends in Ella."
def route_sentence(context: TravelContext) -> str | None:
    # Names a place without its region.
    def name(location: TravelLocation, given: str) -> str:
        return "your current location" if location.source is TravelLocationSource.CURRENT else given.split(",")[0].strip()

    parts: list[str] = []
    for place in context.fixed_places:
        if place.role is not FixedTravelPlaceRole.REQUIRED_STOP:
            continue
        verb = "passes through" if place.notes == "Transit point" else "stops in"
        if parts and parts[-1].startswith(verb):
            parts[-1] += f", then {name(place.location, place.name)}"
        else:
            parts.append(f"{verb} {name(place.location, place.name)}")
    if not parts:
        return None
    if (start := context.starting_location) is not None:
        parts.insert(0, f"starts {'from' if start.source is TravelLocationSource.CURRENT else 'in'} {name(start, start.display_name)}")
    end = next((place for place in context.fixed_places if place.role is FixedTravelPlaceRole.END_POINT), None)
    if end is not None:
        parts.append(f"ends {'at' if end.location.source is TravelLocationSource.CURRENT else 'in'} {name(end.location, end.name)}")
    return "Your trip " + (f"{', '.join(parts[:-1])} and {parts[-1]}" if len(parts) > 1 else parts[0]) + "."


# Lists the places, dates, times, travellers and requirements that apply to the whole trip.
def _trip_detail_lines(
    context: TravelContext,
) -> list[str]:
    lines: list[str] = []

    if context.starting_location is not None:
        lines.append(
            f"• Starting location: {context.starting_location.display_name}"
        )

    if route := route_sentence(context):
        lines.append(f"• Route: {route}")

    for place in context.fixed_places:
        if place == context.booked_planning_base:
            stay = f" ({place.notes})" if place.notes else ""
            lines.append(f"• Already-booked hotel planning base: {place.location.display_name}{stay}")
            continue
        if place.role is FixedTravelPlaceRole.END_POINT:
            lines.append(f"• Final ending location: {place.name}")
            continue

        label = FIXED_PLACE_LABELS.get(place.role)

        if label is not None:
            lines.append(f"• {label}: {place.name}")

    if context.trip_start_date is not None and context.trip_end_date is not None:
        if context.trip_start_date == context.trip_end_date:
            lines.append(f"• Date: {_format_date(context.trip_start_date)}")
        else:
            lines.append(
                "• Dates: "
                f"{_format_date(context.trip_start_date)} to "
                f"{_format_date(context.trip_end_date)}"
            )
    elif context.trip_start_date is not None:
        lines.append(f"• Start date: {_format_date(context.trip_start_date)}")
    elif context.trip_end_date is not None:
        lines.append(f"• End date: {_format_date(context.trip_end_date)}")

    if context.daily_start_time is not None:
        lines.append(
            "• Daily start time: "
            f"{_format_time(context.daily_start_time)}"
        )

    if context.daily_end_time is not None:
        lines.append(
            "• Final arrival deadline: "
            f"{_format_time(context.daily_end_time)}"
        )

    if context.requires_complete_itinerary and context.is_multi_day:
        if context.daily_start_time is None or context.daily_end_time is None:
            lines.append("• Multi-day scheduling uses 9:00 AM to 6:00 PM where a time was not supplied.")
        if (context.starting_location is None or not context.has_route_ready_final_ending_location
                and context.booked_planning_base is None):
            lines.append("• Verified accommodation will supply any missing route endpoints after selection.")

    if (
        context.available_time_description is not None
        and not (
            context.daily_start_time is not None
            and context.daily_end_time is not None
        )
    ):
        lines.append(
            "• Available time: "
            f"{_humanize_value(context.available_time_description)}"
        )

    traveller_description = _traveller_description(context)

    if traveller_description is not None:
        lines.append(f"• Travellers: {traveller_description}")

    if context.travel_modes:
        lines.append(
            f"• Travel mode: {', '.join(MODE_LABELS.get(mode, mode) for mode in context.travel_modes)}"
            + (" only" if context.travel_mode_required else "")
            + (" (wheelchair routes)" if route_mode(context.travel_modes[0], context.accessibility_needs) == "wheelchair" else "")
        )
    if (rule := short_walks(context)) and not context.travel_mode_required:
        distance = walking_limit_text(context) or f"Up to {rule.metres / 1000:g} km at a time"
        lines.append(f"• Short walks: {distance}, when quicker than waiting for a bus")
    elif limit := walking_limit_text(context):
        lines.append(f"• Walking limit: {limit}")

    if context.preferences:
        lines.append(f"• General preferences: {_format_values(context.preferences)}")

    if context.accessibility_needs:
        lines.append(
            "• Accessibility needs: "
            f"{_format_values(context.accessibility_needs)}"
        )

    if context.avoidances:
        lines.append(f"• General avoidances: {_format_values(context.avoidances)}")
    if context.custom_constraints:
        labels = {"all": "all relevant places", "hotel": "hotels", "attraction": "attractions", "restaurant": "restaurants"}
        lines.extend(dict.fromkeys(
            f"• {item.strength.capitalize()} constraint ({item.subject or labels[item.scope]}): {item.wording}"
            + (f" — {item.route_limit_label}" if item.route_limit_label else "")
            + (" — provider verification unavailable" if item.kind == "unverified" else "")
            for item in context.custom_constraints
        ))

    return lines


# Describes who is travelling and leaves out repeated words. "Solo" adds nothing to "Solo
# traveller", but "Family and colleagues" does add to "Family".
def _traveller_description(
    context: TravelContext,
) -> str | None:
    values: list[str] = []

    if context.traveller_type is not None:
        values.append(TRAVELLER_TYPE_LABELS[context.traveller_type])

    if context.travel_party_description is not None:
        party = _humanize_value(context.travel_party_description)
        if not values or not set(party.casefold().split()) - {"a", "an", "the"} <= set(values[0].casefold().split()):
            values.append(party)

    if context.traveller_ages:
        values.append("Supplied ages: " + ", ".join(map(str, context.traveller_ages)))

    return ", ".join(values) if values else None


# Writes a date such as "5 January 2027" without a leading zero.
def _format_date(value: date) -> str:
    return f"{value.day} {value.strftime('%B')} {value.year}"


# Turns a saved 24-hour time into the 12-hour form used in the summary.
def _format_time(value: str) -> str:
    parsed = time.fromisoformat(value)
    hour = parsed.hour
    suffix = "AM" if hour < 12 else "PM"
    display_hour = hour % 12 or 12

    return f"{display_hour}:{parsed.minute:02d} {suffix}"


# Turns a saved value such as "local_food" into readable text.
def _humanize_value(value: str) -> str:
    normalized = " ".join(value.replace("_", " ").strip().split())

    if not normalized:
        return normalized

    return normalized[:1].upper() + normalized[1:]


# Joins several values into one readable list.
def _format_values(values: list[str]) -> str:
    return ", ".join(
        humanized
        for value in values
        if (humanized := _humanize_value(value))
    )
