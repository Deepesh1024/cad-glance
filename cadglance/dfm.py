"""Manufacturability checks on the model's answers: what will cost extra, what may go wrong, what to ask the customer.

Every finding names the answer it came from, so an estimator can look at that spot on the drawing. The thresholds are
rules of thumb kept in the shop settings (shop.py, "limits"); change them to match your machines.

Levels:
  ask    information a quote needs that is not on the drawing
  risk   likely needs an extra process (grinding, reaming, special tools) or can fail
  check  worth a look before quoting
"""
from . import specs


def _f(level, topic, finding, why, source):
    return {"level": level, "topic": topic, "finding": finding, "why": why, "source": source}


def _title_checks(t, lim, out):
    if not isinstance(t, dict):
        return
    mat = t.get("material")
    if not mat:
        out.append(_f("ask", "material", "No material on the drawing.",
                      "Material sets the stock price and every cutting time.", "read_title.material: null"))
    elif not specs.material_class(mat):
        out.append(_f("check", "material", f"Material \"{mat}\" is not in the material list.",
                      "Pick its class in the estimate so density, price and cutting speed are right.",
                      f"read_title.material: {mat}"))
    elif specs.material_class(mat) in ("titanium", "nickel alloy", "tool steel"):
        out.append(_f("check", "material", f"{mat} is slow to machine ({specs.material_class(mat)}).",
                      "Expect lower cutting speeds and more tool wear.", f"read_title.material: {mat}"))
    if "revision" in t and not t.get("revision"):
        out.append(_f("ask", "revision", "No revision on the drawing.",
                      "Confirm which revision you are quoting, so the part made matches the part ordered.",
                      "read_title.revision: null"))
    gt = t.get("general_tolerance")
    if "general_tolerance" in t and not gt:
        out.append(_f("ask", "general tolerance", "No general tolerance on the drawing.",
                      "Every dimension without its own tolerance needs one before it can be inspected.",
                      "read_title.general_tolerance: null"))
    elif specs.general_tolerance(gt) == "f":
        out.append(_f("check", "general tolerance", f"Fine general tolerance ({gt}).",
                      "Every untoleranced dimension is held to the fine class: more careful machining and "
                      "inspection.", f"read_title.general_tolerance: {gt}"))
    ra = specs.roughness(t.get("roughness"))
    if ra is not None:
        if ra <= lim["fine_ra_um"]:
            out.append(_f("risk", "surface finish", f"Ra {ra:g} µm general roughness.",
                          "Usually needs grinding or polishing.", f"read_title.roughness: {t.get('roughness')}"))
        elif ra <= lim["finish_pass_ra_um"]:
            out.append(_f("check", "surface finish", f"Ra {ra:g} µm general roughness.",
                          "Needs a finishing pass on every surface.", f"read_title.roughness: {t.get('roughness')}"))
    fin = t.get("finish")
    if "finish" in t and not fin:
        out.append(_f("check", "finish", "No finish on the drawing.",
                      "Confirm the part is supplied as machined.", "read_title.finish: null"))
    for tr in specs.treatments(fin):
        out.append(_f("check", "outside process", f"{tr.capitalize()} ({fin}).",
                      "Usually sent out: adds lead time and a minimum lot charge.", f"read_title.finish: {fin}"))


def _dim_checks(dims, lim, coated, hardened, out):
    if not isinstance(dims, list):
        return
    tight, close, fits, other_fits = [], [], [], []
    for d in dims:
        tol = specs.tolerance(d)
        if not tol:
            continue
        f = specs.fit(d)
        if f and f[1] <= lim["grind_fit_grade"]:
            fits.append(str(d))
        elif f and f[1] <= lim["ream_fit_grade"]:
            other_fits.append(str(d))
        elif tol["band"] <= lim["tight_band_mm"]:
            tight.append(str(d))
        elif tol["band"] <= lim["close_band_mm"]:
            close.append(str(d))
    if fits:
        out.append(_f("risk", "fits", f"{len(fits)} fit{'s' if len(fits) > 1 else ''} at IT{lim['grind_fit_grade']} or "
                      f"finer: {', '.join(fits[:6])}.",
                      "Shafts are usually ground; holes reamed, bored or honed. Needs gauges or a CMM.",
                      "read_dims"))
    if other_fits:
        out.append(_f("check", "fits", f"{len(other_fits)} fit{'s' if len(other_fits) > 1 else ''}: "
                      f"{', '.join(other_fits[:6])}.",
                      "Holes are usually reamed and shafts finish-turned with care; both need gauges.", "read_dims"))
    if tight:
        out.append(_f("risk", "tolerances", f"{len(tight)} dimension{'s' if len(tight) > 1 else ''} with a band of "
                      f"{lim['tight_band_mm']} mm or less: {', '.join(tight[:6])}.",
                      "Usually needs grinding or a very stable finishing setup, and CMM inspection.", "read_dims"))
    if close:
        out.append(_f("check", "tolerances", f"{len(close)} dimension{'s' if len(close) > 1 else ''} with a band of "
                      f"{lim['close_band_mm']} mm or less: {', '.join(close[:6])}.",
                      "Needs a finishing pass and careful measuring.", "read_dims"))
    if coated and (fits or tight):
        out.append(_f("risk", "coating", f"Toleranced features and a coating ({', '.join(coated)}).",
                      "The coating adds thickness: machine to a pre-coat size or mask those features. Ask the "
                      "customer whether the tolerance applies before or after coating.", "read_dims + read_title.finish"))
    if hardened and (fits or tight):
        out.append(_f("risk", "heat treatment", "Tight tolerances on a heat-treated part.",
                      "Heat treatment distorts: leave stock and grind after hardening.", "read_dims + read_title.finish"))


def _hole_checks(holes, env, lim, out):
    if not isinstance(holes, list):
        return
    thin = None
    if isinstance(env, dict) and env.get("type") == "prismatic":
        sizes = [specs.num(env.get(k)) for k in ("length", "width", "height")]
        sizes = [s for s in sizes if s]
        thin = min(sizes) if sizes else None
    for i, h in enumerate(holes):
        if not isinstance(h, dict):
            continue
        src = f"extract_holes[{i}]"
        kind, n = h.get("kind"), h.get("count") or 1
        th = specs.thread(h.get("thread"))
        dia = specs.num(h.get("dia"))
        label = f"{n}× " + (th["text"] if th else f"Ø{dia:g}" if dia else "hole")
        depth_raw = h.get("depth")
        depth = specs.num(depth_raw) if str(depth_raw).upper() != "THRU" else None
        if th:
            if th["dia"] <= lim["small_tap_mm"]:
                out.append(_f("risk", "threads", f"{label}: small tap.",
                              "Small taps break easily, especially in steel and stainless. Consider thread forming.",
                              f"{src}.thread: {h.get('thread')}"))
            if th["fine"]:
                out.append(_f("check", "threads", f"{label}: fine pitch.", "Needs a fine-pitch tap or thread mill.",
                              f"{src}.thread: {h.get('thread')}"))
            if depth and depth > lim["blind_tap_depth_ratio"] * th["dia"]:
                out.append(_f("check", "threads", f"{label}: thread {depth:g} mm deep in a blind hole.",
                              f"Over {lim['blind_tap_depth_ratio']:g}× the diameter: chips pack in the hole; "
                              "spiral-flute taps or thread milling.", f"{src}.depth: {depth_raw}"))
            continue
        if dia:
            if dia < lim["small_hole_mm"]:
                out.append(_f("check", "holes", f"{label}: under {lim['small_hole_mm']:g} mm.",
                              "Small drills break easily and need a higher spindle speed.", f"{src}.dia: {dia:g}"))
            d = depth or (thin if str(depth_raw).upper() == "THRU" else None)
            if d:
                r = d / dia
                at_least = "" if depth else " at least"
                if r > lim["gun_drill_ratio"]:
                    out.append(_f("risk", "holes", f"{label}:{at_least} {r:.0f}× deeper than wide.",
                                  "Needs a gun drill or a special long drill.", f"{src}.depth: {depth_raw}"))
                elif r > lim["deep_hole_ratio"]:
                    out.append(_f("check", "holes", f"{label}:{at_least} {r:.0f}× deeper than wide.",
                                  "Peck drilling: slower, and the hole can wander.", f"{src}.depth: {depth_raw}"))
        f = specs.fit(h.get("fit") or "")
        if f:
            if f[1] <= lim["grind_fit_grade"]:
                out.append(_f("risk", "fits", f"{label} {h.get('fit')}.", "Needs boring or honing and a gauge.",
                              f"{src}.fit: {h.get('fit')}"))
            elif f[1] <= lim["ream_fit_grade"]:
                out.append(_f("check", "fits", f"{label} {h.get('fit')}.", "Reamed: one more tool per hole size.",
                              f"{src}.fit: {h.get('fit')}"))


def _profile_checks(p, lim, out):
    if not isinstance(p, dict):
        return
    segs = [s for s in p.get("segments") or [] if isinstance(s, dict)]
    dias = [specs.num(s.get("dia")) for s in segs if specs.num(s.get("dia"))]
    length = sum(specs.num(s.get("length")) or 0 for s in segs)
    if dias and length:
        r = length / max(dias)
        if r > lim["very_slender_ratio"]:
            out.append(_f("risk", "slender shaft", f"{length:g} mm long on a Ø{max(dias):g} bar ({r:.0f}:1).",
                          "Deflects while turning: needs a steady rest, light cuts and straightness checks.",
                          "extract_profile.segments"))
        elif r > lim["slender_ratio"]:
            out.append(_f("check", "slender shaft", f"{length:g} mm long on a Ø{max(dias):g} bar ({r:.0f}:1).",
                          "Needs tailstock support.", "extract_profile.segments"))
    for i, s in enumerate(segs):
        f = specs.fit(s.get("tol") or "")
        tol = specs.tolerance(f"{s.get('dia')} {s.get('tol')}") if s.get("tol") else None
        if f and f[1] <= lim["grind_fit_grade"]:
            out.append(_f("risk", "fits", f"Ø{s.get('dia')} {s.get('tol')}.", "Usually cylindrical grinding.",
                          f"extract_profile.segments[{i}].tol: {s.get('tol')}"))
        elif tol and tol["band"] <= lim["tight_band_mm"]:
            out.append(_f("risk", "tolerances", f"Ø{s.get('dia')} {s.get('tol')}.", "Usually ground.",
                          f"extract_profile.segments[{i}].tol: {s.get('tol')}"))
    th = p.get("thread")
    if isinstance(th, dict):
        t = specs.thread(th.get("size"))
        if t and t["fine"]:
            out.append(_f("check", "threads", f"{t['text']}: fine pitch.", "Needs the matching threading insert.",
                          f"extract_profile.thread.size: {th.get('size')}"))
    g = p.get("groove")
    if isinstance(g, dict) and specs.num(g.get("width")) and specs.num(g.get("width")) < lim["narrow_groove_mm"]:
        out.append(_f("check", "groove", f"{g.get('width')} mm wide groove.", "Needs a narrow grooving insert.",
                      f"extract_profile.groove.width: {g.get('width')}"))
    ch = p.get("cross_hole")
    if isinstance(ch, dict) and ch.get("dia"):
        out.append(_f("check", "cross hole", f"Ø{ch.get('dia')} cross hole.",
                      "Needs a lathe with live tooling, or a second setup on a mill.", "extract_profile.cross_hole"))


def check(answers, shop):
    """Findings for the answers of one drawing: {"read_title": {...}, "read_dims": [...], ...}. Any can be missing."""
    lim = shop["limits"]
    a = answers or {}
    t = a.get("read_title") if isinstance(a.get("read_title"), dict) else {}
    tr = specs.treatments(t.get("finish"))
    coated = [x for x in tr if x not in ("heat treat", "passivate", "black oxide")]  # these add no real thickness
    out = []
    _title_checks(a.get("read_title"), lim, out)
    _dim_checks(a.get("read_dims"), lim, coated, "heat treat" in tr, out)
    _hole_checks(a.get("extract_holes"), a.get("extract_envelope"), lim, out)
    _profile_checks(a.get("extract_profile"), lim, out)
    env = a.get("extract_envelope")
    if isinstance(env, dict) and env.get("type") == "prismatic":
        dims = sorted(x for x in (specs.num(env.get(k)) for k in ("length", "width", "height")) if x)
        if len(dims) == 3 and dims[0] and dims[2] / dims[0] > lim["thin_wall_ratio"]:
            out.append(_f("check", "thin part", f"{dims[2]:g} mm long and {dims[0]:g} mm thick.",
                          "Thin plates bend when clamped and move when stress is released: machine both sides "
                          "and allow for flatness.", "extract_envelope"))
    order = {"ask": 0, "risk": 1, "check": 2}
    out.sort(key=lambda f: order[f["level"]])
    return out
