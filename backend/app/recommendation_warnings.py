"""Requests that a place does not meet or that could not be confirmed, with the evidence."""


def has_conflict(place):
    """Whether something rules the place out, including bad weather, which is not a card warning."""
    return ((place.get("weatherSuitability") or {}).get("status") == "unsuitable"
            or any(item["status"] == "conflict" for item in place.get("suitabilityWarnings", [])))


def suitability_warnings(place, request=None, unverified_preferences=()):
    if request is None and "suitabilityWarnings" in place:
        return place["suitabilityWarnings"]
    warnings = []
    # Travel time is a warning only when the traveller gave the time they have.
    timing = getattr(request, "conversation_timing", None)
    time_limited = bool(timing and timing[0] is not None)

    def add(status, text, source):
        warnings.append({"status": status, "message": text, "evidence": source})

    route = place.get("route") or {}
    if route.get("timeFeasible") is False:
        add("conflict", "Travel, visit and extra time for delays exceed the available time.", "Directed route estimate and trip timing")
    elif route.get("available") is not True and time_limited:
        add("unknown", "Travel feasibility could not be verified.", "Complete route estimate unavailable")

    access = place.get("venueAccessibility") or {}
    access_status = {"unsuitable": "conflict", "limited": "caution", "unknown": "unknown"}
    for attribute in access.get("attributes", []):
        if attribute.get("status") in access_status:
            sources = "; ".join(dict.fromkeys(
                f"{source['source']} ({source['date']})" if source.get("date") else source["source"]
                for source in attribute.get("sources", []) if source.get("source")
            ))
            add(access_status[attribute["status"]],
                f"{attribute['label'].capitalize()}: {attribute['reason']}",
                sources or "Venue-specific evidence unavailable")
    if not access.get("attributes") and access.get("status") in access_status:
        add(access_status[access["status"]], "Venue access remains uncertain.", "Venue-specific evidence incomplete")

    for check in place.get("constraintEvidence", []):
        if check.get("status") in {"unknown", "conflict"}:
            strength = "Required" if check["strength"] == "required" else "Preferred"
            status = "caution" if strength == "Preferred" and check["status"] == "conflict" else check["status"]
            detail = "not met" if check["status"] == "conflict" else "unverified"
            add(status, f"{strength} condition {detail}: {check['requirement']}", check.get("evidence") or "Evidence unavailable")

    if unverified_preferences:
        add("unknown", f"Could not verify: {', '.join(unverified_preferences)}.",
            "Search matches do not establish venue facilities or ingredients")

    order = {"conflict": 0, "caution": 1, "unknown": 2}
    return sorted(warnings, key=lambda item: order[item["status"]])
