"""Runs Firestore transactions and reports the real database error when one fails."""

from collections.abc import Callable
from functools import wraps
from typing import Any

from google.api_core.exceptions import GoogleAPICallError
from google.cloud import firestore


# Turns a function into a transaction. The library hides the database error in a ValueError when it
# gives up or could not start, so the hidden error is raised for the callers that expect it.
def transactional(function: Callable[..., Any]) -> Callable[..., Any]:
    run = firestore.transactional(function)

    # Runs the transaction and brings out a hidden database error.
    @wraps(function)
    def wrapper(transaction: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return run(transaction, *args, **kwargs)
        except ValueError as error:
            hidden = error.__cause__ or error.__context__
            if isinstance(hidden, GoogleAPICallError):
                raise hidden from None
            raise

    return wrapper
