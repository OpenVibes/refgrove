<p align="center">
  <img src="brand/icon-256.png" alt="Refgrove icon: a small branch with three dots for blossoms" width="88" height="88">
</p>

<h1 align="center">Refgrove</h1>

<p align="center">
  <strong>Every paper near its kin.</strong><br>
  A self-hosted home for the research papers scattered over your computers.<br>
  It reads every PDF on your own machine, finds its real title, and puts it on a map beside the papers it belongs with.
</p>

<p align="center">
  <a href="https://refgrove.servewell.site/"><strong>Website</strong></a> ·
  <a href="https://github.com/OpenVibes/refgrove/releases/latest/download/Refgrove-android.apk">Android APK</a> ·
  <a href="https://github.com/OpenVibes/refgrove/releases/latest/download/Refgrove_demo.mp4">Demo film</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#connect-ai-agents-mcp">Agents</a> ·
  <a href="#security-and-privacy">Security</a>
</p>

<p align="center">
  <img src="docs/shots/map-dark.png" alt="The Refgrove map: about 150 papers as coloured dots in eight named groups, on a near-black background" width="100%">
</p>

Papers pile up as `1-s2.0-S2949.pdf`, `main(3).pdf` and `final_v2.pdf`, in Downloads, in project folders, on the old laptop. Refgrove gathers them into one
folder, works out what each one really is, groups them into topics, and draws a map where distance means similarity. When a new paper comes in, it lands next to
its nearest neighbours and the map settles around it. All of the reading, embedding, grouping and writing is done by open models on your server.

## Features

**Reading**
- **The real title, decided and not guessed.** Candidates come from GROBID, the page layout and the PDF's metadata; a local model settles disagreements. Every title shows its source, unsure ones are marked, and what you type is never overwritten.
- **Authors, abstract, sections and the full reference list**, with OCR for scanned pages.
- **Same work, one paper.** The arXiv copy and the published one, or two downloads of the same file, become one paper with two files.

**The map**
- **2D and 3D.** Each paper is a dot, sized by how often your library cites it and coloured by field, topic, year or reading status. Zoom in for topic names, then titles.
- **It stays put.** Old dots keep their places when papers arrive; topics keep their names and colours.
- **Drop a thought.** Type a sentence and a pin lands where that idea would sit, with the nearest papers lit up.
- **Between.** Pick two papers and see the ones that lead from one to the other.

**Connections**
- **Citations inside your library**, both ways, plus a link for every reference that has one (DOI, arXiv, an open copy).
- **Missing papers.** Works that several of your papers cite and you don't have, most cited first. *Get it* fetches an open copy when there is one.
- **Similar, and why.** "Shares 11 references; both about rooftop sensors."

**Using it**
- **Search** by words, by meaning, or inside the text of every PDF.
- **Ask** a question of the library, a topic or one paper. Answers use only passages from your papers, and each numbered source opens the PDF at that page. When the papers don't answer it, it says so.
- **Cite** one or many papers as BibTeX, RIS, IEEE, APA, MLA, Chicago or CSL-JSON. *Published work only* leaves preprints out and uses the published version when one is known.
- **A folder that outlives the app.** PDFs are stored under readable names in `storage/papers/`, with `storage/topics/` linking them by field and topic.
- **Activity with undo**, and a trash that keeps things for 30 days.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/shots/paper-dark.png" alt="A paper open in Refgrove: the PDF on the left, its one-sentence summary, five short fields and links on the right"><br><sub>A paper: the PDF beside what it says, what it cites and who cites it.</sub></td>
    <td width="50%"><img src="docs/shots/topics-dark.png" alt="The Topics page: fields as sections with topic cards, each with a one-line description and three covers"><br><sub>Topics, found in the library and named by a local model.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/shots/missing-dark.png" alt="The Missing page listing works cited by several papers in the library, with Get it and Link buttons"><br><sub>Missing: what your papers keep citing and you don't have.</sub></td>
    <td width="50%"><img src="docs/shots/ask-light.png" alt="The Ask page in the light theme: an answer with numbered sources under it"><br><sub>Ask: every claim has a numbered source (light theme).</sub></td>
  </tr>
</table>

<table>
  <tr>
    <td width="25%"><img src="docs/shots/phone/map.png" alt="Refgrove for Android: the map"></td>
    <td width="25%"><img src="docs/shots/phone/paper.png" alt="Refgrove for Android: a paper with its summary"></td>
    <td width="25%"><img src="docs/shots/phone/papers.png" alt="Refgrove for Android: the list of papers"></td>
    <td width="25%"><img src="docs/shots/phone/ask.png" alt="Refgrove for Android: an answer with its sources"></td>
  </tr>
</table>

Every paper in these pictures is made up. They come from `refgrove demo`.

## Quick start

You need a Linux machine with Docker (Compose v2) and [Ollama](https://ollama.com). A GPU makes summaries and answers much faster but isn't required.

1. Pull the two models: one that places papers on the map, one that writes.

```bash
ollama pull hf.co/mradermacher/specter3-base-GGUF:F16 && ollama pull qwen2.5:7b
```

2. Start the server and GROBID.

```bash
git clone https://github.com/OpenVibes/refgrove.git && cd refgrove && docker compose -f server/docker-compose.yml up -d --build
```

3. Open `http://<server>:8960/app/` and create the account. The first one owns the library, and registration closes after it.

4. Drop PDFs on the window, copy them into `storage/inbox/`, or run the gatherer below.

If your user id isn't 1000, or you want the papers in another folder, copy `server/.env.example` to `server/.env` and change it before step 2.

### Just looking?

The demo is a throwaway server with about 150 made-up papers. It needs Python 3.11+, and neither Docker nor any model:

```bash
uv venv && uv pip install -e . -r refgrove_server/engine/requirements.txt && .venv/bin/refgrove demo
```

Open `http://127.0.0.1:8961/app/` and sign in as `demo@example.com` / `demo-password-1`.

## Gather the papers on your computers

The gatherer is one Python file that your server hands out. It walks the folders you name, decides which PDFs are papers (and not receipts, slides or tickets),
shows you three lists (*papers*, *not sure*, *skipped, and why*) and sends only what you confirm. It never changes or moves the originals.

```bash
uv run http://100.64.0.1:8960/gather.py ~/Papers ~/Downloads --server http://100.64.0.1:8960
```

It asks for an API key with the scope `add` (make one in **Settings → AI access**). `--dry-run` sends nothing; `--watch` keeps looking for new PDFs.

## Connect AI agents (MCP)

Make a key in **Settings → AI access**, then:

```bash
claude mcp add --transport http refgrove http://100.64.0.1:8960/mcp --header "Authorization: Bearer rgk_YOUR_KEY"
```

```bash
codex mcp add refgrove --url http://100.64.0.1:8960/mcp --bearer-token-env-var REFGROVE_TOKEN
```

A `read` key gets 16 tools: search, passages with page numbers, similar papers, citations, missing works, citation export, what changed and more. A `full` key adds nine that
change things (add papers, tag, note, rename a topic, trash, undo). Every change is logged with the agent's name and can be undone.

## What happened, and alerts

Lists and searches take a time range, in the API and over MCP: `from`, `to` (a date, a time, or words such as `yesterday` and `last 7 days`) and `by=created|updated`. `changes` (`GET /api/v1/changes`) tells what was made, changed or deleted in that range, by you, an agent or Refgrove itself. A paper deleted for good stays listed there for 30 days with its title. What Refgrove does by itself (`paper.read`, `paper.failed`) and `paper.purged` are only there, not in the activity list, and send no alert. The rules are in [docs/CHANGES.md](docs/CHANGES.md).

With `NOTIFY_URL` and `NOTIFY_KEY` set, Refgrove posts an alert for each change to that address (`POST /api/v1/alerts`); without them it sends nothing. `refgrove.paper.created` needs an agent when the paper came through the `inbox/` folder; papers dropped there together are one alert ("12 new papers in the inbox"). All others are for information: `paper.created` from elsewhere, `paper.updated`, `.deleted`, `.restored`, `.merged`, `.split`, `topic.created`, `.updated`, `.merged`, `.deleted`, `.restored`, `field.updated`, `work.dismissed` and `.restored` (a missing work).

## Settings

Everything in `server/.env` is optional. The ones people change:

| Variable | Default | What it does |
|---|---|---|
| `REFGROVE_STORAGE` | `../storage` | The folder that holds your papers |
| `REFGROVE_UID`, `REFGROVE_GID` | `1000` | Who owns the files in it |
| `REFGROVE_BIND`, `REFGROVE_PORT` | `0.0.0.0`, `8960` | Where the server listens |
| `REFGROVE_ONLINE` | `off` | Look papers up in Crossref, OpenAlex and arXiv (also a switch in the app) |
| `REFGROVE_MODEL` | `qwen2.5:7b` | The Ollama model that writes summaries and answers |
| `REFGROVE_EMBED_MODEL` | SPECTER3 base (F16) | The Ollama model that places papers on the map |
| `REFGROVE_TZ` | `UTC` | Time zone for words such as `today`, e.g. `Europe/Berlin` |
| `NOTIFY_URL`, `NOTIFY_KEY` | empty | Where alerts about changes go, and the key for it; empty = off |
| `REFGROVE_GROBID_MEMORY` | `4g` | Memory limit for GROBID; give it 6 GB for a first import of hundreds of papers |

## How it works

```
 PDF ─► read pages ─► GROBID ─► decide the title ─► look up (optional) ─► SPECTER3 ─► on the map
         (+ OCR)      header,    GROBID · layout ·    Crossref, OpenAlex,    vector       │
                      references metadata · local LLM arXiv                               ▼
                                                                          topics · links · missing papers
                                                                          summary and passages (Ollama)
```

- **Similarity** comes from SPECTER3, a model trained on scientific papers. UMAP turns its vectors into the 2D and 3D maps, and each new layout starts from the last one.
- **Topics** are found by clustering the same vectors, with a small pull along citations, and named by the local model. Names you type and papers you move stay as you left them.
- **Citations** are matched by DOI, then arXiv id, then title.
- Each step of a paper is its own job, so the server can stop at any moment and carry on later. If GROBID or Ollama is down, papers wait for it and stay readable.

The database, covers and index are in the Docker volume `refgrove_data`. Your papers are ordinary files in `storage/`. Back up both.

## Security and privacy

- **PDFs never leave your server.** There is no telemetry.
- **Online lookups are off until you turn them on.** They send titles and DOIs (never PDFs or abstracts) to Crossref, OpenAlex and arXiv, for your papers and for the works they cite. For papers you mark as *yours*, the title isn't sent; only a DOI or arXiv id printed on them is.
- **Get it** downloads only copies that are legally open.
- **The server speaks plain HTTP.** Keep it on a private network such as Tailscale or WireGuard, or behind an HTTPS proxy, and don't open port 8960 to the internet or your LAN.
- **One library, one owner.** There are no separate libraries per person.
- Passwords are stored with scrypt; API keys and sessions only as hashes. Links to PDFs are signed and expire.
- The local model can be wrong. Summaries are marked with the model that wrote them, and answers show their sources so you can check.

## Android app

Map, reader, search, ask, cite and everything else the web app does, for Android 10 and later. Share a PDF or a link from any app into Refgrove. Papers you've opened stay readable offline; starred ones are never cleared to make room.
[Download the APK](https://github.com/OpenVibes/refgrove/releases/latest/download/Refgrove-android.apk), open it, and type your server's address.

## Development

```bash
uv venv && uv pip install -e '.[test]' -r refgrove_server/engine/requirements.txt && .venv/bin/python -m pytest -q
```

| Path | What's there |
|---|---|
| `refgrove_server/` | FastAPI server: `pipeline.py` (the steps), `library.py`, `search.py`, `mcp_tools.py`, `changes.py` (the activity log in the words of [docs/CHANGES.md](docs/CHANGES.md)), `notify.py` (alerts) |
| `refgrove_server/engine/` | Reading, titles, references, map, topics, citations; no server code |
| `refgrove_server/web/app/` | The web app: plain ES modules, no build step |
| `android/` | Kotlin and Jetpack Compose; `android/build.sh test\|debug\|release` |
| `server/` | Dockerfile, Compose file, `deploy.sh` (tests in the image, restarts only if they pass) |
| `CONTRACT.md` | The whole API; also at `/api/docs` on a running server |

[docs/PRODUCT.md](docs/PRODUCT.md) says how it should behave, [docs/INTERNALS.md](docs/INTERNALS.md) how it's put together.

## Built on

| | Used for | Licence |
|---|---|---|
| [SPECTER3](https://huggingface.co/allenai/SPECTER3-base) (Ai2) | Paper embeddings | Apache-2.0 |
| [GROBID](https://github.com/kermitt2/grobid) | Headers and references | Apache-2.0 |
| [Ollama](https://github.com/ollama/ollama) | Running the models | MIT |
| [Qwen2.5 7B](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct) | Summaries, names, answers | Apache-2.0 |
| [umap-learn](https://github.com/lmcinnes/umap), [scikit-learn](https://github.com/scikit-learn/scikit-learn) | Map and topics | BSD-3-Clause |
| [PDFium](https://pdfium.googlesource.com/pdfium/) via [pypdfium2](https://github.com/pypdfium2-team/pypdfium2), [pdf.js](https://github.com/mozilla/pdf.js) | Reading and showing PDFs | Apache-2.0 / BSD-3-Clause |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | OCR | Apache-2.0 |
| [Crossref](https://www.crossref.org), [OpenAlex](https://openalex.org), [arXiv](https://arxiv.org) | Optional lookups | Open metadata |

## License

[MIT](LICENSE)
