"""Hides wrongly labelled places and recognises duplicate records."""

import re
import unicodedata
from functools import lru_cache


_DISPUTED = {
    "ov:7e00165d-abb2-48f4-b0f3-34f465f02a27": "art gallery",
    "ov:76f092d3-e387-4b70-a450-7358c9cf4e8c": "beach",
    "ov:a76bbb8c-2182-4a77-bfce-6459860896d7": "forest",
    "ov:b3a7e442-7e56-4ebd-989f-8b5bc32a875a": "hotel",
    "ov:d7a21438-bb9d-4afd-90a0-8ed0a3aa04fa": "hotel",
    "ov:e288e26c-9070-4b7d-abe3-83533bce92c2": "hotel",
    "ov:3c05c5b5-fd1d-4415-9bad-22c5391cdeba": "hotel",
    "ov:7db3893b-a97a-4338-9f4f-ce4c5be023b4": "resort",
}
_DISPUTED |= {
    "ov:3cfbab02-2705-41fa-864a-210b2a6ebd3e": "mountain",
    "ov:148f6b8b-ddcc-4937-bcc5-bd7bc3036b24": "mountain",
    "ov:0a961241-05be-4824-9854-7ed916174a35": "park",
    "ov:dd543e8f-5134-4fdf-b79f-67189242fe5f": "lake",
    "ov:f79cdfed-5204-435a-b56a-64c785b0c039": "lake",
    "ov:fabd3cb5-1e66-40df-87d3-e91e785709d1": "historic and protected site",
    "ov:45fa21a2-9678-4a16-9834-5faadae11ffb": "park",
    "ov:34040abb-3da6-4b2e-947c-8b0c85dd5bf4": "hindu temple",
    "ov:6e9a5f9a-b7dc-4217-b4c5-cda315bff77b": "lake",
    "ov:de02e7bb-63da-4c96-bd0d-7a35710abb03": "lake",
    "ov:98f8107c-1614-4218-beea-ef9ebcf5b86a": "lake",
    "ov:bf4dc7c7-9ab3-4659-a0f0-8a49985b40f3": "buddhist temple",
}
_NOT_A_VISITOR_PLACE = {"home", "my home", "my hom", "our home", "the home", "sweet home", "home sweet home",
                        "home sweet hom", "bank", "office", "pre school", "hotel", "building", "update building",
                        "ground", "play ground", "main play ground", "main ground", "school ground"}
_PARKING = re.compile(
    r"\b(?:(?:car|bus|van|lorry|truck|taxi|vehicles?|(?:three|tri)[\s-]*wheel(?:er)?)[\s-]*park(?:ing)?|parking|"
    r"(?:high|express)way\s+(?:entrance|exit))\b", re.IGNORECASE)


_SHOP = re.compile(
    r"\b(?:cloth(?:es|ing)|garments?|textiles?|fashions?|tailors?|jewell?er(?:s|y)|electronics?|electricals?|hardware|"
    r"motors?|tyres?|constructions?|engineering|communications?|(?:mobile|phone) shop|pharmacy|barbers?|salons?|saloons?|"
    r"gym|tours?|travels?)\b", re.IGNORECASE)
_FOOD = re.compile(
    r"restaura|resturant|caf[eé]|coffee|\btea\b|cakes?\b|bak(?:e|es|ery|ing|ers?)\b|food|kitchen|canteen|hotel|\binn\b|\bbar\b|"
    r"grill|eat|deli\b|rice|pizza|burger|juice|resort|dining|bistro|lounge|pub\b|lobster|fish|curry|kade|snack|sweets?", re.IGNORECASE)
_NOT_A_SIGHT = re.compile(
    r"\b(?:apartments?|home\s?stay|guest\s?house|electronics|motors|fashion(?:\s+house)?|garments?|constructions?|"
    r"construction chemicals|gym|bank|plant nursery|tattoo studio|tatoo studio|book\s?store|mobiles?|accessories|"
    r"transmission tow(?:er)?|main office|training cent(?:re|er)|class(?:es)?|army camp(?: \(\w+\))?|garrison|"
    r"cricket play area|school (?:play\s?)?ground|(?:safari )?jeeps?(?: safaris?)?(?: booking| service)?)[.,!]*(?:\s*,.*)?$|"
    r"\bjeep safaris?\b|\bmpcs\b|\bsafari jeeps?\b|\bcondos?\b", re.IGNORECASE)


# Tells whether a shop or office is filed as a place to eat. Any word about food keeps the place.
def disputed_eatery(name, label):
    return (isinstance(name, str) and isinstance(label, str) and label not in _LODGING_LABELS
            and bool(_SHOP.search(name)) and not _FOOD.search(name))


# Recognises records that were reviewed against the December 2026 extract and found to be wrong.
# They count as wrong only under the label noted then, so a corrected label brings the place back.
# Car parks and officers' messes filed as hotels are recognised too.
def disputed_place(uid, name, label):
    return isinstance(label, str) and (
        _DISPUTED.get(uid) == label.strip().casefold()
        or label in _LODGING_LABELS and bool(re.search(
            r"\bcar\s*park\b|\b(?:officers?['’]?s?['’]?|navy|army|police)\s+mess\b", name, re.IGNORECASE)))


# Tells whether a sight is really a home, a business or a car park. Names such as "Home" count only
# as the whole name, so real places such as "Elephant Transit Home" stay.
def disputed_attraction(uid, name, label):
    if not isinstance(label, str):
        return False
    category = label.strip().casefold()
    return (isinstance(uid, str) and _DISPUTED.get(uid) == category
            or isinstance(name, str) and " ".join(name.split()).casefold() in _NOT_A_VISITOR_PLACE
            or isinstance(name, str) and bool(_NOT_A_SIGHT.search(name.strip()))
            or category == "park" and isinstance(name, str) and bool(_PARKING.search(name)))


_GENERIC = set("""a an and at the of in on my new old sri lanka lankan ancient big small main public local
    temple temples buddhist buddha hindu kovil stupa dagoba pagoda statue shrine church mosque masjid jumma
    viharaya vihara rajamaha raja maha purana aramaya devalaya beach park garden gardens playground children lake tank
    waterfall falls view point viewpoint building ruins monument museum mountain rock cave bridge
    hotel hotels guest guesthouse house villa villas resort rest inn hostel lodge homestay home stay bungalow holiday
    rooms room restaurant restaurants resturant cafe coffee shop canteen bakery bakers food foods kitchen bar grill
    family tea juice pizza rice seafood sea center centre place spot
    murugan pillaiyar pillayar vinayagar ganesh ganesha amman mariamman mariyamman kali kaliamman sivan shiva
    vishnu ayyanar bodhiya""".split())
_AGE = {"old", "dutch", "new"}
_FILLER = {"the", "of", "and", "a", "an", "in", "at", "on", "by", "to", "sri", "lanka", "srilanka"}
SAME_PLACE_METERS = 150
SAME_BEACH_METERS = 3500


# Returns the words that tell a place apart, or None when the name is only general words.
def distinct_words(name):
    """The words that tell a place apart, or None when the name is only general words."""
    words = frozenset(_latin_words(name) or ()) - {"the", "of", "and", "a", "in", "at", "sri", "lanka", "srilanka"}
    return words if len(words) > 1 and not words <= _GENERIC else None


# Turns a name into a key that ignores small spelling differences. Short words and numbers stay
# exact, so "JJ Villa" and "Cabin 5" keep their own keys.
def spelling_key(name):
    """Short words and numbers stay exact, so "JJ Villa" and "Cabin 5" keep their own
    keys.
    """
    words = _latin_words(name)
    if words is None or all(word in _GENERIC for word in words):
        return None
    words = re.sub(r"(?<=.) (?:sri lanka|srilanka)$", "", " ".join(words)).split()
    return "".join(_fold(word) if len(word) > 3 and word.isalpha() else word for word in words)


# Splits a name into plain Latin words. Returns None when only general words are left beside another
# script. The result is kept, because one search asks for the same names many times.
@lru_cache(maxsize=8192)
def _latin_words(name):
    text = "".join(c for c in unicodedata.normalize("NFKD", name.casefold().replace("&", " and "))
                   if not "\u0300" <= c <= "\u036f")
    text = re.sub(r"['\u2018\u2019`]", "", text)
    words = re.findall(r"[a-z0-9]+", text)
    if any(c.isalpha() and not c.isascii() for c in text) and all(word in _GENERIC for word in words):
        return None
    return tuple(words)


# Simplifies a word, so different spellings of Sinhala and Tamil names come out the same.
def _fold(word):
    word = re.sub(r"(?<=[bcdgkpst])h", "", word).replace("w", "v")
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouy]+", "a", word))


# Returns the words of a name without filler and without small spelling differences.
def folded_words(name):
    return frozenset(_fold(word) if len(word) > 3 else word for word in _latin_words(name) or () if word not in _FILLER)


# Returns how far apart two pins of one place may be. Beaches are long and need more.
def same_place_metres(label):
    return SAME_BEACH_METERS if label == "Beach" else SAME_PLACE_METERS


_LODGING = set("""hotel hotels guest guesthouse house villa villas resort resorts rest inn hostel lodge lodging homestay
    home stay bungalow bungalows holiday rooms room cabana cabanas restaurant spa beach and""".split())
_EATING = set("""restaurant restaurants restaurent resturant cafe coffee shop canteen bakery bakers bakes bake bar grill
    food foods kitchen family seafood beach hotel hotels and house""".split())
_WORSHIP = set("""temple viharaya vihara vehera vihare rajamaha raja maha purana buddhist hindu kovil devalaya dewalaya
    church mosque masjid jumma""".split())
_SMALL_WORDS = {"the", "a", "an", "of", "at", "in", "by"}
_FAITHS = ({"viharaya", "vihara", "vehera", "vihare", "buddhist", "devalaya", "dewalaya"},
           {"hindu", "kovil"}, {"church"}, {"mosque", "masjid", "jumma"})
_BUDDHIST_WORDS = {"viharaya", "vihara", "vehera", "vihare", "viharasthanaya", "buddhist", "buddhists", "buddha",
                   "bodhi", "bodhiya", "bodiya", "agrabodhi", "stupa", "dagoba", "dagaba", "pansala"}
_HINDU_WORDS = {"hindu", "kovil"}
_LODGING_LABELS = {"Hotel", "Lodging", "Guesthouse", "Resort", "Hostel", "Bed And Breakfast", "Chalet", "Motel",
                   "Beach Resort"}
_EATING_LABELS = {"Casual Eatery", "Café", "Fast Food", "Coffee Shop", "Food Court"}
_WORSHIP_LABELS = {"Buddhist Temple", "Hindu Temple", "Spiritual Center", "Temple", "Church", "Mosque", "Shrine",
                   "Monastery"}
_TEMPLE_WORDS = _WORSHIP - {"raja", "maha", "purana", "buddhist", "hindu", "jumma"}
_FALLS = {"falls", "fall", "waterfall", "waterfalls"}
_HILL_LABELS = {"Mountain", "Hill", "Hiking Trail"}
_BROAD_LABELS = {"Historic and Protected Site", "Tourist Attraction", "Scenic Lookout"}
_NUMERALS = {"i", "ii", "iii", "iv", "v", "vi", "one", "two", "three", "north", "south", "east", "west", "upper", "lower"}
_SIGHT_KINDS = {**dict.fromkeys(("lake", "wewa", "tank", "reservoir"), "lake"),
                **dict.fromkeys(("falls", "fall", "waterfall", "waterfalls"), "falls"),
                **dict.fromkeys(("viewpoint", "view", "viewing", "point", "lookout"), "view"),
                **dict.fromkeys(("park", "beach", "bridge", "rock", "cave", "museum", "fort"), None)}
_VAGUE = _GENERIC | _WORSHIP | {"lagoon", "lighthouse", "clock", "clocktower", "tower", "forest", "river", "safari",
                     "vihara", "chaitya", "dewalaya", "maha", "stupa", "sthupa", "sacred", "st", "saint"}


# Turns the name of a sight into a key that ignores word order, plurals and the town it stands in, so
# "Lake Gregory" and "Gregory Lake, Nuwara Eliya" match. Returns None when nothing of its own is left.
@lru_cache(maxsize=50_000)
def sight_key(name, towns):
    words = [word for word in _latin_words(name) or () if word not in _FILLER and word not in _AGE and word not in towns]
    kinds = frozenset(_SIGHT_KINDS.get(word) or word for word in words if word in _SIGHT_KINDS)
    own = frozenset(_fold(re.sub(r"(?<=[cs]h)es$|(?<=[a-z]{3}[^s])s$", "", word))
                    for word in words if word not in _SIGHT_KINDS and word not in _VAGUE)
    return (kinds, own) if max(map(len, own), default=0) > 3 else None


# Tells whether a sight has no name of its own, such as "Kovil", "View Point" or only the name of a town.
def vague_sight(name, towns):
    words = [word for word in _latin_words(name) or () if word not in _FILLER]
    spelled = _folded_towns(towns)
    return bool(words) and (all(word in _VAGUE for word in words) or all(_fold(word) in spelled for word in words))


@lru_cache(maxsize=2)
def _folded_towns(towns):
    return frozenset(_fold(town) for town in towns)


# Counts the words of a name that are towns or ordinary words for a sight.
def known_words(name, towns):
    return sum(word not in _FILLER and (word in towns or word in _VAGUE) for word in _latin_words(name) or ())


NEARBY_COPY_METERS, NEARBY_TYPO_METERS, NEARBY_VARIANT_METERS = 100, 75, 30
_ONE_SPELLING = {"guesthouse": "guest house", "homestay": "home stay", "hotels": "hotel", "villas": "villa",
                 "resorts": "resort", "rooms": "room", "bungalows": "bungalow", "cabanas": "cabana",
                 "restaurants": "restaurant", "restaurent": "restaurant", "resturant": "restaurant", "coffee": "cafe",
                 "foods": "food", "bakers": "bakery", "bakes": "bakery"}


# Reads pairs of names from a list with one group per line.
def _pairs(text):
    return frozenset(frozenset(part.strip() for part in line.split("|")) for line in text.strip().splitlines())


_CONFIRMED_SAME = _pairs("""
    fort inn restaurant | fort inn guest house
    mansion holiday resort | mansion house hotel
    ceylon tourist board holiday resort | ceylon tourist board rest house
    star beach guest house | star beach hotel
    insight hotel | insight resort
    wallama villa | wallama beach restaurant
    punsisi rest | punsisi resort
    chill cafe | the chill restaurant
    blue sand resort and hotel | blue sand beach resort
    new peacock resort | new peacock restaurant
    the drop inn | drop hostel
    thuruliya lodge | thuruliya hotel
    south ceylon restaurant | south ceylon bakery
    buhari hotel | buhari restaurant
    mjm hotel | mjm hotel and restaurant
    torrington park | torrington public park
    dutch museum | dutch colonial museum
    beira lake linear park | linear park
    beira lake linear park | linear park beira lake
    linear park | linear park beira lake
    maritime museum | the national maritime museum galle
    maritime museum | dutch warehouse national maritime museum
    the national maritime museum galle | dutch warehouse national maritime museum
    national museum galle | national museum fort
    jetavana museum | muzeum jetavana
    apple five | motel apple five
    katukalai pillaiyaar kovil | pillaiyar kovil
    katukalai pillaiyaar kovil | kandy pillayar temple
    pillaiyar kovil | kandy pillayar temple
    selva vinayakar temple kandi | katukalai pillaiyaar kovil
    selva vinayakar temple kandi | pillaiyar kovil
    selva vinayakar temple kandi | kandy pillayar temple
    royal palace park | wales park kandy
    royal palace park | wales park
    udawatta kele sanctuary | udawaththa kelle forest reserve
    kandy lake | bogambara lake
    kandy lake | nuwara wawa
    bogambara lake | nuwara wawa
    small adams peak | little adams peak
    little adams peak end point | little adams peak
    little adams peak end point | small adams peak
    little adams peak ella sri lanka | little adams peak
    little adams peak ella sri lanka | small adams peak
    little adams peak ella sri lanka | little adams peak end point
    sigiriya rock | citadel of sigiriya lions rock sri lanka
    sigiriya rock | lion rock
    citadel of sigiriya lions rock sri lanka | lion rock
    gregory lake nuwara eliya | lake gregory
    colombo lotus tower | lotus tower
    sorabora lake | sorabora wewa
    martin wickramasinghe folk museum | martin wickramasinghe folk museum complex
    nainativu nagapooshani amman temple | nainativu nagapooshani amman
    devils staircase | devils starcase
    ambuluwawa | ambuluwaawa
    jetavanaramaya | jethavana dagoba
""")
_CONFIRMED_NAMES = {name: frozenset().union(*(pair for pair in _CONFIRMED_SAME if name in pair)) - {name}
                    for pair in _CONFIRMED_SAME for name in pair}
_KEPT_APART = _pairs("""
    aqua pizza | aqua pazza
    sumadai hotel | samudai hotel
    hotel dalunga | hotel dulanga
    salika inn | shalika inn
    vishaka rest | visaka hotel
    sanara cafe | hotel senara
    gammane | gammanaya
    gami gedara | gemi gedara
    mulle cafe | mullai cafe
    kele kade | kale kade
    banana coffee | banana cafe
    monara | monaara resort
    pearl ocean restaurant | perl ocean seafood restaurant
    ambasevana resort | amba sewana
    galekanda raja maha viharaya | ganekande purana rajamaha viharaya
    somawathiya temple | somavathi temple
    samaviharaya | sama vehera
    sri vijayakama viharaya | sri vijayarama viharaya
    sri lanka ayrveda garden | ayurveda garden
""")


# Returns two names as one pair in which the order does not matter.
def _pair(one, other):
    return frozenset(" ".join(_latin_words(name) or ()) for name in (one, other))


# Tells whether two similar names are known to be different places, such as the neighbours Aqua
# Pizza and Aqua Pazza. Pairs that could not be confirmed as one place are kept apart too.
def kept_apart(one, other):
    return _pair(one, other) in _KEPT_APART


# Returns the name in plain Latin words.
def plain_name(name):
    return " ".join(_latin_words(name) or ())


# Returns other names of the same business, looked up on the web in December 2026.
def confirmed_names(name):
    return _CONFIRMED_NAMES.get(plain_name(name), frozenset())


# Returns how far apart two records of a confirmed pair may be. Parks get the most, because the
# Beira Lake park runs along the shore for over two kilometres.
def confirmed_metres(label):
    return 2500 if label == "Park" else 1300 if label in _HILL_LABELS | {"Scenic Lookout"} else 1000 if label == "Lake" else 250


# Separates a name from the town at its end. Returns None when nothing distinct is left.
def without_town(name, towns):
    words = re.sub(r"(?<=.) (?:sri lanka|srilanka)$", "", plain_name(name)).split()
    end = len(words)
    while end > 1 and words[end - 1] in towns:
        end -= 1
    own = words[:end]
    while len(own) > 1 and own[-1] in _SMALL_WORDS:
        own.pop()
    if own and own[0] == "the":
        own = own[1:]
    if not own or len(own) == 1 and own[0] in _GENERIC:
        return None
    return " ".join(own), " ".join(words[end:])


# Returns how far apart two records with the same name may be. Separate shrines can share a name
# such as Buddha Statue, so general names must be close. Hills get more, because a trail is pinned
# at its start and the hill at its top.
def repeated_name_metres(name, label):
    if spelling_key(name) is None:
        return 35
    return SAME_PLACE_METERS if _family(label)[0] == "eating" else 1000 if label in _HILL_LABELS else 500


# Treats a sight whose name ends in "beach" as a beach.
def true_label(name, label):
    return "Beach" if label in _BROAD_LABELS and (_latin_words(name) or [""])[-1] == "beach" else label


# Corrects a temple whose own name shows the other faith, such as Jetavanaramaya filed as a Hindu
# temple. Names ending in "aramaya" belong to Buddhist monasteries.
def temple_label(name, label):
    if label not in {"Buddhist Temple", "Hindu Temple"}:
        return label
    words = set(_latin_words(name) or ())
    buddhist = not _BUDDHIST_WORDS.isdisjoint(words) or any(word.endswith("aramaya") for word in words)
    if buddhist == (not _HINDU_WORDS.isdisjoint(words)):
        return label
    return "Buddhist Temple" if buddhist else "Hindu Temple"


# Returns the family of a place and the words that only describe it. "Silver Ray" and "Silver Ray
# Cafe" are the same cafe, for example.
def _family(label, words=()):
    if label in _BROAD_LABELS:
        if not _TEMPLE_WORDS.isdisjoint(words):
            return "worship", _WORSHIP
        if not _FALLS.isdisjoint(words):
            return "Waterfall", _FALLS
    if label == "Waterfall":
        return label, _FALLS
    if label in _LODGING_LABELS:
        return "lodging", _LODGING
    if label in _EATING_LABELS or label.endswith("Restaurant"):
        return "eating", _EATING
    if label in _WORSHIP_LABELS:
        return "worship", _WORSHIP
    return label, {"beach", "bay"} if label == "Beach" else set()


# Splits a name into the parts that are compared. A beach is named after its town, so the town
# stays in its name. Temples are often named after their village, as in Kirinda Viharaya, and then
# keep it too.
@lru_cache(maxsize=50_000)
def _name_parts(name, label, towns):
    words = re.sub(r"^(?:sri lanka|srilanka) (?=.)|(?<=.) (?:sri lanka|srilanka)$", "",
                   " ".join(_latin_words(name) or ())).split()
    family, types = _family(label, words)
    if family == "worship":
        words = [re.sub(r"^(?:sri|siri|shri|sree)(?=.{5})", "", word) for word in words
                 if word not in {"sri", "siri", "shri", "sree"}]
    words = " ".join(_ONE_SPELLING.get(word, word) for word in words if word not in _SMALL_WORDS).split()
    known = frozenset() if family == "Beach" else towns
    own = [word for word in words if word not in types and word not in known]
    if family == "worship" and not own:
        known = frozenset()
        own = [word for word in words if word not in types]
    exact = "".join(own)
    if len(exact) < 4 or all(word in _GENERIC or word.isdigit() for word in own):
        exact = ""
    return (family, exact, "".join(_fold(word) if len(word) > 3 else word for word in own),
            frozenset(word for word in own if word in _NUMERALS or any(c.isdigit() for c in word)
                      or len(word) == 1 and word == words[-1]),
            frozenset(words) & types, frozenset(words) & known - types,
            frozenset(i for i, faith in enumerate(_FAITHS) if faith.intersection(words)),
            tuple(sorted(words)) if len(words) > 1 and not all(word in _GENERIC for word in words) else None)


# Counts the changes between two words. Two swapped letters count as one.
def _edits(one, other):
    before, last, row = [], [], list(range(len(other) + 1))
    for i, a in enumerate(one, 1):
        before, last, row = last, row, [i]
        for j, b in enumerate(other, 1):
            cost = min(last[j] + 1, row[-1] + 1, last[j - 1] + (a != b))
            if i > 1 and j > 1 and a == other[j - 2] and b == one[i - 2]:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
    return row[-1]


# Tells whether two names differ only by a spelling mistake. Longer names may differ more.
def _misspelled(exact, exact2, folded, folded2):
    shortest = min(len(folded), len(folded2))
    allowed = 0 if shortest < 7 else 1 if shortest < 14 else 2
    return (min(len(exact), len(exact2)) >= 6 and folded[0] == folded2[0]
            and abs(len(exact) - len(exact2)) <= allowed + 1
            and _edits(folded, folded2) <= allowed and _edits(exact, exact2) <= allowed + 1)


# Tells whether two records describe the same place, judged by kind, name, town and distance. A
# different number, such as "Cabin 5", always means another place.
def same_place(one, other, metres, towns=frozenset()):
    family, exact, folded, numbers, types, town, faiths, words = _name_parts(*one, towns)
    family2, exact2, folded2, numbers2, types2, town2, faiths2, words2 = _name_parts(*other, towns)
    if kept_apart(one[0], other[0]):
        return False
    if family == family2 and words and words == words2 and family != "Beach":
        return metres <= NEARBY_COPY_METERS
    if family != family2 or not exact or not exact2 or numbers != numbers2 or faiths and faiths2 and not faiths & faiths2:
        return False
    if not (town <= town2 or town2 <= town):
        return False
    if exact != exact2 and not _misspelled(exact, exact2, folded, folded2):
        return False
    if family == "Beach":
        return metres <= SAME_BEACH_METERS
    if family in ("lodging", "eating") and not (types <= types2 or types2 <= types):
        return metres <= NEARBY_VARIANT_METERS and _pair(one[0], other[0]) in _CONFIRMED_SAME
    return metres <= (NEARBY_COPY_METERS if exact == exact2 else NEARBY_TYPO_METERS)
