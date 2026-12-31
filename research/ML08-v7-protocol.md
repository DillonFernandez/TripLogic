# Trip Logic ML08 • V7 Sri Lankan survey protocol

31 December 2026. Written and committed before any answer was collected. V6 failed its check on Sri Lankan reviews. That result stands. V7 is a new study with new data, not another reading of the old one.

Revised later, still without looking at any answer. The first form (commit 90ed2b0) was replaced by a more engaging one. Places that could not be confirmed online were replaced or left out, two towns changed, and the kinds now take turns in the order of the options. Any answers to the first form are not used and were not opened. The model, comparisons and decision rule are unchanged. The count of people per liked kind now covers both halves of the towns, not only the first scored one.

## Why a survey

Reviews hold no record of places that were offered and refused. The survey does. The form is a 12-day road trip. Each person sees places the app finds in 12 Sri Lankan towns, names the one they would visit first and ticks those they would not want to visit.

[create_form.gs](survey/create_form.gs) creates the form and holds the towns, places, order and app scores. It asks for no name, email or other personal detail. Participants confirm that they are 18 or over and agree to take part. Raw answers stay out of Git. The stories between the towns name no kind of place.

Only real people may answer, once each. Invented or generated answers are not data and must not be entered.

## Change to the earlier gate

The [transfer gate](Q58-transfer-gate.md) asked for 1000 reviewers, 100 per input and 100 mixed avoidance cases. The project owner reported on 31 December 2026 that the supervisor accepts 50 participants and sees no need for ethics approval. V7 therefore needs at least 50 complete answers and 10 people per liked kind. This is a pilot and supports a smaller claim than the earlier gate would have.

Collection ends on 3 January 2027 at the end of the day in Sri Lanka. The owner chose this date on 31 December 2026, before any answer was scored. All complete answers are used, also when there are more than 50. Scoring runs once, and the script refuses fewer than 50.

## Model

The same algorithm as before, logistic regression in scikit-learn with its default strength, trained on the difference between the chosen place and each other place on offer. Inputs are the kind of place and how often the person chose and refused that kind, each counted up to five. The app stores two today and would store five if V7 is switched on. Avoided kinds stay last.

The towns are split into two fixed halves. The profile for a town comes only from the other half. A task counts when the profile holds a like (two choices and fewer than two refusals) and the person chose a place they did not also refuse. Ten groups of people are used in turn, and each town is left out as well, so every score is for a person and a town the model has not seen.

## Comparisons

Mean reciprocal rank (MRR) of the chosen place, averaged per person, with 20,000 paired draws of people. NDCG at 3 is reported as well.

- App: the current rule. Liked kinds first, avoided kinds last, then the score of the app.
- Popularity: the share of times each kind was chosen when shown.
- Supply: the kind with the most venues within 25 km first.
- Also reported: V6, and a simple count of choices minus refusals. If the count does as well as V7, the report says so.

## Decision

V7 is switched on for ordinary travellers only when the whole 95% interval of the MRR gain is above zero against the app, popularity and supply. Only kinds liked by at least 10 people may activate it. Otherwise it stays off, and the result is reported as it is. Nothing is tuned after the answers are opened.

## Dry run

Simulated answers were used only to find errors, choose the inputs and judge the size of the study. They are not evidence. In 20 simulated surveys per setting with the new form, V7 passed this often:

| Personal taste in the simulation | 50 people | 100 people | 200 people | 500 people |
|---|---:|---:|---:|---:|
| None | 10% | 15% | 20% | 25% |
| Mild | 5% | 25% | 50% | 85% |
| Clear | 50% | 50% | 85% | 95% |
| Strong | 50% | 80% | 95% | 95% |

The owner aims for 500 people. The minimum stays 50.

Without personal taste V7 can still pass, because it learns which kinds are popular and then compares with the app and with a popularity order that ignores refusals. A pass alone therefore does not prove personalisation. The comparison with popularity and with the simple count shows how much of a gain is personal. In the simulations the simple count did as well as V7 whenever people had personal taste.

## Limits

Stated choices in a form are not trips. People reached through the owner are not a random sample of travellers. Google Forms cannot prove that each person answered once. Art galleries appear in only three towns, so they may not reach 10 people. Well-known places can be chosen for their fame rather than their kind.
