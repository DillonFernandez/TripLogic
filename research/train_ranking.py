"""Trains the category ranking on the INCULTUM reviews and scores it on unseen countries.

Usage: python research/train_ranking.py <folder with attr.csv, reviews.csv and Reviews-LK.csv> <output folder>
Follows ML08-v6-protocol.md. Needs numpy, pandas, pyarrow and scikit-learn."""

import hashlib
import json
import math
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import sklearn
from sklearn.linear_model import LogisticRegression

from train_forecast import COUNTRIES, CUTOFF, clean, examples as v5_examples, first_cohort

SEED = 12663
KINDS = ["museums", "beaches", "parks", "galleries", "temples"]
PATTERNS = [r"\bmuseums?\b", r"\bbeach(?:es)?\b", r"\b(?:parks?|gardens?)\b", r"\bart galler(?:y|ies)\b",
            r"\b(?:temples?|churches|cathedrals?|religious sites?)\b"]
UNSEEN = {"france", "spain"}
APP = Path(__file__).parents[1] / "backend/app"
PAIRS = [(a, b) for a in range(5) for b in range(a + 1, 5)]
SRI_LANKA_KINDS = {"Museums": 0, "Beaches": 1, "Gardens": 2, "National Parks": 2, "Religious Sites": 4}
NEARBY_KM = 25


# Returns the number of the only kind a venue fits, or -1.
def classify(tags):
    hits = [bool(re.search(pattern, tags.lower())) for pattern in PATTERNS]
    if hits[3]:
        hits[0] = False
    return hits.index(True) if sum(hits) == 1 else -1


# Reads the venues and the cleaned reviews of the known and the unseen countries.
def load(folder):
    venues = pd.read_csv(folder / "attr.csv", dtype=str, keep_default_na=False,
                         usecols=["country", "typeAttraction", "attractionID", "locationAttraction"])
    venues.country = venues.country.str.lower().str.strip()
    venues["id"] = venues.attractionID.str.strip()
    venues["cat"] = venues.typeAttraction.map(classify)
    venues = venues[venues.country.isin(COUNTRIES | UNSEEN) & venues.id.ne("")
                    & ~venues.id.duplicated(keep=False) & venues.cat.ge(0)].copy()
    venues["place"] = (venues.country + "|"
                       + venues.locationAttraction.str.split(r"[/~]").str[-1].str.strip().str.lower())
    venues["venue"] = np.arange(len(venues), dtype="int32")
    lookup = venues.set_index("id")[["cat", "country", "venue"]].rename(columns={"country": "origin"})
    frames = {True: [], False: []}
    for block in pd.read_csv(folder / "reviews.csv", dtype=str, keep_default_na=False, chunksize=600000,
                             usecols=["userid", "attractionid", "datepublished", "rating", "country"]):
        block["source"] = block.index
        block.userid = block.userid.str.strip()
        block.country = block.country.str.strip().str.lower()
        block = block.join(lookup, on="attractionid")
        block.rating = pd.to_numeric(block.rating, errors="coerce")
        block["date"] = pd.to_datetime(block.datepublished, errors="coerce", format="%Y-%m-%d")
        block = block[block.origin.eq(block.country) & block.date.dt.year.le(2024) & block.rating.isin([1, 2, 3, 4, 5])
                      & ~block.userid.str.lower().isin(["", "null", "unknown", "na", "none", "anonymous", "-1", "0"])]
        block["user"] = block.userid.map(
            lambda value: hashlib.sha256(("12663/v4/" + value).encode()).hexdigest()[:32])
        for unseen, part in block.groupby(block.country.isin(UNSEEN)):
            frames[bool(unseen)].append(part[["user", "venue", "cat", "date", "rating", "source"]].astype(
                {"cat": "int8", "rating": "int8", "venue": "int32"}))
    return venues, *(first_visits(pd.concat(frames[unseen], ignore_index=True)) for unseen in (False, True))


# Keeps the first visit to each venue and drops contradicting ratings of the same day.
def first_visits(rows):
    keys = ["user", "venue"]
    rows = rows.sort_values([*keys, "date", "source"])
    rows = rows[rows.date.eq(rows.groupby(keys, sort=False).date.transform("min"))]
    return rows[rows.groupby(keys, sort=False).rating.transform("nunique").eq(1)].drop_duplicates(keys)


# Finds every reviewer whose outcome an earlier study inspected.
def inspected(folder):
    rows, _ = clean(folder)
    cohort = first_cohort(rows)
    first = set(cohort[cohort.date >= CUTOFF].index)
    bucket = rows.user.str[:8].map(lambda value: int(value, 16) % 10)
    fourth = set(rows.user[(rows.groupby("user").user.transform("size") >= 5) & (bucket >= 4)])
    data = v5_examples(rows[~rows.user.isin(first | fourth)])
    return first | fourth | set(data[data.date >= CUTOFF].user)


# Turns each history into the capped counts before a visit, the kinds on offer and the visit itself.
def examples(rows, supply):
    rows = rows.sort_values(["user", "date", "venue"])
    users, dates, cats, ratings, places = (rows[name].to_numpy() for name in ("user", "date", "cat", "rating", "place"))
    ends = np.r_[np.flatnonzero(users[1:] != users[:-1]) + 1, len(users)]
    out, start = [], 0
    for end in ends:
        good, bad, i = [0] * 5, [0] * 5, start
        while i < end and end - start >= 3:
            j = i
            while j < end and dates[j] == dates[i]:
                j += 1
            if j - i == 1 and any((g >= 2) != (b >= 2) for g, b in zip(good, bad)):
                out.append((users[i], dates[i], cats[i], ratings[i], *(min(g, 2) for g in good),
                            *(min(b, 2) for b in bad), *supply[places[i]]))
            for k in range(i, j):
                good[cats[k]] += int(ratings[k] > 3)
                bad[cats[k]] += int(ratings[k] < 3)
            i = j
        start = end
    names = ["user", "date", "cat", "rating", *(f"{part}{k}" for part in ("good", "bad", "supply") for k in range(5))]
    return pd.DataFrame(out, columns=names)


# Returns one block of five columns.
def block(frame, name):
    return frame[[f"{name}{k}" for k in range(5)]].to_numpy()


# Builds the model input. Without the profile only the kinds on offer remain.
def features(frame, profile=True):
    offered = (block(frame, "supply") > 0).astype(float)
    parts = [block(frame, "good") / 2, block(frame, "bad") / 2] if profile else []
    return np.hstack([*parts, offered, np.column_stack([offered[:, a] * offered[:, b] for a, b in PAIRS])])


# Fits the regression on visits the reviewer enjoyed, with every reviewer counting the same.
def fit(frame, profile=True):
    frame = frame[frame.rating > 3]
    weight = 1 / frame.groupby("user").user.transform("size").to_numpy()
    model = LogisticRegression(C=1, max_iter=5000, random_state=SEED)
    model.fit(features(frame, profile), frame.cat, sample_weight=weight)
    assert model.n_iter_[0] < 5000 and list(model.classes_) == list(range(5))
    return model


# Marks the liked, the avoided and the rankable kinds of every example.
def states(frame):
    good, bad = block(frame, "good") >= 2, block(frame, "bad") >= 2
    liked, avoided = good & ~bad, bad & ~good
    return liked, avoided, ~liked & ~avoided & (block(frame, "supply") > 0)


# Keeps the first visit of each reviewer that tests the order of unmentioned kinds.
def scored(frame):
    liked, _, rankable = states(frame)
    fits = ((frame.rating > 3).to_numpy() & liked.any(1) & (rankable.sum(1) >= 2)
            & rankable[np.arange(len(frame)), frame.cat.to_numpy()])
    return frame[fits].sort_values(["user", "date"]).drop_duplicates("user")


# Returns the reciprocal rank and NDCG at 3 of every visit. Equal scores share their places.
def ranks(scores, frame):
    _, _, rankable = states(frame)
    out = []
    for values, mask, kind in zip(scores, rankable, frame.cat):
        rivals = values[mask]
        above, level = (rivals > values[kind] + 1e-12).sum(), (abs(rivals - values[kind]) <= 1e-12).sum()
        spots = above + 1 + np.arange(level)
        out.append((np.mean(1 / spots), np.mean(np.where(spots <= 3, 1 / np.log2(spots + 1), 0))))
    return np.array(out)


# Returns the 95% interval of a mean difference from paired resampling.
def interval(difference):
    rng = np.random.default_rng(SEED)
    means = np.concatenate([rng.choice(difference, (20, len(difference))).mean(1) for _ in range(1000)])
    return dict(mean=float(difference.mean()), ci95=np.quantile(means, [.025, .975]).tolist())


# Returns the forecast of the served V5 model, with popularity where it gives none.
def served(frame, popularity):
    model = json.loads((APP / "ml/category-forecast-2.json").read_text())
    order = [KINDS.index(name) for name in model["inputs"]]
    liked, avoided, _ = states(frame)
    supported = np.array([name in model["supported"] for name in model["inputs"]])
    likes, avoids = liked[:, order].astype(float), avoided[:, order].astype(float)
    parts = [likes] + ([avoids] if model["features"] != "likes" else [])
    if model["features"] == "pairs":
        parts.append(np.column_stack([likes[:, a] * likes[:, b] for a in range(4) for b in range(a + 1, 4)]))
    logits = np.hstack(parts) @ np.array(model["coef"]).T + np.array(model["intercept"])
    p = np.exp(logits - logits.max(1, keepdims=True))
    p /= p.sum(1, keepdims=True)
    result = np.tile(popularity, (len(frame), 1))
    use = likes.any(1) & ~(likes[:, ~supported] > 0).any(1)
    for column, kind in enumerate(order):
        result[use, kind] = p[use, column] * (1 - popularity[4])
    return result


# Compares all orders on one set of visits.
def compare(frame, model, plain, popularity):
    orders = dict(v6=model.predict_proba(features(frame)), availability=plain.predict_proba(features(frame, False)),
                  popularity=np.tile(popularity, (len(frame), 1)), served=served(frame, popularity),
                  supply=block(frame, "supply").astype(float), equal=np.ones((len(frame), 5)))
    result = {name: ranks(values, frame) for name, values in orders.items()}
    return dict(n=len(frame), scores={name: dict(mrr=float(r[:, 0].mean()), ndcg3=float(r[:, 1].mean()))
                                      for name, r in result.items()},
                mrr_gain={name: interval(result["v6"][:, 0] - r[:, 0]) for name, r in result.items() if name != "v6"},
                ndcg3_gain={name: interval(result["v6"][:, 1] - r[:, 1]) for name, r in result.items() if name != "v6"})


# Builds the examples of the Sri Lankan check.
def sri_lanka(path):
    rows = pd.read_csv(path, encoding="latin-1", usecols=["User_ID", "Location_Name", "Located_City", "Location_Type",
                                                          "Published_Date", "Rating"])
    rows["cat"] = rows.Location_Type.map(SRI_LANKA_KINDS)
    rows = rows[rows.cat.notna()].rename(columns={"User_ID": "user", "Location_Name": "venue", "Rating": "rating",
                                                  "Located_City": "place"})
    rows["cat"] = rows.cat.astype(int)
    rows["date"] = pd.to_datetime(rows.Published_Date, utc=True).dt.tz_localize(None).dt.normalize()
    rows["source"] = rows.index
    towns = {town["name"]: (town["latitude"], town["longitude"])
             for town in json.loads((APP / "data/destinations.json").read_text(encoding="utf-8"))}
    venues = rows.drop_duplicates("venue")

    # Tells whether two towns lie within the search radius.
    def near(one, other):
        if one == other:
            return True
        if one not in towns or other not in towns:
            return False
        (y, x), (b, a) = towns[one], towns[other]
        return 111.2 * math.hypot(y - b, (x - a) * math.cos(math.radians(y))) <= NEARBY_KM

    supply = {town: [sum(near(town, place) and cat == kind for place, cat in zip(venues.place, venues.cat))
                     for kind in range(5)] for town in set(rows.place)}
    return examples(first_visits(rows), supply)


# Runs the whole protocol and saves the model and the results.
def main(folder, output):
    output.mkdir(parents=True, exist_ok=True)
    venues, known, unseen = load(folder)
    place = venues.set_index("venue").place
    supply = {name: np.bincount(part, minlength=5).tolist() for name, part in venues.groupby("place").cat}
    for rows in (known, unseen):
        rows["place"] = rows.venue.map(place)
    seen = inspected(folder)
    train = examples(known[~known.user.isin(seen)], supply)
    everyone = examples(unseen[~unseen.user.isin(set(known.user))], supply)
    holdout = scored(everyone)
    assert not set(train.user) & (set(holdout.user) | seen)
    model, plain = fit(train), fit(train, False)
    enjoyed = train[train.rating > 3]
    popularity = np.bincount(enjoyed.cat, weights=1 / enjoyed.groupby("user").user.transform("size"), minlength=5)
    popularity /= popularity.sum()

    liked, held = states(train)[0], states(holdout)[0]
    coverage = {name: dict(train=int(train[liked[:, k]].user.nunique()), holdout=int(held[:, k].sum()))
                for k, name in enumerate(KINDS)}
    late = holdout[holdout.date >= CUTOFF]
    report = dict(versions=[sys.version.split()[0], np.__version__, pd.__version__, sklearn.__version__], seed=SEED,
                  reviews=dict(known=len(known), unseen=len(unseen)), train_examples=len(train),
                  train_reviewers=int(train.user.nunique()), popularity=dict(zip(KINDS, popularity.tolist())),
                  coverage=coverage, holdout=compare(holdout, model, plain, popularity),
                  holdout_from_2018=compare(late, model, plain, popularity),
                  by_like={name: compare(holdout[held[:, k]], model, plain, popularity)
                           for k, name in enumerate(KINDS) if held[:, k].sum() >= 100})
    check = scored(sri_lanka(folder / "Reviews-LK.csv"))
    report["sri_lanka"] = compare(check, model, plain, popularity) if len(check) else dict(n=0)
    gains = [report["holdout"][name] for name in ("mrr_gain", "ndcg3_gain")]
    wins = all(gain["ci95"][0] > 0 for part in gains for gain in part.values())
    supported = [name for name in KINDS if min(coverage[name].values()) >= 100]
    local = report["sri_lanka"]
    report["decision"] = dict(
        demonstration=wins, supported=supported,
        ordinary=wins and local["n"] >= 100 and all(local["mrr_gain"][name]["ci95"][0] > 0
                                                     for name in ("popularity", "supply")))
    artifact = dict(version="category-ranking-1", inputs=KINDS, supported=supported,
                    coef=np.round(model.coef_, 6).tolist(), intercept=np.round(model.intercept_, 6).tolist())
    (output / "category-ranking-1.json").write_text(json.dumps(artifact, separators=(",", ":")))
    (output / "results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
