"""Text from the interpreter is a proposal, not a source of travel facts."""
from __future__ import annotations

import re

from app.conversation_question_builder import QUESTION_BY_MISSING_FIELD
from app.conversation_models import MAXIMUM_REQUESTED_RECOMMENDATIONS
from app.conversation_decisions import MODE_SUPPORT

_SAFE_QUESTIONS = frozenset(question.casefold() for question in QUESTION_BY_MISSING_FIELD.values()) | {
    "who are you traveling with?",
    "which start time did you mean?",
    "what time should the trip start?",
    "what start time should i keep?",
    "which start date should i use?",
    "which details should change?",
    "what kinds of attractions would you enjoy?",
    "what would you like to eat?",
    "what kind of food would you prefer?",
    "which cuisine would you prefer?",
    "where would you like to start?",
    "where would you like to finish?",
    "what time should we start?",
    "what time should we finish?",
}
_SOCIAL_REPLIES = {
    "you're welcome!", "you're welcome.", "happy to help!", "glad to help!",
    "hello!", "hi!", "hey!", "have a great trip!", "goodbye!",
}
_CLARIFY = "Which trip detail should I use?"


def safe_model_question(value: str | None) -> str | None:
    """Keep only question wording with no open slot for a factual claim."""
    if not value:
        return None
    normalized = " ".join(value.split())
    # An optional acknowledgement can be removed without changing the question.
    question = re.sub(r"^(?:okay|sure|got it)[.!]\s+", "", normalized, flags=re.I)
    return question if question.casefold() in _SAFE_QUESTIONS else None


def safe_model_uncertainties(values: list[str]) -> list[str]:
    safe_values = []
    for value in values:
        if re.search(r"\b(?:requestedcount|requested count)\b", value, re.I) and any(
            int(number) > MAXIMUM_REQUESTED_RECOMMENDATIONS
            for number in re.findall(r"\b[0-9]{1,6}\b", value)
        ):
            safe_values.append(f"Requested count exceeds {MAXIMUM_REQUESTED_RECOMMENDATIONS}.")
        else:
            safe_values.append(safe_model_question(value) or _CLARIFY)
    return list(dict.fromkeys(safe_values))


def grounded_reply(message: str, proposed: str | None, intent: str) -> str | None:
    """Render claims from backend capabilities; never try to fact-check raw prose by keywords."""
    text = message.casefold()
    if intent == "socialChat":
        if proposed and proposed.casefold().replace("’", "'") in _SOCIAL_REPLIES:
            return proposed
        if re.search(r"\b(?:thanks|thank you)\b", text):
            return "You're welcome!"
        if re.fullmatch(r"\s*(?:hi|hey|hello)[!. ]*", text):
            return "Hi! What would you like to plan?"

    if notice := routing_capability_reply(message):
        return notice
    if notice := unverified_information_reply(message):
        return notice
    if re.search(r"\b(?:travel modes?|route modes?|transport (?:modes?|options)|driving|walking|cycling)\b", text):
        return MODE_SUPPORT + " Compare the route estimates with the time and effort you want to allow."
    if intent in {"requestAdvice", "askTravelQuestion"}:
        return "I don't have verified information to answer that here. I can help narrow the options using your destination, timing and preferences."
    if proposed and proposed.casefold().replace("’", "'") in _SOCIAL_REPLIES:
        return proposed
    return None


def routing_capability_reply(message: str) -> str | None:
    if re.match(r"\s*(?:can|could) (?:we|i|you) (?:take|use|route by|travel by) (?:the |a )?train\b", message, re.I):
        return "Train routing is unavailable in Trip Logic. " + MODE_SUPPORT
    if re.fullmatch(
        r"\s*(?:does (?:trip logic|the app) support wheelchair (?:routing|routes?)|"
        r"is wheelchair routing available|(?:can|could) (?:we|i) (?:travel|get around) by wheelchair)\s*\?\s*",
        message, re.I,
    ):
        return MODE_SUPPORT + " Wheelchair estimates describe the mapped journey. Confirm actual route conditions and venue access separately."
    return None


def unverified_information_reply(message: str) -> str | None:
    text = message.casefold()
    if not re.match(r"^\s*(?:what|which|how|is|are|can|could|does|do|has|have|tell me)\b", text):
        return None
    if re.match(r"^\s*(?:(?:can|could) you\s+)?(?:find|show|recommend|plan|build|create|change|add|look for)\b", text):
        return None
    if re.search(r"\b(?:open(?:ing)?|clos(?:ed|es|ing))\b", text):
        return "I can't verify current opening hours from this chat. Check the venue directly before visiting."
    if re.search(r"\b(?:allerg\w*|vegetarian|vegan|halal|gluten|wheelchair|accessib\w*|suitab\w*|facilit\w*|amenit\w*|parking)\b", text):
        return "I can't verify that requirement from the available information. Search matches can help find options, and the venue can confirm the details."
    return None
