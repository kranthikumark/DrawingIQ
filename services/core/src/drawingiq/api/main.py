import hashlib
import io
import logging
import uuid
from collections import Counter, defaultdict
from typing import Annotated, Any

import pymupdf
from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageDraw, ImageFilter
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified
from starlette.middleware.base import BaseHTTPMiddleware

from drawingiq import packs
from drawingiq.api import schemas as S
from drawingiq.config import get_settings
from drawingiq.db import get_session
from drawingiq.models import (
    FileRole,
    Node,
    PageKind,
    Project,
    RegisterEntry,
    Sheet,
    SourceFile,
    SymbolClass,
    SymbolState,
)
from drawingiq.pipeline import line_number, rulebook
from drawingiq.pipeline.glyphs import digit_letter_split
from drawingiq.storage import get_storage
from drawingiq.worker import queue, tasks
from drawingiq.worker.tasks import open_pdf

app = FastAPI(title="DrawingIQ API", version="0.1.0")

OPEN_PATHS = {"/health", "/auth/login", "/auth/logout", "/auth/me"}


async def require_session(request: Request, call_next):
    """Every route needs a signed-in user, except the health check and the sign-in routes."""
    if get_settings().auth_required and request.method != "OPTIONS" and request.url.path not in OPEN_PATHS:
        from drawingiq import auth
        from drawingiq.db import SessionLocal

        with SessionLocal() as s:
            user = auth.read_token(s, request.cookies.get(auth.COOKIE))
        if user is None:
            return JSONResponse({"detail": "sign in required"}, status_code=401)
    return await call_next(request)


# added before CORS so that CORS wraps it: a 401 still carries the CORS headers the browser needs
app.add_middleware(BaseHTTPMiddleware, dispatch=require_session)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _seed_first_user() -> None:
    from drawingiq import auth
    from drawingiq.db import SessionLocal

    try:
        with SessionLocal() as s:
            auth.seed_from_env(s)
    except Exception:
        logging.getLogger(__name__).warning("first user not created (run the migrations)", exc_info=True)

DB = Annotated[Session, Depends(get_session)]
DRAWING_KINDS = {PageKind.vector_text, PageKind.vector_outlined, PageKind.scanned}


def _project(db: Session, project_id: uuid.UUID) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(404, "project not found")
    return p


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# ---------- projects ----------

@app.post("/projects", response_model=S.ProjectOut, status_code=201)
def create_project(body: S.ProjectCreate, db: DB):
    pack = None
    if body.pack_template:
        try:
            pack = packs.load_template(body.pack_template)
        except KeyError as e:
            raise HTTPException(400, str(e)) from e
    p = Project(name=body.name, client=body.client, pack=pack)
    db.add(p)
    db.commit()
    return p


@app.get("/projects", response_model=list[S.ProjectSummary])
def list_projects(db: DB):
    return [_summary(db, p) for p in db.scalars(select(Project).order_by(Project.created_at.desc()))]


@app.get("/projects/{project_id}", response_model=S.ProjectSummary)
def get_project(project_id: uuid.UUID, db: DB):
    return _summary(db, _project(db, project_id))


def _summary(db: Session, p: Project) -> S.ProjectSummary:
    statuses = Counter(sh.status.value for sh in p.sheets)
    return S.ProjectSummary(
        id=p.id, name=p.name, client=p.client, created_at=p.created_at,
        file_count=len(p.files), sheet_count=len(p.sheets),
        sheets_by_status=dict(statuses), pack_confirmed=bool(p.pack and p.pack.get("confirmed")),
        text_status=p.text_status or "idle", text_report=p.text_report,
        legend_status=p.legend_status or "idle", legend_report=p.legend_report,
        extract_status=p.extract_status or "idle", extract_report=p.extract_report,
        graph_status=p.graph_status or "idle", graph_report=p.graph_report,
        document_status=p.document_status or "idle", document_report=p.document_report,
    )


# ---------- project pack (rulebook) ----------

@app.get("/projects/{project_id}/pack")
def get_pack(project_id: uuid.UUID, db: DB) -> dict[str, Any]:
    p = _project(db, project_id)
    if not p.pack:
        raise HTTPException(404, "project has no pack yet")
    return p.pack


@app.put("/projects/{project_id}/pack")
def put_pack(project_id: uuid.UUID, pack: dict[str, Any], db: DB) -> dict[str, Any]:
    p = _project(db, project_id)
    p.pack = pack
    db.commit()
    return p.pack


@app.post("/projects/{project_id}/line-numbers/parse")
def parse_line_numbers(project_id: uuid.UUID, body: S.LineNumberIn, db: DB) -> list[dict[str, Any]]:
    """Find and decode every line number in a block of text, checked against the project pack."""
    p = _project(db, project_id)
    return [ln.to_json() for ln in line_number.find_all(body.text, p.pack)]


# ---------- files and sheets ----------

@app.post("/projects/{project_id}/files", response_model=S.FileOut, status_code=201)
async def upload_file(
    project_id: uuid.UUID,
    file: UploadFile,
    background: BackgroundTasks,
    db: DB,
    role: Annotated[FileRole, Form()] = FileRole.drawings,
):
    _project(db, project_id)
    data = await file.read()
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "file too large")
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, "only PDF files are supported for now")
    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(
        select(SourceFile).where(SourceFile.project_id == project_id, SourceFile.sha256 == digest)
    )
    if existing:
        raise HTTPException(409, f"this file was already uploaded as {existing.filename!r}")

    file_id = uuid.uuid4()
    key = f"projects/{project_id}/files/{file_id}.pdf"
    get_storage().put(key, data, "application/pdf")
    f = SourceFile(
        id=file_id, project_id=project_id, role=role, filename=file.filename or "upload.pdf",
        storage_key=key, sha256=digest, size_bytes=len(data),
    )
    db.add(f)
    db.commit()
    await queue.enqueue_ingest(f.id, background)
    return f


@app.get("/projects/{project_id}/files", response_model=list[S.FileOut])
def list_files(project_id: uuid.UUID, db: DB):
    return _project(db, project_id).files


@app.get("/projects/{project_id}/sheets", response_model=list[S.SheetOut])
def list_sheets(project_id: uuid.UUID, db: DB):
    _project(db, project_id)
    return db.scalars(
        select(Sheet).where(Sheet.project_id == project_id)
        .join(SourceFile).order_by(SourceFile.created_at, Sheet.page_index)
    ).all()


@app.post("/sheets/{sheet_id}/reprocess", response_model=S.SheetOut)
async def reprocess_sheet(sheet_id: uuid.UUID, background: BackgroundTasks, db: DB):
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    await queue.enqueue_sheet(sh.id, background)
    return sh


@app.get("/sheets/{sheet_id}/image")
def sheet_image(sheet_id: uuid.UUID, db: DB, dpi: Annotated[int, Query(ge=18, le=300)] = 72,
                bold: bool = False):
    """Render a sheet to PNG. `bold` thickens the hairlines (for the zoomable viewer)."""
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    page = open_pdf(sh.file)[sh.page_index]
    if not bold:
        pix = page.get_pixmap(dpi=dpi)
        return Response(pix.tobytes("png"), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=3600"})
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples).filter(ImageFilter.MinFilter(3))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=False, compress_level=3)
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ---------- register and coverage ----------

@app.get("/projects/{project_id}/register", response_model=list[S.RegisterEntryOut])
def get_register(project_id: uuid.UUID, db: DB):
    _project(db, project_id)
    return db.scalars(
        select(RegisterEntry).where(RegisterEntry.project_id == project_id)
        .order_by(RegisterEntry.row_no, RegisterEntry.variant.desc())
    ).all()


@app.get("/projects/{project_id}/coverage", response_model=S.Coverage)
def coverage(project_id: uuid.UUID, db: DB):
    p = _project(db, project_id)
    drawings = [sh for sh in p.sheets if sh.kind in DRAWING_KINDS and sh.file.role == FileRole.drawings]
    by_no: dict[str, list[uuid.UUID]] = defaultdict(list)
    for sh in drawings:
        if sh.drawing_no:
            by_no[sh.drawing_no].append(sh.id)

    entries = sorted(p.register, key=lambda e: (e.row_no, e.variant != "primary"))
    rows = [
        S.CoverageRow(
            drawing_no=e.drawing_no, description=e.description, variant=e.variant,
            remarks=e.remarks, present=e.drawing_no in by_no, sheet_ids=by_no.get(e.drawing_no, []),
        )
        for e in entries
    ]
    registered = {e.drawing_no for e in entries}
    return S.Coverage(
        register_count=len(rows),
        present=sum(r.present for r in rows),
        missing=[r for r in rows if not r.present],
        rows=rows,
        unregistered=[S.SheetOut.model_validate(sh) for sh in drawings
                      if sh.drawing_no and sh.drawing_no not in registered],
        unidentified=[S.SheetOut.model_validate(sh) for sh in drawings if not sh.drawing_no],
        duplicates={k: v for k, v in by_no.items() if len(v) > 1},
    )


# ---------- text layer: glyph dictionary, decoded text, geometry (Step 3) ----------

@app.post("/projects/{project_id}/text-layer", response_model=S.ProjectSummary, status_code=202)
async def run_text_layer(project_id: uuid.UUID, body: S.TextLayerIn, background: BackgroundTasks, db: DB):
    """Build the glyph dictionary and decode every sheet (rebuild), or only re-decode."""
    p = _project(db, project_id)
    if p.text_status in ("building", "decoding"):
        raise HTTPException(409, f"text layer is already {p.text_status}")
    if not any(sh.kind in tasks.TEXT_KINDS for sh in p.sheets):
        raise HTTPException(400, "no vector drawing sheets to read yet")
    p.text_status = "building" if body.rebuild else "decoding"
    db.commit()
    await queue.enqueue_text_layer(p.id, body.rebuild, background)
    return _summary(db, p)


def _dictionary(project_id: uuid.UUID):
    d = tasks.load_dictionary(project_id)
    if d is None:
        raise HTTPException(404, "no glyph dictionary yet: run the text layer first")
    return d


@app.get("/projects/{project_id}/glyphs", response_model=S.GlyphList)
def list_glyphs(
    project_id: uuid.UUID,
    db: DB,
    status: Annotated[str, Query(pattern="^(all|unlabelled|labelled|human|ignored)$")] = "unlabelled",
    min_in_text: Annotated[int, Query(ge=0)] = 2,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):
    """Glyph shapes, most frequent in text first: what an engineer should name next."""
    _project(db, project_id)
    d = _dictionary(project_id)
    keep = {
        "all": lambda c: True,
        "unlabelled": lambda c: not c.label and c.label_source != "ignored" and not digit_letter_split(c),
        "labelled": lambda c: bool(c.label),
        "human": lambda c: c.label_source == "human",
        "ignored": lambda c: c.label_source == "ignored",
    }[status]
    rows = sorted((c for c in d.clusters if keep(c) and c.in_text >= min_in_text),
                  key=lambda c: (-c.in_text, -c.count))
    return S.GlyphList(
        stats=d.stats(), total=len(rows),
        items=[S.GlyphOut(id=c.id, label=c.label, label_source=c.label_source, confidence=c.confidence,
                          count=c.count, in_text=c.in_text, votes=dict(c.votes.most_common(4)),
                          has_image=c.exemplar is not None) for c in rows[:limit]],
    )


@app.put("/projects/{project_id}/glyphs/{glyph_id}", response_model=S.GlyphOut)
def label_glyph(project_id: uuid.UUID, glyph_id: int, body: S.GlyphLabelIn, db: DB):
    """Name a glyph shape (or mark it 'not text'). Re-decode sheets to apply."""
    _project(db, project_id)
    d = _dictionary(project_id)
    if not 0 <= glyph_id < len(d.clusters):
        raise HTTPException(404, "glyph not found")
    label = (body.label or "").strip() or None
    if label and len(label) > 2:
        raise HTTPException(400, "a glyph label is one character (two for a ligature)")
    c = d.set_label(glyph_id, label, ignore=body.ignore)
    tasks.save_json(tasks.glyphs_key(project_id), d.to_json())
    return S.GlyphOut(id=c.id, label=c.label, label_source=c.label_source, confidence=c.confidence,
                      count=c.count, in_text=c.in_text, votes=dict(c.votes.most_common(4)),
                      has_image=c.exemplar is not None)


@app.get("/projects/{project_id}/glyphs/{glyph_id}/image")
def glyph_image(project_id: uuid.UUID, glyph_id: int, db: DB):
    """The glyph in context: its text run from the drawing, with the glyph boxed in red."""
    _project(db, project_id)
    d = _dictionary(project_id)
    if not 0 <= glyph_id < len(d.clusters) or not d.clusters[glyph_id].exemplar:
        raise HTTPException(404, "no image for this glyph")
    ex = d.clusters[glyph_id].exemplar
    sh = db.get(Sheet, uuid.UUID(ex["sheet"]))
    if sh is None:
        raise HTTPException(404, "exemplar sheet no longer exists")
    page = open_pdf(sh.file)[sh.page_index]
    page.set_rotation(0)   # glyph coordinates are in the unrotated frame (in-memory only)
    gx0, gy0, gx1, gy1 = ex["rect"]
    rx0, ry0, rx1, ry1 = ex["run_rect"]
    pad = 2.0
    clip = pymupdf.Rect(min(rx0, gx0) - pad, min(ry0, gy0) - pad, max(rx1, gx1) + pad, max(ry1, gy1) + pad)
    clip &= page.rect
    # Glyphs are ~3 pt hairlines: render large, thicken strokes, then box the glyph.
    zoom = min(24.0, 640 / max(clip.width, clip.height, 1))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples).filter(ImageFilter.MinFilter(5))
    img = img.convert("RGB")
    box = [(gx0 - clip.x0) * zoom - 6, (gy0 - clip.y0) * zoom - 6,
           (gx1 - clip.x0) * zoom + 6, (gy1 - clip.y0) * zoom + 6]
    ImageDraw.Draw(img).rectangle(box, outline=(214, 40, 40), width=3)
    rot = {"ccw": -90, "cw": 90}.get(ex.get("orientation", "h"), 0)
    if rot:
        img = img.rotate(rot, expand=True, fillcolor=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=600"})


@app.get("/sheets/{sheet_id}/text")
def sheet_text(sheet_id: uuid.UUID, db: DB) -> dict[str, Any]:
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    data = tasks.load_json(tasks.sheet_json_key(sh, "text"))
    if data is None:
        raise HTTPException(404, "sheet has not been read yet")
    return data


@app.get("/sheets/{sheet_id}/geometry")
def sheet_geometry(sheet_id: uuid.UUID, db: DB) -> dict[str, Any]:
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    data = tasks.load_json(tasks.sheet_json_key(sh, "geometry"))
    if data is None:
        raise HTTPException(404, "sheet has not been read yet")
    return data


# ---------- rulebook: legend symbols, code tables, gaps (Step 4) ----------

@app.post("/projects/{project_id}/legend", response_model=S.ProjectSummary, status_code=202)
async def run_legend(project_id: uuid.UUID, background: BackgroundTasks, db: DB):
    """Read the legend sheets: symbols with their names, and the code tables."""
    p = _project(db, project_id)
    if p.legend_status == "running":
        raise HTTPException(409, "legend is already being read")
    with db.no_autoflush:
        if not tasks.legend_sheets(db, p.id):
            raise HTTPException(400, "no legend sheets to read: upload a legend PDF first")
    p.legend_status = "running"
    db.commit()
    await queue.enqueue_legend(p.id, background)
    return _summary(db, p)


def _symbols(db: Session, project_id: uuid.UUID) -> list[SymbolClass]:
    return list(db.scalars(select(SymbolClass).where(SymbolClass.project_id == project_id)
                           .order_by(SymbolClass.order_no)))


def _symbol_out(sym: SymbolClass) -> S.SymbolOut:
    out = S.SymbolOut.model_validate(sym)
    out.paths = int((sym.signature or {}).get("paths", 0))
    return out


@app.get("/projects/{project_id}/rulebook")
def get_rulebook(project_id: uuid.UUID, db: DB) -> dict[str, Any]:
    """The pack checked against the legend sheets, with symbols and open questions."""
    p = _project(db, project_id)
    pack = p.pack or {}
    readings = tasks.legend_readings(db, p.id)
    observed = tasks.load_json(tasks.observed_key(p.id))
    rec = rulebook.reconcile(dict(pack), readings, observed) if pack else {
        "tables": [], "groups": [], "gaps": [], "summary": {}, "confirmed": False, "confirmed_at": None}
    symbols = _symbols(db, p.id)
    matched = {s.pack_name for s in symbols if s.pack_name and s.state != SymbolState.rejected}
    pack_symbols = [{"category": c, "name": n, "found": n in matched}
                    for c, names in (pack.get("symbols") or {}).items() for n in names]
    rec["summary"] = {**rec.get("summary", {}),
                      "symbols": len(symbols),
                      "symbols_confirmed": sum(1 for s in symbols if s.state == SymbolState.confirmed),
                      "symbols_rejected": sum(1 for s in symbols if s.state == SymbolState.rejected),
                      "pack_symbols_missing": sum(1 for x in pack_symbols if not x["found"])}
    return {
        **rec,
        "status": p.legend_status, "report": p.legend_report, "has_pack": bool(pack),
        "pack_name": pack.get("pack"), "pack_source": pack.get("source"),
        "legend_sheets": [r["sheet_id"] for r in readings],
        "symbols": [_symbol_out(s).model_dump(mode="json") for s in symbols],
        "pack_symbols": pack_symbols,
        "categories": sorted((pack.get("symbols") or {}).keys()),
    }


def _edit_pack(db: Session, p: Project, edit) -> dict[str, Any]:
    if not p.pack:
        raise HTTPException(400, "project has no pack yet: read the legend first")
    pack = dict(p.pack)
    edit(pack)
    p.pack = pack
    flag_modified(p, "pack")
    db.commit()
    return {"ok": True, "confirmed": bool(pack.get("confirmed"))}


@app.put("/projects/{project_id}/rulebook/entry")
def put_entry(project_id: uuid.UUID, body: S.EntryIn, db: DB) -> dict[str, Any]:
    """Set, confirm or delete one code in a pack table."""
    p = _project(db, project_id)
    code = body.code.strip()
    if not code or not body.table.strip():
        raise HTTPException(400, "table and code are required")
    return _edit_pack(db, p, lambda pack: rulebook.set_entry(
        pack, body.table.strip(), code, body.meaning.strip() if body.meaning else None,
        set_meaning=body.set_meaning, confirmed=body.confirmed, delete=body.delete))


@app.post("/projects/{project_id}/rulebook/tables", status_code=201)
def add_table(project_id: uuid.UUID, body: S.TableIn, db: DB) -> dict[str, Any]:
    p = _project(db, project_id)
    key = rulebook.slug(body.key)

    def edit(pack: dict[str, Any]) -> None:
        codes = pack.setdefault("codes", {})
        if key in codes:
            raise HTTPException(409, f"table {key!r} already exists")
        codes[key] = {}
    return {**_edit_pack(db, p, edit), "key": key}


@app.put("/projects/{project_id}/rulebook/gaps/{gap_id}")
def put_gap(project_id: uuid.UUID, gap_id: str, body: S.GapIn, db: DB) -> dict[str, Any]:
    p = _project(db, project_id)
    return _edit_pack(db, p, lambda pack: rulebook.set_gap(pack, gap_id, (body.answer or "").strip() or None,
                                                          body.resolved))


@app.post("/projects/{project_id}/rulebook/confirm")
def confirm_rulebook(project_id: uuid.UUID, body: S.ConfirmIn, db: DB) -> dict[str, Any]:
    p = _project(db, project_id)
    return _edit_pack(db, p, lambda pack: rulebook.confirm(pack, body.confirmed))


@app.put("/projects/{project_id}/symbols/{symbol_id}", response_model=S.SymbolOut)
def put_symbol(project_id: uuid.UUID, symbol_id: uuid.UUID, body: S.SymbolIn, db: DB):
    sym = db.get(SymbolClass, symbol_id)
    if sym is None or sym.project_id != project_id:
        raise HTTPException(404, "symbol not found")
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(400, "name cannot be empty")
        sym.name = body.name.strip()[:300]
    if body.category is not None:
        sym.category = body.category.strip() or None
    if body.state is not None:
        sym.state = body.state
    db.commit()
    return _symbol_out(sym)


def _crop_png(sh: Sheet, rect: tuple[float, float, float, float], pad: float, max_px: int) -> bytes:
    """A crop of the displayed sheet (rect in display points), hairlines thickened."""
    page = open_pdf(sh.file)[sh.page_index]
    clip = pymupdf.Rect(rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad) & page.rect
    if clip.is_empty:
        raise HTTPException(400, "crop is outside the sheet")
    zoom = max(1.0, min(12.0, max_px / max(clip.width, clip.height, 1)))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if zoom >= 2:          # hairlines vanish when the crop is shown small: thicken them
        img = img.filter(ImageFilter.MinFilter(5 if zoom >= 6 else 3))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@app.get("/projects/{project_id}/symbols/{symbol_id}/image")
def symbol_image(project_id: uuid.UUID, symbol_id: uuid.UUID, db: DB):
    sym = db.get(SymbolClass, symbol_id)
    if sym is None or sym.project_id != project_id or sym.sheet_id is None:
        raise HTTPException(404, "symbol not found")
    sh = db.get(Sheet, sym.sheet_id)
    if sh is None:
        raise HTTPException(404, "legend sheet no longer exists")
    x0, y0, x1, y1 = sym.bbox
    return Response(_crop_png(sh, (x0, y0, x1, y1), 3.0, 360), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=600"})


@app.get("/sheets/{sheet_id}/crop")
def sheet_crop(sheet_id: uuid.UUID, db: DB,
               rect: Annotated[str, Query(description="x0,y0,x1,y1 in displayed-page points")],
               pad: Annotated[float, Query(ge=0, le=50)] = 2.0,
               max_px: Annotated[int, Query(ge=64, le=2000)] = 900):
    """Any region of a sheet as shown (used for legend rows beside their code)."""
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    try:
        x0, y0, x1, y1 = (float(v) for v in rect.split(","))
    except ValueError as e:
        raise HTTPException(400, "rect must be x0,y0,x1,y1") from e
    return Response(_crop_png(sh, (x0, y0, x1, y1), pad, max_px), media_type="image/png",
                    headers={"Cache-Control": "private, max-age=600"})


# ---------- sheet extraction: instruments, valves, tags (Step 5) ----------

@app.post("/projects/{project_id}/extract", response_model=S.ProjectSummary, status_code=202)
async def run_extract(project_id: uuid.UUID, background: BackgroundTasks, db: DB):
    """Find instruments, valves, fittings and tags on every drawing; needs the text layer and the legend."""
    p = _project(db, project_id)
    if p.extract_status == "running":
        raise HTTPException(409, "extraction is already running")
    if p.text_status != "done":
        raise HTTPException(400, "read the drawing text first")
    if not db.scalar(select(SymbolClass.id).where(SymbolClass.project_id == p.id).limit(1)):
        raise HTTPException(400, "read the legend first: its symbols are what extraction looks for")
    p.extract_status = "running"
    db.commit()
    await queue.enqueue_extract(p.id, background)
    return _summary(db, p)


@app.get("/sheets/{sheet_id}/items")
def sheet_items(sheet_id: uuid.UUID, db: DB) -> dict[str, Any]:
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    data = tasks.load_json(tasks.sheet_json_key(sh, "items"))
    if data is None:
        raise HTTPException(404, "sheet has not been extracted yet")
    data = dict(data)
    data.pop("pipes", None)                 # large; the overlay draws what matters
    return data


OVERLAY_COLOURS = {"instrument": (31, 95, 191), "valve": (190, 30, 30), "valve_untagged": (230, 120, 0),
                   "fitting": (29, 122, 70), "equipment": (120, 60, 170), "line_number": (90, 90, 90)}


@app.get("/sheets/{sheet_id}/overlay")
def sheet_overlay(sheet_id: uuid.UUID, db: DB, dpi: Annotated[int, Query(ge=36, le=200)] = 110):
    """The sheet with every extracted item boxed: instruments blue, valves red (orange when untagged)."""
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    items = tasks.load_json(tasks.sheet_json_key(sh, "items"))
    if items is None:
        raise HTTPException(404, "sheet has not been extracted yet")
    page = open_pdf(sh.file)[sh.page_index]
    z = dpi / 72
    m = page.rotation_matrix * pymupdf.Matrix(z, z)        # item boxes are in the unrotated frame
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if dpi >= 90:
        img = img.filter(ImageFilter.MinFilter(3))
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)

    def box(rect: list[float], colour: tuple[int, int, int], pad: float = 1.5, width: int = 2) -> None:
        r = pymupdf.Rect(rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad) * m
        r.normalize()
        draw.rectangle([r.x0, r.y0, r.x1, r.y1], outline=colour, width=width)

    for ln in items.get("line_numbers", []):
        if ln.get("rect"):
            box(ln["rect"], OVERLAY_COLOURS["line_number"], 0.8, 1)
    for f in items.get("fittings", []):
        box(f["rect"], OVERLAY_COLOURS["fitting"], 1.0, 1)
    for e in items.get("equipment", []):
        box(e["rect"], OVERLAY_COLOURS["equipment"], 1.0)
    for v in items.get("valves", []):
        box(v["rect"], OVERLAY_COLOURS["valve" if v.get("tag") else "valve_untagged"], 1.5, 2)
    for i in items.get("instruments", []):
        box(i["rect"], OVERLAY_COLOURS["instrument"], 0.8, 2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "private, max-age=60"})


@app.get("/projects/{project_id}/nodes", response_model=list[S.NodeOut])
def list_nodes(project_id: uuid.UUID, db: DB, type: str | None = None, sheet_id: uuid.UUID | None = None,
               review_state: str | None = None, limit: Annotated[int, Query(ge=1, le=5000)] = 1000):
    _project(db, project_id)
    q = select(Node).where(Node.project_id == project_id)
    if type:
        q = q.where(Node.type == type)
    if sheet_id:
        q = q.where(Node.sheet_id == sheet_id)
    if review_state:
        q = q.where(Node.review_state == review_state)
    return list(db.scalars(q.order_by(Node.type, Node.key).limit(limit)))


# ---------- review queue, counts and the sheet's document section (Step 6) ----------

TILE = 512
TILE_DPI = 600                     # full-resolution level: small text stays sharp at the deepest zoom
_doc_lock = __import__("threading").Lock()
_doc_cache: dict[uuid.UUID, pymupdf.Document] = {}


def _cached_page(sh: Sheet) -> pymupdf.Page:
    """PDF pages for tile rendering, kept open (a few files); callers hold _doc_lock."""
    doc = _doc_cache.get(sh.file_id)
    if doc is None:
        if len(_doc_cache) >= 4:
            _doc_cache.pop(next(iter(_doc_cache))).close()
        doc = _doc_cache[sh.file_id] = open_pdf(sh.file)
    return doc[sh.page_index]


def _tile_info(page: pymupdf.Page) -> dict[str, int]:
    import math as _m

    z = TILE_DPI / 72
    w, h = int(page.rect.width * z), int(page.rect.height * z)
    return {"width": w, "height": h, "tileSize": TILE, "maxLevel": _m.ceil(_m.log2(max(w, h)))}


@app.get("/sheets/{sheet_id}/tiles/{level}/{x}/{y}.png")
def sheet_tile(sheet_id: uuid.UUID, level: int, x: int, y: int, db: DB):
    """Deep-zoom tile of the sheet as shown: level maxLevel is TILE_DPI, each level below halves it."""
    sh = _sheet(db, sheet_id)
    with _doc_lock:
        page = _cached_page(sh)
        info = _tile_info(page)
        scale = 2.0 ** (level - info["maxLevel"])
        z = TILE_DPI / 72 * scale
        x0, y0 = x * TILE / z, y * TILE / z
        clip = pymupdf.Rect(x0, y0, x0 + TILE / z, y0 + TILE / z) & page.rect
        if clip.is_empty:
            raise HTTPException(404, "tile outside the sheet")
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=clip, colorspace=pymupdf.csGRAY)
    img = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    if z >= 1.5:                               # thicken hairlines once they are drawn a few pixels apart
        img = img.filter(ImageFilter.MinFilter(3 if z < 5 else 5))
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=3)
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})

def _sheet(db: Session, sheet_id: uuid.UUID) -> Sheet:
    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    return sh


def _node_json(n: Node, m: pymupdf.Matrix | None = None) -> dict[str, Any]:
    out = S.NodeOut.model_validate(n).model_dump(mode="json")
    if m is not None and n.bbox:
        r = pymupdf.Rect(n.bbox) * m
        r.normalize()
        out["display_bbox"] = [round(r.x0, 2), round(r.y0, 2), round(r.x1, 2), round(r.y1, 2)]
    return out


REVIEW_ORDER = {"needs_review": 0, "auto": 1, "corrected": 2, "approved": 3, "rejected": 4}


@app.get("/sheets/{sheet_id}/review")
def sheet_review(sheet_id: uuid.UUID, db: DB) -> dict[str, Any]:
    """Everything the viewer needs: the page size as shown, and every node with its box in that frame."""
    sh = _sheet(db, sheet_id)
    page = open_pdf(sh.file)[sh.page_index]
    m = page.rotation_matrix                    # node boxes are in the unrotated frame
    nodes = list(db.scalars(select(Node).where(Node.sheet_id == sh.id)))
    nodes.sort(key=lambda n: (REVIEW_ORDER.get(n.review_state.value, 9), n.type, n.key or ""))
    return {
        "sheet": {"id": str(sh.id), "drawing_no": sh.drawing_no, "title": sh.title, "project_id": str(sh.project_id)},
        "page": {"width": round(page.rect.width, 2), "height": round(page.rect.height, 2)},
        "tiles": _tile_info(page),
        "nodes": [_node_json(n, m) for n in nodes],
    }


def _review(db: Session, n: Node, action: str, key: str | None, attrs: dict | None, reviewer: str | None) -> None:
    from drawingiq.models import ReviewEvent, ReviewState

    before = {"key": n.key, "attrs": n.attrs, "review_state": n.review_state.value}
    if action == "accept":
        n.review_state = ReviewState.approved
    elif action == "reject":
        n.review_state = ReviewState.rejected
    elif action == "correct":
        if key is not None:
            n.key = key.strip() or None
            if n.type == "Instrument" and n.key:          # keep letters and loop in step with the tag
                letters, _, loop = n.key.partition("-")
                attrs = {**(attrs or {}), "letters": letters, "loop": loop or None}
        if attrs:
            n.attrs = {**(n.attrs or {}), **attrs}
        n.review_state = ReviewState.corrected
    elif action == "reopen":
        n.review_state = ReviewState.needs_review
    else:
        raise HTTPException(400, "action must be accept, correct, reject or reopen")
    after = {"key": n.key, "attrs": n.attrs, "review_state": n.review_state.value}
    db.add(ReviewEvent(project_id=n.project_id, node_id=n.id, action=action, before=before, after=after,
                       reviewer=reviewer))


@app.post("/nodes/{node_id}/review")
def review_node(node_id: uuid.UUID, body: S.ReviewIn, db: DB) -> dict[str, Any]:
    n = db.get(Node, node_id)
    if n is None:
        raise HTTPException(404, "item not found")
    _review(db, n, body.action, body.key, body.attrs, body.reviewer)
    db.commit()
    sh = db.get(Sheet, n.sheet_id) if n.sheet_id else None
    m = open_pdf(sh.file)[sh.page_index].rotation_matrix if sh else None
    return _node_json(n, m)


@app.post("/nodes/review-bulk")
def review_bulk(body: S.BulkReviewIn, db: DB) -> dict[str, Any]:
    if body.action not in ("accept", "reject"):
        raise HTTPException(400, "bulk action must be accept or reject")
    done = 0
    for nid in body.ids:
        n = db.get(Node, nid)
        if n is not None:
            _review(db, n, body.action, None, None, body.reviewer)
            done += 1
    db.commit()
    return {"reviewed": done}


def _sheet_summary(db: Session, sh: Sheet) -> dict[str, Any]:
    from drawingiq.pipeline.report import summarise

    nodes = [S.NodeOut.model_validate(n).model_dump(mode="json")
             for n in db.scalars(select(Node).where(Node.sheet_id == sh.id))]
    return summarise(nodes, db.get(Project, sh.project_id).pack)


@app.get("/sheets/{sheet_id}/summary")
def sheet_summary(sheet_id: uuid.UUID, db: DB) -> dict[str, Any]:
    return _sheet_summary(db, _sheet(db, sheet_id))


@app.get("/sheets/{sheet_id}/document.docx")
def sheet_document(sheet_id: uuid.UUID, db: DB):
    """This drawing's section of the project document, from accepted items only."""
    from drawingiq.pipeline.report import safe_filename, sheet_docx

    sh = _sheet(db, sheet_id)
    p = db.get(Project, sh.project_id)
    data = sheet_docx({"drawing_no": sh.drawing_no, "title": sh.title, "source_file": sh.file.filename,
                       "page": sh.page_index + 1}, _sheet_summary(db, sh), {"name": p.name, "client": p.client})
    name = safe_filename(sh.drawing_no or f"sheet-{sh.page_index + 1}") + ".docx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- step 7: cross-sheet graph

@app.post("/projects/{project_id}/graph", response_model=S.ProjectSummary, status_code=202)
async def run_graph(project_id: uuid.UUID, background: BackgroundTasks, db: DB):
    """Pair off-sheet connectors across drawings, merge lines, assemble control loops and run QA."""
    p = _project(db, project_id)
    if p.graph_status == "running":
        raise HTTPException(409, "the graph is already being built")
    if p.extract_status != "done":
        raise HTTPException(400, "extract the sheets first: the graph joins what extraction found")
    p.graph_status = "running"
    db.commit()
    await queue.enqueue_graph(p.id, background)
    return _summary(db, p)


def _graph(p: Project) -> dict[str, Any]:
    g = tasks.load_json(tasks.graph_key(p.id))
    if g is None:
        raise HTTPException(404, "the graph has not been built yet")
    return g


@app.get("/projects/{project_id}/graph")
def get_graph(project_id: uuid.UUID, db: DB) -> dict[str, Any]:
    """Pairs, unmatched and broken connectors, lines across sheets, loops and QA findings."""
    p = _project(db, project_id)
    g = _graph(p)
    return {"status": p.graph_status, "report": p.graph_report, **g}


@app.get("/projects/{project_id}/lines/{line_no}/trace")
def trace_line(project_id: uuid.UUID, line_no: str, db: DB, plant: str | None = None) -> dict[str, Any]:
    """The sheets a line runs through, in flow order where connector directions say so.

    Plants built to the same design reuse line numbers; `plant` (primary / alternate) picks one."""
    from drawingiq.pipeline import graph as G

    g = _graph(_project(db, project_id))
    return G.trace_line(line_no, g["lines"], g["pairing"]["pairs"], plant)


@app.get("/sheets/{sheet_id}/connections")
def sheet_connections(sheet_id: uuid.UUID, db: DB) -> dict[str, Any]:
    """This sheet's connectors and the sheets upstream and downstream of it."""
    from drawingiq.pipeline import graph as G

    sh = db.get(Sheet, sheet_id)
    if sh is None:
        raise HTTPException(404, "sheet not found")
    g = _graph(db.get(Project, sh.project_id))
    sid = str(sh.id)

    def mine(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [r for r in rows if r["sheet_id"] == sid]

    pairs = [p for p in g["pairing"]["pairs"] if sid in (p["a"]["sheet_id"], p["b"]["sheet_id"])]
    return {
        "drawing_no": sh.drawing_no,
        **G.neighbours(sh.drawing_no, pairs),
        "pairs": pairs,
        "unmatched": mine(g["pairing"]["unmatched"]),
        "broken": mine(g["pairing"]["broken"]),
        "findings": [f for f in g["findings"] if any(w.get("drawing_no") == sh.drawing_no for w in f["where"])],
    }


# ---------------------------------------------------------------- step 8: the project document

@app.post("/projects/{project_id}/document", response_model=S.ProjectSummary, status_code=202)
async def run_document(project_id: uuid.UUID, background: BackgroundTasks, db: DB):
    """Write the drawing-by-drawing project document from accepted items and the cross-sheet graph."""
    p = _project(db, project_id)
    if p.document_status == "running":
        raise HTTPException(409, "the document is already being written")
    if p.extract_status != "done":
        raise HTTPException(400, "extract the sheets first: the document is written from what extraction found")
    p.document_status = "running"
    db.commit()
    await queue.enqueue_document(p.id, background)
    return _summary(db, p)


@app.get("/projects/{project_id}/document.docx")
def project_document(project_id: uuid.UUID, db: DB):
    """The last generated project document."""
    from drawingiq.pipeline.report import safe_filename

    p = _project(db, project_id)
    data = get_storage().get_optional(tasks.document_key(p.id))
    if data is None:
        raise HTTPException(404, "the project document has not been written yet")
    stamp = ((p.document_report or {}).get("generated") or "")[:10]
    name = safe_filename(f"{p.name} P&ID project document {stamp}".strip()) + ".docx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- step 9: Excel registers

@app.get("/projects/{project_id}/registers.xlsx")
def project_registers(project_id: uuid.UUID, db: DB):
    """Line list, equipment, instruments, valves, I/O estimate, take-off, interfaces and QA log.

    Written with the project document (POST /projects/{id}/document)."""
    from drawingiq.pipeline.report import safe_filename

    p = _project(db, project_id)
    data = get_storage().get_optional(tasks.document_key(p.id, "registers.xlsx"))
    if data is None:
        raise HTTPException(404, "the registers have not been written yet: write the project document")
    stamp = ((p.document_report or {}).get("generated") or "")[:10]
    name = safe_filename(f"{p.name} P&ID registers {stamp}".strip()) + ".xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- settings: AI model providers

class AIProviderUpdate(BaseModel):
    api_key: str | None = None          # write-only: never returned
    clear_key: bool = False
    model: str | None = None
    base_url: str | None = None
    options: dict[str, str] | None = None
    enabled: bool | None = None


class AIPolicyUpdate(BaseModel):
    allow_drawing_data: bool


class AIDefaultUpdate(BaseModel):
    provider: str | None


class AIPrompt(BaseModel):
    prompt: str
    provider: str | None = None


def _ai_settings(db: Session) -> dict[str, Any]:
    from drawingiq.ai import store

    d = store.default_provider(db)
    return {"providers": store.all_public(db), "default": d.provider if d else None, "policy": store.policy(db)}


@app.get("/settings/ai")
def get_ai_settings(db: DB) -> dict[str, Any]:
    """Configured AI providers (keys shown only as their last characters), the default and the data policy."""
    return _ai_settings(db)


@app.put("/settings/ai/providers/{provider}")
def put_ai_provider(provider: str, body: AIProviderUpdate, db: DB) -> dict[str, Any]:
    from drawingiq.ai import store

    try:
        store.update(db, provider, body.model_dump(exclude_unset=True))
    except KeyError:
        raise HTTPException(404, f"unknown provider {provider}") from None
    db.commit()
    return _ai_settings(db)


@app.post("/settings/ai/providers/{provider}/test")
def test_ai_provider(provider: str, db: DB) -> dict[str, Any]:
    """Check the stored key by listing the provider's models. Sends no drawing data and spends no tokens."""
    from drawingiq.ai import store

    try:
        store.test(db, provider)
    except KeyError:
        raise HTTPException(404, f"unknown provider {provider}") from None
    db.commit()
    return _ai_settings(db)


@app.put("/settings/ai/default")
def put_ai_default(body: AIDefaultUpdate, db: DB) -> dict[str, Any]:
    from drawingiq.ai import store

    try:
        store.set_default(db, body.provider)
    except KeyError:
        raise HTTPException(404, f"unknown provider {body.provider}") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    db.commit()
    return _ai_settings(db)


@app.put("/settings/ai/policy")
def put_ai_policy(body: AIPolicyUpdate, db: DB) -> dict[str, Any]:
    from drawingiq.ai import store

    store.set_policy(db, body.model_dump())
    db.commit()
    return _ai_settings(db)


@app.post("/settings/ai/try")
def try_ai(body: AIPrompt, db: DB) -> dict[str, Any]:
    """A text-only prompt to the default model (or the one named), to check the setup end to end."""
    from drawingiq.ai import store
    from drawingiq.ai.providers import ProviderError

    if not body.prompt.strip():
        raise HTTPException(400, "write a prompt")
    try:
        return store.ask(db, body.prompt[:4000], provider=body.provider)
    except ProviderError as exc:
        raise HTTPException(400, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None



# ---------------------------------------------------------------- sign-in

class LoginBody(BaseModel):
    email: str
    password: str


@app.post("/auth/login")
def login(body: LoginBody, request: Request, db: DB) -> JSONResponse:
    from drawingiq import auth

    who = auth.client_address(request)
    wait = max(auth.limiter.blocked(who), auth.all_limiter.blocked("*"))
    if wait:
        raise HTTPException(429, f"too many attempts; try again in {int(wait) + 1} s")
    user = auth.find_user(db, body.email)
    if user is None or not auth.verify_password(body.password, user.password_hash):
        auth.limiter.fail(who)
        auth.all_limiter.fail("*")
        raise HTTPException(401, "email or password is not right")
    auth.limiter.clear(who)
    auth.touch_login(db, user)
    resp = JSONResponse({"email": user.email})
    # Secure when the request reached us over HTTPS (a tunnel or proxy says so in X-Forwarded-Proto)
    secure = get_settings().cookie_secure or request.headers.get("x-forwarded-proto", "").startswith("https")
    resp.set_cookie(auth.COOKIE, auth.make_token(user), max_age=get_settings().session_hours * 3600,
                    httponly=True, samesite="lax", secure=secure, path="/")
    return resp


@app.post("/auth/logout")
def logout() -> JSONResponse:
    from drawingiq import auth

    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path="/")
    return resp


@app.get("/auth/me")
def me(request: Request, db: DB) -> dict[str, Any]:
    from drawingiq import auth

    user = auth.read_token(db, request.cookies.get(auth.COOKIE))
    if user is None:
        if not get_settings().auth_required:
            return {"email": None, "auth_required": False}
        raise HTTPException(401, "sign in required")
    return {"email": user.email, "auth_required": get_settings().auth_required}
