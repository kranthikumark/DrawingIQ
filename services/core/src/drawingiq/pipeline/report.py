"""Counts and a document section for one sheet, from the items an engineer has accepted.

Only nodes whose review state counts as accepted are used: `auto` (confident and
not flagged), `approved` and `corrected`. Items still waiting for review are left
out and the section says how many, so a document never silently includes guesses.
"""

from __future__ import annotations

import io
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any

PRODUCER = "report@0.1"
ACCEPTED = {"auto", "approved", "corrected"}

# ISA-5.1 letters. First letter: measured or initiating variable; later letters: functions.
ISA_FIRST = {
    "A": "Analysis", "B": "Burner, combustion", "C": "Conductivity", "D": "Density", "E": "Voltage",
    "F": "Flow", "G": "Gauging", "H": "Hand", "I": "Current", "J": "Power", "K": "Time", "L": "Level",
    "M": "Moisture", "N": "User's choice", "O": "User's choice", "P": "Pressure", "Q": "Quantity",
    "R": "Radiation", "S": "Speed", "T": "Temperature", "U": "Multivariable", "V": "Vibration",
    "W": "Weight", "X": "Unclassified", "Y": "Event, state", "Z": "Position",
}
ISA_FUNCTION = {
    "A": "alarm", "B": "burner", "C": "controller", "D": "differential", "E": "element", "F": "ratio",
    "G": "gauge", "H": "high", "I": "indicator", "K": "control station", "L": "light", "M": "momentary",
    "O": "orifice", "P": "test point", "Q": "totaliser", "R": "recorder", "S": "switch", "T": "transmitter",
    "V": "valve", "W": "well", "X": "unclassified", "Y": "relay / compute", "Z": "driver / actuator",
}
LOCATION = {"local": "Field mounted", "panel": "Control-room panel", "dcs": "DCS (shared display)",
            "io": "I/O signal", "square": "Other"}


# Tags drawn in bubbles that name a device, not an ISA measurement loop.
DEVICE_TAGS = {"RO": "Restriction orifice", "RD": "Rupture disk", "RV": "Relief valve", "SV": "Safety valve",
               "PCV": "Pressure control valve (self-acting)"}


def variable_of(letters: str) -> str:
    if letters in DEVICE_TAGS:
        return "Line devices"
    return ISA_FIRST.get(letters[:1], "Other") if letters else "Other"


def describe_instrument(letters: str) -> str:
    """'PIC' -> 'Pressure indicator controller'; a modifier letter after the first is folded in."""
    if not letters:
        return ""
    if letters in DEVICE_TAGS:
        return DEVICE_TAGS[letters]
    first = ISA_FIRST.get(letters[0], letters[0])
    rest = letters[1:]
    if rest[:1] == "D" and len(rest) > 1:
        first, rest = f"{first} differential", rest[1:]
    funcs = [ISA_FUNCTION.get(ch, ch) for ch in rest]
    text = " ".join([first] + funcs)
    return text[:1].upper() + text[1:].lower() if text else ""


def _size_key(size: str | None) -> float:
    if not size:
        return 999.0
    s = size.replace('"', "")
    try:
        if "." in s and "/" in s:          # 1.1/2 = one and a half
            whole, frac = s.split(".", 1)
            n, d = frac.split("/")
            return float(whole) + float(n) / float(d)
        if "/" in s:
            n, d = s.split("/")
            return float(n) / float(d)
        return float(s)
    except ValueError:
        return 999.0


def summarise(nodes: list[dict[str, Any]], pack: dict[str, Any] | None) -> dict[str, Any]:
    """Counts by kind from the accepted nodes of one sheet, and what is still pending."""
    accepted = [n for n in nodes if n["review_state"] in ACCEPTED]
    pending = [n for n in nodes if n["review_state"] == "needs_review"]
    rejected = [n for n in nodes if n["review_state"] == "rejected"]
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for n in accepted:
        by_type[n["type"]].append(n)
    codes = (pack or {}).get("codes", {})

    lines: dict[str, dict[str, Any]] = {}
    for n in by_type["LineNumber"]:          # one row per line: labels of one line can differ (jacketed, repeats)
        a = n["attrs"]
        lines.setdefault(a.get("line_no") or n["key"], {
            "line_number": n["key"], "line_no": a.get("line_no"), "fluid": a.get("fluid"),
            "fluid_meaning": (codes.get("fluid") or {}).get(a.get("fluid") or ""),
            "size": a.get("size"), "material": a.get("material"),
            "material_meaning": (codes.get("material") or {}).get(a.get("material") or ""),
            "temp_class": a.get("temp_class"), "insulation": a.get("insulation"),
            "insulation_mm": a.get("insulation_mm"), "labels": 0})["labels"] += 1

    instruments = sorted(({"tag": n["key"], "letters": n["attrs"].get("letters"),
                           "description": describe_instrument(n["attrs"].get("letters") or ""),
                           "location": LOCATION.get(n["attrs"].get("location"), n["attrs"].get("location")),
                           "state": n["review_state"]} for n in by_type["Instrument"]), key=lambda x: x["tag"] or "")
    by_variable = Counter(variable_of(i["letters"] or "") for i in instruments)

    # one row per size and spec code; the type is the spec's meaning, else the symbol most drawn for it
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for n in by_type["Valve"]:
        a = n["attrs"]
        spec = f"{a.get('type')}-{a.get('spec')}" if a.get("type") else None
        symbol = (a.get("symbol") or "Valve").split(" / ")[0].split(".")[0]
        groups[(a.get("size"), spec, None if spec else symbol)].append({**a, "_symbol": symbol})
    valves = []
    for (size, spec, symbol), members in groups.items():
        meaning = (codes.get("valve_spec") or {}).get(spec or "") if spec else None
        drawn = Counter(m["_symbol"] for m in members if not m["_symbol"].endswith(" valve") or
                        m["_symbol"][:2] != (spec or "")[:2])
        kind = meaning or symbol or (drawn.most_common(1)[0][0] if drawn else f"{spec} valve")
        valves.append({"size": size, "spec": spec, "type": kind, "count": len(members)})
    valves.sort(key=lambda v: (v["spec"] is None, _size_key(v["size"]), v["spec"] or "", v["type"]))
    valve_rows = Counter({(v["size"], v["spec"], v["type"]): v["count"] for v in valves})

    equipment = sorted({n["key"] for n in by_type["Equipment"] if n["key"]})
    # equipment is counted by tag, not by label: a tank is often labelled more than once on a sheet
    pending_equipment = len({n["key"] for n in pending if n["type"] == "Equipment" and n["key"]} - set(equipment))
    references = sorted({n["key"] for n in by_type["OffPageReference"] if n["key"]})
    fittings = Counter((n["attrs"].get("symbol") or "Fitting").split(" / ")[0] for n in by_type["Fitting"])

    return {
        "producer": PRODUCER,
        "counts": {"line_numbers": len(lines), "instruments": len(instruments), "valves": sum(valve_rows.values()),
                   "fittings": sum(fittings.values()), "equipment": len(equipment), "references": len(references)},
        "review": {"accepted": len(accepted), "pending": len(pending), "rejected": len(rejected),
                   "pending_by_type": dict(Counter(n["type"] for n in pending)),
                   "pending_equipment_tags": pending_equipment},
        "line_numbers": sorted(lines.values(), key=lambda x: x["line_no"] or ""),
        "instruments": instruments,
        "instruments_by_variable": dict(by_variable.most_common()),
        "valves": valves,
        "fittings": dict(fittings.most_common()),
        "equipment": equipment,
        "references": references,
    }


# ---------------------------------------------------------------- DOCX

def _table(doc, header: list[str], rows: list[list[Any]], widths: list[float] | None = None):
    from docx.shared import Cm, Pt

    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Light Grid Accent 1"
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        cell.text = h
        for p in cell.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = "" if v is None else str(v)
            for p in cells[i].paragraphs:
                for r in p.runs:
                    r.font.size = Pt(9)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    return t


def sheet_docx(sheet: dict[str, Any], summary: dict[str, Any], project: dict[str, Any]) -> bytes:
    """One drawing's section of the project document."""
    from docx import Document
    from docx.shared import Pt

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    c = summary["counts"]
    rv = summary["review"]
    doc.add_heading(f"{sheet.get('drawing_no') or 'Sheet'} — {sheet.get('title') or ''}".strip(" —"), level=1)
    meta = doc.add_paragraph()
    meta.add_run(f"Project: {project.get('name')}").bold = True
    if project.get("client"):
        meta.add_run(f"   Client: {project['client']}")
    meta.add_run(f"\nSource: {sheet.get('source_file')}, page {sheet.get('page')}")

    parts = [f"{c['line_numbers']} process lines", f"{c['instruments']} instruments", f"{c['valves']} valves",
             f"{c['equipment']} equipment items"]
    p = doc.add_paragraph(f"This drawing shows {', '.join(parts[:-1])} and {parts[-1]}")
    if summary["equipment"]:
        p.add_run(f" ({', '.join(summary['equipment'])})")
    p.add_run(".")
    if summary["references"]:
        doc.add_paragraph(f"It continues on {len(summary['references'])} other drawings: "
                          f"{', '.join(r.replace('KMS-PR-PID-', '') for r in summary['references'])}.")
    if rv["pending"]:
        note = doc.add_paragraph()
        r = note.add_run(f"Not yet reviewed: {rv['pending']} extracted items "
                         f"({', '.join(f'{v} {k}' for k, v in rv['pending_by_type'].items())}) are left out of this "
                         "section until an engineer accepts them.")
        r.italic = True

    if summary["line_numbers"]:
        doc.add_heading("Process lines", level=2)
        _table(doc, ["Line no.", "Fluid", "Size", "Material", "Temp. class", "Insulation"],
               [[ln["line_no"], f"{ln['fluid']}" + (f" ({ln['fluid_meaning']})" if ln["fluid_meaning"] else ""),
                 ln["size"], ln["material"], ln["temp_class"],
                 (f"{ln['insulation']}{ln['insulation_mm'] or ''}" if ln["insulation"] else "—")]
                for ln in summary["line_numbers"]])

    if summary["instruments"]:
        doc.add_heading("Instruments", level=2)
        doc.add_paragraph("By measured variable: " + ", ".join(
            f"{k} {v}" for k, v in summary["instruments_by_variable"].items()) + ". Functions follow the "
            "ISA-5.1 letter meanings; device tags (RO, RD, RV, SV, ...) are named as devices.")
        _table(doc, ["Tag", "Function", "Location"],
               [[i["tag"], i["description"], i["location"]] for i in summary["instruments"]])

    if summary["valves"]:
        doc.add_heading("Valves", level=2)
        _table(doc, ["Size", "Spec code", "Type", "Count"],
               [[v["size"] or "—", v["spec"] or "—", v["type"], v["count"]] for v in summary["valves"]]
               + [["", "", "Total", c["valves"]]])

    if summary["fittings"]:
        doc.add_heading("Fittings", level=2)
        doc.add_paragraph(", ".join(f"{k}: {v}" for k, v in summary["fittings"].items()) + ".")

    foot = doc.add_paragraph()
    r = foot.add_run(f"Generated by DrawingIQ {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} from "
                     f"{rv['accepted']} accepted items ({rv['rejected']} rejected by review).")
    r.italic = True
    r.font.size = Pt(8)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def safe_filename(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", text).strip("_") or "sheet"
