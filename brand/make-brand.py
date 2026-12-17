#!/usr/bin/env python3
"""Draws the Refgrove icon: a small tree that is also a graph, its blossoms the papers.

    python3 brand/make-brand.py          (needs Pillow)

Writes brand/{icon.svg,icon-1024.png,icon-256.png,apple-touch-icon.png,favicon.png,favicon-16.png},
brand/android/ic_launcher_{foreground,monochrome}.xml and brand/android/ic_notification.xml.
"""
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
GROUND, BARK, BLOSSOM, LEAF = "#18221C", "#EEF1EA", "#FF9DB0", "#8FD694"
W = 60                                          # branch width on a 1024 grid
# start, control 1, control 2, end
BRANCHES = [((512, 868), (512, 700), (512, 500), (512, 300)),
            ((512, 742), (512, 610), (282, 640), (272, 470)),
            ((512, 664), (512, 540), (736, 580), (750, 432))]
DOTS = [(512, 268, 136, BLOSSOM), (262, 452, 106, BLOSSOM), (762, 414, 116, LEAF)]


def svg() -> str:
    p = "".join("M%g %gC%g %g %g %g %g %g" % tuple(v for pt in b for v in pt) for b in BRANCHES)
    dots = "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>' for x, y, r, c in DOTS)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><rect width="1024" height="1024" rx="228" fill="{GROUND}"/>'
            f'<path d="{p}" fill="none" stroke="{BARK}" stroke-width="{W}" stroke-linecap="round"/>{dots}</svg>\n')


def bezier(b, n=90):
    for i in range(n + 1):
        t = i / n
        k = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
        yield tuple(sum(k[j] * b[j][a] for j in range(4)) for a in (0, 1))


def png(size: int, rounded: bool = True, small: bool = False) -> Image.Image:
    s = 4
    im = Image.new("RGBA", (size * s, size * s), (0, 0, 0, 0))
    d, k = ImageDraw.Draw(im), size * s / 1024
    d.rounded_rectangle([0, 0, 1024 * k, 1024 * k], (228 if rounded else 0) * k, fill=GROUND)
    w, grow = (84, 18) if small else (W, 0)
    for b in BRANCHES:
        for x, y in bezier(b, 240):
            d.ellipse([(x - w / 2) * k, (y - w / 2) * k, (x + w / 2) * k, (y + w / 2) * k], fill=BARK)
    for x, y, r, c in DOTS:
        r += grow
        d.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=c)
    return im.resize((size, size), Image.LANCZOS)


def vector(scale: float, size: int, mono: bool, box: int) -> str:
    """Android vector on a box×box grid; the 1024 art scaled about its centre."""
    t = lambda v: round((v - 512) * scale + box / 2, 2)
    ink = "#FFFFFFFF"
    out = [f'<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="{size}dp" android:height="{size}dp"\n'
           f'    android:viewportWidth="{box}" android:viewportHeight="{box}">']
    for b in BRANCHES:
        (x0, y0), (x1, y1), (x2, y2), (x3, y3) = b
        out.append(f'    <path android:strokeColor="{ink if mono else BARK}" android:strokeWidth="{W * scale:g}" android:strokeLineCap="round"\n'
                   f'        android:pathData="M{t(x0)},{t(y0)}C{t(x1)},{t(y1)} {t(x2)},{t(y2)} {t(x3)},{t(y3)}"/>')
    for x, y, r, c in DOTS:
        q = round(r * scale, 2)
        out.append(f'    <path android:fillColor="{ink if mono else c}" android:pathData="M{t(x) - q:g},{t(y)}a{q},{q} 0 1,0 {2 * q:g},0a{q},{q} 0 1,0 -{2 * q:g},0z"/>')
    return "\n".join(out) + "\n</vector>\n"


if __name__ == "__main__":
    (HERE / "icon.svg").write_text(svg())
    png(1024).save(HERE / "icon-1024.png")
    png(256).save(HERE / "icon-256.png")
    png(180, rounded=False).convert("RGB").save(HERE / "apple-touch-icon.png")
    png(32, small=True).save(HERE / "favicon.png")
    png(16, small=True).save(HERE / "favicon-16.png")
    a = HERE / "android"
    a.mkdir(exist_ok=True)
    (a / "ic_launcher_foreground.xml").write_text(vector(0.0625, 108, False, 108))
    (a / "ic_launcher_monochrome.xml").write_text(vector(0.0625, 108, True, 108))
    (a / "ic_notification.xml").write_text(vector(0.0262, 24, True, 24))
