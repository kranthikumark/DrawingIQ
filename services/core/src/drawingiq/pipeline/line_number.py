"""Parse and validate pipe line numbers against a project pack.

Kaneka format:  Fluid-Size-Material-TempClass-Insulation+Thickness-LineNo
                M99-3"-D9-III-C35-702004
Also handled:   jacketed lines   M99/RW-2"/3"-J1-IV-C35-702008
                fractional sizes A15-1.1/2"-D1-III-C25-301012
                reducer sizes    4"x6"
                no insulation    IA-1"-A1-III-610003

The parser is tolerant of typical OCR/glyph slips in the temperature class
(111 -> III, 1V -> IV, l -> I) and reports what it changed, so the QA stage can
route the item to a zoomed vision check.
"""

import re
from dataclasses import dataclass, field
from typing import Any

SIZE = r'(?:\d+(?:[.\s]\d+)?(?:/\d+)?)"'                      # 3"  1.1/2"  2 1/2"  1/2"  0.75"
SIZE_FIELD = rf"{SIZE}(?:\s*[x/]\s*{SIZE})?"                  # 4"x6"  2"/3"
TEMP = r"[IVl1|]{1,4}"                                        # raw; normalised below

LINE_RE = re.compile(
    rf"""^
    (?P<fluid>[A-Z][A-Z0-9]{{0,9}}(?:/[A-Z][A-Z0-9]{{0,9}})?)   # M99 or M99/RW (jacket)
    \s*-\s*(?P<size>{SIZE_FIELD})
    \s*-\s*(?P<material>[A-Z0-9]\d)
    \s*-\s*(?P<temp>{TEMP})
    (?:\s*-\s*(?P<insulation>[A-Z]{{1,2}})(?P<thickness>\d{{1,3}})?)?
    \s*-\s*(?P<line_no>\d{{6}})
    $""",
    re.VERBOSE,
)

_TEMP_FIX = str.maketrans({"1": "I", "l": "I", "|": "I"})
VALID_TEMP = {"I", "II", "III", "IV"}


@dataclass
class LineNumber:
    raw: str
    fluid: str
    jacket_fluid: str | None
    size: str
    size_in: float | None
    material: str
    temp_class: str
    insulation: str | None
    insulation_mm: int | None
    line_no: str
    origin_series: str           # "700"
    origin_sheet: str            # "02"
    corrections: list[str] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @property
    def canonical(self) -> str:
        fluid = f"{self.fluid}/{self.jacket_fluid}" if self.jacket_fluid else self.fluid
        parts = [fluid, self.size, self.material, self.temp_class]
        if self.insulation:
            parts.append(f"{self.insulation}{self.insulation_mm or ''}")
        parts.append(self.line_no)
        return "-".join(parts)

    @property
    def is_valid(self) -> bool:
        return not self.issues

    def to_json(self) -> dict[str, Any]:
        return {
            "raw": self.raw, "canonical": self.canonical, "fluid": self.fluid,
            "jacket_fluid": self.jacket_fluid, "size": self.size, "size_in": self.size_in,
            "material": self.material, "temp_class": self.temp_class,
            "insulation": self.insulation, "insulation_mm": self.insulation_mm,
            "line_no": self.line_no, "origin_series": self.origin_series,
            "origin_sheet": self.origin_sheet, "corrections": self.corrections,
            "issues": self.issues,
        }


_MIXED_RE = re.compile(r'^(\d+)[.\s]?(\d)/([248])"$')


def normalise_size(size: str) -> str:
    """Write one nominal size the Kaneka way: 2 1/2", 2.1/2", 21/2" -> 2.1/2".

    "21/2" is how a mixed number reads when the space between 2 and 1/2 is too
    narrow to see; no pipe is 10.5" or 5.5", so a trailing single-digit fraction
    is always the fractional part.
    """
    parts = re.split(r'(?<=")\s*([x/])\s*', size)
    out = []
    for part in parts:
        m = _MIXED_RE.match(part)
        if m and int(m[2]) < int(m[3]) and m[1] != "":
            part = f'{m[1]}.{m[2]}/{m[3]}"'
        out.append(part)
    return "".join(out)


def size_to_inches(size: str) -> float | None:
    """'3"' -> 3.0, '1.1/2"' -> 1.5, '1/2"' -> 0.5; reducer/jacket sizes -> the first size."""
    first = re.split(r'(?<=")\s*[x/]\s*', size)[0].rstrip('"')
    m = re.fullmatch(r"(\d+)\.(\d+)/(\d+)", first)          # 1.1/2 = 1 + 1/2
    if m:
        return int(m[1]) + int(m[2]) / int(m[3])
    m = re.fullmatch(r"(\d+)/(\d+)", first)
    if m:
        return int(m[1]) / int(m[2])
    try:
        return float(first)
    except ValueError:
        return None


def _clean(raw: str) -> str:
    s = raw.strip().replace("″", '"').replace("''", '"').replace("”", '"')
    s = re.sub(r"[‐-―]", "-", s)          # unicode dashes
    return s


def parse(raw: str, pack: dict[str, Any] | None = None) -> LineNumber | None:
    """Parse one line number; None if it does not have the line-number shape at all."""
    m = LINE_RE.match(_clean(raw))
    if not m:
        return None

    corrections: list[str] = []
    temp_raw = m["temp"]
    temp = temp_raw.translate(_TEMP_FIX)
    if temp != temp_raw:
        corrections.append(f"temp_class {temp_raw!r} -> {temp!r}")

    fluid, _, jacket = m["fluid"].partition("/")
    line_no = m["line_no"]
    ln = LineNumber(
        raw=raw, fluid=fluid, jacket_fluid=jacket or None, size=normalise_size(m["size"]),
        size_in=size_to_inches(normalise_size(m["size"])), material=m["material"],
        temp_class=temp, insulation=m["insulation"],
        insulation_mm=int(m["thickness"]) if m["thickness"] else None,
        line_no=line_no, origin_series=f"{line_no[0]}00", origin_sheet=line_no[1:3],
        corrections=corrections,
    )
    _repair(ln, pack)
    validate(ln, pack)
    return ln


_LOOKALIKE = {"0": "DOQ", "O": "0D", "D": "0O", "1": "IL", "I": "1L", "L": "1I",
              "8": "B", "B": "8", "5": "S", "S": "5", "2": "Z", "Z": "2", "6": "G", "G": "6"}


def repair_code(value: str, table: dict[str, Any]) -> str | None:
    """The one legend code reachable by swapping look-alike characters, if exactly one."""
    if value in table:
        return value
    options = {value}
    for i, ch in enumerate(value):
        options |= {v[:i] + alt + v[i + 1:] for v in options for alt in _LOOKALIKE.get(ch, "")}
    hits = [o for o in options if o in table]
    return hits[0] if len(hits) == 1 else None


def _repair(ln: LineNumber, pack: dict[str, Any] | None) -> None:
    """Fix glyph-reading slips in coded fields using the legend's code tables (09 -> D9)."""
    if not pack:
        return
    codes = pack.get("codes", {})
    for attr, table in (("fluid", "fluid"), ("jacket_fluid", "fluid"), ("material", "material"),
                        ("insulation", "insulation")):
        value = getattr(ln, attr)
        if not value or value in codes.get(table, {}):
            continue
        fixed = repair_code(value, codes.get(table, {}))
        if fixed:
            setattr(ln, attr, fixed)
            ln.corrections.append(f"{attr} {value!r} -> {fixed!r} (legend code)")


def validate(ln: LineNumber, pack: dict[str, Any] | None) -> None:
    if ln.temp_class not in VALID_TEMP:
        ln.issues.append(f"temp_class {ln.temp_class!r} is not I-IV")
    if ln.size_in is None:
        ln.issues.append(f"size {ln.size!r} not understood")
    if not pack:
        return
    codes = pack.get("codes", {})
    for label, value, table in (
        ("fluid", ln.fluid, "fluid"),
        ("jacket fluid", ln.jacket_fluid, "fluid"),
        ("material", ln.material, "material"),
        ("insulation", ln.insulation, "insulation"),
    ):
        if value and value not in codes.get(table, {}):
            ln.issues.append(f"{label} {value!r} not in legend")
    if ln.insulation and ln.insulation_mm is None and ln.insulation in ("H", "C"):
        ln.issues.append("insulation thickness missing")


LINE_SEARCH_RE = re.compile(
    rf"[A-Z][A-Z0-9/]{{0,20}}\s*-\s*{SIZE_FIELD}\s*-\s*[A-Z0-9]\d\s*-[^\s]*?\d{{6}}"
)


def find_all(text: str, pack: dict[str, Any] | None = None) -> list[LineNumber]:
    """Find every line number in free text (e.g. a page's OCR/glyph output)."""
    out = []
    for m in LINE_SEARCH_RE.finditer(_clean(text)):
        ln = parse(m.group(0), pack)
        if ln:
            out.append(ln)
    return out
