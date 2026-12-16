# Trip Logic constraint evidence

Trip Logic plans travel within Sri Lanka. The conversation model can preserve a traveller's exact words. The backend decides what can be enforced using the following evidence.

| Traveller wording | Applicable evidence | Result |
| --- | --- | --- |
| “Attractions must be within 25 minutes one way from the starting point” | Directed OpenRouteService travel time from the verified trip origin using the confirmed mode | Required candidates must meet the cap. A missing estimate stays unknown. |
| “I prefer hotels within 3 km one way” | Directed route distance from the same origin and mode | A verified match can improve ranking. Estimates from straight-line distance do not qualify. |
| “Restaurants must have an accessible entrance” or “I prefer hotels with an accessible lift” | The matched, current R11 catalogue attribute for the requested facility | Required facilities need supporting evidence. Limited, stale, conflicting or unknown evidence cannot satisfy a requirement. |
| “I require certified allergy-safe food” | No authorized source verifies certification, ingredients and cross-contact safety | The original words are retained. The app asks for a measurable substitute or explicit removal. A flexible unsupported preference can stay on the summary as unverified. |

Route caps apply from the confirmed trip origin. A statement about each leg, a different base, a daily total or a round trip requires clarification. “Within” and “at most” include equality. “Under” and “less than” are strict. A cap can target attractions, restaurants, hotels or all applicable venues. Museum, temple, park, garden and café wording can narrow the requested group. The returned place category must support that narrower subject before the app marks its constraint as met. An explicitly targeted change or removal preserves other constraints.

The R11 catalogue evaluates general wheelchair access, accessible public entrances, step-free public entrances, accessible toilets, accessible lifts and step-free summit access separately. The route planner uses verified access to prefer better-supported visits earlier when feasible. A known barrier stops the proposed plan and requests a traveller decision. Other unresolved access is labelled individually. The wheelchair profile remains the route source when chosen. The plan preserves endpoints, selections, verified stays, opening windows, forecast constraints, rest and buffers.

Existing place types, cuisines, interests and other group preferences continue to use their existing evidence. A search-term match cannot establish venue facilities, dining safety, or availability. Backend validation of mandatory constraints happens before soft preferences, named-place priority or result counts can affect discovery. Planning checks required evidence again before offering an itinerary or a time-window overrun. The traveller must review a new summary when relevant facts change.

For Q39.F15 and the associated R21 requirements, the approved acceptance scope (15 December 2026) is the supported, evidence-verifiable vocabulary above. Retain unsupported requirements for clarification and keep unknown evidence unresolved for mandatory constraints. Sensory conditions, unlisted amenities and independently certified dietary guarantees need additional authorized evidence before they can be enforced. Unsupported commercial and crowd features remain outside the product scope.

## Separate IB20 observation

The A54 itinerary checked on 14 December 2026 showed a 14:00 planning estimate for Hilton Colombo check-in. The hotel's published check-in time was 15:00. This discrepancy is recorded separately from R21 acceptance.
