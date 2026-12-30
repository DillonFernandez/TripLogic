"""Retrains the category forecast on the INCULTUM reviews and measures it before and after.

Usage: python research/train_forecast.py <folder with attr.csv and reviews.csv> <output folder>
Follows ML08-v5-protocol.md. Needs numpy, pandas, pyarrow and scikit-learn."""

import hashlib
import json
from pathlib import Path
import re
import sys

import numpy as np
import pandas as pd
import sklearn
from sklearn.linear_model import LogisticRegression

SEED = 12663
COUNTRIES = {"albania", "denmark", "greece", "ireland", "italy", "portugal", "slovakia", "sweden"}
LABELS = ["museums", "beaches", "parks", "galleries"]
SOURCE_CATEGORIES = {0: 0, 1: 1, 2: 2, 4: 3}
OLD_MODEL = Path(__file__).parents[1] / "backend/app/ml/category-forecast-1.json"
PAIRS = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
CUTOFF = pd.Timestamp("2018-01-01")


# Returns the category number of a venue, or -1 when its tags fit none or several. Same as V4.
def classify(tags):
    tags = tags.lower()
    hits = [bool(re.search(pattern, tags)) for pattern in (
        r"\bmuseums?\b", r"\bbeach(?:es)?\b", r"\b(?:parks?|gardens?)\b", r"\btemples?\b",
        r"\bart galler(?:y|ies)\b")]
    if hits[4]:
        hits[0] = False
    return hits.index(True) if sum(hits) == 1 else -1


# Reads and cleans the source files with the unchanged V4 rules.
def clean(folder):
    venues = pd.read_csv(folder / "attr.csv", usecols=["country", "typeAttraction", "attractionID"],
                         dtype=str, keep_default_na=False)
    venues.columns = venues.columns.str.lower()
    venues.country = venues.country.str.lower().str.strip()
    venues.attractionid = venues.attractionid.str.strip()
    venues["cat"] = venues.typeattraction.map(classify)
    venues = venues[venues.country.isin(COUNTRIES) & venues.attractionid.ne("")
                    & ~venues.attractionid.duplicated(keep=False) & venues.cat.ge(0)].copy()
    venues["venue"] = np.arange(len(venues), dtype="int32")
    lookup = venues.set_index("attractionid")[["cat", "country", "venue"]].rename(columns={"country": "origin"})
    frames, removed, total = [], {}, 0
    for block in pd.read_csv(folder / "reviews.csv",
                             usecols=["userid", "attractionid", "datepublished", "rating", "country"],
                             dtype=str, keep_default_na=False, chunksize=400000):
        total += len(block)
        block["source"] = block.index
        block.userid = block.userid.str.strip()
        block.country = block.country.str.strip().str.lower()
        block = block.join(lookup, on="attractionid")
        block.rating = pd.to_numeric(block.rating, errors="coerce")
        block["date"] = pd.to_datetime(block.datepublished, errors="coerce", format="%Y-%m-%d")
        for reason, mask in (
                ("scope", ~block.country.isin(COUNTRIES)), ("unmapped", block.origin.ne(block.country)),
                ("missing_id", block.userid.str.lower().isin(
                    ["", "null", "unknown", "na", "none", "anonymous", "-1", "0"])),
                ("date", block.date.isna() | block.date.dt.year.gt(2024)),
                ("scale", ~block.rating.isin([1, 2, 3, 4, 5]))):
            mask = mask.reindex(block.index)
            removed[reason] = removed.get(reason, 0) + int(mask.sum())
            block = block[~mask]
        block["user"] = block.userid.map(
            lambda value: hashlib.sha256(("12663/v4/" + value).encode()).hexdigest()[:32])
        frames.append(block[["user", "venue", "cat", "date", "rating", "source"]].astype(
            {"cat": "int8", "rating": "int8", "venue": "int32"}))
    rows = pd.concat(frames, ignore_index=True).sort_values(["user", "venue", "date", "source"])
    keys = ["user", "venue"]
    rows = rows[rows.date.eq(rows.groupby(keys, sort=False).date.transform("min"))]
    rows = rows[rows.groupby(keys, sort=False).rating.transform("nunique").eq(1)].drop_duplicates(keys)
    return rows.sort_values(["user", "date", "venue"]), dict(raw=total, removed=removed)


# Rebuilds the examples of the first forecast, one for each reviewer with three or four venues.
def first_cohort(rows):
    short = rows[rows.groupby("user").user.transform("size").isin([3, 4])].copy()
    short["i"] = short.groupby("user").cumcount()
    wide = short.pivot(index="user", columns="i", values=["cat", "date", "rating"])
    day = wide.date
    keep = ((wide.cat[0] == wide.cat[1]) & (wide.rating[0] > 3) & (wide.rating[1] > 3)
            & (day[2] > day[1]) & (day[3].isna() | (day[3] > day[2]))
            & wide.cat[0].isin(SOURCE_CATEGORIES) & wide.cat[2].isin(SOURCE_CATEGORIES))
    return pd.DataFrame(dict(facet=wide.cat[0].map(SOURCE_CATEGORIES),
                             target=wide.cat[2].map(SOURCE_CATEGORIES).where(wide.rating[2] > 3, 4),
                             date=pd.to_datetime(day[2])))[keep].astype({"facet": int, "target": int})


# Turns each history into examples: the signed profile before a visit and the outcome of that visit.
def examples(rows):
    rows = rows.sort_values(["user", "date", "venue"])
    users, dates = rows.user.to_numpy(), rows.date.to_numpy()
    cats = rows.cat.map(SOURCE_CATEGORIES).fillna(-1).astype(int).to_numpy()
    ratings = rows.rating.to_numpy()
    out, start = [], 0
    ends = np.r_[np.flatnonzero(users[1:] != users[:-1]) + 1, len(users)]
    for end in ends:
        good, bad, i = [0] * 4, [0] * 4, start
        while i < end:
            j = i
            while j < end and dates[j] == dates[i]:
                j += 1
            profile = tuple((g >= 2) - (b >= 2) for g, b in zip(good, bad))
            if j - i == 1 and cats[i] >= 0 and any(profile):
                out.append((users[i], dates[i], cats[i] if ratings[i] > 3 else 4, *profile))
            for k in range(i, j):
                if cats[k] >= 0:
                    good[cats[k]] += int(ratings[k] > 3)
                    bad[cats[k]] += int(ratings[k] < 3)
            i = j
        start = end
    return pd.DataFrame(out, columns=["user", "date", "target", *LABELS])


# Builds the model input for a set of profiles.
def features(profiles, kind):
    likes, avoids = (profiles == 1).astype(float), (profiles == -1).astype(float)
    parts = [likes]
    if kind != "likes":
        parts.append(avoids)
    if kind == "pairs":
        parts.append(np.column_stack([likes[:, a] * likes[:, b] for a, b in PAIRS]))
    return np.hstack(parts)


# Fits the regression with every reviewer counting the same.
def fit(frame, kind, strength):
    weight = 1 / frame.groupby("user").user.transform("size").to_numpy()
    model = LogisticRegression(C=strength, solver="lbfgs", max_iter=5000, random_state=SEED)
    model.fit(features(frame[LABELS].to_numpy(), kind), frame.target, sample_weight=weight)
    assert model.n_iter_[0] < 5000 and list(model.classes_) == list(range(5))
    return model


# Returns the loss of every example.
def log_loss(probabilities, target):
    return -np.log(probabilities[np.arange(len(target)), target])


# Returns the 95% interval of a mean difference from paired resampling.
def interval(difference):
    rng = np.random.default_rng(SEED)
    means = np.concatenate([rng.choice(difference, (50, len(difference))).mean(1) for _ in range(400)])
    return dict(mean=float(difference.mean()), ci95=np.quantile(means, [.025, .975]).tolist())


# Ranks the unmentioned categories and returns the reciprocal rank and first-place share of the
# one visited next. Equal probabilities share their places.
def neutral_rank(probabilities, profiles, target):
    reciprocal, first = [], []
    for p, profile, y in zip(probabilities, profiles, target):
        rivals = [p[k] for k in range(4) if profile[k] == 0 and k != y]
        above = sum(v > p[y] + 1e-12 for v in rivals)
        level = sum(abs(v - p[y]) <= 1e-12 for v in rivals)
        reciprocal.append(np.mean([1 / (above + 1 + n) for n in range(level + 1)]))
        first.append(1 / (level + 1) if above == 0 else 0)
    return np.array(reciprocal), np.array(first)


# Runs the whole protocol and saves the model and the results.
def main(folder, output):
    output.mkdir(parents=True, exist_ok=True)
    cache = output / "clean.parquet"
    if cache.exists():
        rows, audit = pd.read_parquet(cache), json.loads((output / "audit.json").read_text())
    else:
        rows, audit = clean(folder)
        audit.update(retained=len(rows), reviewers=int(rows.user.nunique()))
        rows.to_parquet(cache, index=False)
        (output / "audit.json").write_text(json.dumps(audit, indent=2))
    assert (audit["retained"], audit["reviewers"]) == (1341263, 835843), audit

    # Step 1: the first forecast must give its published scores on its own reviewers.
    old = json.loads(OLD_MODEL.read_text())
    old_table = np.array(old["forecast"])
    cohort = first_cohort(rows)
    before, after = cohort[cohort.date < CUTOFF], cohort[cohort.date >= CUTOFF]
    p = old_table[after.facet]
    y = after.target.to_numpy()
    reproduced = dict(train=len(before), test=len(after), log_loss=float(log_loss(p, y).mean()),
                      brier=float(((p - np.eye(5)[y]) ** 2).sum(1).mean()), top1=float((p.argmax(1) == y).mean()))
    again = LogisticRegression(C=1, max_iter=2000, random_state=SEED).fit(np.eye(4)[before.facet], before.target)
    reproduced["largest_refit_difference"] = float(np.abs(again.predict_proba(np.eye(4)) - old_table).max())
    print("Reproduced", reproduced)
    assert (len(before), len(after)) == (9914, 6500) and abs(reproduced["log_loss"] - 1.200796) < 1e-6

    # Step 2: separate the reviewers.
    size = rows.groupby("user").user.transform("size")
    bucket = rows.user.str[:8].map(lambda value: int(value, 16) % 10)
    allowed = rows[~((size >= 5) & (bucket >= 4)) & ~rows.user.isin(after.index)]
    data = examples(allowed)
    late = data[data.date >= CUTOFF]
    holdout = late.sort_values(["user", "date"]).drop_duplicates("user")
    train = data[(data.date < CUTOFF) & ~data.user.isin(holdout.user)]
    assert not set(train.user) & set(holdout.user) and train.date.max() < holdout.date.min()

    # Step 3: choose the preprocessing and the regularisation inside the training data.
    part = train.user.str[8:16].map(lambda value: int(value, 16) % 5)
    fold, check = train[(part > 0) & (train.date < "2016-01-01")], train[(part == 0) & (train.date >= "2016-01-01")]
    weight = 1 / check.groupby("user").user.transform("size").to_numpy()
    trials = []
    for kind in ("likes", "signed", "pairs"):
        for strength in (.01, .1, 1, 10):
            model = fit(fold, kind, strength)
            loss = log_loss(model.predict_proba(features(check[LABELS].to_numpy(), kind)), check.target.to_numpy())
            trials.append(dict(kind=kind, C=strength, log_loss=float(np.average(loss, weights=weight))))
    best = min(t["log_loss"] for t in trials)
    order = ["likes", "signed", "pairs"]
    chosen = min((t for t in trials if t["log_loss"] <= best + .0005),
                 key=lambda t: (order.index(t["kind"]), t["log_loss"]))
    print("Trials", *trials, "Chosen", chosen, sep="\n")
    model = fit(train, chosen["kind"], chosen["C"])

    # Step 4: score the holdout once.
    profiles, y = holdout[LABELS].to_numpy(), holdout.target.to_numpy()
    each = 1 / train.groupby("user").user.transform("size").to_numpy()
    prior = np.bincount(train.target, weights=each, minlength=5)
    prior /= prior.sum()
    liked = train[LABELS].to_numpy() == 1
    has_like = liked.any(1)
    target = train.target.to_numpy()
    repeat = np.array([t < 4 and row[t] for t, row in zip(target, liked)])
    rates = np.array([np.sum(each[has_like & mask]) for mask in (repeat, ~repeat & (target < 4), target == 4)])
    rates /= rates.sum()

    # Returns the forecast of the repeat-interest rule for one profile.
    def persistence(profile):
        likes = np.array([v == 1 for v in profile])
        if not likes.any() or likes.all():
            return prior
        result = np.zeros(5)
        result[:4][likes] = rates[0] * prior[:4][likes] / prior[:4][likes].sum()
        result[:4][~likes] = rates[1] * prior[:4][~likes] / prior[:4][~likes].sum()
        result[4] = rates[2]
        return result

    single = np.array([(row == 1).sum() == 1 and row[3] != 1 for row in profiles])
    served = np.array([old_table[np.flatnonzero(row == 1)[0]] if one else prior
                       for row, one in zip(profiles, single)])
    forecasts = dict(v5=model.predict_proba(features(profiles, chosen["kind"])), served=served,
                     popularity=np.tile(prior, (len(y), 1)), repeat=np.array([persistence(row) for row in profiles]))
    loss = {name: log_loss(p, y) for name, p in forecasts.items()}
    square = {name: ((p - np.eye(5)[y]) ** 2).sum(1) for name, p in forecasts.items()}
    hit = {name: (p.argmax(1) == y).astype(float) for name, p in forecasts.items()}
    neutral = np.array([t < 4 and row[t] == 0 for t, row in zip(y, profiles)])
    ranks = {name: neutral_rank(p[neutral], profiles[neutral], y[neutral]) for name, p in forecasts.items()}

    # Summarises one group of holdout reviewers.
    def summary(mask):
        return dict(n=int(mask.sum()), scores={name: dict(
            log_loss=float(loss[name][mask].mean()), brier=float(square[name][mask].mean()),
            top1=float(hit[name][mask].mean())) for name in forecasts},
            log_loss_gain={name: interval((loss[name] - loss["v5"])[mask]) for name in forecasts if name != "v5"},
            brier_gain_served=interval((square["served"] - square["v5"])[mask]),
            top1_gain_served=interval((hit["v5"] - hit["served"])[mask]))

    groups = {"all": np.ones(len(y), bool), "one_supported_like": single,
              "several_likes": (profiles == 1).sum(1) > 1, "gallery_like": profiles[:, 3] == 1,
              "any_avoidance": (profiles == -1).any(1)}
    coverage = {name: dict(train=int(train[train[name] == 1].user.nunique()), holdout=int((holdout[name] == 1).sum()),
                           train_avoid=int(train[train[name] == -1].user.nunique()),
                           holdout_avoid=int((holdout[name] == -1).sum())) for name in LABELS}
    report = dict(audit=audit, reproduced=reproduced, versions=[sys.version.split()[0], np.__version__,
                  pd.__version__, sklearn.__version__], seed=SEED, train_examples=len(train),
                  train_reviewers=int(train.user.nunique()), holdout_reviewers=len(holdout),
                  trials=trials, chosen=chosen, coverage=coverage,
                  groups={name: summary(mask) for name, mask in groups.items() if mask.any()},
                  neutral=dict(n=int(neutral.sum()), scores={name: dict(mrr=float(r.mean()), first=float(f.mean()))
                                                             for name, (r, f) in ranks.items()},
                               mrr_gain={name: interval(ranks["v5"][0] - ranks[name][0])
                                         for name in forecasts if name != "v5"}))
    everyone, one = report["groups"]["all"], report["groups"]["one_supported_like"]
    report["checks"] = dict(
        better=everyone["log_loss_gain"]["served"]["ci95"][0] > 0
        and everyone["scores"]["v5"]["brier"] <= everyone["scores"]["served"]["brier"],
        one_like=one["log_loss_gain"]["served"]["ci95"][0] > -.005,
        ranking=report["neutral"]["mrr_gain"]["served"]["ci95"][0] > -.005,
        covered=[name for name in LABELS if min(coverage[name]["train"], coverage[name]["holdout"]) >= 100])
    artifact = dict(version="category-forecast-2", features=chosen["kind"], inputs=LABELS,
                    outputs=LABELS + ["no_positive"], supported=report["checks"]["covered"],
                    coef=np.round(model.coef_, 8).tolist(), intercept=np.round(model.intercept_, 8).tolist())
    (output / "category-forecast-2.json").write_text(json.dumps(artifact, separators=(",", ":")))
    (output / "results.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k not in ("trials", "audit")}, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
