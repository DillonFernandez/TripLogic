"""Ground current-location patches in the traveller's explicit GPS request."""
import re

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


def gps_location_target(text: str) -> tuple[str | None, bool]:
    normalized = " ".join(text.casefold().replace("’", "'").split())
    if (_NEGATIVE.search(normalized) or _INFORMATION.search(normalized)
            or not _REQUEST.search(normalized)):
        return None, False
    target = "final_ending_location" if _END.search(normalized) else "starting_location"
    return target, bool(_SIMPLE.fullmatch(normalized))


def apply_gps_target(interpretation: ConversationInterpretation, target: str) -> ConversationInterpretation:
    patch = interpretation.context_patch or TravelContextPatch()
    updates = {target: StartingLocationPatch(operation=PatchOperation.SET, source=ExtractedLocationSource.CURRENT)}
    other = "final_ending_location" if target == "starting_location" else "starting_location"
    if getattr(patch, other) is not None and getattr(patch, other).source is ExtractedLocationSource.CURRENT:
        updates[other] = None
    action = interpretation.action
    if action in {ConversationInterpretationAction.UNKNOWN, ConversationInterpretationAction.CONFIRM_SUMMARY}:
        action = ConversationInterpretationAction.CORRECT_INFORMATION
    return interpretation.model_copy(update={"context_patch": patch.model_copy(update=updates), "action": action})
