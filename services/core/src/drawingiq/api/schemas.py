import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from drawingiq.models import FileRole, PageKind, SheetStatus, SymbolState


class ProjectCreate(BaseModel):
    name: str
    client: str | None = None
    pack_template: str | None = "kaneka"


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    client: str | None
    created_at: datetime


class ProjectSummary(ProjectOut):
    file_count: int
    sheet_count: int
    sheets_by_status: dict[str, int]
    pack_confirmed: bool
    text_status: str
    text_report: dict[str, Any] | None
    legend_status: str
    legend_report: dict[str, Any] | None
    extract_status: str
    extract_report: dict[str, Any] | None
    graph_status: str = "idle"
    graph_report: dict[str, Any] | None = None
    document_status: str = "idle"
    document_report: dict[str, Any] | None = None


class FileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    role: FileRole
    filename: str
    size_bytes: int
    page_count: int | None
    created_at: datetime


class SheetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    file_id: uuid.UUID
    page_index: int
    status: SheetStatus
    error: str | None
    kind: PageKind | None
    drawing_no: str | None
    title: str | None
    series: str | None
    unit_series: str | None
    probe: dict[str, Any] | None
    text_stats: dict[str, Any] | None
    extract_stats: dict[str, Any] | None = None


class RegisterEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    row_no: int
    drawing_no: str
    description: str | None
    variant: str
    remarks: str | None


class CoverageRow(BaseModel):
    drawing_no: str
    description: str | None
    variant: str
    remarks: str | None
    present: bool
    sheet_ids: list[uuid.UUID]


class Coverage(BaseModel):
    register_count: int
    present: int
    missing: list[CoverageRow]
    rows: list[CoverageRow]
    unregistered: list[SheetOut]   # drawing pages whose number is not in the register
    unidentified: list[SheetOut]   # drawing pages with no readable drawing number
    duplicates: dict[str, list[uuid.UUID]]


class LineNumberIn(BaseModel):
    text: str


class GlyphOut(BaseModel):
    id: int
    label: str | None
    label_source: str | None
    confidence: float
    count: int
    in_text: int
    votes: dict[str, int]
    has_image: bool


class GlyphList(BaseModel):
    stats: dict[str, Any]
    total: int
    items: list[GlyphOut]


class GlyphLabelIn(BaseModel):
    label: str | None = None
    ignore: bool = False


class TextLayerIn(BaseModel):
    rebuild: bool = True


# ---------- rulebook (Step 4) ----------

class SymbolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    sheet_id: uuid.UUID | None
    name: str
    legend_text: str
    section: str | None
    category: str | None
    pack_name: str | None
    bbox: list[float]
    tags: list[str]
    order_no: int
    state: SymbolState
    paths: int = 0


class SymbolIn(BaseModel):
    name: str | None = None
    category: str | None = None
    state: SymbolState | None = None


class EntryIn(BaseModel):
    table: str
    code: str
    meaning: str | None = None
    set_meaning: bool = False     # write `meaning` (null clears it); otherwise leave the value alone
    confirmed: bool | None = None
    delete: bool = False


class TableIn(BaseModel):
    key: str
    title: str | None = None


class GapIn(BaseModel):
    answer: str | None = None
    resolved: bool = False


class ConfirmIn(BaseModel):
    confirmed: bool = True


# ---------- sheet extraction (Step 5) ----------

class NodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    sheet_id: uuid.UUID | None
    type: str
    key: str | None
    attrs: dict[str, Any]
    bbox: list[float] | None
    source: str
    confidence: float
    review_state: str


# ---------- review (Step 6) ----------

class ReviewIn(BaseModel):
    action: str                         # accept / correct / reject / reopen
    key: str | None = None              # corrected tag / line number
    attrs: dict[str, Any] | None = None  # corrected attributes (merged)
    reviewer: str | None = None


class BulkReviewIn(BaseModel):
    ids: list[uuid.UUID]
    action: str                         # accept / reject
    reviewer: str | None = None
