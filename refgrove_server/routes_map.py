"""Map, fields and topics routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .core import Core
from .db import Invalid
from .deps import Ctx, current, need_full

router = APIRouter(prefix="/api/v1")
From = Annotated[str | None, Query(alias="from")]        # `from`, `to` and `by`: docs/CHANGES.md


def _core(r: Request) -> Core:
    return r.app.state.core


class LocateIn(BaseModel):
    text: str


class RegroupIn(BaseModel):
    names: bool = False


class TopicCreateIn(BaseModel):
    name: str
    field_id: int | None = None
    paper_ids: list[int] = []


class TopicPapersIn(BaseModel):
    paper_ids: list[int]


class TopicMergeIn(BaseModel):
    ids: list[int]
    into: int


# ------------------------------------------------------------------ map

@router.get("/map")
def get_map(request: Request, _: Ctx = Depends(current)) -> Response:
    core = _core(request)
    version = int(core.db.meta("map_version", 0) or 0)
    waiting = core.lib.waiting()
    etag = f'"m-{version}-{waiting}"'
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    payload = core.lib.map_payload()
    return JSONResponse(payload, headers=headers)


@router.post("/map/locate")
def map_locate(body: LocateIn, request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).search.locate(body.text)


@router.get("/map/between")
def map_between(request: Request, a: int, b: int, limit: int = 6, _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).search.between(a, b, limit=limit)


@router.post("/map/regroup")
def map_regroup(request: Request, body: RegroupIn | None = None, _: Ctx = Depends(need_full)) -> dict[str, Any]:
    names = body.names if body else False
    st = _core(request).pipeline.regroup_now(names=names)
    return {"state": st["state"], "at": st["at"]}


# ------------------------------------------------------------------ topics and fields

@router.get("/topics")
def list_topics(request: Request, start: From = None, to: str | None = None, by: str = "",
                _: Ctx = Depends(current)) -> dict[str, Any]:
    """With a time range: the fields that have a topic in it, each with only those topics."""
    core = _core(request)
    return {
        "fields": core.lib.fields_out(start=start, end=to, by=by),
        "version": int(core.db.meta("topics_version", 0) or 0),
    }


@router.post("/topics")
def create_topic(body: TopicCreateIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"topic": _core(request).edits.topic_create(body.name, body.field_id, body.paper_ids, ctx.actor)}


@router.post("/topics/merge")
def merge_topics(body: TopicMergeIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"topic": _core(request).edits.topic_merge(body.ids, body.into, ctx.actor)}


@router.get("/topics/{tid}")
def get_topic(tid: int, request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).lib.topic_detail(tid)


@router.patch("/topics/{tid}")
async def patch_topic(tid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Send a JSON object of fields to change.")
    return {"topic": _core(request).edits.topic_update(tid, body, ctx.actor)}


@router.post("/topics/{tid}/papers")
def move_topic_papers(tid: int, body: TopicPapersIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"topic": _core(request).edits.topic_papers(tid, body.paper_ids, ctx.actor)}


@router.post("/topics/{tid}/unlock")
def unlock_topic(tid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"topic": _core(request).edits.topic_unlock(tid, ctx.actor)}


@router.patch("/fields/{fid}")
async def patch_field(fid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Send a JSON object of fields to change.")
    return {"field": _core(request).edits.field_update(fid, body, ctx.actor)}
