"""The rulebook: pack vs legend reconciliation, gaps with drawing evidence, and edits."""

from drawingiq.pipeline import rulebook as R


def reading(tables, symbols=()):
    return [{"sheet_id": "s1", "legend": {"tables": tables, "symbols": list(symbols)}}]


def entry(code, meaning, score=0.98):
    return {"code": code, "meaning": meaning, "score": score, "rect": [0, 0, 10, 5]}


PACK = {
    "pack": "t", "confirmed": False,
    "codes": {
        "fluid": {"WS": "Waste Solvent", "IA": "Instrument Air (0.6 MPaG)", "ACL": None, "XX": "Only in pack"},
        "fluid_group": {"process": ["ACL", "ALP"]},
        "temp_class": {"I": "Process fluid temperature above 100 °C", "II": "Process fluid temperature between 40 and 100 °C"},
        "annotation": {"INV(DOx3)": "Inverter (digital output)"},
        "io_type": {"RTD": "RTD input"},
    },
    "symbols": {"piping": ["Gate valve"]},
    "gaps": [{"id": "valve-codes", "text": "Valve codes are not defined."}],
}


def test_reconcile_statuses():
    tables = [
        {"header": "Fluid Symbol", "group": "Process", "rect": None, "entries": [entry("ACL", None), entry("ALP", None)]},
        {"header": "Fluid Symbol", "group": None, "entries": [
            entry("WS", "Waste Solvent"), entry("IA", "Instrument Air (0.6MPaG)"), entry("WW", "Wastewater")]},
        {"header": "Temperature Classification", "group": None, "entries": [
            entry("?", "Process Fluid Temperature Above 100Deg.C", 0.0),
            entry("II", "Process Fluid Temperature Between 40 and 100Deg.C")]},
        {"header": "Start-Stop", "group": None, "entries": [entry("INV(D0x3)", "Inverter (Digital Output)")]},
    ]
    symbols = [{"name": "RTD Input", "bbox": [1, 1, 9, 9], "section": "Instrument Symbol"}]
    rec = R.reconcile(PACK, reading(tables, symbols))
    rows = {(t["key"], r["code"]): r for t in rec["tables"] for r in t["rows"]}

    assert "fluid_group" not in {t["key"] for t in rec["tables"]}          # groups are shown apart
    assert rows[("fluid", "WS")]["status"] == "match"
    assert rows[("fluid", "IA")]["status"] == "match"                       # spacing differs only
    assert rows[("fluid", "WW")]["status"] == "legend_only"
    assert rows[("fluid", "XX")]["status"] == "pack_only"
    assert rows[("fluid", "ACL")]["status"] == "no_meaning" and rows[("fluid", "ACL")]["in_group"]
    assert rows[("temp_class", "I")]["status"] == "match"                   # unread numeral, meaning agrees
    assert rows[("annotation", "INV(DOx3)")]["legend_code"] == "INV(D0x3)"  # look-alike reading
    assert rows[("io_type", "RTD")]["as_symbol"] and rows[("io_type", "RTD")]["status"] == "match"
    assert rec["groups"][0]["missing_in_pack"] == [] and rec["groups"][0]["legend_codes"] == ["ACL", "ALP"]


def test_differs():
    pack = {"codes": {"insulation": {"FP": "Fire proof insulation"}}}
    rec = R.reconcile(pack, reading([{"header": "Insulation Symbol", "group": None,
                                      "entries": [entry("FP", "Personnel Protection")]}]))
    assert rec["tables"][0]["rows"][0]["status"] == "differs"


def test_pack_from_legend():
    tables = [
        {"header": "Piping Material", "group": None, "entries": [entry("A1", "Carbon steel"), entry("?", "Unread")]},
        {"header": "Fluid Symbol", "group": "Process", "entries": [entry("ACL", None)]},
    ]
    pack = R.pack_from_legend(reading(tables, [{"name": "Gate Valve", "section": "Piping Symbol", "bbox": [0, 0, 1, 1]}]))
    assert pack["codes"]["material"] == {"A1": "Carbon steel"}
    assert pack["codes"]["fluid"] == {"ACL": None}
    assert pack["groups"]["fluid"] == {"process": ["ACL"]}
    assert pack["symbols"] == {"piping_symbol": ["Gate Valve"]}


def test_observe_and_gap_evidence():
    text = {
        "runs": [{"text": "VB-D"}, {"text": "VB-0"}, {"text": "VC-A"}, {"text": "P-1503"}, {"text": "T-2503A"}],
        "line_numbers": [
            {"raw": "CL-4\"-Q1-II-PP30-302003", "fluid": "CL", "issues": ["fluid 'CL' not in legend"]},
            {"raw": "S/RW-1\"-J1-IV-C-106004", "fluid": "S", "issues": ["jacket fluid 'S' not in legend"]},
            {"raw": "ACL-3\"-D1-III-C35-101001", "fluid": "ACL", "issues": []},
        ],
    }
    obs = R.observe([("id1", "KMS-PR-PID-300-02-001", text)])
    assert obs["valve_codes"][0] == {"code": "VB-D", "count": 2, "sheets": ["KMS-PR-PID-300-02-001"], "example": None}
    assert [t["code"] for t in obs["tag_prefixes"]] == ["P", "T"]
    assert {u["code"] for u in obs["undefined"]["fluid"]} == {"CL", "S"}
    assert obs["fluid_counts"]["ACL"] == 1

    pack = {"codes": {"valve_spec": {"VB-D": "Ball valve"}}, "gaps": PACK["gaps"]}
    gaps = {g["id"]: g for g in R.gap_list(pack, obs)}
    assert {e["code"]: e["defined"] for e in gaps["valve-codes"]["evidence"]} == {"VB-D": True, "VC-A": False}
    assert gaps["undefined-fluid"]["table"] == "fluid" and not gaps["undefined-fluid"]["resolved"]


def test_edits_and_confirmation():
    pack = {"codes": {"fluid": {"WS": "Waste Solvent"}}}
    R.confirm(pack, True)
    R.set_entry(pack, "fluid", "WS", confirmed=True)             # ticking a row keeps the confirmation
    assert pack["confirmed"]
    R.set_entry(pack, "fluid", "CL", "Chlorine", set_meaning=True, confirmed=True)
    assert pack["codes"]["fluid"]["CL"] == "Chlorine" and not pack["confirmed"]   # a new rule reopens it
    R.confirm(pack, True)
    R.set_entry(pack, "fluid", "CL", delete=True)
    assert "CL" not in pack["codes"]["fluid"] and not pack["confirmed"]
    R.set_gap(pack, "valve-codes", "Asked the piping lead", True)
    gaps = R.gap_list({**pack, "gaps": PACK["gaps"]}, None)
    assert gaps[0]["resolved"] and gaps[0]["answer"] == "Asked the piping lead"
