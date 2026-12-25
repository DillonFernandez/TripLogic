"""Runs the controlled category forecast for approved demonstration accounts."""

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import time

from app.traveller_preferences import card_facets

VERSION = "category-forecast-1"
MODEL = Path(__file__).with_name(VERSION + ".json")
DIGEST = "6339fc63698297e5e030e4892ae0ec0dfd171c54cc0ba8f8e8ce11c295104643"
SUPPORTED = ("museums", "beaches", "parks")


# Tells whether this account may see the demonstration. The permission is short, limited to test
# accounts and can be switched off on the server.
def authorized(claims):
    until = claims.get("tripLogicFypUntil")
    now = time.time()
    return (type(until) is int and now < until <= now + 8 * 3600
            and claims.get("tripLogicFyp") == VERSION
            and str(claims.get("uid", "")).startswith("fyp-")
            and os.getenv("TRIP_LOGIC_DISABLE_FYP", "0") == "0")


# Returns how likely the other categories fit someone who likes this one. The model file must match
# its recorded checksum.
def predict(facet):
    if facet not in SUPPORTED:
        raise ValueError("Unsupported category")
    with MODEL.open(encoding="ascii") as source:
        raw = source.read(4097)
    if len(raw) > 4096 or hashlib.sha256(raw.strip().encode()).hexdigest() != DIGEST:
        raise ValueError("Invalid forecast digest")
    model = json.loads(raw)
    if model["version"] != VERSION or model["release"] is not False:
        raise ValueError("Unexpected model")
    index = model["inputs"].index(facet)
    logits = [bias + row[index] for bias, row in zip(model["intercept"], model["coef"], strict=True)]
    peak = max(logits)
    weights = [math.exp(value - peak) for value in logits]
    total = sum(weights)
    return {key: weight / total for key, weight in zip(model["outputs"], weights, strict=True)
            if key in SUPPORTED}


# Reorders attractions that are otherwise equal by the forecast. It never overrides the traveller's
# own choices, warnings, weather or travel time, and any error keeps the normal order.
def apply_forecast(cards, request, tier):
    preferences = request.usual_preferences
    likes = [key for key in SUPPORTED if preferences.get(key) == "like"]
    if (len(likes) != 1 or request.custom_constraints or request.accessibility_needs
            or any(value not in ("like", "avoid") for value in preferences.values())):
        return
    try:
        probabilities = predict(likes[0])
        peers = {}
        for index, card in enumerate(cards):
            if not str(card.get("id")).startswith(("ov:", "osm:")):
                continue
            facets = card_facets(card, "attraction")
            warnings = card.get("suitabilityWarnings", [])
            if len(facets) != 1 or any(item.get("status") != "unknown" for item in warnings) or (
                    card.get("weatherSuitability") or {}).get("status") in ("caution", "unsuitable"):
                continue
            key = next(iter(facets))
            if key not in probabilities or key in preferences:
                continue
            breakdown = card.get("scoreBreakdown", {})
            group = (tier(card), tuple(item["message"] for item in warnings),
                     card.get("weatherSuitability", {}).get("status"),
                     breakdown.get("weather"), breakdown.get("route"), breakdown.get("travelPartner"))
            peers.setdefault(group, []).append((index, probabilities[key], card))
        ordered = cards.copy()
        for cohort in peers.values():
            for (index, _, _), (_, _, card) in zip(cohort, sorted(cohort, key=lambda x: -x[1])):
                ordered[index] = card
        cards[:] = ordered
    except (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError):
        logging.getLogger(__name__).warning("FYP forecast unavailable, retaining deterministic order")
