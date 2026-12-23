# Trip Logic • Option A physical acceptance

23 December 2026. This supplement preserves the original [study and forecast files](https://drive.google.com/drive/folders/1BXHT1UCXMKzjwPfjdr9KuXyyy3ZdRJVa), prior [Option A verification](https://drive.google.com/file/d/1AIKCZhE4DvKSysaAUc2__Y2TmO3JxucZ/view) and [model operation and rollback](https://github.com/DillonFernandez/TripLogic/blob/a7f3c7e01a845531187fcd4418d9600c4defa031/backend/app/ml/FYP.md). No experiment was rerun. Historical coverage failure, inconclusive ranking outcomes and academic approval conditions remain.

## Build and access

The A54 ran a local-verification release from the same Flutter sources as the primary installation. To preserve the owner's signed-in session, an external staging directory used application ID com.example.trip_logic.fypqa, the original MainActivity namespace and the explicit Firebase options in main.dart. The separate package omitted Google Services Gradle resource generation. The ordinary package and QA package do not share login state. No project source edits or provider changes were required. The QA package used the existing local-verification signing mode and must never be published.

- Device SM-A546E, QA APK SHA-256 0CDB453B58CEC64EFF935962F1A23BD134129F07879D3124B1DB4F60619AC33A
- API https://triplogic.onrender.com with health revision a7f3c7e01a845531187fcd4418d9600c4defa031
- Temporary Firebase demo account with versioned expiring authorisation and a separate ordinary control. Credentials remained outside documentation and the repository.
- Direct Android UI interactions via ADB. Independent reads from the disposable account's Firestore documents verify the resulting state. No direct insertion of learned events, recommendation lists, selections, predictions or itinerary outputs.

## Reproduction

On the isolated client, sign in using a temporary account provisioned as described in backend/app/ml/FYP.md. Request nine museums in Colombo. Confirm the summary. Accept the first museum twice and then a different museum. A passive list produced zero events. Counts were 1, 1 and 2 after the three actions. Both accepted places came from the displayed recommendations. Force-stop and relaunch. The active museum preference survived and the generic attraction workflow requested consent.

For a controlled comparison use the same verified Colombo coordinates (6.9106, 79.8612), 15 attractions and no extra preferences. Initial unconfirmed trip contexts were prepared only on the temporary account. Use the phone to request preference reuse, review the generated summary and explicitly confirm. Compare all ranks including later pages. This selected case checks functional dependence, not independent quality or transfer. Free-text discovery was also exercised separately. The app rejected unverified place descriptions before accepting Colombo.

## Release boundary

Keep separate gates for controlled demonstration access and public ML. For an approved deployment, verify the Colab model export and the pinned digest in backend/app/ml/fyp.py, run parity and isolated integration checks, deploy the reviewed backend revision and verify the complete /health revision. Verify anonymous requests fail, ordinary accounts retain deterministic ordering and the rollback switch works. Never promote gallery handling or change the training evidence to make acceptance pass. Do not distribute the local QA build. The production build requires the authorised upload key and android/key.properties, followed by certificate identity verification against the authorised signing record. No such credentials were available in this project.

## Observed Flutter and server results

The owner account remained isolated in the original package. The separate QA login and fresh control credentials authenticated against Render with empty preference profiles. The signed-in handset displayed the museum preference and a separate Windows sign-in to the same temporary demo account independently retrieved it through Render.

The app requested permission to reuse preferences. After the traveller confirmed the 15-attraction summary, the first three results were National Museum of Colombo, National Museum of Natural History and National Irrigation Museum. For an equivalent effective preference, a manual museum like preserved the deterministic preference while the learning switch was off. The UI showed the learned museum preference as paused. Both sessions produced 15 results. The 12-character prefixes below use SHA-256 of the ordered place IDs encoded with Python json.dumps defaults.

| Condition | Order digest | Rank 12 | Rank 13 | Rank 15 |
|---|---|---|---|---|
| Learned museum like, demonstration | df049d44ffee | Viharamahadevi Children's Park | Sathutu Uyana | Unawatuna - Sri Lanka |
| Manual museum like, learning disabled | 2b54ddb74fae | Unawatuna - Sri Lanka | Viharamahadevi Children's Park | Sathutu Uyana |

Only positions 12, 13 and 15 differed. Applying the pinned forecast to the fallback cards reproduced all 15 demonstration IDs. Flutter pagination reached rank 15 of the fallback list and displayed Sathutu Uyana. A venue name or source category is not independent proof of a place's precise location or suitability.

## Itinerary

The prepared unconfirmed trip used Colombo, 24 December 2026, a solo driving day from 08:00 to 18:00 and a Colombo Fort endpoint. The phone requested reuse, confirmed the generated summary, selected the first attraction and requested an itinerary. The displayed National Museum of Colombo visit ended in a plan finishing at Colombo Fort at 10:27:29. The saved duration was 8,849 seconds, consistent with 147 minutes 29 seconds on screen. The estimated route distance was 4.37 km. Hourly forecast coverage was incomplete and the UI explicitly disclosed it. The Google Maps action was visible. This check did not start external navigation. A separate authenticated Firestore REST read returned HTTP 200 with the itinerary field.

## Repeatability and isolation

Both local QA release assemblies yielded the same SHA-256. Android APK v2 signature verification passed. The installed base APK digest matched the rebuilt file. All 50 files under lib matched the project copy by hash. These are local signing checks only.

After learning was re-enabled, the 15-result replay returned the original order digest df049d44ffee. The final visible rank changed from Sathutu Uyana to Unawatuna - Sri Lanka. The preference comparison held the manual museum like fixed for the opt-out to opt-in pair. The original positive run used a learned like. No persisted order was replaced to manufacture the comparison.

With learning paused, an acceptance and a rejection left the learned counts unchanged. With learning enabled, two distinct park result pages were rejected using the phone. Counts progressed from one to two avoid occurrences. The phone showed both Museums Prefer and Parks and gardens Avoid after restart. Repeating the same attraction request yielded zero park-category cards in the first 15, compared with four at ranks 6, 10, 12 and 13 before avoidance. Avoidance remains a deterministic rule. These checks concern the application's indexed categories only.

A separate Windows sign-in read the phone's active preference, paused state and stored itinerary. An independently authenticated ordinary account had no demo claim and an empty profile. Its direct Firestore reads of the demo profile and itinerary each returned 403. Only test-owned data was inspected.

## Evidence index

- V1 methods and results in research/ML.md. V2 direction check in research/ML08-v2.md and research/preference-direction.svg. V3 and V4 evidence in research/ML08-v3.md, research/ML08-v4-protocol.md and research/ML08-v4.md.
- [Prospective protocol](https://drive.google.com/file/d/1YI-cwcH7DtY1fpKxNf1-dm88nkXV0uE7/view), [executed notebook](https://colab.research.google.com/drive/1ezCL31geeZGONw8D3SAJaJIvLoWqXu9J), [checkpoint and manifest](https://drive.google.com/drive/folders/1adO6_QO5vQvcG24tN8adNIaX1HVGzw0R), [model card](https://drive.google.com/file/d/1QMnl6zJiIhWRuHXEIQEiHQ4pOKLlDaSC/view), [architecture and deployment checks](https://drive.google.com/file/d/1AIKCZhE4DvKSysaAUc2__Y2TmO3JxucZ/view).
- The versioned demonstration is an application verification using a fixed research model. The gallery input failed the pre-specified coverage requirement. Release remains false. Academic clearance is unverified. No inference on private histories was used to retrain or tune a model.

## Completion evidence and limitations

A second independently requested itinerary showed the same distance, endpoint and finish time with the park avoidance active. Confirmed reset cleared the manual and learned fields without disabling learning. The phone was force-stopped and relaunched. The chat drawer retained both itineraries and the Windows account read returned empty manual and learned maps. Both owner itinerary reads returned HTTP 200. A new gallery request after reset showed three cards on its first page without adding a learning event.

The latest repeat passed 95 backend tests, 34 isolated Firebase integration and rules tests and 11 Flutter tests. The repeat of 1,000 local integrity checks and forecasts measured 0.0479 ms median and 0.154 ms p95, excluding network and provider latency. The previous two regression passes remain in the Option A report. The repeat release and phone checks cover the FYP QA build only. Production certificate verification remains open.

Three displayed name/category combinations warrant independent source review. The installed Overture extract has Ebsaw Electronics under Art Gallery, Chalmers Granaries Car Park under Park and Unawatuna - Sri Lanka under Beach in Colombo. The names alone cannot establish the correct labels. No source record was changed. The forecast experiment evaluates ordering under the recorded categories and cannot validate the real-world attributes of a place.

For the FYP, Q59.F01 and Q59.F02 record device, restart, authentication, regression, security and QA release verification. Q60.F01 and Q60.F02 record the evidence index, documentation and tracker reconciliation. This scope does not approve unrestricted deployment. Q58.F01 remains partial for independent live transfer and any necessary clearance. The failed research coverage criterion is preserved. Supervisor clearance remains unconfirmed.

After the verified reset, a fresh manual museum like was added on the QA account for presentation. Learned counts remained empty. The handset remained signed in with the saved comparisons. The demonstration claim is time-limited to 23 December 2026 at 13:40:54 UTC (19:10:54 Sri Lanka). After expiry, saved chats remain historical evidence. New requests require a fresh authorised session to use inference. No personal account was enrolled.
