"""Find the legend's symbols on a drawing.

CAD symbols are blocks: when plotted, a block's strokes come out as consecutive,
touching paths. So a drawing is cut into blocks (small paths that touch and are
close in drawing order, text strokes excluded), and each block is compared with
the core of every legend symbol: the symbol without the pipe stubs drawn either
side of it on the legend. Comparison is on sampled points, scaled to a common
size, in the four plot rotations, mirrored or not; the score is the symmetric
Hausdorff distance as a fraction of the symbol size.

Coordinates are in the unrotated page frame (as PyMuPDF reports paths); each
match records its rotation relative to the legend.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from drawingiq.pipeline.glyphs import path_segments

PRODUCER = "symbols@0.1"

PART_MAX = 14.0           # pt; a path larger than this is a pipe, frame or vessel, not a symbol part
STUB_MIN = 6.0            # pt; straight lines this long at a symbol's edge are pipe stubs on the legend
TOUCH = 0.35              # pt
SEQ_GAP = 12              # parts of one block are this close in drawing order
SAMPLES = 64
MATCH_MAX = 0.14          # Hausdorff / symbol size for a match
SCALE_RANGE = (0.7, 1.45)  # drawing size / legend size


@dataclass
class Part:
    seqno: int
    rect: tuple[float, float, float, float]
    segs: np.ndarray        # (n, 4)
    curved: bool

    @property
    def size(self) -> float:
        return max(self.rect[2] - self.rect[0], self.rect[3] - self.rect[1])


@dataclass
class Block:
    parts: list[Part]
    rect: tuple[float, float, float, float] = (0, 0, 0, 0)

    def __post_init__(self) -> None:
        a = np.array([p.rect for p in self.parts])
        self.rect = (float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 2].max()), float(a[:, 3].max()))

    @property
    def size(self) -> float:
        return max(self.rect[2] - self.rect[0], self.rect[3] - self.rect[1], 1e-6)

    @property
    def centre(self) -> tuple[float, float]:
        return ((self.rect[0] + self.rect[2]) / 2, (self.rect[1] + self.rect[3]) / 2)


@dataclass
class Template:
    """A legend symbol reduced to its core, ready to compare."""
    key: str                  # symbol class id
    name: str
    points: np.ndarray        # (n, 2) centred, in pt
    size: float
    parts: int
    curved: int
    variants: list[np.ndarray] = field(default_factory=list)   # rotated / mirrored copies, unit-scaled
    stack: np.ndarray | None = None                             # the variants as one (8, m, 2) array

    def to_json(self) -> dict[str, Any]:
        return {"key": self.key, "name": self.name, "size": round(self.size, 3), "parts": self.parts,
                "curved": self.curved, "points": np.round(self.points, 3).tolist()}

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> Template:
        t = cls(d["key"], d["name"], np.array(d["points"], dtype=float), d["size"], d["parts"], d["curved"])
        t.prepare()
        return t

    def prepare(self) -> None:
        pts = self.points[:: max(1, len(self.points) // SAMPLES)]
        self.variants = [normalise(_orient(pts, k, m)) for m in (False, True) for k in range(4)]
        n = min(len(v) for v in self.variants)
        self.stack = np.stack([v[:n] for v in self.variants])


ORIENTATIONS = [(k, m) for m in (False, True) for k in range(4)]


def _orient(p: np.ndarray, k: int, mirror: bool) -> np.ndarray:
    q = p.copy()
    if mirror:
        q[:, 0] = -q[:, 0]
    for _ in range(k):
        q = np.stack([-q[:, 1], q[:, 0]], axis=1)
    return q


# ---------------------------------------------------------------- parts and blocks

def parts_of(drawings: list[dict], skip: set[int] | frozenset[int] = frozenset(),
             transform: Any = None) -> list[Part]:
    out = []
    for d in drawings:
        if d["seqno"] in skip or d.get("fill") is not None and d.get("type") == "f":
            continue
        r = d["rect"]
        if transform is not None:
            r = r * transform
            r.normalize()
        if max(r.width, r.height) > PART_MAX:
            continue
        segs = np.array(path_segments(d), dtype=float)
        if not len(segs):
            continue
        if transform is not None:
            m = transform
            x0, y0, x1, y1 = segs.T
            segs = np.stack([m.a * x0 + m.c * y0 + m.e, m.b * x0 + m.d * y0 + m.f,
                             m.a * x1 + m.c * y1 + m.e, m.b * x1 + m.d * y1 + m.f], axis=1)
        curved = any(i[0] == "c" for i in d["items"])
        out.append(Part(d["seqno"], (r.x0, r.y0, r.x1, r.y1), segs, curved))
    out.sort(key=lambda p: p.seqno)
    return out


def _pt_seg(pts: np.ndarray, segs: np.ndarray) -> np.ndarray:
    a, b = segs[:, :2], segs[:, 2:]
    ab = b - a
    ll = np.maximum((ab ** 2).sum(1), 1e-12)
    t = np.clip(((pts[:, None, :] - a[None]) * ab[None]).sum(2) / ll[None], 0, 1)
    proj = a[None] + t[..., None] * ab[None]
    return np.sqrt(((pts[:, None, :] - proj) ** 2).sum(2)).min(1)


def touches(p: Part, q: Part, tol: float = TOUCH) -> bool:
    if (p.rect[0] > q.rect[2] + tol or q.rect[0] > p.rect[2] + tol
            or p.rect[1] > q.rect[3] + tol or q.rect[1] > p.rect[3] + tol):
        return False
    ep = np.concatenate([p.segs[:, :2], p.segs[:, 2:]])
    eq = np.concatenate([q.segs[:, :2], q.segs[:, 2:]])
    if (_pt_seg(ep, q.segs) <= tol).any() or (_pt_seg(eq, p.segs) <= tol).any():
        return True
    return _cross(p.segs, q.segs)


def _cross(a: np.ndarray, b: np.ndarray) -> bool:
    """Any segment of `a` properly crossing any segment of `b` (a bar through a valve's middle)."""
    p, r = a[:, None, :2], a[:, None, 2:] - a[:, None, :2]
    q, s = b[None, :, :2], b[None, :, 2:] - b[None, :, :2]
    rxs = r[..., 0] * s[..., 1] - r[..., 1] * s[..., 0]
    qp = q - p
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (qp[..., 0] * s[..., 1] - qp[..., 1] * s[..., 0]) / rxs
        u = (qp[..., 0] * r[..., 1] - qp[..., 1] * r[..., 0]) / rxs
    return bool(np.any((np.abs(rxs) > 1e-9) & (t > 0) & (t < 1) & (u > 0) & (u < 1)))


def blocks_of(parts: list[Part], seq_gap: int = SEQ_GAP) -> list[Block]:
    """Touching parts that are near each other in drawing order."""
    n = len(parts)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cell = 4.0
    grid: dict[tuple[int, int], list[int]] = {}
    for i, p in enumerate(parts):
        for gx in range(int((p.rect[0] - TOUCH) // cell), int((p.rect[2] + TOUCH) // cell) + 1):
            for gy in range(int((p.rect[1] - TOUCH) // cell), int((p.rect[3] + TOUCH) // cell) + 1):
                grid.setdefault((gx, gy), []).append(i)
    seen: set[tuple[int, int]] = set()
    for members in grid.values():
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                i, j = members[a], members[b]
                if abs(parts[i].seqno - parts[j].seqno) > seq_gap:
                    continue
                key = (min(i, j), max(i, j))
                if key in seen:
                    continue
                seen.add(key)
                if find(i) != find(j) and touches(parts[i], parts[j]):
                    parent[find(i)] = find(j)
    groups: dict[int, list[Part]] = {}
    for i, p in enumerate(parts):
        groups.setdefault(find(i), []).append(p)
    return [Block(g) for g in groups.values()]


# ---------------------------------------------------------------- descriptors

def sample(segs: np.ndarray, n: int = SAMPLES) -> np.ndarray:
    """About n points spread evenly along the segments (vectorised)."""
    lens = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    total = float(lens.sum())
    if total <= 0:
        return segs[:, :2].copy()
    k = np.maximum(1, np.ceil(lens / (total / n)).astype(int))
    idx = np.repeat(np.arange(len(segs)), k + 1)
    t = np.concatenate([np.linspace(0, 1, m + 1) for m in k]) if len(k) < 8 else \
        np.concatenate([np.arange(m + 1) / m for m in k])
    a = segs[idx]
    return np.stack([a[:, 0] + (a[:, 2] - a[:, 0]) * t, a[:, 1] + (a[:, 3] - a[:, 1]) * t], axis=1)


def centred(points: np.ndarray, rect: tuple[float, float, float, float]) -> np.ndarray:
    return points - [(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2]


ASPECT_TOL = 1.4


def extent(points: np.ndarray) -> tuple[float, float]:
    return float(np.ptp(points[:, 0])), float(np.ptp(points[:, 1]))


def normalise(points: np.ndarray) -> np.ndarray:
    """Centre on the bounding box and scale each axis to unit length (thin axes are not blown up)."""
    lo, hi = points.min(0), points.max(0)
    c = (lo + hi) / 2
    w, h = hi - lo
    s = max(w, h, 1e-6)
    return (points - c) / [max(w, 0.3 * s), max(h, 0.3 * s)]


def hausdorff_stack(a: np.ndarray, stack: np.ndarray) -> np.ndarray:
    """Symmetric Hausdorff distance from `a` (n, 2) to each of `stack` (k, m, 2)."""
    d = np.sqrt(((a[None, :, None, :] - stack[:, None, :, :]) ** 2).sum(-1))     # (k, n, m)
    return np.maximum(d.min(2).max(1), d.min(1).max(1))


def hausdorff(a: np.ndarray, b: np.ndarray) -> float:
    d = np.sqrt(((a[:, None, :] - b[None, :, :]) ** 2).sum(2))
    return float(max(d.min(1).max(), d.min(0).max()))


def core_parts(parts: list[Part]) -> list[Part]:
    """A legend symbol without its pipe stubs: long straight lines lying mostly outside the body."""
    if not parts:
        return []

    def long_straight(p: Part) -> bool:
        return not p.curved and len(p.segs) == 1 and p.size >= STUB_MIN

    body = [p for p in parts if not long_straight(p)]
    if not body:
        return parts
    a = np.array([p.rect for p in body])
    bx0, by0, bx1, by1 = a[:, 0].min() - 0.3, a[:, 1].min() - 0.3, a[:, 2].max() + 0.3, a[:, 3].max() + 0.3
    out = list(body)
    for p in parts:
        if not long_straight(p):
            continue
        x0, y0, x1, y1 = p.segs[0]
        t = np.linspace(0, 1, 21)
        xs, ys = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        outside = float(np.mean((xs < bx0) | (xs > bx1) | (ys < by0) | (ys > by1)))
        if outside < 0.5:
            out.append(p)
    return sorted(out, key=lambda p: p.seqno)


def template_from_parts(key: str, name: str, parts: list[Part]) -> Template | None:
    core = core_parts(parts)
    if not core:
        return None
    blocks = blocks_of(core, seq_gap=10_000)
    main = max(blocks, key=lambda b: sum(len(p.segs) for p in b.parts))
    if main.size < 1.5:
        return None
    pts = centred(sample(np.concatenate([p.segs for p in main.parts])), main.rect)
    t = Template(key, name, pts, main.size, len(main.parts), sum(1 for p in main.parts if p.curved))
    t.prepare()
    return t


@dataclass
class Match:
    key: str
    name: str
    score: float              # Hausdorff / size: lower is better
    rotation: int             # quarter turns from the legend orientation
    mirrored: bool
    rect: tuple[float, float, float, float]
    seqnos: list[int]
    runner_up: tuple[str, float] | None = None
    children: list[Match] = field(default_factory=list)     # symbols inside a composite match

    def to_json(self) -> dict[str, Any]:
        out = {"key": self.key, "name": self.name, "score": round(self.score, 4), "rotation": self.rotation,
               "mirrored": self.mirrored, "rect": [round(v, 2) for v in self.rect], "seqnos": self.seqnos,
               "runner_up": list(self.runner_up) if self.runner_up else None,
               "confidence": round(max(0.0, 1 - self.score / MATCH_MAX), 3)}
        if self.children:
            out["children"] = [c.to_json() for c in self.children]
        return out


COARSE = 16
_match_cache: dict[tuple, tuple[int, float, int, bool, tuple[str, float] | None] | None] = {}


def match_block(block: Block, templates: list[Template]) -> Match | None:
    segs = np.concatenate([p.segs for p in block.parts])
    raw = sample(segs)
    pts = normalise(raw)[:: max(1, len(raw) // SAMPLES)]
    bw, bh = extent(raw)
    curved = sum(1 for p in block.parts if p.curved)
    # identical shapes recur (every gate valve, every tick): decide each shape once
    key = (id(templates), round(block.size * 4), curved, hash(np.round(pts * 6).astype(np.int8).tobytes()))
    if key in _match_cache:
        hit = _match_cache[key]
        if hit is None:
            return None
        ti, d, k, m, runner = hit
        t = templates[ti]
        return Match(t.key, t.name, d, k, m, block.rect, [p.seqno for p in block.parts], runner)
    if len(_match_cache) > 200_000:
        _match_cache.clear()
    coarse = pts[:: max(1, len(pts) // COARSE)]
    scored: list[tuple[float, int, int, bool]] = []
    for ti, t in enumerate(templates):
        ratio = block.size / t.size
        if not SCALE_RANGE[0] <= ratio <= SCALE_RANGE[1]:
            continue
        if (curved > 0) != (t.curved > 0):
            continue
        tw, th = extent(t.points)
        ok = [i for i, (k, _m) in enumerate(ORIENTATIONS)
              if _aspect_ok(bw, bh, *((tw, th) if k % 2 == 0 else (th, tw)))]
        if not ok:
            continue
        # one-sided coarse check first: a few block points far from every template point rule it out
        near = np.sqrt(((coarse[None, :, None, :] - t.stack[ok][:, None, :, :]) ** 2).sum(-1)).min(2).max(1)
        ok = [o for o, v in zip(ok, near) if v <= MATCH_MAX * 1.5]
        if not ok:
            continue
        ds = hausdorff_stack(pts, t.stack[ok])
        j = int(np.argmin(ds))
        k, m = ORIENTATIONS[ok[j]]
        scored.append((float(ds[j]), ti, k, m))
    scored.sort(key=lambda s: s[0])
    if not scored or scored[0][0] > MATCH_MAX:
        _match_cache[key] = None
        return None
    d, ti, k, m = scored[0]
    t = templates[ti]
    runner = next(((templates[s[1]].name, round(s[0], 4)) for s in scored[1:] if templates[s[1]].name != t.name), None)
    _match_cache[key] = (ti, d, k, m, runner)
    return Match(t.key, t.name, d, k, m, block.rect, [p.seqno for p in block.parts], runner)


def _aspect_ok(bw: float, bh: float, tw: float, th: float) -> bool:
    s_b, s_t = max(bw, bh, 1e-6), max(tw, th, 1e-6)
    rb = (max(bw, 0.15 * s_b) / max(bh, 0.15 * s_b))
    rt = (max(tw, 0.15 * s_t) / max(th, 0.15 * s_t))
    return 1 / ASPECT_TOL <= rb / rt <= ASPECT_TOL


def distinctive(t: Template) -> bool:
    """Single straight ticks and tiny marks would match any short line on a drawing."""
    return t.size >= 2.5 and (t.parts >= 2 or t.curved > 0)


def merge_identical(templates: list[Template], tol: float = 0.05) -> list[Template]:
    """Legend symbols with the same core (Butterfly Valve / Damper) become one class, named for both."""
    out: list[Template] = []
    for t in templates:
        for o in out:
            if abs(t.size / o.size - 1) < 0.15 and float(hausdorff_stack(normalise(t.points)[:: max(1, len(t.points) // SAMPLES)], o.stack).min()) < tol:
                o.name = f"{o.name} / {t.name}"
                o.key = f"{o.key}+{t.key}"
                break
        else:
            out.append(t)
    return out


def trimmed(block: Block) -> Block | None:
    """The block without junction dots and without straight stubs sticking out of the rest of it."""
    parts = [p for p in block.parts if not (p.curved and p.size < 2.2)]
    changed = True
    while changed and len(parts) > 1:
        changed = False
        for p in parts:
            if p.curved or len(p.segs) != 1:
                continue
            rest = [q for q in parts if q is not p]
            a = np.array([q.rect for q in rest])
            bx0, by0, bx1, by1 = a[:, 0].min() - 0.3, a[:, 1].min() - 0.3, a[:, 2].max() + 0.3, a[:, 3].max() + 0.3
            x0, y0, x1, y1 = p.segs[0]
            t = np.linspace(0, 1, 21)
            xs, ys = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            if np.mean((xs < bx0) | (xs > bx1) | (ys < by0) | (ys > by1)) >= 0.5:
                parts = rest
                changed = True
                break
    if len(parts) == len(block.parts) or not parts:
        return None
    return Block(parts)


SPLIT_MAX_PARTS = 60        # larger blocks are vessels and frames, not runs of symbols
SPLIT_MAX_WINDOW = 12


def find_symbols(drawings: list[dict], templates: list[Template], text_seqnos: set[int]) -> list[Match]:
    parts = parts_of(drawings, skip=text_seqnos)
    sizes = sorted({t.parts for t in templates if t.parts <= SPLIT_MAX_WINDOW})
    out = []
    for b in blocks_of(parts):
        if b.size < 1.5:
            continue
        cands = [m for m in (match_block(b, templates), _match_trimmed(b, templates)) if m]
        if cands:
            m = min(cands, key=lambda m: m.score)
            if len(b.parts) >= 6:          # a composite (gauge with its root valve): report what is inside
                inner = [t for t in templates if t.parts < len(b.parts) - 1 and t.key != m.key]
                m.children = split_block(b, inner, sorted({t.parts for t in inner if t.parts <= SPLIT_MAX_WINDOW}))
            out.append(m)
        elif 2 < len(b.parts) <= SPLIT_MAX_PARTS:
            out.extend(split_block(b, templates, sizes))
    return out


def split_block(block: Block, templates: list[Template], sizes: list[int]) -> list[Match]:
    """Symbols drawn one after another and touching: try runs of consecutive parts on their own."""
    parts = sorted(block.parts, key=lambda p: p.seqno)
    found: list[Match] = []
    for n in sizes:
        if n >= len(parts):
            continue
        for i in range(len(parts) - n + 1):
            window = parts[i:i + n]
            if window[-1].seqno - window[0].seqno > 2 * n + 2:
                continue
            sub = Block(window)
            if sub.size < 2.5:
                continue
            m = match_block(sub, templates)
            if m and m.score <= MATCH_MAX * 0.8:
                found.append(m)
    chosen: list[Match] = []
    used: set[int] = set()
    for m in sorted(found, key=lambda m: (m.score, -len(m.seqnos))):
        if used & set(m.seqnos):
            continue
        chosen.append(m)
        used |= set(m.seqnos)
    return chosen


def _match_trimmed(b: Block, templates: list[Template]) -> Match | None:
    t = trimmed(b)
    return match_block(t, templates) if t and t.size >= 1.5 else None


def templates_from_legend(page: Any, symbols: list[tuple[str, str, list[float]]]) -> list[Template]:
    """Templates for the legend's symbols. `symbols`: (key, name, bbox in the displayed page frame)."""
    parts = parts_of(page.get_drawings(), transform=page.rotation_matrix)
    out = []
    for key, name, (x0, y0, x1, y1) in symbols:
        inside = [p for p in parts if p.rect[0] >= x0 - 0.5 and p.rect[1] >= y0 - 0.5
                  and p.rect[2] <= x1 + 0.5 and p.rect[3] <= y1 + 0.5]
        t = template_from_parts(key, name, inside)
        if t is not None and distinctive(t):
            out.append(t)
    return merge_identical(out)
