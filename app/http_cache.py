"""HTTP caching policy for the API.

Every /api/... response is live, signed-in data (the virtual site advances on each read), so none of it may be
stored or replayed by a client cache. Without a Cache-Control header, iOS URLCache stored GET responses and later
answered from that copy, so the Decisions screen showed an earlier virtual time. A route that sets its own
Cache-Control keeps it.
"""

from __future__ import annotations


class NoStoreAPIResponses:
    """Pure ASGI middleware (works with streaming responses): adds ``Cache-Control: no-store`` to /api responses."""

    def __init__(self, app, prefix: str = "/api/"):
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith(self.prefix):
            await self.app(scope, receive, send)
            return

        async def send_with_policy(message):
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                if not any(name.lower() == b"cache-control" for name, _ in headers):
                    headers.append((b"cache-control", b"no-store"))
                    message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_policy)
