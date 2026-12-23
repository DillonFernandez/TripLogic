# Trip Logic controlled FYP demonstration

This is a demonstration of forecast-dependent ordering. Academic use remains subject to supervisor approval. The four-category experiment failed its preregistered coverage criterion (12 development and 13 test gallery reviewers, 100 required per split). The artifact retains release=false. Restricting this demonstration to three supported inputs after assessment is not fresh validation. Neither transfer from historical reviews to app interactions nor superior live rankings has been established.

## Model and provenance

category-forecast-1.json is the fixed multinomial logistic regression export from the [Colab notebook](https://colab.research.google.com/drive/1ezCL31geeZGONw8D3SAJaJIvLoWqXu9J). Derived from Borowiecki, Pedersen, Mitchell and colleagues, [INCULTUM WP3](https://doi.org/10.5281/zenodo.10934854), EU grant 101004552. The adapted forecast artifact is distributed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Transformation used filtered short histories, chronological splitting, one-hot encoding and fitted logistic coefficients. No raw histories are bundled. Keep this credit with the artifact.

On 6,500 later, disjoint reviewers the five-outcome log loss was 1.200796 versus 1.220838 for persistence. Top-one accuracy was 54.6923% versus 54.8308%. Do not retune on this cohort. No private learning data enters training.

## Operation

Use only a fresh isolated test identity. The existing authenticated conversation endpoint verifies a Firebase ID token with revocation checks. A trusted Firebase administrator must provision a dedicated UID starting with fyp- and set custom claims tripLogicFyp equal to category-forecast-1 and tripLogicFypUntil equal to a future integer Unix timestamp no more than eight hours away. Use a short session, sign in again and keep all keys off the phone. Never grant the claims to ordinary users. No client field, query parameter or profile edit authorizes ML. The standalone recommendation API has no chat consent and remains deterministic.

The test files below are no longer in the project. Restore them from Git commit f309f34 first. For a reproducible isolated check run backend/integration_tests/test_ib23_traveller_preferences.py against localhost Auth and Firestore emulators with demo-triplogic-ib15. The test creates its own accounts. Run backend/tests/test_fyp_forecast.py to compare all nine supported probabilities to the saved export and verify the exact order with and without inference.

1. Enable learning. Use two distinct qualifying museum choices in separate turns or set a museum like in travel preferences. Start a new generic attraction request in Colombo. Accept reuse of usual preferences, then confirm. An explicit category request suppresses reuse.
2. The server resolves current chat, manual, twice-activated learned and default preferences in order. Exactly one supported like supplies the one-hot input. Museums, beaches and parks are supported. Multiple supported likes abstain. Dislikes are deterministic exclusions from ML movement, never positive inputs. Unsupported slots, galleries, conflict and caution cards stay in place. Unknown warnings must match. Accessibility needs or custom constraints bypass this experiment.
3. The loader checks a bounded ASCII JSON artifact against a pinned SHA-256 after newline normalization and trimming. Inference computes all five logits and the original softmax. Only supported neutral peers in matching eligibility, weather, route-score and party-score groups can exchange positions before pagination. With a museum input, parks have higher probability than beaches. A list with no exchangeable pair is unchanged. No scores, itinerary timing, travel feasibility, user profile or previously saved page is rewritten by inference.
4. Repeat with a manual park avoidance, skip reuse, disable learning, reset and compare an ordinary account. Use a new request after each change. Never treat replay of saved content as fresh inference.

## Rollback

For the current index, request 15 attractions around Colombo (6.9106, 79.8612) with a museum like and no additional constraints. Compare all pages. The default six at 6.9271, 79.8612 did not change order in verification. This is a selected demonstration case, not an unbiased evaluation or evidence of improved ranking quality.

Set TRIP_LOGIC_DISABLE_FYP=1 in the backend environment and restart the service to suppress demo authorization for new requests. Remove demo claims and revoke refresh tokens for immediate account rollback. Mere claim removal can leave an issued token usable until expiry. Retain the deterministic app and historical chats. Missing, oversized, unreadable or mismatched model bytes leave ordering intact. A replacement model needs a reviewed version, integrity pin and new authorisation. Do not change the public release gate from this experiment.
