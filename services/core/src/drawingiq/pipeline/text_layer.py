"""Project text layer: build the glyph dictionary once, then decode every sheet.

    pages -> runs -> dictionary (+ OCR labels) -> decoded text runs per sheet

Kept free of database code so it can run from the worker, a CLI or a test.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pymupdf

from drawingiq.pipeline import line_number
from drawingiq.pipeline.glyph_label import vote
from drawingiq.pipeline.glyphs import GlyphDictionary, Run, decode_run, page_runs

log = logging.getLogger(__name__)

PRODUCER = "text_layer@0.1"


@dataclass
class SheetPage:
    ref: str                  # sheet id (or any stable reference)
    page: pymupdf.Page


@dataclass
class BuildReport:
    pages: int = 0
    seconds_runs: float = 0.0
    seconds_ocr: float = 0.0
    vote: dict[str, int] = field(default_factory=dict)
    dictionary: dict[str, Any] = field(default_factory=dict)


def build_dictionary(
    pages: Iterable[SheetPage],
    existing: GlyphDictionary | None = None,
    max_ocr_calls: int = 6000,
) -> tuple[GlyphDictionary, dict[str, list[Run]], BuildReport]:
    """Cluster every glyph on every page, then label clusters by OCR voting.

    Human labels in `existing` are kept: its clusters seed the new dictionary.
    """
    d = existing or GlyphDictionary()
    d.reset_counts()
    report = BuildReport()
    runs_by_ref: dict[str, list[Run]] = {}
    t = time.perf_counter()
    for sp in pages:
        runs = page_runs(sp.page)
        d.add_runs(runs, sp.ref)
        runs_by_ref[sp.ref] = runs
        report.pages += 1
    report.seconds_runs = round(time.perf_counter() - t, 1)
    t = time.perf_counter()
    report.vote = vote(d, (r for rs in runs_by_ref.values() for r in rs), max_ocr_calls=max_ocr_calls)
    report.seconds_ocr = round(time.perf_counter() - t, 1)
    report.dictionary = d.stats()
    log.info("glyph dictionary built: %s", report)
    return d, runs_by_ref, report


_STROKE_CHARS = set("I1l-/\\|")


def text_seqnos_of(runs: list[Run], text_runs: list) -> set[int]:
    """Paths read as text, which geometry and symbol matching leave out.

    A run must be mostly read; a lone straight stroke read as "I" or "-" is a pipe
    stub or a symbol edge, and a lone character far taller than the sheet's text is
    a symbol (Kaneka's check valve reads as "Z"), not text.
    """
    out: set[int] = set()
    heights = [r.height for r in runs if len(r.glyphs) >= 3]
    typical = float(np.median(heights)) if heights else 0.0
    for r, tr in zip(runs, text_runs):
        chars = tr.text.replace(" ", "")
        if len(chars) <= 2 and set(chars) <= _STROKE_CHARS:
            continue
        if len(chars) == 1 and typical and r.height > 1.6 * typical:
            continue                       # a lone outsized "Z" or "X" is a check valve or a valve body
        if tr.unknown <= 0.4 * len(r.glyphs):
            out |= tr.read_seqnos
    return out


def decode_sheet(
    runs: list[Run], dictionary: GlyphDictionary, pack: dict | None
) -> tuple[dict[str, Any], set[int]]:
    """Decoded text runs and the line numbers found in them, for one sheet.

    Also returns the seqnos of paths read as text, so geometry can leave them out.
    """
    runs = [r for r in runs if r.glyphs]
    text_runs = [decode_run(r, dictionary) for r in runs]
    text_seqnos = text_seqnos_of(runs, text_runs)
    lines = []
    for i, tr in enumerate(text_runs):
        for ln in line_number.find_all(tr.text, pack):
            lines.append({**ln.to_json(), "run": i, "rect": tr.to_json()["rect"],
                          "confidence": tr.confidence})
    texty = [tr for r, tr in zip(runs, text_runs) if r.looks_like_text()]
    return {
        "producer": PRODUCER,
        "runs": [tr.to_json() for tr in text_runs if tr.unknown < len(tr.text.replace(" ", ""))],
        "line_numbers": lines,
        "stats": {
            "runs": len(text_runs),
            "text_runs": len(texty),
            "text_runs_fully_read": sum(1 for tr in texty if tr.unknown == 0),
            "line_numbers": len(lines),
            "line_numbers_valid": sum(1 for ln in lines if not ln["issues"]),
        },
    }, text_seqnos
