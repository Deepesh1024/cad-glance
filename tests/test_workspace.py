"""Checks against the samples' answer keys (exact, generated with the parts) and the API end to end.

    pip install -r requirements.txt pytest httpx && pytest -q
"""
import json
import os

import pytest

from cadglance import rfq, shop, workspace
from cadglance.cad import brep, merge, rebuild, stl

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
IDS = [s["id"] for s in json.load(open(os.path.join(SAMPLES, "index.json")))["samples"]]


def key(sid):
    return json.load(open(os.path.join(SAMPLES, sid, "answer_key.json")))


@pytest.fixture(scope="module")
def feats():
    return {sid: brep.features(brep.load(os.path.join(SAMPLES, sid, "model.step"))) for sid in IDS}


@pytest.mark.parametrize("sid", IDS)
def test_step_matches_answer_key(sid, feats):
    k, f = key(sid), feats[sid]
    assert abs(f["volume_mm3"] - k["volume_mm3"]) < 0.5
    assert f["part_type"] == k["envelope"]["type"]
    if f["part_type"] == "turned":
        assert f["profile"]["length"] == pytest.approx(k["envelope"]["length"])
        assert f["profile"]["max_dia"] == pytest.approx(k["envelope"]["max_dia"])
    else:
        L, W, H = (k["envelope"][x] for x in ("length", "width", "height"))
        assert sorted(f["bbox"]["size"]) == pytest.approx(sorted([L, W, H]))
    if k["profile"]:  # shafts: every diameter and length, groove and cross hole
        assert [(s["dia"], s["length"]) for s in f["profile"]["segments"]] == \
            [(s["dia"], s["length"]) for s in k["profile"]["segments"]]
        if k["profile"]["groove"]:
            g = f["profile"]["grooves"][0]
            assert (g["dia"], g["width"]) == (k["profile"]["groove"]["dia"], k["profile"]["groove"]["width"])
        if k["profile"]["cross_hole"]:
            assert f["profile"]["cross_holes"][0]["dia"] == k["profile"]["cross_hole"]["dia"]
    else:  # blocks and flanges: every hole group, its count, size, counterbore, countersink and bolt circle
        got = sorted((g["count"], g["dia"], (g["cbore"] or {}).get("dia"), (g["csink"] or {}).get("dia"), g["pcd"])
                     for g in f["holes"])
        want = []
        for h in k["holes_3d"]:
            want.append((len(h["centres"]), h["dia"], h["cbore"][0] if h["cbore"] else None, h["csink"], h["pcd"]))
        if k["family"] == "flange":
            bore = k["params"].get("bore")
            if bore:
                want.append((1, bore, None, None, None))
        assert got == sorted(want)


def test_pocket_found(feats):
    p = key("block-3")["params"]["pocket"]  # [x, y, length, width, depth]
    pk = feats["block-3"]["pockets"]
    assert len(pk) == 1 and pk[0]["depth"] == p[4] and pk[0]["floor_area"] == pytest.approx(p[2] * p[3])


@pytest.mark.parametrize("sid", ["shaft-1", "shaft-3", "block-1", "flange-2"])
def test_rebuild_from_answer_key_reads_back(sid):
    k = key(sid)
    shape, notes = rebuild.build({"extract_envelope": k["envelope"], "extract_holes": k["holes"],
                                  "extract_profile": k["profile"]})
    f = brep.features(shape)
    assert f["part_type"] == k["envelope"]["type"] and notes
    if k["profile"]:
        assert [(s["dia"], s["length"]) for s in f["profile"]["segments"]] == \
            [(s["dia"], s["length"]) for s in k["profile"]["segments"]]
    else:
        assert sum(g["count"] for g in f["holes"]) == sum(h["count"] for h in k["holes"])


def test_cross_check_catches_thread_misread(feats):
    reading = {"extract_holes": [{"kind": "tapped", "count": 2, "dia": None, "thread": "M6x1.6", "depth": 9},
                                 {"kind": "tapped", "count": 2, "dia": None, "thread": "M10", "depth": "THRU"}],
               "extract_envelope": {"type": "prismatic", "length": 135, "width": 120, "height": 30}}
    merged, agree = merge.combine(reading, merge.model_answers(feats["block-2"]))
    notes = " ".join(a["note"] or "" for a in agree)
    assert "fits M6" in notes and "probably Ø10" in notes
    assert sum(1 for a in agree if a["status"] == "agrees") == 3  # the three stock sizes


def test_quote_lines_map_to_faces(feats):
    k = key("block-3")
    out = workspace.analyze({"extract_holes": k["holes"], "read_title": k["title"]}, feats["block-3"], shop.load())
    ops = out["estimate"]["routing"]
    assert any(o["name"].startswith("Mill pocket") and o["faces"] for o in ops)
    assert all(o["faces"] for o in ops if o["name"].startswith(("Drill", "Counterbore")))
    assert out["face_cost"] and all(v >= 0 for v in out["face_cost"].values())


def test_stl_volume():
    v, t = stl.read(os.path.join(SAMPLES, "block-3", "model.stl"))
    f = stl.features(v, t)
    assert f["volume_mm3"] == pytest.approx(key("block-3")["volume_mm3"], rel=0.01)


@pytest.mark.parametrize("text,want", [("Please quote 50 / 200 pcs.", [50, 200]), ("quote 10, 50 and 250 pcs", [10, 50, 250]),
                                       ("Qty: 10 / 50", [10, 50]), ("Annual volume about 1,000 pcs.", [])])
def test_rfq_quantities(text, want):
    assert rfq.read(text)["quantities"] == want


def test_api_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("CADGLANCE_DATA", str(tmp_path))
    monkeypatch.setenv("CADGLANCE_READER", "none")
    import importlib

    import api.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    c = TestClient(appmod.app)
    pr = c.post("/api/projects/from-sample", json={"sample": "block-2"}).json()
    pid = pr["parts"][0]["id"]
    a = c.post(f"/api/parts/{pid}/analyze", json={}).json()
    assert a["estimate"]["breaks"] and a["rfq"]["compare"]  # the sample RFQ asks for stainless, the drawing says C45E
    assert c.get(f"/api/parts/{pid}/mesh").json()["faces"]
    holes = a["merged"]["extract_holes"]
    c.put(f"/api/parts/{pid}/answers/extract_holes", json={"answer": [dict(h, fit="H7") for h in holes]})
    assert c.get("/api/memory").json()["corrections"]
    assert c.post(f"/api/parts/{pid}/quotes", json={}).json()["id"]
    fb = c.post("/api/feedback", json={"topic": "test", "comment": "x"}).json()
    assert fb["issue_url"].startswith("https://github.com/")
    pr2 = c.post("/api/projects/from-sample", json={"sample": "shaft-2", "with_model": False}).json()
    r = c.post(f"/api/parts/{pr2['parts'][0]['id']}/rebuild").json()
    assert r["model"]["source"] == "rebuilt"


def test_hosted_sessions_are_separate(monkeypatch):
    monkeypatch.setenv("CADGLANCE_HOSTED", "1")
    monkeypatch.setenv("CADGLANCE_READER", "none")
    import importlib

    import api.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient
    a, b = TestClient(appmod.app, base_url="https://testserver"), TestClient(appmod.app, base_url="https://testserver")
    pr = a.post("/api/projects/from-sample", json={"sample": "block-1"}).json()
    assert [p["id"] for p in a.get("/api/projects").json()] == [pr["id"]]
    assert b.get("/api/projects").json() == []
    assert b.get(f"/api/parts/{pr['parts'][0]['id']}").status_code == 404
    monkeypatch.delenv("CADGLANCE_HOSTED")
    importlib.reload(appmod)


def _poll(c, jid):
    import time
    for _ in range(200):
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] != "running":
            return j
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_hosted_live_reading_jobs(monkeypatch):
    """Hosted: samples are read live in background jobs; a failed question falls back to the recorded reading."""
    monkeypatch.setenv("CADGLANCE_HOSTED", "1")
    monkeypatch.setenv("CADGLANCE_READER", "space")
    import importlib

    import api.app as appmod
    importlib.reload(appmod)
    from fastapi.testclient import TestClient

    class Fake:
        def ask(self, image, kind):
            if kind == "read_title":
                raise RuntimeError("GPU quota exceeded")
            return '<answer>{"type": "prismatic", "length": 135, "width": 120, "height": 30}</answer>'

    monkeypatch.setattr(appmod, "reader", lambda: Fake())
    c = TestClient(appmod.app, base_url="https://testserver")
    assert c.get("/api/info").json()["auto_read"] is True
    pid = c.post("/api/projects/from-sample", json={"sample": "block-2"}).json()["parts"][0]["id"]
    assert not (c.get(f"/api/parts/{pid}").json().get("reading") or {}).get("answers")  # nothing until read live

    jid = c.post(f"/api/parts/{pid}/read/extract_envelope?background=1").json()["job"]
    live = _poll(c, jid)
    assert live["status"] == "done" and live["result"]["answer"]["height"] == 30 and not live["result"].get("fallback")
    fb = _poll(c, c.post(f"/api/parts/{pid}/read/read_title?background=1").json()["job"])
    assert fb["status"] == "done" and fb["result"]["fallback"] and fb["result"]["answer"]["title"]
    ans = c.get(f"/api/parts/{pid}").json()["reading"]["answers"]
    assert set(ans) == {"extract_envelope", "read_title"}  # both kept
    other = TestClient(appmod.app, base_url="https://testserver")
    assert other.get(f"/api/jobs/{jid}").status_code == 404  # another browser can't see this job
    monkeypatch.delenv("CADGLANCE_HOSTED")
    importlib.reload(appmod)


def test_plain_dims_dropped_from_callouts():
    from cadglance.snap import split_plain_dims
    keep, drop = split_plain_dims([".250", "70.4", "R5", "18.80 ±0.1", "12,5", "45°", "Ø6.35", "[0.250]",
                                   "M6x1 THRU", "4X Ø5.5", "-.000", "1x45°", "Ø 5+0,2", "25 Places", None])
    assert drop == [".250", "70.4", "R5", "18.80 ±0.1", "12,5", "45°"]
    assert keep == ["Ø6.35", "[0.250]", "M6x1 THRU", "4X Ø5.5", "-.000", "1x45°", "Ø 5+0,2", "25 Places", None]
    assert split_plain_dims({"not": "a list"}) == ({"not": "a list"}, [])


def test_read_drops_plain_dims_and_lists_them_for_review():
    from cadglance.core import read

    class Fake:
        def ask(self, image, kind):
            return '<answer>["M6x1.0 THRU", ".250", "70.4"]</answer>' if kind == "read_callouts" else "<answer>{}</answer>"

    out, _ = read(os.path.join(SAMPLES, IDS[0], "drawing.pdf"), Fake(), kinds=["read_callouts"])
    d = out["details"]["read_callouts"]
    assert d["model_answer"] == ["M6x1.0 THRU", ".250", "70.4"]
    assert ".250" not in out["answers"]["read_callouts"] and "70.4" not in out["answers"]["read_callouts"]
    assert d["dropped"] == [".250", "70.4"]
    assert [r["model"] for r in out["review"] if r["status"] == "dropped as a dimension"] == [".250", "70.4"]


def _texts(*lines):
    from cadglance.ingest import Text
    return [Text(s, (0.1, 0.1 * i, 0.2, 0.1 * i + 0.05), "line") for i, s in enumerate(lines, 1)]


def test_depth_mark_read_as_tolerance_is_corrected():
    from cadglance.snap import Index
    ix = Index(_texts("Motor recess Ø10.6 ↓0.5 at (28.0, 15.5)", "Depth ±0.05", "Ø6 ↧4", "2.0 ±0.1"))
    v, st, sheet, _ = ix.snap("Motor recess Ø10.6 ±0.5 at (28.0, 15.5)")
    assert (v, st) == ("Motor recess Ø10.6 ↓0.5 at (28.0, 15.5)", "corrected")
    assert ix.snap("Ø6 ±4")[:2] == ("Ø6 ↧4", "corrected")
    assert ix.snap("2.0 ±0.1")[:2] == ("2.0 ±0.1", "confirmed")  # a real tolerance is left alone


def test_cut_off_list_is_salvaged():
    from cadglance.text import salvage_list
    assert salvage_list('<answer>\n["70.4", "2.0 ±0.05", "0.5", "0.5", "0.5", "0.') == ["70.4", "2.0 ±0.05", "0.5"]
    assert salvage_list('<answer>["70.4"]</answer>') is None
    assert salvage_list('<answer>[{"dia": 4, "x": "a') is None
    assert salvage_list("no answer") is None


def test_corner_radii_and_slot_ends_are_not_holes(tmp_path):
    import cadquery as cq
    from cadglance.cad import brep
    part = (cq.Workplane("XY").box(80, 50, 12).faces(">Z").workplane().rect(60, 30).cutBlind(-6)
            .edges("|Z").edges(cq.selectors.BoxSelector((-31, -16, -1), (31, 16, 7))).fillet(4)
            .faces(">Z").workplane(origin=(0, 20, 0)).slot2D(12, 4).cutThruAll()
            .faces(">Z").workplane(origin=(35, 0, 0)).hole(5))
    f = brep.features(part.val())
    assert [(h["count"], h["dia"]) for h in f["holes"]] == [(1, 5.0)]
    assert [p["depth"] for p in f["pockets"]] == [6.0]


def test_side_hole_gets_its_own_setup_and_thru_thread_is_flagged():
    import cadquery as cq
    from cadglance import shop, workspace
    from cadglance.cad import brep
    part = (cq.Workplane("XY").box(80, 50, 20).faces(">Z").workplane().rect(60, 30, forConstruction=True).vertices()
            .hole(5, 10).faces(">Y").workplane(centerOption="CenterOfBoundBox").hole(6))
    f = brep.features(part.val())
    out = workspace.analyze({"extract_holes": [{"kind": "tapped", "count": 4, "dia": None, "thread": "M6",
                                                "depth": "THRU"}]}, f, shop.load(None), quantities=[1])
    assert sum("set up on the side" in o["name"] for o in out["estimate"]["routing"]) == 1
    assert any("read as THRU off the drawing, 10 mm blind" in a["note"] for a in out["agreement"])


def test_finish_named_in_the_rfq_is_quoted():
    from cadglance import shop, workspace
    out = workspace.analyze({"extract_envelope": {"type": "prismatic", "length": 80, "width": 48, "height": 12.6}},
                            shop=shop.load(None), rfq_text="Please quote 10 / 100 pcs, black anodize Type II.")
    assert [o["name"] for o in out["estimate"]["outside"]] == ["anodise"]
    assert [b["qty"] for b in out["estimate"]["breaks"]] == [10, 100]


def test_rectangle_of_holes_is_not_a_bolt_circle():
    import cadquery as cq
    from cadglance.cad import brep
    def pcd(x, y):
        p = cq.Workplane("XY").box(80, 80, 10).faces(">Z").workplane().rect(x, y, forConstruction=True).vertices().hole(5)
        return brep.features(p.val())["holes"][0]["pcd"]
    assert pcd(60, 30) is None
    assert round(pcd(40, 40), 2) == 56.57


def test_rfq_quantities_and_drawing_numbers_are_not_grades():
    from cadglance import rfq
    f = rfq.read("Please quote the shell (OP0-MECH-003 Rev B), aluminium 6061-T6, in 1 / 10 / 100 / 1000 pcs.")
    assert f["material"]["grades"] == ["3.3211"]  # 6061
    assert f["quantities"] == [1, 10, 100, 1000]
    assert rfq.read("20 pcs in AISI 303 stainless.")["material"]["grades"]
