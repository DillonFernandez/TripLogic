"""Permanently deletes the signed-in traveller's account and data."""

import logging
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from firebase_admin import auth, exceptions
from google.api_core.exceptions import GoogleAPICallError

from app.auth import get_current_user
from app.conversation_store import _pages_reference
from app.firebase import firebase_app, firestore_db

router = APIRouter(prefix="/account")
Owner = Annotated[dict[str, Any], Depends(get_current_user)]

RECENT_SIGN_IN_SECONDS = 300


# Deletes everything stored for the account and then the account itself. The app asks for the
# password just before, so an old sign-in is refused. Saved recommendation pages live outside the
# user's own documents, and the sign-in goes last so a failure can be retried.
@router.post("/delete")
def delete_account(user: Owner):
    uid = user["uid"]
    if time.time() - user.get("auth_time", 0) > RECENT_SIGN_IN_SECONDS:
        raise HTTPException(403, "Enter your password again to delete your account.")
    try:
        account = firestore_db.collection("users").document(uid)
        for chat in account.collection("chats").list_documents():
            _pages_reference(uid, chat.id).delete()
        firestore_db.recursive_delete(account)
        auth.delete_user(uid, app=firebase_app)
    except auth.UserNotFoundError:
        pass
    except (GoogleAPICallError, exceptions.FirebaseError) as error:
        logging.getLogger(__name__).exception("Account deletion failed")
        raise HTTPException(503, "Your account could not be deleted. Please try again.") from error
    return {"deleted": True}
