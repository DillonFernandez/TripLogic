"""Handles special trip requirements and the evidence each one needs."""

from dataclasses import dataclass
import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator
from pydantic.alias_generators import to_camel

from app.venue_accessibility import accessibility_attribute, accessibility_label


class TripConstraint(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")

    kind: Literal["travelTimeLimit", "travelDistanceLimit", "venueAccess", "unverified"]
    scope: Literal["all", "attraction", "restaurant", "hotel"] = "all"
    subject: Literal["museum", "temple", "park", "garden", "cafe"] | None = None
    strength: Literal["required", "preferred"]
    value: float | str
    exclusive: bool = False
    wording: str = Field(min_length=1, max_length=200)

    # Leaves out optional fields without a value, so older trips keep their saved shape.
    @model_serializer(mode="wrap")
    def serialize_constraint(self, handler):
        data = handler(self)
        if self.subject is None:
            data.pop("subject", None)
        if not self.exclusive:
            data.pop("exclusive", None)
        return data

    # Checks that the value fits the kind of requirement, such as a positive number for a limit.
    @model_validator(mode="after")
    def validate_evidence_type(self):
        if self.kind in {"travelTimeLimit", "travelDistanceLimit"}:
            if not isinstance(self.value, (int, float)) or not math.isfinite(self.value) or self.value <= 0:
                raise ValueError("route limits must be positive finite numbers")
        elif not isinstance(self.value, str) or not self.value:
            raise ValueError("venue attributes and unverified details must be text")
        elif self.kind == "venueAccess":
            try:
                accessibility_label(self.value)
            except KeyError as error:
                raise ValueError("unsupported accessibility attribute") from error
        return self

    # Identifies a requirement, so a new limit replaces the old one of the same kind.
    @property
    def key(self) -> tuple:
        return self.kind, self.scope, self.subject, self.value if isinstance(self.value, str) else None, self.strength

    # Describes a travel limit, or returns None for other requirements.
    @property
    def route_limit_label(self) -> str | None:
        if self.kind not in {"travelTimeLimit", "travelDistanceLimit"}:
            return None
        comparison = "under" if self.exclusive else "up to"
        measure = f"{self.value / 60:g} min" if self.kind == "travelTimeLimit" else f"{self.value / 1000:g} km"
        return f"{comparison} {measure} one way from the verified trip origin"


_REQUIRED = r"must|require|required|need|only|no more than|at most|maximum|limit"
_FLEXIBLE = r"prefer|preferred|ideally|if possible|if available|would like|nice to have"
_STRENGTH = re.compile(rf"\b(?:{_REQUIRED}|{_FLEXIBLE})\b", re.I)
_SOFT = re.compile(rf"\b(?:{_FLEXIBLE})\b", re.I)
_HARD_PRIORITY = re.compile(r"\b(?:must|required|require|need|only)\b", re.I)
_CORRECTION = re.compile(r"\b(?:change|update|correct|replace|raise|lower|increase|decrease)\b", re.I)
_SCOPE = re.compile(
    r"\b(?:(hotels?|accommodation|lodging)|(restaurants?|dining|caf[eé]s?)|"
    r"(attractions?|sights?|museums?|temples?|parks?|gardens?))\b", re.I,
)
_SUBJECT = re.compile(r"\b(museum|temple|park|garden|caf[eé])s?\b", re.I)
_ROUTE_LIMIT = re.compile(
    r"(?P<qualifier>only within|within|at most|no more than|no farther than|must not exceed|maximum of|up to|less than|under|"
    r"(?:travel (?:time|distance) limit|(?:change|set) (?:the )?limit) (?:to|of|is))\s+"
    r"(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>minutes?|mins?|hours?|hrs?|km|kilomet(?:re|er)s?|met(?:re|er)s?)\b",
    re.I,
)
_EXPLICIT_ROUTE = re.compile(
    r"\b(?:one[ -]way|from (?:the |our |my )?(?:trip start|starting point|start location|origin|base|hotel)|"
    r"(?:by |of )(?:(?:a |the |my |our )?(?:driving|walking|car|taxi|tuk[ -]?tuk|van|truck|lorry|bus|motorbike|motorcycle|scooter)|wheelchair travel)|travel (?:time|distance) limit)\b", re.I,
)
_DIFFERENT_ORIGIN = re.compile(r"\b(?:from (?:the |my |our )?(?:hotel|base)|round trip|each leg|between stops|per day|daily)\b", re.I)
_CLEAR_LIMIT = re.compile(r"\b(?:remove|drop|forget|relax|clear) (?:the |my |our )?(travel time|travel distance) (?:cap|limit)\b", re.I)
_CLEAR_OTHER = re.compile(r"\b(?:drop|remove|forget|relax|clear) (?:the |my |our )?(?:requirement|constraint) (?:for |about |that )?(.+)$", re.I)
_REMOVE_REQUIREMENT = re.compile(
    r"^(?:(?:ok(?:ay)?|yes|yeah|yep|sure|fine|please|just|then|(?:can|could) you|you can)[, ]+)*"
    r"(?:remove|drop|forget|relax|clear|skip|ignore|delete|never ?mind|leave out)\s+(?:about\s+)?(?P<object>.+?)"
    r"(?:[, ]+(?:please|then|instead|for now|out|from (?:the|my) (?:trip|search)))*$", re.I,
)
_MAKE_OPTIONAL = re.compile(r"^make (?:the |my |our )?(.+?) (?:requirement )?(?:optional|flexible)$", re.I)
_ACCESS = re.compile(
    r"\b(?:step[- ]free (?:summit|(?:access|route|ascent) (?:to (?:the )?)?summit|entrance|access|entry)|"
    r"(?:wheelchair[- ]accessible|accessible) (?:public )?(?:entrances?|toilets?|restrooms?|washrooms?|bathrooms?|lifts?|elevators?)|"
    r"wheelchair[- ](?:access|accessible|accessibility|friendly)|no (?:stairs|steps)(?: at the entrance)?)\b", re.I,
)
_UNSUPPORTED = re.compile(
    r"\b(?:allergy[- ]safe|certified (?:halal|vegan|vegetarian|gluten[- ]free)|(?:must|require|need)[^.;!?]*"
    r"(?:allergen[- ]free|guaranteed Wi[- ]Fi|pet[- ]friendly|private parking|soundproof|sensory[- ]friendly|swimming pool))\b", re.I,
)
_UNVERIFIABLE_DECLARATION = re.compile(
    r"(?:i|we) (?:must have|require|need|prefer|would like) (?:an? |the )?"
    r"(?:certified )?(?:allergy[- ]safe (?:food|meals?)|allergen[- ]free (?:food|meals?)|"
    r"guaranteed wi[- ]fi|private parking|sensory[- ]friendly (?:venue|place))",
    re.I,
)
_PLACE_TERM = r"(?:(?:all )?(?:attractions?|museums?|temples?|parks?|gardens?|hotels?|restaurants?|caf[eé]s?|places?))"
_CONSTRAINT_PREFIX = re.compile(
    rf"(?:i |we )?(?:(?:prefer|need|require|want) )?(?:the )?{_PLACE_TERM}"
    r"(?: must| should| need to)?(?: be| have| provide)?(?: an?| the)?", re.I,
)
_LIMIT_SUFFIX = re.compile(
    r"(?:(?:one[ -]way)\s*)?(?:from (?:the |our |my )?(?:trip start|starting point|start location|origin|base|hotel))?",
    re.I,
)


# Splits a message into its separate requirements.
def _clauses(message: str) -> list[str]:
    return [clause.strip(" ,.;!?") for clause in re.split(
        r"[;!?]|\.(?!\d)|\s+(?:and|but|also)\s+(?=(?:I |we )?(?:must|need|require|prefer|ideally|change|remove|only|no more)\b)",
        message, flags=re.I) if clause.strip(" ,.;!?")]


# Finds the requirement that a reply such as "remove that requirement" or "drop the allergy safe one"
# takes away. Only a required point that cannot be checked counts, because the app asks about the first
# of those until it is changed or removed.
def _removed_requirement(clause: str, existing: list[TripConstraint]) -> TripConstraint | None:
    asked = [item for item in existing if item.kind == "unverified" and item.strength == "required"]
    if not asked or (match := _REMOVE_REQUIREMENT.fullmatch(clause)) is None:
        return None

    def plain(text: str) -> str:
        return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())

    label = re.sub(r"^(?:that|this|the|my|our|it)\b\s*|\s*\b(?:requirement|constraint|condition|rule|one)$", "", plain(match["object"])).strip()
    if not label:
        return asked[0]
    named = [item for item in asked
             if re.search(rf"\b{re.escape(label)}\b", plain(item.wording)) or plain(item.wording) in label]
    return named[0] if len(named) == 1 else None


# Returns the parts of a message that holds nothing but clear requirements. Such a message can be
# handled without the AI.
def literal_constraint_turn(message: str, existing: list[TripConstraint] = ()) -> list[str]:
    clauses = _clauses(message)
    if not clauses or "?" in message or len(clauses) > 10:
        return []
    for clause in clauses:
        if len(clause) > 200:
            return []
        if (_CLEAR_LIMIT.fullmatch(clause) or _CLEAR_OTHER.fullmatch(clause)
                or _MAKE_OPTIONAL.fullmatch(clause) or _UNVERIFIABLE_DECLARATION.fullmatch(clause)
                or _removed_requirement(clause, existing) is not None):
            continue
        if limit := _ROUTE_LIMIT.search(clause):
            prefix = clause[:limit.start()].strip()
            correction = re.fullmatch(r"(?:please )?(?:change|set|update|correct|raise|lower) (?:the|my|our)", prefix, re.I)
            if (_CONSTRAINT_PREFIX.fullmatch(prefix) or correction) and _LIMIT_SUFFIX.fullmatch(clause[limit.end():].strip()):
                continue
        if facility := _ACCESS.search(clause):
            if facility.end() == len(clause) and _CONSTRAINT_PREFIX.fullmatch(clause[:facility.start()].strip()):
                continue
        return []
    return clauses


# Finds which kind of place a requirement is about. Returns None when several are named.
def _scope(clause: str) -> str | None:
    subject = re.sub(r"\bfrom (?:the |our |my )?(?:hotel|base)\b", "", clause, flags=re.I)
    matches = {index for match in _SCOPE.finditer(subject) for index, part in enumerate(match.groups()) if part}
    if len(matches) > 1:
        return None
    return ("hotel", "restaurant", "attraction")[next(iter(matches))] if matches else "all"


_LEAD = re.compile(
    r"^(?:please )?(?:and |but |also |so )?(?:(?:i|we|they|he|she)(?:'d)? )?(?:really |also )?"
    r"(?:must have|must be|must|needs?|requires?|wants?|prefers?|(?:would )?like|ideally|only)(?: to have| to be| to)?(?: an?| the)? ", re.I,
)


# Returns the need itself without the rest of the message around it.
def _short_request(clause: str, literals: set[str]) -> str:
    """The need itself, without the rest of the message around it."""
    quoted = [match[0] for literal in literals if (match := re.search(re.escape(literal), " ".join(clause.split()), re.I))]
    text = min(quoted, key=len) if quoted else (match[0] if (match := _UNSUPPORTED.search(clause)) else clause)
    return re.sub(r"\s+please$", "", _LEAD.sub("", text).strip(" ,.;"), flags=re.I) or text


# Returns the part of the message that states a travel limit, without the other trip details.
def _limit_wording(clause: str, limit: re.Match) -> str:
    start = clause.rfind(",", 0, limit.start()) + 1
    end = clause.find(",", limit.end())
    return clause[start:end if end != -1 else len(clause)].strip(" ,.;") or clause


_PLACE_KINDS = {
    "nature": r"nature|natural|forest|park|garden|waterfall|lake|mountain|hik\w*|trail|reserve|sanctuary|beach|river|viewpoint|lookout",
    "temple": r"temples?|shrine|kovil|vihara\w*|monastery|church|mosque|spiritual|buddhist|hindu",
    "museum": r"museums?|galler\w*",
    "beach": r"beach\w*",
    "waterfall": r"waterfalls?",
    "park": r"parks?",
    "garden": r"gardens?",
    "hotel": r"hotels?|resorts?|lodging|hostels?|guest ?houses?|accommodation",
    "restaurant": r"restaurants?|caf[eé]s?|coffee|food|dining|diners?|bakery",
}


# Tells whether a requirement concerns this place. A wish that cannot be checked is left out when it
# names a different kind of place.
def _concerns(item: TripConstraint, names: tuple[str, ...]) -> bool:
    """False when an unchecked wish names a different kind of place."""
    if item.kind != "unverified" or not names:
        return True
    wanted = [pattern for kind, pattern in _PLACE_KINDS.items() if re.search(rf"\b{kind}s?\b", str(item.value), re.I)]
    return not wanted or any(re.search(rf"\b(?:{pattern})\b", name, re.I) for pattern in wanted for name in names)


# Keeps a wish that the app cannot check, so it is shown openly instead of being forgotten.
def _unverified(clause: str, scope: str, strength: str) -> TripConstraint:
    return TripConstraint(kind="unverified", scope=scope, strength=strength, value=" ".join(clause.casefold().split()), wording=clause)


class ConstraintConflict(ValueError):
    """A change is ambiguous or would replace a different confirmed fact."""


# Adds, changes or removes requirements. Only wording that the traveller really sent can become
# a requirement, never text from the AI or from a place record. An unclear change is refused
# with a question.
def update_constraints(
    existing: list[TripConstraint], message: str, quoted_fragments: list[str], *, hotel_is_origin: bool,
) -> list[TripConstraint]:
    current = {item.key: item for item in existing}
    literals = {" ".join(clause.casefold().split()) for clause in quoted_fragments}
    parsed = {}
    for clause in _clauses(message):
        if len(clause) > 200:
            if _STRENGTH.search(clause) and (_ROUTE_LIMIT.search(clause) or _ACCESS.search(clause) or _UNSUPPORTED.search(clause)):
                raise ConstraintConflict("Please give the intended custom constraints in shorter, separate sentences.")
            continue
        normalized = " ".join(clause.casefold().split())
        if clear := _CLEAR_LIMIT.search(clause):
            kind = "travelTimeLimit" if clear[1].casefold() == "travel time" else "travelDistanceLimit"
            current = {key: value for key, value in current.items() if value.kind != kind}
            continue
        if (removed := _removed_requirement(clause, list(current.values()))) is not None:
            del current[removed.key]
            continue
        clear = _CLEAR_OTHER.search(clause)
        optional = _MAKE_OPTIONAL.search(clause)
        if change := clear or optional:
            label = change[1].casefold()
            matching = [key for key, value in current.items()
                        if str(value.value).casefold() == label or accessibility_attribute(label) == value.value
                        or re.search(rf"\b{re.escape(label)}\b", value.wording.casefold())]
            if len(matching) != 1:
                raise ConstraintConflict("Which one saved constraint should I change? Please give its wording and the place group.")
            [key] = matching
            if clear:
                del current[key]
            else:
                item = current.pop(key).model_copy(update={"strength": "preferred"})
                current[item.key] = item
            continue
        strength = "preferred" if _SOFT.search(clause) else "required"
        if strength == "preferred" and re.search(r"\b(?:must|required|require)\b", clause, re.I):
            raise ConstraintConflict("You described a constraint as both required and flexible. Which should I use?")
        scope = _scope(clause)
        subjects = {word.casefold().replace("é", "e") for word in _SUBJECT.findall(clause)}
        if len(subjects) > 1 and _STRENGTH.search(clause) and (_ROUTE_LIMIT.search(clause) or _ACCESS.search(clause)):
            raise ConstraintConflict("Which one kind of place needs the constraint, or should it apply to all places in that group?")
        subject = next(iter(subjects)) if len(subjects) == 1 else None
        matches = list(_ROUTE_LIMIT.finditer(clause))
        items = []
        if matches and _EXPLICIT_ROUTE.search(clause):
            if len(matches) > 1:
                raise ConstraintConflict("You gave more than one route limit in the same statement. Please specify one time or distance limit at a time.")
            if scope is None:
                raise ConstraintConflict("Which kind of place should this route limit apply to, or should it apply to every stop?")
            if _DIFFERENT_ORIGIN.search(clause) and not (hotel_is_origin and
                    re.search(r"\bfrom (?:the |our |my )?(?:hotel|base)\b", clause, re.I)
                    and not re.search(r"\b(?:round trip|each leg|between stops|per day|daily)\b", clause, re.I)):
                items.append(_unverified(clause, scope, strength))
            else:
                [match] = matches
                unit = match["unit"].casefold()
                amount = float(match["amount"])
                if not math.isfinite(amount) or amount <= 0 or amount > 10000:
                    raise ConstraintConflict("Please give a positive, practical route time or distance limit.")
                if unit.startswith(("min", "hr", "hour")):
                    kind = "travelTimeLimit"
                    value = amount * (3600 if unit.startswith(("hr", "hour")) else 60)
                else:
                    kind = "travelDistanceLimit"
                    value = amount * (1000 if unit.startswith(("km", "kilo")) else 1)
                is_correction = bool(_CORRECTION.search(clause))
                explicitly_prioritized = bool(_HARD_PRIORITY.search(clause) or _SOFT.search(clause))
                exclusive = match["qualifier"].casefold() in {"less than", "under"}
                if is_correction:
                    affected = [value for value in current.values() if value.kind == kind
                                and (scope == "all" or scope == value.scope)
                                and (subject is None or subject == value.subject)
                                and (not explicitly_prioritized or value.strength == strength)]
                    if len(affected) > 1:
                        raise ConstraintConflict("Which place group and priority should receive the revised route limit?")
                    if affected:
                        [previous] = affected
                        scope, subject = previous.scope, previous.subject
                        if not explicitly_prioritized:
                            strength = previous.strength
                        if "limit" in match["qualifier"].casefold():
                            exclusive = previous.exclusive
                items.append(TripConstraint(kind=kind, scope=scope, subject=subject,
                                            strength=strength, value=value, exclusive=exclusive,
                                            wording=_limit_wording(clause, match)))
        elif _ACCESS.search(clause) and _STRENGTH.search(clause):
            if scope is None:
                raise ConstraintConflict("Which group needs those accessibility facilities, or should I apply them to all venues?")
            for match in _ACCESS.finditer(clause):
                if re.search(r"\b(?:not|without|avoid|exclude)\b[^.;!?]{0,18}$", clause[:match.start()], re.I):
                    raise ConstraintConflict("The facility request could mean an exclusion. Which accessibility facility do you need?")
                if attribute := accessibility_attribute(match[0].replace("wheelchair-", "wheelchair ", 1)
                                                        if "wheelchair-friendly" in match[0].casefold() else match[0]):
                    items.append(TripConstraint(kind="venueAccess", scope=scope, subject=subject, strength=strength,
                                                value=attribute, wording=match[0]))
        elif (_UNSUPPORTED.search(clause) or
              any(literal and (literal == normalized or literal in normalized) for literal in literals)) and _STRENGTH.search(clause):
            items.append(_unverified(_short_request(clause, literals), scope or "all", strength))
        for item in items:
            if item.key in parsed and (parsed[item.key].value, parsed[item.key].exclusive) != (item.value, item.exclusive):
                raise ConstraintConflict("You provided conflicting constraints for the same places. Which limit or priority should I keep?")
            old = current.get(item.key)
            if (old and old.strength == "required"
                    and (old.value != item.value or old.exclusive != item.exclusive) and not _CORRECTION.search(clause)):
                raise ConstraintConflict(f"You already asked for “{old.wording}”. Should I replace that requirement?")
            parsed[item.key] = item
            current[item.key] = item
    if len(current) > 20:
        raise ConstraintConflict("Trip Logic can keep 20 custom constraints per trip. Which ones should I prioritize?")
    return list(current.values())


# Finds a required point that cannot be checked yet and asks for what is missing.
def constraint_problem(items: list[TripConstraint], *, route_origin: bool, mode: bool, request_groups=None) -> str | None:
    for item in items:
        if item.strength != "required":
            continue
        if item.kind == "unverified":
            return (f"I cannot verify “{item.wording}” with the available evidence. "
                    "Could you give a measurable alternative, or explicitly ask me to remove that requirement?")
        if item.subject and request_groups and not any(
            matching_constraints((item,), group.kind.value, (group.query, *group.preferences)) for group in request_groups
        ):
            return f"Which requested group should “{item.wording}” apply to? I could not identify its target in this trip."
        if item.kind in {"travelTimeLimit", "travelDistanceLimit"} and (not route_origin or not mode):
            return ("I need a verified starting point and travel mode to check your required one-way route limit. "
                    "Where should the trip start and how will you travel?")
    return None


# Returns the requirements that apply to this kind of place.
def matching_constraints(items, scope: str, kinds: tuple[str, ...] = ()):
    subjects = {word.casefold().replace("é", "e") for kind in kinds for word in _SUBJECT.findall(kind)}
    return tuple(item for item in items if item.scope in {"all", scope}
                 and (item.subject is None or item.subject in subjects) and _concerns(item, kinds))


# Returns the access features that are required.
def constraint_access_needs(items) -> tuple[str, ...]:
    return tuple(accessibility_label(item.value) for item in items if item.kind == "venueAccess")


@dataclass(frozen=True)
class ConstraintCheck:
    requirement: TripConstraint
    status: Literal["met", "conflict", "unknown"]
    evidence: str

    # Writes the result of one check as a sentence.
    def explanation(self) -> str:
        return f'{self.requirement.strength.capitalize()} · {self.status}: {self.requirement.wording}. {self.evidence}'


# Checks a place against every requirement. Missing data counts as unknown, never as met. The basis says
# what an estimated route rests on.
def evaluate_constraints(
    items, access: dict | None, seconds: float | None, metres: float | None, *, venue_categories: tuple[str, ...] = (),
    basis: str = "",
) -> list[ConstraintCheck]:
    result = []
    category_subjects = {word.casefold().replace("é", "e") for name in venue_categories for word in _SUBJECT.findall(name)}
    for item in items:
        if not _concerns(item, venue_categories) or item.subject is not None and category_subjects - {item.subject} == category_subjects != set():
            continue
        if item.subject is not None and item.subject not in category_subjects:
            result.append(ConstraintCheck(item, "unknown", f"I couldn't confirm that this is a {item.subject}."))
        elif item.kind == "unverified":
            result.append(ConstraintCheck(item, "unknown", "I couldn't check this for this place."))
        elif item.kind == "venueAccess":
            attribute = next((value for value in (access or {}).get("attributes", []) if value["attribute"] == item.value), None)
            status = ({"supported": "met", "unsuitable": "conflict"}.get(attribute["status"], "unknown")
                      if attribute else "unknown")
            detail = ("The place's listing says it has this." if status == "met"
                      else "The place's listing says it does not have this." if status == "conflict"
                      else "The place's listing doesn't say, so please check with them.")
            result.append(ConstraintCheck(item, status, detail))
        else:
            is_time = item.kind == "travelTimeLimit"
            value = seconds if is_time else metres
            if value is None:
                status, detail = "unknown", "I couldn't get a route from the start of your trip."
            else:
                within_limit = value < item.value if item.exclusive else value <= item.value
                status = "met" if within_limit else "conflict"
                amount = f"{value / 60:.0f} min" if is_time else f"{value / 1000:.1f} km"
                detail = f"The route is about {amount} one way from the start of your trip. {basis}".rstrip()
            result.append(ConstraintCheck(item, status, detail))
    return result
