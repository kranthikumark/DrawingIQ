"""Vector primitives of a drawing: lines, dashed (signal) lines, circles, polygons.

Read straight from the PDF's paths; text strokes (already decoded by the glyph
layer) are left out. Kaneka sheets are plotted as hairlines with no dash
pattern: dashed signal lines arrive as runs of short collinear segments, so
dashes are recovered geometrically.

Output is plain data for the linking stage (Step 5): PDF points in the page's
unrotated frame, as get_drawings returns them.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from drawingiq.pipeline.glyphs import path_segments

PRODUCER = "geometry@0.1"

BUBBLE_DIAMETER = (7.0, 14.0)     # pt; instrument bubbles on A3 plots (Kaneka: 10.0)
DOT_MAX_DIAMETER = 2.5            # junction dots / small markers
LONG_SEGMENT = 3.0                # pt; shorter segments are dash or symbol pieces
DASH_MAX = 4.0                    # longest dash
DASH_GAP = (0.3, 3.5)             # gap between dashes
ANGLE_TOL = math.radians(2.0)
OFFSET_TOL = 0.25                 # pt; perpendicular distance for "collinear"
ENDPOINT_TOL = 0.3                # pt; endpoints closer than this are the same node


@dataclass
class Circle:
    cx: float
    cy: float
    d: float
    kind: str                     # bubble / dot / other
    filled: bool
    color: tuple[float, ...] | None
    seqno: int


@dataclass
class Polygon:
    points: list[tuple[float, float]]
    kind: str                     # square / rectangle / hexagon / diamond / triangle / polygon
    filled: bool
    color: tuple[float, ...] | None
    seqno: int


@dataclass
class Line:
    x0: float
    y0: float
    x1: float
    y1: float
    kind: str                     # solid / dashed
    color: tuple[float, ...] | None
    pieces: int = 1

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)


@dataclass
class Geometry:
    circles: list[Circle] = field(default_factory=list)
    polygons: list[Polygon] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    junctions: list[tuple[float, float]] = field(default_factory=list)

    def stats(self) -> dict[str, Any]:
        count = defaultdict(int)
        for c in self.circles:
            count[f"circle_{c.kind}"] += 1
        for p in self.polygons:
            count[f"polygon_{p.kind}"] += 1
        for ln in self.lines:
            count[f"line_{ln.kind}"] += 1
        count["junctions"] = len(self.junctions)
        return dict(sorted(count.items()))

    def to_json(self) -> dict[str, Any]:
        def r(v: float) -> float:
            return round(float(v), 2)

        return {
            "producer": PRODUCER,
            "stats": self.stats(),
            "circles": [{"c": [r(c.cx), r(c.cy)], "d": r(c.d), "kind": c.kind, "filled": c.filled}
                        for c in self.circles],
            "polygons": [{"points": [[r(x), r(y)] for x, y in p.points], "kind": p.kind,
                          "filled": p.filled} for p in self.polygons],
            "lines": [{"p": [r(ln.x0), r(ln.y0), r(ln.x1), r(ln.y1)], "kind": ln.kind,
                       "color": ln.color} for ln in self.lines],
            "junctions": [[r(x), r(y)] for x, y in self.junctions],
        }


# ---------------------------------------------------------------- shapes

def _as_circle(d: dict) -> Circle | None:
    items = d["items"]
    if len(items) != 4 or any(i[0] != "c" for i in items):
        return None
    r = d["rect"]
    if abs(r.width - r.height) > 0.05 * max(r.width, 0.1) + 0.05:
        return None
    dia = (r.width + r.height) / 2
    if BUBBLE_DIAMETER[0] <= dia <= BUBBLE_DIAMETER[1]:
        kind = "bubble"
    elif dia <= DOT_MAX_DIAMETER:
        kind = "dot"
    else:
        kind = "other"
    return Circle((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, dia, kind, d.get("fill") is not None,
                  d.get("color"), d["seqno"])


def _closed_vertices(d: dict) -> list[tuple[float, float]] | None:
    items = d["items"]
    if len(items) == 1 and items[0][0] == "re":
        r = items[0][1]
        return [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
    if len(items) == 1 and items[0][0] == "qu":
        q = items[0][1]
        return [(p.x, p.y) for p in (q.ul, q.ur, q.lr, q.ll)]
    if not items or any(i[0] != "l" for i in items) or len(items) > 12:
        return None
    pts = [(items[0][1].x, items[0][1].y)] + [(i[2].x, i[2].y) for i in items]
    if math.dist(pts[0], pts[-1]) > ENDPOINT_TOL and not d.get("closePath"):
        return None
    pts = pts[:-1] if math.dist(pts[0], pts[-1]) <= ENDPOINT_TOL else pts
    # drop collinear midpoints
    out = []
    for i, p in enumerate(pts):
        a, b = pts[i - 1], pts[(i + 1) % len(pts)]
        cross = (p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0])
        if abs(cross) > 1e-3 * max(1.0, math.dist(a, b)) ** 2:
            out.append(p)
    return out if len(out) >= 3 else None


def _polygon_kind(pts: list[tuple[float, float]]) -> str:
    n = len(pts)
    sides = [math.dist(pts[i], pts[(i + 1) % n]) for i in range(n)]
    regular = max(sides) - min(sides) <= 0.15 * max(sides)
    if n == 3:
        return "triangle"
    if n == 4:
        axis = all(abs(pts[i][0] - pts[(i + 1) % 4][0]) < 0.05 or abs(pts[i][1] - pts[(i + 1) % 4][1]) < 0.05
                   for i in range(4))
        if axis:
            return "square" if regular else "rectangle"
        return "diamond" if regular else "polygon"
    if n == 6 and regular:
        return "hexagon"
    return "polygon"


# ---------------------------------------------------------------- lines

def _merge_collinear(segs: np.ndarray, colors: list, max_gap: float, kind: str) -> list[Line]:
    """Chain collinear segments whose ends are within max_gap into lines."""
    if not len(segs):
        return []
    ang = np.arctan2(segs[:, 3] - segs[:, 1], segs[:, 2] - segs[:, 0]) % math.pi
    # canonical direction + offset of the infinite line, for grouping
    nx, ny = -np.sin(ang), np.cos(ang)
    off = segs[:, 0] * nx + segs[:, 1] * ny
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    n_angles = round(math.pi / ANGLE_TOL)
    for i, (a, o) in enumerate(zip(ang, off)):
        groups[(round(a / ANGLE_TOL) % n_angles, round(o / OFFSET_TOL))].append(i)
    out: list[Line] = []
    for idx in groups.values():
        ux, uy = math.cos(ang[idx[0]]), math.sin(ang[idx[0]])
        spans = []
        for i in idx:
            t0 = segs[i, 0] * ux + segs[i, 1] * uy
            t1 = segs[i, 2] * ux + segs[i, 3] * uy
            spans.append((min(t0, t1), max(t0, t1), i))
        spans.sort()
        cur = [spans[0]]
        for sp in spans[1:]:
            if sp[0] - max(s[1] for s in cur) <= max_gap:
                cur.append(sp)
            else:
                out.append(_line_from(cur, segs, ux, uy, colors, kind))
                cur = [sp]
        out.append(_line_from(cur, segs, ux, uy, colors, kind))
    return out


def _line_from(chain, segs, ux, uy, colors, kind) -> Line:
    t0 = min(s[0] for s in chain)
    t1 = max(s[1] for s in chain)
    i = chain[0][2]
    # a point on the line, then extend along the direction
    px, py = segs[i, 0], segs[i, 1]
    tp = px * ux + py * uy
    return Line(px + (t0 - tp) * ux, py + (t0 - tp) * uy, px + (t1 - tp) * ux, py + (t1 - tp) * uy,
                kind, colors[i], pieces=len(chain))


def _dashed(short: np.ndarray, colors: list) -> list[Line]:
    """Chains of >=3 short collinear dashes with small gaps -> dashed (signal) lines."""
    chains = _merge_collinear(short, colors, DASH_GAP[1], "dashed")
    return [ln for ln in chains if ln.pieces >= 3 and ln.length >= 8.0]


def _junctions(lines: list[Line]) -> list[tuple[float, float]]:
    """Points where a line ends on the interior of another (T) or two lines cross."""
    solid = [ln for ln in lines if ln.length >= LONG_SEGMENT]
    if not solid:
        return []
    arr = np.array([[ln.x0, ln.y0, ln.x1, ln.y1] for ln in solid])
    out = set()
    for ln in solid:
        for ex, ey in ((ln.x0, ln.y0), (ln.x1, ln.y1)):
            # distance from the endpoint to every other segment
            dx, dy = arr[:, 2] - arr[:, 0], arr[:, 3] - arr[:, 1]
            L2 = dx * dx + dy * dy
            t = np.clip(((ex - arr[:, 0]) * dx + (ey - arr[:, 1]) * dy) / np.where(L2 > 0, L2, 1), 0, 1)
            px, py = arr[:, 0] + t * dx, arr[:, 1] + t * dy
            dist = np.hypot(px - ex, py - ey)
            interior = (t > 0.02) & (t < 0.98) & (dist <= ENDPOINT_TOL)
            if interior.any():
                out.add((round(ex, 1), round(ey, 1)))
    return sorted(out)


# ---------------------------------------------------------------- page

def extract(drawings: list[dict], text_seqnos: set[int] | None = None) -> Geometry:
    """Primitives of one page. `text_seqnos`: paths the glyph layer read as text."""
    text_seq = text_seqnos or set()
    g = Geometry()
    long_segs, long_cols, short_segs, short_cols = [], [], [], []
    for d in drawings:
        if d["seqno"] in text_seq:
            continue
        c = _as_circle(d)
        if c:
            g.circles.append(c)
            continue
        verts = _closed_vertices(d)
        if verts and max(math.dist(verts[0], v) for v in verts) >= 2.0:
            g.polygons.append(Polygon(verts, _polygon_kind(verts), d.get("fill") is not None,
                                      d.get("color"), d["seqno"]))
            continue
        if d.get("fill") is not None and d["type"] == "f":
            continue                                  # filled symbol bodies (arrows, valve fills)
        for x0, y0, x1, y1 in path_segments(d):
            seg_len = math.hypot(x1 - x0, y1 - y0)
            if seg_len < 0.05:
                continue
            if seg_len >= LONG_SEGMENT:
                long_segs.append((x0, y0, x1, y1))
                long_cols.append(d.get("color"))
            elif seg_len <= DASH_MAX:
                short_segs.append((x0, y0, x1, y1))
                short_cols.append(d.get("color"))
    g.lines = _merge_collinear(np.array(long_segs).reshape(-1, 4), long_cols, ENDPOINT_TOL, "solid")
    g.lines += _dashed(np.array(short_segs).reshape(-1, 4), short_cols)
    g.junctions = _junctions([ln for ln in g.lines if ln.kind == "solid"])
    return g
