"""Stage 1 — ingest and classify a single PDF page.

Decides what kind of page it is (register, vector with text, vector with outlined
text, scanned, blank) and reads its drawing number from the text layer when one
exists. Pure function over a PyMuPDF page: no database, no storage.
"""

from dataclasses import asdict, dataclass, field

import pymupdf

from drawingiq.models import PageKind
from drawingiq.pipeline.drawing_no import find_drawing_numbers

PRODUCER = "probe@0.1"

# Words that belong to the title-block template, not to the drawing itself.
# Pages whose only text is this template + a drawing stamp have outlined drawing text.
TEMPLATE_WORDS_LIMIT = 150
REGISTER_MIN_DRAWING_NOS = 5
BLANK_MAX_PATHS = 20


@dataclass
class PageProbe:
    page_index: int
    width: float
    height: float
    rotation: int
    text_chars: int
    word_count: int
    path_count: int
    image_count: int
    image_coverage: float
    kind: PageKind
    drawing_no: str | None
    drawing_nos_on_page: list[str] = field(default_factory=list)
    stamp_extra: list[str] = field(default_factory=list)  # words next to the stamp, e.g. "New TMS Tank"

    def to_json(self) -> dict:
        d = asdict(self)
        d["kind"] = self.kind.value
        d["producer"] = PRODUCER
        return d


def _image_coverage(page: pymupdf.Page) -> float:
    area = page.rect.width * page.rect.height or 1.0
    covered = 0.0
    for info in page.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        covered += max(0.0, x1 - x0) * max(0.0, y1 - y0)
    return min(1.0, covered / area)


def probe_page(page: pymupdf.Page) -> PageProbe:
    text = page.get_text()
    words = page.get_text("words")
    paths = page.get_drawings()
    images = page.get_images()
    coverage = _image_coverage(page)
    nos = find_drawing_numbers(text)

    if len(nos) >= REGISTER_MIN_DRAWING_NOS and len(words) > TEMPLATE_WORDS_LIMIT:
        kind = PageKind.register
    elif coverage > 0.5 and len(paths) < 500:
        kind = PageKind.scanned
    elif len(paths) <= BLANK_MAX_PATHS and not images and len(words) < 5:
        kind = PageKind.blank
    elif len(words) > TEMPLATE_WORDS_LIMIT:
        kind = PageKind.vector_text
    else:
        kind = PageKind.vector_outlined

    drawing_no = nos[0] if kind != PageKind.register and nos else None
    stamp_extra: list[str] = []
    if drawing_no:
        # The stamp is one text line; keep what follows the number on that line.
        for line in text.splitlines():
            if drawing_no in line or drawing_no.replace("-", "") in line.replace("-", ""):
                tail = line.split(drawing_no, 1)[-1].lstrip("_- ")
                stamp_extra = [w for w in tail.split() if w]
                break

    return PageProbe(
        page_index=page.number,
        width=round(page.rect.width, 1),
        height=round(page.rect.height, 1),
        rotation=page.rotation,
        text_chars=len(text),
        word_count=len(words),
        path_count=len(paths),
        image_count=len(images),
        image_coverage=round(coverage, 3),
        kind=kind,
        drawing_no=drawing_no,
        drawing_nos_on_page=nos if kind == PageKind.register else [],
        stamp_extra=stamp_extra,
    )
