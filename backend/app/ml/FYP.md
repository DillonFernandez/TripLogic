# Trip Logic controlled FYP demonstration

This is a demonstration of forecast-dependent ordering. Academic use remains subject to supervisor approval. The model is served only to demonstration accounts. Neither transfer from historical reviews to app interactions nor superior live rankings has been established.

## Model and provenance

category-forecast-2.json is a multinomial logistic regression, retrained on 31 December 2026 with [train_forecast.py](../../../research/train_forecast.py). Derived from Borowiecki, Pedersen, Mitchell and colleagues, [INCULTUM WP3](https://doi.org/10.5281/zenodo.10934854), EU grant 101004552. The adapted forecast artifact is distributed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Transformation used filtered histories, chronological splitting, likes from two positive reviews of a category and fitted logistic coefficients. No raw histories are bundled. Keep this credit with the artifact.

On 8,777 later, disjoint reviewers the log loss was 1.2680 versus 1.2786 for the policy served before. Top-one accuracy was 49.65% versus 49.41%. The order of unmentioned categories was no better than popularity. See [the results](../../../research/ML08-v5.md). Do not retune on this cohort. No private learning data enters training.

category-forecast-1.json is the first export from the [Colab notebook](https://colab.research.google.com/drive/1ezCL31geeZGONw8D3SAJaJIvLoWqXu9J), from the same source and under the same licence. It is no longer served. The training script needs it for the comparison, and it allows a rollback.

## Operation

Use only a fresh isolated test identity. The existing authenticated conversation endpoint verifies a Firebase ID token with revocation checks. A trusted Firebase administrator must provision a dedicated UID starting with fyp- and set custom claims tripLogicFyp equal to category-forecast-2 and tripLogicFypUntil equal to a future integer Unix timestamp no more than eight hours away. Use a short session, sign in again and keep all keys off the phone. Never grant the claims to ordinary users. No client field, query parameter or profile edit authorizes ML. The standalone recommendation API has no chat consent and remains deterministic.

1. Enable learning. Use two distinct qualifying museum choices in separate turns or set a museum like in travel preferences. Start a new generic attraction request. Accept reuse of usual preferences, then confirm. An explicit category request suppresses reuse.
2. The server resolves current chat, manual, twice-activated learned and default preferences in order. One or more likes among museums, beaches and parks supply the input. A gallery like makes the model abstain, because too few reviewers had one. Dislikes are never positive inputs, and disliked places never move. Unsupported slots, conflict and caution cards stay in place. Unknown warnings must match. Accessibility needs or custom constraints bypass this step.
3. The loader checks a bounded ASCII JSON artifact against a pinned SHA-256 after newline normalization and trimming, once per process. Places of categories the traveller has not mentioned exchange positions only within the same eligibility group, warnings and weather status, and only when their scores differ by at most 2.5 points. Within such a group the categories are mixed in proportion to their probability. No scores, itinerary timing, travel feasibility, user profile or previously saved page is rewritten by inference.
4. Repeat with a manual park avoidance, skip reuse, disable learning, reset and compare an ordinary account. Use a new request after each change. Never treat replay of saved content as fresh inference.

## Rollback

Set TRIP_LOGIC_DISABLE_FYP=1 in the backend environment and restart the service to suppress demo authorization for new requests. Remove demo claims and revoke refresh tokens for immediate account rollback. Mere claim removal can leave an issued token usable until expiry. Retain the deterministic app and historical chats. Missing, oversized, unreadable or mismatched model bytes leave ordering intact. A replacement model needs a reviewed version, integrity pin and new authorisation. Do not change the public release gate from this experiment.
