"""Accounts, passwords, sessions, API keys, sign-in throttling and signed URLs.

The first account is the owner; later ones can join only when REFGROVE_REGISTRATION=open (everyone shares the one
library). Sessions (`rgs_…`) last 30 days and slide; keys (`rgk_…`) are full, read or add (the gatherer's).
Passwords use scrypt; tokens are stored as SHA-256 hashes only.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

from .db import DB, Conflict, Forbidden, Invalid, NotFound, TooMany, Unauthorized, iso

SESSION_PREFIX = "rgs_"
KEY_PREFIX = "rgk_"
MIN_PASSWORD = 10
SCOPES = ("full", "read", "add")
SIGN_WINDOW = 86400


def _h(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)
    return f"scrypt$32768$8$1${salt.hex()}${dk.hex()}"


def verify_password(stored: str | None, password: str) -> bool:
    try:
        algo, n, r, p, salt, dk = (stored or "").split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p),
                             maxmem=64 * 1024 * 1024, dklen=len(bytes.fromhex(dk)))
        return hmac.compare_digest(got, bytes.fromhex(dk))
    except (ValueError, TypeError):
        return False


NOBODY = hash_password(secrets.token_hex(16))


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1] or " " in email or len(email) > 320:
        raise Invalid("Enter a valid email address.")
    return email


def check_password_rules(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise Invalid(f"Use at least {MIN_PASSWORD} characters for the password.")
    if len(password) > 256:
        raise Invalid("That password is too long.")


class Throttle:
    """At most `limit` failures per key in `window` seconds."""

    def __init__(self, limit: int = 5, window: float = 600) -> None:
        self.limit, self.window = limit, window
        self.fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        with self._lock:
            t = time.time()
            self.fails[key] = [x for x in self.fails.get(key, []) if t - x < self.window]
            if len(self.fails[key]) >= self.limit:
                raise TooMany("Too many wrong attempts. Wait 10 minutes and try again.")

    def fail(self, key: str) -> None:
        with self._lock:
            self.fails.setdefault(key, []).append(time.time())

    def reset(self, key: str) -> None:
        with self._lock:
            self.fails.pop(key, None)


class Auth:
    def __init__(self, db: DB, registration: str = "closed", session_days: int = 30):
        self.db = db
        self.registration = registration if registration in ("closed", "open") else "closed"
        self.session_days = session_days
        self.throttle = Throttle(limit=5, window=600)
        self._touch: dict[int, float] = {}
        secret = db.meta("secret")
        if not secret:
            secret = secrets.token_hex(32)
            db.set_meta("secret", secret)
        self.secret = bytes.fromhex(secret)

    # ------------------------------------------------------------------ users

    @staticmethod
    def user_out(u: dict[str, Any]) -> dict[str, Any]:
        return {"id": u["id"], "email": u["email"], "name": u.get("name") or u["email"].split("@")[0],
                "created_at": iso(u["created_at"])}

    def has_users(self) -> bool:
        return bool(self.db.val("SELECT COUNT(*) FROM users", default=0))

    def get_user(self, user_id: int) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        if not u:
            raise NotFound("No such account.")
        return u

    def find_user(self, email: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM users WHERE email=?", ((email or "").strip().lower(),))

    def register(self, email: str, password: str, name: str = "") -> dict[str, Any]:
        email = normalize_email(email)
        check_password_rules(password)
        with self.db.tx():
            if self.has_users() and self.registration != "open":
                raise Forbidden("Sign-up is closed on this server.")
            if self.find_user(email):
                raise Conflict("An account with this email already exists.")
            uid = self.db.x("INSERT INTO users(email, name, password, created_at) VALUES(?,?,?,?)",
                            (email, (name or "").strip()[:80], hash_password(password), time.time())).lastrowid
        return self.get_user(uid)

    def login(self, email: str, password: str) -> dict[str, Any]:
        email = (email or "").strip().lower()
        self.throttle.check(email)
        u = self.find_user(email)
        # an unknown email costs the same time as a wrong password, so it doesn't give away who has an account
        right = verify_password(u["password"] if u else NOBODY, password or "")
        if u is None or not right:
            self.throttle.fail(email)
            raise Unauthorized("Wrong email or password.")
        self.throttle.reset(email)
        return u

    def _bump_epoch(self) -> None:
        self.db.bump("epoch")

    def set_password(self, user_id: int, new_password: str, keep_token: int | None = None) -> None:
        check_password_rules(new_password)
        with self.db.tx():
            self.db.x("UPDATE users SET password=? WHERE id=?", (hash_password(new_password), user_id))
            self.db.x("DELETE FROM tokens WHERE user_id=? AND kind='session' AND id IS NOT ?", (user_id, keep_token))
            self._bump_epoch()

    def change_password(self, user_id: int, current: str, new_password: str, keep_token: int | None) -> None:
        u = self.get_user(user_id)
        self.throttle.check(f"pw:{user_id}")
        if not verify_password(u.get("password"), current or ""):
            self.throttle.fail(f"pw:{user_id}")
            raise Unauthorized("Your current password isn't right.")
        self.throttle.reset(f"pw:{user_id}")
        self.set_password(user_id, new_password, keep_token)

    def rename(self, user_id: int, name: str) -> dict[str, Any]:
        self.db.x("UPDATE users SET name=? WHERE id=?", ((name or "").strip()[:80], user_id))
        return self.get_user(user_id)

    # ------------------------------------------------------------------ tokens

    def issue(self, user_id: int, kind: str, name: str = "", scope: str = "full") -> tuple[str, dict[str, Any]]:
        if scope not in SCOPES or (kind == "session" and scope != "full"):
            raise Invalid("scope must be full, read or add.")
        raw = (SESSION_PREFIX if kind == "session" else KEY_PREFIX) + secrets.token_urlsafe(32)
        t = time.time()
        row = {"user_id": user_id, "kind": kind,
               "name": (name or ("Browser" if kind == "session" else "API key")).strip()[:80],
               "prefix": raw[:8], "hash": _h(raw), "scope": scope, "created_at": t,
               "last_used_at": t if kind == "session" else None,
               "expires_at": t + self.session_days * 86400 if kind == "session" else None}
        row["id"] = self.db.x(
            "INSERT INTO tokens(user_id,kind,name,prefix,hash,scope,created_at,last_used_at,expires_at) "
            "VALUES(:user_id,:kind,:name,:prefix,:hash,:scope,:created_at,:last_used_at,:expires_at)", row).lastrowid
        return raw, row

    def check(self, raw: str | None) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """(user, token) for a valid session or key, else None. Sessions slide."""
        if not raw or not raw.startswith((SESSION_PREFIX, KEY_PREFIX)):
            return None
        t = self.db.one("SELECT * FROM tokens WHERE hash=?", (_h(raw),))
        if not t:
            return None
        n = time.time()
        if t["expires_at"] and n > t["expires_at"]:
            self.db.x("DELETE FROM tokens WHERE id=?", (t["id"],))
            return None
        u = self.db.one("SELECT * FROM users WHERE id=?", (t["user_id"],))
        if not u:
            return None
        if n - self._touch.get(t["id"], 0) > 120:
            self._touch[t["id"]] = n
            exp = n + self.session_days * 86400 if t["kind"] == "session" else None
            self.db.x("UPDATE tokens SET last_used_at=?, expires_at=COALESCE(?, expires_at) WHERE id=?", (n, exp, t["id"]))
            self.db.x("UPDATE users SET last_seen_at=? WHERE id=?", (n, u["id"]))
        return u, t

    def revoke(self, user_id: int, token_id: int, kind: str) -> bool:
        return self.db.x("DELETE FROM tokens WHERE id=? AND user_id=? AND kind=?", (token_id, user_id, kind)).rowcount > 0

    def revoke_all(self, user_id: int) -> int:
        """Every session and key of the account; signed links die too."""
        with self.db.tx():
            self._bump_epoch()
            return self.db.x("DELETE FROM tokens WHERE user_id=?", (user_id,)).rowcount

    def keys(self, user_id: int) -> list[dict[str, Any]]:
        return self.db.q("SELECT * FROM tokens WHERE user_id=? AND kind='key' ORDER BY created_at", (user_id,))

    def sessions(self, user_id: int) -> list[dict[str, Any]]:
        return self.db.q("SELECT * FROM tokens WHERE user_id=? AND kind='session' ORDER BY last_used_at DESC", (user_id,))

    @staticmethod
    def key_out(t: dict[str, Any]) -> dict[str, Any]:
        return {"id": t["id"], "name": t["name"], "scope": t["scope"], "prefix": t["prefix"],
                "created_at": iso(t["created_at"]), "last_used_at": iso(t["last_used_at"])}

    # ------------------------------------------------------------------ signed URLs

    def sign(self, resource: str, v: str, exp: int) -> str:
        epoch = self.db.meta("epoch", 0)
        msg = f"{resource}|{v}|{exp}|{epoch}".encode()
        return hmac.new(self.secret, msg, hashlib.sha256).hexdigest()[:32]

    def signed(self, resource: str, v: str | int | None) -> str:
        """`resource` plus `v=&exp=&sig=`; stable inside a day so browsers can cache it, valid at least a day."""
        exp = (int(time.time() // SIGN_WINDOW) + 2) * SIGN_WINDOW
        v = str(v or "0")
        sep = "&" if "?" in resource else "?"
        return f"{resource}{sep}v={v}&exp={exp}&sig={self.sign(resource, v, exp)}"

    def sig_ok(self, resource: str, v: str, exp: str, sig: str) -> bool:
        try:
            e = int(exp)
        except (TypeError, ValueError):
            return False
        return e > time.time() and hmac.compare_digest(self.sign(resource, v or "0", e), sig or "")
