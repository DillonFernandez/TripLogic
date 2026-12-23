"""Material suitability findings with the evidence needed to interpret them."""


def suitability_warnings(place, request=None, unverified_preferences=()):
    if request is None and "suitabilityWarnings" in place:
        return place["suitabilityWarnings"]
    warnings = []

    def add(status, text, source):
        warnings.append({"status": status, "message": text, "evidence": source})

    route = place.get("route") or {}
    if route.get("timeFeasible") is False:
        add("conflict", "Travel, visit and extra time for delays exceed the available time.", "Directed route estimate and trip timing")
    elif route.get("available") is not True and (route or request is not None and request.visit_date is not None):
        add("unknown", "Travel feasibility could not be verified.", "Complete route estimate unavailable")

    weather = place.get("weatherSuitability") or {}
    weather_status = {"unsuitable": "conflict", "caution": "caution", "unknown": "unknown"}
    if weather.get("status") in weather_status and weather.get("message") and not weather.get("needsDate"):
        add(weather_status[weather["status"]], weather["message"],
            "Forecast for the requested visit period" if weather["status"] != "unknown" else "Forecast evidence unavailable")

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
