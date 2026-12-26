"""The FastAPI app: REST under /api/v1, the web app at /app/, the landing page at /, the gatherer at /gather.py and
MCP at /mcp."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Mount, Route

from . import __version__
from .config import Settings
from .core import Core
from .db import RefError
from .guard import Guard
from .routes_auth import router as auth_router
from .routes_map import router as map_router
from .routes_more import router as more_router
from .routes_papers import router as papers_router
from .timewords import BadTime

WEB = Path(__file__).parent / "web"
HTML_CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "worker-src 'self' blob:; connect-src 'self'; font-src 'self' data:; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
PLACEHOLDER = """<!doctype html><meta charset="utf-8"><title>Refgrove</title>
<body style="font:16px system-ui;margin:12vh auto;max-width:34rem;padding:0 1rem;background:#0D110E;color:#EEF1EA">
<h1>Refgrove</h1><p>The web app isn't in this build. The API is at <a href="/api/docs" style="color:#FF9DB0">/api/docs</a>.</p>"""


class Site(StaticFiles):
    def __init__(self, directory: Path, spa: bool = False) -> None:
        super().__init__(directory=directory, html=True, check_dir=False)
        self.root, self.spa = Path(directory), spa

    async def get_response(self, path: str, scope):  # type: ignore[no-untyped-def]
        if not (self.root / "index.html").is_file():
            return HTMLResponse(PLACEHOLDER)
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code == 404 and self.spa and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            raise


def create_app(settings: Settings | None = None, svc: Any = None, core: Core | None = None) -> FastAPI:
    core = core or Core(settings or Settings.from_env(), svc=svc)
    settings = core.settings

    @asynccontextmanager
    async def lifespan(a: FastAPI) -> AsyncIterator[None]:
        core.bus.bind(asyncio.get_running_loop())
        core.notifier.start()
        if settings.run_background:
            core.pipeline.start()
        async with AsyncExitStack() as stack:
            for srv in a.state.mcp.values():
                await stack.enter_async_context(srv.session_manager.run())
            yield
        if settings.run_background:
            await asyncio.to_thread(core.pipeline.stop)
        await asyncio.to_thread(core.notifier.stop)

    app = FastAPI(title="Refgrove", version=__version__, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json", lifespan=lifespan)
    app.state.core = core
    app.state.settings = settings
    app.state.auth = core.auth

    for router in (auth_router, papers_router, map_router, more_router):
        app.include_router(router)

    from .mcp_tools import create_mcp

    app.state.mcp, mcp_asgi = create_mcp(app)
    for path in ("/mcp", "/mcp/"):
        app.router.routes.append(Route(path, endpoint=mcp_asgi, methods=["GET", "POST", "DELETE"],
                                       include_in_schema=False))

    @app.exception_handler(RefError)
    async def _err(_: Request, e: RefError) -> JSONResponse:
        return JSONResponse(e.body(), status_code=e.status)

    @app.exception_handler(BadTime)
    async def _bad_time(_: Request, e: BadTime) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ())[1:])
        return JSONResponse({"detail": f"{where + ': ' if where else ''}{first.get('msg', 'Invalid request.')}"},
                            status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return JSONResponse({"detail": e.detail if isinstance(e.detail, str) else "Error."},
                            status_code=e.status_code, headers=getattr(e, "headers", None))

    app.add_middleware(Guard, fastapi_app=app)

    @app.middleware("http")
    async def _headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        r = await call_next(request)
        path = request.url.path
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("Referrer-Policy", "no-referrer")
        if not path.startswith("/api/"):
            r.headers.setdefault("Cache-Control", "no-cache")
        if (r.headers.get("content-type") or "").lower().startswith("text/html") and not path.startswith("/api/docs"):
            r.headers.setdefault("Content-Security-Policy", HTML_CSP)
        return r

    @app.get("/api/v1/health")
    def health() -> dict[str, object]:
        return {"app": "refgrove", "version": __version__, "ok": True}

    @app.get("/gather.py", include_in_schema=False)
    def gatherer() -> PlainTextResponse:
        from .gather import gather_source

        return PlainTextResponse(gather_source(), media_type="text/x-python")

    @app.get("/app", include_in_schema=False)
    def app_redirect() -> RedirectResponse:
        return RedirectResponse("/app/")

    app.router.routes.append(Mount("/app", app=Site(WEB / "app", spa=True), name="web"))
    app.router.routes.append(Mount("/", app=Site(WEB / "landing"), name="landing"))
    return app
