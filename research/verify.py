"""Checks that the backend scorer matches the published research results."""

import csv
from hashlib import sha256
from itertools import combinations, groupby
import json
from pathlib import Path
from statistics import mean
import sys

from app.ml.attractions import load_ranker


# Checks the published files against their checksums and repeats the test scores with the
# backend's own code.
def verify(root: Path) -> None:
    manifest = json.loads((root / "manifest.json").read_text())
    for name, digest in manifest["files"].items():
        path = (root / name).resolve()
        if (
            not path.is_relative_to(root.resolve())
            or sha256(path.read_bytes()).hexdigest() != digest
        ):
            raise ValueError(f"Invalid artifact: {name}")
    model = load_ranker(enabled=True)
    if model is None:
        raise ValueError("Pinned model unavailable")
    with (root / "evaluation/attractions_pair_0.1.csv").open() as file:
        expected = {row["user"]: float(row["accuracy"]) for row in csv.DictReader(file)}
    with (root / "processed/attractions.csv").open() as file:
        rows = [row for row in csv.DictReader(file) if row["part"] == "test"]
    results = {}
    for user, group in groupby(rows, key=lambda row: row["user"]):
        candidates = []
        for row in group:
            score = model.utility(
                row["category"],
                float(row["signal"]),
                float(row["frequency"]),
                float(row["cosine"]),
            )
            if score is None:
                raise ValueError("Unexpected abstention")
            candidates.append((int(row["rating"]), score))
        results[user] = mean(
            0.5 if a == b else float((a > b) == (y > z))
            for (y, a), (z, b) in combinations(candidates, 2)
            if y != z
        )
    if (
        not expected
        or results.keys() != expected.keys()
        or any(abs(results[u] - expected[u]) > 1e-10 for u in results)
    ):
        raise ValueError("Reviewer-level pairwise accuracy differs from Colab")
    print(
        f"{len(results)} reviewers, {len(rows)} rows, pairwise accuracy {mean(results.values()):.8f}"
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
