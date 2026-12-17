"""Auth routes: registration, login, sessions, password, and scoped API keys."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from . import __version__
from .auth import MIN_PASSWORD
from .core import Core
from .db import NotFound, iso
from .deps import COOKIE, Ctx, any_token, current, need_full, need_session

router = APIRouter(prefix="/api/v1")


def _core(r: Request) -> Core:
    return r.app.state.core


def _set_cookie(resp: Response, token: str, days: int, request: Request) -> None:
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(COOKIE, token, max_age=days * 86400, httponly=True, samesite="lax", secure=secure, path="/")


class RegisterIn(BaseModel):
    email: str
    password: str
    name: str | None = None


class LoginIn(BaseModel):
    email: str
    password: str
    device: str | None = None


class MeIn(BaseModel):
    name: str


class PasswordIn(BaseModel):
    current: str
    new: str


class KeyIn(BaseModel):
    name: str
    scope: str = "full"


@router.get("/auth/state")
def auth_state(request: Request) -> dict[str, Any]:
    auth = _core(request).auth
    return {
        "needs_owner": not auth.has_users(),
        "registration": auth.registration,
        "password_min": MIN_PASSWORD,
        "version": __version__,
    }


@router.post("/auth/register")
def register(body: RegisterIn, request: Request, response: Response) -> dict[str, Any]:
    core = _core(request)
    user = core.auth.register(body.email, body.password, body.name or "")
    raw, _ = core.auth.issue(user["id"], "session", "Browser")
    _set_cookie(response, raw, core.settings.session_days, request)
    return {"token": raw, "user": core.auth.user_out(user)}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    core = _core(request)
    user = core.auth.login(body.email, body.password)
    raw, _ = core.auth.issue(user["id"], "session", body.device or "Browser")
    _set_cookie(response, raw, core.settings.session_days, request)
    return {"token": raw, "user": core.auth.user_out(user)}


@router.post("/auth/logout")
def logout(request: Request, response: Response, ctx: Ctx = Depends(current)) -> dict[str, Any]:
    if ctx.is_session:
        _core(request).auth.revoke(ctx.uid, ctx.token["id"], "session")
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/auth/logout-all")
def logout_all(request: Request, response: Response, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    _core(request).auth.revoke_all(ctx.uid)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request, ctx: Ctx = Depends(any_token)) -> dict[str, Any]:
    return {"user": _core(request).auth.user_out(ctx.user)}


@router.patch("/auth/me")
def patch_me(body: MeIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    u = _core(request).auth.rename(ctx.uid, body.name)
    return {"user": _core(request).auth.user_out(u)}


@router.post("/auth/password")
def change_password(body: PasswordIn, request: Request, response: Response,
                    ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    core = _core(request)
    core.auth.change_password(ctx.uid, body.current, body.new, keep_token=None)
    raw, _ = core.auth.issue(ctx.uid, "session", ctx.token.get("name") or "Browser")
    _set_cookie(response, raw, core.settings.session_days, request)
    return {"token": raw}


@router.get("/auth/sessions")
def list_sessions(request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    rows = _core(request).auth.sessions(ctx.uid)
    return {
        "sessions": [
            {
                "id": s["id"],
                "name": s["name"],
                "created_at": iso(s["created_at"]),
                "last_used_at": iso(s["last_used_at"]),
                "current": s["id"] == ctx.token["id"],
            }
            for s in rows
        ]
    }


@router.delete("/auth/sessions/{sid}")
def delete_session(sid: int, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    if not _core(request).auth.revoke(ctx.uid, sid, "session"):
        raise NotFound("No such session.")
    return {"ok": True}


@router.get("/keys")
def list_keys(request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    auth = _core(request).auth
    return {"keys": [auth.key_out(k) for k in auth.keys(ctx.uid)]}


@router.post("/keys")
def create_key(body: KeyIn, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    auth = _core(request).auth
    raw, row = auth.issue(ctx.uid, "key", body.name, body.scope)
    return {"key": auth.key_out(row), "token": raw}


@router.delete("/keys/{kid}")
def delete_key(kid: int, request: Request, ctx: Ctx = Depends(need_session)) -> dict[str, Any]:
    if not _core(request).auth.revoke(ctx.uid, kid, "key"):
        raise NotFound("No such key.")
    return {"ok": True}
