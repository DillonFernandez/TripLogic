"""Verifies the Firebase sign-in token sent with each request."""

import logging
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth, exceptions
from google.auth.exceptions import GoogleAuthError

from app.firebase import firebase_app

bearer_security = HTTPBearer(
    bearerFormat="Firebase ID token",
    auto_error=False,
)


# Creates the error for a request without a valid sign-in.
def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


# Checks the sign-in token and returns its data. The revocation check calls Google, so it runs
# in a thread and does not hold up other requests. Ten seconds of tolerance cover a clock
# slightly behind Google's. Access is also refused while Google cannot be reached, but as a
# passing fault, because signing in again would not help.
async def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_security),
    ],
) -> dict[str, Any]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Missing authentication token.")

    try:
        decoded_token = await run_in_threadpool(
            auth.verify_id_token,
            credentials.credentials,
            app=firebase_app,
            check_revoked=True,
            clock_skew_seconds=10,
        )

    except auth.ExpiredIdTokenError as error:
        raise _unauthorized("Authentication token has expired.") from error

    except auth.RevokedIdTokenError as error:
        raise _unauthorized("Authentication token has been revoked.") from error

    except auth.UserDisabledError as error:
        raise _unauthorized("This user account has been disabled.") from error

    except auth.InvalidIdTokenError as error:
        # The text after the first colon can repeat the token, so it stays out of the log.
        logging.getLogger(__name__).warning("Rejected ID token: %s", str(error).partition(":")[0])
        raise _unauthorized("Invalid authentication token.") from error

    except auth.UserNotFoundError as error:
        raise _unauthorized("Unable to verify authentication token.") from error

    except (exceptions.FirebaseError, GoogleAuthError) as error:
        logging.getLogger(__name__).warning("Sign-in check unavailable: %s", type(error).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Your sign-in could not be checked right now. Please try again.",
        ) from error

    except Exception as error:
        logging.getLogger(__name__).warning("Sign-in check failed: %s", type(error).__name__)
        raise _unauthorized("Unable to verify authentication token.") from error

    uid = decoded_token.get("uid")

    if not isinstance(uid, str) or not uid:
        raise _unauthorized("Authentication token does not contain a user ID.")

    return decoded_token
