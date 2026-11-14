"""Parse a drawing register (drawing list) page that has a real text layer.

The table is read by position: header cells give the column centres, the "No"
column gives the row centres, and every other text line goes to the nearest
column and row. This keeps working when a row has only an MSM2 drawing, or a
remark that sits half a line above its row.
"""

from dataclasses import dataclass
from itertools import pairwise

import pymupdf

from drawingiq.pipeline.drawing_no import find_drawing_numbers

# Header labels (lower-case prefixes) -> column name.
HEADERS = {
    "no": "row",
    "kms": "primary_no",
    "msm 2 drawing": "alternate_no",
    "description kms": "primary_desc",
    "description msm": "alternate_desc",
    "document": "revision",
    "revision": "revision",
    "tick": "tick",
    "remarks": "remarks",
}


@dataclass
class RegisterRow:
    row_no: int
    drawing_no: str
    variant: str  # "primary" or "alternate"
    description: str | None
    remarks: str | None


@dataclass
class _Line:
    text: str
    xc: float
    yc: float


def _lines(page: pymupdf.Page) -> list[_Line]:
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(s["text"] for s in line["spans"]).strip()
            if text:
                x0, y0, x1, y1 = line["bbox"]
                out.append(_Line(text, (x0 + x1) / 2, (y0 + y1) / 2))
    return out


def _header_columns(lines: list[_Line]) -> tuple[dict[str, float], float]:
    """Column centres keyed by column name, and the y of the header's lowest cell."""
    cols: dict[str, float] = {}
    header_y = 0.0
    for ln in lines:
        low = ln.text.lower()
        for prefix, name in sorted(HEADERS.items(), key=lambda kv: -len(kv[0])):
            if (low == prefix or low.startswith(prefix + " ")) and name not in cols:
                cols[name] = ln.xc
                header_y = max(header_y, ln.yc)
                break
    return cols, header_y


def parse_register_page(page: pymupdf.Page) -> list[RegisterRow]:
    lines = _lines(page)
    cols, header_y = _header_columns(lines)
    if not {"row", "primary_no"} <= cols.keys():
        return []

    def nearest_col(x: float) -> str:
        return min(cols, key=lambda c: abs(cols[c] - x))

    rows: dict[float, int] = {}
    for ln in lines:
        if ln.yc > header_y and ln.text.isdigit() and nearest_col(ln.xc) == "row":
            rows[ln.yc] = int(ln.text)
    if not rows:
        return []
    row_ys = sorted(rows)
    pitch = min((b - a for a, b in pairwise(row_ys)), default=12.0)

    cells: dict[int, dict[str, list[str]]] = {rows[y]: {} for y in row_ys}
    for ln in lines:
        if ln.yc <= header_y:
            continue
        y = min(row_ys, key=lambda ry: abs(ry - ln.yc))
        if abs(y - ln.yc) > pitch * 0.75:
            continue
        col = nearest_col(ln.xc)
        if col == "row":
            continue
        # Drawing numbers are recognised by pattern, not position.
        if find_drawing_numbers(ln.text):
            col = col if col in ("primary_no", "alternate_no") else "primary_no"
        cells[rows[y]].setdefault(col, []).append(ln.text)

    out: list[RegisterRow] = []
    for row_no, c in cells.items():
        remarks = " ".join(c.get("remarks", [])) or None
        for variant in ("primary", "alternate"):
            for raw in c.get(f"{variant}_no", []):
                for no in find_drawing_numbers(raw):
                    desc = " ".join(c.get(f"{variant}_desc", [])) or None
                    out.append(RegisterRow(row_no, no, variant, desc, remarks))
    return out
