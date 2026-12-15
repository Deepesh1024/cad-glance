"""Read every sample drawing with the real model (through the hosted demo) and save what it answered, so the
workspace can show genuine readings, mistakes included, without a GPU.

    python tools/read_samples.py            # all samples, all six questions that apply
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cadglance.core import read  # noqa: E402
from cadglance.model import KINDS, SpaceClient  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")


def main():
    client = SpaceClient()
    index = json.load(open(os.path.join(ROOT, "index.json")))
    for s in index["samples"]:
        out = os.path.join(ROOT, s["id"], "reading.json")
        if os.path.exists(out):
            continue
        kinds = [k for k in KINDS if k != "extract_profile" or s["family"] == "shaft"]
        t0 = time.time()
        result, _ = read(os.path.join(ROOT, s["id"], "drawing.pdf"), client, kinds=kinds)
        result["source"] = "drawing.pdf"
        result["reader"] = {"model": "deep1024/dimbench-rfq-qwen3-vl-4b-grpo", "via": "hosted demo",
                            "date": time.strftime("%Y-%m-%d")}
        with open(out, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        print(s["id"], f"{time.time() - t0:.0f}s", result["status_counts"], flush=True)


if __name__ == "__main__":
    main()
