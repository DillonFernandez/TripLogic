"""Counts how many well-known sights the first six attraction suggestions contain.

Usage, from backend/: python ../research/known_sights.py [another backend folder to compare]
Both lists were written from general knowledge before the ranking change they first measured, so they are a
judgement and not a visitor survey. Travel times are estimated from distances, so no map service or weather is called."""

import asyncio
from datetime import date, timedelta
import os
from pathlib import Path
import re
import sqlite3
import sys

BACKEND = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("OPENAI_API_KEY", "unused")
os.environ.setdefault("OPENROUTESERVICE_API_KEY", "unused")

from fastapi import HTTPException  # noqa: E402

import app.recommendation_engine as engine  # noqa: E402
from app.conversation_models import TravelContext, TravelRequestGroup  # noqa: E402
from app.conversation_recommendation_runner import generate_conversation_recommendations  # noqa: E402
from app.coordinates import distance_metres  # noqa: E402
from app.supported_destinations import destinations  # noqa: E402

SIGHTS = {
    'Ella': ['nine arch', 'little adam', 'ella rock', 'rav?wana (ella|fall)', 'ravana (ella|fall|cave)'],
    'Galle': ['galle fort|dutch fort', 'galle lighthouse|light ?house', 'national maritime|maritime museum', 'dutch reformed|groote', 'rumassala|japanese peace|peace pagoda'],
    'Sigiriya': ['sigiri?ya$|sigiriya rock|lion.?s? rock|citadel', 'pidurangala', 'sigiriya museum'],
    'Nuwara Eliya': ['gregory', 'victoria park', 'hakgala', 'pedro', 'lovers? leap|pidurutalagala|piduruthalagala'],
    'Kandy': ['tooth|dalada mal', 'kandy lake|lake round', 'botanical', 'bahirawakanda|bahirawa', 'udawatt|udawatta', 'national museum|kandy museum'],
    'Colombo': ['gangaram', 'national museum', 'galle face', 'independence', 'viharamahadevi|vihara maha ?devi', 'lotus tower', 'red mosque|jami ul'],
    'Negombo': ['negombo beach|browns beach', 'lagoon', 'dutch fort', 'st\\.? ?mary', 'angurukaramulla|angurukara'],
    'Mirissa': ['mirissa beach', 'coconut tree hill', 'parrot rock', 'secret beach', 'snake (farm|temple)|weherahena'],
    'Unawatuna': ['unawatuna beach', 'jungle beach', 'peace pagoda|japanese peace', 'rumassala'],
    'Hikkaduwa': ['hikkaduwa beach|hikkaduwa coral|hikkaduwa national', 'narigama', 'tsunami', 'turtle', 'seenigama'],
    'Anuradhapura': ['ruwan', 'sri maha bodhi|jaya sri maha|bodhiya', 'jetavana', 'abhaya', 'thuparama', 'isurumuni'],
    'Dambulla': ['cave temple|golden temple|dambulla (raja|temple|royal)', 'rose quartz|namal uyana', 'popham|arboretum', 'ibbankatuwa'],
    'Polonnaruwa': ['gal ?vihar', 'parakrama', 'vatadage|watadage', 'rankoth|rankot', 'royal palace', 'lankatilaka', 'archaeolog.*museum|polonnaruwa museum'],
    'Trincomalee': ['koneswaram|konesh?waram|thirukkone', 'fort fred|fredrick', 'marble beach', 'hot (water )?(spring|well)|kanniy', 'naval|maritime|hoods'],
    'Weligama': ['weligama (beach|bay)', 'taprobane', 'kushta|kusta', 'coconut tree hill|mirissa beach'],
    'Arugam Bay': ['arugam bay beach|arugam ?bay$|main point', 'elephant rock', 'peanut', 'muhudu', 'whisky|whiskey'],
    'Tissamaharama': ['tissa ?wewa|tissamaharama lake|thissamaharama lake', 'dagoba|raja ?maha', 'yala', 'yatala', 'bundala'],
    'Jaffna': ['jaffna fort|dutch fort', 'library', 'nallur', 'museum', 'casuarina|kasurina'],
    'Haputale': ["lipton",'adisham', 'diyaluma', 'thangamale|tangamale|railway', 'dambatenn'],
    'Matara': ['star fort', 'paravi', 'matara (fort|beach)|polhena', 'weherahena', 'dondra|dondara|devinuwara'],
    'Batticaloa': ['batticaloa (dutch )?fort|dutch fort', 'kallady|kalladi', 'lagoon', 'lighthouse|light house', 'mamang'],
    'Kalutara': ['bodhi|kalutara (temple|vihara|chaitya|chaithya)|pagoda', 'richmond', 'calido|kalido'],
    'Kataragama': ['(ruhunu )?maha devale|kataragama (temple|devalaya|dewalaya)|murugan', 'kiri ?veh?era', 'sella|wadihit|wedihit|katharagama mountain', 'museum'],
    'Kalpitiya': ['dutch fort|kalpitiya fort', 'kalpitiya beach|kudawa beach|alankuda', 'lagoon', 'st\\.? ?anne|talawila|thalawila'],
    'Mannar': ['mannar fort|dutch fort', 'baobab', 'thiruketh?ee?swaram|tirukket', 'lagoon|vankalai', 'adam.?s bridge|rama'],
    'Ratnapura': ['saman', 'gem|ratnapura museum|national museum', 'pothgul', 'bopath', 'katugas'],
    'Peradeniya': ['(royal|peradeniya).*botanic|botanic.*(royal|peradeniya)', 'gadaladeniya', 'embekk', 'lankatilaka', 'university'],
    'Mihintale': ['mihintale(?!.*(mosque|jumma))|ambasthala|kantaka|kanthaka', 'kaludiya', 'maha s[ae]ya', 'aradhana', 'singha|naga pokuna'],
    'Kurunegala': ['ethagala|athugala|elephant rock|etha ?gala', 'kurunegala lake|kurunagala lake', 'ridi', 'arankele|yapahuwa|panduwasnuwara'],
    'Badulla': ['dunhinda', 'muthiyangana|muthiyanganaya', 'bogoda', 'narangala|namunukula', 'kataragama d|botanical'],
    'Matale': ['aluvih', 'spice', 'nalanda', 'muthumariamman|muthumari', 'knuckles|riverst'],
    'Bentota': ['bentota (beach)?$|bentota beach', 'brief garden', 'lunuganga', 'galapa', 'kosgoda|turtle', 'kande vih|kande vehera'],
    'Kelaniya': ['kelaniya (raja|temple$)|kelaniya raja', 'colombo.*museum|national museum', 'lotus tower', 'attanagalla|gangaram'],
    'Dehiwala-Mount Lavinia': ['zoo', 'mount lavinia beach|mt\\.? ?lavinia', 'bellanwila', 'attidiya', 'dehiwala beach'],
    'Koggala': ['martin wickramasing|folk museum', 'koggala (lake|lagoon)', 'kataluwa', 'koggala beach|long beach', 'turtle', 'stilt'],
    'Hambantota': ['bundala', 'ridiyagama|safari park', 'botanic', 'martello|hambantota (fort|lighthouse)|old lighthouse', 'museum'],
}

SECOND_LIST = {
    'Udawalawe': ['udawalawe national park|uda walawe national park', 'elephant transit', 'udawalawa? (lake|reservoir|dam)|udawalawe (lake|reservoir|dam)'],
    'Nilaveli': ['nilaveli beach', 'pigeon island', 'red rock'],
    'Passikudah': ['pasikudah? (beach|bay)|passikudah? (beach|bay)', 'kalkudah? beach'],
    'Tangalle': ['tangalle beach|medaketiya|goyambokka', 'rekawa', 'mulkirigala', 'hummanaya|blow ?hole', 'silent beach|paravi'],
    'Ahangama': ['ahangama beach|kabalana', 'stilt', 'koggala', 'kataluwa'],
    'Hatton': ['castlereigh', 'st\\.? ?clair', 'devon', 'adam.?s peak|sri pada', 'maussakele|maussakelle'],
    'Kitulgala': ['beli-?lena', 'kelani|white ?water|rafting', 'makandawa', 'bridge (on|over)|river kwai|sandun'],
    'Minneriya': ['minneriya national', 'minneriya (tank|lake|reservoir)|minneri(ya)? wewa', 'kaudulla'],
    'Habarana': ['hurulu', 'ritigala', 'minneriya national', 'habarana (lake|tank|wewa)', 'pidurangala|sigiri'],
    'Pinnawala': ['orphanage', 'pinnawala zoo|pinnawela zoo|open zoo', 'millennium elephant'],
    'Bandarawela': ['dowa', 'adisham', 'porawagala|poonagala', 'ella rock|nine arch', 'st\\.? ?anthony'],
    'Beruwala': ['kechimalai|ketchimalai', 'beruwala beach|moragalla', 'barberyn|lighthouse|light house', 'kande vih|kande veh', 'brief garden'],
    'Chilaw': ['munneswaram|munneshwaram', 'chilaw beach|silver beach', 'lagoon|moya', 'anawilundawa'],
    'Ambalangoda': ['mask', 'ambalangoda beach', 'karandeniya|galagoda|sailathala', 'madu (river|ganga)'],
    'Balapitiya': ['madu (river|ganga)', 'balapitiya beach', 'kothduwa|koth ?duwa', 'ahungalla beach|kosgoda'],
    'Kosgoda': ['kosgoda beach', 'turtle'],
    'Uppuveli': ['uppuveli beach', 'commonwealth|war cemetery', 'hot (water )?(spring|well)|kanniy', 'koneswaram|velgam|nilaveli beach'],
    'Delft': ['baobab', 'fort', 'horses|wild pon', 'queen.?s tower|quindah', 'growing rock|giant.?s foot|footprint'],
    'Nainativu': ['nagapooshani', 'nagadeepa|naga ?vihar'],
    'Point Pedro': ['point pedro beach|pointpedro north|northern ?most|sakkotai|sakkottai', 'light ?house', 'thondamannar|selva sannithi|vallipuram', 'manalkadu|manalkaadu'],
    'Talaimannar': ['light ?house', 'adam.?s bridge|rama.?s bridge', 'pier'],
    'Kankesanthurai': ['kankesanthurai beach|kks beach', 'keerimalai|naguleswaram', 'light ?house|light house', 'dambakola|jambukola', 'mavidd?apuram'],
    'Karainagar': ['casuarina|kasurina', 'hammenhiel|kayts', 'sivan|eelathu|easwaran'],
    'Mahiyanganaya': ['mahiyangana(ya)? (raja|temple|stupa|chaitya|vihar)|mahiyangana', 'sorabora', 'dambana|vedda|adivasi'],
    'Wellawaya': ['buduruwagala|බුදුරුවගල', 'diyaluma', 'ellewala', 'handapanagala'],
    'Ohiya': ['horton plains', 'world.?s end', 'baker', 'devil.?s st'],
    'Ambewela': ['ambewela (farm|railway)|new zealand', 'horton', 'hakgala', 'victoria park|gregory'],
    'Maskeliya': ['maussakell?e', 'mohini', 'castlereigh', 'adam.?s peak|sri pada', 'gartmore|moray'],
    'Nallathanniya': ['sri pada|adam.?s peak', 'peace pagoda|japanese'],
    'Ramboda': ['ramboda (upper |lower |middle )?falls', 'puna|garand[iu]|kudu oya', 'hanuman|anjaneya|sri baktha', 'kotmale|tunnel|ramboda pass'],
    'Gampola': ['ambuluwaa?wa', 'niyamgampaya', 'ambekke|embekk|lankatilaka|gadaladeniya'],
    'Talawakele': ['st\\.? ?clair', 'devon', 'upper kotmale|great western|tea cast'],
    'Kadugannawa': ['railway museum', 'dawson', 'rock tunnel|kadugannawa pass|bible rock|bathalegala', 'nelligala|pilimathalawa|gadaladeniya|lankatilaka'],
    'Deniyaya': ['sinharaja', 'kiruwana|kiruwanaganga', 'pallewela|sathmala|gongala'],
    'Belihuloya': ['pahanthudawa', 'samanala ?wewa|samanala lake', 'non ?pareil', 'bambarakanda', 'hirikatu'],
    'Kirinda': ['kirinda (raja|temple|vihar)|tissamaharama', 'bundala|yala', 'kirinda beach', 'great basses|lighthouse'],
    'Devinuwara (Dondra)': ['light ?house|dondra (head|point)', 'vishnu|devinuwara temple|devundara temple|tenavaram', 'galge|gal ge', 'dondra beach|devinuwara beach|devundara beach|noonn?awella'],
    'Kandalama': ['kandalama (lake|tank|reservoir|wewa)', 'kaludiya', 'dambulla|golden temple|cave temple', 'sigiri|pidurangala'],
    'Dikwella': ['hiriketiya', 'wewurukannala', 'dickw?ella beach|dikwella beach', 'hummanaya|blow ?hole', 'mulkirigala'],
    'Hiriketiya': ['hiriketiya', 'wewurukannala', 'dickw?ella beach|dikwella beach', 'hummanaya|blow ?hole', 'nilwella|kudawella'],
    'Nallur': ['nallur (kandaswamy|kovil|kandasamy)|kanthan|கந்தசுவாமி|kandaswamy|kandasamy', 'jaffna fort|dutch fort', 'manthiri|manthri|mantri', 'sangiliyan', 'museum|library'],
    'Panama': ['kumana|kumuna', 'panama beach|paanam bay', 'kudumbigala', 'okanda'],
    'Pottuvil': ['arugam bay', 'muhudu', 'pottuvil (lagoon|point)|sand hill|sand dune', 'elephant rock|peanut'],
    'Induruwa': ['induruwa beach', 'turtle', 'bentota beach|bentota$', 'kande vih'],
    'Aluthgama': ['bentota beach|bentota$', 'kande vih', 'brief garden|lunuganga', 'kechimalai|moragalla|beruwala'],
}


# Estimates travel times for a car from the distances.
async def estimated_matrix(*, locations, travel_mode):
    metres = [[1.35 * distance_metres(*a, *b) for b in locations] for a in locations]
    return dict(durationsSeconds=[[value / 38 * 3.6 for value in row] for row in metres], distancesMeters=metres)


# Leaves the weather out of the comparison.
async def no_forecast(**_):
    raise HTTPException(503, "Not used here")


# Returns the names of the first six suggestions for a general request.
def suggestions(place):
    day = date.today() + timedelta(days=2)
    context = TravelContext(
        request_groups=[TravelRequestGroup(id="one", kind="attraction", query="attractions", search_location=place.location)],
        starting_location=place.location, trip_start_date=day, trip_end_date=day, daily_start_time="09:00:00",
        daily_end_time="18:00:00", travel_modes=["driving"], travel_party_description="friends",
    ).model_copy(update={"is_confirmed": True})
    result = asyncio.run(generate_conversation_recommendations(context))[0]["result"]
    return [card["name"] for card in [*result["topRecommendations"], *result["moreRecommendations"]]][:6]


# Prints the averages for each list.
def main():
    engine.get_route_matrix, engine.get_weather_forecast = estimated_matrix, no_forecast
    places = {place.name: place for place in destinations()}
    recorded = [row for name in ("overture", "osm") for row in sqlite3.connect(
        BACKEND / f"data/places-20261222/{name}.sqlite").execute("SELECT name, lat, lon FROM places WHERE kind='attraction'")]
    scores = {}
    for name, patterns in (SIGHTS | SECOND_LIST).items():
        place, shown = places[name], suggestions(places[name])
        listed = [p for p in patterns if any(
            re.search(p, other, re.I) and distance_metres(y, x, place.latitude, place.longitude) <= 25_000
            for other, y, x in recorded)]
        hits = [any(re.search(p, card, re.I) for p in listed) for card in shown]
        scores[name] = (sum(hits) / 6, sum(any(re.search(p, card, re.I) for card in shown) for p in listed) / max(1, len(listed)),
                        next((1 / rank for rank, hit in enumerate(hits, 1) if hit), 0), float(any(hits)))
    for title, part in (("First list", SIGHTS), ("Second list", SECOND_LIST)):
        average = [sum(scores[name][i] for name in part) / len(part) for i in range(4)]
        print(f"{title}: {len(part)} destinations, precision {average[0]:.3f}, recall {average[1]:.3f}, "
              f"first sight (MRR) {average[2]:.3f}, with at least one {average[3]:.3f}")


if __name__ == "__main__":
    main()
