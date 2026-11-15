"""Background jobs. Plain sync functions so they run the same inline or under Arq.

ingest_file       one per uploaded PDF: creates a Sheet row per page, then a job per sheet
process_sheet     one per page: probe + classify, read drawing number, parse register pages
build_text_layer  one per project: glyph dictionary, then decoded text + geometry per sheet
extract_legend    one per project: symbols and code tables from the legend sheets (rulebook)
extract_sheets    one per project: instruments, valves, tags and links on every drawing (step 5)
build_graph       one per project: connectors paired across sheets, lines, loops, QA (step 7)
build_document    one per project: the project document (step 8) and the Excel registers (step 9)
"""

import hashlib
import json
import logging
import uuid
from collections import defaultdict

import pymupdf
from sqlalchemy import delete, select

from drawingiq.db import SessionLocal
from drawingiq.models import (
    FileRole,
    Node,
    PageKind,
    Project,
    RegisterEntry,
    ReviewState,
    Sheet,
    SheetStatus,
    Source,
    SourceFile,
    SymbolClass,
    SymbolState,
)
from drawingiq.pipeline import geometry, rulebook
from drawingiq.pipeline.drawing_no import series_of, unit_series_of
from drawingiq.pipeline.glyphs import GlyphDictionary, page_runs
from drawingiq.pipeline.probe import probe_page
from drawingiq.pipeline.register import parse_register_page
from drawingiq.pipeline.text_layer import SheetPage, build_dictionary, decode_sheet
from drawingiq.storage import get_storage

log = logging.getLogger(__name__)


def open_pdf(file: SourceFile) -> pymupdf.Document:
    return pymupdf.open(stream=get_storage().get(file.storage_key), filetype="pdf")


def ingest_file(file_id: uuid.UUID) -> list[uuid.UUID]:
    with SessionLocal() as s:
        f = s.get(SourceFile, file_id)
        if f is None:
            raise ValueError(f"file {file_id} not found")
        doc = open_pdf(f)
        f.page_count = doc.page_count
        f.meta = {k: v for k, v in (doc.metadata or {}).items() if v}
        sheets = [
            Sheet(project_id=f.project_id, file_id=f.id, page_index=i) for i in range(doc.page_count)
        ]
        s.add_all(sheets)
        s.commit()
        return [sh.id for sh in sheets]


def process_sheet(sheet_id: uuid.UUID) -> None:
    with SessionLocal() as s:
        sheet = s.get(Sheet, sheet_id)
        if sheet is None:
            raise ValueError(f"sheet {sheet_id} not found")
        sheet.status = SheetStatus.processing
        s.commit()
        try:
            page = open_pdf(sheet.file)[sheet.page_index]
            probe = probe_page(page)
            sheet.kind = probe.kind
            sheet.probe = probe.to_json()
            sheet.drawing_no = probe.drawing_no
            if probe.drawing_no:
                sheet.series = series_of(probe.drawing_no)
                sheet.unit_series = unit_series_of(probe.drawing_no)
                entry = s.scalar(
                    select(RegisterEntry).where(
                        RegisterEntry.project_id == sheet.project_id,
                        RegisterEntry.drawing_no == probe.drawing_no,
                    )
                )
                if entry:
                    sheet.title = entry.description
            if probe.kind == PageKind.register:
                _store_register(s, sheet, page)
            sheet.status = SheetStatus.done
            sheet.error = None
        except Exception as exc:  # a failed sheet must not block the others
            log.exception("sheet %s failed", sheet_id)
            sheet.status = SheetStatus.failed
            sheet.error = f"{type(exc).__name__}: {exc}"
        s.commit()


def _store_register(s, sheet: Sheet, page: pymupdf.Page) -> None:
    rows = parse_register_page(page)
    s.execute(delete(RegisterEntry).where(RegisterEntry.project_id == sheet.project_id))
    s.add_all(
        RegisterEntry(
            project_id=sheet.project_id, row_no=r.row_no, drawing_no=r.drawing_no,
            description=r.description, variant=r.variant, remarks=r.remarks,
        )
        for r in rows
    )
    s.flush()
    # Back-fill titles of sheets that were processed before the register.
    by_no = {r.drawing_no: r.description for r in rows}
    for other in s.scalars(select(Sheet).where(Sheet.project_id == sheet.project_id)):
        if other.drawing_no in by_no and not other.title:
            other.title = by_no[other.drawing_no]


# ---------------------------------------------------------------- text layer (Step 3)

TEXT_KINDS = {PageKind.vector_outlined, PageKind.vector_text}


def glyphs_key(project_id: uuid.UUID) -> str:
    return f"projects/{project_id}/glyphs.json"


def sheet_json_key(sheet: Sheet, name: str) -> str:
    return f"projects/{sheet.project_id}/sheets/{sheet.id}/{name}.json"


def load_json(key: str) -> dict | None:
    raw = get_storage().get_optional(key)
    return json.loads(raw) if raw else None


def save_json(key: str, data: dict) -> None:
    get_storage().put(key, json.dumps(data, separators=(",", ":")).encode(), "application/json")


_dict_cache: dict[uuid.UUID, tuple[str, GlyphDictionary]] = {}


def load_dictionary(project_id: uuid.UUID) -> GlyphDictionary | None:
    """The project's glyph dictionary, parsed once per content version and cached."""
    raw = get_storage().get_optional(glyphs_key(project_id))
    if not raw:
        return None
    digest = hashlib.blake2b(raw, digest_size=16).hexdigest()
    hit = _dict_cache.get(project_id)
    if hit and hit[0] == digest:
        return hit[1]
    d = GlyphDictionary.from_json(json.loads(raw))
    _dict_cache[project_id] = (digest, d)
    return d


def _text_sheets(s, project_id: uuid.UUID) -> list[Sheet]:
    return list(s.scalars(
        select(Sheet).where(Sheet.project_id == project_id, Sheet.kind.in_(TEXT_KINDS))
        .order_by(Sheet.file_id, Sheet.page_index)
    ))


def _set_text_status(project_id: uuid.UUID, status: str, report: dict | None = None) -> None:
    with SessionLocal() as s:
        p = s.get(Project, project_id)
        p.text_status = status
        if report is not None:
            p.text_report = report
        s.commit()


def build_text_layer(project_id: uuid.UUID, rebuild: bool = True) -> None:
    """Build (or reuse) the project's glyph dictionary, then decode every sheet.

    rebuild=True: cluster all sheets and label by OCR (keeps engineer labels).
    rebuild=False: reuse the saved dictionary, only re-decode (after label edits).
    """
    _set_text_status(project_id, "building" if rebuild else "decoding")
    try:
        with SessionLocal() as s:
            project = s.get(Project, project_id)
            pack = project.pack
            sheets = _text_sheets(s, project_id)
            docs: dict[uuid.UUID, pymupdf.Document] = {}
            pages = []
            for sh in sheets:
                if sh.file_id not in docs:
                    docs[sh.file_id] = open_pdf(sh.file)
                pages.append(SheetPage(str(sh.id), docs[sh.file_id][sh.page_index]))

            existing = load_dictionary(project_id)
            report: dict = {}
            if rebuild or existing is None:
                d, runs_by_ref, build = build_dictionary(pages, existing=existing)
                save_json(glyphs_key(project_id), d.to_json())
                report = {"build": build.__dict__}
            else:
                d, runs_by_ref = existing, {sp.ref: page_runs(sp.page) for sp in pages}

            totals: dict[str, int] = defaultdict(int)
            for sh, sp in zip(sheets, pages):
                text, seqnos = decode_sheet(runs_by_ref[sp.ref], d, pack)
                geo = geometry.extract(sp.page.get_drawings(), seqnos)
                save_json(sheet_json_key(sh, "text"), text)
                save_json(sheet_json_key(sh, "textseq"), {"seqnos": sorted(seqnos)})
                save_json(sheet_json_key(sh, "geometry"), geo.to_json())
                sh.text_stats = {**text["stats"], "geometry": geo.stats()}
                for k, v in text["stats"].items():
                    totals[k] += v
            report.update({"dictionary": d.stats(), "sheets": len(sheets), "totals": dict(totals)})
            s.commit()
        refresh_observed(project_id)
        _set_text_status(project_id, "done", report)
    except Exception as exc:
        log.exception("text layer failed for project %s", project_id)
        _set_text_status(project_id, "failed", {"error": f"{type(exc).__name__}: {exc}"})
        raise


# ---------------------------------------------------------------- legend / rulebook (Step 4)

LEGEND_KINDS = {PageKind.vector_outlined, PageKind.vector_text, PageKind.scanned}


def legend_key(sheet: Sheet) -> str:
    return sheet_json_key(sheet, "legend")


def observed_key(project_id: uuid.UUID) -> str:
    return f"projects/{project_id}/observed.json"


def legend_sheets(s, project_id: uuid.UUID) -> list[Sheet]:
    return list(s.scalars(
        select(Sheet).join(SourceFile, Sheet.file_id == SourceFile.id)
        .where(Sheet.project_id == project_id, SourceFile.role == FileRole.legend, Sheet.kind.in_(LEGEND_KINDS))
        .order_by(Sheet.file_id, Sheet.page_index)
    ))


def legend_readings(s, project_id: uuid.UUID) -> list[dict]:
    out = []
    for sh in legend_sheets(s, project_id):
        data = load_json(legend_key(sh))
        if data:
            out.append({"sheet_id": str(sh.id), "legend": data})
    return out


def refresh_observed(project_id: uuid.UUID) -> dict:
    """Codes the decoded drawings use (valve specs, tag prefixes, undefined line-number codes)."""
    with SessionLocal() as s:
        items = []
        for sh in _text_sheets(s, project_id):
            text = load_json(sheet_json_key(sh, "text"))
            if text and sh.file.role == FileRole.drawings:
                items.append((str(sh.id), sh.drawing_no, text))
    data = rulebook.observe(items)
    save_json(observed_key(project_id), data)
    return data


def _iou(a: list[float], b: list[float], pad: float = 0.5) -> float:
    """Overlap of two boxes, padded so a zero-height line symbol still overlaps itself."""
    a = [a[0] - pad, a[1] - pad, a[2] + pad, a[3] + pad]
    b = [b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad]
    ox = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    oy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ox * oy
    area = lambda r: max(r[2] - r[0], 0.1) * max(r[3] - r[1], 0.1)
    return inter / (area(a) + area(b) - inter) if inter else 0.0


def _pack_symbol(name: str, pack: dict | None) -> tuple[str | None, str | None]:
    """The pack's own name and category for a symbol read from the legend, when one is close."""
    best, best_sim = (None, None), 0.0
    for category, names in ((pack or {}).get("symbols") or {}).items():
        for n in names:
            sim = rulebook.similar(name, n)
            if sim > best_sim:
                best, best_sim = (n, category), sim
    return best if best_sim >= 0.75 else (None, None)


def _set_legend_status(project_id: uuid.UUID, status: str, report: dict | None = None) -> None:
    with SessionLocal() as s:
        p = s.get(Project, project_id)
        p.legend_status = status
        if report is not None:
            p.legend_report = report
        s.commit()


def extract_legend(project_id: uuid.UUID) -> None:
    """Read every legend sheet; keep the engineer's earlier decisions on symbols read again."""
    from drawingiq.pipeline.legend import PRODUCER as LEGEND_PRODUCER
    from drawingiq.pipeline.legend import read_legend
    from drawingiq.pipeline.legend_text import words_of

    _set_legend_status(project_id, "running")
    try:
        with SessionLocal() as s:
            project = s.get(Project, project_id)
            sheets = legend_sheets(s, project_id)
            docs: dict[uuid.UUID, pymupdf.Document] = {}
            readings = []
            for sh in sheets:
                if sh.file_id not in docs:
                    docs[sh.file_id] = open_pdf(sh.file)
                page = docs[sh.file_id][sh.page_index]
                result = read_legend(page, vocab_extra=words_of(project.pack or {}))
                data = result.to_json()
                save_json(legend_key(sh), data)
                readings.append({"sheet_id": str(sh.id), "legend": data, "sheet": sh})

            existing = list(s.scalars(select(SymbolClass).where(SymbolClass.project_id == project_id)))
            kept: set[uuid.UUID] = set()
            order = 0
            for r in readings:
                for sym in r["legend"]["symbols"]:
                    order += 1
                    # an engineer's decision wins over an older proposal for the same spot
                    same = [e for e in existing if e.id not in kept and e.sheet_id == r["sheet"].id
                            and _iou(e.bbox, sym["bbox"]) > 0.6]
                    match = min(same, key=lambda e: (e.state == SymbolState.proposed, -_iou(e.bbox, sym["bbox"])),
                                default=None)
                    pack_name, category = _pack_symbol(sym["name"], project.pack)
                    if match is None:
                        match = SymbolClass(project_id=project_id, sheet_id=r["sheet"].id,
                                            name=pack_name or sym["name"], category=category,
                                            pack_name=pack_name, state=SymbolState.proposed)
                        s.add(match)
                    elif match.state == SymbolState.proposed:
                        match.name, match.category, match.pack_name = pack_name or sym["name"], category, pack_name
                    match.legend_text = sym["name"][:300]
                    match.section = sym.get("section")
                    match.bbox = sym["bbox"]
                    match.signature = sym["signature"]
                    match.tags = sym.get("tags") or []
                    match.order_no = order
                    match.producer = LEGEND_PRODUCER
                    s.flush()
                    kept.add(match.id)
            for e in existing:
                if e.id not in kept and e.state == SymbolState.proposed:
                    s.delete(e)

            plain = [{"sheet_id": r["sheet_id"], "legend": r["legend"]} for r in readings]
            if project.pack is None and plain:
                project.pack = rulebook.pack_from_legend(plain, name=project.name)
            s.commit()
            observed = refresh_observed(project_id)
            rec = rulebook.reconcile(dict(project.pack or {}), plain, observed)
            report = {
                "sheets": len(sheets),
                "symbols": sum(len(r["legend"]["symbols"]) for r in readings),
                "tables": sum(len(r["legend"]["tables"]) for r in readings),
                "codes": sum(len(t["entries"]) for r in readings for t in r["legend"]["tables"]),
                "summary": rec["summary"],
            }
        _set_legend_status(project_id, "done", report)
    except Exception as exc:
        log.exception("legend extraction failed for project %s", project_id)
        _set_legend_status(project_id, "failed", {"error": f"{type(exc).__name__}: {exc}"})
        raise


# ---------------------------------------------------------------- sheet extraction (Step 5)

AUTO_CONFIDENCE = 0.9        # items at or above this are accepted without review


def _set_extract_status(project_id: uuid.UUID, status: str, report: dict | None = None) -> None:
    with SessionLocal() as s:
        p = s.get(Project, project_id)
        p.extract_status = status
        if report is not None:
            p.extract_report = report
        s.commit()


def project_templates(s, project_id: uuid.UUID) -> list:
    """Templates for every legend symbol the engineer has not rejected."""
    from drawingiq.pipeline.symbols import templates_from_legend

    by_sheet: dict[uuid.UUID, list[SymbolClass]] = defaultdict(list)
    for sym in s.scalars(select(SymbolClass).where(SymbolClass.project_id == project_id,
                                                   SymbolClass.state != SymbolState.rejected)):
        if sym.sheet_id:
            by_sheet[sym.sheet_id].append(sym)
    out = []
    for sheet_id, syms in by_sheet.items():
        sh = s.get(Sheet, sheet_id)
        page = open_pdf(sh.file)[sh.page_index]
        out += templates_from_legend(page, [(str(x.id), x.name, x.bbox) for x in syms])
    return out


def valve_confidence(v: dict) -> float:
    """A close legend match with its tag beside it is reliable; a tag-only find or a loose match is not."""
    if v.get("source") == "tag":
        return 0.5
    score = v.get("score") if v.get("score") is not None else 1.0
    shape = 0.97 if score <= 0.05 else 0.9 if score <= 0.08 else 0.7
    return shape if v.get("tag") else min(shape, 0.9)


def _nodes(sheet: Sheet, items: dict) -> list[Node]:
    def node(type_: str, key: str | None, attrs: dict, rect, source: Source, conf: float) -> Node:
        return Node(project_id=sheet.project_id, sheet_id=sheet.id, type=type_, key=key, attrs=attrs,
                    bbox=[round(v, 2) for v in rect] if rect else None, source=source, confidence=round(conf, 3),
                    review_state=ReviewState.auto if conf >= AUTO_CONFIDENCE else ReviewState.needs_review,
                    producer=items["producer"])

    out = []
    for i in items["instruments"]:
        # a stroke-read tag with a loop number inside a closed frame is reliable; OCR reads get a look
        conf = i["confidence"]
        if i["source"] != "ocr" and i.get("loop") and conf >= 0.6:
            conf = max(conf, 0.92)
        out.append(node("Instrument", i["tag"], {k: i[k] for k in ("letters", "loop", "location", "frame")},
                        i["rect"], Source.ocr if i["source"] == "ocr" else Source.glyph, conf))
    for v in items["valves"]:
        tag = v.get("tag") or {}
        attrs = {"symbol": v["name"], "symbol_key": v.get("key"), "size": tag.get("size"), "type": tag.get("type"),
                 "spec": tag.get("spec"), "extra": tag.get("extra"), "line_number": v.get("line_number"),
                 "rotation": v.get("rotation"), "review": v.get("review")}
        conf = valve_confidence(v)
        out.append(node("Valve", tag.get("text"), attrs, v["rect"], Source.geometry, conf))
    for f in items["fittings"]:
        out.append(node("Fitting", None, {"symbol": f["name"], "symbol_key": f.get("key")}, f["rect"],
                        Source.geometry, f.get("confidence") or 0.0))
    for e in items["equipment"]:
        out.append(node("Equipment", e["tag"], {"prefix": e["prefix"]}, e["rect"], Source.glyph, e["confidence"]))
    for ln in items["line_numbers"]:
        # every field checked against the legend and nothing repaired: as good as the reference sheet showed
        clean = not ln.get("issues") and not ln.get("corrections")
        conf = max(ln.get("confidence", 0.0), 0.92) if clean else min(ln.get("confidence", 0.0), 0.5)
        out.append(node("LineNumber", ln["canonical"], {k: ln.get(k) for k in (
            "fluid", "size", "material", "temp_class", "insulation", "insulation_mm", "line_no", "issues",
            "corrections")}, ln.get("rect"), Source.glyph, conf))
    for r in items["references"]:
        out.append(node("OffPageReference", r["drawing_no"], {"text": r["text"]}, r["rect"], Source.glyph, 0.95))
    return out


def extract_sheets(project_id: uuid.UUID) -> None:
    """Find instruments, valves, fittings and tags on every drawing sheet; link tags to symbols."""
    from collections import Counter

    from drawingiq.pipeline.extract import PRODUCER, extract_sheet, make_bubble_ocr

    _set_extract_status(project_id, "running")
    try:
        with SessionLocal() as s:
            project = s.get(Project, project_id)
            templates = project_templates(s, project_id)
            valve_names = {k: v for k, v in ((project.pack or {}).get("codes", {}).get("valve_spec") or {}).items() if v}
            d = load_dictionary(project_id)
            sheets = [sh for sh in _text_sheets(s, project_id) if sh.file.role == FileRole.drawings]
            docs: dict[uuid.UUID, pymupdf.Document] = {}
            totals: Counter[str] = Counter()
            for sh in sheets:
                text = load_json(sheet_json_key(sh, "text"))
                geo = load_json(sheet_json_key(sh, "geometry"))
                if text is None or geo is None:
                    continue
                if sh.file_id not in docs:
                    docs[sh.file_id] = open_pdf(sh.file)
                page = docs[sh.file_id][sh.page_index]
                drawings = page.get_drawings()
                seq = load_json(sheet_json_key(sh, "textseq"))
                if seq is None and d is not None:
                    _, seqnos = decode_sheet(page_runs(page, drawings), d, project.pack)
                    save_json(sheet_json_key(sh, "textseq"), {"seqnos": sorted(seqnos)})
                else:
                    seqnos = set((seq or {}).get("seqnos", []))
                orient = Counter(r["orientation"] for r in text.get("runs", [])).most_common(1)
                items = extract_sheet(text, drawings, set(seqnos), templates, geo,
                                      ocr=make_bubble_ocr(page, orient[0][0] if orient else "h"),
                                      valve_names=valve_names)
                save_json(sheet_json_key(sh, "items"), items)
                sh.extract_stats = items["stats"]
                s.execute(delete(Node).where(Node.sheet_id == sh.id, Node.producer == PRODUCER,
                                             Node.review_state.in_([ReviewState.auto, ReviewState.needs_review])))
                reviewed = list(s.scalars(select(Node).where(Node.sheet_id == sh.id)))
                s.add_all(n for n in _nodes(sh, items) if not any(
                    r.type == n.type and r.bbox and n.bbox and _iou(r.bbox, n.bbox) > 0.4 for r in reviewed))
                s.commit()
                totals.update(items["stats"])
            report = {"sheets": len(sheets), "templates": len(templates), "totals": dict(totals)}
        _set_extract_status(project_id, "done", report)
    except Exception as exc:
        log.exception("sheet extraction failed for project %s", project_id)
        _set_extract_status(project_id, "failed", {"error": f"{type(exc).__name__}: {exc}"})
        raise


# ---------------------------------------------------------------- step 7: cross-sheet graph

def graph_key(project_id: uuid.UUID) -> str:
    return f"projects/{project_id}/graph.json"


def _set_graph_status(project_id: uuid.UUID, status: str, report: dict | None = None) -> None:
    with SessionLocal() as s:
        p = s.get(Project, project_id)
        p.graph_status = status
        if report is not None:
            p.graph_report = report
        s.commit()


def _live(s, project_id: uuid.UUID, type_: str) -> list[Node]:
    return list(s.scalars(select(Node).where(Node.project_id == project_id, Node.type == type_,
                                             Node.review_state != ReviewState.rejected)))


def _update_valve_lines(s, sh: Sheet, items: dict) -> int:
    """Copy each valve's line number and tag text onto its node; valves an engineer corrected are left as they are."""
    by_box = {tuple(round(x, 2) for x in v["rect"]): v for v in items.get("valves") or []}
    n = 0
    for node in s.scalars(select(Node).where(Node.sheet_id == sh.id, Node.type == "Valve",
                                             Node.review_state != ReviewState.corrected)):
        v = by_box.get(tuple(node.bbox or ()))
        if v is None:
            continue
        attrs = dict(node.attrs or {})
        if attrs.get("line_number") != v.get("line_number") or attrs.get("line_source") != v.get("line_source"):
            attrs["line_number"], attrs["line_source"] = v.get("line_number"), v.get("line_source")
            node.attrs = attrs
        tag = v.get("tag") or {}
        if tag.get("text") and node.key != tag["text"]:      # the repaired tag text (not for corrected valves)
            attrs = dict(node.attrs or {})
            attrs.update(spec=tag.get("spec"), extra=tag.get("extra"))
            node.key, node.attrs = tag["text"], attrs
        n += bool(v.get("line_number"))
    return n


def build_graph(project_id: uuid.UUID) -> None:
    """Connectors on every drawing, paired across sheets; lines merged; control loops; QA findings."""
    from drawingiq.models import Edge
    from drawingiq.pipeline import graph as G
    from drawingiq.pipeline.extract import fix_valve_tags
    from drawingiq.pipeline.network import assign_lines

    _set_graph_status(project_id, "running")
    try:
        with SessionLocal() as s:
            sheets = [sh for sh in _text_sheets(s, project_id) if sh.file.role == FileRole.drawings and sh.drawing_no]
            by_dno = {sh.drawing_no: sh for sh in sheets}
            # the register's second numbering (MSM2 610-xx beside 600-xx): a different plant's drawing
            # with the same title, so a reference to it stays broken but names the uploaded counterpart
            counterpart: dict[str, str] = {}
            plant_of: dict[str, str] = {}       # register variant: primary, or alternate (MSM2)
            primary_of: dict[str, str] = {}
            rows: dict[int, dict[str, str]] = defaultdict(dict)
            for e in s.scalars(select(RegisterEntry).where(RegisterEntry.project_id == project_id)):
                rows[e.row_no][e.variant] = e.drawing_no
                plant_of[e.drawing_no] = e.variant
            for r in rows.values():
                if r.get("alternate") and r.get("primary"):
                    primary_of[r["alternate"]] = r["primary"]
                    if r["primary"] in by_dno:
                        counterpart[r["alternate"]] = r["primary"]

            docs: dict[uuid.UUID, pymupdf.Document] = {}
            per_sheet: list[G.SheetConnectors] = []
            valves_with_line = 0
            for sh in sheets:
                text = load_json(sheet_json_key(sh, "text"))
                items = load_json(sheet_json_key(sh, "items"))
                seq = load_json(sheet_json_key(sh, "textseq"))
                if text is None or items is None or seq is None:
                    continue
                # line numbers through bends, tees and symbols (step 11), on the saved extraction
                fix_valve_tags(items)               # tag text from the repaired parts (D not 0, CSO not CS0)
                items = assign_lines(items)
                save_json(sheet_json_key(sh, "items"), items)
                sh.extract_stats = items["stats"]
                valves_with_line += _update_valve_lines(s, sh, items)
                if sh.file_id not in docs:
                    docs[sh.file_id] = open_pdf(sh.file)
                page = docs[sh.file_id][sh.page_index]
                segs = G.page_segments(page.get_drawings(), set(seq["seqnos"]))
                runs = text.get("runs", [])
                labels = [{**ln, "orientation": runs[ln["run"]]["orientation"]
                           if isinstance(ln.get("run"), int) and 0 <= ln["run"] < len(runs) else None}
                          for ln in items.get("line_numbers", []) if ln.get("rect")]
                cs = G.find_connectors(runs, segs, items.get("pipes", []), sh.drawing_no, labels)
                save_json(sheet_json_key(sh, "connectors"), {"producer": G.PRODUCER,
                                                              "connectors": [c.to_json() for c in cs]})
                per_sheet.append(G.SheetConnectors(str(sh.id), sh.drawing_no, cs))

            pairing = G.pair_connectors(per_sheet, lambda d: d if d in by_dno else None,
                                        lambda d: plant_of.get(d, "primary"))
            for b in pairing["broken"]:
                if b["target"] in counterpart:
                    b["counterpart"] = counterpart[b["target"]]

            sheet_dno = {str(sh.id): sh.drawing_no for sh in sheets}
            labels: dict[str, list[dict]] = defaultdict(list)
            for n in _live(s, project_id, "LineNumber"):
                if str(n.sheet_id) in sheet_dno:
                    labels[str(n.sheet_id)].append(n.attrs or {})
            lines = G.merge_lines([(sid, sheet_dno[sid], ls) for sid, ls in labels.items()], plant_of, primary_of)
            instruments = [{"tag": n.key, **(n.attrs or {}), "sheet_id": str(n.sheet_id),
                            "drawing_no": sheet_dno.get(str(n.sheet_id))}
                           for n in _live(s, project_id, "Instrument") if n.key]
            loops = G.assemble_loops(instruments)
            observed = load_json(observed_key(project_id)) or {}
            findings = G.qa_findings(lines, loops, pairing, observed.get("undefined"))

            # connectors as nodes, pairs as edges; reviewed connectors are kept as they are
            s.execute(delete(Edge).where(Edge.project_id == project_id, Edge.producer == G.PRODUCER))
            s.execute(delete(Node).where(Node.project_id == project_id, Node.producer == G.PRODUCER,
                                         Node.review_state.in_([ReviewState.auto, ReviewState.needs_review])))
            reviewed = defaultdict(list)
            for n in s.scalars(select(Node).where(Node.project_id == project_id, Node.type == "Connector")):
                reviewed[str(n.sheet_id)].append(n)
            paired = {(p[side]["sheet_id"], p[side]["index"]) for p in pairing["pairs"] for side in ("a", "b")}
            node_of: dict[tuple[str, int], Node] = {}
            for sc in per_sheet:
                for i, c in enumerate(sc.connectors):
                    hit = next((r for r in reviewed[sc.sheet_id] if r.bbox and _iou(r.bbox, c.rect) > 0.4), None)
                    if hit is None:
                        conf = 0.95 if c.direction != "unknown" and (sc.sheet_id, i) in paired else \
                            0.9 if c.direction != "unknown" else 0.6
                        hit = Node(project_id=project_id, sheet_id=uuid.UUID(sc.sheet_id), type="Connector",
                                   key=c.target, attrs=c.to_json(), bbox=[round(v, 2) for v in c.rect],
                                   source=Source.geometry, confidence=conf,
                                   review_state=ReviewState.auto if conf >= AUTO_CONFIDENCE else ReviewState.needs_review,
                                   producer=G.PRODUCER)
                        s.add(hit)
                    node_of[(sc.sheet_id, i)] = hit
            s.flush()
            for p in pairing["pairs"]:
                a, b = node_of[(p["a"]["sheet_id"], p["a"]["index"])], node_of[(p["b"]["sheet_id"], p["b"]["index"])]
                src, dst = (b, a) if p["a"]["direction"] == "in" or p["b"]["direction"] == "out" else (a, b)
                # the drawings disagree on where the line goes: an engineer should look
                conf = 0.7 if p.get("label_mismatch") else min(0.99, 0.6 + 0.1 * p["score"])
                s.add(Edge(project_id=project_id, type="continues_to", src_id=src.id, dst_id=dst.id,
                           attrs={"score": p["score"], "evidence": p["evidence"],
                                  "label_mismatch": p.get("label_mismatch")}, source=Source.geometry,
                           confidence=round(conf, 3),
                           review_state=ReviewState.auto if conf >= AUTO_CONFIDENCE else ReviewState.needs_review,
                           producer=G.PRODUCER))
            s.commit()

            graph = {"producer": G.PRODUCER, "pairing": pairing, "lines": lines, "loops": loops, "findings": findings}
            save_json(graph_key(project_id), graph)
            from collections import Counter
            dirs = Counter(c.direction for sc in per_sheet for c in sc.connectors)
            report = {
                "sheets": len(per_sheet),
                "connectors": sum(len(sc.connectors) for sc in per_sheet),
                "directions": dict(dirs),
                "pairs": len(pairing["pairs"]), "unmatched": len(pairing["unmatched"]),
                "matching": G.match_rate(pairing),
                "broken": len(pairing["broken"]),
                "broken_with_counterpart": sum(1 for b in pairing["broken"] if b.get("counterpart")),
                "valves_on_line_number": valves_with_line,
                "lines": len(lines), "lines_on_several_sheets": sum(1 for ln in lines if len(ln["sheets"]) > 1),
                "line_conflicts": sum(1 for ln in lines if ln["conflicts"]),
                "loops": len(loops), "loop_status": dict(Counter(lp["status"] for lp in loops)),
                "findings": dict(Counter(f["rule"] for f in findings)),
            }
        _set_graph_status(project_id, "done", report)
    except Exception as exc:
        log.exception("graph build failed for project %s", project_id)
        _set_graph_status(project_id, "failed", {"error": f"{type(exc).__name__}: {exc}"})
        raise


# ---------------------------------------------------------------- step 8: the project document

def document_key(project_id: uuid.UUID, name: str = "document.docx") -> str:
    return f"projects/{project_id}/{name}"


def _set_document_status(project_id: uuid.UUID, status: str, report: dict | None = None) -> None:
    with SessionLocal() as s:
        p = s.get(Project, project_id)
        p.document_status = status
        if report is not None:
            p.document_report = report
        s.commit()


def sheet_thumbnail(page: pymupdf.Page, dpi: int = 80) -> bytes:
    """A small grey PNG of the whole sheet; hairlines thickened so they survive the scale."""
    import io

    from PIL import Image, ImageFilter

    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples).filter(ImageFilter.MinFilter(3)).quantize(8)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def build_document(project_id: uuid.UUID, thumbnails: bool = True) -> None:
    """The drawing-by-drawing project document, from accepted items and the cross-sheet graph."""
    import time

    from drawingiq.pipeline.project_doc import build_facts, project_docx

    _set_document_status(project_id, "running")
    try:
        t0 = time.time()
        with SessionLocal() as s:
            project = s.get(Project, project_id)
            sheets = [sh for sh in _text_sheets(s, project_id) if sh.file.role == FileRole.drawings and sh.drawing_no]
            nodes: dict[uuid.UUID, list[dict]] = defaultdict(list)
            for n in s.scalars(select(Node).where(Node.project_id == project_id, Node.type != "Connector")):
                nodes[n.sheet_id].append({"id": str(n.id), "type": n.type, "key": n.key, "attrs": n.attrs or {},
                                          "review_state": str(n.review_state.value), "confidence": n.confidence})
            sheet_rows = [{"id": str(sh.id), "drawing_no": sh.drawing_no, "title": sh.title, "series": sh.series,
                           "unit_series": sh.unit_series, "source_file": sh.file.filename, "page": sh.page_index + 1,
                           "nodes": nodes.get(sh.id, [])} for sh in sheets]
            register = [{"row_no": e.row_no, "drawing_no": e.drawing_no, "description": e.description,
                         "variant": e.variant}
                        for e in s.scalars(select(RegisterEntry).where(RegisterEntry.project_id == project_id))]
            facts = build_facts({"name": project.name, "client": project.client, "pack": project.pack},
                                sheet_rows, register, load_json(graph_key(project_id)))
            thumbs: dict[str, bytes] = {}
            if thumbnails:
                docs: dict[uuid.UUID, pymupdf.Document] = {}
                for sh in sheets:
                    if sh.file_id not in docs:
                        docs[sh.file_id] = open_pdf(sh.file)
                    thumbs[sh.drawing_no] = sheet_thumbnail(docs[sh.file_id][sh.page_index])
        data = project_docx(facts, thumbs)
        get_storage().put(document_key(project_id), data,
                          "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        save_json(document_key(project_id, "document_facts.json"), facts)
        from drawingiq.pipeline.registers import register_rows, registers_xlsx

        xlsx = registers_xlsx(facts, sheet_rows, project.pack)
        get_storage().put(document_key(project_id, "registers.xlsx"), xlsx,
                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        rows = {k: len(v[1]) for k, v in register_rows(facts, sheet_rows, project.pack).items()}
        t = facts["takeoff"]["project"]
        report = {"sheets": len(sheet_rows), "chapters": len(facts["chapters"]), "bytes": len(data),
                  "seconds": round(time.time() - t0, 1), "graph_built": facts["graph_built"],
                  "generated": facts["generated"],
                  "accepted": {k: t[k] for k in ("line_numbers", "instruments", "valves", "fittings", "equipment")},
                  "pending": sum(v for k, v in t.items() if k.endswith("_pending")),
                  "findings": len(facts["findings"]),
                  "registers": {"bytes": len(xlsx), "rows": rows}}
        _set_document_status(project_id, "done", report)
    except Exception as exc:
        log.exception("project document failed for project %s", project_id)
        _set_document_status(project_id, "failed", {"error": f"{type(exc).__name__}: {exc}"})
        raise
