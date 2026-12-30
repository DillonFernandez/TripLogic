"""Orders places the traveller has said nothing about with the trained category forecast."""

from functools import lru_cache
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import time

from app.traveller_preferences import card_facets

VERSION = "category-forecast-2"
MODEL = Path(__file__).with_name(VERSION + ".json")
DIGEST = "3a8753bcdf81ce9b71996603c48f9bb073a5b409a22c85f1b9b59f5cbdd586be"
CLOSE_SCORE = 2.5


# Tells whether this account may see the demonstration. The permission is short, limited to test
# accounts and can be switched off on the server.
def authorized(claims):
    until = claims.get("tripLogicFypUntil")
    now = time.time()
    return (type(until) is int and now < until <= now + 8 * 3600
            and claims.get("tripLogicFyp") == VERSION
            and str(claims.get("uid", "")).startswith("fyp-")
            and os.getenv("TRIP_LOGIC_DISABLE_FYP", "0") == "0")


# Loads the trained model once. The file must match its recorded checksum.
@lru_cache(maxsize=1)
def _model():
    with MODEL.open(encoding="ascii") as source:
        raw = source.read(4097)
    if len(raw) > 4096 or hashlib.sha256(raw.strip().encode()).hexdigest() != DIGEST:
        raise ValueError("Invalid forecast digest")
    model = json.loads(raw)
    if model["version"] != VERSION:
        raise ValueError("Unexpected model")
    return model


# Returns how likely each kind of place is the next one enjoyed, given the kinds the traveller likes
# and avoids. Returns None without a like, or with one the training data did not cover well enough.
def predict(preferences):
    model = _model()
    known = {key: preferences.get(key) for key in model["inputs"]}
    liked = [key for key, value in known.items() if value == "like"]
    if not liked or not set(liked) <= set(model["supported"]):
        return None
    likes = [float(value == "like") for value in known.values()]
    row = [*likes]
    if model["features"] != "likes":
        row += [float(value == "avoid") for value in known.values()]
    if model["features"] == "pairs":
        row += [likes[a] * likes[b] for a in range(len(likes)) for b in range(a + 1, len(likes))]
    logits = [bias + sum(weight * value for weight, value in zip(weights, row, strict=True))
              for bias, weights in zip(model["intercept"], model["coef"], strict=True)]
    peak = max(logits)
    weights = [math.exp(value - peak) for value in logits]
    total = sum(weights)
    return {key: weight / total for key, weight in zip(model["outputs"], weights, strict=True)}


# Mixes the kinds in proportion to their probability, so the likeliest one leads without hiding the
# others. Places of one kind keep their order.
def _mixed(cohort, probabilities):
    waiting = {}
    for key, card in cohort:
        waiting.setdefault(key, []).append(card)
    shown = dict.fromkeys(waiting, 0)
    ordered = []
    while waiting:
        key = max(waiting, key=lambda kind: probabilities[kind] / (shown[kind] + 1))
        ordered.append(waiting[key].pop(0))
        shown[key] += 1
        if not waiting[key]:
            del waiting[key]
    return ordered


# Reorders attractions with practically the same score by the forecast. It never overrides the
# traveller's own choices, warnings, weather or a clear difference in the score, and any error keeps
# the normal order.
def apply_forecast(cards, request, tier):
    preferences = request.usual_preferences
    if (request.custom_constraints or request.accessibility_needs
            or any(value not in ("like", "avoid") for value in preferences.values())):
        return
    try:
        probabilities = predict(preferences)
        if probabilities is None:
            return
        cohorts, latest = [], {}
        for index, card in enumerate(cards):
            if not str(card.get("id")).startswith(("ov:", "osm:")):
                continue
            facets = card_facets(card, "attraction")
            warnings = card.get("suitabilityWarnings", [])
            weather = (card.get("weatherSuitability") or {}).get("status")
            if (len(facets) != 1 or any(item.get("status") != "unknown" for item in warnings)
                    or weather in ("caution", "unsuitable")):
                continue
            key = next(iter(facets))
            if key not in probabilities or key in preferences:
                continue
            group = (tier(card), tuple(item["message"] for item in warnings), weather)
            score = float(card["score"])
            cohort = latest.get(group)
            if cohort is None or cohort[0] - score > CLOSE_SCORE:
                cohort = latest[group] = (score, [])
                cohorts.append(cohort[1])
            cohort[1].append((index, key, card))
        ordered = cards.copy()
        for cohort in cohorts:
            mixed = _mixed([(key, card) for _, key, card in cohort], probabilities)
            for (index, _, _), card in zip(cohort, mixed, strict=True):
                ordered[index] = card
        cards[:] = ordered
    except (OSError, ValueError, TypeError, LookupError, ArithmeticError, AttributeError):
        logging.getLogger(__name__).warning("Category forecast unavailable, keeping the normal order")
