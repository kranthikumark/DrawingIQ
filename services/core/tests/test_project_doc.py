"""Step 8: the project document is written from accepted items and the graph, and says what is pending."""

import io

from docx import Document

from drawingiq.pipeline import project_doc as P

PACK = {
    "pack": "test", "confirmed": False,
    "drawing_number": {"pattern": "KMS-PR-PID-<series>-<sheet>-<part>", "series": {"600": "Utility", "700": "CPG"}},
    "line_number": {"format": "Fluid-Size-...-LineNo", "example": 'RW-2"-A1-IV-C30-702032'},
    "codes": {"fluid": {"RW": "Refrigerated Water Supply", "RWR": "Refrigerated Water Return", "M99": None},
              "fluid_group": {"process": ["M99"]}, "temp_class": {"IV": "below ambient"}},
}
A, U = "KMS-PR-PID-700-02-001", "KMS-PR-PID-600-07-002"


def node(type_, key, state="auto", **attrs):
    return {"type": type_, "key": key, "review_state": state, "attrs": attrs}


SHEETS = [
    {"id": "s1", "drawing_no": A, "title": "CPG Process 2-10", "series": "700", "unit_series": "700",
     "source_file": "cpg.pdf", "page": 1, "nodes": [
         node("LineNumber", 'RW-2"-A1-IV-C30-702032', line_no="702032", fluid="RW", size='2"', material="A1",
              temp_class="IV"),
         node("Instrument", "PIC-1711", letters="PIC", location="dcs"),
         node("Instrument", "PV-1711", letters="PV", location="local"),
         node("Instrument", "RV-1711", letters="RV", location="local"),
         node("Instrument", "TI-9", "needs_review", letters="TI", location="local"),
         node("Valve", '1"-VB-D-CSO', size='1"', type="VB", spec="D", extra="CSO", symbol="Gate Valve"),
         node("Equipment", "T-1711", prefix="T")]},
    {"id": "s2", "drawing_no": U, "title": "CW,RW Distribution 2-2", "series": "600", "unit_series": "600",
     "source_file": "util.pdf", "page": 2, "nodes": [
         node("LineNumber", 'RW-2"-A1-IV-C30-702032', line_no="702032", fluid="RW", size='2"', material="A1",
              temp_class="IV")]},
]


def ref(sheet_id, dno, target, direction, fluid=None, line_no=None):
    return {"sheet_id": sheet_id, "drawing_no": dno, "index": 0, "target": target, "direction": direction,
            "fluid": fluid, "line_no": line_no, "rect": [0, 0, 1, 1]}


GRAPH = {
    "pairing": {
        "pairs": [{"a": ref("s2", U, A, "out", "RW", "702032"), "b": ref("s1", A, U, "in", None, "702032"),
                   "score": 4, "evidence": []}],
        "unmatched": [ref("s1", A, U, "out", "I")],                     # a stray "I" read as the fluid
        "broken": [],
    },
    "lines": [{"line_no": "702032", "plant": "primary", "origin": "700-02", "sheets": [U, A], "sheet_ids": ["s2", "s1"],
               "fluid": "RW", "size": '2"', "material": "A1", "temp_class": "IV", "insulation": None, "labels": 2,
               "conflicts": []}],
    "loops": [{"loop": "P-1711", "variable": "P", "number": "1711", "sheets": [A], "status": "no measuring element",
               "members": [{"tag": "PIC-1711", "role": "controller", "location": "dcs", "sheet": A},
                           {"tag": "PV-1711", "role": "final", "location": "local", "sheet": A}]}],
    "findings": [{"rule": "unmatched_connector", "severity": "warning", "text": "x", "where": [{"drawing_no": A}]}],
}
REGISTER = [{"row_no": 1, "drawing_no": A, "description": "CPG Process 2-10", "variant": "primary"},
            {"row_no": 2, "drawing_no": U, "description": "CW,RW Distribution 2-2", "variant": "primary"},
            {"row_no": 3, "drawing_no": "KMS-PR-PID-700-05-001", "description": "CPG 5", "variant": "primary"}]


def facts():
    return P.build_facts({"name": "Test", "client": "C", "pack": PACK}, SHEETS, REGISTER, GRAPH)


def test_chapters_take_the_shared_title_or_the_series_name():
    f = facts()
    assert [(c["series"], c["title"]) for c in f["chapters"]] == [("600", "CW,RW Distribution"), ("700", "CPG Process")]
    two = [dict(SHEETS[1]), {**SHEETS[1], "id": "s3", "drawing_no": "KMS-PR-PID-600-06-001", "title": "Nitrogen Distribution"}]
    f = P.build_facts({"name": "T", "pack": PACK}, two, REGISTER, None)
    assert f["chapters"][0]["title"] == "Utility"          # titles disagree: the pack's series name


def test_sheet_facts_flows_safety_loops_and_open_items():
    sf = next(s for c in facts()["chapters"] for s in c["sheets"] if s["drawing_no"] == A)
    assert sf["receives"] == [("600-07-002", ["RW"])]
    assert sf["sends"] == [("600-07-002", [])]               # the stray "I" is not reported as a fluid
    assert {(x["tag"], x["kind"]) for x in sf["safety"]} == {("RV-1711", "Relief valve"),
                                                            ('1"-VB-D-CSO', "Car-sealed open valve")}
    assert sf["loops"] == ["Loop 1711 (pressure): PIC-1711 (DCS) controls pressure through PV-1711."]
    assert sf["open_items"] == ["1 extracted item waits for review (1 Instrument).",
                                "1 off-sheet connector without a partner."]


def test_takeoff_counts_accepted_and_pending_at_each_level():
    t = facts()["takeoff"]
    assert t["project"]["instruments"] == 3 and t["project"]["instruments_pending"] == 1
    assert t["series"]["700"]["valves"] == 1 and t["plants"]["primary"]["line_numbers"] == 2


def test_utilities_leave_process_fluids_out():
    u = facts()["utilities"]
    assert [x["fluid"] for x in u] == ["RW"] and u[0]["numbered_on"] == ["700-02 (MSM1)"]


def test_coverage_lists_missing_drawings():
    cov = facts()["coverage"]
    assert cov["present"] == 2 and [r["drawing_no"] for r in cov["missing"]] == ["KMS-PR-PID-700-05-001"]


def test_docx_has_every_part_and_a_safety_statement():
    data = P.project_docx(facts(), {})
    d = Document(io.BytesIO(data))
    h1 = [p.text for p in d.paragraphs if p.style.name == "Heading 1"]
    assert h1[1:4] == ["1  Project overview", "2  Legend and conventions", "3  600 CW,RW Distribution (MSM1)"]
    assert "Appendix F  QA log" in h1
    text = "\n".join(p.text for p in d.paragraphs)
    assert P.SAFETY_NOTE in text
    assert "It receives RW from 600-07-002. It sends a line of unread fluid to 600-07-002." in text


# ---------------------------------------------------------------- step 9: Excel registers

def test_io_estimate_from_tag_function():
    from drawingiq.pipeline.registers import io_estimate

    assert [io_estimate(x) for x in ("PT", "PDT", "TE", "PV", "UV", "XV", "LS", "PIC", "PG", "")] == [
        "AI", "AI", "RTD", "AO", "DO", "DO", "DI", None, None, None]


def test_registers_list_pending_items_and_one_equipment_row_per_tag():
    from drawingiq.pipeline.registers import register_rows

    sheets = [dict(SHEETS[0], nodes=SHEETS[0]["nodes"] + [node("Equipment", "T-1711", "needs_review", prefix="T"),
                                                          node("Equipment", "P-9", "needs_review", prefix="P")]),
              SHEETS[1]]
    regs = register_rows(facts(), sheets, PACK)
    head, rows = regs["Equipment"]
    assert [dict(zip(head, r)) for r in rows] == [
        {"Tag": "P-9", "Prefix": "P", "Type": "", "Drawing": "700-02-001", "Plant": "MSM1", "Labels": 1, "Review": "pending"},
        {"Tag": "T-1711", "Prefix": "T", "Type": "", "Drawing": "700-02-001", "Plant": "MSM1", "Labels": 2,
         "Review": "accepted"}]
    head, rows = regs["Instruments"]
    assert {(r[0], r[head.index("Review")]) for r in rows} == {
        ("PIC-1711", "accepted"), ("PV-1711", "accepted"), ("RV-1711", "accepted"), ("TI-9", "pending")}
    assert [r[0] for r in regs["Line list"][1]] == ["702032"]


def test_workbook_has_every_register():
    from openpyxl import load_workbook

    from drawingiq.pipeline.registers import registers_xlsx

    wb = load_workbook(io.BytesIO(registers_xlsx(facts(), SHEETS, PACK)))
    assert wb.sheetnames == ["Read me", "Line list", "Equipment", "Instruments", "Valves", "IO estimate", "Take-off",
                             "Interfaces", "QA log"]
    assert wb["Valves"]["C2"].value == "VB-D" and wb["Valves"].freeze_panes == "A2"
