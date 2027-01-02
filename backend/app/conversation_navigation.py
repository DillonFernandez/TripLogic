"""Prepares map directions from a finished itinerary."""

from app.sri_lanka_boundary import is_supported_coordinate


# Prepares the points for the map button. Returns None unless every chosen place is really in the
# itinerary, so the map never shows an incomplete route.
def navigation_plan(context, itinerary: dict, revision: int) -> dict | None:
    selected = {identity for group in context.request_groups for identity in group.selected_place_ids}
    if not selected or not context.is_confirmed or itinerary.get("travelMode") not in context.travel_modes:
        return None
    days = itinerary.get("days") or [itinerary]
    if any(not all(key in day for key in ("date", "base", "endpoint", "stops")) for day in days):
        return None
    visited = {stop.get("id") for day in days for stop in day["stops"]}
    visited.update(stay.get("id") for stay in itinerary.get("overnightStays", []))
    if selected - visited:
        return None
    routes = []
    for day in days:
        points = [day["base"], *day["stops"], day["endpoint"]]
        if any(not is_supported_coordinate(point.get("latitude"), point.get("longitude")) for point in points):
            return None
        routes.append({"date": day["date"], "points": [
            {key: point[key] for key in ("name", "latitude", "longitude")} for point in points
        ], **({"legModes": day["legModes"]} if day.get("legModes") else {})})
    return {"revision": revision, "travelMode": itinerary["travelMode"], "days": routes,
            **({"wheelchairRoute": True} if itinerary.get("wheelchairRoute") else {})}
