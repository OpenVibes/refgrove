"""Paper routes: listing, uploads, links, jobs, edits, merge/split, refs, PDFs/covers, cite, tags."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .core import Core
from .db import Invalid, NotFound, TooLarge, Unauthorized, jload
from .deps import Ctx, current, maybe, need_add, need_full
from .library import LIVE

router = APIRouter(prefix="/api/v1")
From = Annotated[str | None, Query(alias="from")]        # `from`, `to` and `by`: docs/CHANGES.md

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
CITE_META = {
    "bibtex": ("text/plain; charset=utf-8", "bib"),
    "ris": ("application/x-research-info-systems; charset=utf-8", "ris"),
    "csl": ("application/json; charset=utf-8", "json"),
    "ieee": ("text/plain; charset=utf-8", "txt"),
    "apa": ("text/plain; charset=utf-8", "txt"),
    "mla": ("text/plain; charset=utf-8", "txt"),
    "chicago": ("text/plain; charset=utf-8", "txt"),
}


def _core(r: Request) -> Core:
    return r.app.state.core


def disposition(filename: str, download: bool) -> str:
    """Content-Disposition that works for any title: an ASCII name plus the real one (RFC 5987)."""
    name = re.sub(r'[\x00-\x1f\x7f"\\]', "", filename)
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().strip() or "paper.pdf"
    return f"{'attachment' if download else 'inline'}; filename=\"{plain}\"; filename*=UTF-8''{quote(name, safe='')}"


def _file_range_response(request: Request, path: Path, etag_val: str, media_type: str,
                         filename: str | None = None, download: bool = False) -> Response:
    if not path.is_file():
        raise NotFound("File is missing on disk.")
    etag = f'"{etag_val}"'
    headers = {"ETag": etag, "Accept-Ranges": "bytes", "Cache-Control": "private, max-age=300"}
    if filename:
        headers["Content-Disposition"] = disposition(filename, download)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    total = path.stat().st_size
    rng = request.headers.get("range")
    if rng:
        m = RANGE_RE.match(rng.strip())
        if m:
            s_raw, e_raw = m.group(1), m.group(2)
            if s_raw == "" and e_raw:
                end = total - 1
                start = max(0, total - int(e_raw))
            else:
                start = int(s_raw) if s_raw else 0
                end = int(e_raw) if e_raw else total - 1
            if start >= total or start > end:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{total}"})
            end = min(end, total - 1)
            length = end - start + 1
            with open(path, "rb") as fh:
                fh.seek(start)
                chunk = fh.read(length)
            headers["Content-Range"] = f"bytes {start}-{end}/{total}"
            headers["Content-Length"] = str(length)
            return Response(content=chunk, status_code=206, media_type=media_type, headers=headers)
    return FileResponse(path, media_type=media_type, headers=headers)


def _signed_ok(request: Request, resource: str, v: str | None, exp: str | None, sig: str | None) -> None:
    if maybe(request) is not None:
        return
    if sig and exp and _core(request).auth.sig_ok(resource, v or "0", exp, sig):
        return
    raise Unauthorized("Sign in first.")


class KnownIn(BaseModel):
    shas: list[str]
    origins: dict[str, dict[str, Any]] | None = None


class LinkIn(BaseModel):
    text: str


class BatchIn(BaseModel):
    ids: list[int]
    set: dict[str, Any]


class TrashIn(BaseModel):
    ids: list[int]


class AgainIn(BaseModel):
    step: str = "all"


class MergeIn(BaseModel):
    other_id: int


class SplitIn(BaseModel):
    file_id: int


class MainFileIn(BaseModel):
    file_id: int


class RefFixIn(BaseModel):
    paper_id: int | None = None


@router.get("/papers")
def list_papers(
    request: Request,
    q: str = "",
    mode: str = "words",
    field: int | None = None,
    topic: int | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    status: str | None = None,
    tag: str | None = None,
    published: str | None = None,
    mine: bool | None = None,
    starred: bool | None = None,
    needs_check: bool | None = None,
    stage: str | None = None,
    sort: str = "added",
    limit: int = 60,
    cursor: str | None = None,
    start: From = None,
    to: str | None = None,
    by: str = "",
    _: Ctx = Depends(current),
) -> dict[str, Any]:
    return _core(request).search.list_papers(
        q=q, mode=mode, field=field, topic=topic, year_from=year_from, year_to=year_to,
        status=status, tag=tag, published=published, mine=mine, starred=starred,
        needs_check=needs_check, stage=stage, sort=sort, limit=limit, cursor=cursor, start=start, end=to, by=by,
    )


@router.post("/papers")
async def upload_papers(
    request: Request,
    file: list[UploadFile] = File(...),
    origin: list[str] | None = Form(default=None),
    ctx: Ctx = Depends(need_add),
) -> dict[str, Any]:
    core = _core(request)
    if not file:
        raise Invalid("Attach at least one PDF file.")
    parsed_origins: list[dict[str, Any]] = []
    for raw in origin or []:
        try:
            obj = json.loads(raw)
        except ValueError as e:
            raise Invalid("origin must be valid JSON.") from e
        if isinstance(obj, list):
            parsed_origins.extend(x for x in obj if isinstance(x, dict))
        elif isinstance(obj, dict):
            parsed_origins.append(obj)

    max_bytes = core.settings.max_upload_mb * (1 << 20)
    actor = ctx.actor
    jobs: list[dict[str, Any]] = []
    for idx, up in enumerate(file):
        orig = parsed_origins[idx] if idx < len(parsed_origins) else (parsed_origins[0] if len(parsed_origins) == 1 else {})
        mine = bool(orig.get("mine", False))
        found = [{"computer": orig.get("computer", ""), "path": orig.get("path", "")}] if (orig.get("computer") or orig.get("path")) else []
        tmp = core.store.tmp_file()
        total = 0
        try:
            with open(tmp, "wb") as fh:
                while chunk := await up.read(65536):
                    total += len(chunk)
                    if total > max_bytes:
                        raise TooLarge(f"That file is larger than {core.settings.max_upload_mb} MB.")
                    fh.write(chunk)
            jobs.append(await run_in_threadpool(core.ingest_local_file, tmp, up.filename or "paper.pdf",
                                                actor_who=actor.who, via=actor.via, mine=mine, found=found,
                                                actor_type=actor.kind))
        except (Invalid, TooLarge) as e:
            tmp.unlink(missing_ok=True)
            if len(file) == 1:
                raise
            jobs.append(core.pipeline.record_failed(up.filename or "paper.pdf", e.detail))
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        finally:
            await up.close()
    return {"jobs": jobs}


@router.post("/papers/known")
def papers_known(body: KnownIn, request: Request, _: Ctx = Depends(need_add)) -> dict[str, Any]:
    return {"known": _core(request).known_shas(body.shas, body.origins)}


@router.post("/papers/link")
def papers_link(body: LinkIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return _core(request).ingest_links(body.text, ctx.actor)


@router.get("/jobs")
def list_jobs(request: Request, limit: int = 100, start: From = None, to: str | None = None, by: str = "",
              _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).pipeline.list_jobs(limit, start, to, by)


@router.post("/papers/batch")
def batch_papers(body: BatchIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"papers": _core(request).edits.batch(body.ids, body.set, ctx.actor)}


@router.post("/papers/trash")
def trash_papers(body: TrashIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    _core(request).edits.trash(body.ids, ctx.actor)
    return {"ok": True}


@router.get("/papers/{pid}")
def get_paper(pid: int, request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    return {"paper": _core(request).lib.paper(pid, detail=True)}


@router.patch("/papers/{pid}")
async def patch_paper(pid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    body = await request.json()
    if not isinstance(body, dict):
        raise Invalid("Send a JSON object of fields to change.")
    return {"paper": _core(request).edits.update(pid, body, ctx.actor)}


@router.delete("/papers/{pid}")
def delete_paper(pid: int, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    _core(request).edits.trash([pid], ctx.actor)
    return {"ok": True}


@router.post("/papers/{pid}/again")
def run_again(pid: int, request: Request, body: AgainIn | None = None, _: Ctx = Depends(need_full)) -> dict[str, Any]:
    step = body.step if body else "all"
    return {"job": _core(request).pipeline.run_again(pid, step)}


@router.post("/papers/{pid}/merge")
def merge_paper(pid: int, body: MergeIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"paper": _core(request).edits.merge(pid, body.other_id, ctx.actor)}


@router.post("/papers/{pid}/split")
def split_paper(pid: int, body: SplitIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"paper": _core(request).edits.split(pid, body.file_id, ctx.actor)}


@router.post("/papers/{pid}/main-file")
def set_main_file(pid: int, body: MainFileIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return {"paper": _core(request).edits.main_file(pid, body.file_id, ctx.actor)}


@router.get("/papers/{pid}/similar")
def similar_papers(pid: int, request: Request, limit: int = 12, _: Ctx = Depends(current)) -> dict[str, Any]:
    return {"near": _core(request).lib.similar(pid, max(1, min(50, limit)))}


@router.get("/papers/{pid}/links")
def paper_links(pid: int, request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).lib.links(pid)


@router.get("/papers/{pid}/references")
def paper_references(pid: int, request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    return _core(request).lib.references(pid)


@router.patch("/papers/{pid}/references/{n}")
def fix_reference(pid: int, n: int, body: RefFixIn, request: Request, ctx: Ctx = Depends(need_full)) -> dict[str, Any]:
    return _core(request).edits.fix_reference(pid, n, body.paper_id, ctx.actor)


@router.get("/papers/{pid}/text")
def paper_text(pid: int, request: Request, page: int = 1, _: Ctx = Depends(current)) -> dict[str, Any]:
    core = _core(request)
    p = core.lib.paper_row(pid)
    f = core.db.one("SELECT id, pages FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
    if not f:
        raise NotFound("This paper has no file.")
    total_pages = f["pages"] or p["pages"] or int(core.db.val("SELECT COUNT(*) FROM pagetext WHERE file_id=?", (f["id"],), default=0))
    if page < 1:
        raise Invalid("page must be at least 1.")
    txt = core.db.val("SELECT text FROM pagetext WHERE file_id=? AND page=?", (f["id"], page), default="")
    return {"page": page, "pages": total_pages, "text": txt or ""}


@router.get("/papers/{pid}/pdf")
def paper_pdf(
    pid: int,
    request: Request,
    v: str | None = None,
    exp: str | None = None,
    sig: str | None = None,
    download: int = 0,
) -> Response:
    _signed_ok(request, f"/api/v1/papers/{pid}/pdf", v, exp, sig)
    core = _core(request)
    core.lib.paper_row(pid)
    f = core.db.one("SELECT * FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
    if not f or not core.store.exists(f["path"]):
        raise NotFound("PDF file not found.")
    path = core.store.abs(f["path"])
    return _file_range_response(request, path, f["sha"][:16], "application/pdf", filename=path.name, download=bool(download))


@router.get("/files/{fid}/pdf")
def file_pdf(
    fid: int,
    request: Request,
    v: str | None = None,
    exp: str | None = None,
    sig: str | None = None,
    download: int = 0,
) -> Response:
    _signed_ok(request, f"/api/v1/files/{fid}/pdf", v, exp, sig)
    core = _core(request)
    f = core.db.one(f"SELECT f.* FROM files f JOIN papers p ON p.id=f.paper_id WHERE f.id=? AND {LIVE}", (fid,))
    if not f or not core.store.exists(f["path"]):
        raise NotFound("PDF file not found.")
    path = core.store.abs(f["path"])
    return _file_range_response(request, path, f["sha"][:16], "application/pdf", filename=path.name, download=bool(download))


@router.get("/papers/{pid}/cover")
def paper_cover(
    pid: int,
    request: Request,
    v: str | None = None,
    exp: str | None = None,
    sig: str | None = None,
) -> Response:
    _signed_ok(request, f"/api/v1/papers/{pid}/cover", v, exp, sig)
    core = _core(request)
    core.lib.paper_row(pid)
    f = core.db.one("SELECT sha FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
    if not f:
        raise NotFound("No cover image.")
    cpath = core.cover_path(f["sha"])
    if not cpath.is_file():
        raise NotFound("No cover image.")
    return _file_range_response(request, cpath, f"cov-{f['sha'][:16]}", "image/webp")


@router.get("/cite")
def cite_papers(
    request: Request,
    ids: str | None = None,
    topic: int | None = None,
    tag: str | None = None,
    style: str = "bibtex",
    published_only: int = 0,
    download: int = 0,
    _: Ctx = Depends(current),
) -> Any:
    if style not in CITE_META:
        raise Invalid("style must be one of " + ", ".join(CITE_META) + ".")
    core = _core(request)
    rows: list[dict[str, Any]] = []
    if ids:
        parsed = []
        for part in ids.split(","):
            part = part.strip()
            if part:
                if not part.isdigit():
                    raise Invalid("ids must be comma-separated integers.")
                parsed.append(int(part))
        for pid in dict.fromkeys(parsed):
            rows.append(core.lib.paper_row(pid))
    elif topic is not None:
        rows = core.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} AND p.topic_id=? ORDER BY p.year DESC, p.id", (topic,))
    elif tag is not None:
        tl = tag.strip().lower()
        all_rows = core.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} ORDER BY p.year DESC, p.id")
        rows = [r for r in all_rows if any(t.lower() == tl for t in jload(r["tags"], []))]
    else:
        raise Invalid("Give ids, topic or tag to cite.")

    papers = core.lib.papers_out(rows)
    left_out: list[dict[str, Any]] = []
    swapped: list[dict[str, Any]] = []
    if published_only:
        papers, left_out, swapped = core.svc.cite_published_only(papers)
    text = core.svc.cite_render(papers, style)
    if download:
        mime, ext = CITE_META[style]
        return Response(
            content=text.encode("utf-8"),
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="citations.{ext}"'},
        )
    return {"text": text, "count": len(papers), "left_out": left_out, "swapped": swapped}


@router.get("/tags")
def list_tags(request: Request, _: Ctx = Depends(current)) -> dict[str, Any]:
    return {"tags": _core(request).lib.tags()}
