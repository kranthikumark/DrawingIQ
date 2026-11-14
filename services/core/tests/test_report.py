"""Step 6: counts and the document section come only from accepted items."""

import io

from drawingiq.pipeline.report import describe_instrument, sheet_docx, summarise


def node(type_, key, state="auto", **attrs):
    return {"type": type_, "key": key, "review_state": state, "attrs": attrs}


PACK = {"codes": {"fluid": {"NL": "Low Pressure Nitrogen"}, "valve_spec": {"VC-D": "Check valve"}}}
NODES = [
    node("LineNumber", 'NL-1"-D1-III-702017', line_no="702017", fluid="NL", size='1"', material="D1", temp_class="III"),
    node("LineNumber", 'NL-1"-D1-III-702017', line_no="702017", fluid="NL", size='1"', material="D1", temp_class="III"),
    node("Instrument", "PIC-1711", letters="PIC", location="dcs"),
    node("Instrument", "RO-1711-1", letters="RO", location="local"),
    node("Instrument", "TI-9999", "needs_review", letters="TI", location="local"),
    node("Valve", '1"-VB-D', size='1"', type="VB", spec="D", symbol="Gate Valve. Ball Valve."),
    node("Valve", '1"-VB-D', "approved", size='1"', type="VB", spec="D", symbol="Gate Valve. Ball Valve."),
    node("Valve", '2"-VC-D', "corrected", size='2"', type="VC", spec="D", symbol="VC valve"),
    node("Valve", None, "rejected", symbol="Gate Valve"),
    node("Equipment", "T-1711"),
]


def test_describe_instrument():
    assert describe_instrument("PIC") == "Pressure indicator controller"
    assert describe_instrument("PDT") == "Pressure differential transmitter"
    assert describe_instrument("RO") == "Restriction orifice"            # a device tag, not "radiation"


def test_summary_uses_accepted_items_only():
    s = summarise(NODES, PACK)
    assert s["counts"] == {"line_numbers": 1, "instruments": 2, "valves": 3, "fittings": 0, "equipment": 1,
                           "references": 0}
    assert s["review"] == {"accepted": 8, "pending": 1, "rejected": 1, "pending_by_type": {"Instrument": 1},
                           "pending_equipment_tags": 0}
    assert s["line_numbers"][0]["fluid_meaning"] == "Low Pressure Nitrogen" and s["line_numbers"][0]["labels"] == 2
    assert {(v["size"], v["spec"], v["type"], v["count"]) for v in s["valves"]} == {
        ('1"', "VB-D", "Gate Valve", 2), ('2"', "VC-D", "Check valve", 1)}
    assert s["instruments_by_variable"] == {"Pressure": 1, "Line devices": 1}


def test_docx_section():
    from docx import Document

    data = sheet_docx({"drawing_no": "KMS-PR-PID-700-02-001", "title": "CPG Process", "source_file": "x.pdf", "page": 1},
                      summarise(NODES, PACK), {"name": "Kaneka KMS", "client": "Kaneka"})
    doc = Document(io.BytesIO(data))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "KMS-PR-PID-700-02-001" in text and "1 process lines, 2 instruments, 3 valves" in text
    assert "Not yet reviewed: 1 extracted items" in text
    assert [t.rows[0].cells[0].text for t in doc.tables] == ["Line no.", "Tag", "Size"]
