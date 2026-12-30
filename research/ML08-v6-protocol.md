# Trip Logic ML08 • V6 category ranking protocol

31 December 2026. Written and committed before any V6 holdout outcome was opened. V5 gave better probabilities but ordered the kinds of place a traveller had not mentioned exactly as popularity does. V6 changes the training so that this order can improve. Same library, same algorithm (multinomial logistic regression), same source. V1 to V5 stay unchanged as evidence.

## What was wrong in V5

- Four kinds of place only. The app also learns temples, and religious sites are the most reviewed kind in the source.
- No knowledge of what the visited town offers. A town without a beach cannot give a beach visit, so availability was mistaken for taste.
- A single positive review was ignored, although the app stores it.

## Source and separation

[INCULTUM WP3](https://doi.org/10.5281/zenodo.10934854), CC BY-SA 4.0, with the V4 cleaning rules. A venue has one kind when exactly one pattern fits: museums, beaches, parks and gardens, art galleries, or temples (churches, cathedrals, religious sites and temples).

- Development: the eight countries of V1 to V5, without the reviewers inspected in V4, category-forecast-1 and V5.
- Holdout: France and Spain. No earlier study used their reviews. Any reviewer who also appears in the eight countries is removed. Reviewers and countries are therefore both new.
- Transfer check: [Sri Lankan reviews](https://doi.org/10.5281/zenodo.10073091), CC BY 4.0. Earlier studies inspected them, so this is a check in the target country and not fresh evidence. V6 is neither fitted nor tuned on them.

No Trip Logic account data is used.

## Examples

A visit on a day with exactly one retained venue is a target. Only earlier days build the profile. The profile holds the number of ratings above three and below three for each kind, both capped at two, because the app stores no more. Two make a like or an avoidance, and both together make neither. A profile needs at least one like or avoidance. Available kinds are those with a venue in the town of the target.

Fitting uses visits rated above three. Each reviewer has a total weight of one. Scoring uses the first target of each reviewer that meets all of these: rated above three, at least one like, the kind visited is neither liked nor avoided, and at least two such kinds are available.

## Model

Chosen on a development fifth of the reviewers: capped counts, available kinds and pairs of available kinds, C of 1. It reached a mean reciprocal rank (MRR) of 0.8295, against 0.7910 for popularity and 0.8258 for the same regression without the profile. Other inputs were within 0.001 or lower. The final model is fitted once on all development examples.

## Comparisons

Rank the available kinds the profile does not mention. Report MRR and NDCG at 3 with 20,000 reviewer draws against:

- Popularity: the training share of each kind.
- Availability: the same regression without the profile. Beating it shows personalisation.
- Served: category-forecast-2, with popularity where it abstains and for temples.
- Supply: the kind with the most venues in the town first.
- Equal chance.

## Decision

V6 replaces category-forecast-2 for demonstration accounts when the whole 95% interval of the MRR and NDCG gain is above zero against every comparison on the holdout, and every kind used as a like has at least 100 development and 100 holdout reviewers.

V6 is switched on for ordinary travellers only when, in addition, the Sri Lankan check has at least 100 scored reviewers and its 95% intervals for the MRR gain are above zero against popularity and against supply. There, a kind is available when a listed venue lies in the same town or in a town within 25 km, the search radius of the app.

A failed rule is reported and not reworded. Nothing is tuned after the holdout is opened.
