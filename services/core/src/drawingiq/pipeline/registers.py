"""Excel registers (step 9): line list, equipment list, instrument index, valve list, I/O estimate,
take-off by level, interfaces and the QA log, in one workbook.

Unlike the project document, the registers are working lists: every item not rejected in review is
listed, with a Review column (accepted / pending) to filter on, so an engineer can work through what
is still unchecked. Rows are built by `register_rows` as plain data; `registers_xlsx` writes them.
"""

from __future__ import annotations

import io
from collections import Counter
from typing import Any

from drawingiq.pipeline.project_doc import PLANT, SAFETY_NOTE, short
from drawingiq.pipeline.report import ACCEPTED, LOCATION, describe_instrument

PRODUCER = "registers@0.1"
MODULATING_VALVES = {"FV", "TV", "PV", "LV", "FCV", "TCV", "LCV"}


def review(state: str) -> str:
    return "accepted" if state in ACCEPTED else "pending" if state == "needs_review" else state


def io_estimate(letters: str) -> str | None:
    """DCS signal type estimated from the tag's ISA function, when no I/O hexagon was read."""
    if not letters or len(letters) < 2:
        return None
    rest = letters[1:]
    if letters in MODULATING_VALVES:
        return "AO"
    if rest in ("V", "Y") or letters in ("XV", "UV", "HV"):
        return "DO"
    if letters == "TE":
        return "RTD"
    if rest.endswith("T"):
        return "AI"
    if rest.endswith(("S", "SH", "SL", "SHH", "SLL")):
        return "DI"
    return None


def register_rows(facts: dict[str, Any], sheets: list[dict[str, Any]], pack: dict[str, Any] | None) -> dict[str, Any]:
    """Every register as a header and rows. `sheets` carry their nodes (all review states)."""
    codes = (pack or {}).get("codes") or {}
    fluids = codes.get("fluid") or {}
    prefixes = codes.get("equipment_prefix") or {}
    specs = codes.get("valve_spec") or {}
    plant_of = {sf["drawing_no"]: sf["plant"] for ch in facts["chapters"] for sf in ch["sheets"]}

    def where(s: dict[str, Any]) -> list[str]:
        return [short(s["drawing_no"]), PLANT.get(plant_of.get(s["drawing_no"], "primary"), "")]

    live = [(s, n) for s in sheets for n in s["nodes"] if n["review_state"] != "rejected"]

    # one row per tag and drawing (a tank is often labelled more than once); accepted if any label is
    eq: dict[tuple[str, str], dict[str, Any]] = {}
    for s, n in live:
        if n["type"] == "Equipment" and n["key"]:
            e = eq.setdefault((n["key"], s["drawing_no"]), {"s": s, "labels": 0, "accepted": False})
            e["labels"] += 1
            e["accepted"] |= n["review_state"] in ACCEPTED
    equipment = [[tag, tag.split("-")[0], prefixes.get(tag.split("-")[0]) or "", *where(e["s"]), e["labels"],
                  "accepted" if e["accepted"] else "pending"] for (tag, _d), e in eq.items()]

    instruments, io_rows = [], []
    for s, n in live:
        if n["type"] != "Instrument" or not n["key"]:
            continue
        a = n["attrs"]
        letters = a.get("letters") or ""
        loc = a.get("location")
        instruments.append([n["key"], letters, describe_instrument(letters), a.get("loop") or "",
                            LOCATION.get(loc, loc or ""), *where(s), review(n["review_state"]),
                            round(n.get("confidence") or 0, 2)])
        sig = io_estimate(letters)
        if sig:
            io_rows.append([n["key"], describe_instrument(letters), sig, *where(s), review(n["review_state"])])

    valves = []
    for s, n in live:
        if n["type"] != "Valve":
            continue
        a = n["attrs"]
        spec = f"{a.get('type')}-{a.get('spec')}" if a.get("type") else ""
        valves.append([n["key"] or "", a.get("size") or "", spec, specs.get(spec) or "",
                       (a.get("symbol") or "").split(" / ")[0], a.get("extra") or "", a.get("line_number") or "",
                       *where(s), review(n["review_state"]), a.get("review") or ""])

    lines = [[ln["line_no"], PLANT.get(ln.get("plant") or "primary", ""), ln.get("fluid") or "",
              fluids.get(ln.get("fluid") or "") or "", ln.get("size") or "", ln.get("material") or "",
              ln.get("temp_class") or "", ln.get("insulation") or "", ln.get("origin") or "",
              {True: "yes", False: "no", None: ""}[ln.get("origin_present")], len(ln["sheets"]),
              ", ".join(short(d) for d in ln["sheets"]), ", ".join(ln["conflicts"])]
             for ln in facts["lines"]]

    kinds = ("line_numbers", "instruments", "valves", "fittings", "equipment")
    t = facts["takeoff"]

    def level(name: str, kind: str, x: dict[str, int]) -> list[Any]:
        row: list[Any] = [kind, name]
        for k in kinds:
            row += [x[k], x[f"{k}_pending"], x[k] + x[f"{k}_pending"]]
        return row

    takeoff = [level("Project", "project", t["project"])]
    takeoff += [level(PLANT.get(p, p), "plant", v) for p, v in t["plants"].items()]
    takeoff += [level(s, "series", v) for s, v in t["series"].items()]
    takeoff += [level(short(r["sheet"]), "sheet", r) for r in t["sheets"]]

    interfaces = [[sf["short"], PLANT.get(sf["plant"], ""), i["direction"], short(i["other_sheet"]), i["fluid"] or "",
                   i["fluid_meaning"] or "", i["line_no"] or "", i["status"],
                   short(i["counterpart"]) if i.get("counterpart") else ""]
                  for ch in facts["chapters"] for sf in ch["sheets"] for i in sf["interfaces"]]

    qa = [[f["severity"], f["rule"], f["text"].replace("KMS-PR-PID-", ""),
           ", ".join(sorted({short(w.get("drawing_no")) for w in f["where"] if w.get("drawing_no")}))]
          for f in sorted(facts["findings"], key=lambda f: (f["severity"] != "warning", f["rule"]))]

    def by_tag(rows: list[list[Any]]) -> list[list[Any]]:
        return sorted(rows, key=lambda r: (str(r[0]), str(r[1])))

    return {
        "Line list": (["Line no.", "Plant", "Fluid", "Fluid meaning", "Size", "Material", "Temp. class", "Insulation",
                       "Numbered on", "Shown there", "Sheets", "Drawings", "Labels differ in"], lines),
        "Equipment": (["Tag", "Prefix", "Type", "Drawing", "Plant", "Labels", "Review"], by_tag(equipment)),
        "Instruments": (["Tag", "Letters", "Function", "Loop", "Location", "Drawing", "Plant", "Review", "Confidence"],
                        by_tag(instruments)),
        "Valves": (["Tag", "Size", "Spec code", "Spec meaning", "Symbol", "Extra", "Line number", "Drawing", "Plant",
                    "Review", "Note"], sorted(valves, key=lambda r: (r[7], r[2], r[1], r[0]))),
        "IO estimate": (["Tag", "Function", "Signal (estimated)", "Drawing", "Plant", "Review"], by_tag(io_rows)),
        "Take-off": (["Level", "Name"] + [f"{k.replace('_', ' ').capitalize()} {w}" for k in kinds
                                           for w in ("accepted", "pending", "total")], takeoff),
        "Interfaces": (["Drawing", "Plant", "Flow", "Other drawing", "Fluid", "Fluid meaning", "Line", "Status",
                        "Same title as"], interfaces),
        "QA log": (["Severity", "Rule", "Finding", "Drawings"], qa),
    }


def registers_xlsx(facts: dict[str, Any], sheets: list[dict[str, Any]], pack: dict[str, Any] | None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    regs = register_rows(facts, sheets, pack)
    wb = Workbook()
    readme = wb.active
    readme.title = "Read me"
    p = facts["project"]
    counts = Counter({name: len(rows) for name, (_h, rows) in regs.items()})
    info = [
        [f"{p['name']} — P&ID registers"],
        [f"Client: {p.get('client') or '—'}"],
        [f"Generated {facts['generated']} by DrawingIQ ({PRODUCER})"],
        [SAFETY_NOTE],
        [""],
        [("Every item not rejected in review is listed. Filter the Review column: 'accepted' items are confident "
          "or checked by an engineer; 'pending' items still wait for review in the app.")],
        [("The IO estimate infers a DCS signal type from each tag's ISA function (transmitter: AI, control "
          "valve: AO, on/off valve: DO, switch: DI). No I/O hexagons were read; check against the I/O list.")],
        [("Line list: one row per line number and plant (MSM2 reuses MSM1's numbers). 'Numbered on' is the "
          "originating drawing from the number; 'Shown there' says whether that drawing is uploaded and shows it.")],
        ["Equipment: one row per tag and drawing; 'Labels' counts how often the tag is written on that drawing."],
        [""],
        ["Sheet", "Rows"],
        *[[name, n] for name, n in counts.items()],
    ]
    for row in info:
        readme.append(row)
    readme["A1"].font = Font(bold=True, size=14)
    readme["A4"].font = Font(bold=True)
    readme.column_dimensions["A"].width = 120
    for r in (4, 6, 7, 8, 9):
        readme.cell(r, 1).alignment = Alignment(wrap_text=True, vertical="top")

    head_fill = PatternFill("solid", fgColor="DDE6F0")
    for name, (header, rows) in regs.items():
        ws = wb.create_sheet(name)
        ws.append(header)
        for row in rows:
            ws.append(row)
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = head_fill
        ws.freeze_panes = "A2"
        if rows:
            ws.auto_filter.ref = f"A1:{get_column_letter(len(header))}{len(rows) + 1}"
        for i, h in enumerate(header, start=1):
            longest = max([len(str(h))] + [len(str(r[i - 1])) for r in rows[:500]])
            ws.column_dimensions[get_column_letter(i)].width = min(60, max(8, longest + 2))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
