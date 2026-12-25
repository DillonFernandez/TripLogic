"""Uses the current location only when the traveller asks for it."""

import re

from app.conversation_models import TravelContext, TravelLocation, TravelLocationSource
from app.conversation_extraction_models import (
    ConversationInterpretation,
    ConversationInterpretationAction,
    ExtractedLocationSource,
    PatchOperation,
    StartingLocationPatch,
    TravelContextPatch,
)

_GPS = r"(?:(?:(?:my|our|the|device) )?(?:current|live|gps|device)(?: (?:gps|device))? location|(?:my |our |the )?gps(?! (?:navigation|signal|technology|tracker)))"
_NEGATIVE = re.compile(r"\b(?:not|never|don't|dont|without|avoid|disable|turn off|instead of)\b")
_REQUEST = re.compile(rf"\b(?:use|take|get|retrieve|access|start (?:at|from)|end at|finish at|depart from) {_GPS}\b")
_INFORMATION = re.compile(r"^(?:what|why|where|how|is|was|did|does|do|should|(?:can|could|would) you (?:tell|explain|show))\b")
_SIMPLE = re.compile(
    rf"^(?:(?:please|can you|could you|would you) )?"
    rf"(?:use|take|get|retrieve|access|start (?:at|from)|end at|finish at|depart from) {_GPS}"
    r"(?: (?:as|for) (?:the |my |our )?(?:trip )?(?:start(?:ing)?|end(?:ing)?|finish|departure|arrival)(?: (?:point|location|destination))?)?"
    r"(?: please)?[.!?]*$",
)
_END = re.compile(
    rf"\b(?:(?:end|finish|arrive) (?:at|in) {_GPS}|{_GPS} (?:as|for) (?:the |my |our )?(?:trip )?(?:end(?:ing)?|finish|arrival|final destination))\b"
)


_NEAR_ME = re.compile(
    rf"\b(?:near(?:by|est)?|close(?:st)?|next|around|surrounding)(?: to)? (?:me|us|here|where (?:i am|i'm|we are|we're)|(?:my|our) (?:exact |own )?location|{_GPS})\b"
)
_BARE_NEARBY = re.compile(r"\b(?:nearby|close by|around here)(?: (?:please|today|tomorrow|tonight|now|right now))*[.!?]*$")
_NAMED_AREA = re.compile(r"\b(?:in|at|from|to|around|near|of|visiting)\s+(?!the\b|an?\b|my\b|our\b|here\b|me\b|us\b)\w")
_NOT_A_SEARCH = re.compile(r"\b(?:weather|forecast|rain\w*|temperature|add|another|one more)\b")
SEARCH_TARGET = "search_location"
_GPS_AREA = "Current GPS search area"


# Finds out what the current location is needed for and whether the message asks for nothing
# else. The search wording must stay in step with lib/services/gps_chat_intent.dart, which
# attaches the location.
def gps_location_target(text: str, *, has_area: bool = False) -> tuple[str | None, bool]:
    normalized = " ".join(text.casefold().replace("’", "'").split())
    if not _NEGATIVE.search(normalized) and not _NOT_A_SEARCH.search(normalized) and not _REQUEST.search(normalized) and (
        _NEAR_ME.search(normalized)
        or not has_area and _BARE_NEARBY.search(normalized) and not _NAMED_AREA.search(normalized)
    ):
        return SEARCH_TARGET, False
    if (_NEGATIVE.search(normalized) or _INFORMATION.search(normalized)
            or not _REQUEST.search(normalized)):
        return None, False
    target = "final_ending_location" if _END.search(normalized) else "starting_location"
    return target, bool(_SIMPLE.fullmatch(normalized))


# Tells whether the trip already has a place to search around.
def has_search_area(context: TravelContext) -> bool:
    return context.starting_location is not None or any(
        group.search_location is not None for group in context.request_groups)


# Chooses the phone's location, or a current location that already is the starting point.
def gps_search_area(device_location, context: TravelContext) -> TravelLocation | None:
    """The phone's location, or the one already used as the trip's starting point."""
    from app.conversation_context_patcher import current_device_location

    if device_location is not None:
        return current_device_location(device_location)
    start = context.starting_location
    return start if start is not None and start.source is TravelLocationSource.CURRENT and start.is_route_ready else None


# Moves the searches named in this message to the area, or every search when none was named.
def search_groups_at(context: TravelContext, area: TravelLocation) -> TravelContext:
    """Moves the groups named in this message, or every group when none was named."""
    named = [group for group in context.request_groups
             if group.search_location is not None and group.search_location.display_name == _GPS_AREA]
    if not context.request_groups:
        return context.model_copy(update={"starting_location": area})
    moved = {group.id for group in named or context.request_groups}
    return context.model_copy(update={"request_groups": [
        group.model_copy(update={"search_location": area}) if group.id in moved else group
        for group in context.request_groups
    ]})


# Adds the current location to what the AI understood and removes its question about the place,
# because the phone answers it.
def apply_gps_target(interpretation: ConversationInterpretation, target: str) -> ConversationInterpretation:
    patch = interpretation.context_patch or TravelContextPatch()
    if target == SEARCH_TARGET:
        updates = {field: None for field in ("starting_location", "final_ending_location")
                   if getattr(patch, field) is not None and getattr(patch, field).operation is PatchOperation.SET
                   and (getattr(patch, field).source is ExtractedLocationSource.CURRENT
                        or _NEAR_ME.search(f"near {(getattr(patch, field).search_text or '').casefold()}"))}
        if patch.request_groups is not None:
            updates["request_groups"] = patch.request_groups.model_copy(update={"groups": [
                group.model_copy(update={"search_location_text": _GPS_AREA})
                if group.search_location_text is None
                or re.search(r"\b(?:me|us|here|nearby|current|gps|location)\b", group.search_location_text.casefold())
                else group for group in patch.request_groups.groups
            ]})
        action = interpretation.action
        if action in {ConversationInterpretationAction.UNKNOWN, ConversationInterpretationAction.CONFIRM_SUMMARY,
                      ConversationInterpretationAction.USE_CURRENT_LOCATION, ConversationInterpretationAction.SEARCH_LOCATION}:
            action = ConversationInterpretationAction.CONTINUE_CURRENT_REQUEST
        return interpretation.model_copy(update={
            "context_patch": patch.model_copy(update=updates), "action": action,
            "uncertainties": [value for value in interpretation.uncertainties
                              if not re.search(r"\b(?:where|locations?|near\w*|town|city|area)\b", value, re.I)],
            "requires_clarification": False,
        })
    updates = {target: StartingLocationPatch(operation=PatchOperation.SET, source=ExtractedLocationSource.CURRENT)}
    other = "final_ending_location" if target == "starting_location" else "starting_location"
    if getattr(patch, other) is not None and getattr(patch, other).source is ExtractedLocationSource.CURRENT:
        updates[other] = None
    action = interpretation.action
    if action in {ConversationInterpretationAction.UNKNOWN, ConversationInterpretationAction.CONFIRM_SUMMARY}:
        action = ConversationInterpretationAction.CORRECT_INFORMATION
    return interpretation.model_copy(update={"context_patch": patch.model_copy(update=updates), "action": action})
