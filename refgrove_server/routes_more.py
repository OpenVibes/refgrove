"""Missing works, search/ask, SSE events, home, activity, trash, settings, engine pull and export."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Annotated, Any, AsyncIterator

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from .core import Core
from .db import Invalid
from .deps import Ctx, current, need_full

router = APIRouter(prefix="/api/v1")
From = Annotated[str | None, Query(alias="from")]        # `from`, `to` and `by`: docs/CHANGES.md


def _core(r: Request) -> Core:
    return r.app.state.core


class AskIn(BaseModel):
    question: str
    paper_ids: list[int] | None = None
    topic_id: int | None = None
    stream: bool = False


class PullIn(BaseModel):
    which: str


# ------------------------------------------------------------------ missing works

@router.get("/missing")
def list_missing(request: Request, min: int = 2, limit: int = 60, cursor: str | None = None,
                 _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).lib.missing(min_count=max(1, min), limit=limit, cursor=cursor)


@router.post("/missing/{key:path}/get")
def get_missing(key: str, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"job": _core(request).get_missing(key, ctx.actor)}


@router.post("/missing/{key:path}/dismiss")
def dismiss_missing(key: str, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    _core(request).edits.dismiss(key, ctx.actor)
    return {"ok": True}


# ------------------------------------------------------------------ search & ask

@router.get("/search")
def jump_search(request: Request, q: str = "", limit: int = 8, start: From = None, to: str | None = None, by: str = "",
                _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).search.jump(q, limit=limit, start=start, end=to, by=by)


@router.post("/ask")
def ask_library(body: AskIn, request: Request, _: Ctx = Depends(current)) -> Any:
    core = _core(request)
    if not body.stream:
        return core.search.ask_once(body.question, paper_ids=body.paper_ids, topic_id=body.topic_id)
    gen, _model = core.search.ask_stream(body.question, paper_ids=body.paper_ids, topic_id=body.topic_id)

    def sse() -> Any:
        for ev in gen:
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        sse(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------------------------ SSE events

@router.get("/events")
async def sse_events(request: Request, _: Ctx = Depends(current)) -> StreamingResponse:
    bus = _core(request).bus
    sub = bus.subscribe()

    async def stream() -> AsyncIterator[str]:
        try:
            yield ": connected\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=20.0)
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(sub)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------------------------ home, activity, trash

@router.get("/home")
def home(request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).lib.home()


@router.get("/activity")
def list_activity(request: Request, limit: int = 50, cursor: str | None = None,
                  paper_id: int | None = None, start: From = None, to: str | None = None,
                  _: Ctx = Depends(current)) -> dict[str, Any]:
    """The log in Refgrove's own words, with what undo needs. `/changes` is the same with a time range and filters."""
    return _core(request).activity.list(limit=limit, cursor=cursor, paper_id=paper_id, start=start, end=to)


@router.get("/changes")
def list_changes(request: Request, start: From = None, to: str | None = None, kinds: str | None = None,
                 actor: str | None = None, limit: int = 50, cursor: str | None = None,
                 _: Ctx = Depends(current)) -> dict[str, Any]:
    """What was made, changed or deleted, by whom, newest first. `kinds` are separated by commas."""
    return _core(request).changes.list(start, to, kinds, actor, limit, cursor)


@router.post("/activity/{aid}/undo")
async def undo_activity(aid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    force = False
    raw = await request.body()
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                force = bool(data.get("force", False))
        except ValueError:
            pass
    return {"activity": _core(request).activity.undo(aid, ctx.actor, force=force)}


@router.get("/trash")
def list_trash(request: Request, start: From = None, to: str | None = None, by: str = "",
               _: Ctx = Depends(current)) -> dict[str, Any]:
    """`by=updated` is when a paper was put there."""
    return {"items": _core(request).edits.trash_list(start, to, by)}


@router.post("/trash/{pid}/restore")
def restore_trash(pid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"paper": _core(request).edits.restore(pid, ctx.actor)}


@router.delete("/trash/{pid}")
def purge_one_trash(pid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    _core(request).edits.purge(pid, ctx.actor)
    return {"ok": True}


@router.delete("/trash")
def purge_all_trash(request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    n = _core(request).edits.purge_all(ctx.actor)
    return {"ok": True, "purged": n}


# ------------------------------------------------------------------ settings, engine, export

@router.get("/settings")
def get_settings(request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    return {
        "settings": core.lib.settings(),
        "engine": core.engine_info(),
        "storage": core.storage_stats(),
    }


@router.patch("/settings")
async def patch_settings(request: Request, _: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Send a JSON object of settings to change.")
    core = _core(request)
    st = core.update_settings(body)
    return {
        "settings": st,
        "engine": core.engine_info(),
        "storage": core.storage_stats(),
    }


@router.post("/engine/pull")
def engine_pull(body: PullIn, request: Request, _: Ctx = Depends(need_full)) -> dict[str, Any]:
    if body.which not in ("embed", "llm"):
        raise Invalid("which must be 'embed' or 'llm'.")
    core = _core(request)

    def _run() -> None:
        try:
            def _progress(msg: dict[str, Any]) -> None:
                core.bus.publish({"type": "engine", "engine": core.engine_info(), "pull": msg})

            core.svc.pull_model(body.which, on_progress=_progress)
            core.bus.publish({"type": "engine", "engine": core.engine_info()})
        except Exception as e:
            core.bus.publish({"type": "engine", "engine": core.engine_info(), "pull": {"which": body.which, "error": str(e)}})

    threading.Thread(target=_run, name=f"rg-pull-{body.which}", daemon=True).start()
    return {"ok": True}


@router.get("/export")
def export_library(request: Request, pdfs: int = 0, _: Ctx = Depends(current)) -> FileResponse:
    path = _core(request).export_zip(include_pdfs=bool(pdfs))
    return FileResponse(path, media_type="application/zip", filename="refgrove-export.zip",
                        background=BackgroundTask(path.unlink, missing_ok=True))
