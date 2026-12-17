import re

from conftest import OWNER


def test_one_owner_then_closed(w):
    assert w.http.get("/api/v1/auth/state").json()["needs_owner"] is False
    r = w.http.post("/api/v1/auth/register", json={**OWNER, "email": "second@example.com"})
    assert r.status_code == 403


def test_registration_can_stay_open(make_world):
    w = make_world(registration="open")
    assert w.http.post("/api/v1/auth/register", json={**OWNER, "email": "second@example.com"}).status_code == 200


def test_login_throttle_and_password_change(w):
    bad = {"email": OWNER["email"], "password": "wrong-password"}
    assert [w.http.post("/api/v1/auth/login", json=bad).status_code for _ in range(6)] == [401] * 5 + [429]
    assert w.post("/auth/password", {"current": "nope-nope-nope", "new": "another-long-one"}, ok=False).status_code in (401, 403, 422)
    new = w.post("/auth/password", {"current": OWNER["password"], "new": "another-long-one"})["token"]
    assert w.get("/auth/me", ok=False).status_code == 401          # the old session is gone
    assert w.get("/auth/me", token=new)["user"]["email"] == OWNER["email"]


def test_cookie_writes_need_the_header(w):
    r = w.http.post("/api/v1/auth/login", json={k: OWNER[k] for k in ("email", "password")})
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    c = {"Cookie": cookie.split(";")[0]}
    assert w.http.patch("/api/v1/auth/me", json={"name": "X"}, headers=c).status_code == 403
    assert w.http.patch("/api/v1/auth/me", json={"name": "X"}, headers={**c, "X-Refgrove": "1"}).status_code == 200
    assert w.http.get("/api/v1/auth/me", headers=c).json()["user"]["name"] == "X"
    w.http.cookies.clear()


def test_every_route_checks_who_is_asking(w):
    """Walks the whole API with no key, a read key and an add key."""
    read, add = w.key("read"), w.key("add")
    public = {"/api/v1/health", "/api/v1/auth/state", "/api/v1/auth/login", "/api/v1/auth/register"}
    signed = {"/api/v1/papers/{pid}/pdf", "/api/v1/papers/{pid}/cover", "/api/v1/files/{fid}/pdf"}
    seen = 0
    for path, methods in w.app.openapi()["paths"].items():
        for method in methods:
            m, url = method.upper(), re.sub(r"\{[^}]+\}", "1", path)
            if not path.startswith("/api/v1") or path in public:
                continue
            seen += 1
            assert w.http.request(m, url, json={}).status_code == 401, (m, path)
            if path.endswith("/events"):
                continue
            a = w.call(m, url, ok=False, token=add, json={})
            if (m, path) in {("POST", "/api/v1/papers"), ("POST", "/api/v1/papers/known"), ("GET", "/api/v1/auth/me")}:
                assert a.status_code != 403, (m, path)
            else:
                assert a.status_code == (401 if path in signed else 403), (m, path, a.status_code)
            if m != "GET" and path not in ("/api/v1/ask", "/api/v1/map/locate"):
                assert w.call(m, url, ok=False, token=read, json={}).status_code == 403, (m, path)
    assert seen > 55


def test_keys_cannot_manage_keys(w):
    full = w.key("full")
    for path in ("/keys", "/auth/sessions"):
        assert w.get(path, ok=False, token=full).status_code == 403
    assert w.post("/auth/password", {"current": "x", "new": "y"}, ok=False, token=full).status_code == 403
    kid = w.get("/keys")["keys"][0]["id"]
    w.delete(f"/keys/{kid}")
    assert w.get("/papers", ok=False, token=full).status_code == 401


def test_signed_links(w):
    pid = w.add("Signed Links for Moss: An Example")
    p = w.get(f"/papers/{pid}")["paper"]
    for url, mime in ((p["pdf_url"], "application/pdf"), (p["cover_url"], "image/webp")):
        r = w.http.get(url)
        assert r.status_code == 200 and r.headers["content-type"] == mime
        assert w.http.get(url.split("?")[0]).status_code == 401
        assert w.http.get(url[:-4] + "beef").status_code == 401
    part = w.http.get(p["pdf_url"], headers={"Range": "bytes=0-7"})
    assert part.status_code == 206 and part.content.startswith(b"%PDF-1.4") and len(part.content) == 8
    other = w.add("Another Moss Paper for Links")
    assert w.http.get(p["pdf_url"].replace(f"/{pid}/", f"/{other}/")).status_code == 401
    w.post("/auth/logout-all")
    assert w.http.get(p["pdf_url"]).status_code == 401
