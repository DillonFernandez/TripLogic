"""Trains and scores the category ranking on the answers of the Sri Lankan survey.

Usage: python research/score_survey.py <answers.csv> <output folder>
Follows ML08-v7-protocol.md. Needs numpy, pandas and scikit-learn. Keep the answers out of Git."""

import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from train_ranking import APP, KINDS, SEED, features, interval

SURVEY = Path(__file__).parent / "survey/create_form.gs"
CONSENT = "I am 18 or over and agree to take part"
MINIMUM_PEOPLE = 50
MINIMUM_LIKES = 10
FOLDS = 10
MOST_CHOICES = 5
INPUTS = [*KINDS, "likes", "refusals"]
RIVALS = ("app", "popularity", "supply")


# Reads the towns and places from the script that creates the form.
def read_towns():
    return json.loads(re.search(r"const TOWNS = (\[.*?\n\]);", SURVEY.read_text(encoding="utf-8"), re.S)[1])


# Turns an answer into the kind of place it names, or None for "None of these".
def kind_of(answer, town):
    name = re.sub(r" \([^()]*\)$", "", answer.strip())
    if name == "None of these":
        return None
    return KINDS.index(next(place["kind"] for place in town["places"] if place["name"] == name))


# Reads the complete answers of everyone who agreed. Returns the first choice and the refusals per town.
def read_answers(path, towns):
    rows = pd.read_csv(path, dtype=str, keep_default_na=False)
    people = []
    for _, row in rows[rows[CONSENT].eq("Yes")].iterrows():
        first = [row[f"{town['town']}: which place would you visit first?"] for town in towns]
        if not all(first):
            continue
        refused = [row[f"{town['town']}: which places would you not want to visit?"] for town in towns]
        people.append([(kind_of(choice, town), {kind_of(item, town) for item in items.split(", ") if item})
                       for choice, items, town in zip(first, refused, towns)])
    return people


# Builds one task per person and town. The profile comes only from the other half of the towns, with
# choices and refusals counted up to five. The rules of the app and V6 see at most two, as they do today.
def build_tasks(people, towns):
    v6 = json.loads((APP / "ml/category-ranking-1.json").read_text())
    tasks = []
    for person, answers in enumerate(people):
        for number, town in enumerate(towns):
            chosen, refused = answers[number]
            others = [answer for answer, other in zip(answers, towns) if other["half"] != town["half"]]
            good = np.array([min(MOST_CHOICES, sum(choice == k for choice, _ in others)) for k in range(5)])
            bad = np.array([min(MOST_CHOICES, sum(k in no for _, no in others)) for k in range(5)])
            liked, avoided = (good >= 2) & (bad < 2), (bad >= 2) & (good < 2)
            offered = [KINDS.index(place["kind"]) for place in town["places"]]
            # A choice that is also refused, or no choice at all, says nothing about the order.
            if chosen is None or chosen in refused or not liked.any():
                continue
            frame = pd.DataFrame([[*np.minimum(good, 2), *np.minimum(bad, 2), *(int(k in offered) for k in range(5))]],
                                 columns=[f"{part}{k}" for part in ("good", "bad", "supply") for k in range(5)])
            logits = (features(frame) @ np.array(v6["coef"]).T + np.array(v6["intercept"]))[0]
            x = np.array([[*(float(k == other) for other in range(5)), good[k] / 2, bad[k] / 2] for k in offered])
            tasks.append(dict(person=person, town=number, offered=np.array(offered), target=offered.index(chosen),
                              x=x, liked=liked[offered], avoided=avoided[offered], v6=logits[offered],
                              score=np.array([place["score"] for place in town["places"]]),
                              supply=np.array(town["venues"])[offered], balance=(good - bad)[offered], kinds=liked))
    return tasks


# Fits the logistic regression on the difference between the chosen place and each other place on offer.
# The regularisation is the default of scikit-learn, C of 1.
def fit(tasks):
    x, weight = [], []
    for task in tasks:
        other = np.delete(task["x"], task["target"], axis=0)
        x.append(task["x"][task["target"]] - other)
        weight.append(np.full(len(other), 1 / len(other)))
    x, weight = np.vstack(x), np.concatenate(weight)
    model = LogisticRegression(fit_intercept=False, max_iter=5000, random_state=SEED)
    model.fit(np.vstack([x, -x]), np.repeat([1, 0], len(x)), sample_weight=np.tile(weight, 2))
    return model.coef_[0]


# Returns the reciprocal rank and NDCG at 3 of the chosen place. Equal scores share their places.
def rank(values, target):
    above = (values > values[target] + 1e-9).sum()
    spots = above + 1 + np.arange((abs(values - values[target]) <= 1e-9).sum())
    return np.mean(1 / spots), np.mean(np.where(spots <= 3, 1 / np.log2(spots + 1), 0))


# Orders every task without having seen that person or that town, and averages per person.
def evaluate(tasks, seed=SEED):
    people = np.array(sorted({task["person"] for task in tasks}))
    fold = dict(zip(np.random.default_rng(seed).permutation(people), np.arange(len(people)) % FOLDS))
    results = {}
    for part in range(FOLDS):
        for town in {task["town"] for task in tasks}:
            held = [task for task in tasks if fold[task["person"]] == part and task["town"] == town]
            if not held:
                continue
            train = [task for task in tasks if fold[task["person"]] != part and task["town"] != town]
            weights = fit(train)
            chosen = np.bincount([task["offered"][task["target"]] for task in train], minlength=5)
            shown = np.bincount(np.concatenate([task["offered"] for task in train]), minlength=5)
            popular = chosen / np.maximum(shown, 1)
            for task in held:
                last = 1000 * task["avoided"]
                orders = dict(v7=task["x"] @ weights - last, app=task["score"] + 1000 * task["liked"] - last,
                              popularity=popular[task["offered"]], supply=task["supply"].astype(float),
                              v6=task["v6"] - last,
                              counts=task["balance"] + popular[task["offered"]] / 10)
                for name, values in orders.items():
                    results.setdefault(name, {}).setdefault(task["person"], []).append(rank(values, task["target"]))
    return {name: np.array([np.mean(rows[person], axis=0) for person in people]) for name, rows in results.items()}


# Applies the decision rules of the protocol.
def report(people, tasks):
    if len(people) < MINIMUM_PEOPLE:
        raise SystemExit(f"{len(people)} complete answers. The protocol needs {MINIMUM_PEOPLE}, so nothing was scored.")
    result = evaluate(tasks)
    likes = np.sum([next(task["kinds"] for task in tasks if task["person"] == person)
                    for person in {task["person"] for task in tasks}], axis=0)
    gains = {name: interval(result["v7"][:, 0] - rows[:, 0]) for name, rows in result.items() if name != "v7"}
    return dict(people=len(people), scored_people=len(result["v7"]), tasks=len(tasks),
                scores={name: dict(mrr=float(r[:, 0].mean()), ndcg3=float(r[:, 1].mean())) for name, r in result.items()},
                mrr_gain=gains,
                ndcg3_gain={name: interval(result["v7"][:, 1] - rows[:, 1]) for name, rows in result.items() if name != "v7"},
                people_per_like=dict(zip(KINDS, likes.tolist())),
                supported=[kind for kind, count in zip(KINDS, likes) if count >= MINIMUM_LIKES],
                ordinary=all(gains[name]["ci95"][0] > 0 for name in RIVALS))


# Scores the survey once and saves the results and the model fitted on every answer.
def main(answers, output):
    towns = read_towns()
    people = read_answers(answers, towns)
    tasks = build_tasks(people, towns)
    results = report(people, tasks)
    output.mkdir(parents=True, exist_ok=True)
    model = dict(version="category-ranking-2", inputs=INPUTS, most_choices=MOST_CHOICES, supported=results["supported"],
                 weights=np.round(fit(tasks), 6).tolist())
    (output / "category-ranking-2.json").write_text(json.dumps(model, separators=(",", ":")))
    (output / "results.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
