# Sri Lanka venue accessibility evidence

This is a small curated catalogue. Trip Logic never calls OpenStreetMap, Overpass,
or a venue website during a recommendation request. Foursquare discovery and
normalization are unchanged. The backend matches existing results at request time
using an exact reviewed name or alias, locality, provider category, Sri Lankan
boundary, and distance from an independently sourced venue anchor. It keeps no
Foursquare identifiers in the catalogue.

- `sri_lanka_osm.json` contains selected OpenStreetMap data under the
  [Open Data Commons Open Database License](https://www.openstreetmap.org/copyright).
  © OpenStreetMap contributors. Each map claim links to the source object. The
  Hilton Colombo, Courtyard Colombo, Hilton Yala Resort and Sigiriya locations
  in the operator catalogue also use OSM
  anchors from [Hilton Colombo](https://www.openstreetmap.org/way/196803230),
  [Courtyard by Marriott Colombo](https://www.openstreetmap.org/node/13093013501),
  [Hilton Yala Resort](https://www.openstreetmap.org/way/1204824483)
  and [Sigiriya](https://www.openstreetmap.org/node/4366143463).
- `sri_lanka_operators.json` contains manually recorded, paraphrased facts
  from the named first-party pages. The Xplorers anchor comes from the operator
  website's public structured location metadata. Preserve the operator URL
  and scope of each report. The catalogue contains no copied photos or pages.

A public map edit or retrieval date is not an accessibility survey date. The
catalogue only ranks on observations within 365 days or current statements on
official venue pages manually reviewed within 365 days. These dates describe the
source check. They do not warrant on-site conditions. A documented facility only
answers its corresponding attribute. Conflicting reports, unverified identities,
stale reports and absent attributes remain unknown. The wider Sigiriya matching
radius covers the named complex's entrance and summit anchors. Its records apply
only to the CCF's published summit route.

Review the source and first-party venue identity before adding a record or advancing
its date. Keep individual facility claims separate, preserve provenance and review
ODbL attribution and redistribution obligations for any expanded OSM data.
