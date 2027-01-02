"""Trains a category ranking on shared choices and tests it on other people.

Usage: python research/train_choices.py <choices.json> [--score <output folder>] [--used <tested.json>]
Follows ML08-v7-protocol.md. Needs numpy and scikit-learn. Without --score it only counts. --used names the
people of an earlier test, who then belong to training."""

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

SEED = 12663
VERSION = "choice-ranking-1"
KINDS = ["museums", "beaches", "parks", "galleries", "temples"]
PAIRS = [(a, b) for a in range(5) for b in range(a + 1, 5)]
TEST_SHARE = 5
FEWEST_TESTED = 100
FEWEST_WITH_LIKE = 100
FEWEST_WITH_TARGET = 20
DRAWS = 20000
SERVED = Path(__file__).parents[1] / "backend/app/ml/category-ranking-1.json"


# Turns the lists of one person into examples. The profile holds only earlier trips, and a trip counts each
# kind by its highest number in one list.
def examples(person):
    lists = [item for item in person["lists"]
             if person["ratings"].get(item["trip"]) != "down" and item["order"] == "standard"]
    trips = {}
    for item in sorted(lists, key=lambda item: item["number"]):
        trips.setdefault(item["trip"], []).append(item)
    good, bad, result = np.zeros(5), np.zeros(5), []
    for items in trips.values():
        picks, refusals = [], []
        for item in items:
            kinds = [KINDS.index(kind) if kind in KINDS else -1 for kind in item["shown"]]
            picked = [kinds[index] for index in item["picked"] if kinds[index] >= 0]
            picks.append(np.bincount(picked, minlength=5))
            refusals.append(np.bincount([kinds[i] for i in item["refused"] if kinds[i] >= 0], minlength=5))
            profile = np.minimum(good, 2), np.minimum(bad, 2)
            if picked and ((profile[0] >= 2) != (profile[1] >= 2)).any():
                known = [kind for kind in kinds if kind >= 0]
                result.append(dict(
                    person=person["person"], good=profile[0], bad=profile[1], picked=picked,
                    supply=np.bincount(known, minlength=5),
                    first=np.array([-known.index(kind) if kind in known else -np.inf for kind in range(5)], float)))
        good, bad = good + np.max(picks, axis=0), bad + np.max(refusals, axis=0)
    return result


# Returns the liked kinds and the kinds the profile says nothing about but the list offers.
def states(item):
    good, bad = item["good"] >= 2, item["bad"] >= 2
    return good & ~bad, (good == bad) & (item["supply"] > 0)


# Returns the first example of a person that can test the order, or None.
def scored(items):
    for item in items:
        liked, rankable = states(item)
        if liked.any() and rankable.sum() >= 2 and any(rankable[kind] for kind in item["picked"]):
            return item
    return None


# Builds the model input. Without the profile only the kinds on offer remain.
def features(items, profile=True):
    rows = []
    for item in items:
        offered = (item["supply"] > 0).astype(float)
        taste = [item["good"] / 2, item["bad"] / 2] if profile else []
        rows.append(np.concatenate([*taste, offered, [offered[a] * offered[b] for a, b in PAIRS]]))
    return np.array(rows)


# Fits the regression with every picked card as a target and every person counting the same. The library's
# default strength is the C of 1 from the protocol, whose name changes between its versions.
def fit(people, profile=True):
    items, targets, weights = [], [], []
    for group in people:
        total = sum(len(item["picked"]) for item in group)
        for item in group:
            for kind in item["picked"]:
                items.append(item)
                targets.append(kind)
                weights.append(1 / total)
    model = LogisticRegression(max_iter=5000, random_state=SEED)
    model.fit(features(items, profile), targets, sample_weight=weights)
    if model.n_iter_[0] >= 5000 or list(model.classes_) != list(range(5)):
        raise SystemExit("The training did not finish.")
    return model, np.bincount(targets, weights=weights, minlength=5)


# Returns the reciprocal rank and NDCG at 3, averaged over the picked kinds. Equal scores share their places.
def rank(values, item):
    _, rankable = states(item)
    rivals, out = values[rankable], []
    for kind in {kind for kind in item["picked"] if rankable[kind]}:
        above = (rivals > values[kind] + 1e-12).sum()
        spots = above + 1 + np.arange((abs(rivals - values[kind]) <= 1e-12).sum())
        out.append((np.mean(1 / spots), np.mean(np.where(spots <= 3, 1 / np.log2(spots + 1), 0))))
    return np.mean(out, axis=0)


# Returns the 97.5% interval of a mean difference from paired draws of people.
def interval(difference):
    rng = np.random.default_rng(SEED)
    means = np.concatenate([rng.choice(difference, (20, len(difference))).mean(1) for _ in range(DRAWS // 20)])
    return dict(mean=float(difference.mean()), ci975=np.quantile(means, [.0125, .9875]).tolist())


# Splits the people and counts what the protocol asks for, without looking at how well any order does.
def prepare(people, used):
    training, testing = [], []
    for person in people:
        if not (items := examples(person)):
            continue
        tested = int(person["person"][:8], 16) % TEST_SHARE == 0 and person["person"] not in used
        (testing if tested else training).append(items)
    test = [item for items in testing if (item := scored(items)) is not None]
    liked = [np.any([states(item)[0] for item in items], axis=0) for items in training]
    counts = dict(
        people=len(people), lists=sum(len(person["lists"]) for person in people),
        ratings={value: sum(rating == value for person in people for rating in person["ratings"].values())
                 for value in ("up", "down", "skip")},
        training_people=len(training), scored_test_people=len(test),
        training_people_with_target={name: sum(any(k in item["picked"] for item in items) for items in training)
                                     for k, name in enumerate(KINDS)},
        training_people_with_like={name: int(sum(one[k] for one in liked)) for k, name in enumerate(KINDS)},
        test_people_with_like={name: int(sum(states(item)[0][k] for item in test)) for k, name in enumerate(KINDS)})
    return training, test, counts


# Lists what is still missing before anything may be scored.
def missing(counts):
    gaps = []
    if counts["scored_test_people"] < FEWEST_TESTED:
        gaps.append(f"{counts['scored_test_people']} of {FEWEST_TESTED} scored test people")
    gaps += [f"{number} of {FEWEST_WITH_TARGET} training people who picked {name} after an earlier trip"
             for name, number in counts["training_people_with_target"].items() if number < FEWEST_WITH_TARGET]
    return gaps


# Tests the frozen V6 model and the new one against the simple orders and applies the decision rule.
def score(training, test, counts):
    model, popularity = fit(training)
    plain, _ = fit(training, False)
    served = json.loads(SERVED.read_text(encoding="ascii"))
    if served["inputs"] != KINDS:
        raise SystemExit("The V6 model lists its kinds in another order.")
    inputs = features(test)
    models = dict(new=inputs @ model.coef_.T + model.intercept_,
                  v6=inputs @ np.array(served["coef"]).T + np.array(served["intercept"]))
    simple = dict(standard=[item["first"] for item in test], count=[item["supply"].astype(float) for item in test],
                  popularity=[popularity] * len(test), availability=plain.predict_proba(features(test, False)),
                  equal=[np.ones(5)] * len(test))
    results = {name: np.array([rank(values, item) for values, item in zip(orders, test, strict=True)])
               for name, orders in {**models, **simple}.items()}
    supported = [name for name in KINDS if counts["training_people_with_like"][name] >= FEWEST_WITH_LIKE
                 and counts["test_people_with_like"][name] >= FEWEST_WITH_LIKE]
    gains = {name: {other: dict(mrr=interval(results[name][:, 0] - results[other][:, 0]),
                                ndcg3=interval(results[name][:, 1] - results[other][:, 1])) for other in simple}
             for name in models}
    passes = {name: bool(supported) and all(part["ci975"][0] > 0 for gain in gains[name].values() for part in gain.values())
              for name in models}
    report = dict(version=VERSION, seed=SEED, counts=counts, supported=supported,
                  scores={name: dict(mrr=float(values[:, 0].mean()), ndcg3=float(values[:, 1].mean()))
                          for name, values in results.items()},
                  gains=gains, passes=passes,
                  decision="new" if passes["new"] else "v6" if passes["v6"] else "keep the standard order")
    artifact = dict(version=VERSION, ordinary=passes["new"], inputs=KINDS, supported=supported,
                    coef=np.round(model.coef_, 6).tolist(), intercept=np.round(model.intercept_, 6).tolist())
    return report, artifact


# Counts, and scores only when asked to and when there are enough people.
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("choices", type=Path)
    parser.add_argument("--score", type=Path)
    parser.add_argument("--used", type=Path)
    arguments = parser.parse_args()
    people = json.loads(arguments.choices.read_text(encoding="ascii"))
    used = set(json.loads(arguments.used.read_text(encoding="ascii"))) if arguments.used else set()
    training, test, counts = prepare(people, used)
    print(json.dumps(counts, indent=1))
    if gaps := missing(counts):
        print("Not enough yet, so nothing was scored: " + ", ".join(gaps) + ".")
        raise SystemExit(1 if arguments.score else 0)
    if arguments.score is None:
        print("There are enough people. Add --score to run the test, which uses these test people up.")
        return
    report, artifact = score(training, test, counts)
    arguments.score.mkdir(parents=True, exist_ok=True)
    (arguments.score / "results.json").write_text(json.dumps(report, indent=2), encoding="ascii")
    (arguments.score / f"{VERSION}.json").write_text(json.dumps(artifact, separators=(",", ":")), encoding="ascii")
    (arguments.score / "tested.json").write_text(json.dumps(sorted(used | {item["person"] for item in test})), encoding="ascii")
    print(json.dumps({key: report[key] for key in ("scores", "supported", "passes", "decision")}, indent=1))


if __name__ == "__main__":
    main()
