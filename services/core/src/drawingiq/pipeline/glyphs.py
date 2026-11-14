"""Read outlined (stroke-font) text straight from PDF vector paths.

AutoCAD plots SHX text as strokes: each character is one path (sometimes two,
e.g. the leg of an R), emitted in reading order. So text can be read without
OCR:

1. Pick stroke-only paths small enough to be characters.
2. Chain paths that are consecutive in the content stream and sit on one text
   line into *runs* (horizontal, or rotated 90° either way).
3. Split each run into *glyphs* (paths that overlap along the reading axis).
4. Normalise every glyph to its run's cap height and sample points along its
   strokes: the same character in the same font gives the same shape anywhere on
   any sheet, at any size or rotation.
5. Group matching shapes into a project *glyph dictionary*; each entry gets a
   character label once (by OCR voting, then engineer review).
6. Decode every run by dictionary lookup.

Everything here is pure geometry: no network, no model, deterministic output.
Coordinates are PDF points in the page's *unrotated* frame (as get_drawings
returns them); viewers must apply the page rotation.
"""

from __future__ import annotations

import base64
import hashlib
import math
from collections import Counter
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any, Literal

import numpy as np
import pymupdf

PRODUCER = "glyphs@0.1"

Orientation = Literal["h", "ccw", "cw"]  # ccw: reads bottom-to-top; cw: top-to-bottom

MAX_CHAR_SIZE = 14.0      # pt; larger stroke paths are drawing geometry, not text
MAX_SEQ_GAP = 2           # paths of one text entity are (nearly) consecutive
MAX_CURVE_CHAR = 5.0      # pt; all-curve paths this big are circles, not characters
SAMPLE_STEP = 0.04        # sample spacing along strokes, in cap heights
KEY_QUANT = 0.05          # quantum for the exact-match hash
MATCH_TOL = 0.08          # max Hausdorff distance (cap heights) for "same glyph"; 1 vs I differ by >0.1
PROPAGATE_TOL = 0.14      # radius within which an unlabelled glyph may take a nearby label (< 2 mask cells)
PROPAGATE_MARGIN = 1.5    # ... if the nearest different label is this many times farther
VARIANT_MAX_SHARE = 0.25  # ... and the glyph's own shape is this rare relative to that label's
SPACE_GAP = 0.55          # gap (in H) that separates words inside a run


# ---------------------------------------------------------------- strokes

@dataclass
class Stroke:
    seqno: int
    rect: tuple[float, float, float, float]
    segs: np.ndarray  # (n, 4): x0, y0, x1, y1 in page coordinates


def _bezier(p0, p1, p2, p3, n=6):
    t = np.linspace(0, 1, n + 1)[:, None]
    pts = ((1 - t) ** 3) * p0 + 3 * ((1 - t) ** 2) * t * p1 + 3 * (1 - t) * t * t * p2 + t**3 * p3
    return [(*pts[i], *pts[i + 1]) for i in range(n)]


def path_segments(path: dict) -> list[tuple[float, float, float, float]]:
    segs: list[tuple[float, float, float, float]] = []
    for item in path["items"]:
        op = item[0]
        if op == "l":
            a, b = item[1], item[2]
            segs.append((a.x, a.y, b.x, b.y))
        elif op == "c":
            segs.extend(_bezier(*(np.array([p.x, p.y]) for p in item[1:5])))
        elif op == "re":
            r = item[1]
            segs += [(r.x0, r.y0, r.x1, r.y0), (r.x1, r.y0, r.x1, r.y1),
                     (r.x1, r.y1, r.x0, r.y1), (r.x0, r.y1, r.x0, r.y0)]
        elif op == "qu":
            q = item[1]
            pts = [q.ul, q.ur, q.lr, q.ll, q.ul]
            segs += [(a.x, a.y, b.x, b.y) for a, b in pairwise(pts)]
    return segs


def text_strokes(drawings: list[dict]) -> list[Stroke]:
    """Stroke-only paths small enough to be (part of) a character."""
    out = []
    for d in drawings:
        if d.get("fill") is not None or d["type"] != "s":
            continue
        r = d["rect"]
        if max(r.width, r.height) > MAX_CHAR_SIZE:
            continue
        if max(r.width, r.height) >= MAX_CURVE_CHAR and all(i[0] == "c" for i in d["items"]):
            continue      # CAD circles (instrument bubbles); stroke fonts draw O and 0 with lines
        segs = path_segments(d)
        if segs:
            out.append(Stroke(d["seqno"], (r.x0, r.y0, r.x1, r.y1), np.array(segs, dtype=float)))
    out.sort(key=lambda s: s.seqno)
    return out


# ---------------------------------------------------------------- frames

def to_uv(o: Orientation, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Page coords -> run frame: u along reading direction, v downwards (cap line to baseline)."""
    if o == "h":
        return x, y
    if o == "ccw":
        return -y, x
    return y, -x


def rect_uv(o: Orientation, r: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    xs, ys = np.array([r[0], r[2]]), np.array([r[1], r[3]])
    u, v = to_uv(o, xs, ys)
    return float(u.min()), float(v.min()), float(u.max()), float(v.max())


# ---------------------------------------------------------------- runs

@dataclass
class Glyph:
    strokes: list[Stroke]
    u0: float
    u1: float
    key: str = ""             # hash of the quantised point set (fast exact lookup)
    points: np.ndarray | None = None


@dataclass
class Run:
    orientation: Orientation
    strokes: list[Stroke]
    cap_top: float = 0.0      # v of cap line
    height: float = 0.0       # cap height H (pt)
    glyphs: list[Glyph] = field(default_factory=list)

    def looks_like_text(self) -> bool:
        """At least 3 glyphs, most of them full cap height: labels, not symbol parts."""
        if len(self.glyphs) < 3:
            return False
        tall = sum(1 for g in self.glyphs if np.ptp(g.points[:, 1]) >= 0.6)
        return tall >= 0.6 * len(self.glyphs)

    @property
    def rect(self) -> tuple[float, float, float, float]:
        rs = np.array([s.rect for s in self.strokes])
        return float(rs[:, 0].min()), float(rs[:, 1].min()), float(rs[:, 2].max()), float(rs[:, 3].max())


def _cap_height(heights: list[float] | np.ndarray) -> float:
    """Typical character height: median of the substantial strokes.

    A run's tallest strokes are often not capitals (the / in 1/2" is ~1.5 H), and
    its short ones are marks (- " .), so neither the max nor a plain median works.
    """
    hs = np.asarray(heights, dtype=float)
    if not len(hs) or hs.max() <= 0:
        return 0.0
    return float(np.median(hs[hs >= 0.5 * hs.max()]))


class _Band:
    """Extents of a run being built, in one orientation's frame.

    The text line (v0..v1) and the allowed gap come from the typical character
    height, so short marks and the odd tall stroke cannot stretch the band and
    make it swallow a neighbouring label.
    """

    __slots__ = ("heights", "last_u0", "o", "tops", "u1")

    def __init__(self, o: Orientation, first: Stroke):
        self.o = o
        self.heights: list[float] = []
        self.tops: list[float] = []
        self.u1 = -np.inf
        self.add(first)

    def _line(self) -> tuple[float, float, float]:
        h = max(_cap_height(self.heights), 0.8)
        tall = [t for t, hh in zip(self.tops, self.heights) if hh >= 0.7 * h]
        v0 = float(np.median(tall)) if tall else min(self.tops)
        return v0, v0 + h, h

    def fits(self, s: Stroke) -> bool:
        su0, sv0, _, sv1 = rect_uv(self.o, s.rect)
        v0, v1, h = self._line()
        h = max(h, min(sv1 - sv0, 1.6 * h))
        tol = 0.35 * h
        same_line = (sv0 >= v0 - tol and sv1 <= v1 + tol) or (v0 >= sv0 - tol and v1 <= sv1 + tol)
        return same_line and self.last_u0 - 0.25 * h <= su0 <= self.u1 + 1.2 * h

    def add(self, s: Stroke) -> None:
        su0, sv0, su1, sv1 = rect_uv(self.o, s.rect)
        self.heights.append(sv1 - sv0)
        self.tops.append(sv0)
        self.u1, self.last_u0 = max(self.u1, su1), su0


def _overlaps(cur: list[Stroke], s: Stroke) -> bool:
    """`s` lies across the strokes so far in both axes: same character, not the next one."""
    x0 = min(t.rect[0] for t in cur)
    y0 = min(t.rect[1] for t in cur)
    x1 = max(t.rect[2] for t in cur)
    y1 = max(t.rect[3] for t in cur)
    eps = 0.05
    return s.rect[0] < x1 - eps and s.rect[2] > x0 + eps and s.rect[1] < y1 - eps and s.rect[3] > y0 + eps


def build_runs(strokes: list[Stroke]) -> list[Run]:
    runs: list[Run] = []
    cur: list[Stroke] = []
    band: _Band | None = None   # set once the run's orientation is known

    def close() -> None:
        if cur:
            runs.append(Run(band.o if band else "h", list(cur)))

    for s in strokes:
        if cur and s.seqno - cur[-1].seqno <= MAX_SEQ_GAP:
            if band is None and _overlaps(cur, s):
                cur.append(s)       # second path of the same character (R's leg): no direction yet
                continue
            if band is None:
                for o in ("h", "ccw", "cw"):
                    trial = _Band(o, cur[0])
                    for t in cur[1:]:
                        trial.add(t)
                    if trial.fits(s):
                        band = trial
                        break
            if band is not None and band.fits(s):
                band.add(s)
                cur.append(s)
                continue
        close()
        cur, band = [s], None
    close()
    for r in runs:
        _measure(r)
        _split_glyphs(r)
    return runs


def _measure(run: Run) -> None:
    rs = np.array([rect_uv(run.orientation, s.rect) for s in run.strokes])
    hs = rs[:, 3] - rs[:, 1]
    h = _cap_height(hs)
    tall = (hs >= 0.7 * h) & (hs <= 1.3 * h) if h > 0 else np.ones(len(hs), dtype=bool)
    run.height = h or 1.0
    run.cap_top = float(np.median(rs[tall, 1])) if tall.any() else float(rs[:, 1].min())


def _split_glyphs(run: Run) -> None:
    items = sorted(
        ((rect_uv(run.orientation, s.rect), s) for s in run.strokes), key=lambda t: t[0][0]
    )
    # Strokes that overlap or touch along the reading axis belong to one glyph
    # (R + its leg, K's stem + diagonal). Separate letters keep a gap of >0.1 H.
    eps = 0.04 * run.height
    glyphs: list[Glyph] = []
    for (u0, _, u1, _), s in items:
        g = glyphs[-1] if glyphs else None
        if g and u0 <= g.u1 + eps:
            g.strokes.append(s)
            g.u1 = max(g.u1, u1)
        else:
            glyphs.append(Glyph([s], u0, u1))
    run.glyphs = glyphs
    for g in glyphs:
        g.points = normalise(run, g)
        g.key = _key(g.points)


def normalise(run: Run, g: Glyph) -> np.ndarray:
    """Points sampled along the glyph's strokes, in cap-height units.

    Origin: the glyph's stroke centroid (u) on the run's cap line (v). Same character in the same
    font -> same point set, whatever the sheet, size or rotation.
    """
    h = run.height
    segs = np.concatenate([s.segs for s in g.strokes])
    seg_len = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    n = np.maximum(1, (seg_len / (SAMPLE_STEP * h)).astype(int))      # pieces per segment
    idx = np.repeat(np.arange(len(segs)), n + 1)
    starts = np.concatenate([[0], np.cumsum(n + 1)[:-1]])
    t = (np.arange(idx.size) - starts[idx]) / n[idx]
    xs = segs[idx, 0] + t * (segs[idx, 2] - segs[idx, 0])
    ys = segs[idx, 1] + t * (segs[idx, 3] - segs[idx, 1])
    u, v = to_uv(run.orientation, xs, ys)
    out = np.stack([(u - g.u0) / h, (v - run.cap_top) / h], axis=1)
    # Anchor on the stroke centroid along u: the PDF snaps vertices to a 0.12 pt
    # plotter grid, and the centroid averages that jitter out (left edges do not).
    out[:, 0] -= out[:, 0].mean()
    return out.astype(np.float32)


def _key(points: np.ndarray) -> str:
    q = np.unique(np.round(points / KEY_QUANT).astype(np.int16), axis=0)
    return hashlib.blake2b(q.tobytes(), digest_size=8).hexdigest()


_MASK_CELL = 0.1            # cap heights; must exceed MATCH_TOL so the filter never rejects a match
_MASK_U0, _MASK_V0, _MASK_N = -1.0, -0.5, 20


def _mask(points: np.ndarray, grow: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """Packed 20x20 occupancy of the point set and its (2*grow+1)^2 dilation.

    If two shapes are within grow * _MASK_CELL of each other, every occupied cell
    of one lies inside the dilation of the other, so this is a safe prefilter.
    """
    n = _MASK_N
    c = np.clip(((points[:, 0] - _MASK_U0) / _MASK_CELL).astype(int), 0, n - 1)
    r = np.clip(((points[:, 1] - _MASK_V0) / _MASK_CELL).astype(int), 0, n - 1)
    occ = np.zeros((n, n), dtype=bool)
    occ[r, c] = True
    box = occ
    for _ in range(grow):
        d = box.copy()
        d[1:] |= box[:-1]
        d[:-1] |= box[1:]
        e = d.copy()
        e[:, 1:] |= d[:, :-1]
        e[:, :-1] |= d[:, 1:]
        box = e
    return np.packbits(occ), np.packbits(box)


def _extent(points: np.ndarray) -> np.ndarray:
    """(left, right, top, bottom) in cap heights, u relative to the stroke centroid."""
    return np.array([points[:, 0].min(), points[:, 0].max(), points[:, 1].min(), points[:, 1].max()])


def hausdorff_many(a: np.ndarray, bs: list[np.ndarray]) -> np.ndarray:
    """Hausdorff distance from `a` to each of `bs`, in one vectorised pass."""
    sizes = np.array([len(b) for b in bs])
    starts = np.concatenate([[0], np.cumsum(sizes)[:-1]])
    d2 = ((a[:, None, :] - np.concatenate(bs)[None, :, :]) ** 2).sum(-1)   # (len(a), sum(sizes))
    a_to_b = np.minimum.reduceat(d2, starts, axis=1).max(0)                  # per candidate
    b_to_a = np.maximum.reduceat(d2.min(0), starts)
    return np.sqrt(np.maximum(a_to_b, b_to_a))


def hausdorff(a: np.ndarray, b: np.ndarray) -> float:
    d2 = ((a[:, None, :] - b[None, :, :]) ** 2).sum(-1)
    return float(math.sqrt(max(d2.min(1).max(), d2.min(0).max())))


# ---------------------------------------------------------------- dictionary

@dataclass(frozen=True)
class Resolution:
    label: str | None = None
    confidence: float = 0.0
    source: str | None = None                  # ocr / human / nearest / context
    alternatives: tuple[str, ...] = ()         # when ambiguous: candidate labels, nearest first


@dataclass
class Cluster:
    id: int
    points: np.ndarray
    count: int = 0
    in_text: int = 0                      # occurrences inside runs that look like text
    label: str | None = None
    label_source: str | None = None       # ocr / human / ignored (engineer: not a character)
    confidence: float = 0.0
    votes: Counter = field(default_factory=Counter)
    exemplar: dict[str, Any] | None = None  # sheet ref + rect, to render a crop for review


class GlyphDictionary:
    """Project-wide map from glyph shape to character."""

    def __init__(self) -> None:
        self.clusters: list[Cluster] = []
        self._by_key: dict[str, int] = {}
        self._labelled = None   # lazy index of labelled clusters, for resolve()
        self._resolved: dict[str, Resolution] = {}   # nearest-label results by exact shape
        self._extents = np.zeros((0, 4))
        nbytes = (_MASK_N * _MASK_N + 7) // 8
        self._occ = np.zeros((0, nbytes), dtype=np.uint8)
        self._dil = np.zeros((0, nbytes), dtype=np.uint8)

    def _index(self, c: Cluster) -> None:
        self._extents = np.vstack([self._extents, _extent(c.points)])
        occ, dil = _mask(c.points)
        self._occ = np.vstack([self._occ, occ])
        self._dil = np.vstack([self._dil, dil])

    def _search(self, pts: np.ndarray) -> Cluster | None:
        if not len(self.clusters):
            return None
        # A Hausdorff match within t forces extents within t (top/bottom) and within
        # ~2t (left/right, measured from centroids that can themselves move by ~t).
        diff = np.abs(self._extents - _extent(pts))
        ok = (diff[:, 2] <= MATCH_TOL) & (diff[:, 3] <= MATCH_TOL) & (diff[:, :2] <= 2 * MATCH_TOL).all(1)
        # Every occupied cell of one shape must lie next to an occupied cell of the other.
        occ, dil = _mask(pts)
        ok &= ~(occ & ~self._dil).any(1) & ~(self._occ & ~dil).any(1)
        cand = np.flatnonzero(ok)
        if not len(cand):
            return None
        d = hausdorff_many(pts, [self.clusters[i].points for i in cand])
        i = int(d.argmin())
        return self.clusters[cand[i]] if d[i] < MATCH_TOL else None

    def match(self, g: Glyph, add: bool = False) -> Cluster | None:
        cid = self._by_key.get(g.key)
        c = self.clusters[cid] if cid is not None else self._search(g.points)
        if c is None:
            if not add:
                return None
            c = Cluster(len(self.clusters), g.points)
            self.clusters.append(c)
            self._index(c)
        self._by_key[g.key] = c.id
        if add:
            c.count += 1
        return c

    def reset_counts(self) -> None:
        for c in self.clusters:
            c.count = c.in_text = 0

    def add_runs(self, runs: list[Run], sheet_ref: str | None = None) -> None:
        for run in runs:
            texty = run.looks_like_text()
            for g in run.glyphs:
                c = self.match(g, add=True)
                c.in_text += texty
                if c.exemplar is None and len(run.glyphs) > 1 and sheet_ref:
                    c.exemplar = {"sheet": sheet_ref, "rect": _glyph_rect(g), "run_rect": run.rect,
                                  "orientation": run.orientation}

    def finalise_labels(self, min_votes: int = 2, min_share: float = 0.6) -> None:
        for c in self.clusters:
            if c.label_source in ("human", "ignored"):
                continue
            total = sum(c.votes.values())
            if total >= min_votes and not digit_letter_split(c):   # O/0-type shapes: decided per use
                ch, n = c.votes.most_common(1)[0]
                if n / total >= min_share:
                    c.label, c.label_source, c.confidence = ch, "ocr", round(n / total, 3)
                    continue
            c.label, c.label_source, c.confidence = None, None, 0.0
        self._labelled = None

    def _labelled_index(self):
        if self._labelled is None:
            labs = [c for c in self.clusters if c.label]
            self._resolved = {}
            if not labs:
                self._labelled = ([], np.zeros((0, 4)), None, None)
                return self._labelled
            masks = [_mask(c.points, grow=2) for c in labs]
            self._labelled = (
                labs,
                np.array([_extent(c.points) for c in labs]).reshape(-1, 4),
                np.array([m[0] for m in masks]).reshape(len(labs), -1),
                np.array([m[1] for m in masks]).reshape(len(labs), -1),
            )
        return self._labelled

    def resolve(self, g: Glyph) -> Resolution:
        """Label one glyph.

        Its own cluster's label if it has one. Otherwise the nearest labelled shape
        within PROPAGATE_TOL, provided its own shape is rare next to that label's
        (VARIANT_MAX_SHARE) and the nearest shape with a *different* label is at
        least PROPAGATE_MARGIN times farther: the PDF snaps small text to a
        0.12 pt grid, so a character shows up as several near-identical variants and
        rare ones get no OCR votes of their own. Close calls return their candidate
        labels instead (e.g. 0 vs D), for the decoder to settle from context.
        """
        c = self.match(g)
        if c is not None and c.label:
            return Resolution(c.label, c.confidence, c.label_source or "ocr")
        if c is not None and c.label_source == "ignored":
            return Resolution()
        if c is not None:
            split = digit_letter_split(c)
            if split:
                return Resolution(alternatives=split, confidence=0.5)
        if c is not None and c.in_text == 0:
            return Resolution()     # never seen inside text: a symbol fragment, not a character variant
        cached = self._resolved.get(g.key)
        if cached is None:
            cached = self._resolved[g.key] = self._nearest(g)
        return cached

    def _nearest(self, g: Glyph) -> Resolution:
        labs, ext, occ, dil = self._labelled_index()
        if not labs:
            return Resolution()
        diff = np.abs(ext - _extent(g.points))
        ok = (diff[:, 2:] <= PROPAGATE_TOL).all(1) & (diff[:, :2] <= 2 * PROPAGATE_TOL).all(1)
        gocc, gdil = _mask(g.points, grow=2)
        ok &= ~(gocc & ~dil).any(1) & ~(occ & ~gdil).any(1)
        cand = np.flatnonzero(ok)
        if not len(cand):
            return Resolution()
        d = hausdorff_many(g.points, [labs[i].points for i in cand])
        order = [j for j in np.argsort(d) if d[j] <= PROPAGATE_TOL]
        if not order:
            return Resolution()
        best = labs[cand[order[0]]]
        c = self.match(g)
        if c is not None and c.count > VARIANT_MAX_SHARE * best.count:
            return Resolution()   # too common to be a stray variant: its own character, needs a name
        rival = next((d[j] for j in order[1:] if labs[cand[j]].label != best.label), np.inf)
        if rival >= PROPAGATE_MARGIN * max(float(d[order[0]]), 0.02):
            return Resolution(best.label, round(0.8 * best.confidence, 3), "nearest")
        alts: list[str] = []
        for j in order:
            if labs[cand[j]].label not in alts:
                alts.append(labs[cand[j]].label)
        return Resolution(alternatives=tuple(alts[:3]),
                          confidence=round(0.5 * best.confidence, 3))

    def set_label(self, cluster_id: int, label: str | None, ignore: bool = False) -> Cluster:
        """Engineer's decision: a character, 'not text' (ignore), or clear back to unlabelled."""
        c = self.clusters[cluster_id]
        if ignore:
            c.label, c.label_source, c.confidence = None, "ignored", 1.0
        elif label:
            c.label, c.label_source, c.confidence = label, "human", 1.0
        else:
            c.label, c.label_source, c.confidence = None, None, 0.0
            self.finalise_labels()
        self._labelled = None
        return c

    # ---- persistence
    def to_json(self) -> dict[str, Any]:
        return {
            "producer": PRODUCER,
            "clusters": [
                {
                    "id": c.id, "count": c.count, "in_text": c.in_text,
                    "label": c.label, "label_source": c.label_source,
                    "confidence": c.confidence, "votes": dict(c.votes.most_common(5)),
                    "exemplar": c.exemplar,
                    # float16 is ~0.001 H precision, far below the 0.08 H match tolerance
                    "points": base64.b64encode(c.points.astype(np.float16).tobytes()).decode(),
                }
                for c in self.clusters
            ],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> GlyphDictionary:
        d = cls()
        for raw in data["clusters"]:
            pts = raw["points"]
            pts = (np.frombuffer(base64.b64decode(pts), dtype=np.float16).astype(np.float32).reshape(-1, 2)
                   if isinstance(pts, str) else np.array(pts, dtype=np.float32))
            d.clusters.append(Cluster(raw["id"], pts, raw["count"], raw.get("in_text", 0), raw["label"],
                                      raw["label_source"], raw["confidence"],
                                      Counter(raw.get("votes", {})), raw.get("exemplar")))
        d._reindex()
        return d

    def _reindex(self) -> None:
        """Build the search index for all clusters at once (loading a saved dictionary)."""
        n = len(self.clusters)
        if not n:
            return
        masks = [_mask(c.points) for c in self.clusters]
        self._extents = np.array([_extent(c.points) for c in self.clusters]).reshape(n, 4)
        self._occ = np.array([m[0] for m in masks])
        self._dil = np.array([m[1] for m in masks])
        self._labelled = None

    def stats(self) -> dict[str, Any]:
        total = sum(c.count for c in self.clusters)
        labelled = sum(c.count for c in self.clusters if c.label)
        text_total = sum(c.in_text for c in self.clusters)
        text_labelled = sum(c.in_text for c in self.clusters if c.label)
        return {
            "clusters": len(self.clusters),
            "labelled_clusters": sum(1 for c in self.clusters if c.label),
            "human_labels": sum(1 for c in self.clusters if c.label_source == "human"),
            "glyphs": total,
            "glyph_coverage": round(labelled / total, 4) if total else 0.0,
            "text_glyph_coverage": round(text_labelled / text_total, 4) if text_total else 0.0,
        }


def _glyph_rect(g: Glyph) -> list[float]:
    rs = np.array([s.rect for s in g.strokes])
    return [float(rs[:, 0].min()), float(rs[:, 1].min()), float(rs[:, 2].max()), float(rs[:, 3].max())]


def digit_letter_split(c: Cluster) -> tuple[str, ...] | None:
    """A shape OCR splits between a digit and a letter (O/0 are one shape in many CAD
    fonts) is both; the decoder picks from the neighbours."""
    total = sum(c.votes.values())
    top = c.votes.most_common(2)
    if total < 4 or len(top) < 2:
        return None
    (a, na), (b, nb) = top
    if na + nb >= 0.8 * total and nb >= 0.2 * total and a.isdigit() != b.isdigit() \
            and (a.isalnum() and b.isalnum()):
        return (a, b)
    return None


# ---------------------------------------------------------------- decoding

@dataclass
class TextRun:
    text: str
    rect: list[float]
    orientation: Orientation
    height: float
    confidence: float          # lowest label confidence among its glyphs (0 if any unknown)
    unknown: int               # glyphs with no label
    read_seqnos: frozenset[int] = frozenset()   # paths of glyphs that decoded to a character

    def to_json(self) -> dict[str, Any]:
        return {"text": self.text, "rect": [round(v, 2) for v in self.rect],
                "orientation": self.orientation, "height": round(self.height, 2),
                "confidence": self.confidence, "unknown": self.unknown}


UNKNOWN = "�"


def _settle_by_context(res: list[Resolution]) -> list[Resolution]:
    """Choose between digit and letter candidates (0 / D / O ...) from the neighbours.

    Left to right, so a settled glyph informs the next. A digit on the left means a
    digit (7?2 -> 702, C3? -> C30). A letter or a separator on the left means a
    letter (-?1 -> D1, ST?RAGE -> STORAGE). Otherwise a digit on the right decides.
    """
    out = list(res)
    for i, r in enumerate(res):
        if r.label or not r.alternatives:
            continue
        digit = next((a for a in r.alternatives if a.isdigit()), None)
        letter = next((a for a in r.alternatives if a.isalpha()), None)
        if not digit or not letter:
            continue
        left = out[i - 1].label if i > 0 else None
        right = out[i + 1].label if i + 1 < len(out) else None
        if left and left.isdigit():
            pick = digit
        elif left and (left.isalpha() or left in "-/ (") or i == 0:
            pick = letter
        elif right and right.isdigit():
            pick = digit
        else:
            continue
        out[i] = Resolution(pick, r.confidence, "context")
    return out


def decode_run(run: Run, dictionary: GlyphDictionary) -> TextRun:
    res = _settle_by_context([dictionary.resolve(g) for g in run.glyphs])
    chars: list[str] = []
    prev_u1 = None
    for g, r in zip(run.glyphs, res):
        if prev_u1 is not None and g.u0 - prev_u1 > SPACE_GAP * run.height:
            chars.append(" ")
        prev_u1 = g.u1
        chars.append(r.label or UNKNOWN)
    from drawingiq.pipeline.glyph_label import fix_context

    text = "".join(fix_context(chars)).replace("''", '"')
    confs = [r.confidence if r.label else 0.0 for r in res]
    read = frozenset(s.seqno for g, r in zip(run.glyphs, res) if r.label for s in g.strokes)
    return TextRun(text, list(run.rect), run.orientation, run.height,
                   round(min(confs), 3) if confs else 0.0, sum(1 for r in res if not r.label), read)


def page_runs(page: pymupdf.Page, drawings: list[dict] | None = None) -> list[Run]:
    return build_runs(text_strokes(drawings if drawings is not None else page.get_drawings()))


def decode_page(page: pymupdf.Page, dictionary: GlyphDictionary,
                drawings: list[dict] | None = None) -> list[TextRun]:
    return [decode_run(r, dictionary) for r in page_runs(page, drawings) if r.glyphs]
