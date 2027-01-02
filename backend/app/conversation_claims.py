"""Removes travel facts from AI wording when no trusted source supports them."""

from __future__ import annotations

import re

from app.conversation_models import MAXIMUM_REQUESTED_RECOMMENDATIONS
from app.conversation_decisions import ANSWERING_INTENTS
from app.transport import MODE_SUPPORT

UNCLEAR_DETAIL = "Which trip detail should I use?"

_UNSUPPORTED_CLAIMS = re.compile(
    r"[$€£]\s*\d|\b(?:lkr|usd|eur|gbp|rs\.?)\s*\d|\d[\d,.]*\s*(?:lkr|usd|eur|gbp|rupees?|dollars?|euros?)\b"
    r"|(?<!feel )(?<![-\w])free\b(?!\s+(?:to|time|day|days|afternoon|morning|evening)\b)|\bguarantee\w*"
    r"|\b(?:open(?:s|ing)?|clos(?:es|ed|ing))\b[^.!?]*(?:\d|\bdaily\b|\bnoon\b|\bmidnight\b)"
    r"|\b\d(?:\.\d)?\s*(?:stars?|/\s*(?:5|10)\b|out of (?:5|five|10|ten))|\brated\b|\+?\d[\d\s-]{8,}\d"
    r"|\b(?:this|that) (?:venue|place|hotel|restaurant|temple)\b[^.!?]*\b(?:ideal|perfect|suitable|safe)\b",
    re.I,
)
_VENUE_ASSURANCE = re.compile(
    r"\b(?:is|are|it's|has|have|offers?|serves?)\b[^.!?]*\b(?:wheelchair|step-free|halal|allerg\w*|vegan|vegetarian|gluten)", re.I,
)
_HEDGED = re.compile(r"\b(?:not|can't|cannot|couldn't|don't|isn't|check|confirm|verify|ask|contact|unverified|if|whether|you|you're|your|i'll|i've)\b", re.I)
_CAPABILITY = re.compile(r"\btrip logic\b[^.!?]*\b(?:trains?|bus(?:es)?|tuk|book\w*|pay\w*|flights?|reserv\w*)\b", re.I)
_MEASURED = re.compile(
    r"(\d+(?:[.,]\d+)?)(?:\s*(?:to|-|–)\s*(\d+(?:[.,]\d+)?))?\s*"
    r"(?:km|kms|kilomet\w+|met(?:re|er)s?|miles?|minutes?|mins?|hours?|hrs?|°|degrees|%|percent|mm)", re.I,
)
_PRESUPPOSED = re.compile(r"\b(?:wheelchair[- ]accessible|step-free|halal|allergy[- ]safe)\s+(?!options?\b|food\b|places?\b|restaurants?\b)\w+", re.I)


# Collects all numbers in a text.
def _numbers(text: str) -> set[float]:
    return {float(value) for value in re.findall(r"\d+(?:\.\d+)?", text)}


_ESTIMATE = re.compile(r"\b(?:usually|generally|typically|normally|roughly|approximately|approx|around|about|estimated?|on average|often)\b", re.I)


# Tells whether a sentence claims something the backend has no evidence for, such as a price,
# opening hours, a rating or an unconfirmed distance. Ordinary conversation and general
# travel knowledge pass.
def _unsupported(sentence: str, evidence: str, *, strict: bool = False) -> bool:
    if _UNSUPPORTED_CLAIMS.search(sentence):
        return True
    if _VENUE_ASSURANCE.search(sentence) and not _HEDGED.search(sentence):
        return True
    if _CAPABILITY.search(sentence) and not re.search(r"\b(?:not|can't|cannot|doesn't|unavailable|isn't|only)\b", sentence, re.I):
        return True
    if not strict and _ESTIMATE.search(sentence):
        return False
    known = _numbers(evidence)
    # Tells whether a figure is in the evidence. Rounding a known figure to a whole number
    # is still accurate.
    def supported(value: str) -> bool:
        number = float(value.replace(",", "."))
        return number in known or number.is_integer() and any(abs(number - item) <= 0.5 for item in known)

    return any(not supported(value)
               for match in _MEASURED.finditer(sentence) for value in match.groups() if value)


# Removes the unsupported sentences and keeps the rest with its line breaks.
def supported_prose(text: str, evidence: str = "", *, strict: bool = False) -> str:
    lines = []
    for line in text.splitlines():
        sentences = re.split(r"(?<=[.!?])\s+", line.strip())
        lines.append(" ".join(sentence for sentence in sentences if sentence and not _unsupported(sentence, evidence, strict=strict)))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# Accepts a question written by the AI only when it is one short question
# without unsupported claims.
def safe_model_question(value: str | None) -> str | None:
    if not value:
        return None
    normalized = " ".join(value.split())
    question = re.sub(r"^(?:okay|sure|got it)[.!]\s+", "", normalized, flags=re.I)
    if (len(question) > 400 or question.count("?") != 1 or not question.endswith("?")
            or _unsupported(question, question) or _PRESUPPOSED.search(question)):
        return None
    return question


# Turns the AI's doubts into questions that are safe to show. A count above the limit gets
# a fixed text.
def safe_model_uncertainties(values: list[str], question: str | None = None) -> list[str]:
    safe_values = []
    for value in values:
        if re.search(r"\b(?:requestedcount|requested count)\b", value, re.I) and any(
            int(number) > MAXIMUM_REQUESTED_RECOMMENDATIONS
            for number in re.findall(r"\b[0-9]{1,6}\b", value)
        ):
            safe_values.append(f"Requested count exceeds {MAXIMUM_REQUESTED_RECOMMENDATIONS}.")
        else:
            safe_values.append(safe_model_question(value) or safe_model_question(question) or UNCLEAR_DETAIL)
    return list(dict.fromkeys(safe_values))


# Returns the AI's answer when enough of it is supported. Otherwise it gives a careful standard
# reply, but only when the traveller asked something.
def grounded_reply(message: str, proposed: str | None, intent: str, evidence: str = "") -> str | None:
    if proposed:
        kept = supported_prose(proposed, f"{evidence} {message}")
        if kept and (kept == proposed.strip() or len(kept) >= max(40, len(proposed) * 0.4)):
            return kept
    if intent not in ANSWERING_INTENTS:
        return None
    text = message.casefold()
    if intent == "socialChat":
        return "You're welcome!" if re.search(r"\b(?:thanks|thank you)\b", text) else "Hi! What would you like to plan?"
    if notice := routing_capability_reply(message) or unverified_information_reply(message):
        return notice
    if re.search(r"\b(?:travel modes?|route modes?|transport (?:modes?|options)|driving|walking|bus|tuk[ -]?tuk|motorbike)\b", text):
        return MODE_SUPPORT + " Compare the route estimates with the time and effort you want to allow."
    return "I don't have verified information to answer that here. I can help narrow the options using your destination, timing and preferences."


# Answers questions about train and wheelchair routes with what the app can really do.
def routing_capability_reply(message: str) -> str | None:
    if re.match(r"\s*(?:can|could) (?:we|i|you) (?:take|use|route by|travel by) (?:the |a )?train\b", message, re.I):
        return "Trip Logic can't plan travel by train. " + MODE_SUPPORT
    if re.fullmatch(
        r"\s*(?:does (?:trip logic|the app) support wheelchair (?:routing|routes?)|"
        r"is wheelchair routing available|(?:can|could) (?:we|i) (?:travel|get around) by wheelchair)\s*\?\s*",
        message, re.I,
    ):
        return ("Yes. Tell me that you use a wheelchair, and journeys on foot then use wheelchair routes. "
                "Wheelchair estimates describe the mapped journey. Confirm actual route conditions and venue access separately.")
    return None


# Answers questions about opening hours, dietary needs and access honestly, because the app has no
# verified data for them.
def unverified_information_reply(message: str) -> str | None:
    text = message.casefold()
    if not re.match(r"^\s*(?:what|which|how|is|are|can|could|does|do|has|have|tell me)\b", text):
        return None
    if re.match(r"^\s*(?:(?:can|could) you\s+)?(?:find|show|recommend|plan|build|create|change|add|look for)\b", text):
        return None
    if re.search(r"\b(?:open(?:ing)?|clos(?:ed|es|ing))\b", text):
        return "I can't check that here. Please contact the venue directly before you visit."
    if re.search(r"\b(?:allerg\w*|vegetarian|vegan|halal|gluten|wheelchair|accessib\w*|suitab\w*|facilit\w*|amenit\w*|parking)\b", text):
        return "I can't verify that requirement from the available information. Search matches can help find options, and the venue can confirm the details."
    return None
