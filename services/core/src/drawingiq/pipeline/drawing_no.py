"""Drawing-number patterns and helpers (Kaneka KMS convention, configurable later per pack).

Register rows carry the full number:      KMS-PR-PID-600-07-002
Page stamps carry a short sheet suffix:   KMS-PR-PID-600-07-2 CW,RW Distribution (2-2)
or none at all:                           KMS-PR-PID-700-02 / KMS-PR-PID-310-05_A18
All normalise to the canonical form:      KMS-PR-PID-600-07-002 (suffix defaults to 001)
"""

import re

DRAWING_NO_RE = re.compile(
    r"\b([A-Z]{2,5}-[A-Z]{2}-[A-Z]{2,4})-(\d{3})-(\d{2})(?:-(\d{1,3})(?![\d.]))?"
)


def _canon(m: re.Match) -> str:
    sheet = int(m.group(4)) if m.group(4) else 1
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}-{sheet:03d}"


def find_drawing_numbers(text: str) -> list[str]:
    """All canonical drawing numbers in `text`, in order, de-duplicated."""
    seen: dict[str, None] = {}
    for m in DRAWING_NO_RE.finditer(text):
        seen[_canon(m)] = None
    return list(seen)


def normalise(drawing_no: str) -> str | None:
    found = find_drawing_numbers(drawing_no)
    return found[0] if found else None


def series_of(drawing_no: str) -> str | None:
    """'KMS-PR-PID-710-05-001' -> '710'."""
    m = DRAWING_NO_RE.search(drawing_no)
    return m.group(2) if m else None


def unit_series_of(drawing_no: str) -> str | None:
    """Unit/area series: '710' (MSM2 counterpart) belongs to unit '700'."""
    s = series_of(drawing_no)
    return f"{s[0]}00" if s else None
