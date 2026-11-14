import io

import pymupdf


def _pdf_with_text(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=1191, height=842)
    for i, text in enumerate(lines):
        page.insert_text((50, 50 + 14 * i), text, fontsize=9)
    # A few vector lines so the page is not "blank".
    for i in range(30):
        page.draw_line((100, 200 + i * 5), (900, 200 + i * 5))
    return doc.tobytes()


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_project_upload_and_probe(client):
    p = client.post("/projects", json={"name": "Demo", "client": "Test"}).json()
    pdf = _pdf_with_text(["NOTES", "KMS-PR-PID-700-02"])
    r = client.post(
        f"/projects/{p['id']}/files",
        files={"file": ("demo.pdf", io.BytesIO(pdf), "application/pdf")},
        data={"role": "drawings"},
    )
    assert r.status_code == 201, r.text

    sheets = client.get(f"/projects/{p['id']}/sheets").json()
    assert len(sheets) == 1
    sh = sheets[0]
    assert sh["status"] == "done", sh["error"]
    assert sh["kind"] == "vector_outlined"
    assert sh["drawing_no"] == "KMS-PR-PID-700-02-001"
    assert (sh["series"], sh["unit_series"]) == ("700", "700")

    img = client.get(f"/sheets/{sh['id']}/image?dpi=20")
    assert img.status_code == 200 and img.content.startswith(b"\x89PNG")

    # Same file twice is refused.
    again = client.post(
        f"/projects/{p['id']}/files",
        files={"file": ("demo.pdf", io.BytesIO(pdf), "application/pdf")},
    )
    assert again.status_code == 409


def test_rejects_non_pdf(client):
    p = client.post("/projects", json={"name": "X"}).json()
    r = client.post(f"/projects/{p['id']}/files", files={"file": ("a.png", b"\x89PNG....", "image/png")})
    assert r.status_code == 415


def test_pack_and_line_number_endpoint(client):
    p = client.post("/projects", json={"name": "Pack"}).json()
    pack = client.get(f"/projects/{p['id']}/pack").json()
    assert pack["codes"]["material"]["D9"].startswith("304")
    out = client.post(
        f"/projects/{p['id']}/line-numbers/parse", json={"text": 'M99-3"-D9-III-C35-702004'}
    ).json()
    assert out[0]["origin_series"] == "700" and out[0]["issues"] == []


def test_rulebook_edits(client):
    p = client.post("/projects", json={"name": "Rulebook", "pack_template": "kaneka"}).json()
    pid = p["id"]
    assert client.post(f"/projects/{pid}/legend").status_code == 400      # no legend uploaded yet

    rb = client.get(f"/projects/{pid}/rulebook").json()
    assert rb["has_pack"] and not rb["confirmed"]
    fluid = next(t for t in rb["tables"] if t["key"] == "fluid")
    assert fluid["counts"]["pack_only"] > 20                             # nothing read from a legend yet
    assert any(g["id"] == "valve-codes" for g in rb["gaps"])

    r = client.put(f"/projects/{pid}/rulebook/entry",
                   json={"table": "valve_spec", "code": "VB-D", "meaning": "Ball valve", "set_meaning": True, "confirmed": True})
    assert r.status_code == 200, r.text
    assert client.put(f"/projects/{pid}/rulebook/gaps/valve-codes",
                      json={"answer": "From the piping spec", "resolved": True}).status_code == 200
    assert client.post(f"/projects/{pid}/rulebook/confirm", json={"confirmed": True}).json()["confirmed"]

    rb = client.get(f"/projects/{pid}/rulebook").json()
    valve = next(t for t in rb["tables"] if t["key"] == "valve_spec")
    assert valve["rows"][0]["pack"] == "Ball valve" and valve["rows"][0]["confirmed"]
    gap = next(g for g in rb["gaps"] if g["id"] == "valve-codes")
    assert gap["resolved"] and gap["answer"] == "From the piping spec"
    assert rb["confirmed"] and client.get(f"/projects/{pid}").json()["pack_confirmed"]

    # the line-number check uses the pack as edited
    text = {"text": 'CL-4"-Q1-II-PP30-302003'}
    assert client.post(f"/projects/{pid}/line-numbers/parse", json=text).json()[0]["issues"]
    client.put(f"/projects/{pid}/rulebook/entry",
               json={"table": "fluid", "code": "CL", "meaning": "Chlorine", "set_meaning": True})
    assert client.post(f"/projects/{pid}/line-numbers/parse", json=text).json()[0]["issues"] == []
    assert not client.get(f"/projects/{pid}/rulebook").json()["confirmed"]   # a new rule reopens the pack


def test_review_and_document(client):
    import uuid

    from drawingiq.db import SessionLocal
    from drawingiq.models import Node, ReviewEvent, Source

    p = client.post("/projects", json={"name": "Review", "pack_template": "kaneka"}).json()
    pdf = _pdf_with_text(["KMS-PR-PID-700-02"])
    client.post(f"/projects/{p['id']}/files", files={"file": ("d.pdf", io.BytesIO(pdf), "application/pdf")},
                data={"role": "drawings"})
    sheet = client.get(f"/projects/{p['id']}/sheets").json()[0]
    with SessionLocal() as s:
        ids = []
        for key, state in (("PT-1711", "auto"), ("T-1711", "needs_review"), ("XX", "needs_review")):
            n = Node(project_id=uuid.UUID(p["id"]), sheet_id=uuid.UUID(sheet["id"]), type="Instrument", key=key,
                     attrs={"letters": key.split("-")[0], "location": "local"}, bbox=[10, 10, 20, 20],
                     source=Source.glyph, confidence=0.5, review_state=state, producer="test")
            s.add(n)
            s.flush()
            ids.append(str(n.id))
        s.commit()

    rv = client.get(f"/sheets/{sheet['id']}/review").json()
    assert rv["nodes"][0]["review_state"] == "needs_review" and rv["nodes"][0]["display_bbox"]
    assert rv["tiles"]["maxLevel"] > 10
    tile = client.get(f"/sheets/{sheet['id']}/tiles/{rv['tiles']['maxLevel'] - 4}/0/0.png")
    assert tile.status_code == 200 and tile.content.startswith(b"\x89PNG")

    fixed = client.post(f"/nodes/{ids[1]}/review", json={"action": "correct", "key": "TI-1711"}).json()
    assert fixed["review_state"] == "corrected" and fixed["attrs"]["letters"] == "TI"
    assert client.post("/nodes/review-bulk", json={"ids": [ids[2]], "action": "reject"}).json() == {"reviewed": 1}
    assert client.post(f"/nodes/{ids[0]}/review", json={"action": "bogus"}).status_code == 400

    summary = client.get(f"/sheets/{sheet['id']}/summary").json()
    assert summary["counts"]["instruments"] == 2 and summary["review"]["rejected"] == 1
    doc = client.get(f"/sheets/{sheet['id']}/document.docx")
    assert doc.status_code == 200 and doc.content[:2] == b"PK"
    with SessionLocal() as s:
        events = s.query(ReviewEvent).filter(ReviewEvent.node_id.in_([uuid.UUID(i) for i in ids])).all()
        assert {e.action for e in events} == {"correct", "reject"}
        assert next(e for e in events if e.action == "correct").before["key"] == "T-1711"
