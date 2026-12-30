"""Refuses requests that are too large before they fill the memory."""

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAXIMUM_REQUEST_BYTES = 4 * 1024 * 1024
_TOO_LARGE = "This request is too large."


class RequestSizeLimit:
    """The largest real request is the weather from the phone with less than 2 MB."""
    # Keeps the application that handles the requests which are small enough.
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    # Checks the announced size first and counts what really arrives, because the announcement can
    # be missing or wrong.
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        announced = dict(scope["headers"]).get(b"content-length", b"")
        if announced.isdigit() and int(announced) > MAXIMUM_REQUEST_BYTES:
            await JSONResponse({"detail": _TOO_LARGE}, status_code=413)(scope, receive, send)
            return
        received = 0

        # Passes the body on in parts and stops as soon as it is too long.
        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAXIMUM_REQUEST_BYTES:
                raise HTTPException(status_code=413, detail=_TOO_LARGE)
            return message

        await self.app(scope, limited_receive, send)
