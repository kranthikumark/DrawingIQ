"""The cross-sheet graph: off-sheet connectors paired up, lines de-duplicated, control loops, QA.

Off-sheet connectors. A Kaneka connector is a pentagon around the other drawing's
number: long lines above and below the text, a square end and a slanted tip. A pipe
meeting the tip flows into this sheet from the other drawing; a pipe leaving the
square end flows out to it. The fluid code is written just above the box. Each
connector is paired with the matching connector on the other sheet by the line
number on its pipe, its fluid, and opposite direction.

Everything works in each text run's own frame (u along the reading direction,
v across it), so rotated sheets need nothing special.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from drawingiq.pipeline.glyphs import path_segments, rect_uv, to_uv

PRODUCER = "graph@0.1"
# Stroke-font slips seen on Kaneka sheets: the leading K of rotated text read as "<" (so the match
# starts at MS), D read as 0 ("PI0"), and "PID" squeezed to "MD" / "M0". A connector still needs a
# closed box around the number, so the looser match does not pick up notes.
DRAWING_REF = re.compile(r"(?:MS-PR-PI[D0O]|(?<![A-Z0-9])M[D0])-(\d{3})-(\d{2})(?:-(\d{1,3}))?")
BOX_GAP = 4.0           # pt between the drawing number and the box's top or bottom line
TIP_REACH = 12.0        # pt beyond the box where the tip may end
ATTACH = 2.5            # pt from a box end to a pipe end
FLUID_RE = re.compile(r"^[A-Z][A-Z0-9]{0,8}$")


def canonical(m: re.Match) -> str:
    return f"KMS-PR-PID-{m.group(1)}-{m.group(2)}-{(m.group(3) or '1').zfill(3)}"


@dataclass
class Connector:
    target: str                      # the other drawing's number (canonical)
    text: str
    rect: list[float]                # box, page frame (unrotated)
    direction: str                   # in / out / unknown
    fluid: str | None = None
    label: str | None = None         # other text in the box (equipment, e.g. T2711)
    line_number: str | None = None   # on the attached pipe
    line_no: str | None = None
    attached: bool = False
    run: int = -1
    evidence: dict[str, Any] = field(default_factory=dict)   # tip side and what meets each end

    def to_json(self) -> dict[str, Any]:
        return {"target": self.target, "text": self.text, "rect": [round(v, 2) for v in self.rect],
                "direction": self.direction, "fluid": self.fluid, "label": self.label,
                "line_number": self.line_number, "line_no": self.line_no, "attached": self.attached,
                "run": self.run, "evidence": self.evidence}


def _segments_near(segs: np.ndarray, rect: tuple[float, float, float, float], pad: float) -> np.ndarray:
    x0, y0, x1, y1 = rect
    lo_x = np.minimum(segs[:, 0], segs[:, 2])
    hi_x = np.maximum(segs[:, 0], segs[:, 2])
    lo_y = np.minimum(segs[:, 1], segs[:, 3])
    hi_y = np.maximum(segs[:, 1], segs[:, 3])
    keep = (hi_x >= x0 - pad) & (lo_x <= x1 + pad) & (hi_y >= y0 - pad) & (lo_y <= y1 + pad)
    return segs[keep]


def page_segments(drawings: list[dict], skip: set[int]) -> np.ndarray:
    out = []
    for d in drawings:
        if d["seqno"] in skip:
            continue
        r = d["rect"]
        if max(r.width, r.height) > 400:          # the sheet frame
            continue
        out.extend(path_segments(d))
    return np.array(out, dtype=float).reshape(-1, 4)


LABEL_REACH = 100.0      # pt along the pipe from the connector to a line-number label


def find_connectors(runs: list[dict[str, Any]], segs: np.ndarray, pipes: list[dict[str, Any]],
                    this_sheet: str | None = None, labels: list[dict[str, Any]] | None = None) -> list[Connector]:
    """Connector boxes around drawing-number text; mentions without a box (notes) are left out.

    `labels`: line-number labels on the sheet ({canonical, line_no, rect, orientation}). When the
    pipe at the connector carries no line number, the label written along that pipe next to the
    box is used.
    """
    out = []
    pipe_ends = []
    for p in pipes:
        x0, y0, x1, y1 = p["p"]
        pipe_ends.append(((x0, y0), p))
        pipe_ends.append(((x1, y1), p))
    for ri, r in enumerate(runs):
        t = r["text"].replace(" ", "")
        m = DRAWING_REF.search(t)
        if not m:
            continue
        target = canonical(m)
        if target == this_sheet:
            continue
        o = r["orientation"]
        u0, v0, u1, v1 = rect_uv(o, tuple(r["rect"]))
        # only the drawing number has to sit in the box: trim other words in the run ("... -")
        start = max(0, m.start() - 1)
        w = (u1 - u0) / max(len(t), 1)
        u0, u1 = u0 + w * start, u0 + w * m.end()
        near = _segments_near(segs, tuple(r["rect"]), 30)
        if not len(near):
            continue
        a_u, a_v = to_uv(o, near[:, 0], near[:, 1])
        b_u, b_v = to_uv(o, near[:, 2], near[:, 3])
        along = np.abs(b_v - a_v) < 0.05
        length = np.abs(b_u - a_u)
        lo_u, hi_u = np.minimum(a_u, b_u), np.maximum(a_u, b_u)
        # The box lines run under most of the number. The number may overhang them (over the tip, or
        # written above or below a box shorter than itself), so ask for 75% cover, not both ends.
        cover = np.minimum(hi_u, u1) - np.maximum(lo_u, u0)
        spans = along & (cover >= 0.75 * (u1 - u0)) & (length <= 2.5 * (u1 - u0))
        box = None
        for top, bottom in _box_lines(a_v[spans], lo_u[spans], hi_u[spans], v0, v1):
            above = spans & (np.abs(a_v - top) < 0.05)
            below = spans & (np.abs(a_v - bottom) < 0.05)
            box_u0 = float(min(lo_u[above].min(), lo_u[below].min()))
            box_u1 = float(max(hi_u[above].max(), hi_u[below].max()))
            # a real box is closed at its square end by a stroke from one line to the other;
            # two lines of neighbouring stacked boxes are not
            across = (np.abs(b_u - a_u) < 0.3) & (np.minimum(a_v, b_v) <= top + 0.5) & \
                     (np.maximum(a_v, b_v) >= bottom - 0.5)
            ends = (np.abs(a_u - box_u0) < 1.0) | (np.abs(a_u - box_u1) < 1.0)
            if (across & ends).any():
                box = (top, bottom)
                break
        if box is None:
            continue                                        # a mention in notes or a title block
        top, bottom = box
        # The tip: slanted strokes that start where the box lines end, inside the box's height.
        # A flow arrow on the pipe next to the square end is also slanted but does not start on
        # the box lines, and the square end has a stroke across, so that end is never the tip.
        slanted = (np.abs(b_v - a_v) > 0.3) & (np.abs(b_u - a_u) > 0.3) & \
                  (np.minimum(a_v, b_v) >= top - 0.5) & (np.maximum(a_v, b_v) <= bottom + 0.5)

        ends_uv = (a_u, a_v, b_u, b_v)
        right = slanted & (lo_u >= box_u1 - 0.5) & (hi_u <= box_u1 + TIP_REACH) & _on_corner(ends_uv, box_u1, top, bottom)
        left = slanted & (hi_u <= box_u0 + 0.5) & (lo_u >= box_u0 - TIP_REACH) & _on_corner(ends_uv, box_u0, top, bottom)
        square_left = bool((across & (np.abs(a_u - box_u0) < 1.0)).any())
        square_right = bool((across & (np.abs(a_u - box_u1) < 1.0)).any())
        if right.any() and not square_right and (square_left or not left.any()):
            tip_side = "right"
        elif left.any() and not square_left and (square_right or not right.any()):
            tip_side = "left"
        else:
            tip_side = None
        tip_u = float(hi_u[right].max()) if tip_side == "right" else float(lo_u[left].min()) if tip_side == "left" else None
        mid_v = (top + bottom) / 2
        end_u0 = tip_u if tip_side == "left" else box_u0
        end_u1 = tip_u if tip_side == "right" else box_u1

        # which end a pipe meets
        # A pipe meets the connector on its centre line. The box's own top and bottom lines are
        # also in the pipe list and end at the square end, so ends near those lines are not pipes.
        # A line can meet both ends: the pipe at one, and at the other a short leader to a tag
        # box (steam traps: ST3-F-8). The pipe is the one carrying a line number, else the longer.
        reach = max(1.0, (bottom - top) / 2 - 1.0)
        at: dict[str, tuple[float, dict]] = {}
        for (px, py), p in pipe_ends:
            pu, pv = to_uv(o, np.array([px]), np.array([py]))
            pu, pv = float(pu[0]), float(pv[0])
            if abs(pv - mid_v) > reach:
                continue
            for side, end in (("left", end_u0), ("right", end_u1)):
                d = abs(pu - end) + abs(pv - mid_v)
                if abs(pu - end) <= ATTACH and (side not in at or d < at[side][0]):
                    at[side] = (d, p)

        def weight(p: dict) -> tuple[bool, float]:
            x0, y0, x1, y1 = p["p"]
            return bool(p.get("line_number")), float(np.hypot(x1 - x0, y1 - y0))

        attached_side, attached_pipe = None, None
        if at:
            attached_side = max(at, key=lambda sd: weight(at[sd][1]))
            attached_pipe = at[attached_side][1]
        evidence = {"tip": tip_side, "ends": {sd: {"length": round(weight(p)[1], 1), "line_number": p.get("line_number")}
                                              for sd, (_d, p) in at.items()}}
        line_number = (attached_pipe or {}).get("line_number")
        if line_number and (attached_pipe or {}).get("line_source") not in (None, "label"):
            evidence["line_number_from"] = "pipe network"         # carried round bends / tees: weaker
        if not line_number and attached_side and labels:
            line_number = _label_along(labels, o, attached_side, end_u0, end_u1, mid_v, bottom - top)
            if line_number:
                evidence["line_number_from"] = "label beside the pipe"
        if tip_side and attached_side:
            direction = "in" if attached_side == tip_side else "out"
        else:
            direction = "unknown"

        # fluid code just above the box; other words inside it
        fluid = label = None
        for rj, q in enumerate(runs):
            if rj == ri or q["orientation"] != o:
                continue
            qu0, qv0, qu1, qv1 = rect_uv(o, tuple(q["rect"]))
            qt = q["text"].replace(" ", "")
            if qv1 <= top + 0.5 and top - qv1 <= 6 and end_u0 - 2 <= qu0 <= end_u1 and FLUID_RE.match(qt) \
                    and not DRAWING_REF.search(qt):
                if fluid is None or qv1 > fluid[1]:
                    fluid = (qt, qv1)
            elif qv0 >= top - 0.5 and qv1 <= bottom + 0.5 and qu0 >= box_u0 - 1 and qu1 <= box_u1 + 1 \
                    and not DRAWING_REF.search(qt) and len(qt) >= 3:
                label = qt
        # box rectangle back in page coordinates
        us = [end_u0, end_u1]
        vs = [top, bottom]
        pts = [_from_uv(o, u, v) for u in us for v in vs]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        rect = [min(xs), min(ys), max(xs), max(ys)]
        if any(c.target == target and max(abs(a - b) for a, b in zip(c.rect, rect)) < 1.0 for c in out):
            continue                                        # the same box read from two overlapping runs
        out.append(Connector(target, t, [min(xs), min(ys), max(xs), max(ys)], direction,
                             fluid[0] if fluid else None, label,
                             line_number, None, attached_side is not None, ri, evidence))
    for c in out:
        if c.line_number:
            c.line_no = c.line_number[-6:]
    return out


def _label_along(labels: list[dict[str, Any]], o: str, side: str, end_u0: float, end_u1: float,
                 mid_v: float, height: float) -> str | None:
    """The line-number label written along the pipe that leaves the connector on `side`."""
    best = None
    for lb in labels:
        if lb.get("orientation") != o or not lb.get("canonical"):
            continue
        lu0, lv0, lu1, lv1 = rect_uv(o, tuple(lb["rect"]))
        # beside the pipe: the label's baseline just above the centre line, or its top just below
        if not (mid_v - 2 * height - 6 <= lv1 <= mid_v + 1.5 or mid_v - 1.5 <= lv0 <= mid_v + height + 4):
            continue
        gap = (end_u0 - lu1) if side == "left" else (lu0 - end_u1)
        if -2.0 <= gap <= LABEL_REACH and (best is None or gap < best[0]):
            best = (gap, lb["canonical"])
    return best[1] if best else None


def _on_corner(ends_uv: tuple[np.ndarray, ...], u_end: float, top: float, bottom: float) -> np.ndarray:
    """Segments with an end where a box line ends (at u_end, on the top or bottom line)."""
    a_u, a_v, b_u, b_v = ends_uv
    hit = np.zeros(len(a_u), dtype=bool)
    for pu, pv in ((a_u, a_v), (b_u, b_v)):
        hit |= (np.abs(pu - u_end) < 0.6) & ((np.abs(pv - top) < 0.6) | (np.abs(pv - bottom) < 0.6))
    return hit


def _box_lines(vs: np.ndarray, los: np.ndarray, his: np.ndarray, v0: float, v1: float):
    """Candidate connector boxes, best first: two long lines 5-16 pt apart with the text inside,
    or just above or below them. Closest to the text first, then the tightest."""
    cands = []
    order = np.argsort(vs)
    for i in order:
        for j in order:
            gap = vs[j] - vs[i]
            if not 5.0 <= gap <= 16.0:
                continue
            ov = min(his[i], his[j]) - max(los[i], los[j])
            if ov < 0.85 * max(his[i] - los[i], his[j] - los[j]):
                continue
            top, bottom = float(vs[i]), float(vs[j])
            if top - 0.5 <= v0 and v1 <= bottom + 0.5:
                dist = 0.0                                  # text inside the box
            elif v1 <= top + 0.5 and top - v1 <= 4:
                dist = top - v1                             # number written above the box
            elif v0 >= bottom - 0.5 and v0 - bottom <= 4:
                dist = v0 - bottom + 2.0                    # ... or below it (less usual: between two
                                                            # stacked boxes the number belongs to the lower)
            else:
                continue
            # stacked connectors: a line of the box above or below also encloses the text
            cands.append((dist, gap, top, bottom))
    seen, out = set(), []
    for _d, _g, top, bottom in sorted(cands):
        if (round(top, 1), round(bottom, 1)) not in seen:
            seen.add((round(top, 1), round(bottom, 1)))
            out.append((top, bottom))
    return out


def _from_uv(o: str, u: float, v: float) -> tuple[float, float]:
    if o == "h":
        return u, v
    if o == "ccw":            # u = -y, v = x
        return v, -u
    return -v, u              # cw: u = y, v = -x


# ---------------------------------------------------------------- pairing

@dataclass
class SheetConnectors:
    sheet_id: str
    drawing_no: str
    connectors: list[Connector] = field(default_factory=list)


def pair_connectors(sheets: list[SheetConnectors], resolve, plant_of=None) -> dict[str, Any]:
    """Pair each connector with its counterpart on the other sheet.

    `resolve(drawing_no) -> drawing_no | None` maps a referenced number to an uploaded
    sheet (directly, or through the register's alternate numbering); None means missing.
    `plant_of(drawing_no)` keeps the line-number pass inside one plant (twin plants reuse numbers).
    """
    by_dno = {s.drawing_no: s for s in sheets}
    pairs: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []
    broken: list[dict[str, Any]] = []
    done: set[tuple[str, int]] = set()

    def ref(s: SheetConnectors, i: int) -> dict[str, Any]:
        c = s.connectors[i]
        return {"sheet_id": s.sheet_id, "drawing_no": s.drawing_no, "index": i, **c.to_json()}

    for a in sheets:
        for i, c in enumerate(a.connectors):
            if (a.sheet_id, i) in done:
                continue
            target = resolve(c.target)
            if target is None:
                broken.append({**ref(a, i), "reason": "target drawing not uploaded"})
                done.add((a.sheet_id, i))
                continue
            b = by_dno.get(target)
            if b is None:
                broken.append({**ref(a, i), "reason": "target sheet has no connectors read"})
                done.add((a.sheet_id, i))
                continue
            # all connectors between the two sheets, both ways, paired best-first
            mine = [k for k, x in enumerate(a.connectors) if resolve(x.target) == b.drawing_no
                    and (a.sheet_id, k) not in done]
            theirs = [k for k, x in enumerate(b.connectors) if resolve(x.target) == a.drawing_no
                      and (b.sheet_id, k) not in done]
            scored = []
            for k in mine:
                for j in theirs:
                    sc, why = _pair_score(a.connectors[k], b.connectors[j])
                    scored.append((sc, k, j, why))
            scored.sort(key=lambda s: -s[0])
            used_a: set[int] = set()
            used_b: set[int] = set()
            for sc, k, j, why in scored:
                if k in used_a or j in used_b or sc < 1:
                    continue
                used_a.add(k)
                used_b.add(j)
                pairs.append({"a": ref(a, k), "b": ref(b, j), "score": sc, "evidence": why})
            # what is left on both sides: one each pairs by elimination
            left_a = [k for k in mine if k not in used_a]
            left_b = [j for j in theirs if j not in used_b]
            if len(left_a) == 1 and len(left_b) == 1:
                k, j = left_a[0], left_b[0]
                sc, why = _pair_score(a.connectors[k], b.connectors[j])
                if sc >= 0:
                    pairs.append({"a": ref(a, k), "b": ref(b, j), "score": max(sc, 0.5),
                                  "evidence": why + ["only connector left between the two sheets"]})
                    used_a.add(k)
                    used_b.add(j)
            # one connector standing for several: a utility sheet draws one box per user, the user's
            # sheet one box on the header that branches (600-08 sends LS to 400-01 through 6 boxes,
            # 400-01 shows 1). Link each of the several to the single one when nothing contradicts.
            left_a = [k for k in mine if k not in used_a]
            left_b = [j for j in theirs if j not in used_b]
            for one_side, many_side, one, many in ((a, b, left_a, left_b), (b, a, left_b, left_a)):
                if len(one) != 1 or len(many) < 2:
                    continue
                x = one_side.connectors[one[0]]
                ys = [many_side.connectors[j] for j in many]
                dirs = {y.direction for y in ys}
                fluids = {y.fluid for y in ys if y.fluid} | ({x.fluid} if x.fluid else set())
                lines = {y.line_no for y in ys if y.line_no}
                if len(dirs) != 1 or "unknown" in dirs or x.direction == next(iter(dirs)) or len(fluids) > 1 \
                        or (x.line_no and lines and x.line_no not in lines):
                    continue
                for j in many:
                    pa, pb = (ref(one_side, one[0]), ref(many_side, j))
                    pairs.append({"a": pa, "b": pb, "score": 0.5, "shared": True,
                                  "evidence": [(f"one connector on {short_no(one_side.drawing_no)} stands for "
                                                f"{len(many)} on {short_no(many_side.drawing_no)}")]})
                (used_a if one_side is a else used_b).update(one)
                (used_b if many_side is b else used_a).update(many)
            for k in mine:
                done.add((a.sheet_id, k))
                if k not in used_a:
                    unmatched.append({**ref(a, k), "reason": "no matching connector on the other sheet"})
            for j in theirs:
                done.add((b.sheet_id, j))
                if j not in used_b:
                    unmatched.append({**ref(b, j), "reason": "no matching connector on the other sheet"})
    return _pair_by_line(pairs, unmatched, broken, resolve, plant_of or (lambda _d: None))


def _pair_by_line(pairs: list[dict[str, Any]], unmatched: list[dict[str, Any]], broken: list[dict[str, Any]],
                  resolve, plant_of) -> dict[str, Any]:
    """Second pass: the drawings disagree on where a line goes.

    A connector left over on A and one on B carry the same line number, flow in opposite
    directions, and one of them names the other's sheet, while the other names a third drawing
    (100-02 sends RWR line 102012 to "700-02"; 600-07-002 receives it from 100-02). They are the
    two ends of one line: pair them and mark the pair, so QA can report the wrong label.
    """
    loose = [*unmatched, *broken]
    by_line: dict[str, list[int]] = defaultdict(list)
    for k, c in enumerate(loose):
        # only numbers labelled on the connector's own pipe: a weaker one would invent a wrong label
        if c.get("line_no") and not (c.get("evidence") or {}).get("line_number_from"):
            by_line[c["line_no"]].append(k)
    used: set[int] = set()
    found: list[tuple[float, int, int]] = []
    for ks in by_line.values():
        for i in ks:
            for j in ks:
                x, y = loose[i], loose[j]
                if i >= j or x["sheet_id"] == y["sheet_id"] or plant_of(x["drawing_no"]) != plant_of(y["drawing_no"]):
                    continue
                if {x["direction"], y["direction"]} not in ({"in", "out"}, {"in", "unknown"}, {"out", "unknown"}):
                    continue
                x_names_y = resolve(x["target"]) == y["drawing_no"]
                y_names_x = resolve(y["target"]) == x["drawing_no"]
                if not (x_names_y or y_names_x):
                    continue
                score = 3.0 + (1.0 if {x["direction"], y["direction"]} == {"in", "out"} else 0.0) \
                    + (0.5 if x.get("fluid") and x.get("fluid") == y.get("fluid") else 0.0)
                found.append((score, i, j))
    # a connector whose line has more than one candidate stays unpaired: no guessing between them
    count = Counter(k for _s, i, j in found for k in (i, j))
    for score, i, j in sorted(found, reverse=True):
        if i in used or j in used or count[i] > 1 or count[j] > 1:
            continue
        x, y = loose[i], loose[j]
        wrong = y if resolve(x["target"]) == y["drawing_no"] else x     # the one naming a third drawing
        right = x if wrong is y else y
        used |= {i, j}
        pairs.append({"a": x, "b": y, "score": score, "label_mismatch": {
            "drawing_no": wrong["drawing_no"], "sheet_id": wrong["sheet_id"], "rect": wrong["rect"],
            "names": wrong["target"], "line_continues_on": right["drawing_no"]},
            "evidence": [f"same line {x['line_no']}", (f"{short_no(wrong['drawing_no'])} names "
                         f"{short_no(wrong['target'])}, but the line continues on {short_no(right['drawing_no'])}")]})
    n = len(unmatched)
    return {"pairs": pairs,
            "unmatched": [c for k, c in enumerate(unmatched) if k not in used],
            "broken": [c for k, c in enumerate(broken) if k + n not in used]}


def match_rate(pairing: dict[str, Any]) -> dict[str, Any]:
    """Connectors to uploaded drawings that found their other end (each connector counted once)."""
    paired = {(p[s]["sheet_id"], p[s]["index"]) for p in pairing["pairs"] for s in ("a", "b")}
    pairable = len(paired) + len(pairing["unmatched"])
    return {"matched": len(paired), "pairable": pairable,
            "rate": round(len(paired) / pairable, 3) if pairable else None,
            "label_mismatches": sum(1 for p in pairing["pairs"] if p.get("label_mismatch")),
            "shared": sum(1 for p in pairing["pairs"] if p.get("shared"))}


def short_no(dno: str) -> str:
    return re.sub(r"^[A-Z]+-PR-PID-", "", dno or "")


def _pair_score(c: Connector, d: Connector) -> tuple[float, list[str]]:
    sc, why = 0.0, []
    # a number taken from a label beside the pipe, or carried through the pipe network, is less sure
    # (the neighbouring parallel line's label), so it may support a pair but never rules one out
    weak = bool(c.evidence.get("line_number_from") or d.evidence.get("line_number_from"))
    if c.line_no and d.line_no:
        if c.line_no == d.line_no:
            sc += 2 if weak else 3
            why.append(f"same line {c.line_no}" + (" (from a label beside the pipe)" if weak else ""))
        elif not weak:
            sc -= 3
            why.append("different line numbers")
    if c.fluid and d.fluid:
        if c.fluid == d.fluid:
            sc += 1.5
            why.append(f"same fluid {c.fluid}")
        else:
            sc -= 1
    if {c.direction, d.direction} == {"in", "out"}:
        sc += 1
        why.append("flows out of one, into the other")
    elif c.direction == d.direction and c.direction != "unknown":
        sc -= 1
    if c.label and d.label and c.label == d.label:
        sc += 0.5
        why.append(f"same label {c.label}")
    return sc, why


# ---------------------------------------------------------------- lines across sheets

def origin_sheet(line_no: str) -> str | None:
    """Kaneka line numbers start with the originating drawing: 702004 -> series 700, sheet 02."""
    if not line_no or not re.fullmatch(r"\d{6}", line_no):
        return None
    return f"{line_no[0]}00-{line_no[1:3]}"


def merge_lines(sheets: list[tuple[str, str, list[dict[str, Any]]]],
                plant_of: dict[str, str] | None = None,
                primary_of: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """One record per line number and plant: where it appears and whether the labels agree.

    Plants built to the same design reuse line numbers (Kaneka MSM2 drawings, the register's
    alternate numbering, carry MSM1's numbers), so a line is keyed by plant and number.
    `plant_of` maps a drawing number to its plant; `primary_of` maps it to the primary-numbered
    drawing it stands for, so the originating sheet can be checked within each plant.
    """
    plant_of = plant_of or {}
    primary_of = primary_of or {}
    acc: dict[tuple[str, str], dict[str, Any]] = {}
    for sheet_id, dno, labels in sheets:
        plant = plant_of.get(dno, "primary")
        for ln in labels:
            no = ln.get("line_no")
            if not no:
                continue
            e = acc.setdefault((plant, no), {"line_no": no, "plant": plant, "origin": origin_sheet(no),
                                             "sheets": {}, "variants": Counter()})
            e["sheets"].setdefault(dno, sheet_id)
            e["variants"][(ln.get("fluid"), ln.get("size"), ln.get("material"), ln.get("temp_class"),
                           ln.get("insulation"))] += 1
    out = []
    for (_plant, no), e in sorted(acc.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        variants = e["variants"].most_common()
        main = variants[0][0]
        fields = ("fluid", "size", "material", "temp_class", "insulation")
        conflicts = sorted({f for v, _ in variants[1:] for f, a, b in zip(fields, v, main) if a != b})
        origin = e["origin"]
        out.append({
            "line_no": no, "plant": e["plant"], "origin": origin,
            "origin_present": any(primary_of.get(d, d)[11:17] == origin for d in e["sheets"]) if origin else None,
            "sheets": sorted(e["sheets"]), "sheet_ids": [e["sheets"][d] for d in sorted(e["sheets"])],
            **dict(zip(fields, main)),
            "labels": sum(c for _, c in variants), "conflicts": conflicts,
        })
    return out


# ---------------------------------------------------------------- control loops

DEVICE_TAGS = {"RO", "RD", "RV", "SV", "PCV"}
MODULATING = {"F", "T", "P", "L"}       # variables whose control loops are checked for completeness


def role(letters: str) -> str:
    rest = letters[1:]
    if letters in DEVICE_TAGS:
        return "device"
    if rest.endswith(("V", "CV")) or rest == "Y":
        return "final"
    if "C" in rest:
        return "controller"
    if "T" in rest or "E" in rest:
        return "sensor"
    if "S" in rest:
        return "switch"
    if "A" in rest:
        return "alarm"
    return "indicator"


def assemble_loops(instruments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Instruments sharing a measured variable and loop number form a loop (PT / PIC / PV-1711)."""
    loops: dict[str, dict[str, Any]] = {}
    for i in instruments:
        letters, loop = i.get("letters") or "", i.get("loop") or ""
        if not letters or not loop or loop.startswith("X") or letters in DEVICE_TAGS:
            continue
        base = re.sub(r"-\d{1,2}$", "", loop)              # PG-1711-1 and PG-1711-2 are devices of loop 1711
        key = f"{letters[0]}-{base}"
        e = loops.setdefault(key, {"loop": key, "variable": letters[0], "number": base, "members": [], "sheets": set()})
        e["members"].append({"tag": i["tag"], "role": role(letters), "sheet": i.get("drawing_no"),
                             "sheet_id": i.get("sheet_id"), "location": i.get("location")})
        e["sheets"].add(i.get("drawing_no"))
    out = []
    for key, e in sorted(loops.items()):
        roles = Counter(m["role"] for m in e["members"])
        tags = [m["tag"].split("-")[0] for m in e["members"]]
        if e["variable"] not in MODULATING or all(t.endswith("YC") for t in tags if "C" in t[1:]) and not roles["final"]:
            # on/off valves (UV, XV, HV, BV) and DCS calculation blocks (UYC) have no field controller
            # by design; only flow, temperature, pressure and level loops are checked for completeness
            status = "complete" if roles["controller"] and roles["final"] else "not checked"
        elif roles["controller"] and not roles["final"]:
            status = "controller without final element"
        elif roles["final"] and not (roles["controller"] or roles["switch"]):
            status = "final element without controller"
        elif roles["controller"] and roles["final"]:
            status = "complete" if roles["sensor"] else "no measuring element"
        else:
            status = "monitoring"
        out.append({**e, "sheets": sorted(s for s in e["sheets"] if s), "roles": dict(roles), "status": status})
    return out


# ---------------------------------------------------------------- QA

def qa_findings(lines: list[dict[str, Any]], loops: list[dict[str, Any]], pairing: dict[str, Any],
                undefined: dict[str, list[dict[str, Any]]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(rule: str, severity: str, text: str, where: list[dict[str, Any]] | None = None) -> None:
        out.append({"rule": rule, "severity": severity, "text": text, "where": where or []})

    for field_, items in (undefined or {}).items():
        for it in items:
            add("unknown_code", "warning", f"{field_.replace('_', ' ')} code '{it['code']}' is used "
                f"{it['count']} times but not defined in the legend", [{"drawing_no": s} for s in it.get("sheets", [])])
    for p in pairing["pairs"]:
        m = p.get("label_mismatch")
        if m:
            line = p["a"].get("line_no") or p["b"].get("line_no")
            add("connector_label_mismatch", "warning",
                f"On {short_no(m['drawing_no'])} the connector for line {line} names {short_no(m['names'])}, "
                f"but the line continues on {short_no(m['line_continues_on'])}",
                [{"drawing_no": m["drawing_no"], "sheet_id": m["sheet_id"], "rect": m["rect"]}])
    for c in pairing["unmatched"]:
        add("unmatched_connector", "warning", f"Connector to {c['target']} on {c['drawing_no']} has no partner there",
            [{"drawing_no": c["drawing_no"], "sheet_id": c["sheet_id"], "rect": c["rect"]}])
    for c in pairing["broken"]:
        note = f" (the uploaded {c['counterpart']} has the same title in the register)" if c.get("counterpart") else ""
        add("broken_link", "info", f"{c['drawing_no']} continues on {c['target']}, which is not uploaded{note}",
            [{"drawing_no": c["drawing_no"], "sheet_id": c["sheet_id"], "rect": c["rect"]}])
    for lp in loops:
        if lp["status"] in ("controller without final element", "final element without controller"):
            add("loop_incomplete", "warning", f"Loop {lp['loop']}: {lp['status']} "
                f"({', '.join(m['tag'] for m in lp['members'])})",
                [{"drawing_no": d, "sheet_id": i}
                 for d, i in sorted({(m["sheet"], m.get("sheet_id")) for m in lp["members"] if m.get("sheet")})])
    for ln in lines:
        # a line keeps its number through reducers and spec breaks, so size or material changes
        # are normal; a different fluid under one number is not
        where = [{"drawing_no": s, "sheet_id": i} for s, i in zip(ln["sheets"], ln.get("sheet_ids") or [None] * len(ln["sheets"]))]
        on = ", ".join(ln["sheets"])
        if "fluid" in ln["conflicts"]:
            add("line_fluid_conflict", "warning", f"Line {ln['line_no']} has different fluid codes on {on}", where)
        elif ln["conflicts"]:
            add("line_varies", "info", f"Line {ln['line_no']}: {', '.join(ln['conflicts'])} change along the line "
                f"({on}); check it is a reducer or spec break", where)
    return out


# ---------------------------------------------------------------- tracing

def trace_line(line_no: str, lines: list[dict[str, Any]], pairs: list[dict[str, Any]],
               plant: str | None = None) -> dict[str, Any]:
    """Sheets a line appears on, and the connector hops between them, upstream first when known."""
    recs = sorted((ln for ln in lines if ln["line_no"] == line_no and (plant is None or ln.get("plant") == plant)),
                  key=lambda ln: ln.get("plant") != "primary")        # the primary plant unless asked
    if not recs:
        return {"line_no": line_no, "found": False}
    rec = recs[0]
    on = set(rec["sheets"])
    hops = []
    for p in pairs:
        a, b = p["a"], p["b"]
        if line_no in (a.get("line_no"), b.get("line_no")) and (a["drawing_no"] in on or b["drawing_no"] in on):
            if a["direction"] == "out" or b["direction"] == "in":
                frm, to = a, b
            elif a["direction"] == "in" or b["direction"] == "out":
                frm, to = b, a
            else:
                frm, to = a, b
            hops.append({"from": frm["drawing_no"], "to": to["drawing_no"],
                         "known_direction": "unknown" not in (a["direction"], b["direction"]) or
                         a["direction"] != b["direction"]})
    # a line often crosses between the same two sheets in several branches: one hop, counted
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for h in hops:
        m = merged.setdefault((h["from"], h["to"]), {**h, "connectors": 0})
        m["connectors"] += 1
        m["known_direction"] = m["known_direction"] and h["known_direction"]
    hops = list(merged.values())
    order = _order_sheets(rec["sheets"], hops)
    return {"line_no": line_no, "found": True, "plant": rec.get("plant"), "record": rec, "hops": hops,
            "sheets_in_flow_order": order, "other_plants": [r.get("plant") for r in recs[1:]]}


def _order_sheets(sheets: list[str], hops: list[dict[str, Any]]) -> list[str]:
    nxt = defaultdict(list)
    indeg = Counter()
    for h in hops:
        nxt[h["from"]].append(h["to"])
        indeg[h["to"]] += 1
    starts = [s for s in sheets if indeg[s] == 0] or list(sheets)
    order, seen = [], set()
    stack = list(reversed(starts))
    while stack:
        s = stack.pop()
        if s in seen:
            continue
        seen.add(s)
        order.append(s)
        stack.extend(reversed(nxt[s]))
    return order + [s for s in sheets if s not in seen]


def neighbours(drawing_no: str, pairs: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Sheets that feed this one (upstream) and sheets it feeds (downstream), by connector direction."""
    up, down, both = [], [], []
    for p in pairs:
        for me, other in ((p["a"], p["b"]), (p["b"], p["a"])):
            if me["drawing_no"] != drawing_no:
                continue
            item = {"drawing_no": other["drawing_no"], "sheet_id": other["sheet_id"], "line_no": me.get("line_no")
                    or other.get("line_no"), "fluid": me.get("fluid") or other.get("fluid")}
            if me["direction"] == "in" or other["direction"] == "out":
                up.append(item)
            elif me["direction"] == "out" or other["direction"] == "in":
                down.append(item)
            else:
                both.append(item)
    return {"upstream": up, "downstream": down, "undirected": both}

