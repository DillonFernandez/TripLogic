"""Withhold disputed attraction labels without rewriting the source or old chats."""
import re
import unicodedata
from functools import lru_cache


# Reviewed against the December 2026 extract. A corrected label clears the hold.
_DISPUTED = {
    "ov:7e00165d-abb2-48f4-b0f3-34f465f02a27": "art gallery",  # Ebsaw Electronics
    "ov:76f092d3-e387-4b70-a450-7358c9cf4e8c": "beach",  # inland Colombo pin
}
# Whole names only, so real places such as "Elephant Transit Home" stay.
_NOT_A_VISITOR_PLACE = {"home", "my home", "my hom", "our home", "the home", "sweet home", "home sweet home",
                        "home sweet hom", "bank", "office", "pre school"}
_PARKING = re.compile(r"\bcar[\s-]*park(?:ing)?\b", re.IGNORECASE)


def disputed_attraction(uid, name, label):
    if not isinstance(label, str):
        return False
    category = label.strip().casefold()
    return (isinstance(uid, str) and _DISPUTED.get(uid) == category
            or isinstance(name, str) and " ".join(name.split()).casefold() in _NOT_A_VISITOR_PLACE
            or category == "park" and isinstance(name, str) and bool(_PARKING.search(name)))


# Names made only of these words are shared by separate places near each other.
_GENERIC = set("""a an and at the of in on my new old sri lanka lankan ancient big small main public local
    temple temples buddhist buddha hindu kovil stupa dagoba pagoda statue shrine church mosque masjid jumma
    viharaya vihara rajamaha raja maha purana aramaya devalaya beach park garden gardens playground children lake tank
    waterfall falls view point viewpoint building ruins monument museum mountain rock cave bridge
    hotel hotels guest guesthouse house villa villas resort rest inn hostel lodge homestay home stay bungalow holiday
    rooms room restaurant restaurants resturant cafe coffee shop canteen bakery bakers food foods kitchen bar grill
    family tea juice pizza rice seafood sea center centre place spot
    murugan pillaiyar pillayar vinayagar ganesh ganesha amman mariamman mariyamman kali kaliamman sivan shiva
    vishnu ayyanar bodhiya""".split())
SAME_PLACE_METERS = 150
SAME_BEACH_METERS = 3500


def spelling_key(name):
    """Fold the ways one Sri Lankan name is respelled, such as Negombo and Negambo.

    Short words and numbers stay exact, so "JJ Villa" and "Cabin 5" keep their own keys.
    Returns None where a name is too generic, or not in Latin letters, to compare.
    """
    words = _latin_words(name)
    if words is None or all(word in _GENERIC for word in words):
        return None
    # "Bentota Beach, Sri Lanka" is Bentota Beach.
    words = re.sub(r"(?<=.) (?:sri lanka|srilanka)$", "", " ".join(words)).split()
    return "".join(_fold(word) if len(word) > 3 and word.isalpha() else word for word in words)


def _latin_words(name):
    """Lower-case words, or None where the name depends on another script."""
    text = "".join(c for c in unicodedata.normalize("NFKD", name.casefold().replace("&", " and "))
                   if not "\u0300" <= c <= "\u036f")
    text = re.sub(r"['\u2018\u2019`]", "", text)
    words = re.findall(r"[a-z0-9]+", text)
    if any(c.isalpha() and not c.isascii() for c in text) and all(word in _GENERIC for word in words):
        return None  # "දියලගොඩ Beach" says nothing in Latin letters alone.
    return words


def _fold(word):
    word = re.sub(r"(?<=[bcdgkpst])h", "", word).replace("w", "v")
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouy]+", "a", word))


def same_place_metres(label):
    return SAME_BEACH_METERS if label == "Beach" else SAME_PLACE_METERS


# Words that say what a place is. "Silver Ray" and "Silver Ray Cafe" are one cafe.
_LODGING = set("""hotel hotels guest guesthouse house villa villas resort resorts rest inn hostel lodge lodging homestay
    home stay bungalow bungalows holiday rooms room cabana cabanas restaurant spa beach and""".split())
_EATING = set("""restaurant restaurants restaurent resturant cafe coffee shop canteen bakery bakers bakes bake bar grill
    food foods kitchen family seafood beach hotel hotels and house""".split())
_WORSHIP = set("""temple viharaya vihara vehera vihare rajamaha raja maha purana buddhist hindu kovil devalaya dewalaya
    church mosque masjid jumma""".split())
_SMALL_WORDS = {"the", "a", "an", "of", "at", "in", "by"}
_FAITHS = ({"viharaya", "vihara", "vehera", "vihare", "buddhist", "devalaya", "dewalaya"},
           {"hindu", "kovil"}, {"church"}, {"mosque", "masjid", "jumma"})
_LODGING_LABELS = {"Hotel", "Lodging", "Guesthouse", "Resort", "Hostel", "Bed And Breakfast", "Chalet", "Motel",
                   "Beach Resort"}
_EATING_LABELS = {"Casual Eatery", "Café", "Fast Food", "Coffee Shop", "Food Court"}
_WORSHIP_LABELS = {"Buddhist Temple", "Hindu Temple", "Spiritual Center", "Temple", "Church", "Mosque", "Shrine",
                   "Monastery"}
_TEMPLE_WORDS = _WORSHIP - {"raja", "maha", "purana", "buddhist", "hindu", "jumma"}
_FALLS = {"falls", "fall", "waterfall", "waterfalls"}
_BROAD_LABELS = {"Historic and Protected Site", "Tourist Attraction", "Scenic Lookout"}
_NUMERALS = {"i", "ii", "iii", "iv", "v", "vi", "one", "two", "three", "north", "south", "east", "west", "upper", "lower"}
NEARBY_COPY_METERS, NEARBY_TYPO_METERS, NEARBY_VARIANT_METERS = 100, 75, 30
_ONE_SPELLING = {"guesthouse": "guest house", "homestay": "home stay", "hotels": "hotel", "villas": "villa",
                 "resorts": "resort", "rooms": "room", "bungalows": "bungalow", "cabanas": "cabana",
                 "restaurants": "restaurant", "restaurent": "restaurant", "resturant": "restaurant", "coffee": "cafe",
                 "foods": "food", "bakers": "bakery", "bakes": "bakery"}


def _pairs(text):
    return frozenset(frozenset(part.strip() for part in line.split("|")) for line in text.strip().splitlines())


# Looked up on the web in December 2026. One business that trades under two descriptions.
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
""")
_CONFIRMED_NAMES = {name: frozenset().union(*(pair for pair in _CONFIRMED_SAME if name in pair)) - {name}
                    for pair in _CONFIRMED_SAME for name in pair}
# Aqua Pizza and Aqua Pazza are neighbours. The web did not show that the others are one place.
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


def _pair(one, other):
    return frozenset(" ".join(_latin_words(name) or ()) for name in (one, other))


def kept_apart(one, other):
    return _pair(one, other) in _KEPT_APART


def plain_name(name):
    return " ".join(_latin_words(name) or ())


def confirmed_names(name):
    """Other names that were checked to be this same place."""
    return _CONFIRMED_NAMES.get(plain_name(name), frozenset())


def confirmed_metres(label):
    # The Beira Lake park runs along the shore for over two kilometres.
    return 2500 if label == "Park" else 250


def without_town(name, towns):
    """Split "KFC Batticaloa" into KFC and the town that the name ends with."""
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


def repeated_name_metres(name, label):
    """How far apart two pins of one name may be. Branches of a chain can be streets apart."""
    if spelling_key(name) is None:
        return 35  # Separate shrines can share a name such as Buddha Statue.
    return SAME_PLACE_METERS if _family(label)[0] == "eating" else 500


def true_label(name, label):
    """Some records file a beach as a historic site or attraction."""
    return "Beach" if label in _BROAD_LABELS and (_latin_words(name) or [""])[-1] == "beach" else label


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


@lru_cache(maxsize=50_000)
def _name_parts(name, label, towns):
    """The distinctive part of a name, with the type and town words that surround it."""
    words = re.sub(r"^(?:sri lanka|srilanka) (?=.)|(?<=.) (?:sri lanka|srilanka)$", "",
                   " ".join(_latin_words(name) or ())).split()
    family, types = _family(label, words)
    if family == "worship":
        words = [re.sub(r"^(?:sri|siri|shri|sree)(?=.{5})", "", word) for word in words
                 if word not in {"sri", "siri", "shri", "sree"}]
    words = " ".join(_ONE_SPELLING.get(word, word) for word in words if word not in _SMALL_WORDS).split()
    # A beach is named after its town, so the town is what tells beaches apart.
    known = frozenset() if family == "Beach" else towns
    own = [word for word in words if word not in types and word not in known]
    if family == "worship" and not own:
        # Temples are often named after their village, as in Kirinda Viharaya.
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


def _edits(one, other):
    """Changed, missing, extra or swapped letters between two words."""
    before, last, row = [], [], list(range(len(other) + 1))
    for i, a in enumerate(one, 1):
        before, last, row = last, row, [i]
        for j, b in enumerate(other, 1):
            cost = min(last[j] + 1, row[-1] + 1, last[j - 1] + (a != b))
            if i > 1 and j > 1 and a == other[j - 2] and b == one[i - 2]:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
    return row[-1]


def _misspelled(exact, exact2, folded, folded2):
    """One slip in a long name, or two in a very long one, beyond the usual respellings."""
    shortest = min(len(folded), len(folded2))
    allowed = 0 if shortest < 7 else 1 if shortest < 14 else 2
    return (min(len(exact), len(exact2)) >= 6 and folded[0] == folded2[0]
            and abs(len(exact) - len(exact2)) <= allowed + 1
            and _edits(folded, folded2) <= allowed and _edits(exact, exact2) <= allowed + 1)


def same_place(one, other, metres, towns=frozenset()):
    """Whether two nearby (name, label) records are one place under slightly different names."""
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
