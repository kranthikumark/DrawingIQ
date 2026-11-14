"""Label glyph-dictionary entries by OCR voting.

A run's strokes are drawn upright at a fixed cap height and read by a local OCR recogniser (RapidOCR, bundled ONNX models — nothing leaves
the machine). When the OCR string has exactly as many characters as the run has
glyphs, each glyph's cluster gets one vote for the character in its position.
A cluster is labelled once its votes agree (see GlyphDictionary.finalise_labels);
engineers fix the rest in review, once per project.

OCR is only used to *name* shapes. Decoding a sheet is pure dictionary lookup.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from difflib import SequenceMatcher
from functools import lru_cache

import numpy as np

from drawingiq.pipeline.glyphs import GlyphDictionary, Run, to_uv

TARGET_CAP_PX = 30
MIN_SCORE = 0.85
VOTES_WANTED = 4


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def render_run(run: Run) -> np.ndarray:
    """Draw the run's own strokes, upright and a little bolder than plotted.

    Drawing from the vectors (instead of cropping the page) removes rotation,
    neighbouring pipe lines and the hairline-stroke problem in one go.
    """
    from PIL import Image, ImageDraw

    scale = TARGET_CAP_PX / max(run.height, 0.1)
    lines = []
    for s in run.strokes:
        u0, v0 = to_uv(run.orientation, s.segs[:, 0], s.segs[:, 1])
        u1, v1 = to_uv(run.orientation, s.segs[:, 2], s.segs[:, 3])
        lines.append(np.stack([u0, v0, u1, v1], axis=1))
    seg = np.concatenate(lines)
    umin, vmin = min(seg[:, 0].min(), seg[:, 2].min()), min(seg[:, 1].min(), seg[:, 3].min())
    umax, vmax = max(seg[:, 0].max(), seg[:, 2].max()), max(seg[:, 1].max(), seg[:, 3].max())
    pad = 10
    w, h = int((umax - umin) * scale) + 2 * pad, int((vmax - vmin) * scale) + 2 * pad
    img = Image.new("L", (max(w, 8), max(h, 8)), 255)
    draw = ImageDraw.Draw(img)
    stroke = max(2, round(0.09 * TARGET_CAP_PX))
    for a0, b0, a1, b1 in seg:
        draw.line([((a0 - umin) * scale + pad, (b0 - vmin) * scale + pad),
                   ((a1 - umin) * scale + pad, (b1 - vmin) * scale + pad)], fill=0, width=stroke)
    arr = np.asarray(img)
    return np.ascontiguousarray(np.stack([arr] * 3, axis=-1))


MAX_ASPECT = 60  # longer, flatter runs are dashed lines, not labels


def ocr_run(run: Run) -> tuple[str, float] | None:
    img = render_run(run)
    if img.shape[1] > MAX_ASPECT * img.shape[0]:
        return None
    try:
        result, _ = _engine()(img, use_det=False, use_cls=False, use_rec=True)
    except Exception:  # noqa: BLE001 — recogniser rejects degenerate images; no vote
        return None
    if not result:
        return None
    text, score = result[0][0], float(result[0][1])
    return text, score


def _split_ocr(text: str) -> list[str]:
    """OCR text -> one char per drawn glyph. A double quote is drawn as two ticks."""
    chars: list[str] = []
    for ch in text.replace(" ", ""):
        if ch in "\"\u201c\u201d\u2033":
            chars += ["'", "'"]
        elif ch in "\u2018\u2019`\u00b4":
            chars.append("'")
        else:
            chars.append(ch)
    return chars


# Letters the recogniser reads in place of digits on stroke fonts, and back.
_AS_DIGIT = {"O": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6"}
_AS_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B"}


def fix_context(chars: list[str]) -> list[str]:
    """Correct digit/letter confusions from their neighbours (7D2D15 -> 702015).

    Left to right, judging each character by its already-corrected left neighbour,
    so one confusion cannot cause the next (S0L4 -> SOL4, not SO14). A letter
    between two digits (or after a digit at the end) becomes a digit; a digit
    between two letters becomes a letter.
    """
    out = list(chars)
    n = len(out)
    for i, ch in enumerate(chars):
        left = out[i - 1] if i > 0 else None
        right = chars[i + 1] if i + 1 < n else None
        right_digitish = right is not None and (right.isdigit() or right in _AS_DIGIT)
        if ch in _AS_DIGIT and left is not None and left.isdigit() and (right is None or right_digitish):
            out[i] = _AS_DIGIT[ch]
        elif ch in _AS_LETTER and left and right and left.isalpha() and right.isalpha():
            out[i] = _AS_LETTER[ch]
    return out


def align(text: str, n_glyphs: int) -> list[str] | None:
    """OCR chars -> one char per glyph when the counts match exactly, else None."""
    chars = _split_ocr(text)
    return fix_context(chars) if len(chars) == n_glyphs else None


def align_partial(known: list[str | None], text: str) -> list[tuple[int, str]]:
    """Votes for unknown glyphs, anchored on glyphs whose label is already known.

    Diffs the run's partly decoded text against the OCR string; inside each
    same-length differing block, every unknown glyph takes the OCR char at its place.
    """
    ocr = fix_context(_split_ocr(text))
    a = [k if k is not None else "\0" for k in known]
    out: list[tuple[int, str]] = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, a, ocr, autojunk=False).get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1:
            out += [(i, ocr[j]) for i, j in zip(range(i1, i2), range(j1, j2)) if known[i] is None]
    return out


def vote(
    dictionary: GlyphDictionary,
    runs: Iterable[Run],
    max_ocr_calls: int = 4000,
    seed: int = 0,
) -> dict[str, int]:
    """Collect OCR votes, then a second pass aimed at the shapes still unlabelled."""
    pool = [run for run in runs if run.looks_like_text()]
    random.Random(seed).shuffle(pool)
    stats = {"runs": len(pool), "ocr_calls": 0, "aligned": 0, "partial": 0, "rejected": 0}

    def read(run: Run) -> str | None:
        stats["ocr_calls"] += 1
        res = ocr_run(run)
        if res is None or res[1] < MIN_SCORE:
            stats["rejected"] += 1
            return None
        return res[0]

    # Pass 1: exact-length reads vote for every glyph.
    budget1 = max_ocr_calls // 2
    for run in pool:
        if stats["ocr_calls"] >= budget1:
            break
        clusters = [dictionary.match(g) for g in run.glyphs]
        if any(c is None for c in clusters) or all(sum(c.votes.values()) >= VOTES_WANTED for c in clusters):
            continue
        text = read(run)
        chars = align(text, len(clusters)) if text else None
        if chars:
            stats["aligned"] += 1
            for c, ch in zip(clusters, chars):
                c.votes[ch] += 1
    dictionary.finalise_labels()

    # Pass 2: runs holding frequent unlabelled shapes; anchor on the known ones.
    def need(run: Run) -> int:
        return sum(c.count for g in run.glyphs if (c := dictionary.match(g)) and not c.label)

    targets = sorted((r for r in pool if need(r)), key=need, reverse=True)
    for run in targets:
        if stats["ocr_calls"] >= max_ocr_calls:
            break
        clusters = [dictionary.match(g) for g in run.glyphs]
        if all(c.label or sum(c.votes.values()) >= VOTES_WANTED for c in clusters):
            continue
        text = read(run)
        if not text:
            continue
        chars = align(text, len(clusters))
        if chars:
            stats["aligned"] += 1
            for c, ch in zip(clusters, chars):
                c.votes[ch] += 1
            continue
        hits = align_partial([c.label for c in clusters], text)
        if hits:
            stats["partial"] += 1
            for i, ch in hits:
                clusters[i].votes[ch] += 1
        dictionary.finalise_labels()
    dictionary.finalise_labels()
    return stats
