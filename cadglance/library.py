"""A local library of parts you have read, to find a similar part you have made or quoted before.

Each saved part is one JSON file in a folder on your machine (default ./library). Nothing leaves it. Similarity uses
only what the model read: part type, envelope, hole groups, material and the turned profile, and every match lists
what differs, so you can reuse an old routing or price and adjust it.
"""
import json
import os
import re
import time
import uuid

from . import specs


def _dir(path=None):
    d = path or os.environ.get("CADGLANCE_LIBRARY") or "library"
    os.makedirs(d, exist_ok=True)
    return d


def signature(answers):
    """The features compared: {"type", "size": sorted dims, "holes": {key: count}, "material", "steps"}."""
    a = answers or {}
    env = a.get("extract_envelope") if isinstance(a.get("extract_envelope"), dict) else {}
    prof = a.get("extract_profile") if isinstance(a.get("extract_profile"), dict) else {}
    kind = env.get("type") or ("turned" if prof.get("segments") else None)
    if kind == "prismatic":
        size = sorted((specs.num(env.get(k)) or 0 for k in ("length", "width", "height")), reverse=True)
    elif kind == "turned":
        segs = [s for s in prof.get("segments") or [] if isinstance(s, dict)]
        L = specs.num(env.get("length")) or sum(specs.num(s.get("length")) or 0 for s in segs)
        D = specs.num(env.get("max_dia")) or max([specs.num(s.get("dia")) or 0 for s in segs] or [0])
        size = [L, D]
    else:
        size = []
    holes = {}
    for h in a.get("extract_holes") or []:
        if not isinstance(h, dict):
            continue
        th = specs.thread(h.get("thread"))
        key = f"{h.get('kind') or 'hole'} {th['text'] if th else 'Ø%g' % (specs.num(h.get('dia')) or 0)}"
        holes[key] = holes.get(key, 0) + int(specs.num(h.get("count")) or 1)
    title = a.get("read_title") if isinstance(a.get("read_title"), dict) else {}
    return {"type": kind, "size": size, "holes": holes, "material": specs.material_class(title.get("material")),
            "steps": len(prof.get("segments") or [])}


def _compare(s, t):
    """(score 0..1, list of differences) between two signatures."""
    if not s["size"] or not t["size"] or len(s["size"]) != len(t["size"]):
        return 0.0, ["different part type"]
    diffs = []
    ratios = []
    names = ("length", "width", "height") if s["type"] == "prismatic" else ("length", "diameter")
    for name, x, y in zip(names, s["size"], t["size"]):
        r = min(x, y) / max(x, y) if x and y else 0
        ratios.append(r)
        if r < 0.98:
            diffs.append(f"{name} {y:g} vs {x:g} mm")
    size = sum(ratios) / len(ratios)
    keys = set(s["holes"]) | set(t["holes"])
    if keys:
        holes = sum(min(s["holes"].get(k, 0), t["holes"].get(k, 0)) for k in keys) / sum(
            max(s["holes"].get(k, 0), t["holes"].get(k, 0)) for k in keys)
        for k in sorted(keys):
            a, b = s["holes"].get(k, 0), t["holes"].get(k, 0)
            if a != b:
                diffs.append(f"{k}: {b} vs {a}")
    else:
        holes = 1.0
    mat = 1.0 if s["material"] == t["material"] else 0.5
    if s["material"] != t["material"]:
        diffs.append(f"material {t['material'] or 'not read'} vs {s['material'] or 'not read'}")
    steps = 1.0
    if s["type"] == "turned" and (s["steps"] or t["steps"]):
        steps = min(s["steps"], t["steps"]) / max(s["steps"], t["steps"])
        if s["steps"] != t["steps"]:
            diffs.append(f"{t['steps']} vs {s['steps']} diameters")
    score = 0.45 * size + 0.3 * holes + 0.15 * mat + 0.1 * steps
    return round(score, 3), diffs


def save(name, answers, thumbnail=None, notes=None, estimate=None, path=None):
    """Store one read part. Returns its id."""
    pid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    rec = {"id": pid, "name": re.sub(r"[\r\n]", " ", str(name or "part"))[:200], "saved": time.strftime("%Y-%m-%d %H:%M"),
           "answers": answers, "signature": signature(answers), "thumbnail": thumbnail, "notes": notes,
           "estimate": estimate}
    with open(os.path.join(_dir(path), pid + ".json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    return pid


def parts(path=None):
    out = []
    for fn in sorted(os.listdir(_dir(path))):
        if fn.endswith(".json"):
            try:
                with open(os.path.join(_dir(path), fn), encoding="utf-8") as f:
                    out.append(json.load(f))
            except (OSError, ValueError):
                continue
    return out


def match(answers, top=5, minimum=0.5, path=None, exclude=None):
    """The saved parts most like these answers, best first, each with its score and what differs."""
    s = signature(answers)
    if not s["type"]:
        return []
    found = []
    for rec in parts(path):
        if rec.get("id") == exclude:
            continue
        t = rec.get("signature") or signature(rec.get("answers"))
        if t.get("type") != s["type"]:
            continue
        score, diffs = _compare(s, t)
        if score >= minimum:
            unit = None
            if isinstance(rec.get("estimate"), dict) and rec["estimate"].get("breaks"):
                unit = rec["estimate"]["breaks"]
            found.append({"id": rec["id"], "name": rec.get("name"), "saved": rec.get("saved"), "score": score,
                          "differences": diffs, "thumbnail": rec.get("thumbnail"), "notes": rec.get("notes"),
                          "breaks": unit})
    found.sort(key=lambda r: -r["score"])
    return found[:top]
