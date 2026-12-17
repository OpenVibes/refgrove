# Refgrove: what it is and how it behaves

**Every paper near its kin.** A self-hosted home for the research papers scattered over your computers. Drop PDFs in (or let the gatherer find them) and
Refgrove reads each one on your own machine: the real title from the page, authors, abstract and references. It groups papers into topics, draws a map
where similar papers sit close together, links the papers that cite each other, and redraws itself when a new paper comes in.

One library per server, one owner. Server port **8960**, web app `/app/`, Android app, MCP for agents. Nothing is uploaded anywhere: all reading, embedding,
grouping and writing is done by open models on the server. Online lookups (DOIs, citation counts) are a switch, and send only titles and DOIs.

## Words used everywhere

| Word | Meaning |
|---|---|
| paper | one work. Two PDFs of the same work (the arXiv copy and the published one, or two downloads) are one paper with two **files**. |
| field / topic | two levels of groups found in the library: "LLM security" › "Prompt injection detection". Every ready paper has one of each. |
| map | the dots. Distance means similarity of content. |
| link | paper A cites paper B, both in the library. |
| missing | a work your papers cite but you don't have. |
| gather | finding papers on a computer and sending them in. |

## What happens to a new PDF

It shows up at once (file name as title, a "reading" mark) and fills in live. Steps, each one restartable on its own:

1. **Read.** Text per page, page count, cover picture. Scanned or garbled pages go through OCR.
2. **Title and header.** GROBID reads the header and the reference list. The title is *decided*, not taken: candidates come from GROBID, the page layout (largest
   text on page 1), the PDF's metadata and, when they disagree, a local LLM that sees the first page. Junk is rejected ("Microsoft Word - final2", journal
   banners, "Accepted: 30 May 2025", file names). Every title has a source and a confidence; low ones carry a "check the title" mark with one-tap alternatives.
   What you type always wins and is never overwritten.
3. **Look up** (switch). DOI or title → Crossref, OpenAlex, arXiv. A hit counts only if title and first author (or year) really match. Gives venue, year, DOI, world citation
   count, the published version of a preprint and links.
4. **Same work?** Same DOI, arXiv id, or title + first author → joined to the existing paper as another file (undo splits it).
5. **Embed.** SPECTER3 (Ai2's open model for scientific papers) turns title + abstract into one vector.
6. **Link.** Its references are matched against the library (DOI, arXiv id, then title), and the library's references against it.
7. **Place.** It drops onto the map next to its nearest neighbours within seconds.
8. **Summarise.** A local LLM writes one sentence and five short fields: problem, approach, data, findings, limits. Passages are embedded for search and questions.

A little after the last new paper (45 s of quiet) the library **regroups**: topics, names, map, missing papers. The map must not jump: positions start from the old ones and the
new layout is rotated/scaled onto them, topics keep their id, name and colour when most of their papers stay, and the apps animate dots from old to new places.
Names you typed and papers you moved by hand stay put.

## Screens (web and Android have the same set)

- **Map** (the home screen). A dark field of dots, coloured by field, sized by how often the library cites them, with topic names floating over their groups. Pan, zoom, hover for title/year/authors, click to open
  a side card (bottom sheet on the phone). Zooming in reveals topic names, then short paper titles. Switches: *Similar* (faint lines to nearest neighbours), *Cites* (curved arrows between linked papers; selecting a paper lights up
  what it cites and who cites it in two colours), *2D/3D* (the same groups in space, drag to turn), colour by field / topic / year / status. A year slider plays the library through time.
  **Drop a thought:** type any sentence and a pin lands where that idea would sit, with the nearest papers lit up. **Between:** pick two papers and see the ones that lead from one to the other.
- **Topics.** Fields as sections, topics as cards: name, one line on what they share, count, year range, three covers. Open one for its papers. Rename, merge, move papers, pick a colour.
- **Papers.** The list: cover, title, authors, venue · year, badges (DOI, preprint, yours, check the title), links count. Search (words, meaning, or inside the text), filter by field, topic, year, status, tag, published/preprint, starred; sort. Select several → cite, tag, move, export, trash.
- **Paper.** Left: the PDF (pdf.js on the web, native renderer on Android). Right: one sentence, the five fields, links (DOI, arXiv, publisher, PDF, code), *Similar* with a reason ("shares 11 references; both about tool-result poisoning"),
  *Cites* and *Cited by* inside the library, the full reference list where every entry is a link (opens the paper if you have it, otherwise DOI/arXiv/search, with "get it" when an open copy exists), notes, tags, status, where the file was found.
- **Missing.** Works cited by two or more of your papers that you don't have, most cited first, with who cites them. *Get it* downloads a legal open copy when there is one. Dismiss.
- **Ask.** A question to the library, a topic or one paper. The answer uses only retrieved passages and marks every claim with a numbered source that opens the PDF at that page. Says so when the papers don't answer it.
- **Cite.** BibTeX, RIS, IEEE, APA, MLA, Chicago, CSL-JSON for one or many papers. Switch "published work only": leaves preprints out, and swaps in the published version when one is known, listing what was left out.
- **Add** (a "+" everywhere): drop files or a folder, paste an arXiv id / DOI / link, or copy the gatherer's one-line command. Progress per file.
- **Activity** with undo; **Trash** (30 days); **Settings**: lookups switch, models and their state, AI access (API keys, ready-made MCP commands), sessions, storage, password.
- ⌘K jumps to any paper, topic or action. `/` focuses search. `?` lists shortcuts.

Empty state: one friendly screen with the three ways to add papers. No fake data in a real library.

## On disk

`storage/` is the owner's folder and stays readable without Refgrove:

```
storage/
  papers/   Goal-Guided Generative Prompt Injection Attack (Zhang 2025).pdf     the files, named by title
  topics/   LLM security/Prompt injection/…  links to ../papers, rebuilt after every regroup
  inbox/    anything dropped here is taken in (watched); an optional origins.json says where files came from
  trash/    30 days
```
Files are only ever moved inside `storage/`. Renames happen when the title becomes certain or is edited.

## The gatherer

`/gather.py` is one Python file (dependency: pypdfium2; `uv run` fetches it by itself). It walks the folders you name, decides which PDFs are papers (abstract, references, DOI, venue marks, length; not receipts, slides, forms, tickets, IDs, lecture notes), prints three lists: **papers**,
**not sure**, **skipped, and why**, and sends only what you confirm. Already-known files are recognised by hash and only add a "found at". It never changes or moves the originals. `--watch` keeps looking; `--dry-run` sends nothing.

## Look

Forest near-black and one colour: blossom. Calm and flat inside the app; the map is where the life is. No glows behind panels, no gradients, no purple "AI" look, small radii, hairlines.

| Token | Value | |
|---|---|---|
| ink | `#0D110E` | page |
| panel | `#141A16` | cards, bars |
| raised | `#1B231E` | menus, inputs |
| line | `#26302A` | hairlines |
| text | `#EEF1EA` | |
| muted | `#93A096` | |
| blossom | `#FF9DB0` | the accent: primary buttons (ink text), selection, the pin |
| leaf | `#8FD694` | added, done, "cites" arrows |
| amber | `#F2C14E` | check the title, preprint |
| coral | `#FF6B5E` | errors, delete |

Display face: **Bricolage Grotesque** (OFL, self-hosted). Text: **Inter**. Codes, years, counts: **JetBrains Mono**. Paper titles in the reading pane: **Source Serif 4**. There is a light theme too (paper `#F6F5EF`, ink `#17201A`, accent text `#B83A57`); follows the system, with a switch.

Field colours on the map (dark): `#FF9DB0 #7FC8F8 #F2C14E #8FD694 #C9A6FF #FF9F6B #5FD6C4 #E6E08A #F58BD0 #9DB2FF #B9C4A8 #D9A07C`; topics use their field's colour, with labels telling them apart.

Words on screen are short, plain and specific. Never "AI-powered", "seamless", "unlock".
