"""Names a new chat once, without delaying the reply."""

import asyncio
import logging
import unicodedata

from fastapi.concurrency import run_in_threadpool

from app.conversation_interpreter import get_conversation_interpreter
from app.conversation_models import ConversationTurnOperation

logger = logging.getLogger(__name__)

MINIMUM_TITLE_WORDS, MAXIMUM_TITLE_WORDS = 2, 4
_PLACEHOLDERS = {"", "new chat", "new trip"}
_MINOR_WORDS = {"a", "an", "and", "at", "by", "for", "from", "in", "near", "of", "on", "or", "the", "to", "with"}
_running: dict[tuple[str, str], asyncio.Task] = {}


# Tells whether the chat still has its first name and may be named automatically.
def needs_title(chat: dict) -> bool:
    return (chat.get("titleAutomaticallyAssigned") is False and chat.get("titleManuallyRenamed") is False
            and str(chat.get("title", "")).strip().casefold() in _PLACEHOLDERS)


# Removes symbols and emojis from a title and sets its capital letters. The joining mark stays
# between letters, because Sinhala needs it while emojis use it too.
def clean_title(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("&", " and ").replace("’", "'")
    kept = []
    for index, character in enumerate(text):
        before, after = text[index - 1:index], text[index + 1:index + 2]
        inside = (character in "'-" and before.isalnum() and after.isalnum()
                  or character in ".,:/" and before.isdigit() and after.isdigit()
                  or character == "\u200d" and unicodedata.category(after or " ")[0] == "L")
        if inside or unicodedata.category(character)[0] in "LMN" and character not in "\ufe0e\ufe0f\u20e3":
            kept.append(character)
        else:
            kept.append(" ")
    words = "".join(kept).split()
    return " ".join(
        word.lower() if index and index < len(words) - 1 and word.lower() in _MINOR_WORDS
        else word[0].upper() + word[1:] if word == word.lower() else word
        for index, word in enumerate(words)
    )


# Returns the cleaned title only when it has two to four words.
def valid_title(text: str) -> str | None:
    title = clean_title(text)
    return title if MINIMUM_TITLE_WORDS <= len(title.split()) <= MAXIMUM_TITLE_WORDS and len(title) <= 100 else None


# Starts naming the chat in the background, unless that is already running.
def start_chat_title(state, request) -> None:
    key = (state.uid, request.chat_id)
    if (request.operation is not ConversationTurnOperation.SEND_MESSAGE or key in _running
            or not needs_title(state.chat_data)):
        return
    task = asyncio.create_task(_assign_title(state, request))
    _running[key] = task
    task.add_done_callback(lambda _: _running.pop(key, None))


# Asks for a title and saves it, with one more try. If both fail, the chat keeps "New Chat" and the
# next message tries again.
async def _assign_title(state, request) -> None:
    from app.conversation_store import save_generated_title

    for _ in range(2):
        try:
            suggestion = await get_conversation_interpreter().suggest_chat_title(
                messages=(*state.recent_messages, f"Traveller: {request.text}"))
            if title := valid_title(suggestion or ""):
                saved = await run_in_threadpool(save_generated_title, state.chat_reference, title)
                logger.info("TRIP_LOGIC_TITLE outcome=%s", "saved" if saved else "kept existing")
                return
            logger.warning("TRIP_LOGIC_TITLE outcome=no usable title")
        except Exception as error:
            logger.warning("TRIP_LOGIC_TITLE outcome=%s", type(error).__name__)
