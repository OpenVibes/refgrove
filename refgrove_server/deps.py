"""Request dependencies: who is calling, through what, and what their token allows."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request

from .db import Actor, Forbidden, Unauthorized

COOKIE = "rgs"
CSRF_HEADER = "x-refgrove"
READ_POSTS = ("/api/v1/ask", "/api/v1/map/locate")
ADD_ROUTES = (("POST", "/api/v1/papers"), ("POST", "/api/v1/papers/known"), ("GET", "/api/v1/auth/me"))


@dataclass(frozen=True)
class Ctx:
    user: dict[str, Any]
    token: dict[str, Any]
    via: str = "web"

    @property
    def uid(self) -> int:
        return self.user["id"]

    @property
    def scope(self) -> str:
        return self.token["scope"] if self.token["kind"] == "key" else "full"

    @property
    def is_session(self) -> bool:
        return self.token["kind"] == "session"

    @property
    def actor(self) -> Actor:
        if self.token["kind"] == "key":
            return Actor(self.token["name"] or "API key", "gather" if self.scope == "add" else self.via, "agent")
        return Actor(self.user.get("name") or self.user["email"].split("@")[0], self.via, "me")


def bearer(request: Request) -> tuple[str | None, bool]:
    """(token, came as a cookie)."""
    h = request.headers.get("authorization") or ""
    if h.lower().startswith("bearer "):
        return h[7:].strip(), False
    if request.url.path.endswith("/events") and request.query_params.get("token"):
        return request.query_params["token"], False
    return request.cookies.get(COOKIE), True


def _ctx(request: Request) -> Ctx:
    cached = getattr(request.state, "ctx", None)
    if cached:
        return cached
    raw, cookie = bearer(request)
    got = request.app.state.auth.check(raw)
    if not got:
        raise Unauthorized("Sign in first.")
    request.state.ctx = Ctx(got[0], got[1], "web" if cookie else "api")
    return request.state.ctx


def any_token(request: Request) -> Ctx:
    """Any valid session or key, whatever its scope."""
    return _ctx(request)


def current(request: Request) -> Ctx:
    """Anyone who may read: a session, a full or a read key. Add keys are for the gatherer only."""
    c = _ctx(request)
    if c.scope == "add":
        raise Forbidden("This API key can only add papers.")
    return c


def maybe(request: Request) -> Ctx | None:
    """The caller if signed in (for routes that also take signed links)."""
    try:
        return current(request)
    except (Unauthorized, Forbidden):
        return None


def need_full(request: Request) -> Ctx:
    c = current(request)
    if c.scope != "full":
        raise Forbidden("This API key is read-only.")
    return c


def need_add(request: Request) -> Ctx:
    """May add papers: sessions, full keys and add keys."""
    c = _ctx(request)
    if c.scope == "read":
        raise Forbidden("This API key is read-only.")
    return c


def need_session(request: Request) -> Ctx:
    c = need_full(request)
    if not c.is_session:
        raise Forbidden("Use the app (a signed-in session) for this, not an API key.")
    return c
