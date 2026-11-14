"""Legend reading: text clean-up, Roman numerals from strokes, and layout analysis on a synthetic sheet."""

import numpy as np
import pytest

from drawingiq.pipeline import legend as L
from drawingiq.pipeline.legend_text import TextLine, _dedupe, fix_spelling, merge_text, vocabulary


def path(idx: int, segs: list[tuple[float, float, float, float]], curves: int = 0) -> L.Path:
    a = np.array(segs, dtype=float)
    rect = (float(min(a[:, 0].min(), a[:, 2].min())), float(min(a[:, 1].min(), a[:, 3].min())),
            float(max(a[:, 0].max(), a[:, 2].max())), float(max(a[:, 1].max(), a[:, 3].max())))
    return L.Path(idx, rect, a, closed=False, filled=False, curves=curves)


def line(text: str, rect: tuple[float, float, float, float], score: float = 0.99) -> TextLine:
    return TextLine(text, rect, score)


# ---------------------------------------------------------------- text

@pytest.mark.parametrize(("raw", "fixed"), [
    ("Mcin Process Line", "Main Process Line"),
    ("Piping Matericl", "Piping Material"),
    ("Hot Water Retum", "Hot Water Return"),
    ("Sight Glcss", "Sight Glass"),
    ("Carbon steel Pipe (ANSl 150lb RF)", "Carbon steel Pipe (ANSI 150lb RF)"),
    ("Gate Valve", "Gate Valve"),          # known words stay
    ("SOL4 HPW", "SOL4 HPW"),              # codes stay
])
def test_fix_spelling(raw, fixed):
    assert fix_spelling(raw, vocabulary({"ansi", "steel"})) == fixed


@pytest.mark.parametrize(("raw", "clean"), [
    ("Temperature Above 1o0Deg.C", "Temperature Above 100Deg.C"),
    ("Nitrogen (O.3MPaG)", "Nitrogen (0.3MPaG)"),
    ("SOL4 and CO2", "SOL4 and C02"),      # an O touching a digit is read as zero, by design
    ("Cooling Water", "Cooling Water"),
])
def test_clean_numbers(raw, clean):
    assert L.clean_numbers(raw) == clean


def test_letter_zero():
    assert L.letter_zero("INV(D0x3)") == "INV(DOx3)"
    assert L.letter_zero("A10") == "A10"
    assert L.letter_zero("SAX015ALP") == "SAX015ALP"


def test_merge_split_readings():
    assert merge_text("I : Process Fluid Temperature Above", "Temperature Above 100Deg.C") == \
        "I : Process Fluid Temperature Above 100Deg.C"
    assert merge_text("Waste Gas", "High Density") is None


def test_dedupe_keeps_whole_line():
    whole = line(": 304 Stainless Steel Pipe (jacketed Pipe) Stainless", (370, 677, 560, 685))
    part = line(": 304 Stainless Steel Pipe (jacketed", (370, 677, 459, 685))
    left = line("I : Process Fluid Temperature Above", (353, 467, 457, 473))
    right = line("Temperature Above 100Deg.C", (404, 466, 484, 474))
    out = {t.text for t in _dedupe([part, whole, left, right])}
    assert out == {whole.text, "I : Process Fluid Temperature Above 100Deg.C"}


def test_code_and_entry_classes():
    assert L.is_code("SAX015ALP") and L.is_code("INV(DOx3)") and L.is_code("A/M") and L.is_code("A 1")
    assert not L.is_code("OWNER SUPPLY") and not L.is_code("Valve")
    assert L.is_description("Gate Valve") and L.is_description("THERMISTOR ON CANNED PUMP")
    assert not L.is_description("C35 -101001")
    assert L.split_entry("WS : Waste Solvent") == ("WS", "Waste Solvent")
    assert L.split_entry(". : Inverter (Analogue-Output)") == ("", "Inverter (Analogue-Output)")
    assert L.split_entry("Stop-ANN : ANN Unit (Spare Equip Stop)") == ("Stop-ANN", "ANN Unit (Spare Equip Stop)")


# ---------------------------------------------------------------- Roman numerals

def _numeral(x: float, y: float, kind: str, idx0: int) -> list[L.Path]:
    """Serif Roman numeral as plotted on the Kaneka legend: bars top and bottom, stems or a V."""
    h = 4.1
    out = [path(idx0, [(x, y, x + 2.3, y)]), path(idx0 + 1, [(x, y + h, x + 2.3, y + h)])]
    stems = {"I": [x + 1.2], "II": [x + 0.6, x + 1.7], "III": [x + 0.6, x + 1.2, x + 1.7], "IV": [x + 0.6]}[kind]
    for i, sx in enumerate(stems):
        out.append(path(idx0 + 2 + i, [(sx, y, sx, y + h)]))
    if kind == "IV":
        out.append(path(idx0 + 9, [(x + 1.2, y, x + 2.0, y + h)]))
        out.append(path(idx0 + 10, [(x + 2.9, y, x + 2.0, y + h)]))
    return out


@pytest.mark.parametrize("kind", ["I", "II", "III", "IV"])
def test_read_roman(kind):
    paths = _numeral(354.5, 468.2, kind, 0) + _numeral(354.5, 474.9, "I", 100)   # a neighbour below
    assert L.read_roman(paths, (352, 467, 362, 473)) == kind


# ---------------------------------------------------------------- layout

def synthetic_page():
    paths = [
        # panel frame: two long verticals and a top line
        path(0, [(0, 0, 0, 300)]), path(1, [(400, 0, 400, 300)]), path(2, [(0, 0, 400, 0)]),
        # symbol rows: a line, a valve (line + bow tie), a dashed line
        path(10, [(10, 20, 40, 20)]),
        path(11, [(10, 40, 22, 40)]), path(12, [(22, 37, 28, 43), (28, 43, 28, 37), (28, 37, 22, 43), (22, 43, 22, 37)]),
        path(13, [(28, 40, 40, 40)]),
        path(14, [(10, 60, 14, 60)]), path(15, [(17, 60, 21, 60)]), path(16, [(24, 60, 28, 60)]),
        # a brace grouping three codes, with its word to the right (curved ends)
        path(20, [(250, 100, 252, 102)], curves=1), path(21, [(252, 102, 252, 125)]),
        path(22, [(252, 125, 255, 127)], curves=1), path(23, [(255, 127, 252, 129)], curves=1),
        path(24, [(252, 129, 252, 152)]), path(25, [(252, 152, 250, 154)], curves=1),
    ]
    lines = [
        line("Piping Symbol", (50, 5, 100, 11)),
        line("Main Process Line", (50, 17, 110, 23)),
        line("Gate Valve", (50, 37, 90, 43)),
        line("Electric Wiring", (50, 57, 100, 63)),
        line("Fluid Symbol", (200, 85, 245, 91)),
        line("ACL", (205, 100, 215, 106)), line("ALP", (205, 110, 215, 116)), line("M99", (205, 120, 215, 126)),
        line("Process", (256, 124, 280, 130)),
        line("WS", (205, 160, 213, 166)), line(": Waste Solvent", (220, 160, 270, 166)),
        line("WW", (205, 168, 213, 174)), line("Wastewater", (222, 168, 260, 174)),   # colon lost by OCR
        line("WG : Waste Gas", (205, 176, 260, 182)),
        line("Temperature Classification", (200, 200, 290, 206)),
        line(": Process Fluid Temperature Above 100Deg.C", (215, 210, 330, 216)),
        line("II : Process Fluid Temperature Between 40 and 100Deg.C", (205, 218, 340, 224)),
        line("(20 to 39Deg.C)", (260, 225, 300, 231)),
    ]
    paths += _numeral(205.5, 211, "I", 200)
    return lines, paths


def test_analyse_synthetic_legend():
    lines, paths = synthetic_page()
    page = L.analyse(lines, paths)

    names = {s.name: s for s in page.symbols}
    assert set(names) == {"Main Process Line", "Gate Valve", "Electric Wiring"}
    assert len(names["Gate Valve"].paths) == 3                  # line, body, line: one symbol
    assert len(names["Electric Wiring"].paths) == 3              # dashes join one row
    assert names["Gate Valve"].section == "Piping Symbol"
    sig = names["Gate Valve"].signature()
    assert sig["paths"] == 3 and 0 < len(sig["points"]) <= L.SIGNATURE_POINTS + 10

    groups = [t for t in page.tables if t.group]
    assert len(groups) == 1 and groups[0].group == "Process"
    assert [e.code for e in groups[0].entries] == ["ACL", "ALP", "M99"]
    assert groups[0].header == "Fluid Symbol"

    fluid = next(t for t in page.tables if any(e.code == "WS" for e in t.entries))
    assert {e.code: e.meaning for e in fluid.entries} == {"WS": "Waste Solvent", "WW": "Wastewater", "WG": "Waste Gas"}
    assert fluid.header == "Fluid Symbol"                       # continues the group's table

    temp = next(t for t in page.tables if t.header == "Temperature Classification")
    by_code = {e.code: e.meaning for e in temp.entries}
    assert by_code["I"] == "Process Fluid Temperature Above 100Deg.C"   # numeral read from strokes
    assert by_code["II"].endswith("(20 to 39Deg.C)")                     # continuation line joined
