"""Text lines of a legend sheet, read by OCR on the rendered page.

Legend sheets mix upper and lower case ("Gate Valve") in a plotter font whose
lower case the glyph dictionary rarely sees on drawings, so legend text is read
from a high-resolution render instead. The page is cut into overlapping tiles;
a detection touching an inner tile edge is dropped, because the overlap is wider
than any legend line, so the neighbouring tile holds that line whole.

All coordinates here are in the displayed (rotated) page frame, in points.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
import pymupdf

PRODUCER = "legend_text@0.1"
DPI = 250
TILE_PX = 1600
OVERLAP_PX = 640           # > the longest legend line at DPI (about 160 pt)
EDGE_PX = 4
MIN_SCORE = 0.5


@dataclass
class TextLine:
    text: str
    rect: tuple[float, float, float, float]
    score: float
    raw: str = ""

    @property
    def height(self) -> float:
        return self.rect[3] - self.rect[1]

    @property
    def cy(self) -> float:
        return (self.rect[1] + self.rect[3]) / 2

    def to_json(self) -> dict[str, Any]:
        d: dict[str, Any] = {"text": self.text, "rect": [round(v, 2) for v in self.rect],
                             "score": round(self.score, 3)}
        if self.raw and self.raw != self.text:
            d["raw"] = self.raw
        return d


def _engine():
    from drawingiq.pipeline.glyph_label import _engine as engine

    return engine()


def render(page: pymupdf.Page, dpi: int = DPI) -> np.ndarray:
    """Greyscale render of the displayed page, hairlines thickened for OCR."""
    from PIL import Image, ImageFilter

    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, annots=False)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples).filter(ImageFilter.MinFilter(3))
    return np.asarray(img)


def _overlap(a: tuple, b: tuple) -> tuple[float, float]:
    ox = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    oy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return ox, oy


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def merge_text(a: str, b: str) -> str | None:
    """Join two readings of one line that overlap: 'I : Fluid Temperature Above' + 'Temperature Above 100'."""
    from difflib import SequenceMatcher

    m = SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b))
    if m.size < 5 or len(_norm(a[m.a:m.a + m.size])) < 4:
        return None
    if m.a + m.size >= len(a) - 2 and m.b <= 2:      # a's tail is b's head
        return a[:m.a + m.size] + b[m.b + m.size:]
    return None


def _dedupe(lines: list[TextLine]) -> list[TextLine]:
    """One reading per line: drop repeats seen by several tiles, join split halves."""
    kept: list[TextLine] = []
    for ln in sorted(lines, key=lambda t: t.rect[2] - t.rect[0], reverse=True):
        w = ln.rect[2] - ln.rect[0]
        handled = False
        for i, k in enumerate(kept):
            ox, oy = _overlap(ln.rect, k.rect)
            if oy < 0.5 * min(ln.height, k.height) or ox <= 0:
                continue
            if ox >= 0.85 * w or _norm(ln.text) in _norm(k.text):
                handled = True                       # a shorter repeat of a kept line
                break
            left, right = (k, ln) if k.rect[0] <= ln.rect[0] else (ln, k)
            joined = merge_text(left.text, right.text)
            if joined:
                kept[i] = TextLine(joined, (min(k.rect[0], ln.rect[0]), min(k.rect[1], ln.rect[1]),
                                            max(k.rect[2], ln.rect[2]), max(k.rect[3], ln.rect[3])),
                                   min(k.score, ln.score))
                handled = True
                break
            if ox >= 0.6 * w:
                handled = True
                break
        if not handled:
            kept.append(ln)
    return kept


def ocr_page(page: pymupdf.Page, dpi: int = DPI, img: np.ndarray | None = None) -> list[TextLine]:
    img = img if img is not None else render(page, dpi)
    rgb = np.stack([img] * 3, axis=-1)
    H, W = img.shape
    z = dpi / 72.0
    step = TILE_PX - OVERLAP_PX
    found: list[TextLine] = []
    for y in range(0, max(1, H - OVERLAP_PX), step):
        for x in range(0, max(1, W - OVERLAP_PX), step):
            x1, y1 = min(W, x + TILE_PX), min(H, y + TILE_PX)
            try:
                result, _ = _engine()(np.ascontiguousarray(rgb[y:y1, x:x1]))
            except Exception:  # noqa: BLE001, S112 — a blank tile can upset the detector
                continue
            for box, text, score in result or []:
                xs = [b[0] for b in box]
                ys = [b[1] for b in box]
                bx0, by0, bx1, by1 = min(xs), min(ys), max(xs), max(ys)
                inner = ((x > 0 and bx0 < EDGE_PX) or (y > 0 and by0 < EDGE_PX)
                         or (x1 < W and bx1 > (x1 - x) - EDGE_PX) or (y1 < H and by1 > (y1 - y) - EDGE_PX))
                if inner or float(score) < MIN_SCORE or not str(text).strip():
                    continue
                found.append(TextLine(normalise(str(text)), ((bx0 + x) / z, (by0 + y) / z, (bx1 + x) / z, (by1 + y) / z),
                                      float(score)))
    return sorted(_dedupe(found), key=lambda t: (t.rect[1], t.rect[0]))


def normalise(text: str) -> str:
    return text.replace("：", ":").replace("Φ", "ø").strip()


def read_box(img: np.ndarray, rect: tuple[float, float, float, float], dpi: int = DPI) -> list[TextLine]:
    """OCR one region of a page render (rect in points); lines in reading order."""
    z = dpi / 72.0
    x0, y0, x1, y1 = (max(0, int(rect[0] * z)), max(0, int(rect[1] * z)),
                      min(img.shape[1], int(rect[2] * z)), min(img.shape[0], int(rect[3] * z)))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return []
    crop = np.ascontiguousarray(np.stack([img[y0:y1, x0:x1]] * 3, axis=-1))
    try:
        result, _ = _engine()(crop)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for box, text, score in result or []:
        xs = [b[0] for b in box]
        ys = [b[1] for b in box]
        out.append(TextLine(normalise(str(text)), ((min(xs) + x0) / z, (min(ys) + y0) / z,
                                                   (max(xs) + x0) / z, (max(ys) + y0) / z), float(score)))
    return sorted(out, key=lambda t: t.rect[0])


# ---------------------------------------------------------------- spelling

# The plotter font closes the top of "a", so OCR often reads it as "c" or "o".
_CONFUSABLE: dict[str, tuple[str, ...]] = {
    "c": ("a", "e"), "o": ("a", "e"), "e": ("a", "o"), "a": ("e", "o"), "l": ("I", "i"), "I": ("l",),
    "i": ("l",), "1": ("l", "I"), "v": ("y",), "m": ("rn",), "rn": ("m",), "cl": ("d",), "u": ("n",), "n": ("u",),
}
_WORD = re.compile(r"[A-Za-z]{3,}")
_EXTRA_WORDS = {"demineralized", "antiretentive", "pneumatic", "ferrule", "thermistor", "dcs", "deg"}


@lru_cache(maxsize=1)
def _english() -> frozenset[str]:
    try:
        from spellchecker import SpellChecker
    except ImportError:  # pragma: no cover — optional dependency
        return frozenset()
    return frozenset(SpellChecker().word_frequency.dictionary.keys())


@dataclass
class Vocabulary:
    general: frozenset[str]
    domain: frozenset[str]          # the project's own terms: preferred when a swap fits both

    def __contains__(self, w: str) -> bool:
        return w in self.general or w in self.domain

    def __bool__(self) -> bool:
        return bool(self.general or self.domain)


def vocabulary(extra: set[str] | None = None) -> Vocabulary:
    domain = frozenset(_EXTRA_WORDS | {w.lower() for w in (extra or set())})
    return Vocabulary(_english(), domain)


def _candidates(w: str) -> set[str]:
    out = set()
    for src, alts in _CONFUSABLE.items():
        start = w.find(src)
        while start >= 0:
            for alt in alts:
                out.add(w[:start] + alt + w[start + len(src):])
            start = w.find(src, start + 1)
    return out


def _one_word(cands: set[str]) -> str | None:
    """The single word the candidates spell (ANSI / ANSi are one word); keep the dominant case."""
    if not cands or len({c.lower() for c in cands}) != 1:
        return None
    return max(cands, key=lambda c: (c.isupper(), c.istitle(), c))


def _pick(cands: set[str], vocab: Vocabulary) -> str | None:
    return (_one_word({c for c in cands if c.lower() in vocab.domain})
            or _one_word({c for c in cands if c.lower() in vocab}))


def fix_spelling(text: str, vocab: Vocabulary | set[str]) -> str:
    """Repair a word when one or two look-alike swaps turn it into a known word."""
    if not vocab:
        return text
    if not isinstance(vocab, Vocabulary):
        vocab = Vocabulary(frozenset(vocab), frozenset())

    def fix(m: re.Match) -> str:
        w = m.group(0)
        if w.isupper():
            return w
        if w.lower() in vocab.domain or (w.lower() in vocab.general and not any(
                c.lower() in vocab.domain for c in _candidates(w))):
            return w
        one = _candidates(w)
        hit = _pick(one, vocab)
        if hit:
            return hit
        if any(c.lower() in vocab for c in one) or w.lower() in vocab:
            return w
        return _pick({c2 for c in one for c2 in _candidates(c)}, vocab) or w

    return _WORD.sub(fix, text)


def words_of(obj: Any) -> set[str]:
    """Every word in a JSON-like value (used to add a pack's own terms to the vocabulary)."""
    out: set[str] = set()
    if isinstance(obj, str):
        out |= {w.lower() for w in re.findall(r"[A-Za-z]{3,}", obj)}
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out |= words_of(k) | words_of(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= words_of(v)
    return out
