"""Writes the PDFs of the made-up library: `write_pdf(data, paper, path, layout=None)`.

Standard library only. The PDF is written by hand (the 14 standard fonts, one content stream per page), laid out in two
columns (one for the preprint look) on a line grid, so that headings and the sentences the prepared answers quote land on
the pages the data says. Body text is assembled from each paper's own abstract and summary plus plain connecting sentences.
"""

from __future__ import annotations

import random
import re
import zlib
from typing import Any

# widths of characters 32..255 (Windows-1252) in 1/1000 em, two base-36 digits each
WIDTHS_PACKED = {
    "Times-Roman": "6Y99BCDWDWN5LM509999DWFO6Y996Y7QDWDWDWDWDWDWDWDWDWDW7Q7QFOFOFOCCPLK2IJIJK2GZFGK2K299ATK2GZOPK2K2FGK2IJFGGZK2K2Q8K2K2GZ997Q99D1DW99CCDWCCDWCC99DWDW7Q7QDW7QLMDWDWDWDW99AT7QDWDWK2DWDWCCDC5KDCF1L5DWL599DWCCRSDWDW99RSFG99OPL5GZL5L59999CCCC9QDWRS99R8AT99K2L5CCK26Y99DWDWDWDW5KDW99L47ODWFO99L499B4FO8C8C99DWCL6Y998C8MDWKUKUKUCCK2K2K2K2K2K2OPIJGZGZGZGZ99999999K2K2K2K2K2K2K2FOK2K2K2K2K2K2FGDWCCCCCCCCCCCCIJCCCCCCCCCC7Q7Q7Q7QDWDWDWDWDWDWDWFODWDWDWDWDWDWDWDW",
    "Times-Bold": "6Y99FFDWDWRSN57Q9999DWFU6Y996Y7QDWDWDWDWDWDWDWDWDWDW9999FUFUFUDWPUK2IJK2K2IJGZLMLMATDWLMIJQ8K2LMGZLMK2FGIJK2K2RSK2K2IJ997Q99G5DW99DWFGCCFGCC99DWFG7Q99FG7QN5FGDWFGFGCCAT99FGDWK2DWDWCCAY64AYEGL5DWL599DWDWRSDWDW99RSFG99RSL5IJL5L59999DWDW9QDWRS99RSAT99K2L5CCK26Y99DWDWDWDW64DW99KR8CDWFU99KR99B4FU8C8C99FGF06Y998C96DWKUKUKUDWK2K2K2K2K2K2RSK2IJIJIJIJATATATATK2K2LMLMLMLMLMFULMK2K2K2K2K2GZFGDWDWDWDWDWDWK2CCCCCCCCCC7Q7Q7Q7QDWFGDWDWDWDWDWFUDWFGFGFGFGDWFGDW",
    "Times-Italic": "6Y99BODWDWN5LM5Y9999DWIR6Y996Y7QDWDWDWDWDWDWDWDWDWDW9999IRIRIRDWPKGZGZIJK2GZGZK2K299CCIJFGN5IJK2GZK2GZDWFGK2GZN5GZFGFGAT7QATBQDW99DWDWCCDWCC7QDWDW7Q7QCC7QK2DWDWDWDWATAT7QDWCCIJCCCCATB47NB4F1L5DWL599DWFGOPDWDW99RSDW99Q8L5FGL5L59999FGFG9QDWOP99R8AT99IJL5ATFG6YATDWDWDWDW7NDW99L47ODWIR99L499B4IR8C8C99DWEJ6Y998C8MDWKUKUKUDWGZGZGZGZGZGZOPIJGZGZGZGZ99999999K2IJK2K2K2K2K2IRK2K2K2K2K2FGGZDWDWDWDWDWDWDWIJCCCCCCCCCC7Q7Q7Q7QDWDWDWDWDWDWDWIRDWDWDWDWDWCCDWCC",
    "Helvetica": "7Q7Q9VFGFGOPIJ5B9999ATG87Q997Q7QFGFGFGFGFGFGFGFGFGFG7Q7QG8G8G8FGS7IJIJK2K2IJGZLMK27QDWIJFGN5K2LMIJLMK2IJGZK2IJQ8IJIJGZ7Q7Q7QD1FG99FGFGDWFGFG7QFGFG6666DW66N5FGFGFGFG99DW7QFGDWK2DWDWDW9A789AG8L5FGL566FG99RSFGFG99RSIJ99RSL5GZL5L5666699999QFGRS99RSDW99Q8L5DWIJ7Q99FGFGFGFG78FG99KHAAFGG899KH99B4G8999999FGEX7Q9999A5FGN6N6N6GZIJIJIJIJIJIJRSK2IJIJIJIJ7Q7Q7Q7QK2K2LMLMLMLMLMG8LMK2K2K2K2IJIJGZFGFGFGFGFGFGOPDWFGFGFGFG7Q7Q7Q7QFGFGFGFGFGFGFGG8GZFGFGFGFGDWFGDW",
    "Helvetica-Bold": "7Q99D6FGFGOPK26M9999ATG87Q997Q7QFGFGFGFGFGFGFGFGFGFG9999G8G8G8GZR3K2K2K2K2IJGZLMK27QFGK2GZN5K2LMIJLMK2IJGZK2IJQ8IJIJGZ997Q99G8FG99FGGZFGGZFG99GZGZ7Q7QFG7QOPGZGZGZGZATFG99GZFGLMFGFGDWAT7SATG8L5FGL57QFGDWRSFGFG99RSIJ99RSL5GZL5L57Q7QDWDW9QFGRS99RSFG99Q8L5DWIJ7Q99FGFGFGFG7SFG99KHAAFGG899KH99B4G8999999GZFG7Q9999A5FGN6N6N6GZK2K2K2K2K2K2RSK2IJIJIJIJ7Q7Q7Q7QK2K2LMLMLMLMLMG8LMK2K2K2K2IJIJGZFGFGFGFGFGFGOPFGFGFGFGFG7Q7Q7Q7QGZGZGZGZGZGZGZG8GZGZGZGZGZFGGZFG",
}

FONTS = ["Times-Roman", "Times-Bold", "Times-Italic", "Helvetica", "Helvetica-Bold", "Courier"]
RES = {f: f"F{i + 1}" for i, f in enumerate(FONTS)}
WIDTHS = {f: [int(s[i:i + 2], 36) for i in range(0, len(s), 2)] for f, s in WIDTHS_PACKED.items()}
WIDTHS["Courier"] = [600] * 224


def enc(text: str) -> bytes:
    return text.replace("−", "-").replace(" ", " ").encode("cp1252", "replace")


def tw(text: str, font: str, size: float) -> float:
    w = WIDTHS[font]
    return sum(w[c - 32] if 32 <= c < 256 else 0 for c in enc(text)) * size / 1000


def esc(text: str) -> str:
    out = []
    for c in enc(text):
        out.append(chr(c) if 32 <= c < 127 and chr(c) not in "\\()" else f"\\{c:03o}")
    return "".join(out)


def wrap(text: str, font: str, size: float, width: float, indent: float = 0.0, hang: float = 0.0) -> list[str]:
    """Greedy line breaking on spaces; the first line is `indent` shorter, the others `hang`."""
    lines, cur = [], ""
    avail = width - indent
    for word in text.split():
        trial = f"{cur} {word}" if cur else word
        if cur and tw(trial, font, size) > avail:
            lines.append(cur)
            cur, avail = word, width - hang
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


# ------------------------------------------------------------------ the PDF file

class Page:
    def __init__(self) -> None:
        self.ops: list[str] = []
        self.cols: list[tuple[float, float, int]] = []   # (x, top y, lines)

    def text(self, x: float, y: float, s: str, font: str, size: float, color: tuple = (0, 0, 0), spacing: float = 0.0, matrix: str = "") -> None:
        pos = matrix or f"1 0 0 1 {x:.2f} {y:.2f} Tm"
        tws = f" {spacing:.3f} Tw" if spacing else ""
        self.ops.append(f"BT /{RES[font]} {size} Tf {color[0]} {color[1]} {color[2]} rg {pos}{tws} ({esc(s)}) Tj ET")

    def rect(self, x: float, y: float, w: float, h: float, fill: tuple | None = None, stroke: tuple | None = None, lw: float = 0.5) -> None:
        op = f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re"
        if fill:
            self.ops.append(f"{fill[0]} {fill[1]} {fill[2]} rg {op} f")
        if stroke:
            self.ops.append(f"{stroke[0]} {stroke[1]} {stroke[2]} RG {lw} w {op} S")

    def line(self, x1: float, y1: float, x2: float, y2: float, color: tuple = (0, 0, 0), lw: float = 0.5) -> None:
        self.ops.append(f"{color[0]} {color[1]} {color[2]} RG {lw} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S")

    def poly(self, pts: list[tuple[float, float]], color: tuple, lw: float = 1.0) -> None:
        d = " ".join(f"{x:.2f} {y:.2f} {'m' if i == 0 else 'l'}" for i, (x, y) in enumerate(pts))
        self.ops.append(f"{color[0]} {color[1]} {color[2]} RG {lw} w {d} S")


def pdf_bytes(pages: list[Page], size: tuple[float, float], title: str, author: str, year: int) -> bytes:
    objs: list[bytes] = []
    n_fonts = len(FONTS)
    first_page = 4 + n_fonts
    fonts = " ".join(f"/{RES[f]} {4 + i} 0 R" for i, f in enumerate(FONTS))
    kids = " ".join(f"{first_page + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    hexs = lambda s: "<FEFF" + s.encode("utf-16-be").hex() + ">"  # noqa: E731
    objs.append(f"<< /Title {hexs(title)} /Author {hexs(author)} /Creator (Refgrove demo) /CreationDate (D:{year:04d}0601120000Z) >>".encode())
    for f in FONTS:
        objs.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{f} /Encoding /WinAnsiEncoding >>".encode())
    for i, pg in enumerate(pages):
        data = zlib.compress("\n".join(pg.ops).encode("latin-1"), 6)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] /Resources << /Font << {fonts} >> >> "
                    f"/Contents {first_page + 2 * i + 1} 0 R >>".encode())
        objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offsets:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


# ------------------------------------------------------------------ looks

A4, LETTER = (595.3, 841.9), (612.0, 792.0)
LOOKS: dict[str, dict[str, Any]] = {
    "journal-a": dict(size=A4, ml=54, mr=54, top=74, bottom=66, cols=2, gap=20, fs=9.6, lead=11.9, accent=(0.55, 0.10, 0.20),
                      hfont="Helvetica-Bold", hs=8.6, caps=True, justify=True, indent=10),
    "journal-b": dict(size=A4, ml=48, mr=48, top=84, bottom=64, cols=2, gap=22, fs=10, lead=12.4, accent=(0.06, 0.36, 0.38),
                      hfont="Helvetica-Bold", hs=10, caps=False, justify=True, indent=9),
    "conference": dict(size=LETTER, ml=54, mr=54, top=58, bottom=58, cols=2, gap=18, fs=9.4, lead=11.3, accent=(0, 0, 0),
                       hfont="Times-Bold", hs=10, caps=True, justify=True, indent=9),
    "preprint": dict(size=A4, ml=100, mr=72, top=74, bottom=74, cols=1, gap=0, fs=11, lead=14.4, accent=(0.5, 0.05, 0.05),
                     hfont="Times-Bold", hs=12, caps=False, justify=False, indent=14),
}
INSTITUTES = ["Brindle Point Institute", "Calder Marsh Laboratory", "Halden Centre for Applied Studies", "Institute for Small Systems",
              "Northfold School of Technology", "Ostrava Fen Research Station", "Tamarind Quay Institute", "Lowmoor Observatory Group",
              "Pellam Institute for Field Methods", "Senna Valley Laboratory", "Westerly Marsh Centre", "Mirabel Institute of Measurement"]
CATEGORY = {"ocean": "physics.ao-ph", "bird": "q-bio.PE", "batter": "cond-mat.mtrl-sci", "tree": "q-bio.PE", "handwrit": "cs.CV",
            "robot": "cs.RO", "sleep": "q-bio.NC", "database": "cs.DC"}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def pick_look(paper: dict[str, Any]) -> str:
    if paper.get("kind") == "preprint" or (paper.get("published") == "preprint" and paper.get("arxiv")) or paper.get("kind") == "thesis":
        return "preprint"
    if paper.get("kind") == "conference":
        return "conference"
    return "journal-a" if zlib.crc32((paper.get("venue") or paper["id"]).encode()) % 2 == 0 else "journal-b"


class Flow:
    """Pages of grid lines. A paragraph never crosses a page; it may cross from the first column to the second."""

    def __init__(self, look: dict[str, Any], title: str, running: str) -> None:
        self.look, self.title, self.running = look, title, running
        self.pages: list[Page] = []
        self.p = -1
        self.c = self.i = 0
        sw = look["size"][0] - look["ml"] - look["mr"]
        self.cw = (sw - look["gap"] * (look["cols"] - 1)) / look["cols"]
        self.body_h = look["size"][1] - look["top"] - look["bottom"]

    @property
    def page(self) -> Page:
        return self.pages[-1]

    def open_page(self, front_h: float = 0.0) -> None:
        lk = self.look
        pg = Page()
        self.pages.append(pg)
        self.p += 1
        n = int((self.body_h - front_h) / lk["lead"])
        top = lk["size"][1] - lk["top"] - front_h
        pg.cols = [(lk["ml"] + k * (self.cw + lk["gap"]), top, n) for k in range(lk["cols"])]
        self.c = self.i = 0
        if self.p > 0:
            self.furniture(pg, self.p + 1)

    def furniture(self, pg: Page, number: int) -> None:
        lk, (w, h) = self.look, self.look["size"]
        ink = (0.35, 0.35, 0.35)
        if lk["cols"] == 1:
            pg.text(w / 2 - 6, 38, str(number), "Times-Roman", 10, ink)
            return
        left = number % 2 == 0
        pg.text(lk["ml"], h - 40, (self.running if left else self.title)[:88], "Helvetica", 7.4, ink)
        pg.line(lk["ml"], h - 46, w - lk["mr"], h - 46, lk["accent"], 0.6)
        label = str(number)
        pg.text(w - lk["mr"] - tw(label, "Helvetica-Bold", 8), 36, label, "Helvetica-Bold", 8, ink)

    def room(self) -> int:
        cols = self.page.cols
        return cols[self.c][2] - self.i + sum(n for _, _, n in cols[self.c + 1:])

    def pos(self) -> int:
        return sum(n for _, _, n in self.page.cols[:self.c]) + self.i

    def capacity(self) -> int:
        return sum(n for _, _, n in self.page.cols)

    def skip_to(self, offset: int) -> None:
        """Leave the rest blank up to `offset` lines from the page start."""
        cols, left = self.page.cols, offset
        for k, (_, _, n) in enumerate(cols):
            if left <= n or k == len(cols) - 1:
                self.c, self.i = k, min(left, n)
                return
            left -= n

    def where(self) -> tuple[float, float]:
        x, top, n = self.page.cols[self.c]
        if self.i >= n:
            if self.c + 1 >= len(self.page.cols):
                raise Overflow
            self.c, self.i = self.c + 1, 0
            x, top, n = self.page.cols[self.c]
        return x, top - (self.i + 0.78) * self.look["lead"]

    def put(self, s: str, font: str, size: float, dx: float = 0.0, color: tuple = (0, 0, 0), spacing: float = 0.0) -> None:
        x, y = self.where()
        self.page.text(x + dx, y, s, font, size, color, spacing)
        self.i += 1

    def paragraph(self, lines: list[str], justify: bool, indent: float) -> None:
        lk = self.look
        for k, ln in enumerate(lines):
            dx = indent if k == 0 else 0.0
            sp = 0.0
            if justify and k < len(lines) - 1 and " " in ln:
                sp = max(0.0, (self.cw - dx - tw(ln, "Times-Roman", lk["fs"])) / ln.count(" "))
            self.put(ln, "Times-Roman", lk["fs"], dx, spacing=sp if sp < 4 else 0.0)

    def heading(self, text: str, number: int | None) -> None:
        lk = self.look
        if self.room() < 5:
            self.skip_to(self.capacity())
        elif self.page.cols[self.c][2] - self.i < 5:
            self.skip_to(sum(n for _, _, n in self.page.cols[:self.c + 1]))
        label = (f"{number}  " if number else "") + (text.upper() if lk["caps"] else text)
        self.i += 1
        self.put(label, lk["hfont"], lk["hs"], color=lk["accent"])


# ------------------------------------------------------------------ page one

def _centered(pg: Page, y: float, s: str, font: str, size: float, x0: float, w: float, color: tuple = (0, 0, 0)) -> None:
    pg.text(x0 + (w - tw(s, font, size)) / 2, y, s, font, size, color)


def _block(pg: Page, lines: list[str], x: float, y: float, font: str, size: float, lead: float, width: float = 0.0, justify: bool = False,
           color: tuple = (0, 0, 0)) -> float:
    for k, ln in enumerate(lines):
        sp = 0.0
        if justify and k < len(lines) - 1 and " " in ln:
            sp = max(0.0, (width - tw(ln, font, size)) / ln.count(" "))
        pg.text(x, y - k * lead, ln, font, size, color, spacing=sp if sp < 3 else 0.0)
    return y - len(lines) * lead


def _people(paper: dict[str, Any], rng: random.Random) -> tuple[str, str]:
    names = paper["authors"]
    homes = rng.sample(INSTITUTES, min(2, len(names), 2))
    marks = "¹²"
    who = [f"{a}{marks[min(k * len(homes) // len(names), len(homes) - 1)]}" for k, a in enumerate(names)]
    line = ", ".join(who[:-1]) + (" and " if len(who) > 1 else "") + who[-1]
    return line, "   ".join(f"{marks[k]} {h}" for k, h in enumerate(homes))


def _plain(who: str, homes: str) -> tuple[str, str]:
    for m in "\u00b9\u00b2":
        who = who.replace(m, "")
    return who, "; ".join(re.sub(r"^[\u00b9\u00b2] ", "", x) for x in homes.split("   "))


def _dates(paper: dict[str, Any]) -> str:
    k = zlib.crc32(paper["id"].encode())
    m = k % 12
    return f"Received {1 + k % 27} {MONTHS[m]} {paper['year'] - (1 if m < 4 else 0)}; accepted {1 + (k >> 4) % 27} {MONTHS[(m + 4) % 12]} {paper['year']}"


def front(name: str, pg: Page, paper: dict[str, Any], lk: dict[str, Any], rng: random.Random) -> float:
    """Draws the title block and abstract of page 1; returns the height it takes below the top margin."""
    W, H = lk["size"]
    x0, tw_ = lk["ml"], W - lk["ml"] - lk["mr"]
    y0 = H - lk["top"]
    venue = paper.get("venue") or ""
    who, homes = _people(paper, rng)
    abstract, kw = paper["abstract"], ", ".join(paper["keywords"][:6])
    doi = paper.get("doi")
    if name == "preprint":
        ident = paper.get("arxiv") or "0000.00000"
        field = paper.get("field", "").lower()
        cat = next((v for k, v in CATEGORY.items() if k in field), "cs.DL")
        month = (zlib.crc32(paper["id"].encode()) >> 3) % 12
        stamp = f"arXiv:{ident}v1  [{cat}]  {1 + zlib.crc32(paper['id'].encode()) % 27} {MONTHS[month]} {paper['year']}"
        pg.text(0, 0, stamp, "Helvetica", 11, (0.45, 0.45, 0.45), matrix=f"0 1 -1 0 {x0 - 52:.1f} {H / 2 - tw(stamp, 'Helvetica', 11) / 2:.1f} Tm")
        y = y0 - 20
        for ln in wrap(paper["title"], "Times-Bold", 17, tw_):
            _centered(pg, y, ln, "Times-Bold", 17, x0, tw_)
            y -= 21
        y -= 6
        who, homes = _plain(who, homes)
        for ln in wrap(who, "Times-Roman", 12, tw_):
            _centered(pg, y, ln, "Times-Roman", 12, x0, tw_)
            y -= 15
        y -= 4
        for ln in wrap(homes, "Times-Italic", 9.5, tw_):
            _centered(pg, y, ln, "Times-Italic", 9.5, x0, tw_)
            y -= 12
        y -= 14
        _centered(pg, y, "Abstract", "Times-Bold", 11, x0, tw_)
        y -= 16
        y = _block(pg, wrap(abstract, "Times-Roman", 10, tw_ - 56), x0 + 28, y, "Times-Roman", 10, 12.8, tw_ - 56, True)
        y -= 6
        y = _block(pg, wrap("Keywords: " + kw, "Times-Italic", 9.5, tw_ - 56), x0 + 28, y, "Times-Italic", 9.5, 12)
        return y0 - y + 14
    if name == "journal-a":
        pg.text(x0, H - 40, (venue or "Journal").upper(), "Helvetica-Bold", 8.4, lk["accent"])
        right = f"Vol. {paper['year'] - 2004}  ·  {paper['year']}"
        pg.text(W - lk["mr"] - tw(right, "Helvetica", 8), H - 40, right, "Helvetica", 8, (0.35, 0.35, 0.35))
        pg.rect(x0, H - 47, tw_, 2.2, fill=lk["accent"])
        y = y0 - 10
        for ln in wrap(paper["title"], "Times-Bold", 19, tw_):
            pg.text(x0, y, ln, "Times-Bold", 19)
            y -= 23
        y -= 3
        for ln in wrap(who, "Times-Roman", 10.5, tw_):
            pg.text(x0, y, ln, "Times-Roman", 10.5)
            y -= 13
        y = _block(pg, wrap(homes, "Times-Italic", 8.3, tw_), x0, y - 1, "Times-Italic", 8.3, 10.2, color=(0.3, 0.3, 0.3))
        y -= 5
        pg.line(x0, y, x0 + tw_, y, lk["accent"], 0.6)
        y -= 14
        pg.text(x0, y, "ABSTRACT", "Helvetica-Bold", 8, lk["accent"])
        y = _block(pg, wrap(abstract, "Times-Roman", 9.2, tw_ - 60), x0 + 60, y, "Times-Roman", 9.2, 11.4, tw_ - 60, True)
        y -= 4
        pg.text(x0, y - 8, "KEYWORDS", "Helvetica-Bold", 8, lk["accent"])
        y = _block(pg, wrap(kw, "Times-Italic", 9, tw_ - 60), x0 + 60, y - 8, "Times-Italic", 9, 11)
        y -= 6
        pg.line(x0, y, x0 + tw_, y, lk["accent"], 0.6)
        if doi:
            pg.text(x0, 40, f"doi:{doi}", "Helvetica", 7.4, (0.35, 0.35, 0.35))
        return y0 - y + 12
    if name == "journal-b":
        pg.rect(0, H - 52, W, 52, fill=lk["accent"])
        pg.text(x0, H - 31, venue or "Journal", "Helvetica-Bold", 12, (1, 1, 1))
        right = f"{paper['year']}"
        pg.text(W - lk["mr"] - tw(right, "Helvetica-Bold", 12), H - 31, right, "Helvetica-Bold", 12, (1, 1, 1))
        y = y0 - 8
        for ln in wrap(paper["title"], "Helvetica-Bold", 16.5, tw_):
            pg.text(x0, y, ln, "Helvetica-Bold", 16.5, (0.08, 0.1, 0.1))
            y -= 20
        y -= 4
        for ln in wrap(who, "Helvetica", 9.6, tw_):
            pg.text(x0, y, ln, "Helvetica", 9.6)
            y -= 12
        y = _block(pg, wrap(homes, "Helvetica", 7.4, tw_), x0, y - 1, "Helvetica", 7.4, 9.4, color=(0.35, 0.35, 0.35))
        y = _block(pg, [_dates(paper)], x0, y - 2, "Helvetica", 7.4, 9.4, color=(0.35, 0.35, 0.35))
        y -= 8
        lines = wrap(abstract, "Times-Roman", 9.6, tw_ - 24)
        box_h = 28 + len(lines) * 12 + 14
        pg.rect(x0, y - box_h, tw_, box_h, fill=(0.93, 0.95, 0.95))
        pg.rect(x0, y - box_h, 3, box_h, fill=lk["accent"])
        pg.text(x0 + 12, y - 15, "Abstract", "Helvetica-Bold", 9, lk["accent"])
        _block(pg, lines, x0 + 12, y - 29, "Times-Roman", 9.6, 12, tw_ - 24, True)
        y -= box_h + 12
        y = _block(pg, wrap("Keywords: " + kw, "Helvetica", 8, tw_), x0, y, "Helvetica", 8, 10, color=(0.25, 0.25, 0.25))
        if doi:
            pg.text(x0, 40, f"https://doi.org/{doi}", "Helvetica", 7.4, (0.35, 0.35, 0.35))
        return y0 - y + 8
    pg.text(x0, H - 36, f"Proc. {venue}, {paper['year']}" if venue else f"Proceedings, {paper['year']}", "Times-Italic", 9, (0.3, 0.3, 0.3))
    y = y0 - 8
    for ln in wrap(paper["title"], "Times-Bold", 16, tw_):
        _centered(pg, y, ln, "Times-Bold", 16, x0, tw_)
        y -= 19.5
    y -= 6
    who, homes = _plain(who, homes)
    for ln in wrap(who, "Times-Roman", 11, tw_):
        _centered(pg, y, ln, "Times-Roman", 11, x0, tw_)
        y -= 13.5
    for ln in wrap(homes, "Times-Italic", 9, tw_):
        _centered(pg, y, ln, "Times-Italic", 9, x0, tw_)
        y -= 11
    y -= 12
    _centered(pg, y, "Abstract", "Times-Bold", 10, x0, tw_)
    y -= 13
    y = _block(pg, wrap(abstract, "Times-Italic", 9.2, tw_ - 40), x0 + 20, y, "Times-Italic", 9.2, 11, tw_ - 40, True)
    y -= 5
    y = _block(pg, wrap("Keywords: " + kw, "Times-Roman", 9, tw_ - 40), x0 + 20, y, "Times-Roman", 9, 11)
    if doi:
        pg.text(x0, 36, f"doi:{doi}", "Times-Roman", 7.6, (0.35, 0.35, 0.35))
    return y0 - y + 10


# ------------------------------------------------------------------ figures and tables

def _nice(v: float) -> str:
    return f"{v:.0f}" if abs(v) >= 100 else f"{v:.1f}" if abs(v) >= 10 else f"{v:.2f}"


def figure(pg: Page, x: float, top: float, w: float, h: float, rng: random.Random, labels: list[str], accent: tuple, kind: str) -> None:
    """A small plot in the box from (x, top) down h points: bars, two lines, or a cloud with its trend."""
    ink, soft = (0.15, 0.15, 0.15), (0.78, 0.78, 0.78)
    left, bottom = x + 30, top - h + 18
    right, up = x + w - 6, top - 8
    pg.line(left, bottom, right, bottom, ink, 0.6)
    pg.line(left, bottom, left, up, ink, 0.6)
    top_v = rng.choice([10, 20, 50, 100])
    for k in range(5):
        yy = bottom + (up - bottom) * k / 4
        if k:
            pg.line(left, yy, right, yy, soft, 0.3)
        pg.text(x + 4, yy - 2, _nice(top_v * k / 4), "Helvetica", 6, ink)
    n = rng.randint(4, 6)
    if kind == "bars":
        vals = [rng.uniform(0.25, 0.95) for _ in range(n)]
        slot = (right - left) / n
        for k, v in enumerate(vals):
            pg.rect(left + k * slot + slot * 0.18, bottom, slot * 0.64, (up - bottom) * v, fill=accent if k % 2 == 0 else (0.62, 0.62, 0.62))
            lab = labels[k % len(labels)][:11]
            pg.text(left + k * slot + slot * 0.5 - tw(lab, "Helvetica", 5.8) / 2, bottom - 9, lab, "Helvetica", 5.8, ink)
    else:
        for s, col in enumerate((accent, (0.45, 0.45, 0.45))):
            base, pts = rng.uniform(0.2, 0.5), []
            for k in range(n + 3):
                base = min(0.95, max(0.05, base + rng.uniform(-0.08, 0.14 if s == 0 else 0.07)))
                pts.append((left + (right - left) * (0.04 + 0.92 * k / (n + 2)), bottom + (up - bottom) * base))
            if kind == "dots":
                for px, py in pts:
                    pg.rect(px - 1.5, py - 1.5, 3, 3, fill=col)
            if kind != "dots" or s == 0:
                pg.poly(pts, col, 1.1)
        for k in range(0, n + 3, 2):
            lab = str(k + 1)
            pg.text(left + (right - left) * (0.04 + 0.92 * k / (n + 2)) - 2, bottom - 9, lab, "Helvetica", 5.8, ink)


def table(pg: Page, x: float, top: float, w: float, lead: float, rng: random.Random, labels: list[str], head: str) -> int:
    cols = ["n", "Median", "IQR"]
    rows = [(labels[k % len(labels)].capitalize()[:22], str(rng.randint(12, 480)), _nice(rng.uniform(0.4, 62)), _nice(rng.uniform(0.1, 14)))
            for k in range(rng.randint(4, 6))]
    y = top - lead * 0.8
    pg.line(x, top - 2, x + w, top - 2, (0, 0, 0), 0.8)
    pg.text(x + 2, y, head, "Times-Bold", 8.2)
    for k, c in enumerate(cols):
        pg.text(x + w - (3 - k) * 46 + 40 - tw(c, "Times-Bold", 8.2), y, c, "Times-Bold", 8.2)
    pg.line(x, y - 4, x + w, y - 4, (0, 0, 0), 0.4)
    for r in rows:
        y -= lead
        pg.text(x + 2, y, r[0], "Times-Roman", 8.2)
        for k, c in enumerate(r[1:]):
            pg.text(x + w - (3 - k) * 46 + 40 - tw(c, "Times-Roman", 8.2), y, c, "Times-Roman", 8.2)
    pg.line(x, y - 4, x + w, y - 4, (0, 0, 0), 0.8)
    return len(rows) + 2


# ------------------------------------------------------------------ body text

FRAMES: dict[str, list[str]] = {
    "intro": [
        "Much of the earlier work on {k0} treats {k1} as a fixed background rather than something to be measured {c1}.",
        "Several groups have approached {k0} from the side of {k1} {c1}, {c2}, but their results are hard to compare because the set-ups differ.",
        "In this paper we ask what can be said about {k0} when the only inputs are {k2} and a modest budget.",
        "The question is not new. {a1} and colleagues {c1} raised it for {k1} in {y1}, and it has come back in several forms since {c2}.",
        "We make three contributions: a plain statement of the problem for {k0}, a method described in enough detail to repeat, and an account of where it fails.",
        "A practical reader will want to know what this costs, what it needs and what it cannot do, and we try to answer each in turn.",
        "Work on {T} has gathered many informal habits around {k1}; we write down the ones that matter here.",
        "Our starting point was a plain observation: records of {k0} are usually kept for some other purpose and only later pressed into service.",
        "Nothing here depends on {k3}, but it explains why the problem looked easier at first than it turned out to be.",
        "People who work with {k1} will recognise the difficulty at once; people who do not tend to underestimate it {c1}.",
        "For a long time the standard answer was to collect more {k2}. That is rarely possible, and it is not what we did.",
        "The motivation is practical. Those who maintain {k0} told us what they could not do with the tools they had, and this paper starts from that list.",
        "A short example shows the difficulty: two careful people looking at the same {k1} can reasonably disagree, and the disagreement grows with scale.",
        "The aim is a modest one, to make {k0} a little easier to check and a little harder to get wrong.",
    ],
    "related": [
        "{a1} et al. {c1} is the closest earlier study; it works at a different scale and with different assumptions.",
        "The literature on {k0} is spread over several communities, and its terms are not always used in the same way {c1}, {c2}.",
        "Surveys such as {a2} {c2} give a broad picture of {T}; we do not repeat them here.",
        "Earlier approaches to {k1} fall into two groups: those that start from {k2}, and those that start from what people already keep {c1}.",
        "Our work differs from {a1} {c1} in what it asks of {k1}, and from {a2} {c2} in how much it assumes in advance.",
        "A recurring problem in this literature is that {k0} is judged on the data it was built from {c1}. We try to avoid that here.",
        "Several results on {k3} are relevant, though they were obtained for other purposes {c1}, {c2}.",
        "Earlier reports agree on the broad picture of {k0} but not on the details {c1}; we return to the points of disagreement later.",
        "To our knowledge the combination of {k1} and {k2} has not been studied in this way before, although each part has a long history {c1}.",
        "Work in neighbouring areas, notably on {k3}, supplies useful tools {c2}, and we borrow from it where we can.",
    ],
    "methods": [
        "We fixed the analysis plan before looking at {k0}, and kept to it except where noted below.",
        "Every step is described so that a reader with the same {k1} could repeat it; the settings we used are listed with each result.",
        "Choices that mattered were checked by changing them one at a time and running the whole analysis again.",
        "Where a standard procedure for {k0} existed we used it unchanged {c1}, so that differences in the results are not caused by differences in set-up.",
        "Records with obvious faults in {k1} were removed before any statistics were computed; the number removed is given with each result.",
        "We report medians and interquartile ranges unless stated otherwise, because {k2} is skewed.",
        "A short pilot with a handful of {k1} records settled the main parameters. Those records are not used in the results.",
        "The second stage takes the output of the first as it is, without tuning on {k3}.",
        "All timings and counts were taken by the people who ran the work, and checked by a second person who had not seen the results.",
        "Following {a1} {c1}, we keep {k0} separate from {k1} until the final step, which makes the intermediate results easier to inspect.",
        "Missing values were left missing. Filling them in would have made {k2} look better than it is.",
        "Parameters were chosen on one half of the records and fixed before the other half was opened.",
        "The procedure has two settings that matter, one for {k1} and one for {k2}; we give the range we tried for both.",
    ],
    "results": [
        "The main result held in every subset we examined, though its size varied.",
        "Differences between groups were small compared with the spread inside each group, so we avoid ranking individual cases.",
        "Removing the largest {k1} effects did not change the picture, which suggests the result is not driven by a few extreme records.",
        "Our numbers are of the same order as those of {a1} {c1}, although the settings are not identical.",
        "We also looked for an effect of {k2}; nothing stood out against the noise.",
        "The cases where our method and the reference disagreed most are worth a closer look, and we describe them below.",
        "Taken alone, {k0} explains part of the variation, and {k1} explains a different part; together they account for most of it.",
        "The pattern for {k3} is weaker but points the same way as the main result.",
        "Repeating the analysis on the held-out half gave results within the spread reported here.",
        "Compared with the simplest baseline for {k0}, the gain is clearest where {k1} is poor and smallest where it is good.",
        "Most of the improvement comes early; after the first few steps additional {k2} adds little.",
        "The ordering of the methods is the same under every setting we tried, which is more reassuring than any single number.",
    ],
    "limits": [
        "We did not test {k0} outside the conditions described above, and we would be wary of applying the numbers elsewhere.",
        "Several choices, such as the handling of {k1}, are defensible in more than one way; we chose the simplest.",
        "The people who collected the {k2} records knew what we were looking for, which may have shaped what was kept.",
        "None of this changes the main finding, but it narrows what we can claim for {k0}.",
        "A reader should not take the agreement with {a1} {c1} as proof that the two set-ups measure the same thing.",
        "The sample is small for {k3}, and the intervals in the tables are wide for that reason.",
        "We see two threats to the result. One is selection: the records that survive are not a random draw. The other is drift, which we could only partly rule out.",
        "It is possible that a different choice of {k1} would reverse the smaller effects; the larger ones are unlikely to change.",
        "Costs were counted in our own time and equipment and will differ elsewhere.",
    ],
    "end": [
        "We have described {k0} and what it takes to carry it out with {k1}. The result is modest but, we think, useful.",
        "The most useful next step is a longer record, kept by people other than ourselves.",
        "Further work should test {k2} in settings we could not reach, and compare it with the approach of {a1} {c1}.",
        "We hope the details above are enough for others to repeat and improve the work on {k0}.",
        "Whether the approach carries over to {k3} is an open question, and one we would like to see answered.",
        "Questions about {k1} remain, but they are now questions that can be put to data.",
    ],
}
FRAMES["intro"] = FRAMES.get("intro", []) + [
    "The problem has two halves. One is getting good {k1}; the other is knowing how good it is once you have it.",
    "{a1} {c1} described the situation for {k0} in {y1}. Much has changed since then, but the central difficulty has not.",
    "We came to {k0} from the side of {k2}, and the questions we ask reflect that background.",
    "It is tempting to answer with a larger study of {k1}. We argue that a smaller one, done carefully, tells us more.",
    "Why does this matter? Because decisions about {T} are made now, with whatever {k1} is at hand {c1}.",
    "In what follows, {k0} means the thing itself and not the models of it; the distinction is easy to lose.",
    "Readers who know {k3} will find the set-up familiar. The differences are in what we keep and what we throw away.",
    "Most reports describe what worked. We also describe what we tried and dropped, since for {k1} the dropped attempts are informative."
]

FRAMES["related"] = FRAMES.get("related", []) + [
    "{a1} {c1} and {a2} {c2} use different words for what is essentially the same quantity, and part of our work is to line them up.",
    "The older literature on {k0} is mostly descriptive {c1}; quantitative comparisons only became common once {k2} was widely available.",
    "A fair summary is that {k1} is well understood in the laboratory and poorly understood outside it {c1}, {c2}.",
    "We leave aside work on {k3} unless it bears directly on {k0}.",
    "The same idea appears in work on {k2} under another name {c1}; we point out the overlap where it matters.",
    "Some of the work cited above reports only aggregate results, which makes {k1} difficult to compare in detail {c2}.",
    "Methodological papers on {k0} {c1} are fewer than one would expect, given how often the method is used.",
    "Because the field is small, many results on {k1} rest on a handful of groups and records {c1}, {c2}."
]

FRAMES["methods"] = FRAMES.get("methods", []) + [
    "Each record of {k0} was checked against its source before use, and corrected records are flagged in the released data.",
    "To keep {k1} comparable between sites we wrote a short protocol, which was followed by everyone who contributed {k2}.",
    "The comparison with {k3} uses exactly the same inputs as the main analysis; only the final step differs.",
    "We deliberately chose a simple model for {k0}. More flexible ones fit better on the data we had and worse on the data we held back.",
    "Where several reasonable settings existed for {k1} we ran all of them and report the spread.",
    "The software is small enough to read in an afternoon, and it does nothing to {k2} that is not described in the text.",
    "Before the main run, two of us independently reproduced the pilot results for {k0} from the written description alone.",
    "Inputs were rounded as little as possible. Where rounding was unavoidable, as for {k1}, we say so.",
    "Timing and cost were recorded for every run, since a method for {k0} that nobody can afford will not be used.",
    "Records of {k2} came in several formats; we converted them to one and kept a log of every conversion.",
    "Ethical approval was not needed for {k0}, but we followed the usual rules on consent and data handling where people were involved."
]

FRAMES["results"] = FRAMES.get("results", []) + [
    "The uncertainty in {k0} is dominated by {k1}, not by the method; more records would narrow the intervals only slowly.",
    "Looking at individual cases, the method behaves sensibly in most and strangely in a few, and the strange ones share an obvious feature.",
    "A reader might expect {k2} to matter more than it does. In our records the effect is small and not consistent.",
    "Results for {k3} are reported separately, since the numbers are not directly comparable.",
    "Splitting by {k1} changes the size of the result but not its direction.",
    "The ranking at the top is stable. Below it, differences are within the noise and should not be over-read.",
    "Agreement with the reference is highest in the middle of the range and lowest at the extremes, as one would expect for {k0}.",
    "Running time was not a limit for {k1}; all runs finished on a single ordinary machine.",
    "Where earlier work {c1} gives numbers, ours fall in the same range, which we take as a sign that nothing is badly wrong.",
    "A simple summary of the table is that {k0} helps most when {k2} is scarce.",
    "In every comparison the confidence intervals overlap less than we expected.",
    "When we replaced {k1} with a cruder version, most of the benefit disappeared."
]

FRAMES["limits"] = FRAMES.get("limits", []) + [
    "The study was done by a small team, and some choices about {k0} reflect what we knew how to do.",
    "Our data on {k1} are from a limited set of places and times; the results may not carry over.",
    "A reasonable objection is that {k2} was never tested directly. We agree, and we list it as open.",
    "We cannot exclude that part of the effect comes from {k3}; the design does not separate the two.",
    "The numbers are best read as ranges. A single figure for {k0} would suggest more precision than we have.",
    "Not everything that failed is described in detail here; the supporting material lists the rest.",
    "Several of our colleagues would have chosen differently for {k1}, and we have tried to make the effect of that visible.",
    "A longer record would show whether the pattern for {k0} is steady or only a feature of the years we covered.",
    "Our comparison with {a1} {c1} is indirect, because the data are not shared."
]

FRAMES["end"] = FRAMES.get("end", []) + [
    "Three lessons stand out. Measure {k0} early, keep the raw {k1}, and write down what was left out.",
    "For readers who want one sentence: {k0} can be done well with modest means, provided the checks on {k1} are not skipped.",
    "We thank everyone who contributed {k2}, often without being asked twice.",
    "The approach is not a replacement for {k3}; it is a way of getting a first answer sooner and knowing how far to trust it.",
    "If this work is useful, it will be because others can repeat it, find its mistakes and do {k0} better.",
    "We close with a caution: results for {k1} depend on details that are easy to omit from a paper, and we have tried not to."
]

FRAMES["gen"] = [
    "The details are given in the supporting material.",
    "This is the simplest choice that works, which is the reason we made it.",
    "None of this is difficult, but all of it takes time.",
    "Readers who want the full procedure for {k0} will find it in the supporting material.",
    "A second reading of the records of {k1} turned up a few errors, which were corrected.",
    "The choice was made before the results were known.",
    "We found it useful to keep a written log of every decision about {k2}.",
    "Several of these points are obvious in hindsight.",
    "Where the text says that something is small, we mean that it is smaller than the spread between repeated runs.",
    "We have tried to describe {k0} in the order in which the work was done, not the order in which it was understood.",
    "Others may disagree with parts of this account, and we would be glad to hear how.",
    "The same procedure was followed throughout, with one exception noted below.",
    "Differences of this size are common in work on {k1} and should not be over-read.",
    "A simple check of {k2} was run at every stage.",
    "Figures are rounded; the released data have the full values.",
    "This follows the usual practice for {k0} {c1}.",
    "A detail that is easy to miss concerns {k3}.",
    "In practice this took longer than planned.",
    "We say more about this in the discussion.",
    "The result does not depend on any one record of {k1}.",
    "Comparable care is needed for {k2}.",
    "That is the part of the work we are least sure about."
]

SHORT = ["We return to this below.", "Details follow.", "None of these choices changed the outcome.", "The same holds for {k1}.", "This is discussed next.",
         "The reasons are given below.", "Both are described in turn.", "This matters for {k0}.", "We checked this directly.",
         "The effect on {k2} was small.", "The difference is slight.", "This is typical.", "Nothing more is needed here.", "See the text for the settings.",
         "We come back to {k3} later."]
OPENERS = ["In practice, ", "Put plainly, ", "For this reason, ", "At the same time, ", "On a first reading, ", "Taken together, ", "Seen from the data, ",
           "As a result, ", "In short, ", "More precisely, "]
ROLES = [("intro", r"intro|background|motivat|overview|why|problem|context"), ("related", r"related|prior|earlier|history|literature"),
         ("limits", r"limit|threat|caveat|fail|where|lesson|reflect|worr|discuss|weak"), ("end", r"conclu|summary|outlook|next|closing"),
         ("results", r"result|finding|evaluat|experiment|outcome|measure|numbers|performance|test|analysis|comparison|answer")]


def role_of(title: str) -> str:
    t = title.lower()
    return next((r for r, rx in ROLES if re.search(rx, t)), "methods")


def sentences(text: str | None) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", (text or "").strip()) if s]



# Combinatorial filler: subject + predicate + optional tail gives hundreds of distinct, plain sentences per paper.
SUBJ = ["Records of {k0}", "Our measurements of {k1}", "The {k2} data", "Readings of {k3}", "Our statements about {k0}", "Comparisons of {k0} with {k1}",
        "Notes on {k2}", "The figures for {k1}", "All the series of {k3}", "Values of {k0}", "Our estimates of {k2}", "The first results on {k1}",
        "Early values of {k3}", "The numbers for {k0}", "Differences in {k2}", "Summaries of {k1}"]
PRED = ["were checked twice before they were used", "were kept apart from the rest until the final step", "are described in the supporting material",
        "varied more between sites than within them", "were rounded as little as possible", "are reported with their ranges and not only their means",
        "were read by a second person who had not seen the first reading", "changed little when we dropped the most extreme cases",
        "were stored in the form in which they arrived", "agree with earlier reports in sign but not always in size",
        "were the part of the work that took longest", "were the hardest to compare between groups", "depend on choices that are easy to overlook",
        "are listed in the tables at the end", "needed a correction that we describe below", "were repeated whenever a doubt remained"]
TAIL = ["", "", "", ", as the figures show", ", which is why we give ranges", ", though not by a wide margin", ", and we say so wherever it matters",
        ", in line with what {a1} {c1} found", ", a point also made by {a2} {c2}", ", which we did not expect at the start"]


def combo(voice: "Voice") -> str:
    r = voice.rng
    return voice.fmt(f"{r.choice(SUBJ)} {r.choice(PRED)}{r.choice(TAIL)}.")


class Voice:
    """Sentences for one paper: its own words first, then plain connecting sentences with its keywords and citations filled in."""

    VERBS = ["report that", "find that", "show that", "note that", "argue that", "observe that"]

    def __init__(self, data: Any, paper: dict[str, Any], rng: random.Random) -> None:
        self.rng, self.p = rng, paper
        self.kw = [k.lower() for k in paper["keywords"]] or [paper["topic"].lower()]
        while len(self.kw) < 4:
            self.kw.append(paper["topic"].lower())
        refs = []
        for n, r in enumerate(paper["references"], 1):
            w = data.by_id.get(r["paper"]) if r.get("paper") else data.work_by_id[r["work"]]
            refs.append((n, w))
        self.refs = refs or [(1, paper)]
        self.near = [x for x in refs if x[1]["id"] in data.by_id] or self.refs
        s, ab = paper.get("summary") or {}, sentences(paper["abstract"])
        digits = [x for x in ab if re.search(r"\d", x)]
        own_related = []
        for n, w in refs:
            surname = w["authors"][0].split()[-1]
            if w["id"] in data.by_id and w.get("tldr"):
                t = w["tldr"].rstrip(".")
                t = t[0].lower() + t[1:] if t[1:2].islower() else t
                own_related.append(f"{surname} et al. [{n}] {rng.choice(self.VERBS)} {t}.")
            else:
                own_related.append(rng.choice([f"The usual starting point is {surname} [{n}], {w['title']}.",
                                               f"For background we follow {surname} ({w['year']}) [{n}], {w['title']}.",
                                               f"{w['title']} [{n}] is the reference most often used for this."]))
        rng.shuffle(own_related)
        self.own = {"intro": [s.get("problem"), ab[0]], "methods": [s.get("approach"), s.get("data")], "results": [s.get("findings"), *digits[:2]],
                    "limits": [s.get("limits")], "end": [paper.get("tldr"), ab[-1]], "related": own_related[:9]}
        self.queue: dict[str, list[str]] = {}
        self.used: set[str] = set()
        self.said: set[str] = set()
        self.sec_titles = [x["title"].lower() for x in paper["sections"]]

    def fmt(self, frame: str) -> str:
        r = self.rng
        k = r.sample(self.kw, 4) if len(self.kw) >= 4 else self.kw[:4]
        (n1, w1), (n2, w2) = r.choice(self.near), r.choice(self.refs)
        last = lambda w: w["authors"][0].split()[-1]  # noqa: E731
        s = frame.format(k0=k[0], k1=k[1], k2=k[2], k3=k[3], T=self.p["topic"].lower(), F=self.p["field"].lower(), c1=f"[{n1}]", c2=f"[{n2}]",
                         a1=last(w1), a2=last(w2), y1=w1["year"])
        if r.random() < 0.15 and not frame.startswith(("{", "A ", "We", "The", "This", "In ", "It ")):
            s = r.choice(OPENERS) + s[0].lower() + s[1:]
        return s[0].upper() + s[1:]

    def next(self, role: str) -> str:
        q = self.queue.setdefault(role, [])
        if not q:
            own = [x for x in self.own.get(role, []) if x and x not in self.used]
            frames = FRAMES[role][:] + FRAMES["gen"][:]
            if self.used & set(frames):
                frames = [f for f in frames if f not in self.used] or FRAMES[role][:]
            self.rng.shuffle(frames)
            if role == "intro" and len(self.sec_titles) > 2 and not self.used:
                t = self.sec_titles
                frames.insert(min(3, len(frames)), f"The paper is organised as follows: {t[1]}, then {t[2]}" + (f", then {t[-2]}" if len(t) > 4 else "") +
                              f", and finally {t[-1]}.")
            q.extend([*own, *frames])
        s = q.pop(0)
        self.used.add(s)
        out = s if "{" not in s else self.fmt(s)
        if out in self.said or (role != "related" and self.rng.random() < 0.3):
            for _ in range(30):
                out = combo(self)
                if out not in self.said:
                    break
        self.said.add(out)
        return out

    def short(self) -> str:
        for _ in range(12):
            out = self.fmt(self.rng.choice(SHORT))
            if out not in self.said:
                break
        self.said.add(out)
        return out

    def paragraph(self, role: str, max_lines: int, width: float, size: float, indent: float, first: list[str] | None = None) -> list[str]:
        """Sentences wrapped into at most `max_lines` lines (fewer when nothing else fits); [] when not even a short one does."""
        want, got, best = self.rng.randint(3, 6), list(first or []), []
        if got:
            best = wrap(" ".join(got), "Times-Roman", size, width, indent)
        while len(got) < want or not best:
            s = self.next(role)
            trial = wrap(" ".join([*got, s]), "Times-Roman", size, width, indent)
            if len(trial) > max_lines:
                for _ in range(8):
                    s = self.short()
                    trial = wrap(" ".join([*got, s]), "Times-Roman", size, width, indent)
                    if len(trial) <= max_lines:
                        break
                else:
                    break
            got.append(s)
            best = trial
            if len(best) >= max_lines:
                break
        return best if len(best) <= max_lines else []


# ------------------------------------------------------------------ putting a paper together

class Overflow(Exception):
    pass


def reference_lines(data: Any, paper: dict[str, Any], width: float, size: float) -> list[list[str]]:
    out = []
    for n, r in enumerate(paper["references"], 1):
        w = data.by_id[r["paper"]] if r.get("paper") else data.work_by_id[r["work"]]
        raw = f"{', '.join(w['authors'])} ({w['year']}). {w['title']}. {w.get('venue') or 'arXiv'}."
        out.append(wrap(f"[{n}] {raw}", "Times-Roman", size, width, hang=16))
    return out


def compose(data: Any, paper: dict[str, Any], name: str, slack: int) -> list[Page]:
    lk = LOOKS[name]
    rng = random.Random(zlib.crc32(paper["id"].encode()) + slack)
    n_pages = paper["pages"]
    running = f"{paper['authors'][0].split()[-1]}{' et al.' if len(paper['authors']) > 1 else ''}  ·  {paper['year']}"
    flow = Flow(lk, paper["title"][:80], running)
    voice = Voice(data, paper, rng)
    first = Page()
    front_h = front(name, first, paper, lk, rng)
    flow.open_page(front_h)
    flow.page.ops[:0] = first.ops
    ref_size = lk["fs"] - 1.3
    refs = reference_lines(data, paper, flow.cw, ref_size)
    need = 2 + sum(len(r) for r in refs) + slack
    caps = [int((flow.body_h - front_h) / lk["lead"]) * lk["cols"]] + [int(flow.body_h / lk["lead"]) * lk["cols"]] * (n_pages - 1)
    end_at = sum(caps) - need
    if end_at < caps[0] + 20:
        raise Overflow
    pending: dict[int, list[str]] = {}
    for a in data.answers:
        for s in a["sources"]:
            if s["paper"] == paper["id"]:
                pending.setdefault(s["page"], []).append(s["text"])
    secs = sorted(enumerate(paper["sections"], 1), key=lambda t: (t[1]["page"], t[0]))
    figs = {}
    kinds = ["bars", "lines", "dots"]
    if zlib.crc32(paper["id"].encode()) % 2 == 0:
        figs[1 + rng.randrange(max(1, n_pages - 2))] = ("fig", rng.choice(kinds))
    if n_pages >= 5 and rng.random() < 0.5:
        figs.setdefault(1 + rng.randrange(n_pages - 2), ("tab", ""))
    counters = {"fig": 0, "tab": 0}
    role = "intro"
    done_before = 0
    for k in range(n_pages):
        if k:
            flow.open_page()
        text_end = max(0, min(caps[k], end_at - done_before))
        done_before += caps[k]
        if text_end == 0:
            break
        events: list[tuple[int, str, Any]] = []
        starts = [s for s in secs if s[1]["page"] == k + 1]
        for j, s in enumerate(starts):
            if j == 0:
                off = 0 if k == 0 or rng.random() < 0.6 else int(text_end * rng.uniform(0.2, 0.5))
            else:
                off = int(text_end * (0.35 + 0.5 * j / len(starts)))
            events.append((min(off, max(0, text_end - 14)), "h", s))
        if k in figs:
            kind, shape = figs[k]
            h = 15 if kind == "fig" else 11
            if lk["cols"] == 2:
                n1 = flow.page.cols[0][2]
                if text_end > n1 + h + 6 and flow.page.cols[1][2] - h > 8:
                    events.append((n1, "b", (kind, shape, h)))
            elif text_end > 30 + h:
                h = 17
                events.append((int(text_end * rng.uniform(0.3, 0.55)), "b", (kind, shape, h)))
        events.sort(key=lambda e: (e[0], e[1]))
        asked = False

        def text_until(offset: int) -> None:
            nonlocal asked
            while offset - flow.pos() >= 1:
                gap = offset - flow.pos()
                first_par = None
                if pending.get(k + 1) and not asked and gap >= 9:
                    asked = True
                    first_par = pending[k + 1]
                    lines = para_with(first_par, min(gap, 14))
                else:
                    lines = voice.paragraph(role, min(gap, rng.randint(8, 14)), flow.cw, lk["fs"], lk["indent"])
                if not lines:
                    flow.skip_to(offset)
                    return
                flow.paragraph(lines, lk["justify"], lk["indent"])

        def para_with(sentences_: list[str], limit: int) -> list[str]:
            lead = voice.next(role)
            got = [lead, *sentences_]
            lines = wrap(" ".join(got), "Times-Roman", lk["fs"], flow.cw, lk["indent"])
            tail = voice.next(role)
            if len(wrap(" ".join([*got, tail]), "Times-Roman", lk["fs"], flow.cw, lk["indent"])) <= limit:
                lines = wrap(" ".join([*got, tail]), "Times-Roman", lk["fs"], flow.cw, lk["indent"])
            if len(lines) > min(flow.room(), limit + 4):
                raise Overflow
            return lines

        for off, kind, what in events:
            text_until(off)
            if kind == "h":
                num, sec = what
                role = role_of(sec["title"])
                flow.heading(sec["title"], num)
            else:
                bk, shape, h = what
                col = flow.page.cols[1] if lk["cols"] == 2 else None
                if lk["cols"] == 2:
                    flow.c, flow.i = 1, 0
                    x, top, _ = col
                else:
                    x, top, _ = flow.page.cols[0]
                    top -= flow.i * lk["lead"]
                counters[bk] += 1
                w = flow.cw if lk["cols"] == 2 else flow.cw * 0.8
                if bk == "fig":
                    figure(flow.page, x + (flow.cw - w) / 2, top, w, (h - 2.4) * lk["lead"], rng, voice.kw, lk["accent"], shape)
                    cap = f"Figure {counters[bk]}. {voice.kw[0].capitalize()} against {voice.kw[1]}; the second series is the reference. Values are medians."
                else:
                    table(flow.page, x, top, w, lk["lead"] * 0.92, rng, voice.kw, f"Table {counters[bk]}")
                    cap = f"Table {counters[bk]}. Summary by {voice.kw[2]}; n is the number of records."
                flow.i += h - 2
                for ln in wrap(cap, "Times-Italic", lk["fs"] - 1, w):
                    flow.put(ln, "Times-Italic", lk["fs"] - 1, (flow.cw - w) / 2 if lk["cols"] == 1 else 0)
        text_until(text_end)
        flow.skip_to(text_end)
        if text_end < caps[k] or k == n_pages - 1:
            break
    # the reference list starts where the text stopped and runs on to the end of the last page
    if flow.room() < 6:
        if flow.p + 1 >= n_pages:
            raise Overflow
        flow.open_page()
    flow.heading("References", None)
    for entry in refs:
        for line in entry:
            x, top, n = flow.page.cols[flow.c]
            if flow.i >= n and flow.c + 1 >= len(flow.page.cols):
                if flow.p + 1 >= n_pages:
                    raise Overflow
                flow.open_page()
            flow.put(line, "Times-Roman", ref_size, 0 if line.startswith("[") else 16)
    if len(flow.pages) != n_pages:
        raise Overflow
    return flow.pages


def write_pdf(data: Any, paper: dict[str, Any], path: Any, layout: str | None = None) -> None:
    """Writes `paper` as a PDF of exactly `paper["pages"]` pages. `layout`: journal-a, journal-b, conference or preprint (default: by the paper)."""
    name = layout or pick_look(paper)
    for slack in (2, 4, 7, 11, 16, 24):
        try:
            pages = compose(data, paper, name, slack)
            break
        except Overflow:
            continue
    else:
        raise ValueError(f"{paper['id']}: the text does not fit {paper['pages']} pages")
    from pathlib import Path
    Path(path).write_bytes(pdf_bytes(pages, LOOKS[name]["size"], paper["title"], ", ".join(paper["authors"]), paper["year"]))
