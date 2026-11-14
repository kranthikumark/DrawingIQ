"""Measure sheet extraction against a hand-checked reference sheet.

    uv run python -m drawingiq.evaluate --pdf-dir ~/Documents/legends \\
        --gold data/gold/700-02.json [--dict data/glyphs.json] [--rebuild]

Scores line numbers (step 3) and, when the reference lists them, instruments and
valves (step 5). The glyph dictionary is built from every PDF in --pdf-dir (cached
at --dict); the legend symbols are read from the legend PDF (cached at --legend).
Reference files hold client data, so they live under data/ (git-ignored).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

import pymupdf

from drawingiq.packs import load_template
from drawingiq.pipeline import geometry, symbols
from drawingiq.pipeline.glyphs import GlyphDictionary, page_runs
from drawingiq.pipeline.text_layer import SheetPage, build_dictionary, decode_sheet

ROMAN_RE = re.compile(r"-(I{1,3}|IV)-")


def _pages(pdf_dir: Path):
    for pdf in sorted(pdf_dir.glob("*.pdf")):
        doc = pymupdf.open(pdf)
        for i, page in enumerate(doc):
            yield SheetPage(f"{pdf.name}#{i}", page)


def score(found: set[str], gold: set[str]) -> dict[str, float | int | list[str]]:
    by_no_found = {c[-6:] for c in found}
    by_no_gold = {c[-6:] for c in gold}
    exact = found & gold
    return {
        "gold_labels": len(gold),
        "found_labels": len(found),
        "exact_labels": len(exact),
        "label_recall": round(len(exact) / len(gold), 4) if gold else 0.0,
        "label_precision": round(len(exact) / len(found), 4) if found else 0.0,
        "line_no_recall": round(len(by_no_found & by_no_gold) / len(by_no_gold), 4) if gold else 0.0,
        "roman_class_correct": round(
            sum(1 for c in exact if ROMAN_RE.search(c)) / max(1, sum(1 for c in gold if ROMAN_RE.search(c))), 4
        ),
        "missed": sorted(gold - found),
        "wrong": sorted(found - gold),
    }


def score_items(found: list[dict], gold: list[dict], key: str | None = None, tol: float = 8.0) -> dict:
    """Pair found items with reference items by position, nearest first; then compare `key` (the tag)."""
    pairs = sorted((math.dist(f["c"], g["c"]), i, j) for i, f in enumerate(found) for j, g in enumerate(gold)
                   if math.dist(f["c"], g["c"]) <= tol)
    used_f: set[int] = set()
    used_g: set[int] = set()
    matched: list[tuple[int, int]] = []
    for _d, i, j in pairs:
        if i not in used_f and j not in used_g:
            used_f.add(i)
            used_g.add(j)
            matched.append((i, j))
    out = {"gold": len(gold), "found": len(found), "matched": len(matched),
           "recall": round(len(matched) / len(gold), 4) if gold else 0.0,
           "precision": round(len(matched) / len(found), 4) if found else 0.0,
           "missed": [gold[j] for j in range(len(gold)) if j not in used_g],
           "extra": [found[i] for i in range(len(found)) if i not in used_f]}
    if key:
        same = [(i, j) for i, j in matched if found[i].get(key) == gold[j].get(key)]
        out[f"{key}_accuracy"] = round(len(same) / len(matched), 4) if matched else 0.0
        out[f"{key}_recall"] = round(len(same) / len(gold), 4) if gold else 0.0
        out[f"wrong_{key}"] = [(found[i].get(key), gold[j].get(key)) for i, j in matched
                               if found[i].get(key) != gold[j].get(key)]
    return out


def legend_templates(pdf_dir: Path, cache: Path) -> list[symbols.Template]:
    """Templates from the legend sheet: read it once (OCR, ~40 s) and cache the symbol boxes."""
    from drawingiq.pipeline.legend import read_legend
    from drawingiq.pipeline.probe import probe_page

    legend_pdf = next(p for p in sorted(pdf_dir.glob("*.pdf")) if "legend" in p.name.lower())
    doc = pymupdf.open(legend_pdf)
    if cache.exists():
        data = json.loads(cache.read_text())
    else:
        page_index = next(i for i, pg in enumerate(doc) if probe_page(pg).kind != "register")
        reading = read_legend(doc[page_index])
        data = {"page_index": page_index,
                "symbols": [{"name": s.name, "bbox": list(s.bbox)} for s in reading.symbols]}
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(data))
    return symbols.templates_from_legend(doc[data["page_index"]],
                                         [(str(i), s["name"], s["bbox"]) for i, s in enumerate(data["symbols"])])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf-dir", type=Path, required=True)
    ap.add_argument("--gold", type=Path, required=True)
    ap.add_argument("--dict", type=Path, default=Path("data/glyphs.json"))
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--max-ocr", type=int, default=6000)
    ap.add_argument("--legend", type=Path, default=Path("data/legend_symbols.json"))
    args = ap.parse_args(argv)

    gold = json.loads(args.gold.read_text())
    pack = load_template("kaneka")
    if args.rebuild or not args.dict.exists():
        d, _, report = build_dictionary(_pages(args.pdf_dir.expanduser()), max_ocr_calls=args.max_ocr)
        args.dict.parent.mkdir(parents=True, exist_ok=True)
        args.dict.write_text(json.dumps(d.to_json()))
        print("built:", json.dumps(report.__dict__), file=sys.stderr)
    else:
        d = GlyphDictionary.from_json(json.loads(args.dict.read_text()))

    page = pymupdf.open(args.pdf_dir.expanduser() / gold["source_file"])[gold["page_index"]]
    drawings = page.get_drawings()
    out, seqnos = decode_sheet(page_runs(page, drawings), d, pack)
    found = {ln["canonical"] for ln in out["line_numbers"]}
    result = {"sheet": gold["sheet"], **score(found, set(gold["line_numbers"])), "decode": out["stats"]}

    if "instruments" in gold or "valves" in gold:
        from drawingiq.pipeline.extract import extract_sheet, make_bubble_ocr

        templates = legend_templates(args.pdf_dir.expanduser(), args.legend)
        geo = geometry.extract(drawings, seqnos).to_json()
        orient = Counter(r["orientation"] for r in out["runs"]).most_common(1)[0][0]
        ext = extract_sheet(out, drawings, seqnos, templates, geo, ocr=make_bubble_ocr(page, orient))

        def centre(r: list[float]) -> list[float]:
            return [(r[0] + r[2]) / 2, (r[1] + r[3]) / 2]

        inst = score_items([{"tag": i["tag"], "c": centre(i["rect"])} for i in ext["instruments"]],
                           gold.get("instruments", []), key="tag")
        valves = score_items([{"c": centre(v["rect"]), "tag": (v.get("tag") or {}).get("text")}
                              for v in ext["valves"]], gold.get("valves", []))
        result["instruments"] = inst
        result["valves"] = valves
        result["extraction"] = ext["stats"]
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
