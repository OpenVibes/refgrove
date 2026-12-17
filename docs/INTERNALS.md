# Refgrove internals: modules and the seams between them

API in `CONTRACT.md`, behaviour in `docs/PRODUCT.md`. This file fixes the interfaces so parts can be written and tested apart. Python 3.11+ (image: 3.13-slim).

```
refgrove_server/
  app.py auth.py db.py bus.py config.py deps.py routes_*.py      server core
  store.py pipeline.py library.py mcp_tools.py cli.py            files on disk, job lanes, queries, agents, command line
  demo.py  demo_data/                                            the demo server; made-up papers (JSON) and the PDF writer
  gather.py                                                      the gatherer, also served at /gather.py (PEP 723 header, dep: pypdfium2)
  engine/                                                        understanding papers: no database, no FastAPI, no app config
    pdf.py titles.py grobid.py ocr.py lookup.py refs.py embed.py layout.py topics.py llm.py passages.py cite.py kinds.py
  web/app  web/landing
```

`engine/` gets everything through arguments (URLs, model names, an injectable `fetch`), returns plain dicts/lists/numpy arrays, and never raises for a bad PDF: it returns what it could read plus `problem`.

## engine/pdf.py  (pypdfium2 only; no AGPL libraries anywhere)
```python
read(path) -> dict       # {"pages": int, "texts": [str], "meta": {"title","author","created"}, "lines": [{"page","text","size","bold","x","y","w","h"}] for pages 1-2, "garbled": bool, "scanned": bool, "problem": None|str}
cover(path, width=480) -> bytes          # WebP of page 1
page_image(path, page, dpi=200) -> PIL.Image
words(texts) -> int
```
## engine/ocr.py
`ready() -> bool`; `text(image) -> str` (tesseract binary through subprocess; English).
## engine/grobid.py
```python
alive(url) -> str|None                   # version
process(url, pdf_bytes, timeout=240) -> str                 # TEI XML, retries on 503
parse(tei: str) -> dict                  # {"title","authors":[{"name","orcid"}],"abstract","doi","arxiv","year","venue","keywords":[…],"sections":[{"title","page"}],"code":[url],"data":[url],
                                         #  "references":[{"n","raw","title","authors":[str],"year","venue","doi","arxiv","pages_cited":[int]}]}
```
## engine/titles.py
```python
candidates(pdf: dict, grobid: dict|None, filename: str) -> list[dict]   # {"title","source","score"}; junk removed, case repaired, ligatures and hyphenation fixed
decide(cands, first_page: str, ask=None) -> dict    # {"title","source","confidence","options":[str],"needs_check":bool}; ask(prompt, schema)->dict is the local LLM, used only when candidates disagree or are weak
norm(title) -> str                       # for matching: lowercase, no punctuation/accents/stop glyphs
same(a, b) -> float                      # 0-1 similarity of two titles, robust to subtitles and truncation
```
## engine/lookup.py   (online; every call goes through `fetch`)
```python
class Lookup(fetch, openalex_key=None, contact=None, cache=None):
    by_doi(doi) -> dict|None ; by_title(title, first_author, year) -> dict|None ; by_arxiv(id) -> dict|None
    # {"doi","title","authors","year","venue","kind","published","arxiv","world_citations","links":[…],"open_pdf":url|None,"published_version":{…}|None,"references":[{doi,title,year,raw}]}
    resolve(text) -> dict                # a pasted DOI / arXiv id / URL -> {"title","pdf_url"|None,"url","why"}
```
Crossref (1 request/s without a contact), OpenAlex (single works by DOI are free without a key; searches are not, so don't use them without a key), arXiv (1 per 3 s), Semantic Scholar only if it answers (it throttles keyless use). User-Agent `Refgrove/<version>`; a contact address is sent only when the owner typed one in.
A title hit counts only if `same() >= 0.93` and (first author's surname matches or year ±1).
## engine/refs.py
`match(references, library) -> {n: {"paper_id","matched_by"}}`, library = `[{"id","doi","arxiv","title","year","first"}]`; `missing(all_refs, library, min) -> list` (groups the same work across papers by DOI/arXiv/title into stable `key`s); `cited_urls(ref) -> str|None`.
## engine/embed.py
```python
class Embedder(url, model, dim=None):    # Ollama /api/embed; batches; L2-normalised float32
    papers(list[{"title","abstract","text"}]) -> np.ndarray     # "Title: …\n\nAbstract: …" (first 300 words of the body when there's no abstract); no instruction
    queries(list[str], kind="paper|passage") -> np.ndarray      # "Instruct: …\nQuery: …"
    passages(list[str]) -> np.ndarray
calibrate(vectors) -> dict ; score(cos, cal) -> float            # raw cosines to the 0-1 of the contract
```
Default `hf.co/mradermacher/specter3-base-GGUF:F16` (Apache-2.0); the model name is stored with the vectors, and changing it re-embeds the library.
## engine/layout.py
```python
fit(vectors, previous: dict[int,(x,y)]|None, ids, dims=2, seed=7) -> np.ndarray       # UMAP (cosine), started from the old positions, then rotated/scaled/shifted onto them (Procrustes); in [-1,1]
place(vector, vectors, coords, k=6) -> np.ndarray                                    # a new paper between its neighbours, nudged off existing dots
neighbours(vectors, k=8) -> list[(i, j, cos)]
between(a, b, vectors, limit) -> list[int]                                            # shortest path over the neighbour graph, cost = distance
hull(points) -> list[[x,y]]                                                           # smooth, slightly padded outline
```
## engine/topics.py
```python
group(vectors, ids, links, previous=None, pinned=None, min_size=3) -> dict   # {"fields":[{"key","topics":[key]}], "topics":[{"key","ids":[…]}], "assign":{id:key}}
    # two levels from one hierarchy on the neighbour graph (content + a little weight for citation links); nobody is left out; `previous` keeps keys stable by overlap; `pinned` {id:key} is respected
keywords(groups, texts) -> {key:[str]}                                     # class-based tf-idf, 1-3 word terms
name(groups, ask=None) -> {key:{"name","about"}}                           # local LLM with keywords + central titles; siblings are named together so names differ; plain-keyword fallback
```
## engine/llm.py
`class Llm(url, model)`: `ask(prompt, schema=None, system=None, temperature=0) -> dict|str` (Ollama /api/chat, JSON schema `format`, `keep_alive` "1m", thinking off), `stream(...)`. Text from papers is always passed as data, clearly fenced.
`summarise(paper, ask) -> {"tldr","problem","approach","data","findings","limits","keywords"}`; nothing that isn't in the text.
## engine/passages.py
`split(texts) -> [{"page","text"}]` (≈ 220 words, sentence-aware, references left out); `answer(question, hits, stream) ` builds the prompt, checks that every `[n]` exists, sets `enough`.
## engine/cite.py
`render(papers, style) -> str` for bibtex, ris, ieee, apa, mla, chicago, csl; stable BibTeX keys (`zhang2025goal`), proper escaping; `published_only(papers) -> (kept, left_out, swapped)`.
## engine/kinds.py
`is_paper(facts) -> {"verdict":"paper|unsure|no","why":str,"score"}`: shared by the gatherer (bundled into `gather.py`, so stdlib-only and Python 3.9 compatible).

## pipeline.py
SQLite is the only truth. Lanes: `read` (CPU, 3 workers), `lookup` (1, rate-limited), `gpu` (1: embeddings, then LLM work; the GPU is shared with other apps, so batch and let models unload), `regroup` (1, debounced). Stages are idempotent and resumable after a restart. GROBID or Ollama being down parks jobs (`waiting`, with a note) and retries every 30 s; a paper is usable without them.
