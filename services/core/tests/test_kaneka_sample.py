"""End-to-end check on the real Kaneka set (skipped unless DIQ_SAMPLE_DIR is set).

    DIQ_SAMPLE_DIR=~/Documents/legends uv run pytest tests/test_kaneka_sample.py -s
"""


def test_full_kaneka_set(client, sample_dir):
    p = client.post("/projects", json={"name": "Kaneka KMS", "client": "Kaneka Malaysia"}).json()
    pid = p["id"]
    for pdf in sorted(sample_dir.glob("*.pdf")):
        role = "legend" if "Legend" in pdf.name else "drawings"
        r = client.post(
            f"/projects/{pid}/files",
            files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")},
            data={"role": role},
        )
        assert r.status_code == 201, r.text

    sheets = client.get(f"/projects/{pid}/sheets").json()
    failed = [s for s in sheets if s["status"] != "done"]
    assert not failed, failed

    kinds = {}
    for s in sheets:
        kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
    print("\npage kinds:", kinds)
    assert kinds.get("register") == 1

    register = client.get(f"/projects/{pid}/register").json()
    print("register entries:", len(register))
    assert len(register) > 50
    assert any(e["drawing_no"] == "KMS-PR-PID-600-07-002" for e in register)

    cov = client.get(f"/projects/{pid}/coverage").json()
    print(f"coverage: {cov['present']}/{cov['register_count']} present")
    print("missing:", [m["drawing_no"] for m in cov["missing"]])
    print("unregistered:", [s["drawing_no"] for s in cov["unregistered"]])
    print("unidentified pages:", len(cov["unidentified"]))
    print("duplicates:", cov["duplicates"])
    assert cov["unidentified"] == []
    assert cov["present"] > 0


def test_text_layer_on_kaneka(client, sample_dir):
    """Step 3 gate: build the glyph dictionary through the API, then score 700-02."""
    import json
    from pathlib import Path

    from drawingiq.evaluate import score

    projects = client.get("/projects").json()
    pid = next(p["id"] for p in projects if p["name"] == "Kaneka KMS")
    r = client.post(f"/projects/{pid}/text-layer", json={"rebuild": True})
    assert r.status_code == 202, r.text
    p = client.get(f"/projects/{pid}").json()       # inline job has run by now
    assert p["text_status"] == "done", p["text_report"]
    print("\ntext layer:", json.dumps(p["text_report"]["dictionary"]), p["text_report"]["totals"])

    glyphs = client.get(f"/projects/{pid}/glyphs?status=unlabelled&limit=5").json()
    print("unlabelled text glyphs to name:", glyphs["total"])
    if glyphs["items"] and glyphs["items"][0]["has_image"]:
        img = client.get(f"/projects/{pid}/glyphs/{glyphs['items'][0]['id']}/image")
        assert img.status_code == 200 and img.content.startswith(b"\x89PNG")

    sheets = client.get(f"/projects/{pid}/sheets").json()
    sheet = next(s for s in sheets if s["drawing_no"] == "KMS-PR-PID-700-02-001")
    text = client.get(f"/sheets/{sheet['id']}/text").json()
    geo = client.get(f"/sheets/{sheet['id']}/geometry").json()
    assert geo["stats"]["circle_bubble"] > 50

    gold_path = Path(__file__).resolve().parents[1] / "data/gold/700-02.json"
    if gold_path.exists():
        gold = json.loads(gold_path.read_text())
        result = score({ln["canonical"] for ln in text["line_numbers"]}, set(gold["line_numbers"]))
        print("700-02:", {k: result[k] for k in ("line_no_recall", "label_recall", "label_precision")})
        assert result["line_no_recall"] >= 0.95
        assert result["label_precision"] >= 0.95


def test_legend_on_kaneka(client, sample_dir):
    """Step 4 gate: read the legend sheet through the API and check it against the hand-made pack."""
    projects = client.get("/projects").json()
    pid = next(p["id"] for p in projects if p["name"] == "Kaneka KMS")
    r = client.post(f"/projects/{pid}/legend")
    assert r.status_code == 202, r.text
    p = client.get(f"/projects/{pid}").json()
    assert p["legend_status"] == "done", p["legend_report"]
    print("\nlegend:", p["legend_report"])

    rb = client.get(f"/projects/{pid}/rulebook").json()
    s = rb["summary"]
    print("rulebook:", s)
    assert s["symbols"] >= 70
    assert s["pack_symbols_missing"] == 0                  # every symbol the pack names is on the sheet
    assert s["by_status"].get("differs", 0) == 0
    assert s["by_status"]["match"] >= 70

    tables = {t["key"]: t for t in rb["tables"]}
    for key in ("material", "temp_class", "insulation", "alarm"):
        assert tables[key]["counts"] == {"match": len(tables[key]["rows"])}, key
    assert tables["fluid"]["counts"]["match"] == 25
    assert [g["name"] for g in rb["groups"]] == ["Process"] and len(rb["groups"][0]["legend_codes"]) == 27
    assert {g["id"] for g in rb["gaps"]} >= {"valve-codes", "equipment-prefixes", "undefined-fluid"}

    sym = rb["symbols"][0]
    img = client.get(f"/projects/{pid}/symbols/{sym['id']}/image")
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")


def test_extraction_on_kaneka(client, sample_dir):
    """Step 5 gate: extract every sheet through the API, then score 700-02 against the reference."""
    import json
    import math
    from pathlib import Path

    from drawingiq.evaluate import score_items

    projects = client.get("/projects").json()
    pid = next(p["id"] for p in projects if p["name"] == "Kaneka KMS")
    r = client.post(f"/projects/{pid}/extract")
    assert r.status_code == 202, r.text
    p = client.get(f"/projects/{pid}").json()
    assert p["extract_status"] == "done", p["extract_report"]
    print("\nextraction:", p["extract_report"])

    sheets = client.get(f"/projects/{pid}/sheets").json()
    sheet = next(s for s in sheets if s["drawing_no"] == "KMS-PR-PID-700-02-001")
    items = client.get(f"/sheets/{sheet['id']}/items").json()
    overlay = client.get(f"/sheets/{sheet['id']}/overlay?dpi=40")
    assert overlay.status_code == 200 and overlay.content.startswith(b"\x89PNG")
    assert client.get(f"/projects/{pid}/nodes?type=Valve&sheet_id={sheet['id']}").json()

    gold_path = Path(__file__).resolve().parents[1] / "data/gold/700-02.json"
    if gold_path.exists() and "valves" in (gold := json.loads(gold_path.read_text())):
        def c(rect):
            return [(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2]
        inst = score_items([{"tag": i["tag"], "c": c(i["rect"])} for i in items["instruments"]],
                           gold["instruments"], key="tag")
        valves = score_items([{"c": c(v["rect"])} for v in items["valves"]], gold["valves"])
        print("700-02 instruments:", {k: inst[k] for k in ("recall", "precision", "tag_accuracy")},
              "valves:", {k: valves[k] for k in ("recall", "precision")})
        assert inst["recall"] >= 0.9 and inst["precision"] >= 0.9
        assert valves["recall"] >= 0.9 and valves["precision"] >= 0.9
        assert not math.isnan(inst["tag_accuracy"])
