"""Read a legend sheet: graphical symbols with their names, and code tables.

A legend sheet is laid out in framed panels. Inside a panel, each symbol is
drawn to the left of its description, one per row. Code tables are rows of
"CODE : meaning". A brace with a word to its right ("} Process") names a group
of the codes to its left.

The steps:
1. read text lines (OCR on the rendered page, see legend_text);
2. split lines into code entries, code tokens and descriptions;
3. collect the drawing paths of each panel (frame lines excluded) and give every
   path to the nearest description on its right; paths that touch a path given
   to another row are leader lines, not symbols;
4. group code entries into tables by column, with the heading line above.

Coordinates are in the displayed page frame (points). Each symbol keeps its
paths as a normalised point set, the signature that step 5 matches on drawings.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pymupdf

from drawingiq.pipeline.glyphs import path_segments
from drawingiq.pipeline.legend_text import (
    TextLine,
    fix_spelling,
    ocr_page,
    read_box,
    render,
    vocabulary,
)

PRODUCER = "legend@0.1"

FRAME_MIN = 80.0          # pt; straight lines at least this long are panel frames
SYMBOL_MAX = 70.0         # pt; paths larger than this are not part of a symbol
ROW_DY = 16.0             # pt; furthest a symbol path may sit from its description's centre line
ROW_DX = 80.0             # pt; furthest a symbol may sit left of its description
LEADER_GAP = 2.5          # pt; a drawing ending closer than this to the text is a leader line
TOUCH = 0.6               # pt; endpoints closer than this are connected
SIGNATURE_POINTS = 256

_CODE = re.compile(r"^[A-Z0-9][A-Za-z0-9()/\-.]{0,11}$")
_ROMAN = {"I", "II", "III", "IV", "V", "VI", "Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ"}
_ENTRY = re.compile(r"^\s*(?P<code>[^:]{0,14}?)\s*:\s*(?P<meaning>.+)$")


# ---------------------------------------------------------------- data

@dataclass
class Path:
    idx: int
    rect: tuple[float, float, float, float]
    segs: np.ndarray            # (n, 4) display coordinates
    closed: bool
    filled: bool
    curves: int

    @property
    def cx(self) -> float:
        return (self.rect[0] + self.rect[2]) / 2

    @property
    def cy(self) -> float:
        return (self.rect[1] + self.rect[3]) / 2

    @property
    def size(self) -> float:
        return max(self.rect[2] - self.rect[0], self.rect[3] - self.rect[1])


@dataclass
class SymbolRow:
    name: str
    description: list[TextLine]
    paths: list[Path] = field(default_factory=list)
    tags: list[TextLine] = field(default_factory=list)    # short codes drawn inside the symbol (PG, FT)
    section: str | None = None

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        rects = [p.rect for p in self.paths] + [t.rect for t in self.tags]
        if not rects:
            return (0.0, 0.0, 0.0, 0.0)
        a = np.array(rects)
        return (float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 2].max()), float(a[:, 3].max()))

    def signature(self) -> dict[str, Any]:
        return signature(self.paths, self.bbox)


@dataclass
class Entry:
    code: str
    meaning: str | None
    rect: tuple[float, float, float, float]
    score: float
    code_x: float = 0.0                # left edge of the code: entries of one table share it
    row: tuple[float, float, float, float] | None = None    # first text line, before continuations
    first: str | None = None                                # meaning on that first line

    def __post_init__(self) -> None:
        self.row = self.row or self.rect
        self.first = self.first if self.first is not None else self.meaning


@dataclass
class Table:
    header: str | None
    entries: list[Entry]
    group: str | None = None           # set for a brace group ("Process")
    rect: tuple[float, float, float, float] | None = None


@dataclass
class LegendPage:
    symbols: list[SymbolRow]
    tables: list[Table]
    lines: list[TextLine]
    frames: list[tuple[float, float, float, float]]

    def to_json(self) -> dict[str, Any]:
        return {
            "producer": PRODUCER,
            "symbols": [{"name": s.name, "section": s.section, "bbox": [round(v, 2) for v in s.bbox],
                         "description_rect": [round(v, 2) for v in _union([d.rect for d in s.description])],
                         "tags": [t.text for t in s.tags], "signature": s.signature()} for s in self.symbols],
            "tables": [{"header": t.header, "group": t.group,
                        "rect": [round(v, 2) for v in t.rect] if t.rect else None,
                        "entries": [{"code": e.code, "meaning": e.meaning, "score": round(e.score, 3),
                                     "rect": [round(v, 2) for v in e.rect]} for e in t.entries]}
                       for t in self.tables],
            "lines": [ln.to_json() for ln in self.lines],
        }


def _union(rects: list[tuple]) -> tuple[float, float, float, float]:
    a = np.array(rects, dtype=float)
    return (float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 2].max()), float(a[:, 3].max()))


# ---------------------------------------------------------------- paths

def display_paths(page: pymupdf.Page, drawings: list[dict]) -> list[Path]:
    m = page.rotation_matrix
    a, b, c, d, e, f = m.a, m.b, m.c, m.d, m.e, m.f
    out = []
    for i, dr in enumerate(drawings):
        segs = np.array(path_segments(dr), dtype=float)
        if not len(segs):
            continue
        x0, y0, x1, y1 = segs[:, 0], segs[:, 1], segs[:, 2], segs[:, 3]
        t = np.stack([a * x0 + c * y0 + e, b * x0 + d * y0 + f, a * x1 + c * y1 + e, b * x1 + d * y1 + f], axis=1)
        rect = (float(min(t[:, 0].min(), t[:, 2].min())), float(min(t[:, 1].min(), t[:, 3].min())),
                float(max(t[:, 0].max(), t[:, 2].max())), float(max(t[:, 1].max(), t[:, 3].max())))
        curves = sum(1 for it in dr["items"] if it[0] == "c")
        out.append(Path(i, rect, t, bool(dr.get("closePath")), dr.get("fill") is not None, curves))
    return out


def frame_lines(paths: list[Path]) -> tuple[list[tuple], list[tuple]]:
    """Long horizontal and vertical straight segments: panel and table frames."""
    hs, vs = [], []
    for p in paths:
        for x0, y0, x1, y1 in p.segs:
            if abs(y1 - y0) < 0.5 and abs(x1 - x0) >= FRAME_MIN:
                hs.append((min(x0, x1), y0, max(x0, x1), y0))
            elif abs(x1 - x0) < 0.5 and abs(y1 - y0) >= FRAME_MIN:
                vs.append((x0, min(y0, y1), x0, max(y0, y1)))
    return hs, vs


def _is_frame(p: Path) -> bool:
    return p.size >= FRAME_MIN and (p.rect[2] - p.rect[0] < 0.5 or p.rect[3] - p.rect[1] < 0.5 or p.size > SYMBOL_MAX * 2)


def _endpoints(p: Path) -> np.ndarray:
    return np.concatenate([p.segs[:, :2], p.segs[:, 2:]])


def _point_seg_dist(pts: np.ndarray, segs: np.ndarray) -> np.ndarray:
    """Distance from each point to the nearest segment."""
    a, b = segs[:, :2], segs[:, 2:]
    ab = b - a
    ll = np.maximum((ab ** 2).sum(1), 1e-9)
    ap = pts[:, None, :] - a[None]
    t = np.clip((ap * ab[None]).sum(2) / ll[None], 0, 1)
    proj = a[None] + t[..., None] * ab[None]
    return np.sqrt(((pts[:, None, :] - proj) ** 2).sum(2)).min(1)


def _touches(p: Path, q: Path) -> bool:
    if (p.rect[0] > q.rect[2] + TOUCH or q.rect[0] > p.rect[2] + TOUCH
            or p.rect[1] > q.rect[3] + TOUCH or q.rect[1] > p.rect[3] + TOUCH):
        return False
    return bool((_point_seg_dist(_endpoints(p), q.segs) < TOUCH).any()
                or (_point_seg_dist(_endpoints(q), p.segs) < TOUCH).any())


def signature(paths: list[Path], bbox: tuple[float, float, float, float]) -> dict[str, Any]:
    """Points sampled evenly along the symbol's strokes, scaled into a unit box.

    Kept with simple counts; drawings can then be searched for the same shape at
    any position and (for step 5) any of the four plot rotations.
    """
    x0, y0, x1, y1 = bbox
    s = max(x1 - x0, y1 - y0, 1e-6)
    segs = np.concatenate([p.segs for p in paths]) if paths else np.zeros((0, 4))
    lens = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1]) if len(segs) else np.zeros(0)
    total = float(lens.sum())
    pts = []
    if total > 0:
        step = total / SIGNATURE_POINTS
        for (ax, ay, bx, by), ln in zip(segs, lens):
            n = max(1, math.ceil(ln / step))
            t = np.linspace(0, 1, n + 1)
            pts.append(np.stack([ax + (bx - ax) * t, ay + (by - ay) * t], axis=1))
    p = np.concatenate(pts) if pts else np.zeros((0, 2))
    p = (p - [x0, y0]) / s
    return {
        "size": [round(x1 - x0, 2), round(y1 - y0, 2)],
        "paths": len(paths),
        "closed": sum(1 for q in paths if q.closed),
        "filled": sum(1 for q in paths if q.filled),
        "curved": sum(1 for q in paths if q.curves),
        "stroke_length": round(total, 2),
        "points": np.round(p[:: max(1, len(p) // SIGNATURE_POINTS)], 3).tolist(),
    }


# ---------------------------------------------------------------- text classes

def is_code(text: str) -> bool:
    t = text.strip()
    if " " in t:
        t = t.replace(" ", "")
        if len(t) > 5:          # "OWNER SUPPLY" is words, "A 1" is an OCR-spaced code
            return False
    if t in _ROMAN:
        return True
    if not _CODE.match(t):
        return False
    letters = [ch for ch in t if ch.isalpha()]
    return sum(ch.isupper() for ch in letters) >= 0.75 * len(letters) if letters else True   # INV(DOx3), not "Valve"


def is_description(text: str) -> bool:
    t = text.strip()
    letters = sum(ch.isalpha() for ch in t)
    return (len(t) >= 4 and letters >= 3 and letters >= 0.5 * len(t.replace(" ", ""))
            and ":" not in t and not is_code(t))


def split_entry(text: str) -> tuple[str, str] | None:
    m = _ENTRY.match(text)
    if not m:
        return None
    code, meaning = m.group("code").strip(" .,;'\"`"), m.group("meaning").strip(" :")
    if code and not is_code(code.replace(" ", "")) and not re.match(r"^[A-Za-z][\w\-() ]{0,14}$", code):
        return None
    return code.replace(" ", ""), meaning


# ---------------------------------------------------------------- analysis

def _same_row(a: tuple, b: tuple, frac: float = 0.5) -> bool:
    oy = min(a[3], b[3]) - max(a[1], b[1])
    return oy >= frac * min(a[3] - a[1], b[3] - b[1])


def _panel_x(x: float, y: float, vframes: list[tuple]) -> tuple[float, float]:
    left, right = -math.inf, math.inf
    for fx, fy0, _, fy1 in vframes:
        if fy0 - 1 <= y <= fy1 + 1:
            if fx <= x:
                left = max(left, fx)
            else:
                right = min(right, fx)
    return left, right


def _panel_y(x: float, y: float, hframes: list[tuple]) -> tuple[float, float]:
    top, bottom = -math.inf, math.inf
    for fx0, fy, fx1, _ in hframes:
        if fx0 - 1 <= x <= fx1 + 1:
            if fy <= y:
                top = max(top, fy)
            else:
                bottom = min(bottom, fy)
    return top, bottom


def _inside(r: tuple, box: tuple, tol: float = 0.5) -> bool:
    return r[0] >= box[0] - tol and r[1] >= box[1] - tol and r[2] <= box[2] + tol and r[3] <= box[3] + tol


def components(paths: list[Path], cell: float = 6.0) -> list[list[Path]]:
    """Groups of paths that touch each other (one drawn symbol, one leader line)."""
    parent = list(range(len(paths)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    grid: dict[tuple[int, int], list[int]] = {}
    for i, p in enumerate(paths):
        for gx in range(int((p.rect[0] - TOUCH) // cell), int((p.rect[2] + TOUCH) // cell) + 1):
            for gy in range(int((p.rect[1] - TOUCH) // cell), int((p.rect[3] + TOUCH) // cell) + 1):
                grid.setdefault((gx, gy), []).append(i)
    seen: set[tuple[int, int]] = set()
    for members in grid.values():
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                i, j = members[a], members[b]
                key = (i, j) if i < j else (j, i)
                if key in seen:
                    continue
                seen.add(key)
                if find(i) != find(j) and _touches(paths[i], paths[j]):
                    parent[find(i)] = find(j)
    out: dict[int, list[Path]] = {}
    for i, p in enumerate(paths):
        out.setdefault(find(i), []).append(p)
    return list(out.values())


def letter_zero(code: str) -> str:
    """A zero between letters is an O: INV(D0x3) -> INV(DOx3)."""
    return re.sub(r"(?<=[A-Za-z(])0(?=[A-Za-z)])", "O", code)


_DIGIT_O = re.compile(r"(?<=\d)[oO]|[oO](?=\.?\d)")


def clean_numbers(text: str) -> str:
    """'1o0Deg.C' -> '100Deg.C', '(O.3MPaG)' -> '(0.3MPaG)': an o between or before digits is a zero."""
    return re.sub(r"\S*\d\S*", lambda m: _DIGIT_O.sub("0", m.group(0)), text)


def analyse(lines: list[TextLine], paths: list[Path]) -> LegendPage:
    hframes, vframes = frame_lines(paths)
    for ln in lines:
        ln.text = clean_numbers(ln.text)

    # 1. classify lines
    raw_entries: list[tuple[TextLine, str, str]] = []
    codes: list[TextLine] = []
    descs: list[TextLine] = []
    others: list[TextLine] = []
    for ln in lines:
        e = split_entry(ln.text)
        if e:
            raw_entries.append((ln, *e))
        elif is_code(ln.text) or (len(ln.text) <= 4 and is_code(ln.text.upper())):
            codes.append(ln)
        elif is_description(ln.text):
            descs.append(ln)
        else:
            others.append(ln)

    used_codes: set[int] = set()

    def left_code(ln: TextLine, max_gap: float = 40) -> TextLine | None:
        left = [c for c in codes if id(c) not in used_codes and _same_row(c.rect, ln.rect)
                and -3 <= ln.rect[0] - c.rect[2] <= max_gap]
        return max(left, key=lambda c: c.rect[2]) if left else None

    def code_of(c: TextLine) -> str:
        return letter_zero(c.text.replace(" ", "").upper())

    entries: list[Entry] = []
    for ln, code, meaning in raw_entries:
        rect, code_x, score = ln.rect, ln.rect[0], ln.score
        if not code:                      # "WS" ... ": Waste Solvent" read as two lines
            c = left_code(ln)
            if c is not None:
                used_codes.add(id(c))
                code, rect, code_x = code_of(c), _union([c.rect, ln.rect]), c.rect[0]
            else:                         # the code is drawn but unread (serif Roman numerals)
                code, code_x, score = "?", ln.rect[0] - 12, 0.0
        entries.append(Entry(letter_zero(code), meaning, rect, score, code_x=code_x))

    # a meaning whose colon OCR missed: a description right of a code, in a column of entries
    for d in list(descs):
        c = left_code(d, 25)
        if c is None:
            continue
        if sum(1 for e in entries if abs(e.code_x - c.rect[0]) <= 6) >= 2:
            used_codes.add(id(c))
            descs.remove(d)
            entries.append(Entry(code_of(c), d.text, _union([c.rect, d.rect]), min(c.score, d.score),
                                 code_x=c.rect[0]))
    for e in entries:
        if e.code == "?" or e.code in _ROMAN:
            region = (e.code_x - 2, e.rect[1], e.code_x + (12.5 if e.code == "?" else 10), e.rect[3])
            roman = read_roman(paths, region)
            if roman:
                e.code, e.score = roman, 0.95
                e.rect = e.row = _union([e.rect, (region[0] + 1, region[1], region[2], region[3])])
            elif e.code in _ROMAN:
                e.score = min(e.score, 0.5)   # OCR is unreliable on serif Roman numerals: ask for a check

    # continuation lines: "(20 to 39Deg.C)" under an entry, "((Internal-Pressure-Induced))" under a description
    def continuation(prev: tuple, ln: TextLine, lower_ok: bool) -> bool:
        gap = ln.rect[1] - prev[3]
        starts = ln.text[:1] in "([" or (lower_ok and ln.text[:1].islower())
        return -0.3 * ln.height <= gap <= 0.6 * ln.height and prev[0] - 2 <= ln.rect[0] <= prev[2] and starts

    for e in sorted(entries, key=lambda e: e.rect[1]):
        for d in sorted(descs + others, key=lambda t: t.rect[1]):
            if continuation(e.rect, d, True):
                e.meaning = f"{e.meaning} {d.text}"
                e.rect = _union([e.rect, d.rect])
                (descs if d in descs else others).remove(d)
    groups: list[list[TextLine]] = []
    for d in sorted(descs, key=lambda t: (t.rect[1], t.rect[0])):
        for g in groups:
            if continuation(_union([x.rect for x in g]), d, False) and abs(d.rect[0] - g[0].rect[0]) < 6:
                g.append(d)
                break
        else:
            groups.append([d])

    # 2. symbols: connected drawings, each given to the nearest description on its right
    words = [ln for g in groups for ln in g] + [ln for ln, _, _ in raw_entries]
    word_rects = [w.rect for w in words] + [e.rect for e in entries] + \
        [c.rect for c in codes if len(c.text.replace(" ", "")) >= 2]
    frames = [p for p in paths if _is_frame(p) or p.size > SYMBOL_MAX]
    candidates = [p for p in paths if not _is_frame(p) and p.size <= SYMBOL_MAX
                  and not any(_inside(p.rect, r, 0.8) for r in word_rects) and not _underline(p, words)]
    rows = [SymbolRow(" ".join(x.text for x in g), g) for g in groups]
    row_rect = [_union([x.rect for x in g]) for g in groups]
    row_cy = [(rr[1] + g[0].rect[3]) / 2 for rr, g in zip(row_rect, groups)]   # centre of the first line

    def owner(rect: tuple) -> int | None:
        cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        best, best_key = None, None
        for i, rr in enumerate(row_rect):
            if rect[2] > rr[0] + 0.5:
                continue
            dy = 0.0 if rr[1] <= cy <= rr[3] else abs(cy - row_cy[i])
            dx = rr[0] - rect[2]
            if dy > ROW_DY or dx > ROW_DX:
                continue
            lo, hi = _panel_x(rr[0] - 1, row_cy[i], vframes)
            top, bottom = _panel_y(rr[0] - 1, row_cy[i], hframes)
            if not (lo <= cx <= hi and top <= cy <= bottom):
                continue
            key = (round(dy / 3), dx)    # nearest row first, then the nearest description to the right
            if best_key is None or key < best_key:
                best, best_key = i, key
        return best

    def spans_rows(rect: tuple) -> int:
        """Descriptions whose centre line a drawing crosses: a leader line crosses several."""
        return len({round(row_cy[i]) for i, rr in enumerate(row_rect)
                    if rect[2] <= rr[0] + 0.5 and rr[0] - rect[2] <= ROW_DX and rect[1] < row_cy[i] < rect[3]})

    comps = components(candidates)

    # a tall brace just left of a word groups the codes to its left ("} Process")
    tables: list[Table] = []
    grouped: set[int] = set()
    braces: set[int] = set()
    for i, (g, rr) in enumerate(zip(groups, row_rect)):
        if len(g) != 1:
            continue
        for k, comp in enumerate(comps):
            b = _union([p.rect for p in comp])
            if not (rr[0] - 8 <= b[2] <= rr[0] + 3 and b[1] < row_cy[i] < b[3] and b[3] - b[1] > 3 * (rr[3] - rr[1])
                    and b[2] - b[0] < 0.4 * (b[3] - b[1]) and sum(1 for p in comp if p.curves) >= 2):
                continue
            lo, _ = _panel_x(rr[0] - 1, row_cy[i], vframes)
            inside = [c for c in codes if id(c) not in used_codes and lo < c.rect[0] and c.rect[2] <= b[0] + 1
                      and b[1] - 3 <= c.cy <= b[3] + 3]
            if len(inside) >= 3:
                tables.append(Table(None, [Entry(code_of(c), None, c.rect, c.score, code_x=c.rect[0])
                                           for c in sorted(inside, key=lambda c: (round(c.rect[0] / 8), c.rect[1]))],
                                    group=rows[i].name, rect=_union([c.rect for c in inside] + [b, rr])))
                used_codes |= {id(c) for c in inside}
                grouped.add(i)
                braces.add(k)
                break

    for k, comp in enumerate(comps):
        if k in braces:
            continue
        rect = _union([p.rect for p in comp])
        if max(rect[2] - rect[0], rect[3] - rect[1]) > SYMBOL_MAX or spans_rows(rect) >= 2:
            continue
        if any(_touches(p, f) for p in comp for f in frames
               if not (f.rect[0] > rect[2] + 1 or f.rect[2] < rect[0] - 1 or f.rect[1] > rect[3] + 1 or f.rect[3] < rect[1] - 1)):
            continue                     # joined to a frame or a long line: table grid, leader, title block
        o = owner(rect)
        if o is not None and row_rect[o][0] - rect[2] >= LEADER_GAP:
            rows[o].paths.extend(comp)
    for c in codes:                      # tags written inside a bubble: PG, FT, INT
        o = owner(c.rect)
        if o is not None and any(q.curves and q.size >= 5 and _inside(c.rect, q.rect, 1.0) for q in rows[o].paths):
            rows[o].tags.append(c)
            used_codes.add(id(c))

    # 3. symbols; a row with no drawing but a short label to its left ("W/E  with EQUIPMENT") is drawn as text
    symbols: list[SymbolRow] = []
    for i, r in enumerate(rows):
        if i in grouped:
            continue
        if not r.paths:
            rr = row_rect[i]
            label = [c for c in codes if id(c) not in used_codes and _same_row(c.rect, rr) and 2 <= rr[0] - c.rect[2] <= 40]
            if label:
                r.tags.append(max(label, key=lambda c: c.rect[2]))
                used_codes.add(id(r.tags[-1]))
                symbols.append(r)
            continue
        if _symbol_like(r):
            symbols.append(r)
    # symbols are listed in columns; a lone "symbol" is a title-block cell or a stray leader
    def same_column(a: SymbolRow, b: SymbolRow) -> bool:
        ax, bx = a.bbox, b.bbox
        ox = min(ax[2], bx[2]) - max(ax[0], bx[0])
        return (abs(a.description[0].rect[0] - b.description[0].rect[0]) <= 15
                and ox >= 0.3 * min(ax[2] - ax[0], bx[2] - bx[0]))
    symbols = [s for s in symbols if any(t is not s and same_column(s, t) for t in symbols)]

    # 4. tables: entries in one column, split at big gaps, titled by the heading above
    in_symbols = {id(x) for s in symbols for x in s.description}
    group_names = {t.group for t in tables}
    headings = [g[0] for g in groups if len(g) == 1 and id(g[0]) not in in_symbols and g[0].text not in group_names]
    cols: list[list[Entry]] = []
    for e in sorted(entries, key=lambda e: e.code_x):
        if cols and abs(e.code_x - cols[-1][-1].code_x) <= 6:
            cols[-1].append(e)
        else:
            cols.append([e])
    blocks: list[list[Entry]] = []
    for col in cols:
        col.sort(key=lambda e: e.rect[1])
        pitch = float(np.median([min(e.rect[3] - e.rect[1], 10.0) for e in col]))
        cur = [col[0]]
        for e in col[1:]:
            if e.rect[1] - cur[-1].rect[3] > 2.0 * pitch:
                blocks.append(cur)
                cur = []
            cur.append(e)
        blocks.append(cur)

    def heading_above(rect: tuple, reach: float) -> TextLine | None:
        above = [h for h in headings if h.rect[3] <= rect[1] + 1 and rect[0] - 40 <= h.rect[0] <= rect[0] + 30
                 and rect[1] - h.rect[3] < reach and not _blocked(h.rect, rect, hframes)]
        return max(above, key=lambda h: h.rect[3]) if above else None

    for g in tables:
        h = heading_above(g.rect, 60)
        g.header = h.text if h else None
    for b in blocks:
        rect = _union([e.rect for e in b])
        h = heading_above(rect, 40)
        header = h.text if h else None
        if header is None:      # entries that continue a group's table (process codes, then WS ...)
            for g in tables:
                if g.group and g.rect and -2 <= rect[1] - g.rect[3] < 30 and abs(g.rect[0] - rect[0]) < 12:
                    header = g.header
        tables.append(Table(header, b, rect=rect))

    # sections: the heading above a symbol in the same panel column (a table's title names no symbols)
    titles = {t.header for t in tables if t.header}
    symbol_headings = [h for h in headings if h.text not in titles]
    for s in symbols:
        lo, hi = _panel_x(s.bbox[0], s.bbox[1], vframes)
        above = [h for h in symbol_headings if lo <= h.rect[0] <= hi and h.rect[3] <= s.bbox[1] + 1]
        if above:
            s.section = max(above, key=lambda h: h.rect[3]).text
    return LegendPage(symbols, [t for t in tables if t.entries], lines, hframes + vframes)


def read_roman(paths: list[Path], region: tuple) -> str | None:
    """Serif Roman numerals (I II III IV) drawn as strokes: count the verticals and find the V."""
    x0, y0, x1, y1 = region
    segs = [s for p in paths if _inside(p.rect, (x0, y0 - 1, x1, y1 + 1), 0.3) for s in p.segs]
    if not segs:
        return None
    h = max(abs(s[3] - s[1]) for s in segs)        # stem height; serifs and neighbours' bars are flat
    if h < 1.5:
        return None
    verts, diags = [], []
    for ax, ay, bx, by in segs:
        dy = abs(by - ay)
        if dy < 0.8 * h:
            continue
        (verts if abs(bx - ax) < 0.15 * dy else diags).append(((ax + bx) / 2, (by - ay) * (bx - ax)))
    xs = sorted({round(x, 1) for x, _ in verts})
    v_at = None
    if len(diags) >= 2 and any(s > 0 for _, s in diags) and any(s < 0 for _, s in diags):
        v_at = sum(x for x, _ in diags) / len(diags)
    if v_at is None:
        return "I" * len(xs) if 1 <= len(xs) <= 3 else None
    left = sum(1 for x in xs if x < v_at)
    right = sum(1 for x in xs if x > v_at)
    out = "I" * left + "V" + "I" * right
    return out if out in _ROMAN else None


def _underline(p: Path, words: list[TextLine]) -> bool:
    x0, y0, x1, y1 = p.rect
    if y1 - y0 > 0.5:
        return False
    for w in words:
        if w.rect[3] - 1 <= y0 <= w.rect[3] + 4:
            ox = min(x1, w.rect[2]) - max(x0, w.rect[0])
            if ox >= 0.7 * min(x1 - x0, w.rect[2] - w.rect[0]):
                return True
    return False


def _blocked(upper: tuple, lower: tuple, hframes: list[tuple]) -> bool:
    """A frame line between a heading and the block below it."""
    x = (lower[0] + lower[2]) / 2
    return any(upper[3] < fy < lower[1] - 0.5 and fx0 <= x <= fx1 for fx0, fy, fx1, _ in hframes)


def _pad(r: tuple, d: float) -> tuple:
    return (r[0] - d, r[1] - d, r[2] + d, r[3] + d)


def _symbol_like(r: SymbolRow) -> bool:
    x0, y0, x1, y1 = r.bbox
    return max(x1 - x0, y1 - y0) >= 2.0 and (x1 - x0) <= SYMBOL_MAX and (y1 - y0) <= SYMBOL_MAX


# ---------------------------------------------------------------- entry point

def read_legend(page: pymupdf.Page, drawings: list[dict] | None = None,
                vocab_extra: set[str] | None = None) -> LegendPage:
    drawings = drawings if drawings is not None else page.get_drawings()
    img = render(page)
    lines = ocr_page(page, img=img)
    vocab = vocabulary(vocab_extra)
    for ln in lines:
        fixed = fix_spelling(ln.text, vocab)
        if fixed != ln.text:
            ln.raw, ln.text = ln.text, fixed
    result = analyse(lines, display_paths(page, drawings))
    reread_entries(img, result, vocab)
    return result


def reread_entries(img: np.ndarray, page: LegendPage, vocab: set[str]) -> None:
    """Read each table row again as one crop, from its code to the panel edge.

    Tiles can split a long row ("... (jacketed" | "Pipe) Stainless ..."); a crop of
    just that row gives the detector the whole line.
    """
    vframes = [f for f in page.frames if abs(f[0] - f[2]) < 0.5]
    for t in page.tables:
        if t.group:
            continue
        for e in t.entries:
            r = e.row
            cy = (r[1] + r[3]) / 2
            _, right = _panel_x(r[2] - 1, cy, vframes)
            right = min(right - 1, e.code_x + 320) if math.isfinite(right) else e.code_x + 320
            pad = 0.15 * (r[3] - r[1])
            got = [x for x in read_box(img, (e.code_x - 3, r[1] - pad, right, r[3] + pad))
                   if r[1] - pad <= x.cy <= r[3] + pad]
            if not got:
                continue
            parsed = split_entry(clean_numbers(" ".join(x.text for x in got)))
            if not parsed or not parsed[1]:
                continue
            new = fix_spelling(parsed[1], vocab)
            if e.first and len(new) > len(e.first) + 3 and new.lower().startswith(e.first.lower()[:6]):
                e.meaning = new + (e.meaning or "")[len(e.first):]
                e.first = new
