# Sri Lanka place indexes

The two databases are distributed separately. Each file is read locally with SQLite R*Tree. Search suppresses secondary records with the same normalised name and kind within 35 metres of an earlier result. The indexes do not contain user profiles or customer ratings.

## Overture

[Overture Maps Foundation Places](https://docs.overturemaps.org/guides/places/), release 2026-12-16.0. See [source attribution](https://docs.overturemaps.org/attribution/). The selected records list Overture, Overture-signals, Meta, Microsoft, OpenTravel, PinMeTo, Uberall, DAC and AllThePlaces. Source combinations are retained in the sources column. Only records whose sources all declared [CDLA-Permissive-2.0](CDLA-Permissive-2.0.txt) or [CC0-1.0](https://creativecommons.org/publicdomain/zero/1.0/) were accepted. CC0 material remains available under CC0.

The filtered overture.sqlite contains 136,044 points. SHA-256 `eeecd8e234137ea023a098367c65ebcdbbad3660512e509187be0e269bc6c670`.

## OpenStreetMap

© OpenStreetMap contributors. [Copyright and attribution](https://www.openstreetmap.org/copyright). The derived database osm.sqlite is offered here under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). [Geofabrik Sri Lanka](https://download.geofabrik.de/asia/sri-lanka/) extract retrieved 22 December 2026, MD5 `214b7e119b06bf2e869108dfc9e74546`. The transformation keeps named nodes and representative points for eligible areas, filters to the country boundary, normalises categories, removes duplicates and spatially indexes the result.

The filtered osm.sqlite contains 44,786 points. SHA-256 `c90f7e4cf58d3b2249427a75069322fd2f099c1ed55bce6571b7f5286c33ce59`.

## Mentions

mentions.json counts, for 330 sights, how many different names within 2.5 km contain the name of the sight, such as shops around Galle Fort. Attraction searches use it as a sign that a sight is well known. It is not a visitor count or a rating. It is derived from both indexes and offered under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/), © OpenStreetMap contributors, Overture Maps Foundation. Without the file all sights count the same. After changing an index, rebuild it from backend/:

```
python -m tools.build_place_mentions data/places-20261222
```

## Sights

The sights lists in app/data/destinations.json name what a destination is known for. Most names come from the 76 places in the [Tourist Reviews of Sri Lankan Destinations Dataset](https://doi.org/10.5281/zenodo.10073091), Taniya Sewwandi, 2023, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), matched to the spelling in the two indexes. For Polonnaruwa, which the dataset lists as one place, three of its monuments are named. No reviews, ratings or counts are included.

## Reproduction and operation

Use a separate build environment with Python, requests, PyArrow 27.0.0, osmium 4.4.0 and Shapely 2.2.0. From the repository root, save the matching OSM extract as input/lk.pbf and the [S3 listing](https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/?list-type=2&prefix=release/2026-12-16.0/theme=places/type=place/) as input/list.xml in a fresh input directory. Run these commands without Python optimisation so integrity assertions run.

```
python backend/tools/overture_extract.py input
python backend/tools/build_places.py input output
python backend/tools/coverage.py input output
```

Both sources contain attractions, restaurants and lodging in each of 25 districts. Coverage does not imply complete listings or verified accessibility. Unavailable metadata stays unknown. The service opens both files read-only. Missing indexes cause a 503. Use OVERTURE_INDEX and OSM_INDEX relative to backend to select another verified pair and restart all workers together. Revert both paths together for rollback. Keep notices and the downloadable databases available with any distribution.
