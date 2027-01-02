"""Knows the ways to travel, what travellers call them and how each one is routed."""

import re
from dataclasses import dataclass
from difflib import get_close_matches

MODE_LABELS = {
    "driving": "Vehicle (car)", "tuk-tuk": "Vehicle (tuk-tuk)", "van": "Vehicle (van)", "truck": "Vehicle (truck)",
    "bus": "Bus", "motorbike": "Motorbike", "walking": "Walking",
}
SPOKEN_MODES = {
    "driving": "by car", "tuk-tuk": "by tuk-tuk", "van": "by van", "truck": "by truck", "bus": "by bus",
    "motorbike": "by motorbike", "walking": "on foot", "wheelchair": "by wheelchair",
}
TRAVEL_STEPS = {
    "driving": "Drive", "tuk-tuk": "Tuk-tuk", "van": "Drive", "truck": "Drive", "bus": "Bus", "motorbike": "Ride",
    "walking": "Walk", "wheelchair": "Travel by wheelchair",
}
MODE_SUPPORT = "Trip Logic supports four ways to travel: vehicle (car, tuk-tuk, van or truck), bus, motorbike and walking."
MODE_QUESTION = "How would you like to travel: by vehicle (car, tuk-tuk, van or truck), bus, motorbike or on foot?"

_TRAFFIC = "Live traffic isn't included, so leave earlier at busy times."
ROUTE_NOTICES = {
    **dict.fromkeys(("driving", "van"), f"Driving times include some extra time for usual traffic. {_TRAFFIC}"),
    "truck": "Truck times are estimates for heavy vehicles with some extra time for usual traffic. "
             f"The size and weight limits for your truck weren't checked. {_TRAFFIC}",
    "tuk-tuk": "Tuk-tuk times are estimates based on car routes, because tuk-tuk routes aren't available. "
               f"Tuk-tuks can't use expressways, so the real journey can take longer. {_TRAFFIC}",
    "motorbike": "Motorbike times are estimates based on car routes, because motorbike routes aren't available. "
                 f"Motorbikes can't use expressways, so the real journey can take longer. {_TRAFFIC}",
    "bus": "Bus times are estimates based on road travel, with extra time for waiting and stops. Trip Logic has no "
           "timetables, so check the bus, its stops and its times before you leave.",
}
# What the estimate for a card or a limit rests on, for modes without routes of their own.
ROUTE_BASIS = {
    "tuk-tuk": "This estimate uses car routes, not tuk-tuk routes.",
    "motorbike": "This estimate uses car routes, not motorbike routes.",
    "bus": "This estimate uses road travel, not a bus timetable.",
}

SHORT_WALK_METRES = 1000
# Places this close are next to each other, so nobody takes a bus between them, even in the rain.
NEXT_DOOR_METRES = 100
LONG_WALK_METRES = 3000
LEGACY_CYCLING = "Cycling in a saved trip"

_WORDS = {
    "driving": r"cars?|taxis?|cabs?|jeeps?|suvs?|ubers?|pick ?me|driving|drive|vehicles?|automobiles?",
    "tuk-tuk": r"t[uo]o?[kc]k?[ -]?t[uo]o?[kc]k?s?|tuks?|(?:three|3|tri)[ -]?wheel(?:er)?s?|tri[ -]?shaws?|(?:auto[ -]?)?ricks?haws?",
    "van": r"(?:mini[ -]?)?vans?",
    "truck": r"trucks?|lorr(?:y|ies|ys)",
    "bus": r"(?:mini[ -]?)?bus(?:es|ses|s)?|coach(?:es)?|public (?:transport(?:ation)?|transit)|transit",
    "motorbike": r"mot[oe]r?[ -]?(?:bik|byk|cyc|cy)l?es?|(?<!push )(?<!pedal )(?<!mountain )(?<!electric )(?<!e-)bikes?|"
                 r"scooters?|scooty|mopeds?|two[ -]?wheelers?",
    "walking": r"walk(?:ing)?|(?:on |by )?foot",
}
_ANY_WORD = "|".join(_WORDS.values())
_UNSUPPORTED = re.compile(
    r"\b(?:trains?|rail|railways?|metro|boats?|ferry|planes?|a(?:ir|ero)planes?|flights?|helicopters?|"
    r"(?:bi|tri)?cycl(?:e|es|ing)|(?:push|pedal|mountain|electric|e)[ -]?bikes?)\b", re.I,
)
# Names that hold a travel word but say nothing about how the traveller gets around.
_NOT_TRAVEL = re.compile(
    r"\b(?:(?:bus|train|railway|taxi|coach) (?:stands?|stations?|stops?|terminals?|halts?)|(?:car|bus|truck|motorbike|vehicle) ?park(?:s|ing)?|"
    r"cable cars?|food trucks?|van gogh|transit point|(?:walking|cycling|bike|cycle|train|boat|motorbike) "
    r"(?:tours?|trails?|paths?|tracks?|trips?|rides?|safaris?|museums?|lanes?)|bus tours?|walking distance)\b", re.I,
)
_ARTICLE = r"(?:(?:my|our|a|an|the|own|hired?|rented|rental|private|local|public|normal|small|big) ){0,3}"
_LEAD = (r"by|in|on|via|using|use|take|taking|catch(?:ing)?|rid(?:e|ing)|rent(?:ing)?|hir(?:e|ing)|have|"
         r"(?:switch|chang\w*|go|going)(?: (?:it|this|the trip|the travel mode|to))*(?: to| by)?|prefer(?:ably)?|instead|mode(?: is)?:?")
_REFUSED = r"\b(?:not|no|don['’]?t|do not|can['’]?t|cannot|without|avoid(?:ing)?|instead of|rather than|never|from)\s+(?:(?:want|like|to|use|take|go|travel|by|on|in|using) ){0,4}"
_STATED = {mode: re.compile(rf"\b(?:{_LEAD}) {_ARTICLE}(?:{words})\b|^\W*(?:just |only )?{_ARTICLE}(?:{words})(?: (?:only|please|instead))*\W*$|"
                            rf"\b(?:only|just) {_ARTICLE}(?:{words})\b|\b(?:{words}) only\b", re.I)
           for mode, words in _WORDS.items()}
_NEGATED = {mode: re.compile(rf"{_REFUSED}{_ARTICLE}(?:{words})\b", re.I) for mode, words in _WORDS.items()}
_MENTIONED = {mode: re.compile(rf"\b(?:{words})\b", re.I) for mode, words in _WORDS.items()}
_MANDATORY = re.compile(
    rf"\b(?:{_ANY_WORD}) only\b|"
    r"\b(?:(?:only|strictly)(?: (?:want|wants|wish|like|plan)(?: to)?| (?:will|can))?(?: be)?(?: (?:have|use|using|take|taking|catch|ride|go|going|travel|travelling))?|(?:must|have to|has to|need to) (?:only )?(?:be|use|take|catch|ride|go|travel))"
    rf"(?: (?:by|on|in|with|using|around|everywhere|only|my|our|a|an|the|public)){{0,3}} (?:{_ANY_WORD})\b|"
    rf"\bno other (?:transport|way|mode)\b|\b(?:{_ANY_WORD}) (?:and )?nothing else\b", re.I,
)
_FLEXIBLE = re.compile(
    r"\b(?:(?:don['’]?t|do not) mind (?:a (?:short |little )?walk|walking)|happy to walk|(?:short )?walk(?:s|ing) (?:is|are) (?:ok(?:ay)?|fine)|"
    r"(?:can|could|will|ll) walk (?:short|between|if|when|a bit|a little|up to))\b", re.I,
)

_NUMBERS = {"half an": 0.5, "an": 1, "a": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30}
_AMOUNT = rf"(?P<amount{{0}}>\d+(?:\.\d+)?|{'|'.join(_NUMBERS)})" r"\s*-?(?P<unit{0}>minutes?|mins?|hours?|hrs?|km|kms|kilomet(?:re|er)s?|m|met(?:re|er)s?)\b"
_REFUSE_WALK = r"(?:can['’]?t|cannot|can not|don['’]?t (?:want|like) to|do not want to|won['’]?t|unable to|not able to|shouldn['’]?t)"
_MOST = r"(?:at most|no more than|up to|a maximum of|maximum|max|less than|under|within)"
_WALKING_LIMIT = re.compile(
    rf"(?:(?:i|we|she|he|they) )?(?:(?:{_REFUSE_WALK} walk|no walk(?:ing|s)?|not walk(?:ing)?) (?:for )?(?:more|longer|further|farther|over|beyond)(?: than)? {_AMOUNT.format(1)}|"
    rf"(?:can |could |will |only |prefer to )*walk(?:ing)? (?:for )?(?:only )?{_MOST} {_AMOUNT.format(2)}|"
    rf"{_MOST} {_AMOUNT.format(3)} (?:of )?(?:walk(?:ing)?|on foot)\b(?! (?:distance )?(?:of|from|to|one way|each way)\b)|walking limit (?:is |of |to )*{_AMOUNT.format(4)})(?: at a time| at once| in one go| each time)?", re.I,
)
_NO_WALKING = re.compile(
    rf"\b(?:no walk(?:ing|s)?|without (?:any )?walking|avoid walking|{_REFUSE_WALK} walk(?: at all| (?:very |too |that )?(?:far|much|long)(?: distances?)?)?)\b(?! (?:tours?|trails?))", re.I,
)
_ANY_WALKING = re.compile(
    r"\b(?:remove|drop|clear|forget|ignore) (?:the |my |our )?walking limit\b|\bno walking limit\b|\b(?:don['’]?t|do not) mind walking\b", re.I,
)

_SPELLINGS = ("motorbike", "motorcycle", "scooter", "walking", "driving", "tuktuk", "vehicle", "bicycle", "cycling")
_REAL_WORDS = {"diving", "waking", "talking", "biking"}


# Corrects a misspelled way to travel, such as "moterbyke". Short words are left alone.
def _corrected(match: re.Match) -> str:
    word = match[0].casefold()
    close = [] if word in _REAL_WORDS else get_close_matches(word, _SPELLINGS, n=1, cutoff=0.82)
    return close[0] if close and close[0][0] == word[0] else match[0]


# Corrects the spelling and removes the names of places and activities that only sound like a way to travel.
def _travel_text(text: str) -> str:
    return _NOT_TRAVEL.sub(" ", re.sub(r"[a-z]{6,}", _corrected, " ".join(text.split()), flags=re.I))


# Puts walking last, because it only fills short gaps when another way to travel is named too.
def ordered_modes(modes) -> list[str]:
    return sorted(dict.fromkeys(modes), key=lambda mode: mode == "walking")


# Returns the ways to travel that a message clearly chooses, such as "by bus" or "switch to tuk tuk".
def stated_modes(text: str) -> list[str]:
    plain = _travel_text(text)
    return ordered_modes(mode for mode, pattern in _STATED.items() if pattern.search(_NEGATED[mode].sub(" ", plain)))


# Returns every way to travel that a message names and does not refuse.
def mentioned_modes(text: str) -> list[str]:
    plain = _travel_text(text)
    return ordered_modes(mode for mode, pattern in _MENTIONED.items() if pattern.search(_NEGATED[mode].sub(" ", plain)))


# Returns the single way to travel that a short phrase names, such as "my own car".
def named_mode(phrase: str | None) -> str | None:
    modes = mentioned_modes(phrase or "")
    return modes[0] if len(modes) == 1 and len((phrase or "").split()) <= 6 else None


# Returns the single way to travel that a reply offers in its last question, as in "Would you like to switch to a van?"
def suggested_mode(reply: str) -> str | None:
    question = re.search(r"[^.?!\n]+\?\s*$", reply)
    modes = mentioned_modes(question[0]) if question else []
    return modes[0] if len(modes) == 1 else None


# Returns the wording of a way to travel that the app does not support, such as a train or a bicycle.
def unsupported_mode(text: str) -> str | None:
    plain = _travel_text(text)
    for match in _UNSUPPORTED.finditer(plain):
        if re.search(rf"{_REFUSED}{_ARTICLE}$", plain[:match.start()], re.I):
            continue
        if plain.strip(" .!?").casefold() == match[0].casefold() or re.search(
                rf"\b(?:{_LEAD}|aboard) {_ARTICLE}$|\b(?:travel\w*|transport|take|use|by)\b[^.,;!?]{{0,25}}$", plain[:match.start()], re.I):
            return match[0]
    return None


# Explains why a way to travel cannot be used and asks for one of the four that can.
def mode_question(wording: str) -> str:
    if wording == LEGACY_CYCLING:
        return f"Your saved trip used cycling, which Trip Logic no longer supports. {MODE_QUESTION}"
    if name := unsupported_mode(f"by {wording}") or unsupported_mode(wording):
        name = "cycling" if re.search(r"cycl|bike", name, re.I) else f"travel by {name.casefold().rstrip('s')}"
        return f"Trip Logic can't plan {name}. {MODE_QUESTION}"
    named = [mode for mode in mentioned_modes(wording) if mode != "walking"]
    if len(named) > 1:
        return f"Which one should I plan with: {' or '.join(SPOKEN_MODES[mode] for mode in named)}?"
    return f"I'm not sure how you want to travel. {MODE_QUESTION}"


# Tells whether a message leaves the way to travel open, such as "bus or car" or "maybe by van". Walking next to
# a bus is clear, because the app can combine them.
def mode_is_open(text: str) -> bool:
    plain, modes = _travel_text(text), mentioned_modes(text)
    rides = [mode for mode in modes if mode != "walking"]
    if len([mode for mode in stated_modes(text) if mode != "walking"]) > 1:
        return True
    linked = re.search(rf"\b(?:{_ANY_WORD}) (or|and|&) (?:\w+ ){{0,2}}(?:{_ANY_WORD})\b", plain, re.I)
    if linked and (len(rides) > 1 or (linked[1].casefold() == "or" and len(modes) > 1 and rides != ["bus"])):
        return True
    return bool(re.search(rf"\b(?:maybe|perhaps|not sure|unsure)\b[^.;!?\n]{{0,40}}\b(?:{_ANY_WORD})\b", plain, re.I))


# Tells whether a message only allows some walking, as in "short walks are fine". It does not choose walking.
def allows_walking(text: str) -> bool:
    return bool(_FLEXIBLE.search(_travel_text(text)))


# Tells whether a message makes its way to travel a rule. Returns None when it says nothing about it.
def mode_is_mandatory(text: str) -> bool | None:
    plain = _travel_text(text)
    if allows_walking(text) or (mentioned_modes(text) and re.search(r"\b(?:flexible|prefer\w*|ideally|if possible)\b", plain, re.I)):
        return False
    return True if _MANDATORY.search(plain) else None


@dataclass(frozen=True, slots=True)
class WalkingLimit:
    metres: int | None = None
    minutes: int | None = None
    wording: str = ""


# Reads how far the traveller is willing to walk at a time. No limit of a known size, as in
# "I can't walk far", counts as no walking, because the app must not guess a distance.
def walking_limit(text: str) -> WalkingLimit | None:
    if match := _WALKING_LIMIT.search(text):
        number = next(index for index in "1234" if match[f"amount{index}"])
        spoken, unit = match[f"amount{number}"].casefold(), match[f"unit{number}"].casefold()
        amount = _NUMBERS.get(spoken) or float(spoken)
        if unit.startswith(("min", "h")):
            return WalkingLimit(minutes=round(amount * (60 if unit.startswith("h") else 1)), wording=match[0])
        return WalkingLimit(metres=round(amount * (1000 if unit.startswith("k") else 1)), wording=match[0])
    if match := _NO_WALKING.search(text):
        return WalkingLimit(metres=0, wording=match[0])
    return None


# Tells whether the traveller takes back a walking limit.
def clears_walking_limit(text: str) -> bool:
    return bool(_ANY_WALKING.search(text))


# Tells whether the access needs mention a wheelchair.
def uses_wheelchair(needs) -> bool:
    return any("wheelchair" in need.casefold() for need in needs)


# Returns the route profile to plan with. A traveller on foot who uses a wheelchair needs wheelchair routes.
def route_mode(mode: str, needs) -> str:
    return "wheelchair" if mode == "walking" and uses_wheelchair(needs) else mode


@dataclass(frozen=True, slots=True)
class WalkRule:
    """How far the traveller may walk instead of taking a bus."""
    metres: int = SHORT_WALK_METRES
    minutes: int | None = None

    # Tells whether one walk stays inside the limit.
    def allows(self, seconds: float, metres: float) -> bool:
        return metres <= self.metres and (self.minutes is None or seconds <= self.minutes * 60)


# Returns how far a bus trip may use walking for short gaps. A bus-only rule leaves only places next to each
# other. A wish not to walk or any access need rules it out, because the app cannot know whether the way is suitable.
def short_walks(context) -> WalkRule | None:
    if not context.travel_modes or context.travel_modes[0] != "bus" or context.accessibility_needs or context.walking_limit_metres == 0:
        return None
    if context.travel_mode_required:
        return WalkRule(NEXT_DOOR_METRES)
    if context.walking_limit_metres is None and context.walking_limit_minutes is None:
        return WalkRule()
    return WalkRule(context.walking_limit_metres or 5000, context.walking_limit_minutes)


# Returns what the travel times of the displayed cards depend on. A change needs a new search.
def travel_signature(context) -> list[str]:
    signature = list(context.travel_modes)
    if route_mode(signature[0] if signature else "", context.accessibility_needs) == "wheelchair":
        signature.append("wheelchair")
    if signature == ["bus"] and (rule := short_walks(context)) != WalkRule():
        signature.append("no walks" if rule is None else f"walks {rule.metres} {rule.minutes}")
    return signature


# Writes the walking limit as the traveller gave it.
def walking_limit_text(context) -> str | None:
    if context.walking_limit_metres == 0:
        return "No walking between stops"
    if context.walking_limit_metres is not None:
        metres = context.walking_limit_metres
        return f"Up to {metres / 1000:g} km at a time" if metres >= 1000 else f"Up to {metres} metres at a time"
    if context.walking_limit_minutes is not None:
        return f"Up to {context.walking_limit_minutes} minutes at a time"
    return None
