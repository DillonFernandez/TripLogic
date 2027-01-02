"""Orders places the traveller has said nothing about with the trained category ranking."""

from functools import lru_cache
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import time

from app.traveller_preferences import card_facets

VERSION = "category-ranking-1"
MODEL = Path(__file__).with_name(VERSION + ".json")
DIGEST = "4c11d698e285b161be45aaa29a9e7b7f9b77088df5b7bdfef1fce1a5b447621c"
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


# Tells whether the served model passed its check for ordinary travellers. Only a reviewed model file, pinned
# by its checksum, can say so, and the current one does not.
def released():
    try:
        return os.getenv("TRIP_LOGIC_DISABLE_FYP", "0") == "0" and _model().get("ordinary") is True
    except (OSError, ValueError, LookupError):
        return False


# Loads the trained model once. The file must match its recorded checksum.
@lru_cache(maxsize=1)
def _model():
    with MODEL.open(encoding="ascii") as source:
        raw = source.read(4097)
    if len(raw) > 4096 or hashlib.sha256(raw.strip().encode()).hexdigest() != DIGEST:
        raise ValueError("Invalid model digest")
    model = json.loads(raw)
    if model["version"] != VERSION:
        raise ValueError("Unexpected model")
    return model


# Returns how likely each kind of place is the next one enjoyed, given the traveller's choices so far and
# the kinds on offer. Returns None without a like, or with one the training data did not cover well enough.
def predict(preferences, choices, offered):
    model = _model()
    kinds = model["inputs"]
    liked = {key for key in kinds if preferences.get(key) == "like"}
    if not liked or not liked <= set(model["supported"]):
        return None
    good, bad = [], []
    for key in kinds:
        known = preferences.get(key)
        likes, avoids = choices.get(key, (0, 0))
        # A preference counts as two choices, also when the traveller set it by hand.
        likes, avoids = (2, min(avoids, 1)) if known == "like" else (min(likes, 1), 2) if known == "avoid" else (likes, avoids)
        good.append(likes / 2)
        bad.append(avoids / 2)
    here = [float(key in offered) for key in kinds]
    row = [*good, *bad, *here, *(here[a] * here[b] for a in range(len(here)) for b in range(a + 1, len(here)))]
    logits = [bias + sum(weight * value for weight, value in zip(weights, row, strict=True))
              for bias, weights in zip(model["intercept"], model["coef"], strict=True)]
    peak = max(logits)
    weights = [math.exp(value - peak) for value in logits]
    total = sum(weights)
    return {key: weight / total for key, weight in zip(kinds, weights, strict=True)}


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


# Reorders attractions with practically the same score by the model. It never overrides the
# traveller's own choices, warnings, weather or a clear difference in the score, and any error keeps
# the normal order.
def apply_ranking(cards, request, tier):
    preferences = request.usual_preferences
    if (request.custom_constraints or request.accessibility_needs
            or any(value not in ("like", "avoid") for value in preferences.values())):
        return
    try:
        offered = set().union(*(card_facets(card, "attraction") for card in cards))
        probabilities = predict(preferences, request.usual_choices, offered)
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
        logging.getLogger(__name__).warning("Category ranking unavailable, keeping the normal order")
