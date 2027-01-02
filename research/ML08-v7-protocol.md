# Trip Logic ML08 • V7 protocol: learning from shared choices

2 January 2027. Written and committed before the app could collect any shared choice. V1 to V6 stay unchanged as evidence. V7 asks two questions with choices made inside the app in Sri Lanka:

1. Transfer: does the frozen V6 model ([category-ranking-1](ML08-v6.md)), trained on European reviews, order the kinds of attraction better than simple rules for people using Trip Logic?
2. New model: does the same kind of model, trained on shared choices, do so?

## What is collected

Only from a traveller who answered "Yes, share" or turned on "Share my choices". The switch is off by default and can be turned off at any time, which deletes the shared choices. For every list of attractions in which the traveller picked or refused something, the backend saves:

- the kind of each card shown, in the order shown: museums, beaches, parks, galleries, temples or other
- the positions that were picked and refused
- the day, a running number, a random code for the traveller and one for the trip
- the order in use (standard, or the name of a model)
- the answer to "Do these places suit you?", if given

No name, email, message, place, town, location or account ID is saved with it. The account keeps the random code so that the choices can be deleted. Restaurants and hotels are not collected, because the model does not order them.

The private learned preferences of accounts are not used, whether or not the traveller shares choices. Demonstration accounts are never collected. The developer, testers and anyone following instructions keep the switch off, because their choices are not travellers' choices. Invented, scripted or altered choices are never added.

The ranking model stays off for everyone except demonstration accounts while choices are collected. A list shown in the order of a model is left out of training and testing.

## Examples

Trips with the answer "No" are left out. For each remaining list, the profile counts the cards of each kind picked and refused in earlier trips. Each trip counts a kind by its highest number in one list, so a repeated search does not count twice. Counts are capped at two, as in the app. Two picks make a like, two refusals an avoidance, and both together neither. A profile needs at least one like or avoidance.

Each picked card of a known kind is a target. The inputs are those of V6: picks and refusals for each kind, the kinds shown and their pairs.

## Training and testing

People are split by their random code. About one in five is a test person and never enters training. Training uses multinomial logistic regression with C of 1, as in V6, and every person has a total weight of one. Nothing is tuned.

A test person is scored once, on the first list with at least one like, at least two kinds that the profile neither likes nor avoids, and a pick among those kinds. The score ranks these kinds and averages the reciprocal rank (MRR) and NDCG at 3 over the kinds picked.

## Comparisons

- Standard order: the kind that appears first in the list as it was shown. This is what the app does today.
- Count: the kind with the most cards in the list.
- Popularity: the training share of each kind.
- Availability: the same regression without the profile.
- Equal chance.

## Decision

Nothing is scored before there are at least 100 scored test people, and 20 training people with a target of each kind. Until then the script shows counts only.

A model passes when the whole interval of its MRR gain and of its NDCG gain is above zero against every comparison. Two models are tested, so each interval covers 97.5%, from 20,000 draws of people. A kind counts as supported when at least 100 training people and 100 scored test people like it. At least one kind must be supported, and only people whose likes are all supported get the model.

If the new model passes, it may be switched on for ordinary travellers. If only V6 passes, V6 may. Otherwise the standard order stays. A failed rule is reported and not reworded.

People who have been scored are used up. A later attempt moves them to training and tests on new people only.

## What this does not settle

Q58.F01 also asks for provider clearance and is judged against the [transfer gate](Q58-transfer-gate.md), which stays as it is. Its larger minimums still apply to any claim that historical ratings transfer.

## Known limits

- People who share choices may differ from those who do not.
- People tend to pick what is shown first. This favours the standard order in the comparison and can colour the training data.
- A pick is an intention. The app does not know whether the place was visited.
- A message that is edited later does not correct a choice that was already saved, unless the traveller chooses again from the same list.
- The app cannot prove that an account belongs to a genuine traveller.

## Place data

The cards come from Overture Maps (CDLA-Permissive-2.0 and CC0-1.0) and OpenStreetMap (ODbL 1.0). Only the five general kinds are saved, without names, identifiers or coordinates, so the shared choices hold no extract of either database. This is the project's own reading of the licences and not legal advice or provider clearance.

## Running it

```powershell
backend\.venv\Scripts\python.exe backend\tools\export_choices.py <folder outside the project>
python research\train_choices.py <folder>\choices.json
python research\train_choices.py <folder>\choices.json --score <output folder>
```

The first command needs the service account, the others numpy and scikit-learn. Without `--score` only counts are shown. Always start from a new export, so that withdrawn choices are gone, and delete the export afterwards.
