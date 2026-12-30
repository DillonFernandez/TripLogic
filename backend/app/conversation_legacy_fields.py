"""Keeps older saved chats readable after retired fields were removed."""

import re

from app.conversation_party import composition_without_quantities

# The number of travellers in older saved trips, and how the questions about it began.
RETIRED_COUNT_KEYS = frozenset({"travellerCount", "traveller_count"})
_COUNT_NOTICES = (
    "The traveller count ", "Hotel recommendations support ", "The stated total ",
    "The supplied ages outnumber ", "The supplied ages exceed the supported group size.",
)


# Removes the number of travellers from older saved trips, because the app no longer keeps it.
def normalize_legacy_party(data: dict) -> dict:
    cleaned = {key: value for key, value in data.items() if key not in RETIRED_COUNT_KEYS}
    for key in ("missingFields", "missing_fields", "uncertainties"):
        if isinstance(cleaned.get(key), list):
            cleaned[key] = [value for value in cleaned[key] if not (
                isinstance(value, str) and (value in RETIRED_COUNT_KEYS or value.startswith(_COUNT_NOTICES))
            )]
    for key in ("travelPartyDescription", "travel_party_description"):
        if isinstance(cleaned.get(key), str):
            cleaned[key] = composition_without_quantities(cleaned[key])
    for key in ("confirmationSummary", "confirmation_summary"):
        if isinstance(cleaned.get(key), str):
            cleaned[key] = normalize_legacy_summary(cleaned[key])
    return cleaned


# Rewrites the traveller line in older confirmation summaries.
def normalize_legacy_summary(text: str) -> str:
    # Keeps who is travelling and drops the line when nothing else is left.
    def party_line(match):
        composition = composition_without_quantities(match[1])
        return f"• Travellers: {composition}\n" if composition else ""

    return re.sub(r"^• Travellers: ([^\n]+)\n?", party_line, text, flags=re.M).rstrip()


# Recognises cards from a retired place provider by their field names or their 24-digit ID.
def legacy_card(value):
    return isinstance(value, dict) and (
        "fsqId" in value or "fsq_id" in value or (
            "name" in value and "categories" in value
            and re.fullmatch(r"[0-9a-fA-F]{24}", str(value.get("id"))) is not None
        )
    )


# Removes data of retired providers from saved cards. An old card keeps only its ID, a note to
# search again and the traveller's own choices.
def strip_retired_card_data(value):
    if isinstance(value, list):
        return [strip_retired_card_data(item) for item in value]
    if isinstance(value, dict):
        if legacy_card(value):
            return {"id": value.get("id"), "name": "Archived place — search again to refresh",
                    **{key: strip_retired_card_data(value[key]) for key in ("selected", "notes", "rank")
                       if key in value}}
        retired = {"licensedphoto", "rating", "ratings", "customerrating", "popularity", "popularityscore"}
        return {key: strip_retired_card_data(item) for key, item in value.items()
                if str(key).replace("_", "").lower() not in retired
                and not (key in ("sort", "sortBy") and str(item).lower() in retired)}
    return value
