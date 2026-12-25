"""Lists traveller requests that a place does not meet or cannot confirm."""

# Tells whether the weather or a requirement speaks clearly against a place.
def has_conflict(place):
    return ((place.get("weatherSuitability") or {}).get("status") == "unsuitable"
            or any(item["status"] == "conflict" for item in place.get("suitabilityWarnings", [])))


# Lists what does not fit or could not be checked, with the most serious points first. Travel time
# is a warning only when the traveller gave the time they have.
def suitability_warnings(place, request=None, unverified_preferences=()):
    if request is None and "suitabilityWarnings" in place:
        return place["suitabilityWarnings"]
    warnings = []
    timing = getattr(request, "conversation_timing", None)
    time_limited = bool(timing and timing[0] is not None)

    # Adds one warning with its source.
    def add(status, text, source):
        warnings.append({"status": status, "message": text, "evidence": source})

    route = place.get("route") or {}
    if route.get("timeFeasible") is False:
        add("conflict", "The travel and visit take longer than the time you have.", "")
    elif route.get("available") is not True and time_limited and getattr(request, "route_origin", None) is not None:
        add("unknown", "I couldn't check whether the travel fits the time you have.", "")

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
                sources)
    if not access.get("attributes") and access.get("status") in access_status:
        add(access_status[access["status"]], "I couldn't confirm the access here. Check with the place before you go.", "")

    for check in place.get("constraintEvidence", []):
        if check.get("status") in {"unknown", "conflict"}:
            preferred = check["strength"] != "required"
            status = "caution" if preferred and check["status"] == "conflict" else check["status"]
            wish = "You prefer" if preferred else "You need"
            add(status, f"{wish}: {check['requirement']}. {check.get('evidence') or ''}".strip(), "")

    if unverified_preferences:
        add("unknown", f"I couldn't confirm: {', '.join(unverified_preferences)}. The map data doesn't say, "
            "so check with the place before you go.", "")

    order = {"conflict": 0, "caution": 1, "unknown": 2}
    return sorted(warnings, key=lambda item: order[item["status"]])
