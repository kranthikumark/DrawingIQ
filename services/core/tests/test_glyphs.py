"""Glyph layer on a synthetic stroke font (no client drawings needed).

Each character is drawn as one stroke path in reading order, like AutoCAD SHX
plots, so these tests exercise exactly what the Kaneka sheets contain.
"""

import json

import pymupdf
import pytest

from drawingiq.pipeline.geometry import extract
from drawingiq.pipeline.glyph_label import align, align_partial, fix_context
from drawingiq.pipeline.glyphs import GlyphDictionary, decode_run, page_runs

# Strokes per character in a unit box (x right, y down; cap height 1).
FONT = {
    "I": [[(0, 0), (0, 1)]],
    "1": [[(-0.12, 0.15), (0, 0), (0, 1)]],
    "V": [[(0, 0), (0.3, 1), (0.6, 0)]],
    "-": [[(0, 0.5), (0.5, 0.5)]],
    "0": [[(0.1, 0), (0.4, 0), (0.5, 0.2), (0.5, 0.8), (0.4, 1), (0.1, 1), (0, 0.8), (0, 0.2), (0.1, 0)]],
    "7": [[(0, 0), (0.5, 0), (0.15, 1)]],
    "2": [[(0, 0.2), (0.1, 0), (0.4, 0), (0.5, 0.2), (0.5, 0.4), (0, 1), (0.5, 1)]],
    "C": [[(0.5, 0.15), (0.35, 0), (0.15, 0), (0, 0.2), (0, 0.8), (0.15, 1), (0.35, 1), (0.5, 0.85)]],
    "K": [[(0, 0), (0, 1)], [(0.5, 0), (0, 0.6)], [(0.15, 0.45), (0.5, 1)]],  # stem + 2 touching strokes
}
WIDTH = {"I": 0.0, "1": 0.12, "-": 0.5, "V": 0.6}


def draw_text(page: pymupdf.Page, text: str, x: float, y: float, h: float = 3.12,
              orientation: str = "h") -> None:
    """Draw `text` stroke by stroke, one path per stroke, in reading order."""
    u = 0.0
    for ch in text:
        if ch == " ":
            u += 0.8 * h
            continue
        left = -min(px for stroke in FONT[ch] for px, _ in stroke)
        for stroke in FONT[ch]:
            pts = []
            for px, py in stroke:
                du, dv = u + (px + left) * h, py * h
                if orientation == "h":
                    pts.append(pymupdf.Point(x + du, y + dv))
                else:  # ccw: reads bottom-to-top, tops face left
                    pts.append(pymupdf.Point(x + dv, y - du))
            shape = page.new_shape()
            shape.draw_polyline(pts)
            shape.finish(color=(0, 0, 0), width=0, closePath=False)
            shape.commit()
        u += (WIDTH.get(ch, 0.5) + left + 0.15) * h


@pytest.fixture()
def page():
    doc = pymupdf.open()
    p = doc.new_page(width=600, height=400)
    draw_text(p, "IV-C1-702", 50, 50)
    draw_text(p, "IV-C1-702", 50, 100, h=5.0)               # same font, bigger
    draw_text(p, "1 I 0", 300, 50)
    draw_text(p, "KIV", 50, 150)
    draw_text(p, "C1-702", 400, 300, orientation="ccw")    # rotated 90 degrees
    shape = p.new_shape()                                    # a pipe line: geometry, not text
    shape.draw_line((50, 250), (550, 250))
    shape.finish(color=(0, 0, 0), width=0)
    shape.commit()
    return p


def label_all(d: GlyphDictionary, runs, truth: list[str]) -> None:
    """Stand-in for OCR voting: label clusters from known strings."""
    for run, text in zip(runs, truth):
        chars = [c for c in text if c != " "]
        assert len(chars) == len(run.glyphs), (text, len(run.glyphs))
        for g, ch in zip(run.glyphs, chars):
            d.match(g).votes[ch] += 2
    d.finalise_labels()


def text_runs(page):
    return [r for r in page_runs(page) if len(r.glyphs) > 1]


def test_runs_and_glyphs(page):
    runs = text_runs(page)
    assert [len(r.glyphs) for r in runs] == [9, 9, 3, 3, 6]
    assert [r.orientation for r in runs] == ["h", "h", "h", "h", "ccw"]
    assert runs[0].height == pytest.approx(3.12, abs=0.01)
    assert runs[1].height == pytest.approx(5.0, abs=0.01)


def test_touching_strokes_make_one_glyph(page):
    k_run = text_runs(page)[3]
    assert len(k_run.glyphs[0].strokes) == 3      # K: stem + two diagonals


def test_same_char_same_cluster_across_size_and_rotation(page):
    d = GlyphDictionary()
    runs = text_runs(page)
    d.add_runs(runs, "sheet")
    ids = [[d.match(g).id for g in r.glyphs] for r in runs]
    assert ids[0] == ids[1]                        # 3.12 pt and 5 pt text
    assert ids[0][3:] == ids[4]                    # horizontal and rotated "C1-702"


def test_one_and_capital_i_stay_apart(page):
    d = GlyphDictionary()
    runs = text_runs(page)
    d.add_runs(runs, "sheet")
    one, i = runs[2].glyphs[0], runs[2].glyphs[1]
    assert d.match(one).id != d.match(i).id


def test_decode_after_labelling_and_roundtrip(page):
    d = GlyphDictionary()
    runs = text_runs(page)
    d.add_runs(runs, "sheet")
    label_all(d, runs[:4], ["IV-C1-702", "IV-C1-702", "1 I 0", "KIV"])
    d2 = GlyphDictionary.from_json(json.loads(json.dumps(d.to_json())))
    assert [decode_run(r, d2).text for r in runs] == ["IV-C1-702", "IV-C1-702", "1 I 0", "KIV", "C1-702"]


def test_human_label_and_ignore(page):
    d = GlyphDictionary()
    runs = text_runs(page)
    d.add_runs(runs, "sheet")
    v = d.match(runs[0].glyphs[1])
    d.set_label(v.id, "V")
    assert decode_run(runs[0], d).text.count("V") == 1
    d.set_label(v.id, None, ignore=True)
    assert "V" not in decode_run(runs[0], d).text


def test_geometry_leaves_text_out(page):
    runs = text_runs(page)
    seqnos = {s.seqno for r in runs for s in r.strokes}
    g = extract(page.get_drawings(), seqnos)
    assert g.stats().get("line_solid") == 1


def test_fix_context():
    assert "".join(fix_context(list("7D2D15"))) == "702015"
    assert "".join(fix_context(list("ST0RAGE"))) == "STORAGE"
    assert "".join(fix_context(list("D1"))) == "D1"


def test_align_quote_ticks_and_partial():
    assert align('1"-A1', 6) == ["1", "'", "'", "-", "A", "1"]
    assert align("ABC", 4) is None
    assert align_partial(["R", None, "R"], "RWR") == [(1, "W")]


def test_frequent_unlabelled_shape_does_not_borrow_a_label(page):
    """A common shape is its own character, not a rare variant of a nearby label."""
    d = GlyphDictionary()
    runs = text_runs(page)
    d.add_runs(runs, "sheet")
    v = d.match(runs[0].glyphs[1])
    d.set_label(v.id, "V")
    seven = runs[0].glyphs[6]
    assert d.resolve(seven).label is None


def test_shape_split_between_digit_and_letter_is_settled_by_context(page):
    d = GlyphDictionary()
    runs = text_runs(page)
    d.add_runs(runs, "sheet")
    label_all(d, runs[:2], ["IV-C1-702", "IV-C1-702"])
    zero = d.match(runs[0].glyphs[7])
    zero.votes.clear()
    zero.votes.update({"O": 5, "0": 3})          # OCR cannot tell O from 0 on this shape
    d.finalise_labels()
    assert zero.label is None
    assert decode_run(runs[0], d).text == "IV-C1-702"   # between 7 and 2: a digit


def test_fix_context_does_not_chain():
    assert "".join(fix_context(list("S0L4"))) == "SOL4"
    assert "".join(fix_context(list("70201O"))) == "702010"


def test_two_path_first_letter_starts_a_rotated_run():
    """An R (body + leg, two overlapping paths) at the start of rotated text stays in the run."""
    doc = pymupdf.open()
    p = doc.new_page()
    FONT["R"] = [[(0, 1), (0, 0), (0.4, 0), (0.5, 0.15), (0.5, 0.35), (0.4, 0.5), (0, 0.5)], [(0.25, 0.5), (0.5, 1)]]
    try:
        draw_text(p, "RV-1", 300, 300, orientation="ccw")
        runs = text_runs(p)
        assert len(runs) == 1 and len(runs[0].glyphs) == 4 and runs[0].orientation == "ccw"
    finally:
        del FONT["R"]
