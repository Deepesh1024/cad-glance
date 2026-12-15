"""CADGlance workspace API.

    uvicorn api.app:app --port 8000          # then open http://127.0.0.1:8000 (after `npm run build` in web/)

Environment
  CADGLANCE_DATA      where projects, parts and memory are kept (default ./workspace_data)
  CADGLANCE_READER    "space" (the free hosted demo, default), "vllm:http://127.0.0.1:8001/v1" or "none"
  CADGLANCE_HOSTED=1  public demo mode: every browser gets its own temporary workspace, deleted after a few hours
  CADGLANCE_ISSUES    GitHub repository that feedback issues are opened on (default Deepesh1024/cad-glance)
"""
import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.parse
import uuid

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from cadglance import library, rfq, shop as shop_mod, specs, workspace
from cadglance.model import KINDS

from .store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
WEB = os.path.join(ROOT, "web", "dist")
DATA = os.environ.get("CADGLANCE_DATA", os.path.join(ROOT, "workspace_data"))
HOSTED = os.environ.get("CADGLANCE_HOSTED") == "1"
AUTO_READ = HOSTED and os.environ.get("CADGLANCE_READER", "space") != "none"  # hosted: samples are read live when opened
READER = os.environ.get("CADGLANCE_READER", "space")
ISSUES = os.environ.get("CADGLANCE_ISSUES", "Deepesh1024/cad-glance")
MAX_UPLOAD = 60 * 1024 * 1024
MODEL_EXT = {".step": "step", ".stp": "step", ".stl": "stl"}
DRAWING_EXT = {".pdf", ".png", ".jpg", ".jpeg"}

app = FastAPI(title="CADGlance workspace", docs_url="/api/docs", openapi_url="/api/openapi.json")

# ------------------------------------------------------------------------------------------------ workspaces

_stores, _stores_lock = {}, threading.Lock()
SESSION_TTL = 6 * 3600


def get_store(request: Request, response: Response) -> Store:
    if not HOSTED:
        with _stores_lock:
            if "local" not in _stores:
                _stores["local"] = Store(DATA)
            return _stores["local"]
    sid = request.cookies.get("cg_session")
    if not sid or not re.fullmatch(r"[0-9a-f]{32}", sid):
        sid = uuid.uuid4().hex
        # the hosted demo runs inside the Hugging Face page's iframe, where only a SameSite=None cookie is sent back
        response.set_cookie("cg_session", sid, max_age=SESSION_TTL, httponly=True, samesite="none", secure=True)
    with _stores_lock:
        now = time.time()
        for k, (st, seen) in list(_stores.items()):
            if now - seen > SESSION_TTL:
                st.db.close()
                shutil.rmtree(st.root, ignore_errors=True)
                del _stores[k]
        if sid not in _stores:
            _stores[sid] = (Store(os.path.join(tempfile.gettempdir(), "cadglance", sid)), now)
        st, _ = _stores[sid]
        _stores[sid] = (st, now)
        return st


# ------------------------------------------------------------------------------------------------- readers

_client = {}


_reader_lock = threading.Lock()
_warm = {"state": "idle", "since": 0.0}


def reader():
    if READER == "none":
        raise HTTPException(503, "No drawing reader is set up (CADGLANCE_READER=none).")
    with _reader_lock:
        if READER not in _client:
            from cadglance import model
            if READER == "space":
                _client[READER] = model.SpaceClient(token=os.environ.get("HF_TOKEN") or None)
            elif READER.startswith("vllm:"):
                _client[READER] = model.VLLMClient(READER[5:])
            else:
                raise HTTPException(500, f"Unknown reader {READER!r}")
            _warm.update(state="ready", since=time.time())
    return _client[READER]


def set_reader(r):
    """Used when this API runs inside the model's own Space: questions go straight to the model in this process."""
    with _reader_lock:
        _client[READER] = r
    _warm.update(state="ready", since=time.time())


def _warm_up():
    try:
        reader()
    except Exception:
        with _reader_lock:
            _client.pop(READER, None)
        _warm.update(state="error", since=time.time())


@app.get("/api/warm")
def warm():
    """Wake the drawing reader up in the background (the first connection can take a minute)."""
    if READER == "none":
        return {"state": "off"}
    if _warm["state"] in ("idle", "error") and not (_warm["state"] == "error" and time.time() - _warm["since"] < 20):
        _warm.update(state="warming", since=time.time())
        threading.Thread(target=_warm_up, daemon=True).start()
    return {"state": _warm["state"]}


def reader_info():
    if READER == "space" and HOSTED:
        return {"kind": "space", "label": "DimBench-RFQ 4B drawing reader",
                "privacy": "Demo workspace: files are kept for this browser only and deleted after 6 hours. Please don't upload confidential drawings."}
    if READER == "space":
        return {"kind": "space", "label": "DimBench-RFQ 4B on the free hosted demo",
                "privacy": "Drawings are sent to Hugging Face to be read. Use your own GPU for confidential drawings."}
    if READER.startswith("vllm:"):
        return {"kind": "vllm", "label": "DimBench-RFQ 4B on your own server", "privacy": None}
    return {"kind": "none", "label": "No reader", "privacy": None}


# ------------------------------------------------------------------------------------------------- helpers

def _safe_name(name):
    base = os.path.basename(name or "file")
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" .") or "file"
    return base[:120]


def _need(x, what="Not found"):
    if not x:
        raise HTTPException(404, what)
    return x


def answers_of(part):
    """The reading with your edits on top."""
    a = dict(((part.get("reading") or {}).get("answers")) or {})
    a.update(part.get("edits") or {})
    return a


def process_model(st, pid, path, kind, source="upload", notes=None):
    from cadglance.cad import brep, stl
    d = st.part_dir(pid)
    if kind == "step":
        shape = brep.load(path)
        if shape is None or not shape.Solids():
            raise HTTPException(422, "The STEP file has no solid in it.")
        feats = brep.features(shape)
        mesh = brep.mesh(shape)
    else:
        v, t = stl.read(path)
        feats = stl.features(v, t)
        mesh = stl.mesh(v, t)
    with open(os.path.join(d, "mesh.json"), "w") as f:
        json.dump(mesh, f, separators=(",", ":"))
    model = {"source": source, "file": os.path.basename(path), "kind": kind, "features": feats, "notes": notes or [],
             "version": uuid.uuid4().hex[:6]}
    st.set_part(pid, model=model)
    return model


def process_drawing(st, pid, path):
    """Render each page for the viewer and keep the PDF's own text with its boxes (for the sheet check)."""
    from cadglance.ingest import load
    d = st.part_dir(pid)
    ext = os.path.splitext(path)[1].lower()
    pages = []
    if ext == ".pdf":
        import pymupdf
        doc = pymupdf.open(path)
        n = min(len(doc), 20)
        for i in range(n):
            pg = doc[i]
            zoom = 2400 / max(pg.rect.width, pg.rect.height)
            pix = pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            out = f"sheet-{i + 1}.png"
            pix.save(os.path.join(d, out))
            sheet = load(path, i + 1)
            pages.append({"page": i + 1, "image": out, "width": pix.width, "height": pix.height,
                          "has_text": sheet.has_text,
                          "texts": [{"text": t.text, "box": t.box} for t in sheet.texts if t.kind == "line"]})
    else:
        from PIL import Image
        img = Image.open(path).convert("RGB")
        out = "sheet-1.png"
        img.save(os.path.join(d, out))
        pages.append({"page": 1, "image": out, "width": img.width, "height": img.height, "has_text": False,
                      "texts": []})
    with open(os.path.join(d, "sheet.json"), "w") as f:
        json.dump({"pages": pages}, f)
    return pages


def add_files(st, pid, files):
    """Store uploaded files and process each: a 3D model (STEP or STL) and/or a drawing (PDF or image)."""
    part = st.part(pid)
    have = part.get("files") or {}
    d = st.part_dir(pid)
    for name, data in files:
        ext = os.path.splitext(name)[1].lower()
        if ext not in MODEL_EXT and ext not in DRAWING_EXT:
            raise HTTPException(415, f"{name}: add STEP, STP, STL, PDF, PNG or JPG files.")
        name = _safe_name(name)
        path = os.path.join(d, name)
        with open(path, "wb") as f:
            f.write(data)
        if ext in MODEL_EXT:
            process_model(st, pid, path, MODEL_EXT[ext])
            have["model"] = name
        else:
            pages = process_drawing(st, pid, path)
            have["drawing"] = name
            have["pages"] = len(pages)
            st.set_part(pid, reading=None)  # a new drawing needs a new reading
    st.set_part(pid, files=have)


# ------------------------------------------------------------------------------------------------- samples

def samples_index():
    with open(os.path.join(SAMPLES, "index.json"), encoding="utf-8") as f:
        return json.load(f)


SAMPLE_RFQ = {
    "block": ("Hello, please quote {q} pcs of the attached {title} (drawing {dno}). Material {mat}, finish as per "
              "drawing. 3.1 material certificate required. Delivery 4 weeks after order. Quote due by Friday."),
    "shaft": ("Hi, could you quote {q} pieces of {title}, drawing {dno}, in {mat}? We need a CoC with every "
              "delivery and a first article inspection report. Annual volume about 1,000 pcs. Delivery DAP."),
    "flange": ("Request for quotation: {title} (drawing {dno}), {q} pcs, material {mat}. Inspection report and "
               "RoHS declaration needed. Please quote by end of next week."),
}


def sample_rfq(s, k):
    t = s.get("title") or "part"
    mat = s.get("material") or "per drawing"
    if s["id"] == "block-2":
        mat = "1.4305 stainless"  # deliberately not what the drawing says, to show the RFQ cross-check
    return SAMPLE_RFQ[s["family"]].format(q=["10 / 50", "25 / 100", "5 / 20 / 100"][k % 3], title=t.title(),
                                          dno=s.get("drawing_no") or "attached", mat=mat)


# ---------------------------------------------------------------------------------------------- endpoints

@app.get("/api/info")
def info():
    return {"reader": reader_info(), "hosted": HOSTED, "auto_read": AUTO_READ, "kinds": KINDS, "issues_repo": ISSUES,
            "materials": list(shop_mod.DEFAULT["materials"]), "treatments": list(shop_mod.DEFAULT["outside_processing"])}


@app.get("/api/samples")
def samples():
    return samples_index()


@app.get("/api/samples/{sid}/{name}")
def sample_file(sid: str, name: str):
    if not re.fullmatch(r"[a-z]+-\d+", sid) or name not in (
            "drawing.png", "drawing.pdf", "model.step", "model.stl", "answer_key.json"):
        raise HTTPException(404)
    return FileResponse(os.path.join(SAMPLES, sid, name))


@app.get("/api/projects")
def projects(st: Store = Depends(get_store)):
    return st.projects()


@app.post("/api/projects")
async def create_project(request: Request, st: Store = Depends(get_store)):
    b = await request.json()
    name = (b.get("name") or "").strip() or "New RFQ"
    prid = st.create_project(name[:120], b.get("customer"), b.get("rfq_text"), b.get("due"))
    return st.project(prid)


@app.post("/api/projects/from-sample")
async def project_from_sample(request: Request, st: Store = Depends(get_store)):
    """A project with one sample part (or several), its RFQ text, drawing, 3D model and a genuine model reading."""
    b = await request.json()
    ids = b.get("samples") or [b.get("sample")]
    idx = {s["id"]: s for s in samples_index()["samples"]}
    chosen = [idx[i] for i in ids if i in idx]
    if not chosen:
        raise HTTPException(404, "No such sample")
    first = chosen[0]
    name = b.get("name") or (f"{first['title'].title()} RFQ" if len(chosen) == 1 else "Sample RFQ")
    prid = st.create_project(name, "Sample customer", sample_rfq(first, list(idx).index(first["id"])), None)
    for s in chosen:
        add_sample_part(st, prid, s, b.get("with_model", True))
    return st.project(prid)


def add_sample_part(st, prid, s, with_model=True):
    pid = st.create_part(prid, s["title"].title(), sample=s["id"])
    src = os.path.join(SAMPLES, s["id"])
    files = [("drawing.pdf", open(os.path.join(src, "drawing.pdf"), "rb").read())]
    if with_model:
        files.append(("model.step", open(os.path.join(src, "model.step"), "rb").read()))
    add_files(st, pid, files)
    rp = os.path.join(src, "reading.json")
    if os.path.exists(rp):
        with open(rp, encoding="utf-8") as f:
            reading = json.load(f)
        reading["recorded"] = True
        if AUTO_READ:  # read live by the model when opened; the recorded reading only stands in if a question fails
            shutil.copy(rp, os.path.join(st.part_dir(pid), "fallback_reading.json"))
        else:
            st.set_part(pid, reading=reading)
    return pid


@app.get("/api/projects/{prid}")
def project(prid: str, st: Store = Depends(get_store)):
    return _need(st.project(prid))


@app.patch("/api/projects/{prid}")
async def update_project(prid: str, request: Request, st: Store = Depends(get_store)):
    _need(st.project(prid))
    st.update_project(prid, await request.json())
    return st.project(prid)


@app.delete("/api/projects/{prid}")
def delete_project(prid: str, st: Store = Depends(get_store)):
    st.delete_project(prid)
    return {"ok": True}


@app.post("/api/projects/{prid}/parts")
async def create_part(prid: str, request: Request, st: Store = Depends(get_store)):
    _need(st.project(prid))
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("application/json"):
        b = await request.json()
        idx = {s["id"]: s for s in samples_index()["samples"]}
        s = _need(idx.get(b.get("sample")), "No such sample")
        return st.part(add_sample_part(st, prid, s, b.get("with_model", True)))
    form = await request.form()
    files = [f for f in form.getlist("files") if hasattr(f, "read")]
    if not files:
        raise HTTPException(400, "Add a STEP, STL, PDF or image file.")
    data = []
    total = 0
    for f in files:
        blob = await f.read()
        total += len(blob)
        if total > MAX_UPLOAD:
            raise HTTPException(413, "Files over 60 MB in total are not accepted.")
        data.append((f.filename, blob))
    name = (form.get("name") or os.path.splitext(_safe_name(files[0].filename))[0])[:120]
    pid = st.create_part(prid, name)
    try:
        add_files(st, pid, data)
    except HTTPException:
        st.delete_part(pid)
        raise
    except Exception as e:  # a file that cannot be read
        st.delete_part(pid)
        raise HTTPException(422, f"Could not read the file: {e}")
    return part_view(st, pid)


@app.post("/api/parts/{pid}/files")
async def add_part_files(pid: str, files: list[UploadFile] = File(...), st: Store = Depends(get_store)):
    _need(st.part(pid))
    data = [(f.filename, await f.read()) for f in files]
    if sum(len(b) for _, b in data) > MAX_UPLOAD:
        raise HTTPException(413, "Files over 60 MB in total are not accepted.")
    try:
        add_files(st, pid, data)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(422, f"Could not read the file: {e}")
    return part_view(st, pid)


def part_view(st, pid):
    p = _need(st.part(pid))
    d = st.part_dir(pid)
    sheet = None
    if os.path.exists(os.path.join(d, "sheet.json")):
        with open(os.path.join(d, "sheet.json")) as f:
            sheet = json.load(f)
    p["sheet"] = sheet
    p["answers"] = answers_of(p)
    p["quotes"] = st.q("select id, created, label, summary from quotes where part_id = ? order by created desc", (pid,))
    # what you have corrected on other parts: shown on the reading, so those fields get a second look
    hints = {}
    for r in st.q("select question, field, count(distinct part_id) as n from corrections where part_id != ? "
                  "group by question, field", (pid,)):
        f = re.sub(r"\[\d+\]\.?", "", r["field"]) or "value"
        hints.setdefault(r["question"], {})
        hints[r["question"]][f] = hints[r["question"]].get(f, 0) + r["n"]
    p["memory_hints"] = hints
    return p


@app.get("/api/parts/{pid}")
def get_part(pid: str, st: Store = Depends(get_store)):
    return part_view(st, pid)


@app.patch("/api/parts/{pid}")
async def update_part(pid: str, request: Request, st: Store = Depends(get_store)):
    p = _need(st.part(pid))
    b = await request.json()
    if "name" in b:
        st.set_part(pid, name=str(b["name"])[:120])
    if "settings" in b and isinstance(b["settings"], dict):
        st.set_part(pid, settings=(p.get("settings") or {}) | b["settings"])
    return part_view(st, pid)


@app.delete("/api/parts/{pid}")
def delete_part(pid: str, st: Store = Depends(get_store)):
    st.delete_part(pid)
    return {"ok": True}


@app.get("/api/parts/{pid}/mesh")
def mesh(pid: str, st: Store = Depends(get_store)):
    _need(st.part(pid))
    path = os.path.join(st.part_dir(pid), "mesh.json")
    _need(os.path.exists(path), "No 3D model")
    return FileResponse(path, media_type="application/json")


@app.get("/api/parts/{pid}/file/{name}")
def part_file(pid: str, name: str, st: Store = Depends(get_store)):
    _need(st.part(pid))
    path = os.path.join(st.part_dir(pid), _safe_name(name))
    _need(os.path.exists(path))
    return FileResponse(path)


_jobs, _jobs_lock = {}, threading.Lock()


@app.post("/api/parts/{pid}/read/{kind}")
def read_kind(pid: str, kind: str, page: int = 1, background: int = 0, st: Store = Depends(get_store)):
    """Ask the model one question about the drawing and check its answer against the sheet's own text.
    With background=1 it returns a job id at once; poll /api/jobs/{id} for the answer."""
    p = _need(st.part(pid))
    if kind not in KINDS:
        raise HTTPException(404, "Unknown question")
    if not (p.get("files") or {}).get("drawing"):
        raise HTTPException(400, "Add a drawing (PDF or image) to read.")
    if not background:
        return _read(st, pid, kind, page)
    jid = uuid.uuid4().hex[:12]
    with _jobs_lock:
        now = time.time()
        for k in [k for k, j in _jobs.items() if now - j["started"] > 3600]:
            del _jobs[k]
        _jobs[jid] = {"status": "running", "kind": kind, "part": pid, "store": st.root, "started": now}

    def run():
        try:
            out = _read(st, pid, kind, page)
        except Exception as e:
            out = _fallback(st, pid, kind)
            if out is None:
                msg = e.detail if isinstance(e, HTTPException) else str(e)
                _jobs[jid].update(status="error", error=msg)
                return
        _jobs[jid].update(status="done", result=out)

    threading.Thread(target=run, daemon=True).start()
    return {"job": jid, "status": "running"}


@app.get("/api/jobs/{jid}")
def job(jid: str, st: Store = Depends(get_store)):
    j = _jobs.get(jid)
    if not j or j["store"] != st.root:
        raise HTTPException(404, "No such job")
    return {k: v for k, v in j.items() if k != "store"} | {"elapsed": round(time.time() - j["started"], 1)}


def _fallback(st, pid, kind):
    """The recorded reading of a sample stands in for a question the live reader could not answer."""
    path = os.path.join(st.part_dir(pid), "fallback_reading.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        rec = json.load(f)
    if kind not in (rec.get("answers") or {}):
        return None
    p = st.part(pid)
    reading = p.get("reading") or {"answers": {}, "details": {}}
    for k in ("source", "page", "pages", "text_source", "snapped"):
        reading.setdefault(k, rec.get(k))
    reading.update(reader=reader_info()["label"], date=time.strftime("%Y-%m-%d"))
    reading["answers"][kind] = rec["answers"][kind]
    reading["details"][kind] = dict(rec["details"][kind], fallback=True)
    reading["status_counts"] = _counts(reading)
    st.set_part(pid, reading=reading)
    return {"kind": kind, "answer": rec["answers"][kind], "detail": reading["details"][kind],
            "seconds": rec["details"][kind].get("seconds"), "fallback": True}


def _read(st, pid, kind, page):
    from cadglance.core import read
    p = _need(st.part(pid))
    name = (p.get("files") or {}).get("drawing")
    try:
        result, _ = read(os.path.join(st.part_dir(pid), name), reader(), kinds=[kind], page=page)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"The reader did not answer: {e}")
    p = _need(st.part(pid))  # re-read: other questions may have finished while this one ran
    reading = p.get("reading") or {}
    if reading.get("recorded") or reading.get("source") != name or reading.get("page") != page:
        reading = {"answers": {}, "details": {}}
    reading.update({"source": name, "page": page, "pages": result["pages"], "text_source": result["text_source"],
                    "snapped": result["snapped"], "reader": reader_info()["label"],
                    "date": time.strftime("%Y-%m-%d")})
    reading["answers"][kind] = result["answers"][kind]
    reading["details"][kind] = result["details"][kind]
    reading["status_counts"] = _counts(reading)
    st.set_part(pid, reading=reading)
    edits = p.get("edits") or {}
    edits.pop(kind, None)  # a fresh reading replaces your edit of that question
    st.set_part(pid, edits=edits)
    return {"kind": kind, "answer": result["answers"][kind], "detail": result["details"][kind],
            "seconds": result["details"][kind]["seconds"]}


def _counts(reading):
    c = {}
    for r in (reading.get("details") or {}).values():
        for it in r.get("items") or []:
            c[it["status"]] = c.get(it["status"], 0) + 1
    return c


@app.put("/api/parts/{pid}/answers/{kind}")
async def edit_answer(pid: str, kind: str, request: Request, st: Store = Depends(get_store)):
    """Your correction of one answer. The model's own answer is kept, and the change is remembered."""
    p = _need(st.part(pid))
    if kind not in KINDS:
        raise HTTPException(404)
    b = await request.json()
    new = b.get("answer")
    edits = p.get("edits") or {}
    model_ans = ((p.get("reading") or {}).get("answers") or {}).get(kind)
    if b.get("revert"):
        edits.pop(kind, None)
    else:
        edits[kind] = new
        for field, old, val in _diff(model_ans, new):
            st.add_correction(pid, kind, field, old, val)
    st.set_part(pid, edits=edits)
    return part_view(st, pid)


def _diff(a, b, prefix=""):
    """(field, old, new) for every leaf that changed."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            out += _diff(a.get(k), b.get(k), f"{prefix}.{k}" if prefix else k)
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and all(isinstance(x, dict) for x in a + b):
        out = []
        for i, (x, y) in enumerate(zip(a, b)):
            out += _diff(x, y, f"{prefix}[{i}]")
        return out
    return [] if a == b else [(prefix or "answer", a, b)]


@app.post("/api/parts/{pid}/rebuild")
def rebuild_part(pid: str, st: Store = Depends(get_store)):
    """2D to 3D: build a model from the reading (and your edits)."""
    from cadglance.cad import rebuild
    p = _need(st.part(pid))
    shape, notes = rebuild.build(answers_of(p))
    if shape is None:
        raise HTTPException(400, notes[0])
    path = os.path.join(st.part_dir(pid), "rebuilt.step")
    shape.exportStep(path)
    process_model(st, pid, path, "step", source="rebuilt", notes=notes)
    files = p.get("files") or {}
    files["model"] = "rebuilt.step"
    st.set_part(pid, files=files)
    return part_view(st, pid)


def effective_shop(st, overrides=None):
    return shop_mod.load(None, shop_mod._merge(st.setting("shop", {}) or {}, overrides or {}))


@app.post("/api/parts/{pid}/analyze")
async def analyze(pid: str, request: Request, st: Store = Depends(get_store)):
    p = _need(st.part(pid))
    b = await request.json()
    proj = st.project(p["project_id"])
    settings = {k: b.get(k) for k in ("material", "quantities", "treatments", "qty_index")}
    st.set_part(pid, settings=(p.get("settings") or {}) | {k: v for k, v in settings.items()})
    out = run_analysis(st, p, proj, settings, b.get("shop"))
    return out


def run_analysis(st, p, proj, settings, shop_over=None):
    sh = effective_shop(st, shop_over)
    feats = (p.get("model") or {}).get("features")
    reading = answers_of(p)
    qs = [int(q) for q in settings.get("quantities") or [] if str(q).isdigit() and int(q) > 0][:6] or None
    out = workspace.analyze(reading, feats, sh, material=settings.get("material") or None, quantities=qs,
                            treatments=settings.get("treatments"), rfq_text=(proj or {}).get("rfq_text"),
                            qty_index=int(settings.get("qty_index") or 0))
    if (p.get("model") or {}).get("source") == "rebuilt":
        out["agreement"] = []  # the model was built from this reading: there is nothing independent to compare
        out["rebuilt"] = True
    sig = library.signature(out["merged"])
    prev = p.get("settings") or {}
    est = out["estimate"]
    summary = None
    if est.get("breaks"):
        summary = {"currency": est["currency"], "breaks": [(b["qty"], b["unit"]) for b in est["breaks"]],
                   "material": est["stock"]["material"], "part_type": est["part_type"]}
    st.set_part(p["id"], settings=prev | {"_signature": sig, "_summary": summary})
    out["similar"] = similar(st, p, sig)
    out["shop"] = {"currency": sh["currency"], "rates": sh["machine_rate_per_hour"]}
    return out


def similar(st, p, sig, top=5):
    found = []
    for r in st.q("select p.id, p.name, p.settings, p.project_id, pr.name as project from parts p join projects pr "
                  "on pr.id = p.project_id where p.id != ?", (p["id"],)):
        s = (r.get("settings") or {}).get("_signature")
        if not s:
            continue
        score, diffs = library._compare(sig, s)
        if score >= 0.5:
            found.append({"id": r["id"], "name": r["name"], "project": r["project"], "project_id": r["project_id"],
                          "score": score, "differences": diffs, "summary": (r.get("settings") or {}).get("_summary")})
    found.sort(key=lambda x: -x["score"])
    return found[:top]


@app.post("/api/parts/{pid}/quotes")
async def save_quote(pid: str, request: Request, st: Store = Depends(get_store)):
    p = _need(st.part(pid))
    b = await request.json()
    proj = st.project(p["project_id"])
    out = run_analysis(st, p, proj, p.get("settings") or {})
    est = out["estimate"]
    if not est.get("breaks"):
        raise HTTPException(400, "Nothing to quote yet: the part size is unknown.")
    summary = {"currency": est["currency"], "breaks": [(x["qty"], x["unit"]) for x in est["breaks"]]}
    n = len(st.q("select id from quotes where part_id = ?", (pid,))) + 1
    qid = st.save_quote(pid, (b.get("label") or f"Version {n}")[:80], summary,
                        {"estimate": est, "agreement": out["agreement"], "checks": out["checks"],
                         "answers": out["merged"], "settings": p.get("settings"), "rfq": out["rfq"]})
    st.touch(p["project_id"])
    return {"id": qid, "summary": summary}


@app.get("/api/quotes/{qid}")
def get_quote(qid: str, st: Store = Depends(get_store)):
    return _need(st.quote(qid))


@app.get("/api/shop")
def get_shop(st: Store = Depends(get_store)):
    return {"shop": effective_shop(st), "overrides": st.setting("shop", {})}


@app.put("/api/shop")
async def put_shop(request: Request, st: Store = Depends(get_store)):
    b = await request.json()
    st.set_setting("shop", b.get("overrides") or {})
    return {"shop": effective_shop(st), "overrides": st.setting("shop", {})}


@app.get("/api/memory")
def memory(st: Store = Depends(get_store)):
    corr = st.corrections()
    by_field = {}
    for c in corr:
        k = f"{c['question']}.{re.sub(r'\[\d+\]\.?', '', c['field']) or 'value'}"
        by_field[k] = by_field.get(k, 0) + 1
    return {"corrections": corr, "most_corrected": sorted(by_field.items(), key=lambda x: -x[1])[:10],
            "feedback": st.feedback(), "projects": len(st.projects()),
            "parts": st.q("select count(*) as n from parts")[0]["n"],
            "quotes": st.q("select count(*) as n from quotes")[0]["n"]}


@app.post("/api/feedback")
async def feedback(request: Request, st: Store = Depends(get_store)):
    """Keep a note on a reading or a quote line, and make a pre-filled GitHub issue for the person to review and
    submit (nothing is posted from here)."""
    b = await request.json()
    topic = str(b.get("topic") or "Feedback")[:120]
    lines = [f"**Where:** {topic}" + (f" / `{b['field']}`" if b.get("field") else "")]
    if b.get("include_values", True):
        if b.get("model_value") is not None:
            lines.append(f"**CADGlance showed:** `{json.dumps(b['model_value'], ensure_ascii=False)[:500]}`")
        if b.get("expected"):
            lines.append(f"**Should be:** `{str(b['expected'])[:500]}`")
    if b.get("comment"):
        lines.append("")
        lines.append(str(b["comment"])[:3000])
    if b.get("sample"):
        lines.append(f"\nSample part: `{b['sample']}`")
    lines.append(f"\n_Reader: {reader_info()['label']}_")
    title = f"[feedback] {topic}"[:120]
    url = (f"https://github.com/{ISSUES}/issues/new?" +
           urllib.parse.urlencode({"title": title, "body": "\n".join(lines), "labels": "feedback"}))
    st.add_feedback(project_id=b.get("project_id"), part_id=b.get("part_id"), topic=topic, field=b.get("field"),
                    model_value=json.dumps(b.get("model_value"), ensure_ascii=False), expected=b.get("expected"),
                    comment=b.get("comment"), issue_url=url)
    return {"ok": True, "issue_url": url, "body": "\n".join(lines), "title": title}


@app.post("/api/rfq/read")
async def rfq_read(request: Request):
    b = await request.json()
    return rfq.read(b.get("text") or "")


# ------------------------------------------------------------------------------------------------- the app

if os.path.isdir(WEB):
    app.mount("/assets", StaticFiles(directory=os.path.join(WEB, "assets")), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = os.path.join(WEB, path)
        if path and os.path.isfile(f) and os.path.realpath(f).startswith(os.path.realpath(WEB)):
            return FileResponse(f)
        return FileResponse(os.path.join(WEB, "index.html"))
