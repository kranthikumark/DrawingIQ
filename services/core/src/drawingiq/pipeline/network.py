"""The pipe network on one sheet, and line numbers carried through it (step 11).

Extraction (step 5) joins pipe pieces into runs: straight continuations, and the two sides of an
in-line valve. A label names the run it lies along. Here the runs are joined where they meet:

- at a **bend**, two runs end at the same point at right angles: one line turning a corner;
- at a **tee**, a run ends on the middle of another: a branch off a header;
- across a **symbol**: runs that end at the same valve or fitting (angle valves, reducers, strainers);
- across a **gap**: a run continues straight on after a short break (a line drawn interrupted).

Every labelled run is a source. Its number spreads freely round bends, and from a header down into
its branches at a cost, so each unlabelled run takes the nearest label. It never climbs from a
branch up into the header: a branch's number would then flow down into every sibling branch (on
700-02 a tank's top outline carried one nozzle's number to all the others). A branch with its own label keeps it; a run that
two different labels reach equally gets none rather than a guess. Closed shapes made of pipe-like
lines (equipment outlines, boxes, tables) are not pipes and are not crossed.
"""

from __future__ import annotations

import heapq
import math
from collections import defaultdict
from typing import Any

import numpy as np

PRODUCER = "network@0.1"
TOL = 0.8                 # pt: ends that meet
TEE_COST = 1.0            # header -> branch
MAX_COST = 3.0
VALVE_REACH = 2.0         # pt around a valve for pipes that meet it
GAP = 10.0                # pt: a straight break in one line


def _horizontal(p: list[float]) -> bool:
    return abs(p[3] - p[1]) < 0.1


def build_network(pipes: list[dict[str, Any]], symbols: list[list[float]] | None = None) -> dict[str, Any]:
    """Runs and how they meet: {"runs": {run: [pipe ids]}, "edges": [(run_a, run_b, kind)], "closed": set}.

    `symbols`: rects of valves and fittings; runs ending at the same one are joined."""
    if not pipes:
        return {"runs": {}, "edges": [], "closed": set()}
    arr = np.array([p["p"] for p in pipes], dtype=float)
    horiz = np.array([_horizontal(p["p"]) for p in pipes])
    run = [p["run"] for p in pipes]
    runs: dict[int, list[int]] = defaultdict(list)
    for i, r in enumerate(run):
        runs[r].append(i)

    lo_x, hi_x = np.minimum(arr[:, 0], arr[:, 2]), np.maximum(arr[:, 0], arr[:, 2])
    lo_y, hi_y = np.minimum(arr[:, 1], arr[:, 3]), np.maximum(arr[:, 1], arr[:, 3])
    edges: dict[tuple[int, int], str] = {}
    for i in range(len(pipes)):
        for ex, ey in ((arr[i, 0], arr[i, 1]), (arr[i, 2], arr[i, 3])):
            # perpendicular pieces only: parallel ones that touch are already one run
            cand = np.nonzero((horiz != horiz[i]) & (lo_x - TOL <= ex) & (ex <= hi_x + TOL)
                              & (lo_y - TOL <= ey) & (ey <= hi_y + TOL))[0]
            for j in cand:
                if run[i] == run[j]:
                    continue
                x0, y0, x1, y1 = arr[j]
                at_end = min(math.hypot(ex - x0, ey - y0), math.hypot(ex - x1, ey - y1)) <= TOL
                key = (run[i], run[j])
                if at_end:
                    if edges.get(key) != "tee":
                        edges[key] = edges[(run[j], run[i])] = "bend"
                else:
                    edges[key] = "tee"                          # run i branches off run j

    # straight breaks: a run's end, then the same line again a short way on
    ends = [(i, k) for i in range(len(pipes)) for k in (0, 2)]
    for i, k in ends:
        ex, ey = arr[i, k], arr[i, k + 1]
        ox, oy = arr[i, 2 - k], arr[i, 3 - k]                    # the piece's other end: the way it points
        dx, dy = np.sign(ex - ox), np.sign(ey - oy)
        for j in np.nonzero(horiz == horiz[i])[0]:
            if run[j] == run[i]:
                continue
            if horiz[i] and abs(arr[j, 1] - ey) > 0.3 or not horiz[i] and abs(arr[j, 0] - ex) > 0.3:
                continue
            for m in (0, 2):
                gap = (arr[j, m] - ex) * dx if horiz[i] else (arr[j, m + 1] - ey) * dy
                if 0.5 < gap <= GAP:
                    edges.setdefault((run[i], run[j]), "gap")
                    edges.setdefault((run[j], run[i]), "gap")
    # symbols: runs that end at the same valve or fitting
    for x0, y0, x1, y1 in symbols or []:
        box = (x0 - VALVE_REACH, y0 - VALVE_REACH, x1 + VALVE_REACH, y1 + VALVE_REACH)
        inside = [(box[0] <= arr[:, k]) & (arr[:, k] <= box[2]) & (box[1] <= arr[:, k + 1]) & (arr[:, k + 1] <= box[3])
                  for k in (0, 2)]
        touching = sorted({run[i] for i in np.nonzero(inside[0] ^ inside[1])[0]})
        if 2 <= len(touching) <= 4:
            for a in touching:
                for b in touching:
                    if a != b:
                        edges.setdefault((a, b), "symbol")

    # closed shapes: runs joined only by bends into a cycle (boxes, outlines, table cells)
    parent = {r: r for r in runs}

    def find(r: int) -> int:
        while parent[r] != r:
            parent[r] = parent[parent[r]]
            r = parent[r]
        return r

    bend_pairs = {tuple(sorted(k)) for k, v in edges.items() if v == "bend"}
    for a, b in bend_pairs:
        parent[find(a)] = find(b)
    nodes: dict[int, int] = defaultdict(int)
    links: dict[int, int] = defaultdict(int)
    for r in runs:
        nodes[find(r)] += 1
    for a, _b in bend_pairs:
        links[find(a)] += 1
    closed = {r for r in runs if links[find(r)] >= nodes[find(r)] >= 3}
    return {"runs": dict(runs), "edges": [(a, b, k) for (a, b), k in edges.items()], "closed": closed}


def spread_labels(net: dict[str, Any], seeds: dict[int, str]) -> dict[int, tuple[str | None, str]]:
    """Each run's line number and how it was found: label / bend / tee / ambiguous."""
    adj: dict[int, list[tuple[int, float, str]]] = defaultdict(list)
    for a, b, kind in net["edges"]:
        if a in net["closed"] or b in net["closed"]:
            continue
        if kind in ("bend", "gap", "symbol"):
            adj[a].append((b, 0.0, "bend"))
        else:                                        # a is the branch, b the header: downward only
            adj[b].append((a, TEE_COST, "tee"))
    best: dict[int, tuple[float, set[str], str]] = {}
    heap: list[tuple[float, int, str, str]] = []
    for r, label in seeds.items():
        if r in net["closed"]:
            continue
        best[r] = (0.0, {label}, "label")
        heapq.heappush(heap, (0.0, r, label, "label"))
    while heap:
        cost, r, label, how = heapq.heappop(heap)
        if label not in best[r][1] or cost > best[r][0]:
            continue
        for nxt, step, kind in adj[r]:
            c = cost + step
            if c > MAX_COST or nxt in seeds:
                continue
            via = how if kind == "bend" and how != "label" else kind
            cur = best.get(nxt)
            if cur is None or c < cur[0] - 1e-9:
                best[nxt] = (c, {label}, via)
                heapq.heappush(heap, (c, nxt, label, via))
            elif abs(c - cur[0]) <= 1e-9 and label not in cur[1]:
                cur[1].add(label)                    # reached as close by another line: ambiguous
    out: dict[int, tuple[str | None, str]] = {}
    for r, (_c, labels, how) in best.items():
        out[r] = (next(iter(labels)), how) if len(labels) == 1 else (None, "ambiguous")
    return out


def assign_lines(items: dict[str, Any]) -> dict[str, Any]:
    """Carry line numbers through the sheet's pipe network; update pipes and valves in `items`.

    Seeds are the runs a label lies along (`labelled_here`). Idempotent: running it again on its
    own output gives the same result.
    """
    pipes = items.get("pipes") or []
    symbols = [v["rect"] for v in items.get("valves") or []] + [f["rect"] for f in items.get("fittings") or []]
    net = build_network(pipes, symbols)
    seeds: dict[int, str] = {}
    for p in pipes:
        if p.get("labelled_here") and p.get("line_number"):
            seeds.setdefault(p["run"], p["line_number"])
    found = spread_labels(net, seeds)
    for p in pipes:
        num, how = found.get(p["run"], (None, "none"))
        p["line_number"], p["line_source"] = num, how
    run_line = {r: v for r, v in found.items()}

    arr = np.array([p["p"] for p in pipes], dtype=float) if pipes else np.zeros((0, 4))
    counts: dict[str, int] = defaultdict(int)
    for v in items.get("valves") or []:
        runs = {p["run"] for p in v.get("pipes") or []}
        if not runs and len(arr):                  # not joined to pipes in step 5: pipes that meet it
            x0, y0, x1, y1 = v["rect"]
            box = (x0 - VALVE_REACH, y0 - VALVE_REACH, x1 + VALVE_REACH, y1 + VALVE_REACH)
            inside = [(box[0] <= arr[:, k] ) & (arr[:, k] <= box[2]) & (box[1] <= arr[:, k + 1]) & (arr[:, k + 1] <= box[3])
                      for k in (0, 2)]
            runs = {pipes[i]["run"] for i in np.nonzero(inside[0] ^ inside[1])[0]}
        nums = {run_line[r][0] for r in runs if r in run_line and run_line[r][0]}
        hows = {run_line[r][1] for r in runs if r in run_line and run_line[r][0]}
        if len(nums) == 1:
            v["line_number"] = nums.pop()
            v["line_source"] = "label" if "label" in hows else ("bend" if "bend" in hows else "tee")
        else:
            v["line_number"] = None
            v["line_source"] = "conflict" if nums else "none"
        counts[v["line_source"]] += 1

    stats = items.setdefault("stats", {})
    stats["pipes_labelled"] = sum(1 for p in pipes if p["line_number"])
    stats["valves_on_line_number"] = sum(1 for v in items.get("valves") or [] if v.get("line_number"))
    stats["network"] = {"runs": len(net["runs"]), "bends": sum(1 for e in net["edges"] if e[2] == "bend") // 2,
                        "tees": sum(1 for e in net["edges"] if e[2] == "tee"),
                        "closed_runs": len(net["closed"]), "valve_sources": dict(counts)}
    items["network_producer"] = PRODUCER
    return items
