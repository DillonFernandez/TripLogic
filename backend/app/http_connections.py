"""Reuses outgoing connections so lookups skip repeated secure handshakes."""

import asyncio
from collections.abc import Awaitable, Callable
from random import uniform
from weakref import WeakKeyDictionary

import httpx

CONNECTION_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=60)


class _SharedTransport(httpx.AsyncBaseTransport):
    """Keeps one pool for each event loop, so it outlives the short-lived clients
    that use it.
    """
    # Prepares an empty list of connection pools. They end together with their event loop.
    def __init__(self) -> None:
        self._pools: WeakKeyDictionary = WeakKeyDictionary()

    # Sends a request through the pool of the running event loop, because connections cannot be
    # shared between loops.
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        loop = asyncio.get_running_loop()
        if (pool := self._pools.get(loop)) is None:
            pool = self._pools[loop] = httpx.AsyncHTTPTransport(limits=CONNECTION_LIMITS)
        return await pool.handle_async_request(request)

    # Leaves the pool open. Clients close their transport when they finish, but the connections
    # are needed again.
    async def aclose(self) -> None:
        """Clients close their transport when they finish. The pool stays open."""


shared_transport = _SharedTransport()


# Sends a lookup and tries once more after a short pause when the connection fails or the service has
# a brief fault. Both tries share one time limit. Lookups change nothing, so repeating one is safe.
async def send_lookup(send: Callable[[], Awaitable[httpx.Response]], *, seconds: float) -> httpx.Response:
    try:
        async with asyncio.timeout(seconds):
            try:
                response = await send()
                if response.status_code not in {502, 503, 504}:
                    return response
            except httpx.TransportError:
                pass
            await asyncio.sleep(uniform(0.2, 0.5))
            return await send()
    except TimeoutError as error:
        raise httpx.ReadTimeout("The service did not answer in time.") from error
