from __future__ import annotations

from urllib.parse import urlsplit

from starlette.responses import JSONResponse

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


class BodySizeLimitMiddleware:
    """Reject oversized request bodies on the ingest API before parsing JSON."""

    def __init__(self, app, *, max_bytes: int, prefix: str = "/api/"):
        self.app = app
        self.max_bytes = max_bytes
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or not scope["path"].startswith(self.prefix)
            or scope["method"] not in ("POST", "PUT", "PATCH")
        ):
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        declared = headers.get("content-length")
        if declared:
            try:
                if int(declared) > self.max_bytes:
                    await self._reject(scope, receive, send)
                    return
            except ValueError:
                pass

        chunks: list[bytes] = []
        total = 0
        more_body = True
        while more_body:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_bytes:
                await self._reject(scope, receive, send)
                return
            chunks.append(chunk)
            more_body = message.get("more_body", False)

        body = b"".join(chunks)
        pending = True

        async def replay():
            nonlocal pending
            if pending:
                pending = False
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, replay, send)

    async def _reject(self, scope, receive, send):
        response = JSONResponse(
            {"detail": f"Request body exceeds the size limit ({self.max_bytes} bytes)"},
            status_code=413,
        )
        await response(scope, receive, send)


class SameOriginMiddleware:
    """Reject cross-origin browser mutations for the non-API web routes."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or scope["method"] in _SAFE_METHODS
            or scope["path"].startswith("/api/")
        ):
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        source = headers.get("origin") or headers.get("referer")
        if source:
            parsed = urlsplit(source)
            host = headers.get("host", "")
            scheme = scope.get("scheme", "http")
            if (
                parsed.scheme.lower() != scheme.lower()
                or not parsed.netloc
                or parsed.netloc.lower() != host.lower()
            ):
                response = JSONResponse({"detail": "Cross-origin request rejected"}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
