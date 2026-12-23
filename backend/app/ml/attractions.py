"""Fixed pairwise utility for published attraction data, pending live transfer approval."""

from dataclasses import dataclass
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

_ARTIFACT = Path(__file__).with_name("attractions-v1.json")
_DIGEST = "a475e30caef2a57a5cc03e04b67462452180e3e39b7f751134ca2023789e8e55"


@dataclass(frozen=True)
class AttractionRanker:
    categories: tuple[str, ...]
    weights: tuple[float, ...]

    def utility(self, category: str, signal: float, frequency: float, cosine: float) -> float | None:
        """Return a relative score, or abstain on unsupported inputs."""
        if type(category) is not str or category not in self.categories:
            return None
        for value in (signal, frequency, cosine):
            if type(value) not in (int, float) or not -1 <= value <= 1:
                return None
        if frequency < 0 or cosine < 0:
            return None
        index = self.categories.index(category)
        weights = self.weights
        return (
            weights[0] * signal + weights[1] * frequency + weights[2] * cosine
            + weights[3 + index] + weights[3 + len(self.categories) + index] * signal
        )

    def preference_delta(self, category: str, choice: str | None) -> float | None:
        """Offline v2 contrast. Remove exposure and category bias at fixed history."""
        if choice is not None and (type(choice) is not str or choice not in ("like", "avoid")):
            return None
        neutral = self.utility(category, 0, 0, 0)
        if neutral is None or choice is None:
            return None if neutral is None else 0.0
        direction = 1 if choice == "like" else -1
        predicted = self.utility(category, direction, 0, 0)
        if predicted is None:
            return None
        delta = predicted - neutral
        # Abstain if a later artifact would reverse or erase explicit intent.
        return delta if isfinite(delta) and direction * delta > 0 else None


def load_ranker(*, enabled: bool = False) -> AttractionRanker | None:
    """Pin order, version and parameters to a reviewed source release."""
    if enabled is not True:
        return None
    try:
        with _ARTIFACT.open("rb") as file:
            raw = file.read(8193)
    except OSError:
        return None
    if len(raw) > 8192:
        return None
    raw = raw.replace(b"\r\n", b"\n").strip()
    if sha256(raw).hexdigest() != _DIGEST:
        return None
    model = json.loads(raw)
    weights = tuple(model["weights"])
    if model["version"] != "attractions-pair-v1" or len(weights) != 25 or not all(map(isfinite, weights)):
        return None
    return AttractionRanker(tuple(model["features"][3:14]), weights)
