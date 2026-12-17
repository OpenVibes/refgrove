import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent))
from fakes import FakeServices  # noqa: E402

from refgrove_server.app import create_app  # noqa: E402
from refgrove_server.config import Settings  # noqa: E402

OWNER = {"email": "owner@example.com", "password": "a-long-password", "name": "Owner"}


class World:
    """One server with a signed-in owner and helpers to put papers in."""

    def __init__(self, tmp, **kw):
        self.settings = Settings(data=tmp / "data", store_dir=tmp / "storage", run_background=False, inbox_stable_s=0, retry_s=0, **kw)
        self.svc = FakeServices(self.settings)
        self.app = create_app(self.settings, svc=self.svc)
        self.core = self.app.state.core
        self.http = TestClient(self.app)
        self.token = self.http.post("/api/v1/auth/register", json=OWNER).json()["token"]
        self.http.cookies.clear()
        self.h = {"Authorization": f"Bearer {self.token}"}

    def call(self, method, path, ok=True, token=None, **kw):
        headers = {"Authorization": f"Bearer {token or self.token}", **kw.pop("headers", {})}
        r = self.http.request(method, path if path.startswith("/") and path.startswith(("/api", "/mcp")) else "/api/v1" + path, headers=headers, **kw)
        if ok:
            assert r.status_code < 300, f"{method} {path}: {r.status_code} {r.text[:300]}"
            return r.json() if "json" in r.headers.get("content-type", "") else r
        return r

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, json=None, **kw):
        return self.call("POST", path, json=json, **kw)

    def patch(self, path, json, **kw):
        return self.call("PATCH", path, json=json, **kw)

    def delete(self, path, **kw):
        return self.call("DELETE", path, **kw)

    def add(self, title, theme="moss", drain=True, name=None, origin=None, token=None, **kw):
        data = self.svc.make(title, theme, **kw)
        form = {"origin": origin} if origin else None
        r = self.call("POST", "/papers", files=[("file", (name or f"{title[:12]}.pdf", data, "application/pdf"))], data=form, token=token)
        if drain:
            self.core.pipeline.drain()
        return r["jobs"][0]["paper_id"]

    def key(self, scope):
        return self.post("/keys", {"name": f"{scope} key", "scope": scope})["token"]

    def library(self):
        """Nine papers in three themes with citations between them, grouped and placed."""
        ids = {}
        for theme in ("moss", "tide", "bells"):
            first = f"{theme.title()} Foundations: An Example Study"
            ids[theme] = [self.add(first, theme, year=2019, salt=theme)]
            for i in (2, 3):
                ids[theme].append(self.add(f"{theme.title()} Study Number {i} of Many Examples", theme, year=2019 + i, authors=(f"Cy Writer{i}",),
                                           refs=[{"title": first, "authors": ["Ada Example"], "year": 2019},
                                                 {"title": "An Outside Work Everybody Cites Often", "authors": ["Zed Other"], "year": 2015, "doi": "10.5555/out.1" if i == 2 else None}]))
        self.core.pipeline.run_regroup()
        return ids


@pytest.fixture
def make_world(tmp_path):
    made = []

    def make(**kw):
        w = World(tmp_path / f"w{len(made)}", **kw)
        made.append(w)
        return w
    return make


@pytest.fixture
def w(make_world):
    return make_world()
