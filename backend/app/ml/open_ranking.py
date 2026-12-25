"""Tests the research ranking only inside an isolated Firebase project."""

import os
import re

import firebase_admin

from app.ml.attractions import load_ranker
from app.traveller_preferences import card_facets

_LABELS = {"museums": "Museums", "beaches": "Beaches"}


# Tells whether the server runs in the local test project with both emulators.
def _isolated():
    if os.getenv("TRIP_LOGIC_ML_EXPERIMENT") != "signed-v2":
        return False
    for key in ("FIREBASE_AUTH_EMULATOR_HOST", "FIRESTORE_EMULATOR_HOST"):
        if not re.fullmatch(r"127\.0\.0\.1:[1-9][0-9]{0,4}", os.getenv(key, "")):
            return False
    try:
        return firebase_admin.get_app().project_id == "demo-triplogic-ib15"
    except ValueError:
        return False


# Reorders equal attractions with a research model. Normal travellers never reach this step, because
# it needs a demonstration account or the test project.
def rank_open_peers(cards, request, tier):
    if request.recommendation_type != "attraction" or not request.usual_preferences:
        return
    if getattr(request, "fyp_demo", False):
        from app.ml.fyp import apply_forecast
        apply_forecast(cards, request, tier)
        return
    if not _isolated():
        return
    model = load_ranker(enabled=True)
    if model is None:
        return
    peers = {}
    for index, card in enumerate(cards):
        if not str(card.get("id")).startswith(("ov:", "osm:")):
            continue
        facets = card_facets(card, "attraction")
        if len(facets) != 1 or not facets <= _LABELS.keys():
            continue
        key = next(iter(facets))
        delta = model.preference_delta(_LABELS[key], request.usual_preferences.get(key))
        if delta is None:
            return
        peers.setdefault(tier(card), []).append((index, delta, card))
    for cohort in peers.values():
        for (index, _, _), (_, _, card) in zip(cohort, sorted(cohort, key=lambda item: -item[1])):
            cards[index] = card
