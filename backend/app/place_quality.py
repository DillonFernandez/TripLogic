"""Withhold disputed attraction labels without rewriting the source or old chats."""
import re


# Reviewed against the December 2026 extract. A corrected label clears the hold.
_DISPUTED = {
    "ov:7e00165d-abb2-48f4-b0f3-34f465f02a27": "art gallery",  # Ebsaw Electronics
    "ov:76f092d3-e387-4b70-a450-7358c9cf4e8c": "beach",  # inland Colombo pin
}
_PARKING = re.compile(r"\bcar[\s-]*park(?:ing)?\b", re.IGNORECASE)


def disputed_attraction(uid, name, label):
    if not isinstance(label, str):
        return False
    category = label.strip().casefold()
    return (isinstance(uid, str) and _DISPUTED.get(uid) == category
            or category == "park" and isinstance(name, str) and bool(_PARKING.search(name)))
