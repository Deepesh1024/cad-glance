"""Put the drawing and the 3D model together.

The model is exact about geometry: sizes, hole diameters, depths, counts, positions, the turned profile. The drawing
is the only source for what geometry cannot say: threads, fits, tolerances, material, finish. So holes and the
profile are matched one to one, geometry is taken from the model and specification from the drawing, and every
disagreement is listed for a person to settle. Each merged feature keeps the model faces it came from, so a quote
line can light up what it machines.
"""
from .. import specs

TOL = 0.05


def _n(v):
    return specs.num(v)


def model_answers(feat):
    """The model's features written in the reading's own JSON shape (with "_faces" on every item)."""
    out = {}
    if feat["part_type"] == "turned":
        p = feat["profile"]
        out["extract_envelope"] = {"type": "turned", "length": p["length"], "max_dia": p["max_dia"],
                                   "_faces": [f for s in p["segments"] for f in s["faces"]]}
        g = p["grooves"][0] if p["grooves"] else None
        c = p["cross_holes"][0] if p["cross_holes"] else None
        out["extract_profile"] = {
            "segments": [{"dia": s["dia"], "length": s["length"], "tol": None, "_faces": s["faces"], "x": s["x"]}
                         for s in p["segments"]],
            "thread": None,
            "groove": g and {"width": g["width"], "dia": g["dia"], "x": g["x"], "_faces": g["faces"]},
            "cross_hole": c and {"dia": c["dia"], "x": c["x"], "_faces": c["faces"]}}
    else:
        L, W, H = sorted(feat["bbox"]["size"], reverse=True)
        out["extract_envelope"] = {"type": "prismatic", "length": L, "width": W, "height": H,
                                   "_faces": feat.get("outer_faces", [])}
    holes = []
    for g in feat["holes"]:
        h = {"kind": g["kind"], "count": g["count"], "dia": g["dia"], "thread": None,
             "depth": "THRU" if g["through"] else g["depth"],
             "cbore_dia": g["cbore"]["dia"] if g["cbore"] else None,
             "cbore_depth": g["cbore"]["depth"] if g["cbore"] else None,
             "csk_dia": g["csink"]["dia"] if g["csink"] else None, "fit": None, "pcd": g["pcd"],
             "_faces": g["faces"], "_through_length": g["length"] if g["through"] else None,
             "_centres": g["centres"], "_tap_drill_for": g["tap_drill_for"], "_on_axis": g["on_axis"],
             "_dir": g["dir"]}
        holes.append(h)
    out["extract_holes"] = holes
    return out


def _tap_drill(thread):
    th = specs.thread(thread)
    return round(th["dia"] - th["pitch"], 2) if th else None


def _hole_score(d, m):
    """How well a drawing hole group matches a model hole group (higher is better; None if they cannot match)."""
    th = specs.thread(d.get("thread"))
    dd = _n(d.get("dia"))
    md = m["dia"]
    if th:
        # tapped: the model shows the tap drill, anywhere between minor diameter and major - fine pitch
        if not (th["dia"] - 2.2 * th["pitch"] - 0.1 <= md <= th["dia"] - 0.4 * th["pitch"] + 0.1):
            return None
        score = 2.0
    elif dd:
        if abs(dd - md) > 0.2:
            return None
        score = 3.0 - abs(dd - md)
    else:
        return None
    if int(_n(d.get("count")) or 1) == m["count"]:
        score += 2
    if (d.get("kind") or "plain") == m["kind"] or (d.get("kind") == "tapped" and m["kind"] == "plain"):
        score += 1
    return score


def combine(drawing, model):
    """(merged answers, agreement list). Either side may be None."""
    d = drawing or {}
    if not model:
        return dict(d), []
    m = model
    merged = {k: d.get(k) for k in ("read_title", "read_dims", "read_callouts")}
    agree = []

    # envelope: the model is exact
    me, de = m["extract_envelope"], d.get("extract_envelope") if isinstance(d.get("extract_envelope"), dict) else None
    merged["extract_envelope"] = me
    if de:
        if de.get("type") and de["type"] != me["type"]:
            agree.append({"topic": "Stock", "status": "differs", "drawing": de.get("type"), "model": me["type"],
                          "note": "The drawing reading and the 3D model disagree on turned vs milled.", "faces": []})
        keys = ("length", "max_dia") if me["type"] == "turned" else ("length", "width", "height")
        dv = sorted([_n(de.get(k)) or 0 for k in keys], reverse=True) if me["type"] == "prismatic" else \
            [_n(de.get(k)) or 0 for k in keys]
        for k, x in zip(keys, dv):
            if x and abs(x - me[k]) > TOL:
                agree.append({"topic": f"Stock {k.replace('_', ' ')}", "status": "differs", "drawing": x,
                              "model": me[k], "note": f"{x:g} read off the drawing, {me[k]:g} measured on the model; "
                                                      "the model is used. If the model is right, the reading took "
                                                      "another dimension.",
                              "faces": me.get("_faces", [])})
            elif x:
                agree.append({"topic": f"Stock {k.replace('_', ' ')}", "status": "agrees", "drawing": x,
                              "model": me[k], "note": "", "faces": me.get("_faces", [])})

    # holes: best one-to-one match
    dh = [h for h in d.get("extract_holes") or [] if isinstance(h, dict)]
    mh = list(m["extract_holes"])
    cross = ((m.get("extract_profile") or {}).get("cross_hole") or {}).get("dia")
    if cross:  # the shaft's cross hole is costed with the profile, not as a hole group
        dh = [h for h in dh if not (int(_n(h.get("count")) or 1) == 1 and _n(h.get("dia")) and
                                    abs(_n(h.get("dia")) - cross) < 0.05)]
    pairs, used_d, used_m = [], set(), set()
    cands = sorted(((s, i, j) for i, h in enumerate(dh) for j, g in enumerate(mh)
                    for s in [_hole_score(h, g)] if s is not None), reverse=True)
    for s, i, j in cands:
        if i in used_d or j in used_m:
            continue
        used_d.add(i)
        used_m.add(j)
        pairs.append((i, j))
    # a thread read where the model has a plain hole of the thread's size: the callout was probably "Ø10", not "M10"
    misread = {}
    for i, h in enumerate(dh):
        th = specs.thread(h.get("thread"))
        if i in used_d or not th:
            continue
        for j, g in enumerate(mh):
            if j not in used_m and abs(g["dia"] - th["dia"]) < 0.05 and g["count"] == int(_n(h.get("count")) or 1):
                used_d.add(i)
                used_m.add(j)
                misread[j] = i
                break
    # one leftover group each side with the same count: the same holes, misread or remodelled
    for i, h in enumerate(dh):
        if i in used_d:
            continue
        n = int(_n(h.get("count")) or 1)
        left = [j for j, g in enumerate(mh) if j not in used_m and g["count"] == n]
        if len(left) == 1 and sum(1 for k, x in enumerate(dh) if k not in used_d and int(_n(x.get("count")) or 1) == n) == 1:
            pairs.append((i, left[0]))
            used_d.add(i)
            used_m.add(left[0])
    holes = []
    for j, i in misread.items():
        h, g = dh[i], mh[j]
        holes.append(dict(g, _drawing=i))
        agree.append({"topic": f"{g['count']}× {h.get('thread')} / Ø{g['dia']:g}", "status": "differs",
                      "note": f"Read as {h.get('thread')} on the drawing, but the 3D model has a plain Ø{g['dia']:g} "
                              f"hole (an {h.get('thread')} would need a Ø{_tap_drill(h.get('thread')):g} tap drill). "
                              f"The callout is probably Ø{g['dia']:g}: quoted as a plain hole.",
                      "faces": g["_faces"], "drawing_index": i, "model_index": j})
    for i, j in sorted(pairs, key=lambda p: p[1]):
        h, g = dh[i], mh[j]
        g_blind = None if g["depth"] == "THRU" else g["depth"]
        th = specs.thread(h.get("thread"))
        x = dict(g)
        x.update({"thread": h.get("thread"), "fit": h.get("fit"), "_drawing": i})
        if th:
            x["kind"] = "tapped"
            x["dia"] = None
            x["_tap_drill"] = g["dia"]
        label = h.get("thread") or f"Ø{_n(h.get('dia')):g}"
        notes = []
        if int(_n(h.get("count")) or 1) != g["count"]:
            notes.append(f"count {h.get('count')} on the drawing, {g['count']} in the model")
        if not th and _n(h.get("dia")) and abs(_n(h.get("dia")) - g["dia"]) > 0.2:
            notes.append(f"Ø{_n(h.get('dia')):g} read on the drawing, Ø{g['dia']:g} in the model: quoted at the "
                         f"model's size{' with the drawing ' + h['fit'] + ' fit' if h.get('fit') else ''}")
        if th:
            want = _tap_drill(h.get("thread"))
            coarse = specs.COARSE_PITCH.get(round(th["dia"])) if hasattr(specs, "COARSE_PITCH") else None
            if abs(want - g["dia"]) > 0.15:
                guess = g.get("_tap_drill_for")
                notes.append(f"the model's Ø{g['dia']:g} tap drill fits {guess or 'a different pitch'}"
                             f"{' (pitch ' + str(coarse) + ')' if guess and coarse else ''}, not {th['text']} "
                             f"(tap drill Ø{want:g})")
            dd = _n(h.get("depth"))
            if dd and g_blind and g_blind < dd:
                notes.append(f"thread depth {dd:g} on the drawing, drilled only {g_blind:g} in the model")
            elif str(h.get("depth")).upper() == "THRU" and g_blind:
                notes.append(f"read as THRU off the drawing, {g_blind:g} mm blind in the model")
        else:
            if str(h.get("depth")).upper() == "THRU" and g_blind is not None:
                notes.append(f"read as THRU off the drawing, {g_blind:g} mm blind in the model")
            elif _n(h.get("depth")) and g_blind is None:
                notes.append(f"{_n(h.get('depth')):g} mm deep on the drawing, through in the model")
            elif _n(h.get("depth")) and g_blind and abs(_n(h.get("depth")) - g_blind) > 0.3:
                notes.append(f"depth {_n(h.get('depth')):g} on the drawing, {g_blind:g} in the model")
        for key, mk, name in (("cbore_dia", "cbore_dia", "counterbore"), ("csk_dia", "csk_dia", "countersink"),
                              ("pcd", "pcd", "bolt circle")):
            a, b = _n(h.get(key)), g.get(mk)
            if a and b and abs(a - b) > TOL:
                notes.append(f"{name} Ø{a:g} on the drawing, Ø{b:g} in the model")
            elif a and not b:
                notes.append(f"{name} Ø{a:g} on the drawing, none in the model")
            elif b and not a:
                notes.append(f"{name} Ø{b:g} in the model, not read on the drawing")
        holes.append(x)
        agree.append({"topic": f"{g['count']}× {label}", "status": "differs" if notes else "agrees",
                      "note": "; ".join(notes), "faces": g["_faces"], "drawing_index": i, "model_index": j})
    for j, g in enumerate(mh):
        if j not in used_m:
            holes.append(dict(g))
            hint = f" (a tap drill for {g['_tap_drill_for']}: check for a thread)" if g.get("_tap_drill_for") else ""
            agree.append({"topic": f"{g['count']}× Ø{g['dia']:g}", "status": "model only",
                          "note": f"In the 3D model but not read on the drawing{hint}.", "faces": g["_faces"],
                          "model_index": j})
    for i, h in enumerate(dh):
        if i not in used_d:  # the model is the geometry: a hole it does not have is flagged, not quoted
            label = h.get("thread") or (f"Ø{_n(h.get('dia')):g}" if _n(h.get("dia")) else "hole")
            agree.append({"topic": f"{h.get('count')}× {label}", "status": "drawing only",
                          "note": "Read on the drawing but no such hole in the 3D model, so it is not quoted. "
                                  "Check the callout, or whether the model is the right revision.", "faces": [],
                          "drawing_index": i})
    merged["extract_holes"] = holes

    # turned profile: diameters from the model, tolerances and the thread from the drawing
    mp = m.get("extract_profile")
    dp = d.get("extract_profile") if isinstance(d.get("extract_profile"), dict) else None
    if mp:
        prof = {"segments": [dict(s) for s in mp["segments"]], "thread": None, "groove": mp["groove"],
                "cross_hole": mp["cross_hole"]}
        dsegs = [s for s in (dp or {}).get("segments") or [] if isinstance(s, dict)]
        # drawings may be drawn either way round, and a reading can skip or add a diameter: align the two lists
        fwd = _align(dsegs, prof["segments"])
        rev = _align(list(reversed(dsegs)), prof["segments"])
        flipped = _align_score(rev) > _align_score(fwd)
        pairs_p = rev if flipped else fwd
        order = list(reversed(dsegs)) if flipped else dsegs
        matched = {j: i for i, j in pairs_p}
        for i, ds in enumerate(order):
            if i not in {a for a, _ in pairs_p}:
                agree.append({"topic": f"Ø{_n(ds.get('dia'))} × {_n(ds.get('length'))}", "status": "drawing only",
                              "note": "Read on the drawing but no such diameter in the 3D model.", "faces": []})
        for k, s in enumerate(prof["segments"]):
            ds = order[matched[k]] if k in matched else None
            if ds is None:
                if dsegs:
                    agree.append({"topic": f"Ø{s['dia']:g} × {s['length']:g}", "status": "model only",
                                  "note": "Diameter in the model but not read on the drawing.", "faces": s["_faces"]})
                continue
            s["tol"] = ds.get("tol")
            dd, dl = _n(ds.get("dia")), _n(ds.get("length"))
            notes = []
            if dd and abs(dd - s["dia"]) > TOL:
                notes.append(f"Ø{dd:g} on the drawing, Ø{s['dia']:g} in the model")
            if dl and abs(dl - s["length"]) > TOL:
                notes.append(f"length {dl:g} on the drawing, {s['length']:g} in the model")
            agree.append({"topic": f"Ø{s['dia']:g}" + (f" {s['tol']}" if s.get("tol") else ""),
                          "status": "differs" if notes else "agrees", "note": "; ".join(notes), "faces": s["_faces"]})
        th = (dp or {}).get("thread") if isinstance((dp or {}).get("thread"), dict) else None
        if th and specs.thread(th.get("size")):
            end = th.get("end")
            if flipped and end in ("left", "right"):
                end = "right" if end == "left" else "left"
            seg = prof["segments"][0] if end == "left" else prof["segments"][-1]
            want = specs.thread(th["size"])["dia"]
            ok = abs(want - seg["dia"]) <= 0.5
            prof["thread"] = dict(th, end=end, _faces=seg["_faces"])
            agree.append({"topic": f"Thread {th['size']}", "status": "agrees" if ok else "differs",
                          "note": "" if ok else f"thread Ø{want:g} on the drawing, Ø{seg['dia']:g} at that end of the model",
                          "faces": seg["_faces"]})
        for key, name in (("groove", "Groove"), ("cross_hole", "Cross hole")):
            a, b = (dp or {}).get(key), mp.get(key)
            if isinstance(a, dict) and b:
                diff = abs((_n(a.get("dia")) or 0) - b["dia"]) > TOL
                agree.append({"topic": f"{name} Ø{b['dia']:g}", "status": "differs" if diff else "agrees",
                              "note": f"Ø{_n(a.get('dia'))} on the drawing" if diff else "", "faces": b["_faces"]})
            elif b:
                agree.append({"topic": f"{name} Ø{b['dia']:g}", "status": "model only",
                              "note": "In the 3D model but not read on the drawing.", "faces": b["_faces"]})
            elif isinstance(a, dict):
                agree.append({"topic": name, "status": "drawing only",
                              "note": "Read on the drawing but not in the 3D model.", "faces": []})
        merged["extract_profile"] = prof
    elif dp:
        merged["extract_profile"] = dp
    for a in agree:
        a.setdefault("note", "")
    return merged, agree


def _align(d, m):
    """Best order-keeping pairing of drawing segments to model segments by diameter (then length): [(i, j), ...]."""
    def sim(a, b):
        dd = _n(a.get("dia"))
        if dd is None or abs(dd - b["dia"]) > 0.05:
            return 0
        dl = _n(a.get("length"))
        return 2 if dl is not None and abs(dl - b["length"]) <= 0.05 else 1
    n, k = len(d), len(m)
    best = [[0] * (k + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(k - 1, -1, -1):
            s = sim(d[i], m[j])
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + s if s else 0)
    out, i, j = [], 0, 0
    while i < n and j < k:
        s = sim(d[i], m[j])
        if s and best[i][j] == best[i + 1][j + 1] + s:
            out.append((i, j))
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return out


def _align_score(pairs):
    return len(pairs)


def attach_faces(est, merged, feat):
    """Give every routing line the model faces it machines, so the viewer can light them up."""
    if not feat or "routing" not in est:
        return est
    holes = merged.get("extract_holes") or []
    prof = merged.get("extract_profile") or {}
    segs = prof.get("segments") or []
    env_faces = (merged.get("extract_envelope") or {}).get("_faces") or []
    all_hole_faces = [f for h in holes for f in h.get("_faces") or []]
    for op in est["routing"]:
        faces = []
        for src in op.get("from") or []:
            if src.startswith("extract_holes["):
                i = int(src.split("[")[1].split("]")[0])
                if i < len(holes):
                    faces += holes[i].get("_faces") or []
            elif src == "extract_holes":
                faces += all_hole_faces
            elif src.startswith("extract_profile.segments["):
                i = int(src.split("[")[1].split("]")[0])
                if i < len(segs):
                    faces += segs[i].get("_faces") or []
            elif src in ("extract_profile.thread", "extract_profile.groove", "extract_profile.cross_hole"):
                x = prof.get(src.split(".")[1])
                if isinstance(x, dict):
                    faces += x.get("_faces") or []
            elif src.startswith("model.pockets["):
                i = int(src.split("[")[1].split("]")[0])
                faces += feat.get("pockets", [])[i]["faces"]
            elif src in ("extract_envelope", "extract_profile.segments"):
                faces += env_faces
        op["faces"] = sorted(set(faces))
    return est


def face_costs(est, areas, qty_index=0):
    """Cost per model face: each line's machining and setup (at the chosen quantity) spread over its faces by area."""
    if "routing" not in est or not est.get("breaks"):
        return {}
    q = est["breaks"][min(qty_index, len(est["breaks"]) - 1)]["qty"]
    out = {}
    for op in est["routing"]:
        fs = op.get("faces") or []
        if not fs:
            continue
        cost = op.get("cycle_cost", 0) + op.get("setup_cost", 0) / q
        total = sum(areas[f] for f in fs) or 1
        for f in fs:
            out[f] = out.get(f, 0) + cost * areas[f] / total
    return {k: round(v, 4) for k, v in out.items()}
