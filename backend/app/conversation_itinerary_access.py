"""Apply independently verified venue access to the confirmed plan."""

from datetime import date

from app.venue_accessibility import ACCESS_ORDER, assess_venue_accessibility


def fixed_place_access(
    place, context, today: date, *, accommodation: bool = False, specific_needs: tuple[str, ...] | None = None,
) -> dict | None:
    location = place.location
    facts = {
        "name": location.provider_venue_name,
        "latitude": location.latitude,
        "longitude": location.longitude,
        "location": {"locality": location.locality_name, "country": location.country_code},
        "categories": [{"name": name} for name in location.provider_venue_categories],
    }
    needs, mode = ((tuple(context.accessibility_needs), context.travel_modes[0])
                   if specific_needs is None else (specific_needs, None))
    kinds = ("hotel",) if accommodation else ("attraction", "restaurant", "hotel")
    assessments = [assess_venue_accessibility(facts, kind, needs, mode, today=today) for kind in kinds]
    # A fixed stop can come from any supported venue type, or lack category
    # evidence altogether. Only an actual matched source can improve its status.
    matched = next((item for item in assessments if item and any(attr.sources for attr in item.attributes)), None)
    resolved = matched or assessments[0]
    return resolved.payload() if resolved is not None else None


def access_barrier(name: str, evidence: dict | None) -> str | None:
    if evidence is None or evidence["status"] != "unsuitable":
        return None
    labels = [item["label"] for item in evidence["attributes"] if item["status"] == "unsuitable"]
    return (
        f"{name} has a documented barrier for a requested accessibility need ({', '.join(labels)}). "
        "Your selection is saved. Which stop or accessibility requirement would you like to change?"
    )


def access_order_penalty(stops) -> int:
    """Count lower-evidence visits put before stronger-evidence visits."""
    levels = [ACCESS_ORDER.get(stop["venueAccessibilityStatus"], 0) for stop in stops]
    return sum(prior > current for index, current in enumerate(levels) for prior in levels[:index])


def access_notices(stops) -> list[str]:
    notices = []
    for status in ("supported", "limited", "unknown"):
        names = list(dict.fromkeys(stop["name"] for stop in stops if stop["venueAccessibilityStatus"] == status))
        if names:
            lead = {"supported": "Venue evidence supports the requested access at ",
                    "limited": "Venue accessibility evidence is limited at ",
                    "unknown": "Venue accessibility is unverified at "}[status]
            notices.append(lead + ", ".join(names) + ".")
    if any(stop["venueAccessibilityStatus"] in {"limited", "unknown"} for stop in stops):
        notices.append("If any unverified facility is essential, confirm it directly or ask to change the stop.")
    return notices
