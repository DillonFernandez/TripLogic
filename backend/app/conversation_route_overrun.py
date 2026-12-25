"""Records when a traveller accepts a route that runs over their time."""

import re
from typing import Any

from app.conversation_itinerary_builder import SelectedRouteOverrun, _format_duration
from app.conversation_models import TravelContext
from app.conversation_recommendation_pages import context_key


# Tells whether the traveller clearly accepts that the route takes too long. A plain yes
# is not enough.
def explicitly_accepts_overrun(text: str) -> bool:
    return bool(re.fullmatch(
        r"\s*(?:(?:i |we )?accept (?:this |the )?(?:route |time )?overrun|"
        r"(?:please )?continue despite (?:this |the )?overrun)\s*[.!]?\s*", text, re.I,
    ))


# Tells whether the traveller declines the longer route.
def explicitly_declines_overrun(text: str) -> bool:
    return bool(re.fullmatch(
        r"\s*(?:no|(?:i |we )?(?:reject|decline|do not accept|don't accept) "
        r"(?:this |the )?(?:route |time )?overrun)\s*[.!]?\s*", text, re.I,
    ))


# Collects what the offer was based on, so it cannot be accepted after the trip has changed.
def _binding(context: TravelContext, pages: dict) -> dict:
    return {
        "contextKey": context_key(context),
        "poolDigest": pages["poolDigest"],
        "selectedIds": context.selected_place_ids,
        "groups": {group.id: group.selected_place_ids for group in context.request_groups
                   if group.selected_place_ids},
    }


# Saves the finished itinerary with its warning until the traveller decides.
def overrun_offer(warning: SelectedRouteOverrun, context: TravelContext, pages: dict) -> dict:
    return {
        "binding": _binding(context, pages),
        "text": warning.itinerary_text,
        "itinerary": warning.itinerary_data,
        "details": warning.details(),
    }


# Returns the saved itinerary with a clear note, if the offer still fits the trip.
def accepted_itinerary(
    context: TravelContext, pages: dict,
) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    pending = pages.get("pendingRouteOverrun")
    if not isinstance(pending, dict) or pending.get("binding") != _binding(context, pages):
        return None
    details = {**pending["details"], "accepted": True}
    warning = (
        f"Accepted time overrun. This itinerary needs {_format_duration(details['requiredSeconds'])}, "
        f"which is {_format_duration(details['additionalSeconds'])} beyond the "
        f"{_format_duration(details['availableSeconds'])} you allowed."
    )
    return f"{warning}\n\n{pending['text']}", {**pending["itinerary"], "routeOverrun": details}, details
