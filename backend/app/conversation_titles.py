"""Name a new conversation once, beside the reply rather than before it."""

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


def needs_title(chat: dict) -> bool:
    """Whether nobody has named this chat. Absent flags mark older chats, which keep their titles."""
    return (chat.get("titleAutomaticallyAssigned") is False and chat.get("titleManuallyRenamed") is False
            and str(chat.get("title", "")).strip().casefold() in _PLACEHOLDERS)


def clean_title(text: str) -> str:
    """Title Case words without emojis, quotation marks or stray punctuation."""
    text = unicodedata.normalize("NFC", text).replace("&", " and ").replace("’", "'")
    kept = []
    for index, character in enumerate(text):
        before, after = text[index - 1:index], text[index + 1:index + 2]
        inside = (character in "'-" and before.isalnum() and after.isalnum()
                  or character in ".,:/" and before.isdigit() and after.isdigit()
                  # Sinhala joins letters with this mark. Emojis use it too.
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


def valid_title(text: str) -> str | None:
    title = clean_title(text)
    return title if MINIMUM_TITLE_WORDS <= len(title.split()) <= MAXIMUM_TITLE_WORDS and len(title) <= 100 else None


def start_chat_title(state, request) -> None:
    """Begin naming the chat without making the reply wait."""
    key = (state.uid, request.chat_id)
    if (request.operation is not ConversationTurnOperation.SEND_MESSAGE or key in _running
            or not needs_title(state.chat_data)):
        return
    task = asyncio.create_task(_assign_title(state, request))
    _running[key] = task
    task.add_done_callback(lambda _: _running.pop(key, None))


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
    # The chat keeps "New Chat", and the next message tries again.
