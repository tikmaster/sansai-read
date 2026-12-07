#!/usr/bin/env python3
"""Read text protected with Sans AI (social text, web HTML, PDF) back to plain Unicode.

usage:
  sansai_read.py FILE               .html / .pdf / .txt (auto-detected)
  sansai_read.py FILE --font X.ttf  text whose cipher font is hosted separately
"""
import argparse, base64, html, io, os, re, sys, urllib.request, zipfile
from pathlib import Path

import numpy as np
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageDraw

EXTENSION_ID = "deppnpihfgjhhfenghjjnjojemlhlnaj"
CRX_URL = ("https://clients2.google.com/service/update2/crx?response=redirect&prodversion=131.0"
           f"&acceptformat=crx2,crx3&x=id%3D{EXTENSION_ID}%26uc")
CACHE = Path(os.environ.get("SANSAI_CACHE", Path.home() / ".cache" / "sansai-read"))
STYLES = ["cipher-template.ttf", "cipher-template-italic.ttf", "cipher-template-sans.ttf"]

# Order the extension assigns template glyphs: template glyph i+2 draws FONT_CHARACTERS[i].
FONT_CHARACTERS = list("!\"',-.0123456789:;?ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz") + \
    ["\u2014", "\u2018", "\u2019", "\u201c", "\u201d"]

# Social mode swaps these Latin letters for Cyrillic look-alikes.
HOMOGLYPHS = str.maketrans("\u0430\u0441\u0435\u0456\u0458\u043e\u0440\u0455\u0445\u0443"
                           "\u0410\u0412\u0421\u0415\u041d\u0406\u0408\u041c\u041e\u0420\u0405\u0422\u0474\u0425",
                           "aceijopsxy" "ABCEHIJMOPSTVX")
ISOLATED_REVERSAL = re.compile("\u2066\u202e(.*?)\u202c\u2069", re.S)
# Zero-width joiners, bidi controls and the other invisibles the extension sprinkles in.
INVISIBLE = re.compile("[\u034f\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
PUA = re.compile("[\ue000-\uf8ff]")
GRID = 48


def unscramble(text, homoglyphs=False):
    """Undo the text-level layer: zero-width noise, reversed bidi-override chunks, homoglyphs."""
    text = re.sub("[\u034f\u200b-\u200d\u2060\u2063]", "", text)
    text = ISOLATED_REVERSAL.sub(lambda m: m[1][::-1], text)
    text = INVISIBLE.sub("", text)
    return text.translate(HOMOGLYPHS) if homoglyphs else text


# ---- glyph matching -------------------------------------------------------

class _FlattenPen(BasePen):
    def __init__(self, glyph_set):
        super().__init__(glyph_set)
        self.contours, self.cur = [], []

    def _moveTo(self, p): self.cur = [p]
    def _lineTo(self, p): self.cur.append(p)

    def _qCurveToOne(self, c, p):
        (x0, y0), steps = self.cur[-1], 6
        for i in range(1, steps + 1):
            t = i / steps
            self.cur.append(((1 - t) ** 2 * x0 + 2 * (1 - t) * t * c[0] + t * t * p[0],
                             (1 - t) ** 2 * y0 + 2 * (1 - t) * t * c[1] + t * t * p[1]))

    def _curveToOne(self, c1, c2, p):
        (x0, y0), steps = self.cur[-1], 8
        for i in range(1, steps + 1):
            t, u = i / steps, 1 - i / steps
            self.cur.append((u**3 * x0 + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * p[0],
                             u**3 * y0 + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * p[1]))

    def _closePath(self):
        if len(self.cur) > 2: self.contours.append(self.cur)
        self.cur = []

    _endPath = _closePath


def glyph_bitmaps(font):
    """Rasterise every glyph on a fixed em grid. Jitter, split points and contour order vanish here."""
    glyph_set, upm = font.getGlyphSet(), font["head"].unitsPerEm
    out = {}
    for name in font.getGlyphOrder():
        pen = _FlattenPen(glyph_set)
        glyph_set[name].draw(pen)
        if not pen.contours: continue
        img = Image.new("1", (GRID, GRID))
        for contour in pen.contours:  # even-odd fill, same rule for template and cipher glyphs
            layer = Image.new("1", (GRID, GRID))
            ImageDraw.Draw(layer).polygon([(x / upm * GRID, (0.95 - y / upm) * GRID / 1.3) for x, y in contour], fill=1)
            img = ImageChops.logical_xor(img, layer)
        out[name] = np.asarray(img, dtype=bool).ravel()
    return out


def template_dir():
    target = CACHE / "templates"
    if all((target / s).exists() for s in STYLES): return target
    target.mkdir(parents=True, exist_ok=True)
    print("fetching Sans AI templates from the Chrome Web Store (one time)...", file=sys.stderr)
    req = urllib.request.Request(CRX_URL, headers={"User-Agent": "Mozilla/5.0 Chrome/131.0"})
    crx = urllib.request.urlopen(req, timeout=60).read()
    with zipfile.ZipFile(io.BytesIO(crx[crx.find(b"PK\x03\x04"):])) as z:
        for s in STYLES: (target / s).write_bytes(z.read(f"fonts/{s}"))
    return target


_REFS = None
def references():
    global _REFS
    if _REFS is None:
        _REFS = []
        for style in STYLES:
            font = TTFont(template_dir() / style)
            order, bmps = font.getGlyphOrder(), glyph_bitmaps(font)
            names = [order[i + 2] for i in range(len(FONT_CHARACTERS))]
            _REFS.append((style, np.stack([bmps[n] for n in names]), FONT_CHARACTERS))
    return _REFS


def read_glyphs(font):
    """glyph name -> plain character, by nearest template bitmap (style picked by best total fit)."""
    bmps = glyph_bitmaps(font)
    if not bmps: return {}
    names, mat = list(bmps), np.stack(list(bmps.values()))
    best = None
    for style, ref, chars in references():
        dist = (mat[:, None, :] ^ ref[None, :, :]).sum(-1)
        idx, score = dist.argmin(1), dist.min(1)
        if best is None or score.sum() < best[0]:
            best = (score.sum(), {n: chars[i] for n, i in zip(names, idx)})
    return best[1]


def cmap_decoder(font_bytes):
    font = TTFont(io.BytesIO(font_bytes))
    by_glyph = read_glyphs(font)
    return {chr(cp): by_glyph[g] for cp, g in font.getBestCmap().items() if g in by_glyph and 0xE000 <= cp <= 0xF8FF}


# ---- formats ---------------------------------------------------------------

def read_text(text, font_bytes=None):
    if font_bytes:
        table = cmap_decoder(font_bytes)
        return unscramble(PUA.sub(lambda m: table.get(m[0], m[0]), text))
    return unscramble(text, homoglyphs=True)


def read_html(page):
    fonts = {fam: base64.b64decode(b64) for fam, b64 in re.findall(
        r"font-family:\s*(SansAI\w+);\s*src:\s*url\(data:font/ttf;base64,([A-Za-z0-9+/=]+)\)", page)}
    blocks = re.findall(r'<div class="(SansAI\w+)"[^>]*>(.*?)</div>', page, re.S)
    if not blocks:  # text pasted somewhere without the embed: treat as social text
        return read_text(html.unescape(re.sub(r"<[^>]+>", "", page)))
    return "\n\n".join(read_text(html.unescape(body), fonts.get(fam)) for fam, body in blocks)


def read_pdf(path):
    from pypdf import PdfReader
    from pypdf.generic import ContentStream
    reader, pages = PdfReader(path), []
    for page in reader.pages:
        decoders, glyphs = {}, []
        for key, ref in page["/Resources"]["/Font"].items():
            f = ref.get_object()
            if f["/Subtype"] == "/Type0":
                file2 = f["/DescendantFonts"][0].get_object()["/FontDescriptor"]["/FontFile2"].get_data()
                font = TTFont(io.BytesIO(file2))
                order, by_glyph = font.getGlyphOrder(), read_glyphs(font)
                decoders[key] = lambda b, o=order, m=by_glyph: "".join(
                    m.get(o[int.from_bytes(b[i:i + 2], "big")], "?") for i in range(0, len(b), 2))
            else:
                decoders[key] = lambda b: b.decode("cp1252", "replace")
        font_key, mode, matrix = None, 0, (1, 0, 0, 1, 0, 0)
        for operands, op in ContentStream(page.get_contents(), reader).operations:
            if op == b"Tf": font_key = operands[0]
            elif op == b"Tr": mode = int(operands[0])
            elif op == b"Tm": matrix = tuple(float(v) for v in operands)
            elif op == b"Tj" and mode != 3:  # mode 3 = invisible: decoys and hidden notices
                glyphs.append((matrix[5], matrix[4], decoders[font_key](bytes(operands[0].original_bytes))))
        pages.append(layout(glyphs))
    return "\n\f".join(pages)


def layout(glyphs):
    """Glyphs are drawn in shuffled order at absolute positions: rebuild lines by coordinates."""
    lines = {}
    for y, x, s in glyphs: lines.setdefault(round(y, 1), []).append((x, s))
    out = []
    for y in sorted(lines, reverse=True):
        row = sorted(lines[y])
        steps = [b[0] - a[0] for a, b in zip(row, row[1:]) if b[0] - a[0] > 0.01]
        adv = min(steps) if steps else 1  # ponytail: assumes monospace runs, which is all the extension emits
        text, prev = "", None
        for x, s in row:
            if prev is not None: text += " " * max(0, round((x - prev) / adv) - 1)
            text, prev = text + s, x
        out.append(text)
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", help="file to read, or - for stdin text")
    ap.add_argument("--font", help="cipher .ttf for text whose font is hosted separately")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    if a.file.lower().endswith(".pdf"):
        print(read_pdf(a.file)); return
    data = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
    font = Path(a.font).read_bytes() if a.font else None
    print(read_html(data) if not font and "<div" in data else read_text(data, font))


if __name__ == "__main__":
    main()
