"""Withhold disputed attraction labels without rewriting the source or old chats."""
import re
import unicodedata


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
    text = "".join(c for c in unicodedata.normalize("NFKD", name.casefold().replace("&", " and "))
                   if not "\u0300" <= c <= "\u036f")
    text = re.sub(r"['\u2018\u2019`]", "", text)
    if not text.isascii():
        return None
    words = re.findall(r"[a-z0-9]+", text)
    if all(word in _GENERIC for word in words):
        return None
    # "Bentota Beach, Sri Lanka" is Bentota Beach.
    words = re.sub(r"(?<=.) (?:sri lanka|srilanka)$", "", " ".join(words)).split()
    return "".join(_fold(word) if len(word) > 3 and word.isalpha() else word for word in words)


def _fold(word):
    word = re.sub(r"(?<=[bcdgkpst])h", "", word).replace("w", "v")
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiouy]+", "a", word))


def same_place_metres(label):
    return SAME_BEACH_METERS if label == "Beach" else SAME_PLACE_METERS
