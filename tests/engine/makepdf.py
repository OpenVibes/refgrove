"""A tiny PDF writer for tests: text lines in Helvetica at given sizes and places, plus an optional Info title."""


def _esc(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages, title=None, width=612, height=792):
    """pages: [[(text, size, x, y_from_top, bold)]] -> PDF bytes."""
    objs = []

    def add(body):
        objs.append(body)
        return len(objs)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    pages_id = len(objs) + 1 + 2 * len(pages)  # filled in after the pages
    kids = []
    for lines in pages:
        ops = []
        for text, size, x, y, is_bold in lines:
            ops.append(f"BT /{'F2' if is_bold else 'F1'} {size} Tf {x} {height - y} Td ({_esc(text)}) Tj ET")
        stream = "\n".join(ops).encode("latin-1")
        content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {width} {height}] "
                        f"/Resources << /Font << /F1 {font} 0 R /F2 {bold} 0 R >> >> /Contents {content} 0 R >>".encode()))
    assert add(f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()) == pages_id
    catalog = add(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    info = add(f"<< /Title ({_esc(title)}) >>".encode("latin-1")) if title else None
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offsets:
        out += f"{o:010d} 00000 n \n".encode()
    trailer = f"<< /Size {len(objs) + 1} /Root {catalog} 0 R" + (f" /Info {info} 0 R" if info else "") + " >>"
    out += f"trailer\n{trailer}\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def body_lines(text, size=10, top=200, per_line=90, x=72, leading=13):
    """Wrap made-up body text into lines starting at `top`."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > per_line:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return [(ln, size, x, top + i * leading, False) for i, ln in enumerate(lines)]


ABSTRACT = ("We study how small gardens of moss respond to light in a made-up greenhouse. "
            "Our method measures the colour of each patch every hour and fits a simple growth curve. "
            "Across forty patches the curve predicts tomorrow's colour within two percent. ") * 3


def paper_pdf(title="Moss Gardens Under Changing Light: A Simple Growth Model", meta_title=None, pages=6):
    first = [(title, 18, 72, 90, True), ("Ada Example and Bo Sample", 11, 72, 125, False),
             ("Department of Imaginary Botany, Example University", 9, 72, 140, False),
             ("Abstract", 11, 72, 175, True)] + body_lines(ABSTRACT, top=192)
    rest = []
    for p in range(2, pages + 1):
        head = "1 Introduction" if p == 2 else ("References" if p == pages else f"{p} Results")
        lines = [(head, 12, 72, 72, True)]
        if p == pages:
            lines += body_lines("[1] A. Example. Moss and light. Journal of Pretend Botany, 2020. "
                                "[2] B. Sample. Growth curves for patches. In Proc. of the Example Conference, 2021.", top=95)
        else:
            lines += body_lines(ABSTRACT + " As shown in Figure 2 and Table 1, see [1], [2].", top=95)
        rest.append(lines)
    return make_pdf([first] + rest, title=meta_title)
