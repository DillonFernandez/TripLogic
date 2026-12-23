# Trip Logic • Option A verification, 23 December 2026

[GitHub revision](https://github.com/DillonFernandez/TripLogic/commit/a7f3c7e01a845531187fcd4418d9600c4defa031) matched the full revision returned by [Render health](https://triplogic.onrender.com/health). Anonymous access to /traveller-preferences returned 401. [Operating instructions and attribution](https://github.com/DillonFernandez/TripLogic/blob/a7f3c7e01a845531187fcd4418d9600c4defa031/backend/app/ml/FYP.md).

## Scope

Option A, 23 Dec 2026. Controlled FYP integration supersedes the earlier offline-only implementation. Q58.F02–F05 complete for demonstration. Time-limited Firebase claims for dedicated demo identities, explicit reuse consent and learning enabled are required. One supported museum, beach or park like drives pinned category-forecast-1 softmax. Neutral eligible open-place peers only, before pagination. Galleries, unsupported inputs, dislikes, constraints, opt-out and rollback retain deterministic safeguards. Replay, two-occurrence activation, editing, reset, isolation and reload tested. Q58.F01 remains partial for public use. Coverage failed, live predictive transfer unvalidated and academic clearance unconfirmed. No public ML activation or new research experiment.

```mermaid
flowchart TD
    A[Verified Firebase token] --> B[Owner profile and current request]
    B --> C[Existing consent and precedence checks]
    C --> D[Deterministic eligible attraction order]
    D --> E{Time-limited demo and supported like?}
    E -->|No| F[Pagination and itinerary safeguards]
    E -->|Yes| G[Pinned logistic forecast]
    G -->|Eligible peers| H[Stable ordering within matching groups]
    H --> F
    G -->|Error or abstention| F
```

## Checks

Option A, 23 Dec 2026. Two passes each of 95 backend, 34 Auth/Firestore integration and 11 Flutter tests. Flutter analysis clean. Two separate itinerary owner/other-account checks with a fixed matrix. Local model load and predict p95 0.0596 ms over 1000 calls. Colombo 15-result museum demo changed three positions at 6.9106,79.8612 and repeated on reload. Rollback matched baseline. Default six at 6.9271,79.8612 unchanged. A54 SM-A546E local-verification APK installed, cold launch 581 ms. Existing session preserved. Isolated on-phone workflow and production signing unverified. Live Render isolated profile reload, edits, reset, opt-out and account boundary passed.

One local prediction including file integrity verification took a median 0.05165 ms across 1000 measurements. This excludes request processing and provider latency. The local-verification APK had SHA-256 1C617A56EF5AC931BF08E475DD793E9CE8C61DE3530650A4EDF8FC9C071F38CE in both builds. Android verified the v2 signature. This build uses the local QA signing key. The authorized upload configuration android/key.properties was absent.

## Render demonstration

After a first 40-second client read timeout, a 150-second test window allowed the comparison to finish. Flutter uses a 90-second timeout. No app timeout setting was changed. The test used dedicated temporary accounts with identical manual museum likes and prepared pending confirmation data for 15 Colombo attractions at 6.9106, 79.8612. Tests sent the confirmation through the authenticated deployed conversation endpoint. The application supplied the actual places and ordering. No forecast results were injected. The demo differed from the ordinary control at three of fifteen positions. A fresh token reproduced the demo result. The saved response was stable on replay. Switching learning off recovered the control order. The fixture does not verify natural language collection of all initial trip details or Flutter UI interaction. Test identities were removed after the run.

These are selected functional checks. No new training, efficacy estimate, rank-superiority claim, or change to the failed independent forecast decision is implied. The original five-output model and all V1–V4 findings remain unchanged.

## Authenticated itinerary

The first prepared confirmation omitted the prior preference discussion. The server requested more detail on itinerary generation. A subsequent test started with a prepared, unconfirmed Colombo trip context and used the existing preference reuse request. Render generated the review summary. After explicit confirmation, selection of the National Museum of Colombo and a build request, the 24 December 2026 itinerary matched its persisted Firestore payload. This test used the deployed API with an isolated test account and a 90-second per-request timeout. It did not use the A54 UI. No test events were entered into the A54's pre-existing signed-in session. No cross-device test identity was available on the handset.
