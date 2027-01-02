"""Permanently deletes the signed-in traveller's account and data."""

import logging
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from firebase_admin import auth

from app.auth import get_current_user
from app.conversation_store import _pages_reference, delete_collections
from app.firebase import firebase_app, firestore_db
from app.shared_choice_store import save_answer

router = APIRouter(prefix="/account")
Owner = Annotated[dict[str, Any], Depends(get_current_user)]

RECENT_SIGN_IN_SECONDS = 300


# Deletes everything stored for the account and then the account itself. The app asks for the
# password just before, so an old sign-in is refused. Saved recommendation pages live outside the
# user's own documents and are deleted again at the end, because a message that was still running
# may have saved new ones. Shared choices go first, while their random code is still known. The
# sign-in goes last so a failure can be retried.
@router.post("/delete")
def delete_account(user: Owner):
    uid = user["uid"]
    if time.time() - user.get("auth_time", 0) > RECENT_SIGN_IN_SECONDS:
        raise HTTPException(403, "Enter your password again to delete your account.")
    try:
        account = firestore_db.collection("users").document(uid)
        save_answer(firestore_db, uid, False)
        pages = [_pages_reference(uid, chat.id) for chat in account.collection("chats").list_documents()]
        for page in pages:
            page.delete()
        delete_collections(account)
        account.delete()
        for page in pages:
            page.delete()
        auth.delete_user(uid, app=firebase_app)
    except auth.UserNotFoundError:
        pass
    except Exception as error:
        logging.getLogger(__name__).exception("Account deletion failed")
        raise HTTPException(503, "Your account could not be deleted. Please try again.") from error
    return {"deleted": True}
