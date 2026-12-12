"""Load a drawing: the sheet image for the model, and every text string printed on it.

PDF exported from CAD: the page is rendered to an image, and its text is read straight from the PDF, so strings and
positions are exact. PNG / JPG: image only (no text yet; OCR for scans is a later milestone).
"""
import os
import re
from dataclasses import dataclass, field

from PIL import Image

MODEL_LONG_SIDE = 1400  # the long side of the sheets the model was trained and evaluated on
RENDER_LONG_SIDE = 2000


@dataclass
class Text:
    text: str
    box: tuple  # (x0, y0, x1, y1) as fractions of the page size
    kind: str  # "line" (a printed line), "word" or "phrase" (consecutive words of one line)


@dataclass
class Sheet:
    source: str
    page: int  # 1-based
    pages: int
    image: Image.Image  # resized for the model
    texts: list = field(default_factory=list)
    has_text: bool = False


def _fit(img, long_side):
    k = long_side / max(img.size)
    if k < 1:
        img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    return img


def _pdf(path, page):
    import pymupdf

    doc = pymupdf.open(path)
    if not 1 <= page <= len(doc):
        raise ValueError(f"{path} has {len(doc)} page(s); asked for page {page}")
    pg = doc[page - 1]
    w, h = pg.rect.width, pg.rect.height
    zoom = RENDER_LONG_SIDE / max(w, h)
    pix = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    def box(b):
        return (round(b[0] / w, 4), round(b[1] / h, 4), round(b[2] / w, 4), round(b[3] / h, 4))

    texts = []
    for b in pg.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            s = "".join(sp["text"] for sp in ln["spans"]).strip()
            if s:
                texts.append(Text(s, box(ln["bbox"]), "line"))
    lines = {}
    for x0, y0, x1, y1, word, blk, ln, _ in pg.get_text("words"):
        texts.append(Text(word, box((x0, y0, x1, y1)), "word"))
        lines.setdefault((blk, ln), []).append((word, (x0, y0, x1, y1)))
    for words in lines.values():  # sub-strings of a line: a callout can share its line with other text
        for i in range(len(words)):
            for j in range(i + 2, min(len(words), i + 6) + 1):
                if j - i < len(words):
                    bs = [b for _, b in words[i:j]]
                    texts.append(Text(" ".join(t for t, _ in words[i:j]),
                                      box((min(b[0] for b in bs), min(b[1] for b in bs),
                                           max(b[2] for b in bs), max(b[3] for b in bs))), "phrase"))
    return img, texts, len(doc)


def load(path, page=1):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        img, texts, n = _pdf(path, page)
    elif ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"):
        img, texts, n = Image.open(path).convert("RGB"), [], 1
    else:
        raise ValueError(f"unsupported file type {ext!r}: use a PDF, PNG or JPG")
    return Sheet(source=path, page=page, pages=n, image=_fit(img, MODEL_LONG_SIDE), texts=texts,
                 has_text=has_dimension_text(texts))


def has_dimension_text(texts, minimum=8):
    """True when the PDF carries its dimensions as text. Many CAD exports turn all text into drawn shapes, leaving
    only template words and single-digit zone labels; checking answers against such a sheet would flag everything."""
    return sum(1 for t in texts if t.kind == "word" and len(t.text) >= 2 and re.search(r"\d", t.text)) >= minimum
