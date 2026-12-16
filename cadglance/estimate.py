"""A draft routing and should-cost from the model's answers.

This is the arithmetic an estimator does on the back of an RFQ, written out so every number can be followed:
stock from the envelope, one line per operation with its setup and cycle time, machine rates, outside processing, and
price breaks by quantity. Every line says which answers it came from and how its time was worked out.

It only costs what the model reads: the envelope, holes, threads, turned profile, fits and finish. Pockets, slots,
contours and 3D surfaces are not read yet, so their time is listed as not included instead of being guessed.
All rates and times come from the shop settings (shop.py), which are examples to be replaced with your own.
"""
import math

from . import specs


def _op(name, machine, setup, cycle, basis, src):
    return {"name": name, "machine": machine, "setup_min": round(setup, 2), "cycle_min": round(cycle, 2),
            "basis": basis, "from": src}


def _geometry(a):
    """("prismatic", {"length", "width", "height"}) or ("turned", {"length", "max_dia"}) or (None, why)."""
    env = a.get("extract_envelope")
    prof = a.get("extract_profile")
    if isinstance(env, dict) and env.get("type") == "prismatic":
        d = {k: specs.num(env.get(k)) for k in ("length", "width", "height")}
        if all(d.values()):
            return "prismatic", d, "extract_envelope"
    if isinstance(env, dict) and env.get("type") == "turned":
        d = {"length": specs.num(env.get("length")), "max_dia": specs.num(env.get("max_dia"))}
        if all(d.values()):
            return "turned", d, "extract_envelope"
    if isinstance(prof, dict):
        segs = [s for s in prof.get("segments") or [] if isinstance(s, dict)]
        dias = [specs.num(s.get("dia")) for s in segs]
        lens = [specs.num(s.get("length")) for s in segs]
        if segs and all(dias) and all(lens):
            return "turned", {"length": sum(lens), "max_dia": max(dias)}, "extract_profile.segments"
    return None, None, None


def _side_holes(holes, pockets):
    """Hole groups drilled from another side than the one most features are on: {axis: [hole index]}. Needs the 3D
    model, which knows each hole's direction."""
    count, by = {}, {}
    for i, h in enumerate(holes or []):
        d = h.get("_dir") if isinstance(h, dict) else None
        if not d:
            continue
        ax = "XYZ"[max(range(3), key=lambda k: abs(d[k]))]
        count[ax] = count.get(ax, 0) + int(specs.num(h.get("count")) or 1)
        by.setdefault(ax, []).append(i)
    for p in pockets or []:
        ax = p["axis"][-1].upper()
        count[ax] = count.get(ax, 0) + 1
    main = max(count, key=count.get, default=None)
    return {ax: i for ax, i in by.items() if ax != main}


def _hole_ops(holes, through, shop, tf, out_tight):
    """Drilling, tapping, counterboring, countersinking and reaming lines for the hole groups."""
    c, lim = shop["cycle"], shop["limits"]
    ops, n_holes = [], 0
    for i, h in enumerate(holes or []):
        if not isinstance(h, dict):
            continue
        src = f"extract_holes[{i}]"
        n = int(specs.num(h.get("count")) or 1)
        n_holes += n
        th = specs.thread(h.get("thread"))
        model_drill = specs.num(h.get("_tap_drill"))  # the tap drill as modelled in 3D
        dia = specs.num(h.get("dia")) or model_drill or (th and th["dia"] - th["pitch"])  # tap drill = major - pitch
        if not dia:
            continue
        thru = str(h.get("depth")).upper() == "THRU"
        depth = specs.num(h.get("depth")) if not thru else (specs.num(h.get("_through_length")) or through)
        if model_drill:  # a 3D depth is the drilled depth already
            drill_depth = depth
        else:
            drill_depth = (depth + 3 * th["pitch"]) if (th and depth and not thru) else depth
        how = "THRU" if thru else f"{depth:g} mm deep" if depth else "depth not read"
        if not drill_depth:
            drill_depth, how = 2 * dia, "depth not read: 2× diameter assumed"
        peck = c["peck_factor"] if drill_depth / dia > lim["deep_hole_ratio"] else 1.0
        per = drill_depth / c["drill_mm_per_min"] * tf * peck + c["hole_approach_min"]
        label = f"{n}× Ø{dia:g}" + (f" tap drill for {th['text']}" if th else "")
        ops.append(_op(f"Drill {label}, {how}", "mill", 0, n * per + c["tool_change_min"],
                       f"{n} × ({drill_depth:g} mm ÷ {c['drill_mm_per_min']:g} mm/min × {tf:g} material"
                       f"{' × ' + str(peck) + ' peck' if peck > 1 else ''} + {c['hole_approach_min']:g}) "
                       f"+ {c['tool_change_min']:g} tool change", [src]))
        if th:
            ops.append(_op(f"Tap {n}× {th['text']}", "mill", 0, n * c["tap_min_per_hole"] * tf + c["tool_change_min"],
                           f"{n} × {c['tap_min_per_hole']:g} min × {tf:g} + tool change", [src + ".thread"]))
        if specs.num(h.get("cbore_dia")):
            ops.append(_op(f"Counterbore {n}× Ø{specs.num(h.get('cbore_dia')):g}", "mill", 0,
                           n * c["cbore_min_per_hole"] * tf + c["tool_change_min"],
                           f"{n} × {c['cbore_min_per_hole']:g} min × {tf:g} + tool change", [src + ".cbore_dia"]))
        if specs.num(h.get("csk_dia")):
            ops.append(_op(f"Countersink {n}× Ø{specs.num(h.get('csk_dia')):g}", "mill", 0,
                           n * c["csink_min_per_hole"] * tf + c["tool_change_min"],
                           f"{n} × {c['csink_min_per_hole']:g} min × {tf:g} + tool change", [src + ".csk_dia"]))
        f = specs.fit(h.get("fit") or "")
        if f:
            out_tight.append(src)
            ops.append(_op(f"Ream {n}× Ø{dia:g} {h.get('fit')}", "mill", 0,
                           n * c["ream_min_per_hole"] * tf + c["tool_change_min"],
                           f"{n} × {c['ream_min_per_hole']:g} min × {tf:g} + tool change", [src + ".fit"]))
    return ops, n_holes


def estimate(answers, shop, material=None, quantities=None, treatments=None):
    """A draft routing and cost breakdown. `material` overrides the class read from the title block; `treatments`
    overrides the outside processes read from the finish. Returns {"missing": [...]} if the part size is unknown."""
    a = answers or {}
    kind, g, gsrc = _geometry(a)
    if not kind:
        return {"missing": ["Stock size (tick \"Stock size\", or \"Shaft profile\" for a turned part)."]}
    c, lim = shop["cycle"], shop["limits"]
    title = a.get("read_title") if isinstance(a.get("read_title"), dict) else {}
    assumptions, not_included = [], []

    mat_text = title.get("material")
    mclass = material or specs.material_class(mat_text)
    if not mclass:
        mclass = "steel"
        assumptions.append(f"Material {'not on the drawing' if not mat_text else repr(mat_text) + ' not recognised'}: "
                           "priced as steel. Set the material to correct it.")
    m = shop["materials"][mclass]
    tf = m["time_factor"]

    st = shop["stock"]
    ops, tight = [], []
    if kind == "prismatic":
        al = st["block_allowance_mm"]
        L, W, H = (g[k] + al for k in ("length", "width", "height"))
        vol_cm3 = L * W * H / 1000
        stock = {"shape": "block", "size": f"{L:g} × {W:g} × {H:g} mm",
                 "basis": f"envelope {g['length']:g} × {g['width']:g} × {g['height']:g} mm + {al:g} mm each way"}
        through = min(g.values())
        area = 2 * (g["length"] * g["width"] + g["length"] * g["height"] + g["width"] * g["height"]) / 100
        ops.append(_op("Saw stock", "saw", shop["setup_minutes"]["saw"], c["saw_cut_min"] * tf,
                       f"{c['saw_cut_min']:g} min × {tf:g} material", [gsrc]))
        ops.append(_op("Mill: square the block, 2 setups", "mill", 2 * shop["setup_minutes"]["mill"],
                       area / c["face_mill_cm2_per_min"] * tf + 2 * c["handling_min"],
                       f"{area:.0f} cm² of faces ÷ {c['face_mill_cm2_per_min']:g} cm²/min × {tf:g} + 2 × "
                       f"{c['handling_min']:g} min handling", [gsrc]))
        hole_ops, n_holes = _hole_ops(a.get("extract_holes"), through, shop, tf, tight)
        for ax, idx in sorted(_side_holes(a.get("extract_holes"), a.get("_pockets")).items()):
            ops.append(_op(f"Mill: set up on the side for holes along {ax}", "mill", shop["setup_minutes"]["mill"],
                           c["handling_min"], f"1 extra setup + {c['handling_min']:g} min handling",
                           [f"extract_holes[{i}]" for i in idx]))
        ops += hole_ops
        if a.get("extract_holes") and not a.get("_model"):
            assumptions.append(f"Through holes drilled through the thinnest direction ({through:g} mm).")
        pockets = a.get("_pockets")
        for i, pk in enumerate(pockets or []):
            ops.append(_op(f"Mill pocket {pk['depth']:g} mm deep, {pk['volume'] / 1000:.1f} cm³", "mill", 0,
                           pk["volume"] / 1000 / c["pocket_cm3_per_min"] * tf + c["tool_change_min"],
                           f"{pk['volume'] / 1000:.1f} cm³ ÷ {c['pocket_cm3_per_min']:g} cm³/min × {tf:g} + tool "
                           "change", [f"model.pockets[{i}]"]))
        if pockets is None:
            not_included.append("Pockets, slots, steps and contours: the drawing reader does not read them yet. "
                                "Add a 3D model, or add their milling time by hand.")
        else:
            not_included.append("Contours, slots open on a side and 3D surfaces: only flat-floored pockets are "
                                "costed from the 3D model.")
            if a.get("_marking"):
                not_included.append(f"Engraving or laser marking {a['_marking']['depth']:g} mm deep, found on the 3D "
                                    "model: add its time or price by hand.")
    else:
        D = next((b for b in st["bar_sizes_mm"] if b >= g["max_dia"] + st["bar_allowance_mm"]), None)
        if D is None:
            D = math.ceil(g["max_dia"] + st["bar_allowance_mm"])
        Lb = g["length"] + st["face_and_part_off_mm"]
        vol_cm3 = math.pi / 4 * D * D * Lb / 1000
        stock = {"shape": "bar", "size": f"Ø{D:g} × {Lb:g} mm",
                 "basis": f"next bar size at or over Ø{g['max_dia']:g} + {st['bar_allowance_mm']:g} mm; length "
                          f"{g['length']:g} + {st['face_and_part_off_mm']:g} mm for facing and parting off"}
        prof = a.get("extract_profile") if isinstance(a.get("extract_profile"), dict) else {}
        segs = [s for s in prof.get("segments") or [] if isinstance(s, dict) and specs.num(s.get("dia"))
                and specs.num(s.get("length"))]
        if a.get("_volume_mm3"):
            part_cm3 = a["_volume_mm3"] / 1000
            src = ["extract_profile.segments"]
        elif segs:
            part_cm3 = sum(math.pi / 4 * specs.num(s["dia"]) ** 2 * specs.num(s["length"]) for s in segs) / 1000
            src = ["extract_profile.segments"]
        else:
            part_cm3 = math.pi / 4 * g["max_dia"] ** 2 * g["length"] / 1000
            src = [gsrc]
            assumptions.append("No shaft profile: turned as one diameter. Tick \"Shaft profile\" for the steps.")
        removed = max(0.0, math.pi / 4 * D * D * g["length"] / 1000 - part_cm3)
        cyc = (2 * c["face_min_per_end"] + removed / c["turn_rough_cm3_per_min"] + g["length"] /
               c["turn_finish_mm_per_min"]) * tf + c["part_off_min"] * tf + 2 * c["handling_min"]
        ops.append(_op("Turn: face, rough, finish and part off, 2 ends", "lathe", shop["setup_minutes"]["lathe"], cyc,
                       f"2 faces × {c['face_min_per_end']:g} + {removed:.1f} cm³ removed ÷ "
                       f"{c['turn_rough_cm3_per_min']:g} cm³/min + {g['length']:g} mm finish pass ÷ "
                       f"{c['turn_finish_mm_per_min']:g} mm/min + part off {c['part_off_min']:g}, all × {tf:g} "
                       f"material; + 2 × {c['handling_min']:g} min handling", src))
        th = prof.get("thread") if isinstance(prof.get("thread"), dict) else None
        if th and specs.thread(th.get("size")):
            tl = specs.num(th.get("length")) or 0
            ops.append(_op(f"Thread {specs.thread(th['size'])['text']} × {tl:g} mm", "lathe", 0,
                           (c["thread_min_base"] + tl * c["thread_min_per_mm"]) * tf,
                           f"({c['thread_min_base']:g} + {tl:g} mm × {c['thread_min_per_mm']:g}) × {tf:g}",
                           ["extract_profile.thread"]))
        if isinstance(prof.get("groove"), dict) and prof["groove"].get("width"):
            ops.append(_op(f"Groove {prof['groove'].get('width')} mm wide", "lathe", 0, c["groove_min"] * tf,
                           f"{c['groove_min']:g} min × {tf:g}", ["extract_profile.groove"]))
        ch = prof.get("cross_hole") if isinstance(prof.get("cross_hole"), dict) else None
        if ch and specs.num(ch.get("dia")):
            dd = specs.num(ch["dia"])
            per = g["max_dia"] / c["drill_mm_per_min"] * tf + c["hole_approach_min"]
            ops.append(_op(f"Cross hole Ø{dd:g} on a mill, 2nd setup", "mill", shop["setup_minutes"]["mill"],
                           per + c["handling_min"] + c["tool_change_min"],
                           f"{g['max_dia']:g} mm ÷ {c['drill_mm_per_min']:g} mm/min × {tf:g} + approach + handling",
                           ["extract_profile.cross_hole"]))
        hole_ops, n_holes = _hole_ops(a.get("extract_holes"), g["length"], shop, tf, tight)
        if hole_ops:
            ops.append(_op("Mill: holes, 2nd setup", "mill", shop["setup_minutes"]["mill"], c["handling_min"],
                           f"{c['handling_min']:g} min handling", ["extract_holes"]))
            ops += hole_ops
            assumptions.append(f"Through holes drilled along the part ({g['length']:g} mm).")
        ground = [(i, s) for i, s in enumerate(segs)
                  if (specs.fit(s.get("tol") or "") or (0, 99))[1] <= lim["grind_fit_grade"]
                  or ((specs.tolerance(f"{s['dia']} {s.get('tol')}") or {}).get("band", 9) <= lim["tight_band_mm"]
                      if s.get("tol") else False)]
        if ground:
            gl = sum(specs.num(s["length"]) for _, s in ground)
            ops.append(_op(f"Grind {len(ground)} diameter{'s' if len(ground) > 1 else ''}", "grinder",
                           shop["setup_minutes"]["grinder"],
                           (len(ground) * c["grind_min_per_diameter"] + gl / c["grind_mm_per_min"]) * tf
                           + c["handling_min"],
                           f"{len(ground)} × {c['grind_min_per_diameter']:g} min + {gl:g} mm ÷ "
                           f"{c['grind_mm_per_min']:g} mm/min, × {tf:g}; + handling",
                           [f"extract_profile.segments[{i}].tol" for i, _ in ground]))
            tight += [f"segments[{i}]" for i, _ in ground]
        not_included.append("Flats, keyways, knurls, chamfers and radii: not read yet. Add their time by hand.")

    # tight dimensions add inspection time; fits on milled parts need a finishing tool
    for d in a.get("read_dims") or []:
        tol = specs.tolerance(d)
        f = specs.fit(d)
        if (tol and tol["band"] <= lim["close_band_mm"]) or (f and f[1] <= lim["ream_fit_grade"]):
            tight.append(str(d))
    mass = vol_cm3 * m["density"] / 1000
    stock.update({"mass_kg": round(mass, 3), "material": mat_text, "class": mclass,
                  "cost": round(mass * m["price_per_kg"] * (1 + shop["scrap_rate"]), 2),
                  "cost_basis": f"{vol_cm3:.0f} cm³ × {m['density']:g} g/cm³ = {mass:.3f} kg × "
                                f"{m['price_per_kg']:g}/kg × {1 + shop['scrap_rate']:g} scrap"})

    ops.append(_op("Deburr", "bench", 0, c["deburr_min"] + n_holes * c["deburr_min_per_hole"],
                   f"{c['deburr_min']:g} min + {n_holes} holes × {c['deburr_min_per_hole']:g}", []))
    ops.append(_op("Inspect", "inspection", shop["setup_minutes"]["first_article"],
                   c["inspect_min"] + len(tight) * c["inspect_min_per_tight_feature"],
                   f"{c['inspect_min']:g} min + {len(tight)} toleranced features × "
                   f"{c['inspect_min_per_tight_feature']:g}; setup is the first-article check", ["read_dims"]))
    for i, op in enumerate(ops):
        op["op"] = (i + 1) * 10

    tr = treatments if treatments is not None else specs.treatments(title.get("finish"))
    outside = []
    for t in tr:
        p = shop["outside_processing"].get(t)
        if p:
            outside.append({"name": t, "per_part": p["per_part"], "lot_minimum": p["lot_minimum"],
                            "from": "read_title.finish" if treatments is None else "set by you"})

    rates = shop["machine_rate_per_hour"]
    for o in ops:
        o["setup_cost"] = round(o["setup_min"] / 60 * rates[o["machine"]], 4)
        o["cycle_cost"] = round(o["cycle_min"] / 60 * rates[o["machine"]], 4)
    setup_cost = sum(o["setup_min"] / 60 * rates[o["machine"]] for o in ops)
    cycle_cost = sum(o["cycle_min"] / 60 * rates[o["machine"]] for o in ops)
    cycle_min = sum(o["cycle_min"] for o in ops)
    breaks = []
    for q in quantities or shop["quantities"]:
        q = max(1, int(q))
        out_cost = sum(max(o["per_part"], o["lot_minimum"] / q) for o in outside)
        unit = (stock["cost"] + cycle_cost + setup_cost / q + out_cost) * (1 + shop["margin"])
        breaks.append({"qty": q, "material": round(stock["cost"], 2), "machining": round(cycle_cost, 2),
                       "setup": round(setup_cost / q, 2), "outside": round(out_cost, 2), "unit": round(unit, 2),
                       "total": round(unit * q, 2), "hours": round((sum(o["setup_min"] for o in ops) +
                                                                     q * cycle_min) / 60, 1)})
    not_included += ["CAM programming, fixtures and special tools bought for this job.",
                     "Certificates, inspection reports, packaging and freight."]
    return {"part_type": kind, "currency": shop["currency"], "time_factor": tf, "stock": stock, "routing": ops,
            "outside": outside, "breaks": breaks, "cycle_min": round(cycle_min, 1),
            "setup_min": round(sum(o["setup_min"] for o in ops), 1), "assumptions": assumptions,
            "not_included": not_included, "margin": shop["margin"]}
