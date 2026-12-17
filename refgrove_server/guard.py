"""Turns bad requests away before their bodies are read: sign-in and the CSRF header (`X-Refgrove: 1`) for cookie
writes, token scopes (read keys write nothing but questions and map lookups; add keys only add papers) and body caps."""

from __future__ import annotations

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .deps import ADD_ROUTES, COOKIE, CSRF_HEADER, READ_POSTS

MB = 1 << 20
OPEN = ("/api/v1/auth/login", "/api/v1/auth/register")
WRITES = ("POST", "PUT", "PATCH", "DELETE")
UPLOAD = "/api/v1/papers"


class Guard:
    def __init__(self, app: ASGIApp, fastapi_app) -> None:  # type: ignore[no-untyped-def]
        self.app, self.fastapi_app = app, fastapi_app

    def cap(self, path: str, method: str) -> int:
        if method == "POST" and path == UPLOAD:
            return 4096 * MB                       # per file limits are checked while streaming
        return 4 * MB

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/v1/"):
            no = self.refuse(Request(scope))
            if no:
                await no(scope, receive, send)
                return
            if scope["method"] in WRITES:
                receive = self.counted(receive, self.cap(scope["path"], scope["method"]))
        await self.app(scope, receive, send)

    @staticmethod
    def counted(receive: Receive, limit: int) -> Receive:
        """Ends the request once more than `limit` bytes arrive (a chunked body has no Content-Length to check)."""
        got = 0

        async def inner():  # type: ignore[no-untyped-def]
            nonlocal got
            msg = await receive()
            got += len(msg.get("body") or b"")
            if got > limit + MB:
                raise HTTPException(413, f"That's larger than {max(1, limit // MB)} MB.")
            return msg
        return inner

    def refuse(self, r: Request) -> JSONResponse | None:
        def say(status: int, detail: str) -> JSONResponse:
            return JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})

        path = r.url.path.rstrip("/") or "/"
        write = r.method in WRITES
        h = r.headers.get("authorization", "")
        bearer = h[7:].strip() if h.lower().startswith("bearer ") else None
        if write and path not in OPEN:
            got = self.fastapi_app.state.auth.check(bearer or r.cookies.get(COOKIE))
            if not got:
                return say(401, "Sign in first.")
            if bearer is None and r.headers.get(CSRF_HEADER) != "1":
                return say(403, "Missing the X-Refgrove: 1 header.")
            tok = got[1]
            if tok["kind"] == "key":
                if tok["scope"] == "read" and path not in READ_POSTS:
                    return say(403, "This API key is read-only.")
                if tok["scope"] == "add" and (r.method, path) not in ADD_ROUTES:
                    return say(403, "This API key can only add papers.")
        if write:
            limit = self.cap(path, r.method)
            length = r.headers.get("content-length")
            if length is not None and (not length.isdigit() or int(length) > limit):
                return say(413, f"That's larger than {max(1, limit // MB)} MB.")
        return None
