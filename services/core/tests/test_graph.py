"""Step 7: off-sheet connectors, pairing across sheets, lines per plant, loops and QA.

Connector geometry is copied from KMS-PR-PID-700-02 and 600-07-002 (PDF points).
"""

import numpy as np

from drawingiq.pipeline import graph as G


def segs(*rows):
    return np.array(rows, dtype=float).reshape(-1, 4)


def run(text, rect, o="h"):
    return {"text": text, "rect": list(rect), "orientation": o}


def pipe(p, line_number=None):
    return {"p": list(p), "line_number": line_number}


# Two stacked connectors on 700-02: the upper has its tip on the left, the lower on the right.
STACKED = segs(
    (1087.4, 276.3, 1018.6, 276.3), (1018.6, 276.3, 1013.6, 272.9), (1013.6, 272.9, 1018.6, 269.7),
    (1018.6, 269.7, 1087.4, 269.7), (1087.4, 269.7, 1087.4, 276.3),
    (1013.6, 282.0, 1082.4, 282.0), (1082.4, 282.0, 1087.4, 285.4), (1087.4, 285.4, 1082.4, 288.6),
    (1082.4, 288.6, 1013.6, 288.6), (1013.6, 288.6, 1013.6, 282.0),
)
STACKED_PIPES = [pipe((953.7, 272.9, 1013.6, 272.9), 'RW-2"-A1-IV-C30-702032'),
                 pipe((953.7, 285.4, 1013.6, 285.4), 'RW-2"-A1-IV-C30-702035'),
                 # the box lines themselves are in the pipe list too
                 pipe((1018.6, 269.7, 1087.4, 269.7)), pipe((1013.6, 288.6, 1082.4, 288.6))]


def test_stacked_connectors_take_their_own_box_and_direction():
    runs = [run("KMS-PR-PID-600-07-2", (1019, 270.5, 1086, 275.5)),
            run("KMS-PR-PID-600-07-2", (1015, 283, 1081, 288))]
    cs = G.find_connectors(runs, STACKED, STACKED_PIPES, "KMS-PR-PID-700-02-001")
    assert [c.target for c in cs] == ["KMS-PR-PID-600-07-002"] * 2
    upper, lower = cs
    assert upper.direction == "in"           # the pipe meets the tip: flow arrives from 600-07
    assert lower.direction == "out"          # the pipe meets the square end: flow leaves
    assert upper.line_no == "702032" and lower.line_no == "702035"
    assert abs(upper.rect[1] - 269.7) < 0.1 and abs(lower.rect[1] - 282.0) < 0.1


def test_number_written_between_two_boxes_belongs_to_the_closed_box():
    # 700-02: "KMS-PR-PID-700-09" sits between the box for 700-05 (above) and its own box
    s = segs(
        (1013.6, 193.2, 1086.6, 193.2), (1086.6, 193.2, 1092.2, 197.0), (1092.2, 197.0, 1086.6, 200.7),
        (1086.6, 200.7, 1013.6, 200.7), (1013.6, 200.7, 1013.6, 193.2),
        (1013.6, 211.7, 1086.6, 211.7), (1086.6, 211.7, 1092.2, 215.4), (1092.2, 215.4, 1086.6, 219.2),
        (1086.6, 219.2, 1013.6, 219.2), (1013.6, 219.2, 1013.6, 211.7),
    )
    pipes = [pipe((946.8, 215.4, 1013.6, 215.4))]
    cs = G.find_connectors([run("KMS-PR-PID-700-09", (1016, 202.5, 1085, 209.5))], s, pipes)
    assert len(cs) == 1
    assert abs(cs[0].rect[1] - 211.7) < 0.1 and cs[0].direction == "out"


def test_a_leader_to_a_tag_box_at_the_tip_is_not_the_pipe():
    # 600-08-003: the pipe meets the square end; a 4 pt leader joins the tip to a steam-trap tag
    s = segs(
        (300.0, 100.0, 360.0, 100.0), (360.0, 100.0, 365.0, 103.3), (365.0, 103.3, 360.0, 106.6),
        (360.0, 106.6, 300.0, 106.6), (300.0, 106.6, 300.0, 100.0),
    )
    pipes = [pipe((230.0, 103.3, 300.0, 103.3), 'LS-1/2"-A1-I-H40-608339'), pipe((365.0, 103.3, 369.0, 103.3))]
    cs = G.find_connectors([run("KMS-PR-PID-700-06", (302, 101, 358, 105.6))], s, pipes)
    assert cs[0].direction == "out" and cs[0].line_no == "608339"


def test_a_flow_arrow_past_the_square_end_is_not_the_tip():
    s = segs(
        (300.0, 100.0, 360.0, 100.0), (360.0, 100.0, 365.0, 103.3), (365.0, 103.3, 360.0, 106.6),
        (360.0, 106.6, 300.0, 106.6), (300.0, 106.6, 300.0, 100.0),
        (296.0, 102.0, 298.0, 103.3), (298.0, 103.3, 296.0, 104.6),          # arrowhead on the pipe
    )
    pipes = [pipe((230.0, 103.3, 300.0, 103.3), "NM-1\"-D1-III-606131")]
    cs = G.find_connectors([run("KMS-PR-PID-700-06", (302, 101, 358, 105.6))], s, pipes)
    assert cs[0].evidence["tip"] == "right" and cs[0].direction == "out"


def test_rotated_k_and_trailing_words_still_match():
    s = segs(
        (416.2, 768.0, 358.9, 768.0), (358.9, 768.0, 353.6, 771.2), (353.6, 771.2, 358.9, 774.6),
        (358.9, 774.6, 416.2, 774.6), (416.2, 774.6, 416.2, 768.0),
    )
    pipes = [pipe((288.8, 771.2, 353.6, 771.2), 'RWR-1"-A1-IV-C30-702888'),
             pipe((358.9, 768.0, 416.2, 768.0)), pipe((358.9, 774.6, 416.2, 774.6))]
    cs = G.find_connectors([run("<MS-PR-PID-700-02 -", (359.2, 768.6, 419.8, 773.2))], s, pipes)
    assert len(cs) == 1 and cs[0].target == "KMS-PR-PID-700-02-001"
    assert cs[0].direction == "in"


def test_notes_without_a_box_are_not_connectors():
    assert G.find_connectors([run("SEE KMS-PR-PID-700-09", (100, 100, 200, 105))], segs(), []) == []


def conn(target, direction, line_no=None, fluid=None):
    return G.Connector(target, target, [0, 0, 1, 1], direction, fluid, None,
                       f"X-{line_no}" if line_no else None, line_no, True)


def test_pairing_by_line_fluid_and_direction():
    a = G.SheetConnectors("s1", "D-1", [conn("D-2", "out", "702035"), conn("D-2", "in", "702032"),
                                         conn("D-9", "out")])
    b = G.SheetConnectors("s2", "D-2", [conn("D-1", "out", "702032"), conn("D-1", "in", "702035")])
    r = G.pair_connectors([a, b], lambda d: d if d in ("D-1", "D-2") else None)
    got = {(p["a"]["line_no"], p["b"]["line_no"]) for p in r["pairs"]}
    assert got == {("702035", "702035"), ("702032", "702032")}
    assert [x["target"] for x in r["broken"]] == ["D-9"] and r["unmatched"] == []


def test_lines_are_kept_apart_per_plant_and_origin_checked_through_the_register():
    labels = [{"line_no": "102008", "fluid": "ACL", "size": '4"', "material": "A1"}]
    lines = G.merge_lines(
        [("s1", "KMS-PR-PID-100-02-001", labels), ("s2", "KMS-PR-PID-110-02-001", labels)],
        plant_of={"KMS-PR-PID-110-02-001": "alternate"},
        primary_of={"KMS-PR-PID-110-02-001": "KMS-PR-PID-100-02-001"})
    assert [(ln["plant"], ln["sheets"]) for ln in lines] == [
        ("alternate", ["KMS-PR-PID-110-02-001"]), ("primary", ["KMS-PR-PID-100-02-001"])]
    assert all(ln["origin_present"] for ln in lines)


def test_loops_check_only_modulating_variables():
    inst = [{"tag": "FV-1307", "letters": "FV", "loop": "1307"},
            {"tag": "UV-1201", "letters": "UV", "loop": "1201"},           # on/off valve: no controller
            {"tag": "UYC-1202", "letters": "UYC", "loop": "1202"},         # DCS calculation block
            {"tag": "PT-1711", "letters": "PT", "loop": "1711"}, {"tag": "PIC-1711", "letters": "PIC", "loop": "1711"},
            {"tag": "PV-1711", "letters": "PV", "loop": "1711"}]
    status = {lp["loop"]: lp["status"] for lp in G.assemble_loops(inst)}
    assert status == {"F-1307": "final element without controller", "U-1201": "not checked",
                      "U-1202": "not checked", "P-1711": "complete"}


def test_qa_warns_on_fluid_conflicts_and_notes_size_changes():
    lines = [{"line_no": "1", "sheets": ["A"], "conflicts": ["fluid"]},
             {"line_no": "2", "sheets": ["A"], "conflicts": ["size"]}]
    broken = [{"drawing_no": "A", "sheet_id": "s", "rect": [0, 0, 1, 1], "target": "KMS-PR-PID-610-07-001",
               "counterpart": "KMS-PR-PID-600-07-001"}]
    f = G.qa_findings(lines, [], {"pairs": [], "unmatched": [], "broken": broken}, None)
    assert [(x["rule"], x["severity"]) for x in f] == [
        ("broken_link", "info"), ("line_fluid_conflict", "warning"), ("line_varies", "info")]
    assert "600-07-001" in f[0]["text"]


# ---------------------------------------------------------------- pairing, second round (Step 10)

def test_misread_drawing_numbers_are_accepted():
    for text in ("KMS-PR-PI0-600-11-1", "|MD-600-08-1", "M0-600-11-1"):
        m = G.DRAWING_REF.search(text)
        assert m and G.canonical(m) in ("KMS-PR-PID-600-11-001", "KMS-PR-PID-600-08-001")
    assert G.DRAWING_REF.search("PUMP-600-11-1") is None


def test_number_longer_than_its_box_written_below_it():
    # 100-04: "KMS-PR-PID-300-01" (43 pt) under a 34 pt "T-1301" box with its tip on the right
    s = segs(
        (1084.0, 301.4, 1049.7, 301.4), (1049.7, 301.4, 1049.7, 309.9), (1049.7, 309.9, 1084.0, 309.9),
        (1084.0, 301.4, 1090.6, 305.7), (1090.6, 305.7, 1084.0, 309.9),
    )
    pipes = [pipe((948.3, 305.7, 1049.7, 305.7), 'RW-1"-A1-IV-C30-104007')]
    cs = G.find_connectors([run("KMS-PR-PID-300-01", (1050.0, 311.5, 1093.0, 315.5))], s, pipes)
    assert len(cs) == 1 and cs[0].direction == "out" and cs[0].line_no == "104007"


def test_connectors_naming_a_third_drawing_pair_by_line_and_are_reported():
    # 100-02 sends RWR line 102012 to "700-02", but 600-07-002 receives it from 100-02
    a = G.SheetConnectors("s1", "D-100-02", [conn("D-700-02", "out", "102012")])
    b = G.SheetConnectors("s2", "D-600-07", [conn("D-100-02", "in", "102012")])
    c = G.SheetConnectors("s3", "D-700-02", [])
    r = G.pair_connectors([a, b, c], lambda d: d)
    assert len(r["pairs"]) == 1 and r["unmatched"] == []
    m = r["pairs"][0]["label_mismatch"]
    assert (m["drawing_no"], m["names"], m["line_continues_on"]) == ("D-100-02", "D-700-02", "D-600-07")
    f = G.qa_findings([], [], r, None)
    assert f[0]["rule"] == "connector_label_mismatch" and f[0]["severity"] == "warning"


def test_line_pairing_stays_inside_one_plant():
    # twin plants reuse line numbers: MSM1 600-06 and MSM2 110-07 are not the two ends of 606107
    a = G.SheetConnectors("s1", "D-600-06", [conn("D-100-07", "out", "606107")])
    b = G.SheetConnectors("s2", "D-110-07", [conn("D-600-06", "in", "606107")])
    plant = {"D-600-06": "primary", "D-110-07": "alternate"}
    r = G.pair_connectors([a, b], lambda d: d if d in plant else None, plant.get)
    assert r["pairs"] == [] and len(r["unmatched"]) == 1 and len(r["broken"]) == 1


def test_one_connector_standing_for_several():
    # 200-02 has one box for 600-08-1; 600-08-1 draws one box per steam trap it feeds
    a = G.SheetConnectors("s1", "D-200-02", [conn("D-600-08", "unknown", fluid="LS")])
    b = G.SheetConnectors("s2", "D-600-08", [conn("D-200-02", "out"), conn("D-200-02", "out")])
    r = G.pair_connectors([a, b], lambda d: d)
    assert len(r["pairs"]) == 2 and all(p["shared"] for p in r["pairs"]) and r["unmatched"] == []
    assert G.match_rate(r) == {"matched": 3, "pairable": 3, "rate": 1.0, "label_mismatches": 0, "shared": 2}
    # but not when the single one flows the same way as the several
    a.connectors[0].direction = "out"
    assert G.pair_connectors([a, b], lambda d: d)["pairs"] == []


def test_a_borrowed_line_number_supports_but_never_rules_out():
    x, y = conn("D-2", "out", "605013"), conn("D-1", "in", "605012")
    x.evidence = {"line_number_from": "label beside the pipe"}
    assert G._pair_score(x, y)[0] == 1          # direction only; the differing borrowed number is ignored
    y.line_no = "605013"
    assert G._pair_score(x, y)[0] == 3          # same number, weakly: 2 + direction 1
