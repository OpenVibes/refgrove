# Demo library

An invented library of 150 papers that `refgrove demo`, the screenshots, the website and the launch film all use.
Nothing in it is real: titles, authors, venues, places and numbers are made up. DOIs use the `10.5555/` prefix, arXiv ids look like `YYMM.9NNNN`.

| file | what it is |
|---|---|
| `library.json` | the papers, the outside works they cite, the fields and topics, and the prepared questions |
| `vectors.npz` | one vector per paper and its position on the map (2-D and 3-D) |
| `pdfs.py` | writes one believable PDF per paper (`write_pdf(data, paper, path, layout=None)`) |

`refgrove_server/demo.py` reads all three (it hashes them, so the demo cache rebuilds when any of them changes).
`tools/make_demo.py` rebuilds `vectors.npz`. `tests/server/test_demo_data.py` checks everything below.

## library.json

* `fields`: 8 fields, each with 2–4 `topics` (`name`, `about`, `keywords`: 6–8 lower-case phrases). Names are sentence case.
  Ocean and tide sensing · Birdsong and bioacoustics · Sleep and memory · Urban trees and heat · Battery chemistry ·
  Robot hands · Handwriting and document archives · Distributed databases (4 topics, the others 3).
* `papers`: 150, years 2011–2026. Each has `id`, `title`, `authors`, `year`, `venue`, `kind`, `published`
  (`published`/`preprint`/`unknown`), `doi`, `arxiv`, `published_version`, `field`, `topic`, `abstract` (110–170 words),
  `keywords`, `tldr`, `summary` (problem/approach/data/findings/limits), `pages` (4–8), `sections` (title + page),
  `references`, `world_citations`, `code`, and the owner's state: `mine`, `starred`, `status`, `tags`, `note`,
  `found` (copies on other computers), `files`, `needs_check`, `title_options`, `added_days_ago`, `later`.
  * 24 are preprints; 5 of the older ones and all of the newest have a `published_version`.
  * `later: true` (8 papers) are held back: the demo drops them into the watched folder later, or the owner uploads them.
    Nothing that is not held back cites them.
  * Two papers are `mine` (author "Maya Lind"); three have two files (a journal and a preprint copy); two are `needs_check`.
* `references`: a list of `{"paper": id}` (a library paper, always older or the same year) or `{"work": id}` (an outside work in `works`).
  12–30 per paper; 0–8 point into the library, the rest to the 216 outside `works`. Each work has `open_pdf` (about a third).
* `answers`: 12 question/answer pairs. `answer` carries `[n]` marks pointing at `sources` in order; each source's `text`
  is printed on that page of that paper's PDF (the tests check it). One has `"enough": false` (the library doesn't say).
  `keywords` widen what `DemoServices.answer()` matches.

Optional fields I added beyond the contract: `summary`, `tldr`, `sections`, `pages`, `world_citations`, `open_pdf` on works, `code`,
`keywords` on answers. `title_options` is a list of strings (as in the contract), not `{title, source}` objects.

## vectors.npz

`ids` (same papers as `library.json`), `vectors` (float16, L2-normalised, 1024-d), `map2` (n×2), `map3` (n×3), `model` (name).
Vectors come from `hf.co/mradermacher/specter3-base-GGUF:F16` through Ollama (`/api/embed`) on `"Title: …\n\nAbstract: …"`.
Positions come from UMAP (cosine, `random_state=7`), scaled uniformly into [-1, 1].
The UMAP settings are `n_neighbors=15, spread=3.0, min_dist=1.5`: the plain defaults gave tight knots that left most of the square empty.
Rebuild (needs Ollama with that model, `umap-learn`, `matplotlib` for the plot):

    .venv-demo/bin/python tools/make_demo.py --plot /tmp/map.png     # embed + UMAP
    .venv-demo/bin/python tools/make_demo.py --reuse                 # keep the vectors, redo only the map
    .venv-demo/bin/python tools/make_demo.py --dry                   # report only, write nothing

If you change an abstract or a title, rebuild, look at the plot, and run the tests.

## pdfs.py

A small PDF writer (standard library only; the standard-14 fonts, no font files).
Four looks: two journals, a conference, and `layout="preprint"` (one column, a stamp on the side; chosen automatically for preprints and theses).
Each PDF has exactly `pages` pages, the title at the top of page 1 (the mock GROBID finds papers by that), the abstract, section headings on the
pages `sections` says, a drawn chart or table on about half of the papers, the quoted answer sentences on their pages, and the reference list in
the exact form the mock GROBID produces (`Authors (year). Title. Venue.`). Output is deterministic and all 150 take about 6 s.

The body text is not real prose: it is the paper's own summary and abstract sentences, sentences built from the one-line summaries of the papers it
cites, and filler frames with the paper's keywords filled in. It reads like a paper at a glance but not on a close read. Only characters in
Windows-1252 may appear in titles, abstracts and author names.

## How it was written

The papers were written by hand in small field files (outside the repository); `library.json` is now the source of truth, edit it directly.
An assembly script filled the structure around them (ids, DOIs, page counts, references, owner state) with a seeded random generator.
