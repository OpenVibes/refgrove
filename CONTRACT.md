# Refgrove API contract (v1)

**Frozen.** From here on only *optional* fields may be added. The web app, the Android app, the gatherer and the MCP server are written against this file. Behaviour is in `docs/PRODUCT.md`.

Base `http(s)://<server>:8960`, everything under `/api/v1` unless noted. JSON in, JSON out. Errors: `{"detail": "<readable message>"}` plus optional `code`:
`401` not signed in, `403` not allowed, `404`, `409` conflict, `413` too large, `422` invalid, `429` throttled, `503` a needed model or service is off (`code:"engine_off"`).
Timestamps ISO-8601 UTC. Ids are integers. `null` = unknown. Since 0.1.1 the lists marked *range* take `from`, `to` and `by=created|updated`: [docs/CHANGES.md](docs/CHANGES.md); what can't be read is a `400`. Lists that page return `next_cursor` (string|null), passed back as `cursor`.

## Auth

| Token | Prefix | Use |
|---|---|---|
| session | `rgs_` | web and apps: `Authorization: Bearer rgs_…` or the `rgs` cookie; 30 days, sliding |
| key `full` | `rgk_` | everything except managing keys, sessions and the password |
| key `read` | `rgk_` | `GET`s, `POST /ask`, `POST /map/locate`, read tools of `/mcp`; other writes `403 "This API key is read-only."` |
| key `add` | `rgk_` | the gatherer: `POST /papers`, `POST /papers/known`, `GET /auth/me`, nothing else |

Cookie-authenticated writes must send `X-Refgrove: 1`. Passwords: at least `password_min` characters (10, from `/auth/state`). Tokens are stored hashed, passwords with scrypt. 5 wrong sign-ins per email per 10 min → `429`.
One owner: the first account. Registration then closes unless `REFGROVE_REGISTRATION=open` (everyone shares the one library).
Signed links: `cover_url`, `pdf_url` are root-relative with `?v=&exp=&sig=`, valid at least a day, need no header, support range requests, and die with a password change or "sign out everywhere".

- `GET /health` → `{app:"refgrove", version, ok:true}`. `GET /auth/state` → `{needs_owner, registration "closed|open", password_min, version}`
- `POST /auth/register {email, password, name?}`, `POST /auth/login {email, password, device?}` → `{token, user}` and the cookie. `POST /auth/logout`, `POST /auth/logout-all`
- `GET /auth/me` → `{user {id,email,name,created_at}}`; `PATCH /auth/me {name}`; `POST /auth/password {current, new}` → `{token}`
- `GET /auth/sessions` → `{sessions:[{id,name,created_at,last_used_at,current}]}`; `DELETE /auth/sessions/{id}`
- `GET /keys` → `{keys:[{id,name,scope,prefix,created_at,last_used_at|null}]}`; `POST /keys {name, scope "full|read|add"}` → `{key, token}` (shown once); `DELETE /keys/{id}`

## Objects

### PaperBrief
```
id, title, authors_short ("Zhang, Liu +3"), year|null, venue|null, field {id,name,color}|null, topic {id,name,color}|null, cover_url|null,
published "published|preprint|unknown", mine bool, stage "queued|reading|looking_up|embedding|ready|failed"
```
### Paper = PaperBrief +
```
title_source "you|grobid|layout|metadata|online|ai|ocr|filename", title_confidence 0-1, needs_check bool, title_options [string] (other candidates, ≤4),
authors [{name, orcid|null}], kind "journal|conference|preprint|thesis|book|report|other", doi|null, arxiv_id|null,
published_version {doi, title, venue, year, url}|null (your copy is the preprint; the paper then counts as `published` with that venue, year and DOI, and keeps `arxiv_id`),
links [{kind "doi|arxiv|publisher|openalex|semanticscholar|pdf|code|data", label, url}],
abstract|null, tldr|null, keywords [string], language|null,
pages int, words int, bytes int, files_count int, file_name, pdf_url,
starred bool, status "none|to_read|reading|read", tags [string], note string (markdown),
cites int, cited_by int (both inside the library), references int, world_citations int|null,
x|null, y|null, stage_at, problem|null (readable, when failed), added_at, added_by string, updated_at, created_at (= added_at)
```
### PaperDetail = Paper +
```
files [{id, name, sha, bytes, pages, main bool, pdf_url, found [{computer, path}]}],
sections [{title, page|null}],
summary {problem, approach, data, findings, limits}|null (strings, each |null), summary_model|null
```
### Reference (an entry of a paper's bibliography)
```
n int, raw string, title|null, authors_short|null, year|null, venue|null, doi|null, arxiv_id|null, preprint bool|null,
paper_id int|null (in the library), matched_by "doi|arxiv|title|you"|null, url|null (best link), pages_cited [int], missing_key string|null
```
### Near
`{paper PaperBrief, score 0-1 (calibrated: 0.5 = typical pair in this library, 1 = the same), shared_references int, linked "cites|cited_by"|null, why string|null}`
### Field / Topic
```
Field: id, name, color "#RRGGBB", papers int, x, y, named_by "ai|words|you", topics [Topic], created_at|null, updated_at|null
Topic: id, field_id, name, color, about|null (one sentence), keywords [string], papers int, years [min,max]|null, x, y, hull [[x,y]] (2D outline), covers [url] (≤3), named_by, locked bool (made or renamed by you), created_at|null, updated_at|null (null: from before 0.1.1 and not in the log)
```
### Missing
`{key, title, authors_short|null, year|null, venue|null, doi|null, arxiv_id|null, preprint bool|null, url|null, open_pdf bool|null, count int, cited_by [PaperBrief] (≤8)}`
### Activity
`{id, at, who, via "web|app|api|mcp|gather|inbox", action, label, paper_id|null, topic_id|null, detail {}, can_undo, undone}`
### Job
`{id, name, paper_id|null, stage, state "waiting|running|done|failed|skipped", note|null, at, created_at, updated_at (= at)}` (`skipped`: already in the library)

## Papers

- *Range:* `GET /papers?q=&mode=words|meaning|text&field=&topic=&year_from=&year_to=&status=&tag=&published=&mine=&starred=&needs_check=&stage=&sort=added|title|year|cited|relevance|read&limit=60&cursor=`
  → `{papers:[Paper], next_cursor, total, facets {years{}, statuses{}, tags{}, published{}, mine int, starred int, needs_check int, failed int}}`.
  `words` = title, authors, abstract, notes; `meaning` = embedding; `text` = inside the PDFs, papers then carry `hits [{page, text, marks [[start,end]]}]` (≤3).
- `POST /papers` multipart, `file` (repeatable, PDF ≤ 200 MB each), `origin?` (JSON, one per file or one for all: `{computer, path, mine?}`) → `{jobs:[Job]}`
- `POST /papers/known {shas:[string]}` → `{known {sha: paper_id}}` (`0`: in the trash or deleted, so not sent again; files deleted for good are skipped when the gatherer or the inbox brings them, but an upload by you adds them back); with `origins {sha: {computer, path}}` the "found at" is added.
- `POST /papers/link {text}` (arXiv id/URL, DOI, PDF URL; several lines allowed) → `{jobs:[Job], not_open:[{text, title|null, url|null, why}]}`. Only open copies are downloaded; no private or tailnet addresses on any redirect hop.
- *Range:* `GET /jobs?limit=100` → `{jobs:[Job], waiting int, running int, regroup {state "idle|waiting|running", at|null}, cited {waiting int, known int}}` (`cited`: works your papers cite, still to look up / found in the catalogues)
- `GET /papers/{id}` → `{paper: PaperDetail}`; `PATCH /papers/{id}` any of `title, authors [string], year, venue, doi, arxiv_id, abstract, kind, published, mine, starred, status, tags, note, topic_id` → `{paper}`
- `POST /papers/batch {ids, set {starred?, status?, mine?, topic_id?, add_tags?, remove_tags?}}` → `{papers:[Paper]}`; `DELETE /papers/{id}`, `POST /papers/trash {ids}` → `{ok}`
- `POST /papers/{id}/again {step? "read|header|lookup|embed|summary|all"}` → `{job}`
- `POST /papers/{id}/merge {other_id}` → `{paper}`; `POST /papers/{id}/split {file_id}` → `{paper (new)}`; `POST /papers/{id}/main-file {file_id}`
- `GET /papers/{id}/similar?limit=12` → `{near:[Near]}`; `GET /papers/{id}/links` → `{cites:[PaperBrief], cited_by:[PaperBrief]}`
- `GET /papers/{id}/references` → `{references:[Reference], in_library int, total int}`; `PATCH /papers/{id}/references/{n} {paper_id|null}` (fix a match)
- `GET /papers/{id}/text?page=` → `{page, pages, text}`; `GET /papers/{id}/pdf`, `GET /papers/{id}/cover`, `GET /files/{id}/pdf`
- `GET /cite?ids=1,2&style=bibtex|ris|ieee|apa|mla|chicago|csl&published_only=0|1&download=0|1` → `{text, count, left_out:[{id,title,why}], swapped:[{id,title,venue}]}` (a file when `download=1`); also `topic=`, `tag=` instead of `ids`
- `GET /tags` → `{tags:[{name, papers}]}`

## Map

- `GET /map` → `{version int, built_at|null, count, points:[Point], similar:[[id,id,score]], cites:[[from,to]], fields:[Field], waiting int}`
  Point: `{id, x, y, p3 [x,y,z], field, topic, year|null, cited_by int, title, first (first author)|null, mine, status, published}`. 2D coordinates are inside `[-1,1]²`, 3D inside `[-1,1]³`; `y` grows upwards. Supports `ETag`.
- `POST /map/locate {text}` → `{x, y, p3, near:[{id, score}] (≤12), topic_id|null}`
- `GET /map/between?a=&b=&limit=6` → `{path:[PaperBrief] (a … b), points:[[x,y]]}`
- `POST /map/regroup {names? bool}` → `{state}` (now, instead of after the quiet time)

## Topics

- *Range:* `GET /topics` (then only the topics in it, with their fields) → `{fields:[Field], version}`; `GET /topics/{id}` → `{topic, field, papers:[Paper] (most central first), near:[{topic, score}], cites_out:[{topic_id,count}]}`
- `PATCH /topics/{id} {name?, about?, color?, field_id?}`, `PATCH /fields/{id} {name?, color?}`; `POST /topics {name, field_id?, paper_ids}` → `{topic}`
- `POST /topics/{id}/papers {paper_ids}` (moves and pins them); `POST /topics/merge {ids, into}`; `POST /topics/{id}/unlock`

## Missing

- `GET /missing?min=2&limit=60&cursor=` → `{missing:[Missing], total, next_cursor}`; `POST /missing/{key}/get` → `{job}` or `409 {code:"not_open", url}`; `POST /missing/{key}/dismiss`

## Search and ask

- *Range:* `GET /search?q=&limit=8` → `{papers:[Paper], topics:[Topic], passages:[{paper PaperBrief, page, text, marks}]}` (the jump box)
- `POST /ask {question, paper_ids?, topic_id?, stream? bool}` → `{answer (markdown with [1] marks), sources:[{n, paper PaperBrief, page, quote}], model, enough bool}`.
  With `stream:true`: `text/event-stream` of `{type:"sources", sources}`, `{type:"delta", text}`, `{type:"done", answer, enough}`, `{type:"error", detail}`.

## Events

`GET /events` (SSE; cookie, header, or `?token=`): `{type, …}` of `paper` `{paper: Paper}`, `paper.removed {id}`, `job {job}`, `map {version, count}`, `topics {version}`, `activity {activity}`, `engine {engine}`, `missing {total}` (cited works got links or titles). A comment line every 20 s.

## Rest

- `GET /home` → `{counts {papers, files, fields, topics, links, references, missing, needs_check, failed, mine, published, preprints}, recent:[Paper ≤8], reading:[Paper ≤8], added_by_month [{month "YYYY-MM", n}], years {}}`
- `GET /changes?from=&to=&kinds=&actor=&limit=50&cursor=` → `{changes:[Change], next_cursor}`: what was made, changed or deleted, newest first. Change: `{id, at, kind "refgrove.<paper|topic|field|work>.<event>", object "paper:7", title, summary, actor {type "me|agent|app", name, via}, can_undo, undone, papers? [id] (several at once)}`
- *Range* (only `from`, `to`): `GET /activity?limit=50&cursor=&paper_id=` → `{activity:[Activity], next_cursor}`; `POST /activity/{id}/undo` → `{activity}`
- *Range* (`by=updated`: when it was put there): `GET /trash` → `{items:[{id, title, files, bytes, deleted_at, expires_at, created_at, updated_at}]}`; `POST /trash/{id}/restore` → `{paper}`; `DELETE /trash/{id}`; `DELETE /trash`
- `GET /settings` → `{settings {online bool, contact|null, summaries bool, ocr bool, regroup_after_s int, theme}, engine Engine, storage {papers, files, pdf_bytes, data_bytes, free_bytes, folder}}`; `PATCH /settings {…}`
- Engine: `{grobid {ready bool, version|null}, ollama {ready bool}, embed {model, ready, loaded_dim|null}, llm {model, ready}, ocr bool, online bool, queue {waiting, running}}`; `POST /engine/pull {which "embed|llm"}` → `{ok}` (progress as `engine` events)
- `GET /export` → a zip: `library.json`, `library.bib`, notes as Markdown (`?pdfs=1` adds the files)
- `GET /gather.py` (root path) → the gatherer, `text/x-python`. `GET /api/docs`, `/` landing, `/app/` web app.

## MCP (`/mcp`, streamable HTTP, `rgk_` full or read)

Read: `library_overview`, `search_papers(query, mode, topic, year_from, year_to, published, limit)`, `get_paper(paper, include_text_pages?)`, `similar_papers(paper, limit)`, `paper_links(paper)`, `list_references(paper)`, `list_topics`, `get_topic(topic)`,
`find_passages(query, paper?, topic?)`, `ask_library(question, topic?, papers?)`, `locate_idea(text)`, `papers_between(a, b)`, `missing_papers(min)`, `cite(papers, style, published_only=true)`, `changes(from, to, kinds, actor, limit, cursor)`, `recent_activity`.
`search_papers`, `list_topics` and `find_passages` also take `from`, `to` and `by`.
Write (full): `add_paper(link)`, `update_paper(paper, …)`, `tag_papers`, `set_status`, `write_note(paper, text, mode "append|replace")`, `rename_topic`, `move_papers(papers, topic)`, `trash_paper`, `undo`.
A `paper` argument takes an id, DOI, arXiv id or a title (unique case-insensitive substring). Writes are logged `via:"mcp"` and can be undone.
