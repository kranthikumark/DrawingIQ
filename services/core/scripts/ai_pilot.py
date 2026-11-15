"""Pilot: can a vision model read what the pipeline reads, on the hand-checked sheet 700-02?

Four tasks on crops of one drawing, each scored against the reference and set beside the pipeline:
instrument bubble tags, line-number labels, valve tags, and off-sheet connector direction.

    uv run python scripts/ai_pilot.py            # dry run: makes the crops, sends nothing
    uv run python scripts/ai_pilot.py --run      # sends the crops to the default AI model

Sending goes through drawingiq.ai.store.ask, so the "send drawing data" switch in Settings and the
contributor-model guard apply. Crops, answers and the report go to data/out/ai_pilot/ (git-ignored).
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageFilter

from drawingiq.db import SessionLocal
from drawingiq.models import Sheet
from drawingiq.worker import tasks

SHEET = "KMS-PR-PID-700-02-001"
OUT = Path("data/out/ai_pilot")
DPI = 400

CONTEXT = """You are reading a crop of a process and instrumentation diagram (P&ID) from a chemical plant.
Conventions on these drawings:
- Instrument bubbles are circles; the top half holds ISA-5.1 letters (e.g. PIC, TI, LT, PG, FS, UYC, XIA),
  the bottom half the loop number (e.g. 1711, 1711A, 1711-2). The full tag is LETTERS-LOOP, e.g. PIC-1711.
- Line numbers read FLUID-SIZE-MATERIAL-TEMPCLASS[-INSULATION+THICKNESS]-LINENO, e.g. RW-2"-A1-IV-C30-702032.
  Sizes use inches with a double quote, e.g. 1.1/2" (one and a half inch), 3/4". Temperature classes are Roman I-IV.
- Valve tags read SIZE-TYPE-SPEC[-EXTRA], e.g. 1"-VB-D, 3"-VB-D-CSO, 2"-VC-D.
- Off-sheet connectors are boxes (a pentagon) around another drawing's number, e.g. KMS-PR-PID-600-07-2.
  One end is square, the other pointed. If the pipe joins the POINTED end, flow comes IN to this sheet from
  that drawing; if the pipe joins the SQUARE end, flow goes OUT to that drawing.
Answer with one JSON object only, no other text."""


@dataclass
class Task:
    id: str
    kind: str
    rect: list[float]
    prompt: str
    expected: Any
    pipeline: Any
    rotate: int = 0
    png: bytes = b""
    answer: dict[str, Any] = field(default_factory=dict)
    raw: str = ""
    error: str = ""
    seconds: float = 0.0


def norm(s: Any) -> str:
    s = str(s or "").upper()
    s = s.replace("″", '"').replace("“", '"').replace("”", '"').replace("''", '"').replace("’’", '"')
    s = re.sub(r"\s+", "", s)
    return re.sub(r"(\d)\.(\d/\d)", r"\1\2", s)       # 1.1/2" (house style) == 1 1/2" (as drawn)


def fix_ref(s: Any) -> Any:
    """The reference copied two pipeline misreads, corrected here after checking the crops by eye:
    the valve spec letter D read as zero (VB-0, CS0) and T-1711, corrected to TI-1711 in Step 6 review."""
    if not isinstance(s, str):
        return s
    s = re.sub(r"-0(?=-|$)", "-D", s).replace("CS0", "CSO")
    return {"T-1711": "TI-1711"}.get(s, s)


def crop(page: pymupdf.Page, rect: list[float], rotate: int) -> bytes:
    r = pymupdf.Rect(rect) & page.rect
    pix = page.get_pixmap(dpi=DPI, clip=r, colorspace=pymupdf.csGRAY)
    # thicken the hairlines (as the sheet viewer does) so they survive the shrink to 768 px
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples).filter(ImageFilter.MinFilter(3))
    if rotate:
        img = img.rotate(rotate, expand=True, fillcolor=255)
    img.thumbnail((768, 768))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def build() -> tuple[list[Task], pymupdf.Page]:
    gold = json.loads(Path("data/gold/700-02.json").read_text())
    with SessionLocal() as s:
        sh = s.query(Sheet).filter(Sheet.drawing_no == SHEET).one()
        items = tasks.load_json(tasks.sheet_json_key(sh, "items"))
        text = tasks.load_json(tasks.sheet_json_key(sh, "text"))
        conns = tasks.load_json(tasks.sheet_json_key(sh, "connectors"))["connectors"]
        page = tasks.open_pdf(sh.file)[sh.page_index]
    page.set_rotation(0)
    out: list[Task] = []

    def near(c: list[float], rects: list[tuple[list[float], Any]]) -> Any:
        cx, cy = c
        best = min(rects, key=lambda r: abs((r[0][0] + r[0][2]) / 2 - cx) + abs((r[0][1] + r[0][3]) / 2 - cy), default=None)
        return best[1] if best else None

    # 1. instrument bubbles: the reference tag; the pipeline's reading of the bubble nearest the centre
    pipe_inst = [(i["rect"], i["tag"]) for i in items["instruments"]]
    for k, g in enumerate(gold["instruments"]):
        x, y = g["c"]
        out.append(Task(f"inst-{k}", "instrument", [x - 14, y - 14, x + 14, y + 14],
                        'Read the instrument tag in the bubble at the centre of this image. '
                        'Reply {"letters": "...", "loop": "...", "tag": "LETTERS-LOOP"}.',
                        g["tag"], near(g["c"], pipe_inst)))

    # 2. line-number labels: each label the pipeline read whose canonical is in the reference
    golden = {norm(x) for x in gold["line_numbers"]}
    runs = text["runs"]
    for k, ln in enumerate(items["line_numbers"]):
        if norm(ln["canonical"]) not in golden:
            continue
        # reading direction: the text run that holds this label
        lx = (ln["rect"][0] + ln["rect"][2]) / 2
        ly = (ln["rect"][1] + ln["rect"][3]) / 2
        holder = next((r for r in runs if r["rect"][0] - 1 <= lx <= r["rect"][2] + 1
                       and r["rect"][1] - 1 <= ly <= r["rect"][3] + 1), None)
        o = holder["orientation"] if holder else "h"
        x0, y0, x1, y1 = ln["rect"]
        out.append(Task(f"line-{k}", "line_number", [x0 - 3, y0 - 3, x1 + 3, y1 + 3],
                        'Read the line number written in this image exactly as drawn. Reply {"text": "..."}.',
                        ln["canonical"], ln["canonical"], rotate={"cw": 90, "ccw": -90}.get(o, 0)))

    # 3. valve tags: valves the reference gives a tag; the pipeline's tag on the valve nearest the centre
    pipe_valves = [(v["rect"], (v.get("tag") or {}).get("text")) for v in items["valves"]]
    for k, g in enumerate(v for v in gold["valves"] if v.get("tag")):
        x, y = g["c"]
        out.append(Task(f"valve-{k}", "valve", [x - 32, y - 32, x + 32, y + 32],
                        'There is a valve at the centre of this image. Read its valve tag (the size-type-spec text '
                        'written next to it). Reply {"tag": "..."} or {"tag": null} if none belongs to it.',
                        g["tag"], near(g["c"], pipe_valves)))

    # 4. connectors: reference = the pipeline's 32 directions, checked by eye on 700-02
    for k, c in enumerate(conns):
        x0, y0, x1, y1 = c["rect"]
        out.append(Task(f"conn-{k}", "connector", [x0 - 40, y0 - 14, x1 + 40, y1 + 14],
                        'Find the off-sheet connector box nearest the centre of this image. Reply '
                        '{"drawing_number": "...", "flow": "in" or "out" or "unclear"}.',
                        {"target": c["target"], "direction": c["direction"]},
                        {"target": c["target"], "direction": c["direction"]}))
    for t in out:
        t.png = crop(page, t.rect, t.rotate)
    return out, page


def parse(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


def score(t: Task) -> tuple[bool | None, bool | None]:
    """(model right?, pipeline right?)"""
    a = t.answer
    exp = fix_ref(t.expected)
    if t.kind == "instrument":
        got = a.get("tag") or (f'{a.get("letters", "")}-{a.get("loop", "")}' if a.get("letters") else "")
        return bool(got) and norm(got) == norm(exp), norm(t.pipeline) == norm(exp)
    if t.kind == "line_number":
        return norm(a.get("text")) == norm(exp), True
    if t.kind == "valve":
        return bool(a.get("tag")) and norm(a.get("tag")) == norm(exp), norm(t.pipeline) == norm(exp)
    if t.kind == "connector":
        dn = re.search(r"(\d{3})-(\d{2})(?:-(\d{1,3}))?", str(a.get("drawing_number") or ""))
        got = f"KMS-PR-PID-{dn.group(1)}-{dn.group(2)}-{(dn.group(3) or '1').zfill(3)}" if dn else ""
        return (got == t.expected["target"] and a.get("flow") == t.expected["direction"]), True
    return None, None


def run(ts: list[Task], workers: int) -> None:
    from drawingiq.ai import store

    def one(t: Task) -> None:
        start = time.time()
        with SessionLocal() as s:
            try:
                r = store.ask(s, f"{CONTEXT}\n\n{t.prompt}", image_png=t.png)
                t.raw = r["answer"]
                t.answer = parse(t.raw)
            except Exception as exc:  # noqa: BLE001 — record and go on
                t.error = str(exc)
        t.seconds = time.time() - start

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, ts))


def report(ts: list[Task], model: str, elapsed: float) -> str:
    kinds = ["instrument", "line_number", "valve", "connector"]
    names = {"instrument": "Instrument bubble tags", "line_number": "Line-number labels",
             "valve": "Valve tags", "connector": "Connector drawing + direction"}
    lines = [f"# AI pilot on {SHEET}", "", f"Model: {model} · {len(ts)} crops · {elapsed:.0f} s", "",
             "| Task | Crops | Model right | Pipeline right | Errors |", "|---|---|---|---|---|"]
    for k in kinds:
        sub = [t for t in ts if t.kind == k]
        res = [score(t) for t in sub if not t.error]
        m = sum(1 for r in res if r[0])
        p = sum(1 for t in sub if score(t)[1])
        lines.append(f"| {names[k]} | {len(sub)} | {m}/{len(sub)} | {p}/{len(sub)} | {sum(1 for t in sub if t.error)} |")
    lines += ["", "## Where the model was wrong", ""]
    for t in ts:
        ok, _ = score(t)
        if t.error or not ok:
            exp = t.expected if not isinstance(t.expected, dict) else f"{t.expected['target'][11:]} {t.expected['direction']}"
            lines.append(f"- `{t.id}` expected `{exp}`; model said `{t.error or json.dumps(t.answer) or t.raw[:120]}`")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true", help="send the crops to the default model")
    ap.add_argument("--limit", type=int, default=0, help="only the first N crops of each task")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--rescore", action="store_true", help="score the saved answers again; sends nothing")
    args = ap.parse_args()

    if args.rescore:
        rows = [json.loads(x) for x in (OUT / "answers.jsonl").read_text().splitlines() if x]
        ts = [Task(r["id"], r["kind"], [], "", r["expected"], r["pipeline"], answer=r["answer"], raw=r["raw"],
                   error=r["error"], seconds=r["seconds"]) for r in rows]
        md = report(ts, (OUT / "report.md").read_text().split("Model: ")[1].split(" · ")[0],
                    sum(t.seconds for t in ts) / max(args.workers, 1))
        (OUT / "report.md").write_text(md)
        print(md.split("## Where")[0])
        return

    ts, _page = build()
    if args.limit:
        by: dict[str, list[Task]] = {}
        for t in ts:
            by.setdefault(t.kind, []).append(t)
        ts = [t for v in by.values() for t in v[: args.limit]]
    (OUT / "crops").mkdir(parents=True, exist_ok=True)
    for t in ts:
        (OUT / "crops" / f"{t.id}.png").write_bytes(t.png)
    px = sum(Image.open(io.BytesIO(t.png)).size[0] * Image.open(io.BytesIO(t.png)).size[1] for t in ts)
    est_in = px / 750 + len(ts) * 450
    print(f"{len(ts)} crops: " + ", ".join(f"{k} {sum(1 for t in ts if t.kind == k)}"
                                          for k in ("instrument", "line_number", "valve", "connector")))
    print(f"about {est_in / 1e6:.2f}M input tokens; crops saved to {OUT / 'crops'}")
    if not args.run:
        print("dry run: nothing sent. Add --run to send them to the default model.")
        return

    from drawingiq.ai import store
    from drawingiq.ai.providers import PROVIDERS

    with SessionLocal() as s:
        d = store.default_provider(s)
        if d is None:
            sys.exit("no default model set")
        model = f"{PROVIDERS[d.provider].label} {d.model or PROVIDERS[d.provider].default_model}"
    start = time.time()
    run(ts, args.workers)
    elapsed = time.time() - start
    with open(OUT / "answers.jsonl", "w") as f:
        for t in ts:
            f.write(json.dumps({"id": t.id, "kind": t.kind, "expected": t.expected, "pipeline": t.pipeline,
                                "answer": t.answer, "raw": t.raw, "error": t.error, "seconds": round(t.seconds, 2),
                                "model_right": score(t)[0]}) + "\n")
    md = report(ts, model, elapsed)
    (OUT / "report.md").write_text(md)
    print(md)


if __name__ == "__main__":
    main()
