# Trip Logic controlled FYP demonstration

This is a demonstration of model-dependent ordering. Academic use remains subject to supervisor approval. The model is served only to demonstration accounts. Neither transfer from historical reviews to app interactions nor superior live rankings has been established.

## Model and provenance

category-ranking-1.json is a multinomial logistic regression, trained on 31 December 2026 with [train_ranking.py](../../../research/train_ranking.py). Derived from Borowiecki, Pedersen, Mitchell and colleagues, [INCULTUM WP3](https://doi.org/10.5281/zenodo.10934854), EU grant 101004552. The adapted model is distributed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Transformation used filtered histories, earlier choices of each reviewer per kind of place (counted up to two), the kinds each town offers and fitted logistic coefficients. No raw histories are bundled. Keep this credit with the artifact.

On 35,010 unseen reviewers in France and Spain the mean reciprocal rank of unmentioned kinds was 0.7644, against 0.7045 for category-forecast-2 and 0.7520 without the traveller's choices. The check on Sri Lankan reviews was not passed, so ordinary travellers do not get the model. See [the results](../../../research/ML08-v6.md). Do not retune on this cohort. No private learning data enters training.

category-forecast-1.json and category-forecast-2.json are earlier models from the same source and under the same licence. They are no longer served. The training scripts need them for the comparison.

## Operation

Use only a fresh isolated test identity. The existing authenticated conversation endpoint verifies a Firebase ID token with revocation checks. A trusted Firebase administrator must provision a dedicated UID starting with fyp- and set custom claims tripLogicFyp equal to category-ranking-1 and tripLogicFypUntil equal to a future integer Unix timestamp no more than eight hours away. Use a short session, sign in again and keep all keys off the phone. Never grant the claims to ordinary users. No client field, query parameter or profile edit authorizes ML. The standalone recommendation API has no chat consent and remains deterministic.

1. Enable learning. Use two distinct qualifying museum choices in separate turns or set a museum like in travel preferences. Start a new generic attraction request. Accept reuse of usual preferences, then confirm. An explicit category request suppresses reuse.
2. The server resolves current chat, manual, twice-activated learned and default preferences in order. One or more likes among museums, beaches, parks and temples activate the model. Single learned choices and the kinds among the found places are further inputs. A gallery like makes the model abstain, because too few reviewers had one. Dislikes are never positive inputs, and disliked places never move. Unsupported slots, conflict and caution cards stay in place. Unknown warnings must match. Accessibility needs or custom constraints bypass this step.
3. The loader checks a bounded ASCII JSON artifact against a pinned SHA-256 after newline normalization and trimming, once per process. Places of categories the traveller has not mentioned exchange positions only within the same eligibility group, warnings and weather status, and only when their scores differ by at most 2.5 points. Within such a group the categories are mixed in proportion to their probability. No scores, itinerary timing, travel feasibility, user profile or previously saved page is rewritten by inference.
4. Repeat with a manual park avoidance, skip reuse, disable learning, reset and compare an ordinary account. Use a new request after each change. Never treat replay of saved content as fresh inference.

## Ordinary travellers

A model reaches ordinary travellers only when its file says ordinary is true, which [train_choices.py](../../../research/train_choices.py) writes after a passed test under [the V7 protocol](../../../research/ML08-v7-protocol.md). The current file does not say so. To serve such a model, add its file here and change VERSION and DIGEST in fyp.py after a review. The app needs no update. TRIP_LOGIC_DISABLE_FYP=1 switches it off as well.

## Rollback

Set TRIP_LOGIC_DISABLE_FYP=1 in the backend environment and restart the service to suppress demo authorization for new requests. Remove demo claims and revoke refresh tokens for immediate account rollback. Mere claim removal can leave an issued token usable until expiry. Retain the deterministic app and historical chats. Missing, oversized, unreadable or mismatched model bytes leave ordering intact. A replacement model needs a reviewed version, integrity pin and new authorisation. Do not change the public release gate from this experiment.
