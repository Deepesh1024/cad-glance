"""2D to 3D: build a solid from what was read off the drawing, for parts that come without a model.

Turned parts are exact: every diameter, length, groove and cross hole comes from the reading. Flanges get their
outside diameter, thickness, bolt circle and bore. Blocks get their size and every hole group with its real
diameter, depth, counterbore and countersink, but the drawing reader does not read hole positions yet, so holes
are spread over the top face and every note says so.
"""
import math

import cadquery as cq

from .. import specs


def _num(v):
    return specs.num(v)


def _hole_spec(h):
    """(drill dia, depth or None for through, cbore, csink, label) for one hole group."""
    th = specs.thread(h.get("thread"))
    dia = _num(h.get("dia")) or (th and round(th["dia"] - th["pitch"], 2))
    thru = str(h.get("depth")).upper() == "THRU"
    depth = None if thru else _num(h.get("depth"))
    if th and depth:
        depth = depth + 3 * th["pitch"]
    cb = (_num(h.get("cbore_dia")), _num(h.get("cbore_depth"))) if _num(h.get("cbore_dia")) else None
    cs = _num(h.get("csk_dia"))
    return dia, depth, cb, cs


def _cut(wp, pts, dia, depth, cb, cs, through):
    wp = wp.pushPoints(pts)
    d = depth or through
    if cb:
        return wp.cboreHole(dia, cb[0], cb[1] or 0.5 * cb[0], d)
    if cs:
        return wp.cskHole(dia, cs, 90, d)
    return wp.hole(dia, d)


def _layout(groups, L, W):
    """Spread hole groups over an L x W face: one zone along L per group, holes in a grid inside it."""
    out, nz = [], max(1, len(groups))
    for k, (n, size) in enumerate(groups):
        x0, x1 = L * k / nz, L * (k + 1) / nz
        cols = n if n <= 3 else math.ceil(n / 2)
        rows = math.ceil(n / cols)
        pts = []
        for i in range(n):
            c, r = i % cols, i // cols
            pts.append((x0 + (x1 - x0) * (c + 1) / (cols + 1), W * (r + 1) / (rows + 1)))
        out.append(pts)
    return out


def build(answers):
    """(shape, notes) from a reading, or (None, [why]) when it has too little to build from."""
    a = answers or {}
    env = a.get("extract_envelope") if isinstance(a.get("extract_envelope"), dict) else {}
    prof = a.get("extract_profile") if isinstance(a.get("extract_profile"), dict) else {}
    holes = [h for h in a.get("extract_holes") or [] if isinstance(h, dict)]
    segs = [s for s in prof.get("segments") or [] if isinstance(s, dict) and _num(s.get("dia")) and _num(s.get("length"))]
    if segs:
        return _shaft(segs, prof)
    if env.get("type") == "turned" and _num(env.get("max_dia")) and _num(env.get("length")):
        return _disc(_num(env["max_dia"]), _num(env["length"]), holes)
    if env.get("type") == "prismatic" and all(_num(env.get(k)) for k in ("length", "width", "height")):
        return _block(_num(env["length"]), _num(env["width"]), _num(env["height"]), holes)
    return None, ["Read the stock size (or the shaft profile) first: there is nothing to build the part from."]


def _shaft(segs, prof):
    notes = ["Built from the shaft profile read off the drawing: diameters, lengths, groove and cross hole are "
             "as read. Chamfers and the thread form are not modelled."]
    x, solid = 0.0, None
    for s in segs:
        d, l = _num(s["dia"]), _num(s["length"])
        c = cq.Workplane("YZ", origin=(x, 0, 0)).circle(d / 2).extrude(l)
        solid = c if solid is None else solid.union(c)
        x += l
    g = prof.get("groove") if isinstance(prof.get("groove"), dict) else None
    if g and _num(g.get("width")) and _num(g.get("dia")) and g.get("x") is not None:
        w, gd, gx = _num(g["width"]), _num(g["dia"]), _num(g["x"])
        big = max(_num(s["dia"]) for s in segs) + 2
        ring = (cq.Workplane("YZ", origin=(gx, 0, 0)).circle(big / 2).circle(gd / 2).extrude(w))
        solid = solid.cut(ring)
    ch = prof.get("cross_hole") if isinstance(prof.get("cross_hole"), dict) else None
    if ch and _num(ch.get("dia")) and ch.get("x") is not None:
        big = max(_num(s["dia"]) for s in segs) + 2
        pin = cq.Workplane("XY", origin=(_num(ch["x"]), 0, -big)).circle(_num(ch["dia"]) / 2).extrude(2 * big)
        solid = solid.cut(pin)
    return solid.val(), notes


def _disc(D, T, holes):
    notes = [f"Built as a plain disc Ø{D:g} × {T:g} mm from the stock size; a hub or spigot is not read, so "
             "check the profile against the drawing."]
    solid = cq.Workplane("XY").circle(D / 2).extrude(T)
    for h in holes:
        dia, depth, cb, cs = _hole_spec(h)
        if not dia:
            continue
        n = int(_num(h.get("count")) or 1)
        pcd = _num(h.get("pcd"))
        if pcd:
            pts = [(pcd / 2 * math.cos(2 * math.pi * i / n), pcd / 2 * math.sin(2 * math.pi * i / n)) for i in range(n)]
        elif n == 1:
            pts = [(0, 0)]
        else:
            r = D / 3
            pts = [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)]
            notes.append(f"{n}× Ø{dia:g}: no bolt circle read, spread on Ø{2 * r:g} for display.")
        top = solid.faces(">Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0))
        solid = _cut(top, pts, dia, depth, cb, cs, T)
    return solid.val(), notes


def _block(L, W, H, holes):
    notes = [f"Block {L:g} × {W:g} × {H:g} mm from the stock size. Hole sizes, depths, counterbores and "
             "countersinks are as read, but hole positions are not read yet: the holes are spread over the top "
             "face for display, so do not take positions from this model."]
    solid = cq.Workplane("XY").box(L, W, H, centered=False)
    groups = []
    for h in holes:
        spec = _hole_spec(h)
        if spec[0]:
            groups.append((h, spec))
    for (h, (dia, depth, cb, cs)), pts in zip(groups, _layout([(int(_num(h.get("count")) or 1), 0) for h, _ in groups], L, W)):
        top = solid.faces(">Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0))
        solid = _cut(top, pts, dia, depth, cb, cs, H)
    return solid.val(), notes
