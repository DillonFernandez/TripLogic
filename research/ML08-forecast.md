# Trip Logic • Focused category forecast and final decision

23 December 2026. The owner approved a narrower ML implementation subject to academic approval. A1 was not adopted. [Protocol](https://drive.google.com/file/d/1YI-cwcH7DtY1fpKxNf1-dm88nkXV0uE7/view) saved at 07:20:30 UTC, [notebook](https://colab.research.google.com/drive/1ezCL31geeZGONw8D3SAJaJIvLoWqXu9J) at 07:21:12 and [run01](https://drive.google.com/drive/folders/1adO6_QO5vQvcG24tN8adNIaX1HVGzw0R) at 07:22:42. One evaluation only. No new dataset search or overall ranking trial.

## Evidence boundary

Original source [INCULTUM WP3](https://doi.org/10.5281/zenodo.10934854), Borowiecki, Pedersen, Mitchell and colleagues, EU grant 101004552. The filtered, pseudonymised, temporally grouped research data retain [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). No private app histories, identifiers as features, raw text, live providers or fabricated labels. This analysis used previously unscored three- and four-venue histories excluded by V4 before fitting. The cleaned source and V4 split file matched their recorded hashes. V4 considered these rows only in aggregate cleaning. Reviewer overlap with the V4 splits was zero. This is internal temporal validation on unseen reviewers. Geographic generalisation and identity independence across separate anonymised publications are unproven.

The cohort had 67,472 short histories. The eligibility mask excluded 51,058. The first two venues had to be distinct, positive and in the same category. Third feedback had to occur later and be unambiguous. Training used 9,914 reviewers through 2017 and evaluation used 6,500 from 2018 onward. There were 2,233 positive non-repeat outcomes. The target is conditional on a third observed review. A non-positive review is a separate outcome and does not imply an app rejection. Restricting to short histories may select less active reviewers.

## Model card

Fixed scikit-learn multinomial logistic regression with one-hot activated facet, L2, C=1, intercept, lbfgs, 2000 maximum iterations and seed 12663. Only museum, beach, park/garden and gallery histories are represented. The output is a distribution over the four third-review categories and no positive outcome. The model does not estimate travel feasibility, general satisfaction or candidate order. No forecast should be shown as a customer rating or used to infer an unexpressed dislike. No writes to profiles. Do not serve or promote this artifact.

| Predictor | Mean log loss ↓ | Multiclass Brier ↓ | Top-one accuracy |
|---|---:|---:|---:|
| Fitted category forecast | 1.200796 | 0.619350 | 54.6923% |
| Repeat-interest baseline | 1.220838 | 0.630657 | 54.8308% |
| Marginal distribution | 1.327253 | 0.696104 | 45.0308% |
| Input-averaged forecast | 1.327261 | 0.696108 | 45.0308% |

Paired log-loss gains versus persistence, marginal and input-averaged forecasts were 0.020042, 0.126457 and 0.126465 nats. One-sided multiplicity-adjusted bootstrap lower bounds were 0.013569, 0.113186 and 0.113190 respectively. This establishes better probabilistic scoring within this sample. Persistence correctly classified nine more cases at top one. No conclusion of improved recommendation ordering follows.

| Input | Training | Assessment | Required per split |
|---|---:|---:|---:|
| Museums | 5897 | 3812 | 100 |
| Beaches | 2266 | 1594 | 100 |
| Parks and gardens | 1739 | 1081 | 100 |
| Galleries | 12 | 13 | 100 |

The forecast vectors differed by activated input. Museum history produced a museum forecast of 0.598600, beach history 0.213760 for that same outcome. These are research outputs, not live user preference probabilities. All preregistered screens except per-category coverage passed. Galleries fell short by 88 training and 87 assessment reviewers. The scope cannot be reduced after inspecting results. Both forecast_pass and release are false. Preserve the evidence and retire this assessment. No follow-up trial is scheduled.

## Reproducibility and safeguards

Colab Free CPU completed all three code cells. Python 3.13.18, pandas 2.2.3, NumPy 2.4.6 and scikit-learn 1.6.1. All three output hashes matched complete.json. The notebook checks immutable saved bytes on reuse. Download the [research-only artifact](https://drive.google.com/file/d/11_LPWGcrYJTC5sdtZ63NdAdJQ_aJsWsx/view) and [assessment](https://drive.google.com/file/d/1zNIAPYYnn-RUvCEV4GEe90rVCA2B5OJt/view) only for review. Current chat, manual choice, consented twice-activated learning and defaults remain in order. Opposing activations abstain. Editing, reset, opt-out, duplicate handling, account isolation, mandatory constraints and the existing deterministic fallback remain unchanged.


## Application verification

23 Dec 2026. 27 focused tests and 7 isolated Firebase checks passed. Authenticated deterministic recommendations, replay suppression, two-event activation, manual override, account isolation, reset, opt-out and itinerary access with fixture routing checked. Model diagnostic offline only. Render health OK, anonymous place search 401. Galaxy A54 SM-A546E debug 1.0.0 installed and cold launched in 4051 ms. No authenticated live ML test, new deployment or production signing verification.

The Firebase Auth and Firestore emulator checks staged two distinct museum likes from indexed places through the learning transaction. Replaying the first did not activate learning. A reloaded owner profile supplied the activated input to a separate offline calculation. The other account and an overriding manual avoidance supplied no eligible learned input. The authenticated recommendation endpoint continued to serve deterministic results. The itinerary check persisted a timed response with a fixed route matrix and verified owner access and a 403 for a second account. These checks do not establish authenticated on-device behaviour, live routing, transfer validity or production model loading.

Local HEAD and origin/main matched at 23ce349. The A54 resumed Trip Logic in the foreground against the configured Render URL. Health and access checks alone cannot identify the deployed commit. No application changes were promoted. ML08, ML09 and ML10 remain open.
