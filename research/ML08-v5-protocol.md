# Trip Logic ML08 • V5 category forecast protocol

31 December 2026. Written and committed before any V5 outcome was opened. The owner asked for the existing model to be retrained and measured before and after. The algorithm, library, dataset and seed stay the same. V1 to V4 and the first category forecast stay unchanged as evidence.

## What changes and why

The served forecast (category-forecast-1) was fitted on one input, the single category a reviewer had liked in their first two visits. The app therefore ignores the forecast for a traveller with two likes, for a gallery like and for every avoided category. V5 keeps multinomial logistic regression and changes the preprocessing, so that the input is the same signed profile the app holds.

## Source

[INCULTUM WP3](https://doi.org/10.5281/zenodo.10934854), Borowiecki, Pedersen, Mitchell and colleagues, 2024, EU grant 101004552, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Cleaning is the V4 code without changes: the same eight countries, direct categories, first visit to each venue and salted reviewer hash. The cleaned totals must match the V4 audit (1,341,263 reviews, 835,843 reviewers) and the category-forecast-1 scores must reproduce on their own cohort before V5 is fitted. No Trip Logic account data is used.

## Examples

For each reviewer, every later visit on a day with exactly one retained venue is a possible target. Only visits on earlier days form the profile. A category (museums, beaches, parks and gardens, galleries) becomes a like after two ratings above three, an avoidance after two ratings below three, and nothing when both apply. This is the rule in the app. A profile needs at least one like or avoidance. The target is the visited category when the rating is above three, and no positive outcome otherwise. Targets in other categories are left out.

## Separation

- Removed completely: the V4 evaluation reviewers (at least five venues, hash bucket 4 to 9) and the 6,500 reviewers that scored category-forecast-1. Both were inspected.
- Holdout: every remaining reviewer with a target from 1 January 2018. Only the first such target counts, so each reviewer appears once. Their earlier visits build the profile and are never used for fitting.
- Training: all other remaining reviewers, targets through 2017, each reviewer with a total weight of one.

## Selection, inside training only

Candidates: likes only, likes and avoidances, likes and avoidances with pairs of likes. Each with C of 0.01, 0.1, 1 and 10, lbfgs, 5000 iterations, seed 12663. Fit on targets before 2016 from four fifths of the reviewers (second hash block modulo 5 above 0) and score targets of 2016 and 2017 from the other fifth. The lowest weighted log loss wins. A simpler set wins when it is within 0.0005. The chosen setting is refitted on all training examples. The holdout is scored once.

## Comparisons

- Served policy: category-forecast-1 for one supported like, and the training popularity of the categories for every other profile, because the app has no forecast there.
- Popularity: the training distribution for everyone.
- Repeat interest: training rates for a repeated like, another category and no positive outcome.

Report log loss, multiclass Brier score and top-one accuracy with 20,000 paired bootstrap draws. Report the task the app performs separately: among the categories the profile does not mention, how high the category visited next is ranked (mean reciprocal rank and first-place rate), for positive targets in those categories only.

## Decision

V5 replaces category-forecast-1 only if all of these hold on the holdout:

1. Log loss is lower than the served policy, with the whole 95% interval above zero, and the Brier score is not higher.
2. For profiles with one supported like, the 95% interval excludes a log loss more than 0.005 worse than category-forecast-1.
3. Ranking of unmentioned categories is not lower than the served policy by more than 0.005 in mean reciprocal rank at the lower 95% bound.
4. At least 100 training and 100 holdout reviewers have each category as a like. A category that falls short is not served as an input.

A better forecast is not proof of a better trip. Activation for ordinary accounts stays a separate decision of the owner. A failed criterion is reported and category-forecast-1 stays.
