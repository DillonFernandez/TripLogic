"""Reuses outgoing connections so lookups skip repeated secure handshakes."""

import asyncio
from weakref import WeakKeyDictionary

import httpx

# Travellers pause between messages for longer than the five second default.
CONNECTION_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=60)


class _SharedTransport(httpx.AsyncBaseTransport):
    """Keeps one pool for each event loop, so it outlives the short-lived clients
    that use it.
    """
    def __init__(self) -> None:
        self._pools: WeakKeyDictionary = WeakKeyDictionary()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        loop = asyncio.get_running_loop()
        if (pool := self._pools.get(loop)) is None:
            pool = self._pools[loop] = httpx.AsyncHTTPTransport(limits=CONNECTION_LIMITS)
        return await pool.handle_async_request(request)

    async def aclose(self) -> None:
        """Clients close their transport when they finish. The pool stays open."""


shared_transport = _SharedTransport()
