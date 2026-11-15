"""Sheet extraction: instruments, valves and fittings, tags, and how they connect.

Inputs are what earlier steps produce for a sheet: decoded text runs (step 3),
the page's paths, and the legend templates (step 4). Output is one JSON per sheet
where every item has a bounding box, a confidence and the evidence it came from.

Instruments are found from their tag (function letters over a loop number, e.g.
PCV / 1711) and then checked to be enclosed by a frame, whose shape gives the
instrument's location: circle (local), circle with a bar (panel), circle in a
square (DCS), hexagon (I/O). Valves and fittings are legend symbols matched on
the drawing; a valve's tag (1"-VB-D) is the nearest unclaimed valve tag beside it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from drawingiq.pipeline.glyphs import path_segments, rect_uv
from drawingiq.pipeline.line_number import normalise_size
from drawingiq.pipeline.symbols import Match, Template, find_symbols

PRODUCER = "extract@0.1"

# ISA-5.1 first letters (measured or initiating variable) and succeeding letters.
ISA_FIRST = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
ISA_LETTERS = re.compile(r"^[A-Z]{1,5}$")
LOOP_NO = re.compile(r"^(\d{3,5}[A-Z]?(-[0-9A-Z]{1,2}){0,2}|X{3,5})$")      # XXXX: loop not yet allocated
VALVE_TAG = re.compile(r'^(?:(?P<size>[\d./]+"?(?:x[\d./]+"?)?)-)?(?P<type>V[A-Z])-(?P<spec>[A-Z0-9]{1,2})'
                       r'(?:-(?P<extra>CS[O0C]|L[O0C]|[A-Z]-\d{4}[A-Z]?))?$')   # extra: car seal, lock, or an equipment tag
EQUIPMENT_TAG = re.compile(r"^(?P<prefix>[A-Z]{1,3})-(?P<no>\d{4})(?P<suffix>[A-Z]?)$")
DRAWING_REF = re.compile(r"KMS-PR-PID-(\d{3})-(\d{2})(?:-(\d{1,3}))?")

FRAME_MIN, FRAME_MAX = 3.5, 9.5     # pt; radius at which a bubble's frame is found
RAYS = 24
VALVE_TAG_REACH = 14.0              # pt from valve centre to its tag's centre


# ---------------------------------------------------------------- geometry helpers

def _centre(r: list[float] | tuple[float, ...]) -> tuple[float, float]:
    return ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)


@dataclass
class SegIndex:
    """Segments of the page's non-text paths in a coarse grid, for ray casting."""
    segs: np.ndarray            # (n, 4)
    curved: np.ndarray          # (n,) bool: segment comes from a curved path
    cell: float = 8.0
    grid: dict[tuple[int, int], list[int]] = field(default_factory=dict)

    @classmethod
    def build(cls, drawings: list[dict], skip: set[int], max_size: float = 40.0) -> SegIndex:
        segs, curved = [], []
        for d in drawings:
            if d["seqno"] in skip:
                continue
            r = d["rect"]
            if max(r.width, r.height) > max_size:
                continue
            c = any(i[0] == "c" for i in d["items"])
            for s in path_segments(d):
                segs.append(s)
                curved.append(c)
        idx = cls(np.array(segs, dtype=float).reshape(-1, 4), np.array(curved, dtype=bool))
        for i, (x0, y0, x1, y1) in enumerate(idx.segs):
            for gx in range(int(min(x0, x1) // idx.cell), int(max(x0, x1) // idx.cell) + 1):
                for gy in range(int(min(y0, y1) // idx.cell), int(max(y0, y1) // idx.cell) + 1):
                    idx.grid.setdefault((gx, gy), []).append(i)
        return idx

    def near(self, x: float, y: float, r: float) -> np.ndarray:
        ids: set[int] = set()
        for gx in range(int((x - r) // self.cell), int((x + r) // self.cell) + 1):
            for gy in range(int((y - r) // self.cell), int((y + r) // self.cell) + 1):
                ids.update(self.grid.get((gx, gy), ()))
        return np.fromiter(ids, dtype=int) if ids else np.zeros(0, dtype=int)


def _ray_hits(idx: SegIndex, x: float, y: float, reach: float, tmin: float = 0.2) -> tuple[np.ndarray, np.ndarray]:
    """Distance to the first stroke beyond `tmin` along RAYS directions (inf when none), and whether it is curved."""
    ids = idx.near(x, y, reach)
    dist = np.full(RAYS, np.inf)
    curved = np.zeros(RAYS, dtype=bool)
    if not len(ids):
        return dist, curved
    s = idx.segs[ids]
    ax, ay, bx, by = s[:, 0] - x, s[:, 1] - y, s[:, 2] - x, s[:, 3] - y
    ex, ey = bx - ax, by - ay
    for k in range(RAYS):
        th = 2 * math.pi * k / RAYS
        dx, dy = math.cos(th), math.sin(th)
        den = dx * ey - dy * ex
        ok = np.abs(den) > 1e-9
        t = np.where(ok, (ax * ey - ay * ex) / np.where(ok, den, 1), -1)        # along the ray
        u = np.where(ok, (ax * dy - ay * dx) / np.where(ok, den, 1), -1)        # along the segment
        hit = ok & (t > tmin) & (t <= reach) & (u >= -0.01) & (u <= 1.01)
        if hit.any():
            j = int(np.argmin(np.where(hit, t, np.inf)))
            dist[k] = t[j]
            curved[k] = bool(idx.curved[ids[j]])
    return dist, curved


@dataclass
class Frame:
    shape: str            # circle / circle_bar / dcs / hexagon / square / open
    radius: float
    enclosed: float       # share of rays that meet the frame
    rect: list[float]
    centre: tuple[float, float] = (0.0, 0.0)


TEXT_ZONE = 2.8           # pt; strokes this close to a bubble's centre are its tag text or bar


def frame_around(idx: SegIndex, x: float, y: float) -> Frame:
    dist, curved = _ray_hits(idx, x, y, FRAME_MAX + 4, tmin=TEXT_ZONE)
    ring = (dist >= FRAME_MIN) & (dist <= FRAME_MAX)
    enclosed = float(ring.mean())
    if enclosed < 0.7:
        return Frame("open", 0.0, enclosed, [x, y, x, y], (x, y))
    r = float(np.median(dist[ring]))
    # re-centre on the frame: opposite rays should be equally long
    half = RAYS // 2
    dxs = [(dist[k] - dist[k + half]) / 2 * math.cos(2 * math.pi * k / RAYS)
           for k in range(half) if ring[k] and ring[k + half]]
    dys = [(dist[k] - dist[k + half]) / 2 * math.sin(2 * math.pi * k / RAYS)
           for k in range(half) if ring[k] and ring[k + half]]
    if dxs:
        x, y = x + 2 * float(np.mean(dxs)), y + 2 * float(np.mean(dys))
    spread = float(np.std(dist[ring]) / max(r, 1e-6))
    curved_share = float(curved[ring].mean())
    if curved_share >= 0.5:
        if _square_outside(idx, x, y, r):
            shape = "dcs"
        elif _bar_through(idx, x, y, r):
            shape = "circle_bar"
        else:
            shape = "circle"
    elif spread < 0.07:
        shape = "hexagon"
    else:
        shape = "square"
    return Frame(shape, r, enclosed, [x - r, y - r, x + r, y + r], (x, y))


def _bar_through(idx: SegIndex, x: float, y: float, r: float) -> bool:
    """A straight stroke across the bubble near its centre line (panel-mounted instrument)."""
    ids = idx.near(x, y, r + 1)
    if not len(ids):
        return False
    s = idx.segs[ids]
    horiz = np.abs(s[:, 1] - s[:, 3]) < 0.1
    span = np.abs(s[:, 2] - s[:, 0])
    near_mid = np.abs((s[:, 1] + s[:, 3]) / 2 - y) < 0.35 * r
    return bool(np.any(horiz & near_mid & (span > 1.2 * r)))


def _square_outside(idx: SegIndex, x: float, y: float, r: float) -> bool:
    """Straight horizontal and vertical strokes at the circle's edge on three or four sides (DCS symbol)."""
    ids = idx.near(x, y, r * 1.5 + 2)
    if not len(ids):
        return False
    s = idx.segs[ids]
    horiz = np.abs(s[:, 1] - s[:, 3]) < 0.05
    vert = np.abs(s[:, 0] - s[:, 2]) < 0.05
    sides = 0
    for sign in (-1, 1):
        hs = s[horiz]
        sides += bool(np.any((np.abs(hs[:, 1] - (y + sign * r)) < 0.8) & (np.abs(hs[:, 2] - hs[:, 0]) > 0.8 * r)))
        vs = s[vert]
        sides += bool(np.any((np.abs(vs[:, 0] - (x + sign * r)) < 0.8) & (np.abs(vs[:, 3] - vs[:, 1]) > 0.8 * r)))
    return sides >= 3


# ---------------------------------------------------------------- instruments

@dataclass
class Instrument:
    letters: str
    loop: str | None
    frame: Frame
    rect: list[float]
    confidence: float
    source: str                  # glyphs / ocr
    runs: list[int]

    @property
    def tag(self) -> str:
        return f"{self.letters}-{self.loop}" if self.loop else self.letters

    def to_json(self) -> dict[str, Any]:
        loc = {"circle": "local", "circle_bar": "panel", "dcs": "dcs", "hexagon": "io", "square": "square"}
        return {"tag": self.tag, "letters": self.letters, "loop": self.loop, "first_letter": self.letters[0],
                "location": loc.get(self.frame.shape, self.frame.shape), "frame": self.frame.shape,
                "rect": [round(v, 2) for v in self.rect], "confidence": round(self.confidence, 3),
                "source": self.source, "runs": self.runs}


BUBBLE_D = (8.8, 14.5)        # pt; circle diameters that may be instrument bubbles


def _clean(text: str) -> str:
    return text.replace(" ", "").replace("�", "?")


_LOOP_DIGITS = str.maketrans({"I": "1", "l": "1", "O": "0", "o": "0"})


def loop_number(text: str) -> str | None:
    """A loop number, allowing the stroke look-alikes of rotated text (I71I-I -> 1711-1)."""
    t = _clean(text)
    if LOOP_NO.match(t):
        return t
    if re.fullmatch(r"[X×]{3,5}", t):
        return "X" * len(t)
    head, tail = (t[:-1], t[-1]) if len(t) > 4 and t[-1].isalpha() and t[-2].isdigit() else (t, "")
    fixed = head.translate(_LOOP_DIGITS) + tail
    return fixed if LOOP_NO.match(fixed) else None


def letters_read(text: str) -> bool:
    """Function letters that were really read: not unknown, not just vertical strokes (I, II)."""
    t = _clean(text)
    return bool(ISA_LETTERS.match(t)) and set(t) != {"I"}


def _tag_from_runs(inside: list[tuple[int, dict[str, Any]]],
                   centre_v: float) -> tuple[str | None, str | None, float, list[int]]:
    """Function letters (upper half) and loop number (lower half) from the runs inside a frame."""
    if not inside:
        return None, None, 0.0, []
    o = inside[0][1]["orientation"]

    def mid_v(r: dict[str, Any]) -> float:
        u = rect_uv(o, tuple(r["rect"]))
        return (u[1] + u[3]) / 2

    upper = [(i, r) for i, r in inside if mid_v(r) <= centre_v + 0.3]
    lower = [(i, r) for i, r in inside if mid_v(r) > centre_v - 0.3]
    letters = next(((i, r) for i, r in upper if letters_read(r["text"]) and not LOOP_NO.match(_clean(r["text"]))), None)
    number = next(((i, r, n) for i, r in lower if (n := loop_number(r["text"]))), None)
    loop = number[2] if number else None
    if letters is None:
        return None, loop, 0.0, [number[0]] if number else []
    conf = min(letters[1].get("confidence", 1.0), number[1].get("confidence", 1.0) if number else 1.0)
    return _clean(letters[1]["text"]), loop, conf, [letters[0]] + ([number[0]] if number else [])


def find_instruments(runs: list[dict[str, Any]], idx: SegIndex, circles: list[tuple[float, float, float]],
                     ocr=None) -> list[Instrument]:
    """Bubbles: round frames found as circles or around tag text; the tag is the text inside.

    `circles`: (cx, cy, d) of full circles on the sheet. `ocr(rect) -> (text_lines, score)`
    reads a bubble whose letters the glyph dictionary could not.
    """
    centres: list[tuple[float, float]] = [(cx, cy) for cx, cy, d in circles if BUBBLE_D[0] <= d <= BUBBLE_D[1]]
    for r in runs:                                  # tag text anchors frames drawn without a full circle (DCS)
        if letters_read(r["text"]) or loop_number(r["text"]):
            centres.append(_centre(r["rect"]))
    frames: list[Frame] = []
    for x, y in centres:
        fr = frame_around(idx, x, y)
        if fr.shape == "open" or not (FRAME_MIN <= fr.radius <= FRAME_MAX):
            continue
        if fr.shape in ("circle", "circle_bar", "dcs") and fr.radius < 3.9:
            continue
        if any(math.dist(fr.centre, f.centre) < 0.6 * max(fr.radius, f.radius) for f in frames):
            continue
        frames.append(fr)

    out: list[Instrument] = []
    for fr in frames:
        if fr.shape == "square":
            continue                                    # tag boxes, not instruments
        cx, cy = fr.centre
        rr = fr.radius * 0.95
        inside = [(i, r) for i, r in enumerate(runs)
                  if abs(_centre(r["rect"])[0] - cx) <= rr and abs(_centre(r["rect"])[1] - cy) <= rr]
        o = inside[0][1]["orientation"] if inside else "h"
        cv = rect_uv(o, (cx, cy, cx, cy))[1]
        letters, loop, conf, used = _tag_from_runs(inside, cv)
        source = "glyphs"
        if letters is None and ocr is not None:
            read = ocr(fr.rect)
            if read:
                letters, loop_ocr, conf = read
                loop = loop or loop_ocr
                source = "ocr"
        if not letters:
            continue                                    # a pump casing, a motor: no tag inside
        out.append(Instrument(letters, loop, fr, fr.rect, conf * fr.enclosed, source, used))
    return fix_loop_suffix(out)


def fix_loop_suffix(items: list[Instrument]) -> list[Instrument]:
    """'17118' is loop 1711 with suffix B: the sheet's loops have four digits."""
    lengths = [len(re.match(r"\d+", i.loop).group(0)) for i in items if i.loop and re.match(r"\d+", i.loop)]
    # (placeholder loops XXXX are left alone)
    if not lengths:
        return items
    common = max(set(lengths), key=lengths.count)
    letter = {"8": "B", "0": "D", "5": "S", "6": "G", "1": "I"}
    for i in items:
        m = re.match(r"^(\d+)(.*)$", i.loop or "")
        if m and len(m.group(1)) == common + 1 and m.group(1)[-1] in letter:
            i.loop = m.group(1)[:common] + letter[m.group(1)[-1]] + m.group(2)
    return items


# ---------------------------------------------------------------- valves and fittings

VALVE_WORDS = ("valve", "damper", "disk", "trap", "arrester", "breather", "rupture")
INSTRUMENT_WORDS = ("meter", "gauge", "switch", "instrument", "controlled", "input", "output", "inter lock",
                    "thermistor")


def symbol_kind(name: str) -> str:
    n = name.lower()
    if any(w in n for w in INSTRUMENT_WORDS) and "valve" not in n:
        return "instrument_symbol"
    if any(w in n for w in VALVE_WORDS):
        return "valve"
    return "fitting"


@dataclass
class ValveTag:
    size: str | None
    type: str
    spec: str
    extra: str | None
    run: int
    rect: list[float]
    text: str                       # as read from the drawing, look-alikes included

    @property
    def canonical(self) -> str:
        return tag_text(self.size, self.type, self.spec, self.extra)


def tag_text(size: str | None, type_: str, spec: str, extra: str | None) -> str:
    """A valve tag written from its parts, after the look-alike repairs: 2"-VB-D, 1"-VB-D-CSO, VC-D-T-1711.

    The stroke reader sometimes reads the spec letter D as a zero and the O of CSO as a zero
    (VB-0, CS0); the parts are repaired in valve_tags(), and the text shown is built from them."""
    return f"{size + '-' if size else ''}{type_}-{spec}{'-' + extra if extra else ''}"


def fix_valve_tags(items: dict[str, Any]) -> int:
    """Rewrite each linked valve tag's text from its repaired parts (saved extractions); returns how many changed."""
    n = 0
    for v in items.get("valves") or []:
        tag = v.get("tag")
        if not tag or not tag.get("type") or not tag.get("spec"):
            continue
        spec = re.sub(r"(?<=[A-Z])0|^0", "D", tag["spec"])
        extra = re.sub(r"(?<=CS)0|(?<=L)0", "O", tag["extra"]) if tag.get("extra") else None
        text = tag_text(tag.get("size"), tag["type"], spec, extra)
        if tag.get("text") != text:
            tag.setdefault("raw", tag.get("text"))
            tag.update(text=text, spec=spec, extra=extra)
            n += 1
    return n


def valve_tags(runs: list[dict[str, Any]]) -> list[ValveTag]:
    out = []
    for i, r in enumerate(runs):
        t = r["text"].replace(" ", "").replace("''", '"')
        m = VALVE_TAG.match(t)
        if not m:
            continue
        spec = re.sub(r"(?<=[A-Z])0|^0", "D", m.group("spec"))     # VB-0 is VB-D read with a zero
        extra = m.group("extra")
        if extra:
            extra = re.sub(r"(?<=CS)0|(?<=L)0", "O", extra)
        size = normalise_size(m.group("size")) if m.group("size") else None
        out.append(ValveTag(size, m.group("type"), spec, extra, i, list(r["rect"]), t))
    return out


def link_valve_tags(valves: list[dict[str, Any]], tags: list[ValveTag]) -> None:
    """Greedy nearest pairing of valves and their size-spec tags."""
    pairs = []
    for vi, v in enumerate(valves):
        vc = _centre(v["rect"])
        for ti, t in enumerate(tags):
            d = math.dist(vc, _centre(t.rect))
            if d <= VALVE_TAG_REACH:
                pairs.append((d, vi, ti))
    taken_v, taken_t = set(), set()
    for d, vi, ti in sorted(pairs):
        if vi in taken_v or ti in taken_t:
            continue
        taken_v.add(vi)
        taken_t.add(ti)
        t = tags[ti]
        valves[vi]["tag"] = {"text": t.canonical, "raw": t.text, "size": t.size, "type": t.type, "spec": t.spec,
                             "extra": t.extra,
                             "rect": [round(v, 2) for v in t.rect], "distance": round(d, 2)}


def _dedupe_rects(items: list[dict[str, Any]], tol: float = 3.0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for it in sorted(items, key=lambda v: v["score"]):
        if not any(math.dist(_centre(it["rect"]), _centre(o["rect"])) < tol for o in out):
            out.append(it)
    return out


TAG_BLOCK = (2.5, 11.0)          # pt; size of a drawn valve body


def tag_anchored_valves(drawings: list[dict], text_seqnos: set[int], matches: list[Match], tags: list[ValveTag],
                        valves: list[dict[str, Any]], inst_rects: list[list[float]],
                        valve_names: dict[str, str] | None) -> list[dict[str, Any]]:
    """A valve tag with no matched valve beside it, next to an unexplained valve-sized drawing.

    This is how valves drawn differently from the legend are found (Kaneka draws check
    valves as a Z, not the legend's hatched arrow). They are marked for review.
    """
    from drawingiq.pipeline.symbols import blocks_of, parts_of, trimmed

    linked = {tuple(v["tag"]["rect"]) for v in valves if v.get("tag")}
    open_tags = [t for t in tags if tuple(round(x, 2) for x in t.rect) not in linked]
    if not open_tags:
        return []
    claimed = {q for m in matches for q in m.seqnos} | {q for m in matches for c in m.children for q in c.seqnos}
    parts = [p for p in parts_of(drawings, skip=text_seqnos) if p.seqno not in claimed]
    def body_like(b) -> bool:
        """Not a lone pipe piece or a junction dot: a slanted stroke (a check valve's Z) or several strokes."""
        straight = [p for p in b.parts if not p.curved]
        if not straight:
            return False
        segs = np.concatenate([p.segs for p in straight])
        slanted = np.any((np.abs(segs[:, 2] - segs[:, 0]) > 0.3) & (np.abs(segs[:, 3] - segs[:, 1]) > 0.3))
        return bool(slanted) or len(straight) >= 3

    blocks = []
    for b in blocks_of(parts):
        for t in (b, trimmed(b)):
            if t is None or not (TAG_BLOCK[0] <= t.size <= TAG_BLOCK[1]) or not body_like(t):
                continue
            if any(r[0] <= t.centre[0] <= r[2] and r[1] <= t.centre[1] <= r[3] for r in inst_rects):
                continue
            blocks.append(t)
            break
    out = []
    used: set[int] = set()
    for tag in open_tags:
        tc = _centre(tag.rect)
        near = [(math.dist(tc, b.centre), i) for i, b in enumerate(blocks)
                if i not in used and math.dist(tc, b.centre) <= VALVE_TAG_REACH]
        if not near:
            continue
        d, i = min(near)
        used.add(i)
        b = blocks[i]
        code = f"{tag.type}-{tag.spec}"
        name = (valve_names or {}).get(code) or (valve_names or {}).get(tag.type) or f"{tag.type} valve"
        out.append({"key": None, "name": name, "score": None, "rotation": None, "mirrored": None,
                    "rect": [round(v, 2) for v in b.rect], "seqnos": [q.seqno for q in b.parts],
                    "confidence": 0.5, "kind": "valve", "source": "tag", "review": "symbol not in legend",
                    "tag": {"text": tag.text, "size": tag.size, "type": tag.type, "spec": tag.spec,
                            "extra": tag.extra, "rect": [round(v, 2) for v in tag.rect], "distance": round(d, 2)}})
    return out


# ---------------------------------------------------------------- pipes, line numbers, valve connections

LABEL_REACH = 6.0          # pt from a line-number label to the pipe it names
END_REACH = 1.2            # pt from a valve's edge to a pipe end


def _seg_dist(px: float, py: float, x0: float, y0: float, x1: float, y1: float) -> float:
    dx, dy = x1 - x0, y1 - y0
    ll = dx * dx + dy * dy
    t = 0.0 if ll == 0 else max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / ll))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def label_pipes(lines: list[list[float]], labels: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Give each line-number label to the nearest parallel pipe it runs along."""
    out: dict[int, dict[str, Any]] = {}
    for lab in labels:
        r = lab["rect"]
        cx, cy = _centre(r)
        horizontal = (r[2] - r[0]) >= (r[3] - r[1])
        best = None
        for i, (x0, y0, x1, y1) in enumerate(lines):
            if horizontal != (abs(x1 - x0) >= abs(y1 - y0)):
                continue
            along = (min(x0, x1) - 2 <= cx <= max(x0, x1) + 2) if horizontal else (min(y0, y1) - 2 <= cy <= max(y0, y1) + 2)
            if not along:
                continue
            d = _seg_dist(cx, cy, x0, y0, x1, y1)
            if d <= LABEL_REACH and (best is None or d < best[0]):
                best = (d, i)
        if best and (best[1] not in out or best[0] < out[best[1]]["distance"]):
            out[best[1]] = {"line_number": lab["canonical"], "distance": round(best[0], 2)}
    return out


def connect_valves(valves: list[dict[str, Any]], lines: list[list[float]]) -> None:
    """The pipe pieces each valve sits between: lines that end at the valve's edge and lead away from it."""
    for v in valves:
        x0, y0, x1, y1 = v["rect"]

        box = (x0 - END_REACH, y0 - END_REACH, x1 + END_REACH, y1 + END_REACH)

        def inside(px: float, py: float, r: tuple = box) -> bool:
            return r[0] <= px <= r[2] and r[1] <= py <= r[3]

        v["pipes"] = [i for i, (a, b, c, d) in enumerate(lines) if inside(a, b) != inside(c, d)]


def pipe_runs(lines: list[list[float]], valves: list[dict[str, Any]], tol: float = 0.6) -> list[int]:
    """Group pipe pieces into runs: straight continuations, and the two sides of an in-line valve.

    Returns a run id per line. Tees and bends start a new run; network.assign_lines joins runs.
    """
    parent = list(range(len(lines)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def horizontal(ln: list[float]) -> bool:
        return abs(ln[3] - ln[1]) < 0.1

    ends: dict[tuple[int, int], list[int]] = {}
    for i, (a, b, c, d) in enumerate(lines):
        for px, py in ((a, b), (c, d)):
            ends.setdefault((round(px / tol), round(py / tol)), []).append(i)
    for members in ends.values():
        for i in members:
            for j in members:
                if i < j and horizontal(lines[i]) == horizontal(lines[j]):
                    parent[find(i)] = find(j)
    for v in valves:
        ps = v.get("pipes", [])
        if len(ps) == 2 and horizontal(lines[ps[0]]) == horizontal(lines[ps[1]]):
            parent[find(ps[0])] = find(ps[1])
    return [find(i) for i in range(len(lines))]


# ---------------------------------------------------------------- OCR fallback

def make_bubble_ocr(page: Any, orientation: str = "h"):
    """Read a bubble's letters and loop number by OCR, for tags the glyph dictionary could not read.

    `page` is a PyMuPDF page; rects are in its unrotated frame. The crop is turned so
    the tag is upright (the sheet's reading orientation).
    """
    import pymupdf
    from PIL import Image, ImageFilter

    from drawingiq.pipeline.glyph_label import _engine

    page.set_rotation(0)

    def read(rect: list[float]) -> tuple[str, str | None, float] | None:
        clip = pymupdf.Rect(rect) & page.rect
        if clip.is_empty:
            return None
        zoom = 160 / max(clip.width, clip.height, 1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, colorspace=pymupdf.csGRAY)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples).filter(ImageFilter.MinFilter(5))
        rot = {"ccw": -90, "cw": 90}.get(orientation, 0)
        if rot:
            img = img.rotate(rot, expand=True, fillcolor=255)
        arr = np.asarray(img.convert("RGB"))
        try:
            result, _ = _engine()(np.ascontiguousarray(arr))
        except Exception:  # noqa: BLE001 — degenerate crops
            return None
        lines = sorted(result or [], key=lambda r: min(p[1] for p in r[0]))
        letters = loop = None
        score = 1.0
        for _box, text, sc in lines:
            t = re.sub(r"[^A-Z0-9-]", "", str(text).upper())
            if letters is None and ISA_LETTERS.match(t):
                letters, score = t, min(score, float(sc))
            elif loop is None and LOOP_NO.match(t):
                loop, score = t, min(score, float(sc))
        if not letters:
            return None
        return letters, loop, score * 0.9

    return read


# ---------------------------------------------------------------- sheet

def extract_sheet(text: dict[str, Any], drawings: list[dict], text_seqnos: set[int],
                  templates: list[Template], geometry: dict[str, Any] | None = None,
                  ocr=None, valve_names: dict[str, str] | None = None) -> dict[str, Any]:
    runs = text.get("runs", [])
    idx = SegIndex.build(drawings, text_seqnos)
    circles = [(c["c"][0], c["c"][1], c["d"]) for c in (geometry or {}).get("circles", [])]
    instruments = find_instruments(runs, idx, circles, ocr)
    inst_rects = [i.rect for i in instruments]

    matches: list[Match] = find_symbols(drawings, templates, text_seqnos)
    valves, fittings, other = [], [], []
    flat: list[Match] = []
    for m in matches:
        flat.append(m)
        flat.extend(c for c in m.children if symbol_kind(c.name) == "valve")   # a gauge's root valve
    for m in flat:
        kind = symbol_kind(m.name)
        item = {**m.to_json(), "kind": kind}
        item.pop("children", None)
        cx, cy = _centre(m.rect)
        if kind == "instrument_symbol" and any(r[0] - 1 <= cx <= r[2] + 1 and r[1] - 1 <= cy <= r[3] + 1
                                               for r in inst_rects):
            continue                        # the bubble itself, already an instrument
        (valves if kind == "valve" else fittings if kind == "fitting" else other).append(item)
    valves = _dedupe_rects(valves)
    # an off-sheet connector's arrowhead looks like a fitting: drop fittings on a connector
    ref_rects = [r["rect"] for r in runs if DRAWING_REF.search(r["text"].replace(" ", ""))]
    fittings = [f for f in fittings if not any(
        rr[0] - 15 <= _centre(f["rect"])[0] <= rr[2] + 15 and rr[1] - 8 <= _centre(f["rect"])[1] <= rr[3] + 8
        for rr in ref_rects)]
    tags = valve_tags(runs)
    link_valve_tags(valves, tags)
    valves += tag_anchored_valves(drawings, text_seqnos, matches, tags, valves, inst_rects, valve_names)

    # pipes: horizontal or vertical solid lines (symbol edges are short or slanted)
    pipes = [ln["p"] for ln in (geometry or {}).get("lines", []) if ln.get("kind") == "solid"
             and math.hypot(ln["p"][2] - ln["p"][0], ln["p"][3] - ln["p"][1]) >= 3
             and (abs(ln["p"][2] - ln["p"][0]) < 0.1 or abs(ln["p"][3] - ln["p"][1]) < 0.1)]
    connect_valves(valves, pipes)
    run_of = pipe_runs(pipes, valves)
    labelled = label_pipes(pipes, text.get("line_numbers", []))
    run_label: dict[int, str] = {}
    for i, lab in labelled.items():
        run_label.setdefault(run_of[i], lab["line_number"])
    for v in valves:
        v["pipes"] = [{"line": i, "run": run_of[i], "line_number": run_label.get(run_of[i])} for i in v["pipes"]]
        nums = {p["line_number"] for p in v["pipes"] if p["line_number"]}
        v["line_number"] = nums.pop() if len(nums) == 1 else None

    equipment = []
    references = []
    for i, r in enumerate(runs):
        t = r["text"].replace(" ", "")
        m = EQUIPMENT_TAG.match(t)
        if m:
            equipment.append({"tag": t, "prefix": m.group("prefix"), "rect": r["rect"], "run": i,
                              "confidence": r.get("confidence", 1.0)})
        for ref in DRAWING_REF.finditer(t):
            references.append({"drawing_no": f"KMS-PR-PID-{ref.group(1)}-{ref.group(2)}-{(ref.group(3) or '1').zfill(3)}",
                               "text": t, "rect": r["rect"], "run": i})

    from drawingiq.pipeline.network import assign_lines

    return assign_lines({
        "producer": PRODUCER,
        "instruments": [i.to_json() for i in instruments],
        "valves": valves,
        "fittings": fittings,
        "instrument_symbols": other,
        "valve_tags_unlinked": [{"text": t.canonical, "raw": t.text, "rect": t.rect} for t in tags
                                if not any(v.get("tag", {}).get("rect") == [round(x, 2) for x in t.rect] for v in valves)],
        "equipment": equipment,
        "references": references,
        "line_numbers": text.get("line_numbers", []),
        "pipes": [{"id": i, "p": p, "run": run_of[i], "line_number": run_label.get(run_of[i]),
                   "labelled_here": i in labelled} for i, p in enumerate(pipes)],
        "stats": {
            "instruments": len(instruments),
            "valves": len(valves),
            "valves_tagged": sum(1 for v in valves if v.get("tag")),
            "fittings": len(fittings),
            "equipment": len(equipment),
            "references": len(references),
            "line_numbers": len(text.get("line_numbers", [])),
            "pipes": len(pipes),
            "pipes_labelled": sum(1 for i in range(len(pipes)) if run_of[i] in run_label),
            "valves_connected": sum(1 for v in valves if len(v.get("pipes", [])) >= 2),
            "valves_on_line_number": sum(1 for v in valves if v.get("line_number")),
        },
    })
