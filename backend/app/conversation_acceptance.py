"""Recognises replies that keep or accept the plan in the traveller's own words."""

from __future__ import annotations

import re

_PLAN = (r"(?:(?:the|my|our|this|that|your|current|existing|original|whole|same|trip|travel) )*"
         r"(?:plans?|trip|route|itinerary|schedule|summary|details|arrangements?|everything|it|this|that|them|things|all)")
_AS_IT_IS = (r"(?: (?:all )?(?:exactly |just )?(?:as (?:it|they|that) (?:is|are|was|were)|as is|like (?:it is|this|that)|"
             r"the way (?:it|they) (?:is|are)|the same|unchanged|alone))")
_GOOD = (r"(?:good|great|perfect|fine|correct|right|okay|ok|lovely|amazing|excellent|brilliant|awesome|wonderful|nice|"
         r"ideal|spot on|accurate|cool)")
_VERY = r"(?:(?:all|absolutely|really|just|so|very|totally|quite|pretty|looking) )*"

# Replies that ask for no change, replies that praise the plan and replies that only say to go on.
_KEEPS = re.compile(
    rf"\b(?:(?:keep|leave) {_PLAN}{_AS_IT_IS}"
    rf"|(?:stick (?:with|to)|(?:stay|continue|carry on|proceed|go|go ahead|move on) with) {_PLAN}{_AS_IT_IS}?"
    r"|(?:there (?:are|is) )?no (?:more |further |other )?(?:changes?|edits?|adjustments?|corrections?)"
    r"(?: (?:are |is )?(?:needed|required|necessary|from me|at all|for me|to make))?"
    r"|nothing (?:else )?(?:to change|needs changing|needs to (?:be )?changed?)"
    rf"|(?:(?:you )?(?:dont|do not) (?:need to )?|no need to )change (?:anything|a thing|{_PLAN})"
    rf"|(?:i )?would(?:nt| not) change (?:anything|a thing))\b",
)
_PRAISES = re.compile(
    rf"\b(?:{_PLAN} (?:is|are|looks?|seems?|sounds?|works?) {_VERY}{_GOOD}|(?:looks|sounds|seems|all) {_VERY}{_GOOD}"
    rf"|(?:i am|we are) {_VERY}(?:happy|fine|good|okay|ok|satisfied|pleased) with {_PLAN}{_AS_IT_IS}?"
    rf"|(?:i|we) (?:really )?(?:like|love) {_PLAN}{_AS_IT_IS}?|(?:{_PLAN} )?works for (?:me|us))\b",
)
_GOES_ON = re.compile(
    rf"\b(?:keep {_PLAN}(?=\s*(?:please|thanks)?\s*$)|go ahead|go for it|carry on|continue|proceed|move on|do it|do this|go on|get going|keep going)\b")
_FILLER = re.compile(
    r"\b(?:yes|yeah|yep|yup|yea|okay|ok|sure|alright|please|pls|thanks|thank you|thx|cheers|just|now|then|so|well|and|i|we|"
    r"think|guess|let us|to me|for me|for us|absolutely|definitely|exactly|honestly|as planned|to the next step|"
    rf"with (?:the|this|that) plan|{_GOOD})\b")


# Writes a reply in lower case without punctuation and short forms such as "that's".
def _plain(text: str) -> str:
    words = " ".join(re.sub(r"[^\w\s]", " ", re.sub(r"['’]", "", text.casefold())).split())
    for short, full in (("thats", "that is"), ("its", "it is"), ("im", "i am"), ("lets", "let us"), ("everythings", "everything is"),
                        ("alls", "all is"), ("were happy", "we are happy")):
        words = re.sub(rf"\b{short}\b", full, words)
    return words


# Takes the phrases that accept the plan out of a reply. What is left may hold a doubt, a condition
# or a change.
def without_acceptance(text: str) -> str:
    words = _plain(text)
    keeps = _KEEPS.search(words) is not None
    for pattern in (_KEEPS, _PRAISES, _GOES_ON):
        words = pattern.sub(" ", words)
    if keeps:
        words = re.sub(r"^\s*(?:no|nope|nah)\b", " ", words)
    return " ".join(words.split())


# Tells how a reply accepts the plan: "keep" for no changes, "praise" for approval and "goOn" for
# continuing. A question or any other content, such as "but make it cheaper", gives None.
def plan_acceptance(text: str) -> str | None:
    if "?" in text or len(text.split()) > 25 or _FILLER.sub(" ", without_acceptance(text)).strip():
        return None
    words = _plain(text)
    return next((kind for kind, pattern in (("keep", _KEEPS), ("praise", _PRAISES), ("goOn", _GOES_ON))
                 if pattern.search(words)), None)
