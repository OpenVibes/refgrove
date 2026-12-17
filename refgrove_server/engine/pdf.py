"""Reading PDFs with pypdfium2: text per page, page-1/2 lines with their size, a cover picture."""
from __future__ import annotations

import ctypes
import io
import re
import statistics

import pypdfium2 as pdfium
import pypdfium2.raw as raw

LINE_PAGES = 2
LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}


def read(path) -> dict:
    out = {"pages": 0, "texts": [], "meta": {"title": None, "author": None, "created": None},
           "lines": [], "garbled": False, "scanned": False, "problem": None}
    try:
        doc = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as e:
        out["problem"] = "The PDF can't be opened" + (" (it is encrypted)." if "password" in str(e).lower() else ".")
        return out
    try:
        out["pages"] = len(doc)
        meta = doc.get_metadata_dict()
        out["meta"] = {"title": _clean(meta.get("Title")) or None, "author": _clean(meta.get("Author")) or None,
                       "created": _pdf_date(meta.get("CreationDate"))}
        images = 0
        for i in range(len(doc)):
            page = doc[i]
            try:
                tp = page.get_textpage()
                text = fix_text(tp.get_text_range())
                out["texts"].append(text)
                if i < LINE_PAGES:
                    out["lines"].extend(_lines(page, tp, i + 1))
                if len(text.strip()) < 80 and _has_image(page):
                    images += 1
                tp.close()
            finally:
                page.close()
        out["scanned"] = out["pages"] > 0 and images >= max(1, out["pages"] // 2)
        out["garbled"] = is_garbled(" ".join(out["texts"][:3]))
    except Exception as e:  # a broken file must never stop the reader
        out["problem"] = f"Only part of the PDF could be read ({type(e).__name__})."
    finally:
        doc.close()
    return out


def fix_text(text: str) -> str:
    for k, v in LIGATURES.items():
        text = text.replace(k, v)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x02", "-").replace("­", "")
    text = text.replace("￾", "").replace("\x00", "")
    if any("\ud800" <= c <= "\udfff" for c in text):  # half characters from broken fonts: join the pairs, drop the rest
        text = text.encode("utf-16", "surrogatepass").decode("utf-16", "ignore")
    return text


def is_garbled(text: str) -> bool:
    """Text that came out as nonsense: (cid:..) codes, private-use glyphs, or almost no real words."""
    t = text.strip()
    if len(t) < 200:
        return False
    if t.count("(cid:") > 20:
        return True
    odd = sum(1 for c in t if 0xE000 <= ord(c) <= 0xF8FF or c == "�")
    if odd / len(t) > 0.05:
        return True
    tokens = re.findall(r"\S+", t)
    wordlike = sum(1 for w in tokens if re.fullmatch(r"[A-Za-zÀ-ÿ][a-zà-ÿ'\-]{1,}[.,;:)]?", w))
    return wordlike / max(1, len(tokens)) < 0.35


def words(texts) -> int:
    return sum(len(re.findall(r"\w+", t)) for t in texts)


def cover(path, width=480) -> bytes:
    img = page_image(path, 1, dpi=None, width=width)
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=78)
    return buf.getvalue()


def page_image(path, page, dpi=200, width=None):
    """Page `page` (1-based) as a PIL image, at `dpi`, or scaled to `width` pixels."""
    doc = pdfium.PdfDocument(str(path))
    try:
        p = doc[page - 1]
        scale = width / p.get_width() if width else dpi / 72
        img = p.render(scale=scale).to_pil().convert("RGB")
        p.close()
        return img
    finally:
        doc.close()


def _lines(page, tp, number):
    """Lines of one page: text, visual size (median glyph height in pt), bold, box as fractions of the page (y from the top)."""
    pw, ph = page.get_width(), page.get_height()
    n = tp.count_chars()
    lines, cur = [], []
    rect = raw.FS_RECTF()
    for i in range(n):
        ch = chr(raw.FPDFText_GetUnicode(tp, i) or 32)
        if ch in "\r\n":
            if cur:
                lines.append(cur)
            cur = []
            continue
        size = 0.0
        box = None
        if not ch.isspace() and raw.FPDFText_GetLooseCharBox(tp, i, rect):
            size = abs(rect.top - rect.bottom)
            box = (rect.left, rect.bottom, rect.right, rect.top)
        weight = raw.FPDFText_GetFontWeight(tp, i)
        cur.append((ch, size, weight, box, _font_bold(tp, i)))
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:
        text = fix_text("".join(c[0] for c in ln)).strip()
        if not text:
            continue
        sizes = [c[1] for c in ln if c[1] > 0]
        boxes = [c[3] for c in ln if c[3]]
        if not sizes or not boxes:
            continue
        x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
        x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
        letters = [c for c in ln if c[0].isalpha()]
        bold = bool(letters) and sum(1 for c in letters if c[2] >= 600 or c[4]) > len(letters) / 2
        out.append({"page": number, "text": text, "size": round(statistics.median(sizes), 2), "bold": bold,
                    "x": round(x0 / pw, 4), "y": round(1 - y1 / ph, 4), "w": round((x1 - x0) / pw, 4),
                    "h": round((y1 - y0) / ph, 4)})
    return out


_font_buf = ctypes.create_string_buffer(256)


def _font_bold(tp, i):
    flags = ctypes.c_int()
    n = raw.FPDFText_GetFontInfo(tp, i, _font_buf, 256, ctypes.byref(flags))
    name = _font_buf.raw[: max(0, n - 1)].decode("latin-1", "ignore").lower() if n else ""
    return "bold" in name or "black" in name or "heavy" in name or name.endswith(("-bd", ",bold", "-b", ".b", "mbx12", "bx10", "bx12"))


def _has_image(page) -> bool:
    for obj in page.get_objects(max_depth=1):
        if obj.type == raw.FPDF_PAGEOBJ_IMAGE:
            return True
    return False


def _clean(s):
    if not s:
        return ""
    return re.sub(r"\s+", " ", fix_text(str(s))).strip()


def _pdf_date(s):
    m = re.match(r"(?:D:)?(\d{4})(\d{2})?(\d{2})?", s or "")
    if not m:
        return None
    y, mo, d = m.group(1), m.group(2) or "01", m.group(3) or "01"
    return f"{y}-{mo}-{d}"
