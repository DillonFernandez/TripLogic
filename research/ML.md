# Trip Logic • Secondary-data ranking study v1

This archived study preserves the original experiments. The application has since retired the commercial places service and customer review scores. See the [open-data update](ML08-v2.md) for current activation limits.

## Decision

Keep the current backend ranking for every live request. The validation-selected attraction model lost 0.00382 NDCG@3 against the reduced category rule on 48 independent test reviewer IDs. The 95% paired interval includes both loss and gain. The separate restaurant study also failed to establish improvement. The current feedback projection can reward avoidance. These findings preclude enabling personalised inference.

[Executable Colab notebook](https://colab.research.google.com/drive/1eil1-gSSnMMgfD-SK7b5hd3tCIg-sN-4) · [Research files](https://drive.google.com/drive/folders/10Os6h9D4GaRRaDPD51MNc6lCztQJ8Viq) · [Evaluation tables](https://drive.google.com/drive/folders/1vtS2pE-EocH6c5nNHkQ8ldHkRjcW9nHd) · [Graphs](https://drive.google.com/drive/folders/1GwmqGMvgNcSWH32fIWB_5S7NOtnjL9Lj)

## Data and permitted use

- Taniya Sewwandi, SLIIT (2023), [Tourist Reviews of Sri Lankan Destinations Dataset v1](https://doi.org/10.5281/zenodo.10073091), CC BY 4.0. Zenodo reports Reviews.csv, 9,178,949 bytes, MD5 da9f4fedb69e063194d0b6bf450be5d4. The record describes published reviews. Reviewer identity, completeness of collection and independent clearance for the underlying text remain unverified.
- [UCI Machine Learning Repository, Restaurant & consumer data](https://archive.ics.uci.edu/dataset/232/restaurant+consumer+data), 2012, CC BY 4.0. Used rating_final.csv and chefmozcuisine.csv. The restaurant study uses a different population and scale. It cannot justify Sri Lankan restaurant deployment.
- Both sources require attribution under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes are described below. Keep originals and row-level manifests private. Row numbers permit linkage to the originals. No participant contact, app histories, provider records, contact details, review prose or demographic fields were used as training features.
- [Foursquare Developer Master Terms §§7.5.7–8](https://foursquare.com/legal/terms/enterprise-developermasterterms/) restrict signal mixing where applicable and service use for algorithm or ML development. No account-specific exception was established. Application requests, retrieval pools and provider-derived feedback must stay outside the research scorer pending clearance.

## Replication

Use a fresh Colab Free CPU session. Run the linked notebook in order. The last cell offers a ZIP download. The first run's extracted snapshot is stored in Drive. A restarted session reproduced the reported rounded metrics. Runtime latency and archive hashes can vary. The manifest records Python 3.13.18, scikit-learn 1.6.1, dependency versions, seed 12663, URLs and SHA-256 digests. Recover after a disconnect by rerunning from the beginning. The short run rebuilds outputs in the runtime. Automatic checkpoint continuation has not been implemented.

Read original/ only for replication. clean/ contains analysis rows and exclusion logs. processed/ contains candidate features and matrices. splits/ maps each reviewer to one partition and lists the history source rows per target. models/ contains research-only joblib snapshots. Never deserialize these in the app. evaluation/ includes validation results and test rows by reviewer. graphs/ plots paired differences.

Run the following from the project root against a downloaded Research directory to verify the backend scores without scikit-learn or Colab. The test files named in this document are no longer in the project. Restore them from Git commit f309f34 before running the last command or the integration runs.

```powershell
$env:PYTHONPATH='backend;backend/tests'
& .\backend\.venv\Scripts\python.exe research/verify.py '<Research directory>'
& .\backend\.venv\Scripts\python.exe -m unittest test_ml_transfer test_traveller_preferences_ib23
```

## Transformations and sampling

The CSV failed UTF-8 decoding at byte 118409. Latin-1 preserves byte identity. Grouping uses stripped labels, without transliteration or fuzzy merging. Exclude text, titles, votes, contributions, user geography, locale and travel date. Parse publication timestamps in UTC. Publication order approximates information availability and can differ from visit order. Validate numeric rating domains and single category assignment per attraction. Use integer codes for reviewer grouping only. Source row numbers are one-based data records excluding the header.

The 16,156 reviews cover 10,475 IDs, 76 names, 36 city labels and 11 categories. 12,845 ratings are four or five stars. No identical full rows were observed. Keep the first published user–destination observation, breaking ties by source row. Remove 104 later repeats, leaving 16,052. UCI has 1,161 ratings from 138 IDs over 130 restaurants. Join a sorted set of cuisines per venue. Exclude 288 ratings lacking cuisine evidence, leaving 873 ratings across 95 venues. Missing cuisine may bias the sample. Neither dataset supplies exposure or rejected alternatives.

Require at least four distinct venues. Assign each attraction reviewer by last publication year to training through 2017, validation in 2018–19 or test from 2020. Start targets at the later of the period boundary and the UTC day after the second publication. Use strictly earlier history. For undated restaurants assign whole reviewers with seeded probabilities 0.6/0.2/0.2 and use two randomly held profile observations. Require at least two remaining candidates with different ratings. This conditions the evaluation on observed variation and favours active reviewers.

| Study       | Training reviewers / targets | Validation |     Test |
| ----------- | ---------------------------: | ---------: | -------: |
| Attractions |                     53 / 184 |  154 / 642 | 48 / 228 |
| Restaurants |                     43 / 241 |    18 / 84 | 19 / 115 |

## Model cards and metrics

Each query ranks one person's other reviewed places retrospectively. Category frequency is history tag overlap divided by history length. Cosine normalises overlap by the history count norm and candidate tag norm. Signal averages the signs of matching ratings relative to 3 for attractions and 1 for restaurants. Missing overlap contributes zero. Use training-only tag vocabulary, binary category flags and signal-by-tag interactions. No rating, ID, future vote, route estimate or weather value enters as a target-side feature.

The reduced rule orders by signal sign. Cosine measures content similarity. Multinomial logistic regression and random forest rank by expected rating. Pairwise logistic regression uses symmetric feature differences for unequal ratings, zero intercept and L2 regularisation. Each reviewer has unit training mass. Logistic C grid 0.1, 1, 10. Forest uses 150 trees and minimum leaf sizes 3 or 10. Hybrid adds 0.25 times the hyperbolic tangent of pair utility to rule priority. It cannot reverse distinct rule tiers. It has no live eligibility information.

Select within families and overall by validation NDCG@3. Report mean per reviewer with linear rating gains and tie averaging for NDCG. Other top-k measures break ties by source order. Relevant means at least four stars or UCI rating two. Precision divides by min(3, candidate count). Zero relevant targets yield zero recall and reciprocal rank. MRR uses the full list. Unequal-rating pair accuracy gives prediction ties half credit. MAE and RMSE apply to expected ratings only. Bootstrap paired differences over reviewers 5,000 times with percentile intervals. Cold results zero history features for the same retained users. This is an ablation, not evidence about newly registered travellers.

| Model        | Attraction NDCG@3 | Restaurant NDCG@3 |
| ------------ | ----------------: | ----------------: |
| Reduced rule |           0.94146 |           0.77540 |
| Cosine       |           0.93622 |           0.79421 |
| Multinomial  |           0.93565 |           0.78828 |
| Forest       |           0.92520 |           0.77281 |
| Pairwise     |           0.93765 |           0.79537 |
| Hybrid       |           0.93801 |           0.78611 |

| Validation choice      | Test delta and 95% interval  | Precision@3 | Recall@3 |  Hit@3 |    MRR | Pair accuracy | Cold NDCG@3 |
| ---------------------- | ---------------------------- | ----------: | -------: | -----: | -----: | ------------: | ----------: |
| Attraction pair C=0.1  | −0.00382 [−0.01500, 0.00813] |      .81597 |   .75897 | .97917 | .91319 |        .51547 |      .93129 |
| Restaurant hybrid C=10 | +0.01071 [−0.04593, 0.06959] |      .50000 |   .56723 | .89474 | .65497 |        .46433 |      .81665 |

First-run p95 for scoring three precomputed vectors over 100 calls was 0.687 ms and 0.198 ms respectively. The second run measured 0.174 and 0.216 ms. These exclude APIs and feature construction. High ratings, short lists, ties and cross-city comparisons constrain interpretation. None of these comparisons measures improvement over the full Trip Logic engine. Reusing this test set for further tuning would compromise its independence.

## Backend boundaries and rollback

```mermaid
flowchart LR
  A[Published datasets] --> B[Colab cleaning and splits] --> C[Validation and test]
  C --> D[Private Drive snapshot]
  D --> E[Pinned numerical artifact]
  E --> F[Offline backend parity check]
  G[Authenticated profile and current chat] --> H[Consent and rule precedence]
  H --> I[Existing eligibility and ranking] --> J[Saved pages and itinerary]
```

The offline module pins the SHA-256 of normalised JSON and abstains by default. The numerical export uses the 25 double-precision coefficients of the attraction pair model in training feature order. To regenerate in the trusted notebook use fitted['attractions'][1]['pair_0.1'].coef*[0].tolist() with fitted['attractions'][2].classes*.tolist(). The backend verification matched all 48 per-reviewer pair accuracies. No HTTP route enables it. Utility is neither the displayed Match score nor a probability.

Two distinct avoid events activate Museums under Q50. Projecting that history to signal −1, frequency 1 and cosine 1 still scores museums above an unseen beach. Exposure can overwhelm dislike. The regression test records this counterexample. A signed rating, a rejection and a manual choice lack demonstrated equivalence. App activation requires a validated transfer, provider permission, measured benefit on independent evidence and verified eligibility, consent, isolation, persistence and rollback. Preserve current chat over manual over activated learned over defaults. Keep hard constraints ahead of all preferences and retain the original ordering on unsupported inputs. Never fit on private interactions.

There is no authorised production model version to deploy. Keep the scorer disabled and the current recommendation path intact. For research rollback disable loading and restore the previously reviewed artifact and matching digest together. A future production version requires independent signing, HTTPS configuration, isolated account and device acceptance and explicit release approval.

## Application verification

Backend unit checks were split into 625 tests and two generated tests. The latter exercise 10,000 generated chat states and 500 sequences containing 17,403 transitions. The first verbose run reported both generated tests passing before interruption. The second stress run used a process-only typed LRU cache of size 128 around the unchanged is_supported_coordinate function for identical inputs (705,270 hits and 10 misses). This measurement cannot establish production latency. No cache was added to the application.

The initial combined runs were stopped after a workflow fixture entered Firestore failure persistence. A Python socket guard cannot establish isolation of native gRPC calls. No successful external write was observed. Subsequent unit checks used anonymous Firebase Admin credentials, demo-triplogic-ib15, loopback emulator hosts, blocked outbound Python sockets and fail-fast database doubles for the 625-test partition. Use the emulator runs below for actual persistence and rules evidence. Corrections covered stale test assumptions about extracted counts, hotel fields, explicit place queries, unverified dietary warnings, failure persistence, paging and Firestore field deletion. They do not demonstrate availability of live providers.

The existing deterministic application was tested separately from the offline scorer. Two runs of `flutter test --no-pub --reporter expanded` passed 92 tests each, including local preview fixtures under the ignored test/.private directory. A checkout without those fixtures contains 43 tracked tests. Preview doubles logged HTTP 400 on preference chip requests, so those screens give no assurance about live chip loading. Flutter analysis passed.

For the backend integration runs, use Firebase CLI 14.27.0 with a temporary config referencing a copy of the repository's firestore.rules. Bind Auth to 127.0.0.1 port 19099 and Firestore to 127.0.0.1 port 18080. Run with `emulators:exec --project demo-triplogic-ib15 --only auth,firestore`. Set PYTHONPATH to the absolute backend path and run the following in that child process from the repository root. This preinitialises Firebase Admin before application import to avoid loading production credentials.

```python
import os
import unittest
import firebase_admin
from firebase_admin import credentials
from google.auth.credentials import AnonymousCredentials

class Local(credentials.Base):
    def get_credential(self):
        return AnonymousCredentials()

if (os.environ.get("FIRESTORE_EMULATOR_HOST") != "127.0.0.1:18080"
        or os.environ.get("FIREBASE_AUTH_EMULATOR_HOST") != "127.0.0.1:19099"):
    raise RuntimeError("Isolated emulators required")
firebase_admin.initialize_app(Local(), {"projectId": "demo-triplogic-ib15"})
for check in range(2):
    result = unittest.main(module=None, exit=False, argv=[
        "unittest", "discover", "-s", "backend/integration_tests", "-v",
    ])
    if not result.result.wasSuccessful():
        raise SystemExit(1)
```

Both passes ran 31 tests. The IB23 test exercised separate emulator identities, manual edits, two transactional learning events, chat deletion, opt-out, confirmed reset and a stale post-reset update. The rules test now changes an automatically assigned title flag from true to false because writing the existing value leaves the changed-key set empty. No production rules changed.

Two local builds with `flutter build apk --release --no-pub --dart-define=API_BASE_URL=http://127.0.0.1:8000` succeeded. The Android toolchain reported an SDK XML version warning. The first debug-signed build reached the signed-out welcome screen on a physical SM-A546E. The 602 ms launch measurement is a single observation. Authenticated device journeys, cross-device persistence, actual provider compatibility and production signing remain unverified.

## Later work

The category forecast was retrained on 31 December 2026. See [the V5 results](ML08-v5.md) and [their protocol](ML08-v5-protocol.md). It was followed by a category ranking, tested on new reviewers and countries. See [the V6 results](ML08-v6.md) and [their protocol](ML08-v6-protocol.md).

On 2 January 2027 the app gained a separate, voluntary way to share choices for training. [The V7 protocol](ML08-v7-protocol.md) sets its rules, [train_choices.py](train_choices.py) counts, trains and tests, and no model has been trained with it. The private learned preferences of accounts are still never used for training.
