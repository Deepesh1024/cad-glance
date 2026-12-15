"""Build the workspace samples with the DimBench-RFQ generator: one folder per part holding the 3D model (STEP and
STL), its drawing (vector PDF with real text, and PNG) and the full answer key, including where every hole is in 3D.

    DIMBENCH_REPO=~/Desktop/vlm-drawing-rl python tools/make_samples.py

The generator lives in the DimBench-RL repository (github.com/Deepesh1024/DimBench-RL); point DIMBENCH_REPO at a
checkout. Samples are picked so that together they show every feature the workspace handles.
"""
import json
import os
import random
import shutil
import sys

import matplotlib

matplotlib.use("Agg")
matplotlib.rcParams["pdf.fonttype"] = 42  # TrueType in the PDF, so its text can be read back exactly
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.expanduser(os.environ.get("DIMBENCH_REPO", "~/Desktop/vlm-drawing-rl")))
import cadquery as cq  # noqa: E402
from dimbench_rfq.parts import build, envelope, hole_table, profile, sample  # noqa: E402
from dimbench_rfq.sheet import drawing  # noqa: E402
from dimbench_rfq.tasks import _title  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
SEED = 47_000_000  # outside the benchmark's train/test/hard seeds


def wanted(part):
    """Keep parts that show something: blocks with two or more hole kinds, shafts with a thread and a groove or
    cross hole, flanges with a bolt circle."""
    if part.family == "block":
        return len({g.kind for g in part.holes}) >= 2
    if part.family == "shaft":
        p = part.p
        return bool(p["thread"]) and bool(p["groove"] or p["cross"]) and any(p["tols"])
    return any(g.pcd for g in part.holes)


def holes_3d(part):
    """Every hole group with its centres, as the generator placed them (block: top face, drilled along -z)."""
    out = []
    for g in part.holes:
        out.append({"kind": g.kind, "centres": [list(c) for c in g.centres], "dia": g.dia, "depth": g.depth,
                    "thread": g.thread, "thread_depth": g.thread_depth, "cbore": list(g.cbore) if g.cbore else None,
                    "csink": g.csink, "fit": g.fit, "pcd": g.pcd})
    return out


def make(family, n, start):
    made, i = [], start
    while len(made) < n:
        r = random.Random(SEED + i)
        i += 1
        part = sample(family, r)
        if not wanted(part):
            continue
        solid = build(part)
        title = _title(part, solid, r)
        for k in ("material", "general_tolerance", "drawing_no"):  # samples show a complete title block
            if not title.get(k):
                title[k] = {"material": "EN AW-6082 T6", "general_tolerance": "ISO 2768-mK",
                            "drawing_no": f"CG-{1000 + i}-01"}[k]
        projection = r.choice(("first", "third"))
        sh, dims, callouts, title = drawing(part, solid, title, projection, r=r, extra=lambda s: s)
        pid = f"{family}-{len(made) + 1}"
        d = os.path.join(OUT, pid)
        os.makedirs(d, exist_ok=True)
        sh.image(close=False).save(os.path.join(d, "drawing.png"))
        sh.fig.savefig(os.path.join(d, "drawing.pdf"), format="pdf", facecolor=sh.fig.get_facecolor())
        plt.close(sh.fig)
        cq.exporters.export(solid, os.path.join(d, "model.step"))
        cq.exporters.export(solid, os.path.join(d, "model.stl"), tolerance=0.05, angularTolerance=0.2)
        key = {"family": family, "projection": projection, "title": title, "dims": dims, "callouts": callouts,
               "holes": hole_table(part), "envelope": envelope(part),
               "profile": profile(part) if family == "shaft" else None, "holes_3d": holes_3d(part),
               "params": {k: v for k, v in part.p.items() if isinstance(v, (int, float, str, list, tuple, type(None)))},
               "volume_mm3": round(solid.val().Volume(), 2)}
        with open(os.path.join(d, "answer_key.json"), "w", encoding="utf-8") as f:
            json.dump(key, f, ensure_ascii=False, indent=1, default=list)
        made.append({"id": pid, "family": family, "title": title["title"], "material": title.get("material"),
                     "drawing_no": title.get("drawing_no"), "envelope": key["envelope"],
                     "files": ["model.step", "model.stl", "drawing.pdf", "drawing.png", "answer_key.json"]})
        print(pid, title["title"], key["envelope"], flush=True)
    return made


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    index = make("block", 3, 0) + make("shaft", 3, 1000) + make("flange", 2, 2000)
    with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"source": "DimBench-RFQ generator (github.com/Deepesh1024/DimBench-RL), seeds from "
                             f"{SEED}; not in the benchmark", "samples": index}, f, indent=1)


if __name__ == "__main__":
    main()
