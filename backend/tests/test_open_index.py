"""Contracts against installed national snapshots and disposable edge cases."""
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import patch

from fastapi import HTTPException

from app.config import get_settings
from app.open_places import _distance, _has_conflicting_locality, search_places, share_places, without_repeats
from app.place_address import display_address
from app.place_quality import same_place, spelling_key
from app.recommendation_engine import generate_recommendations
from app.recommendation_models import RecommendationRequest, PlaceFilter


class OpenIndexTests(IsolatedAsyncioTestCase):
    def test_only_respellings_of_one_place_share_a_key(self):
        for one, other in (("Negombo Beach","Negambo Beach"),("Ravana Falls","Rawana Falls"),("Café Noir","Cafe Noir"),
                           ("Bentota Beach, Sri Lanka","Bentota beach"),("Tea & Eco Lodge","Tea and Eco Lodge")):
            with self.subTest(one=one): self.assertEqual(spelling_key(one), spelling_key(other))
        for one, other in (("JJ Villa","JK Villa"),("Seven Virgins 5","Seven Virgins 6"),("Girls' Hostel I","Girls' Hostel III"),
                           ("Ajantha Rest","Samantha Rest"),("Mirissa Beach","Marawila Beach")):
            with self.subTest(one=one): self.assertNotEqual(spelling_key(one), spelling_key(other))
        for name in ("Murugan Kovil","Buddhist Temple","Beach Restaurant","ஸ்ரீ செல்வ விநாயகர் ஆலயம்"):
            with self.subTest(name=name): self.assertIsNone(spelling_key(name))

    def test_nearby_variants_merge_only_when_they_are_one_place(self):
        towns = frozenset({"ella", "colombo", "negombo"})
        for one, other, label, metres in (
                ("Silver Ray","Silver Ray Cafe","Restaurant",13), ("Modigliani Gallery","Mondigliani Gallery","Art Gallery",38),
                ("Dream Cafe","Dream Cafe Ella","Restaurant",21), ("Hotel Western","Western Hotel","Hotel",21),
                ("Seetha Amman Kovil","Seetha Amman Temple","Hindu Temple",33), ("Dickwella Beach","Dikwella Beach","Beach",1500),
                ("Fort Inn Restaurant","Fort Inn Guest House","Hotel",27), ("Moray Falls","Moray Waterfall","Waterfall",90)):
            with self.subTest(one=one): self.assertTrue(same_place((one,label),(other,label),metres,towns))
        for one, other, label, metres in (
                ("Aqua Pizza","Aqua Pazza","Restaurant",2), ("Gami Gedara","Gemi Gedara","Restaurant",17), ("Vernon's Beach","Vernon's Hotel","Hotel",200),
                ("Colombo Restaurant","Colombo Cafe","Restaurant",5), ("Seth Sa Block A","Seth Sa Block B","Hotel",5),
                ("Helawa North Beach","Helawa South Beach","Beach",1400), ("Kollupitiya Beach","Kalpitiya Beach","Beach",2300),
                ("Shady Nook Inn","Villa Shady Nook","Hotel",21), ("Silver Ray","Silver Ray Cafe","Restaurant",400)):
            with self.subTest(one=one): self.assertFalse(same_place((one,label),(other,label),metres,towns))
        pizzerias = [dict(id=name, name=name, latitude=6.9188, longitude=79.8553, categories=[dict(name="Restaurant")])
                     for name in ("Aqua Pizza","AQUA Pazza")]
        self.assertEqual(len(without_repeats(pizzerias, "restaurant")), 2)

    def test_copies_from_separate_searches_are_merged(self):
        def place(uid, name, label, lat, match):
            return dict(id=uid, name=name, latitude=lat, longitude=79.84, categories=[dict(name=label)], matchedCategories=[match])
        result = without_repeats([place("a","Dutch Fort","Fort",7.2100,"forts"), place("b","Dutch Fort","Historic and Protected Site",7.2105,"history"),
                                  place("c","Dutch Fort","Fort",7.2600,"forts"), place("d","Buddha Statue","Temple",7.2100,"temples"),
                                  place("e","Buddha Statue","Temple",7.2105,"temples")], "attraction")
        self.assertEqual([p["id"] for p in result], ["a","c","d","e"])
        self.assertEqual(result[0]["matchedCategories"], ["forts","history"])

    def test_one_place_with_and_without_its_town_or_a_confirmed_second_name_is_shown_once(self):
        def shown(kind, label, one, other, metres):
            places = [dict(id=str(i), name=name, latitude=7+i*metres/111195, longitude=81.0, categories=[dict(name=label)])
                      for i, name in enumerate((one, other))]
            return len(without_repeats(places, kind))
        for case in (("restaurant","Fast Food","KFC","KFC Batticaloa",66), ("attraction","Beach","Browns Beach Negombo","Browns Beach",477),
                     ("attraction","Park","Gregory Park","Gregory Park, Nuwara Eliya",451), ("restaurant","Restaurant","Buhari Hotel","Buhari Restaurant",8),
                     ("attraction","Museum","Dutch Museum","Dutch Colonial Museum",15)):
            with self.subTest(case=case): self.assertEqual(shown(*case), 1)
        for case in (("restaurant","Fast Food","KFC Colombo","KFC Kandy",100), ("restaurant","Fast Food","KFC","KFC Batticaloa",400),
                     ("attraction","Beach","Madiha Beach","Madiha Surf Beach",788), ("attraction","Waterfall","Ramboda Lower Falls","Ramboda Middle Falls",183),
                     ("attraction","Park","Children's Park","Children's Park",13000)):
            with self.subTest(case=case): self.assertEqual(shown(*case), 2)

    def test_lists_take_turns_and_never_share_a_place(self):
        beach = lambda name, lat: dict(id=name, name=name, latitude=lat, longitude=80.45, categories=[dict(name="Beach")])
        weligama, mirissa, polhena = beach("Weligama Beach", 5.97), beach("Mirissa Beach", 5.944), beach("Polhena Beach", 5.936)
        lists = share_places([[weligama, mirissa, polhena], [dict(mirissa, id="other"), weligama]], "attraction")
        self.assertEqual([[p["id"] for p in places] for places in lists], [["Weligama Beach","Polhena Beach"], ["other"]])

    def test_locality(self):
        for actual, conflict in [("Kandy", False), ("Kandy City", False), ("Matale", True),
                                 ("", False), ("මහනුවර", False)]:
            self.assertEqual(_has_conflicting_locality({"locality": actual}, expected_locality="Kandy"), conflict)

    async def test_validation_and_no_remote_fallback(self):
        args = dict(query="museum", latitude=7.29, longitude=80.63)
        for overlay in ({"radius": 0}, {"radius": 100001}, {"limit": 51}, {"query": "a"},
                        {"query": None}, {"longitude": float("nan")}, {"latitude": True},
                        {"sort": "UNSUPPORTED"}, {"category_ids": ["' OR TRUE"]}):
            with self.assertRaises(HTTPException) as error:
                await search_places(**{**args, **overlay})
            self.assertEqual(error.exception.status_code, 422)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing.sqlite"
            with patch("app.open_places.get_settings", return_value=SimpleNamespace(overture_index=path, osm_index=path)):
                with self.assertRaises(HTTPException) as error:
                    await search_places(**args)
                self.assertEqual(error.exception.status_code, 503)
                self.assertFalse(path.exists())

    async def test_primary_first_radius_locality_and_deduplication(self):
        with TemporaryDirectory() as folder:
            files = [Path(folder) / name for name in ("primary", "secondary")]
            for i, path in enumerate(files):
                db = sqlite3.connect(path)
                db.executescript("""
                    CREATE TABLE places(uid,name,kind,label,lon,lat,locality,address,hours,cuisine,access,sources);
                    CREATE VIRTUAL TABLE spatial USING rtree(id,minx,maxx,miny,maxy);
                    PRAGMA user_version=1;
                """)
                for n, (name, town, x) in enumerate([("Same", "Kandy", 80.6301-i*.0001),
                                                      ("Wrong", "Matale", 80.63), ("Far", "", 81.0),
                                                      ("Other"+str(i), "", 80.631)]):
                    db.execute("INSERT INTO places VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                               (str(i)+str(n), name, "hotel", "Hotel", x, 7.29, town, "", "", "", "", ""))
                    db.execute("INSERT INTO spatial VALUES(?,?,?,?,?)", (n+1, x, x, 7.29, 7.29))
                db.commit()
                db.close()
            with patch("app.open_places.get_settings", return_value=SimpleNamespace(overture_index=files[0], osm_index=files[1])):
                result = await search_places(category_ids=["hotel"], latitude=7.29, longitude=80.63,
                                             near="Kandy, Sri Lanka", radius=500, sort="DISTANCE")
                self.assertEqual([r["id"] for r in result], ["00","03","13"])
                self.assertIsNone(result[-1]["location"]["locality"])
                self.assertNotIn("hours", result[-1])
                self.assertEqual(await search_places(query="' OR 1=1",latitude=7.29,longitude=80.63), [])


@skipUnless(get_settings().overture_index.is_file() and get_settings().osm_index.is_file(),
            "National extracts required for offline acceptance")
class InstalledDataTests(IsolatedAsyncioTestCase):
    async def test_real_places_say_where_they_are(self):
        async def address(name, lat, lon):
            found = await search_places(latitude=lat, longitude=lon, radius=5000, limit=50, query=name)
            return next(place["location"]["displayAddress"] for place in found if place["name"] == name)

        # A record without a town takes it from the places around it.
        self.assertEqual(await address("Bodhimalu Temple", 7.29, 80.635), "Ehelepola Kumarihami Mawatha, Kandy, Sri Lanka")
        self.assertEqual(await address("Galle Fort Lighthouse", 6.0245, 80.2194), "Galle, Sri Lanka")

    def test_recorded_addresses_are_kept_and_completed(self):
        settings = get_settings()
        indexes = settings.overture_index, settings.osm_index
        for address, locality, lat, lon, expected in (
                ("619 Peradeniya Rd", "Kandy", 7.28, 80.62, "619 Peradeniya Rd, Kandy, Sri Lanka"),
                ("550, Pelene, Weligama, Sri Lanka.", "Pelena West", 5.97, 80.43, "550, Pelene, Weligama, Pelena West, Sri Lanka"),
                ("", "Katharagama UP", 6.42, 81.33, "Katharagama UP, Sri Lanka"),
                ("Kandy - Jaffna Road", "", 7.8567, 80.6517, "Kandy - Jaffna Road, Dambulla, Sri Lanka")):
            with self.subTest(address=address, locality=locality):
                self.assertEqual(display_address(address, locality, lat, lon, indexes), expected)
        # A remote place is given a distance, not a town it is not in.
        self.assertRegex(display_address("", "", 6.45, 81.45, indexes), r"^\d+ km from .+, Sri Lanka$")

    async def test_real_repeats_are_shown_once(self):
        # One copy of each repeat has a town position or is filed as a historic site.
        for query, lat, lon in (("August Beach House", 5.973, 80.4366), ("Weligama Beach", 5.97, 80.43)):
            with self.subTest(query=query):
                found = await search_places(latitude=lat, longitude=lon, radius=6000, limit=50, query=query)
                names = [place["name"] for place in found if place["name"].startswith(query)
                         and place["name"] != "Weligama Beach Home"]
                self.assertEqual(len(names), 1)
        neighbours = await search_places(latitude=6.9188, longitude=79.8553, radius=800, limit=50, query="Aqua")
        self.assertLessEqual({"Aqua Pizza", "AQUA Pazza"}, {place["name"] for place in neighbours})

    async def test_real_discovery_without_route_origin(self):
        for kind, category in (("attraction","museum"), ("restaurant","restaurant"), ("hotel","hotel")):
            request = RecommendationRequest.model_validate({
                "recommendationType": kind,
                "location": {"displayName":"Kandy","localityName":"Kandy","countryCode":"LK",
                             "latitude":7.2906,"longitude":80.6337,"source":"selected"},
                "categories":[{"name":kind}],
            })
            request.attach_provider_filters([PlaceFilter(categoryIds=(category,))])
            result = await generate_recommendations(request, requested_count=7)
            cards = result["topRecommendations"] + result["moreRecommendations"]
            self.assertGreaterEqual(len(cards), 3)
            self.assertLessEqual(len(cards), 7)
            self.assertEqual(len(set(c["id"] for c in cards)), len(cards))
            for card in cards:
                self.assertTrue(card["id"].startswith(("osm:", "ov:")))
                self.assertFalse(card["route"]["available"])
                self.assertIn("attribution", card)
                self.assertLessEqual(_distance(card["latitude"], card["longitude"], 7.2906, 80.6337), 25000)
