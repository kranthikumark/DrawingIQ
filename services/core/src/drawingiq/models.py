"""Database schema.

Relational tables hold projects, files, sheets and review history. The plant graph
lives in the same database as typed `nodes` and `edges`; every graph item carries
provenance (sheet, bbox, source, confidence, review state, producer version).
"""

import enum
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Enum, Float, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from drawingiq.db import Base

Json = JSON().with_variant(JSONB(), "postgresql")


def _now() -> datetime:
    return datetime.now(UTC)


class FileRole(enum.StrEnum):
    legend = "legend"          # legend / register PDF: becomes the project rulebook
    drawings = "drawings"      # drawing set


class SheetStatus(enum.StrEnum):
    queued = "queued"
    processing = "processing"
    done = "done"
    failed = "failed"


class PageKind(enum.StrEnum):
    register = "register"              # drawing list with a real text layer
    vector_text = "vector_text"        # vector drawing with selectable drawing text
    vector_outlined = "vector_outlined"  # vector drawing, text drawn as strokes (Kaneka)
    scanned = "scanned"                # raster image of a drawing
    blank = "blank"


class Source(enum.StrEnum):
    geometry = "geometry"
    glyph = "glyph"
    text_layer = "text_layer"
    ocr = "ocr"
    vision = "vision"
    human = "human"


class ReviewState(enum.StrEnum):
    auto = "auto"
    needs_review = "needs_review"
    approved = "approved"
    corrected = "corrected"
    rejected = "rejected"


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    client: Mapped[str | None] = mapped_column(String(200))
    # Project pack (legend.json) once confirmed by an engineer.
    pack: Mapped[dict[str, Any] | None] = mapped_column(Json)
    # Text layer (glyph dictionary + decoded sheets): idle / building / decoding / done / failed
    text_status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")
    text_report: Mapped[dict[str, Any] | None] = mapped_column(Json)
    # Legend reading (symbols + code tables from legend sheets): idle / running / done / failed
    legend_status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")
    legend_report: Mapped[dict[str, Any] | None] = mapped_column(Json)
    # Sheet extraction (instruments, valves, tags, links): idle / running / done / failed
    extract_status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")
    extract_report: Mapped[dict[str, Any] | None] = mapped_column(Json)
    # cross-sheet graph (step 7)
    graph_status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")
    graph_report: Mapped[dict[str, Any] | None] = mapped_column(Json)
    # the project document (step 8)
    document_status: Mapped[str] = mapped_column(String(20), default="idle", server_default="idle")
    document_report: Mapped[dict[str, Any] | None] = mapped_column(Json)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    files: Mapped[list["SourceFile"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    sheets: Mapped[list["Sheet"]] = relationship(back_populates="project", cascade="all, delete-orphan")
    register: Mapped[list["RegisterEntry"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class SourceFile(Base):
    __tablename__ = "source_files"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    role: Mapped[FileRole] = mapped_column(Enum(FileRole, native_enum=False))
    filename: Mapped[str] = mapped_column(String(400))
    storage_key: Mapped[str] = mapped_column(String(500))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    meta: Mapped[dict[str, Any] | None] = mapped_column(Json)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    project: Mapped[Project] = relationship(back_populates="files")
    sheets: Mapped[list["Sheet"]] = relationship(back_populates="file", cascade="all, delete-orphan")


class Sheet(Base):
    """One page of an uploaded PDF. Unit of processing: one job per sheet."""

    __tablename__ = "sheets"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("source_files.id", ondelete="CASCADE"), index=True)
    page_index: Mapped[int] = mapped_column(Integer)
    status: Mapped[SheetStatus] = mapped_column(Enum(SheetStatus, native_enum=False), default=SheetStatus.queued)
    error: Mapped[str | None] = mapped_column(Text)

    kind: Mapped[PageKind | None] = mapped_column(Enum(PageKind, native_enum=False))
    drawing_no: Mapped[str | None] = mapped_column(String(100), index=True)
    title: Mapped[str | None] = mapped_column(String(400))
    series: Mapped[str | None] = mapped_column(String(10))       # e.g. "700"
    unit_series: Mapped[str | None] = mapped_column(String(10))  # e.g. "700" for 700 and 710
    probe: Mapped[dict[str, Any] | None] = mapped_column(Json)
    text_stats: Mapped[dict[str, Any] | None] = mapped_column(Json)   # decoded text + geometry counts
    extract_stats: Mapped[dict[str, Any] | None] = mapped_column(Json)  # instruments, valves, tags found
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    project: Mapped[Project] = relationship(back_populates="sheets")
    file: Mapped[SourceFile] = relationship(back_populates="sheets")


class RegisterEntry(Base):
    """A row of the project's drawing register (drawing list)."""

    __tablename__ = "register_entries"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    row_no: Mapped[int] = mapped_column(Integer)
    drawing_no: Mapped[str] = mapped_column(String(100), index=True)
    description: Mapped[str | None] = mapped_column(String(400))
    variant: Mapped[str] = mapped_column(String(20), default="primary")  # primary / alternate (e.g. MSM2)
    remarks: Mapped[str | None] = mapped_column(String(400))

    project: Mapped[Project] = relationship(back_populates="register")


class Node(Base):
    __tablename__ = "nodes"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    sheet_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sheets.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40), index=True)   # Equipment, Line, Valve, Instrument, ...
    key: Mapped[str | None] = mapped_column(String(200), index=True)  # tag / line number
    attrs: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    bbox: Mapped[list[float] | None] = mapped_column(Json)       # [x0, y0, x1, y1] in PDF points
    source: Mapped[Source] = mapped_column(Enum(Source, native_enum=False))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    review_state: Mapped[ReviewState] = mapped_column(Enum(ReviewState, native_enum=False), default=ReviewState.needs_review)
    producer: Mapped[str] = mapped_column(String(100))           # module@version or model/prompt version
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Edge(Base):
    __tablename__ = "edges"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    sheet_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sheets.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(40), index=True)   # flows_to, part_of, on_segment, ...
    src_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"), index=True)
    dst_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"), index=True)
    attrs: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    source: Mapped[Source] = mapped_column(Enum(Source, native_enum=False))
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    review_state: Mapped[ReviewState] = mapped_column(Enum(ReviewState, native_enum=False), default=ReviewState.needs_review)
    producer: Mapped[str] = mapped_column(String(100))


class SymbolState(enum.StrEnum):
    proposed = "proposed"      # read from a legend sheet, not yet checked
    confirmed = "confirmed"    # an engineer checked crop and name
    rejected = "rejected"      # not a symbol (leader line, title-block cell, ...)


class SymbolClass(Base):
    """A graphical symbol defined on a legend sheet: what step 5 looks for on drawings."""
    __tablename__ = "symbol_classes"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    sheet_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sheets.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(300))
    legend_text: Mapped[str] = mapped_column(String(300))       # description as read from the sheet
    section: Mapped[str | None] = mapped_column(String(200))    # heading above it on the sheet
    category: Mapped[str | None] = mapped_column(String(60))    # pack category (piping, sensor_valve, ...)
    pack_name: Mapped[str | None] = mapped_column(String(300))  # matching name in the pack, if any
    bbox: Mapped[list[float]] = mapped_column(Json)             # display coordinates on the legend sheet (pt)
    signature: Mapped[dict[str, Any]] = mapped_column(Json)
    tags: Mapped[list[str]] = mapped_column(Json, default=list)
    order_no: Mapped[int] = mapped_column(Integer, default=0)
    state: Mapped[SymbolState] = mapped_column(Enum(SymbolState, native_enum=False), default=SymbolState.proposed)
    producer: Mapped[str] = mapped_column(String(100))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ReviewEvent(Base):
    __tablename__ = "review_events"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    node_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("nodes.id", ondelete="CASCADE"))
    edge_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("edges.id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(String(20))   # accept / correct / reject
    before: Mapped[dict[str, Any] | None] = mapped_column(Json)
    after: Mapped[dict[str, Any] | None] = mapped_column(Json)
    reviewer: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AIProvider(Base):
    """An AI model provider the engineer has configured (Settings). The API key is stored encrypted."""

    __tablename__ = "ai_providers"
    provider: Mapped[str] = mapped_column(String(40), primary_key=True)    # openai, gemini, copilot, ...
    enabled: Mapped[bool] = mapped_column(default=True)
    is_default: Mapped[bool] = mapped_column(default=False)
    model: Mapped[str | None] = mapped_column(String(200))
    base_url: Mapped[str | None] = mapped_column(String(500))
    options: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)   # e.g. Azure deployment, api version
    api_key_enc: Mapped[str | None] = mapped_column(Text)
    key_hint: Mapped[str | None] = mapped_column(String(12))             # last characters, for display
    status: Mapped[str] = mapped_column(String(20), default="untested")  # untested / ok / failed
    status_detail: Mapped[str | None] = mapped_column(Text)
    models_available: Mapped[list[str]] = mapped_column(Json, default=list)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AppSetting(Base):
    """Small application-wide settings (the AI data policy, ...)."""

    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)


class User(Base):
    """Someone who can sign in. Only a salted scrypt hash of the password is stored."""

    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
