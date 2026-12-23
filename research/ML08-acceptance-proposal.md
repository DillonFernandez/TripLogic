# Trip Logic • Hybrid ML production acceptance proposal A1

23 December 2026 • Draft for explicit owner decision • No release authority

## Decisions

The owner approves the revised research objective subject to any required FYP supervisor approval. Supervisor clearance has not been verified.

> To design, implement and empirically evaluate a hybrid personalised tourism recommendation system that combines machine learning with deterministic travel constraints and continuously evolving individual preference profiles, examining ranking effectiveness, preference-direction correctness, safety, robustness and practical applicability against established deterministic baselines.

The existing production superiority gate remains binding. A1 would replace its overall superiority test with prospective non-inferiority plus mandatory superiority on meaningful personalisation decisions. It changes no other release gate. Approval of the objective, this draft's existence, a statistical pass or a model's ability to change ranks cannot by itself enable deployment.

[V4 results](https://drive.google.com/file/d/1rSe2k6R6IJzanl8S-j_zc9hZoCbS3Wy0/view) remain a negative result. Only 12 reviewers had both an avoided target and a viable alternative. Overall hybrid NDCG@3 was 0.96184181 versus 0.96190771 and 0.96200441. V1–V4 are inspected. No retroactive A1 decision is valid. Do not search for a favourable result.

## Proposed loss budget

Use reviewer-average, linear-gain, tie-averaged NDCG@3 on a 1–5 research relevance scale. For an ideal list [5,4,3], swapping the first two loses (1−1/log₂3)/(5+4/log₂3+3/2) = 0.0409000. A proposed average budget of less than one such swap per 100 queries, rounded down, gives a maximum loss of 0.0004 absolute NDCG. This is an equivalent average loss, not a guarantee about the number of harmed users. No loss budget applies to exclusions, preferences crossing tiers, privacy or security.

This is a proposed product judgement, not an empirically established tolerance or a margin inferred from V4 intervals. The rationale is that a model restricted to ties can only help a subset, so even small population losses need a strict limit. Confirm that this tradeoff is acceptable to the owner and supervisor before registration. Use the same ceiling on mixed avoidance. If the relevance scale or application objective differs, or the sponsor cannot justify this loss, stop and retain the existing policy. No widening for feasibility. The combination of a loss ceiling and a positive benefit test is essential.

## Data eligibility and one-time evaluation

1. Do not start a new experiment until the owner explicitly approves the policy and any academic conditions are resolved. Before opening outcome data, register the source selection rule, source/version, permissions for research and separately for model serving, transformations, scope, date boundary, split salt, model hash, both baselines, ablation, endpoints, support floors, power, handling of ties, fallback, stopping rules and analysis code. Timestamp and hash the specification in Drive. A private timestamp is not public registration.
2. Only free published secondary evidence with stable pseudonymous reviewer IDs, distinct places, unambiguous facets, chronology and interpretable feedback qualifies. Check cross-release duplicates and provenance without reidentification. Exclude overlap, ambiguous joins and previously inspected partitions. If independence cannot be supported, results remain exploratory. No recruitment, private user histories, commercial feeds or fabricated labels. No training on app events. No public redistribution without applicable rights.
3. Use Colab Free. Preserve licensed originals where permitted, separate subject-minimised tables, source-row exclusion reasons, dependencies, seeds, checksums, splits, logs and signed model specification. Verify checkpoint reuse and fresh-runtime parity on development data before opening assessment. Fit preprocessing, mappings, hyperparameters and candidate only on independent development data. Never select on final results.
4. Preassign disjoint reviewer groups. Development outcomes end strictly before assessment targets. Hold back the final three distinct venues plus same-day boundary ties once per eligible reviewer. Require at least two earlier distinct venues. Include constant target ratings, abstentions and fallback outcomes. Apply identical frozen eligibility, policy and candidate ordering to all methods. No artificial negatives. A history of two distinct scores above three supports like, two below three supports avoid, three is neutral, conflicting activation abstains. Rating proxies require independent validation against explicit secondary choice signals before any transfer to live selections, acceptances or rejections. Without that evidence, no activation.
5. Fix source and date windows once. Count eligible histories without reading test outcomes. Keep the representative population intact. A prespecified, independently sampled avoidance supplement may support only its designated stratum and must have equivalent inclusion rules. No pooling enriched cases into the overall mean. If counts or precision are insufficient, stop. Do not add sources after seeing effects, repeat tests, remove difficult queries or change the margin. Retire the final partition on first evaluation.

## Seven mandatory paired comparisons

Freeze B1 as the exact production deterministic ordering with applicable safeguards and B2 as the stronger training-only category-mean comparator inside equally liked slots. Freeze A as the full model with personal profile interactions removed, retaining category main effects and the same deterministic preferences. B2 is research-only. If a benchmark cannot be reproduced on the selected evidence, the comparison is inconclusive. A proxy benchmark does not authorise live deployment.

| Prespecified population | Comparators | Required lower bound for hybrid minus comparator |
|---|---|---|
| All eligible reviewers including fallback | B1, B2 | Strictly above −0.0004 on both |
| Mixed avoidance with an eligible alternative of equal mandatory and accessibility standing | B1, B2 | Strictly above −0.0004 on both |
| Actionable personalisation with two distinct equally liked supported facets able to affect the top three before scoring | B1, B2, A | Strictly above zero on all three |

All seven must pass. The third comparison group distinguishes learned personalisation from category effects, a rule or model invocation alone. Define actionability before seeing predictions or relevance. Require evidence of genuine top-three changes with traceable model version and directionally valid counterfactual profile changes. Report affected share, wins, losses, ties, severe rank drops, abstentions, cold start, country and facet breakdowns. Retain Precision@3, Recall@3, Hit Rate@3, MRR, pairwise accuracy and inference latency as secondary checks with predeclared relevance definitions and existing performance budgets. A material subgroup regression requires investigation and blocks release.

Use one paired difference per independent reviewer. Lock one-sided family error at 0.025 with Bonferroni α = 0.025/7 per comparison. Use 100,000 paired reviewer-cluster bootstrap resamples, seed 12663, retaining the prespecified sampling strata. Report the lower α quantile, raw paired differences and ordinary two-sided 95% intervals. Check interval calibration and dependence on development data. Unresolved clustering, unstable tails or degenerate resamples are inconclusive. A zero-width interval is never proof of safety. An exact invariant may establish a code property but cannot substitute for empirical support.

## Minimum evidence and feasibility

Require at least 299 independent mixed avoidance reviewers with zero violations and at least 299 distinct actionable positive reviewers. Also require adequate evidence for each category proposed for activation, including both directions and direct mapping. Untested facets remain deterministic. The 299 threshold follows from the exact one-sided 95% zero-event bound 1−0.05^(1/n), which is 0.9969% at 299. It applies to the predefined aggregate safety population under independence, not each subgroup. Even one observed violation blocks release. This floor does not permit a 1% violation rate and does not establish ranking power.

For each paired comparison use a conservative development-based SD estimate and the prespecified distance g from the null. A first approximation is ceil(((z(1−0.025/7)+z(1−0.10/7)) × SD / g)²). For non-inferiority at an assumed tie, g = 0.0004. For superiority, specify a defensible expected gain before assessment. Do not assume a positive gain from V4. Estimate uncertainty from independent development reviewers. Validate joint power of at least 90% using development-only reviewer resampling with real coverage, tied outcomes, subgroup dependence and dropout. Freeze the larger of the screening floor and the powered sample requirement in each stratum. If a plausible effect cannot be defended, mark feasibility unresolved.

[Colab calculator](https://colab.research.google.com/drive/1Ou8FzXYHv1WO5LFRgpTeIUi_5_OQ8xPb) • Hypothetical sensitivity analysis only

| Assumed paired SD | True tie against −0.0004 | Illustrative +0.002 against zero |
|---|---:|---:|
| 0.01 | 14,881 | 596 |
| 0.02 | 59,523 | 2,381 |
| 0.05 | 372,018 | 14,881 |

These are per-comparison planning examples. They are neither observed data nor final sample sizes. The calculator ran on Colab without loading participant or evaluation records. The uploaded source and saved output were checked.

## Non-negotiable application checks

- Enforce mandatory travel constraints, hard exclusions, confirmed commitments, accessibility and conflict priority first. A soft dislike must always remain below neutral and liked alternatives within the same eligible tier. Preserve neutral slots. Only reorder equally liked peers before pagination. Do not make soft avoidance an absolute exclusion without a separate requirement.
- Use authenticated account-scoped preferences. Current chat overrides manual, then activated learning, then defaults. Require consent to reuse. Apply two qualifying distinct occurrences, one occurrence per facet per turn. Ignore views, retries, duplicates and stale generations. Preserve the existing contradiction rule. After both directions activate, abstain until resolution through explicit settings or reset. Do not silently add recency weighting.
- Verify opt-out, manual edit, removal, reset, replay, concurrent updates, cross-account isolation, restart, cross-device persistence and private-data minimisation. Record no raw histories in model telemetry. Account profiles evolve while model parameters stay fixed.
- Exhaustively check ordering invariants on supported profile states, malformed inputs and multi-facet conflicts. Pin and authenticate the artifact, validate all inputs and numeric outputs, and fall back on any failure. Test flag rollback, deterministic recovery, latency, security rules, release signing and two relevant regression passes. No provider or UI regressions. Preserve Overture Maps, OpenStreetMap and the other approved APIs. No commercial place API, displayed ratings or popularity features.
- Only after research gates pass, integrate behind a disabled flag in isolation. Verify real inference and locked replay traces with isolated authenticated accounts. Obtain authorised signing credentials. Sync verified changes to GitHub, verify the Render revision, and exercise the actual Samsung Galaxy A54 recommendation and itinerary workflows with isolated accounts before broad activation. Require explicit approval for any release beyond authorised scope. Preserve a server-side kill switch. Any missing evidence, account leakage, constraint breach or ranking reversal blocks activation.

## Method references

[BMJ discussion of prospective margins](https://www.bmj.com/content/385/bmj-2023-078000) and [EMA margin guidance](https://www.ema.europa.eu/en/documents/scientific-guideline/guideline-choice-non-inferiority-margin_en.pdf) inform the design principle of justifying tolerable loss in advance. They do not prescribe a tourism threshold. [NIST exact binomial intervals](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm) support the zero-event calculation.
