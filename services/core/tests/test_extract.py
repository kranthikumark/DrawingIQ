"""Step 5 on synthetic pages: legend symbols found on a drawing, instrument bubbles, tags and links."""

import pymupdf
import pytest

from drawingiq.evaluate import score_items
from drawingiq.pipeline import extract as E
from drawingiq.pipeline import symbols as SY


def bow_tie(page, x, y, w=6.0, h=3.6, vertical=False):
    """A gate valve as Kaneka plots it: two stems and two diagonals, one path each."""
    if vertical:
        pts = [((x - h / 2, y - w / 2), (x + h / 2, y - w / 2)), ((x + h / 2, y - w / 2), (x - h / 2, y + w / 2)),
               ((x - h / 2, y + w / 2), (x + h / 2, y + w / 2)), ((x + h / 2, y + w / 2), (x - h / 2, y - w / 2))]
    else:
        pts = [((x - w / 2, y - h / 2), (x - w / 2, y + h / 2)), ((x - w / 2, y + h / 2), (x + w / 2, y - h / 2)),
               ((x + w / 2, y - h / 2), (x + w / 2, y + h / 2)), ((x + w / 2, y + h / 2), (x - w / 2, y - h / 2))]
    for a, b in pts:
        page.draw_line(a, b, width=0)


def legend_page():
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    # gate valve with pipe stubs either side (as on a legend row)
    page.draw_line((40, 50), (50, 50), width=0)
    bow_tie(page, 53, 50, w=5.9, h=4.0)
    page.draw_line((56, 50), (66, 50), width=0)
    # needle valve: the same bow tie with a bar through the middle that sticks out
    page.draw_line((40, 80), (50, 80), width=0)
    page.draw_line((53, 77), (53, 83), width=0)
    bow_tie(page, 53, 80, w=5.9, h=4.0)
    page.draw_line((56, 80), (66, 80), width=0)
    # a lone tick (flange): not distinctive enough to search for
    page.draw_line((53, 108), (53, 112), width=0)
    return doc, page


@pytest.fixture(scope="module")
def templates():
    _doc, page = legend_page()
    syms = [("gate", "Gate Valve", [39, 47, 67, 53]), ("needle", "Needle Valve", [39, 76, 67, 84]),
            ("flange", "Flange Connection", [52, 107, 54, 113])]
    return SY.templates_from_legend(page, syms)


def test_templates_keep_cores(templates):
    names = {t.name for t in templates}
    assert names == {"Gate Valve", "Needle Valve"}                  # the lone tick is dropped
    gate = next(t for t in templates if t.name == "Gate Valve")
    needle = next(t for t in templates if t.name == "Needle Valve")
    assert gate.parts == 4 and needle.parts == 5                     # stubs gone, the needle's bar kept


def test_find_symbols_rotated_and_merged(templates):
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    bow_tie(page, 100, 100)                       # plain
    bow_tie(page, 150, 100, vertical=True)        # rotated a quarter turn
    page.draw_line((150, 103), (150, 107), width=0)   # its stem, drawn right after it
    page.draw_circle((150, 107.6), 0.6, width=0)      # and a junction dot
    bow_tie(page, 200, 100)                       # two valves drawn one after the other, touching
    bow_tie(page, 206.2, 100)
    page.draw_line((300, 100), (330, 100), width=0)   # a pipe: never a symbol
    matches = SY.find_symbols(page.get_drawings(), templates, set())
    gates = [m for m in matches if m.name == "Gate Valve"]
    assert len(gates) == 4, [(m.name, m.rect) for m in matches]
    assert any(m.rotation in (1, 3) for m in gates)


def test_trimmed_drops_dots_and_stubs():
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    bow_tie(page, 50, 50, vertical=True)            # bottom bar at y = 53
    page.draw_line((50, 53), (50, 58), width=0)     # stem down to the pipe
    page.draw_circle((50, 58.6), 0.6, width=0)      # junction dot
    block = SY.blocks_of(SY.parts_of(page.get_drawings()))[0]
    assert len(block.parts) == 6
    assert len(SY.trimmed(block).parts) == 4


# ---------------------------------------------------------------- instruments

def run(text, rect, conf=1.0, o="h"):
    return {"text": text, "rect": list(rect), "orientation": o, "height": rect[3] - rect[1], "confidence": conf,
            "unknown": text.count("�")}


def bubble_page():
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.draw_circle((50, 50), 5, width=0)                    # local: PG-1711-1
    page.draw_circle((100, 50), 5, width=0)                   # panel: bar through the middle
    page.draw_line((95, 50), (105, 50), width=0)
    page.draw_circle((150, 50), 5, width=0)                   # DCS: circle in a square
    page.draw_rect(pymupdf.Rect(145, 45, 155, 55), width=0)
    page.draw_circle((200, 50), 5, width=0)                   # a pump casing: no tag inside
    runs = [run("PG", (48, 46.5, 52, 49)), run("1711-1", (46.5, 51, 53.5, 53.5)),
            run("FA", (98, 46.5, 102, 49)), run("1711", (97, 51, 103, 53.5)),
            run("LIC", (147.5, 46.5, 152.5, 49)), run("17118", (146, 51, 154, 53.5)),
            run("x", (300, 280, 301, 281))]
    return page, runs


def test_instruments_from_bubbles():
    page, runs = bubble_page()
    drawings = page.get_drawings()
    idx = E.SegIndex.build(drawings, set())
    circles = [(50, 50, 10), (100, 50, 10), (150, 50, 10), (200, 50, 10)]
    found = {i.tag: i.frame.shape for i in E.find_instruments(runs, idx, circles)}
    assert found == {"PG-1711-1": "circle", "FA-1711": "circle_bar", "LIC-1711B": "dcs"}


def test_ocr_fallback_for_unread_letters():
    page, runs = bubble_page()
    runs[0] = run("�I", (48, 46.5, 52, 49))                  # letters the glyph dictionary could not read
    idx = E.SegIndex.build(page.get_drawings(), set())
    found = E.find_instruments(runs, idx, [(50, 50, 10)], ocr=lambda rect: ("UYC", None, 0.9))
    assert [(i.tag, i.source) for i in found] == [("UYC-1711-1", "ocr")]


@pytest.mark.parametrize(("text", "loop"), [("1711", "1711"), ("1711-1", "1711-1"), ("I71I-I", "1711-1"),
                                            ("1711A", "1711A"), ("XXXX", "XXXX"), ("2721-2-A", "2721-2-A"),
                                            ("2721-10", "2721-10"), ("PG", None)])
def test_loop_number(text, loop):
    assert E.loop_number(text) == loop


def test_letters_read():
    assert E.letters_read("UYC") and not E.letters_read("II") and not E.letters_read("�I")


# ---------------------------------------------------------------- valves, tags, links

@pytest.mark.parametrize(("text", "parsed"), [
    ('1"-VB-D', ('1"', "VB", "D", None)),
    ('1/2"-VB-0', ('1/2"', "VB", "D", None)),             # zero read for D
    ('3"-VB-D-CS0', ('3"', "VB", "D", "CSO")),            # car seal open
    ("VC-D-T-1711", (None, "VC", "D", "T-1711")),
    ("VB-D", (None, "VB", "D", None)),                     # size split off into another run
])
def test_valve_tags(text, parsed):
    t = E.valve_tags([run(text, (0, 0, 10, 3))])[0]
    assert (t.size, t.type, t.spec, t.extra) == parsed


def test_link_valve_tags_nearest_first():
    valves = [{"rect": [0, 0, 6, 4]}, {"rect": [30, 0, 36, 4]}]
    tags = E.valve_tags([run('1"-VB-D', (0, 6, 8, 8)), run('2"-VB-A', (28, 6, 36, 8))])
    E.link_valve_tags(valves, tags)
    assert [v["tag"]["text"] for v in valves] == ['1"-VB-D', '2"-VB-A']


def test_connect_valves_and_label_pipes():
    valves = [{"rect": [10, -2, 16, 2]}]
    pipes = [[0, 0, 10, 0], [16, 0, 40, 0], [13, 2, 13, 20]]
    E.connect_valves(valves, pipes)
    assert valves[0]["pipes"] == [0, 1, 2]
    runs = E.pipe_runs(pipes, [{"pipes": [0, 1]}])
    assert runs[0] == runs[1] != runs[2]
    labels = [{"canonical": 'NL-1"-D1-III-702017', "rect": [20, -4, 38, -1]}]
    assert E.label_pipes(pipes, labels) == {1: {"line_number": 'NL-1"-D1-III-702017', "distance": 2.5}}


def test_outsized_single_letter_is_not_text():
    from drawingiq.pipeline.glyphs import Glyph, Run, Stroke, TextRun
    from drawingiq.pipeline.text_layer import text_seqnos_of

    def mk(n, h, seq0):
        strokes = [Stroke(seq0 + i, (0, 0, 1, h), None) for i in range(n)]
        return Run("h", strokes, height=h, glyphs=[Glyph(strokes[i:i + 1], i, i + 1) for i in range(n)])

    normal = [mk(4, 2.8, 10 * k) for k in range(5)]
    z = mk(1, 6.1, 900)
    text = [TextRun("ABCD", [0, 0, 1, 1], "h", 2.8, 1.0, 0, frozenset(s.seqno for s in r.strokes)) for r in normal]
    text.append(TextRun("Z", [0, 0, 1, 1], "h", 6.1, 1.0, 0, frozenset({900})))
    seq = text_seqnos_of(normal + [z], text)
    assert 900 not in seq and 10 in seq


def test_score_items():
    gold = [{"c": [0, 0], "tag": "PG-1711"}, {"c": [50, 0], "tag": "TI-1711"}]
    found = [{"c": [1, 1], "tag": "PG-1711"}, {"c": [51, 0], "tag": "TI-1712"}, {"c": [200, 0], "tag": "X"}]
    r = score_items(found, gold, key="tag")
    assert (r["matched"], r["recall"], r["precision"], r["tag_accuracy"]) == (2, 1.0, 0.6667, 0.5)
    assert r["wrong_tag"] == [("TI-1712", "TI-1711")]


def test_valve_tag_text_is_built_from_the_repaired_parts():
    from drawingiq.pipeline.extract import fix_valve_tags, tag_text, valve_tags

    runs = [{"text": '1/2"-VB-0', "rect": [0, 0, 10, 3]}, {"text": '4"-VB-0-CS0', "rect": [0, 10, 10, 13]},
            {"text": "VC-D-T-1711", "rect": [0, 20, 10, 23]}]
    tags = valve_tags(runs)
    assert [t.canonical for t in tags] == ['1/2"-VB-D', '4"-VB-D-CSO', "VC-D-T-1711"]
    assert [t.text for t in tags] == ['1/2"-VB-0', '4"-VB-0-CS0', "VC-D-T-1711"]        # raw reading kept
    assert tag_text(None, "VB", "D", None) == "VB-D"
    # saved extractions: the stale text is rewritten, the raw reading kept, and a second pass changes nothing
    items = {"valves": [{"tag": {"text": '2"-VB-0', "size": '2"', "type": "VB", "spec": "D", "extra": None}},
                        {"tag": {"text": '1"-VB-D-CS0', "size": '1"', "type": "VB", "spec": "D", "extra": "CS0"}},
                        {"tag": None}]}
    assert fix_valve_tags(items) == 2
    assert [v["tag"]["text"] for v in items["valves"][:2]] == ['2"-VB-D', '1"-VB-D-CSO']
    assert items["valves"][0]["tag"]["raw"] == '2"-VB-0'
    assert fix_valve_tags(items) == 0
