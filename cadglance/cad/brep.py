"""Read a STEP model exactly: a mesh per face for the viewer, and the features a quote needs, each tied to its faces.

Features found from the B-rep (no model involved, so they are exact for what is modelled):
  stock     bounding box, volume, surface area; milled (prismatic) or turned, and the turned axis
  holes     every hole, built from coaxial inward-facing cylinders and cones: diameter, depth, through or blind,
            counterbore, countersink; identical holes grouped, with their centres and bolt circle
  profile   turned parts: diameters and lengths along the axis, grooves, cross holes, chamfers
  pockets   milled floors below the top face, with their depth and area

Threads are rarely modelled in STEP files, so a tapped hole shows as its tap-drill hole. `tap_candidates` lists the
threads whose tap drill matches; the drawing says which one it is.
"""
import math
from collections import defaultdict

import cadquery as cq
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepTools import BRepTools
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.TopAbs import TopAbs_Orientation
from OCP.TopLoc import TopLoc_Location

TOL = 1e-3
MARK_DEPTH, MARK_AREA = 0.2, 20.0  # mm, mm²: a floor this shallow and small is engraving
# ISO metric coarse tap drills (mm) -> thread
TAP_DRILLS = {1.6: "M2", 2.05: "M2.5", 2.5: "M3", 3.3: "M4", 4.2: "M5", 5.0: "M6", 6.8: "M8", 8.5: "M10", 10.2: "M12", 12.0: "M14",
              14.0: "M16", 17.5: "M20"}


def load(path):
    """A STEP file as one cadquery Shape (a solid, or a compound for assemblies)."""
    return cq.importers.importStep(path).val()


def _r(v, n=3):
    return round(float(v), n)


# ------------------------------------------------------------------------------------------ mesh for the viewer

def _triangles(face):
    """(vertices, triangles) of a meshed face, read by index. cadquery's tessellate loops over C++ iterators, which
    costs about 12 ms a face: 12 s on a part with engraved text."""
    loc = TopLoc_Location()
    poly = BRep_Tool.Triangulation_s(face.wrapped, loc)
    if poly is None:
        return [], []
    tr = loc.Transformation()
    verts = [_vec(poly.Node(i).Transformed(tr)) for i in range(1, poly.NbNodes() + 1)]
    rev = face.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED
    tris = []
    for i in range(1, poly.NbTriangles() + 1):
        t = poly.Triangle(i)
        a, b, c = t.Value(1) - 1, t.Value(2) - 1, t.Value(3) - 1
        tris.append((a, c, b) if rev else (a, b, c))
    return verts, tris


def mesh(shape):
    """{"faces": [{"id", "type", "positions": [x,y,z,...], "indices": [...]}], "edges": [[x,y,z,...], ...], "bbox"}"""
    bb = shape.BoundingBox()
    diag = math.dist((bb.xmin, bb.ymin, bb.zmin), (bb.xmax, bb.ymax, bb.zmax))
    tol = max(0.005, diag * 4e-4)
    shape.mesh(tol, 0.15)
    faces = []
    for i, f in enumerate(shape.Faces()):
        verts, tris = _triangles(f)
        faces.append({"id": i, "type": f.geomType().lower(),
                      "positions": [_r(c, 3) for v in verts for c in v],
                      "indices": [k for t in tris for k in t]})
    edges = []
    for e in shape.Edges():
        n = 2 if e.geomType() == "LINE" else max(8, min(96, int(e.Length() / max(tol * 20, 0.5)) + 8))
        try:
            pts = e.positions([k / (n - 1) for k in range(n)])
        except Exception:
            continue
        edges.append([_r(c, 3) for p in pts for c in (p.x, p.y, p.z)])
    return {"faces": faces, "edges": edges,
            "bbox": {"min": [_r(bb.xmin), _r(bb.ymin), _r(bb.zmin)], "max": [_r(bb.xmax), _r(bb.ymax), _r(bb.zmax)]}}


# ------------------------------------------------------------------------------------------------- geometry

def _vec(p):
    return (p.X(), p.Y(), p.Z())


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _canon(d):
    """A direction with its sign fixed, so +z and -z axes compare equal."""
    for c in d:
        if abs(c) > 1e-6:
            return tuple(-x if c < 0 else x for x in d)
    return d


def _face_info(i, f):
    """What a face is, in world terms: type, and for cylinders and cones the axis, radius and axial extent."""
    t = f.geomType()
    info = {"id": i, "type": t, "area": f.Area()}
    if t not in ("CYLINDER", "CONE", "PLANE", "TORUS"):
        return info
    a = BRepAdaptor_Surface(f.wrapped)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f.wrapped)
    p = a.Value((u0 + u1) / 2, (v0 + v1) / 2)
    n = f.normalAt(cq.Vector(*_vec(p)))
    info["normal_at"] = (n.x, n.y, n.z)
    info["point"] = _vec(p)
    if t == "PLANE":
        pl = a.Plane()
        info["dir"] = _canon(_vec(pl.Axis().Direction()))
        info["normal"] = (n.x, n.y, n.z)
        info["offset"] = _dot(_vec(pl.Location()), info["dir"])
        return info
    if t == "CYLINDER":
        g = a.Cylinder()
    elif t == "CONE":
        g = a.Cone()
    else:
        g = a.Torus()
    ax = g.Axis() if t != "TORUS" else g.Axis()
    d = _canon(_vec(ax.Direction()))
    loc = _vec(ax.Location())
    # the axis as a line: its point closest to the origin
    k = _dot(loc, d)
    base = (loc[0] - k * d[0], loc[1] - k * d[1], loc[2] - k * d[2])
    info.update({"dir": d, "base": base})
    # axial extent from the face's own vertices
    ts = [_dot(_vec_v(v), d) for v in f.Vertices()] or [k]
    if t == "CYLINDER":
        info["radius"] = g.Radius()
        info["sweep"] = math.degrees(abs(u1 - u0))
        # the cylinder's v parameter runs along its own axis from its location
        sgn = 1 if _dot(_vec(ax.Direction()), d) > 0 else -1
        ts = [k + sgn * v0, k + sgn * v1]
    elif t == "CONE":
        info["radius"] = g.RefRadius()
        info["half_angle"] = math.degrees(g.SemiAngle())
        rs = []
        for v in (v0, v1):
            q = a.Value(u0, v)
            rel = _sub(_vec(q), base)
            along = _dot(rel, d)
            rs.append((along, math.dist(rel, (along * d[0], along * d[1], along * d[2]))))
        info["radii"] = rs  # (axial position, radius) at both ends
        ts = [r[0] for r in rs]
    else:
        info["radius"] = g.MajorRadius()
        info["minor"] = g.MinorRadius()
    info["t0"], info["t1"] = min(ts), max(ts)
    # inward: the face normal points at the axis (a hole), outward: away from it (a boss or a turned diameter)
    rel = _sub(info["point"], base)
    along = _dot(rel, d)
    radial = (rel[0] - along * d[0], rel[1] - along * d[1], rel[2] - along * d[2])
    info["inward"] = _dot(radial, info["normal_at"]) < 0
    return info


def _vec_v(v):
    p = v.toTuple()
    return p


def _axis_key(info, q=0.01):
    d = info["dir"]
    b = info["base"]
    return (tuple(round(c, 3) for c in d), tuple(round(c / q) * q for c in b))


def _in_plane(base, d):
    """The 2D coordinates of an axis point in the plane normal to d (for reporting centres)."""
    if abs(d[2]) > 0.9:
        return (_r(base[0], 3), _r(base[1], 3))
    if abs(d[1]) > 0.9:
        return (_r(base[0], 3), _r(base[2], 3))
    return (_r(base[1], 3), _r(base[2], 3))


# ---------------------------------------------------------------------------------------------- features

def features(shape):
    faces = shape.Faces()
    infos = [_face_info(i, f) for i, f in enumerate(faces)]
    bb = shape.BoundingBox()
    size = (bb.xlen, bb.ylen, bb.zlen)
    out = {"bbox": {"min": [_r(bb.xmin), _r(bb.ymin), _r(bb.zmin)], "max": [_r(bb.xmax), _r(bb.ymax), _r(bb.zmax)],
                    "size": [_r(s) for s in size]},
           "volume_mm3": _r(shape.Volume(), 2), "area_mm2": _r(shape.Area(), 2), "faces": len(faces),
           "solids": len(shape.Solids()), "face_types": {}, "face_area": [_r(f["area"], 3) for f in infos]}
    for f in infos:
        out["face_types"][f["type"].lower()] = out["face_types"].get(f["type"].lower(), 0) + 1

    # turned or milled: outward round faces all on one axis
    outward = [f for f in infos if f["type"] in ("CYLINDER", "CONE", "TORUS") and not f.get("inward")]
    axis = None
    if outward:
        big = max((f for f in outward if f["type"] == "CYLINDER"), key=lambda f: f["radius"], default=None)
        if big and all(_axis_key(f) == _axis_key(big) for f in outward):
            axis = big
    out["part_type"] = "turned" if axis else "prismatic"

    # holes: inward cylinders and cones grouped by axis line
    stacks = defaultdict(list)
    for f in infos:
        if f["type"] in ("CYLINDER", "CONE") and f.get("inward"):
            stacks[_axis_key(f)].append(f)
    holes, bores, cross = [], [], []
    for key, fs in stacks.items():
        h = _hole(fs, infos)
        if not h:
            continue
        if axis and key == _axis_key(axis):
            h["on_axis"] = True
            bores.append(h)
        elif axis and abs(_dot(fs[0]["dir"], axis["dir"])) < 0.05:
            cross.append(h)
        else:
            holes.append(h)
    out["holes"] = _group(holes + bores, axis)
    out["tap_candidates"] = sorted({g["tap_drill_for"] for g in out["holes"] if g["tap_drill_for"]})
    if axis:
        out["axis"] = {"dir": [_r(c, 4) for c in axis["dir"]], "base": [_r(c, 3) for c in axis["base"]]}
        out["profile"] = _profile(outward, axis, cross)
    else:
        used = {i for g in out["holes"] for i in g["faces"]}
        axes = [(h["base"], h["dir"], max([h["dia"], (h["cbore"] or {}).get("dia", 0), (h["csink"] or {}).get("dia", 0)])
                 / 2 + 0.01) for h in holes]
        found = _pockets(shape, faces, [f for f in infos if f["id"] not in used and not _on_hole(f, axes)], bb)
        # engraved text and logos: many tiny shallow floors, marked rather than milled one by one
        marks = [p for p in found if p["depth"] <= MARK_DEPTH and p["floor_area"] <= MARK_AREA]
        out["pockets"] = [p for p in found if p not in marks]
        if marks:
            out["marking"] = {"depth": max(p["depth"] for p in marks), "floors": len(marks),
                              "faces": [i for p in marks for i in p["faces"]]}
    out["outer_faces"] = [f["id"] for f in infos if f["type"] == "PLANE" and _on_bbox(f, bb)]
    out["chamfers"] = sum(1 for f in infos if f["type"] == "CONE" and not f.get("inward"))
    out["fillets"] = sum(1 for f in infos if f["type"] == "TORUS")
    return out


def _coverage(cyls):
    """Degrees of the full circle the faces cover, averaged over the length they span: a hole split in two halves is
    360, the rounded corner of a pocket 90, the end of a slot 180."""
    length, end = 0.0, -math.inf
    for f in sorted(cyls, key=lambda f: f["t0"]):
        length += max(0.0, f["t1"] - max(f["t0"], end))
        end = max(end, f["t1"])
    return sum(f["sweep"] * (f["t1"] - f["t0"]) for f in cyls) / length if length > 0 else 0.0


def _hole(fs, infos):
    """One hole from its coaxial inward faces: drilled diameter, depth, counterbore, countersink, through or not."""
    cyls = sorted((f for f in fs if f["type"] == "CYLINDER"), key=lambda f: f["radius"])
    if not cyls:
        return None
    d = cyls[0]["dir"]
    hole_r = cyls[0]["radius"]
    t0 = min(f["t0"] for f in fs)
    t1 = max(f["t1"] for f in fs)
    drill = [f for f in cyls if abs(f["radius"] - hole_r) < TOL]
    if _coverage(drill) < 200:  # a corner radius or a slot end, not a hole (a hole breaking out of an edge stays)
        return None
    big = [f for f in cyls if f["radius"] > hole_r + TOL]
    cones = [f for f in fs if f["type"] == "CONE"]
    ids = [f["id"] for f in fs]
    # entry end: where a counterbore or countersink is, else the higher end along the axis
    entry_hi = True
    cb = None
    if big:
        c = max(big, key=lambda f: f["radius"])
        entry_hi = abs(c["t1"] - t1) < abs(c["t0"] - t0)
        cb = {"dia": _r(2 * c["radius"]), "depth": _r(c["t1"] - c["t0"])}
    csk = None
    tip = False
    for c in cones:
        (a0, r0), (a1, r1) = c["radii"]
        rmax, rmin = max(r0, r1), min(r0, r1)
        if rmin < 0.05 * hole_r + TOL and abs(rmax - hole_r) < 0.02:
            tip = True  # a drill point: the cone closes the hole
            entry_hi = (a0 if r0 > r1 else a1) > (a1 if r0 > r1 else a0)
        elif abs(rmin - hole_r) < 0.02 and rmax > hole_r:
            csk = {"dia": _r(2 * rmax), "angle": _r(2 * c["half_angle"], 1)}
            entry_hi = (a0 if r0 > r1 else a1) > (a1 if r0 > r1 else a0)
    # a flat bottom: a plane across the axis, about one hole circle in area, at one end
    flat = False
    for f in infos:
        if f["type"] == "PLANE" and abs(abs(_dot(f["dir"], d)) - 1) < 1e-3:
            if abs(f["area"] - math.pi * hole_r ** 2) < 0.02 * math.pi * hole_r ** 2:
                pos = _dot(f["point"], d)
                rel = _sub(f["point"], cyls[0]["base"])
                along = _dot(rel, d)
                off = math.dist(rel, (along * d[0], along * d[1], along * d[2]))
                if off < hole_r and (abs(pos - t0) < 0.01 or abs(pos - t1) < 0.01):
                    flat = True
                    ids.append(f["id"])
                    entry_hi = abs(pos - t0) < 0.01
    blind = tip or flat
    drilled = [f for f in drill]
    depth = None
    if blind:
        ends = [x for f in drilled for x in (f["t0"], f["t1"])]
        depth = _r((max(ends) - min(ends)) + (cb["depth"] if cb else 0))
    kind = "cbore" if cb else "csink" if csk else "plain"
    return {"kind": kind, "dia": _r(2 * hole_r), "depth": depth, "through": not blind, "cbore": cb, "csink": csk,
            "length": _r(t1 - t0), "dir": [_r(c, 4) for c in d], "centre": _in_plane(cyls[0]["base"], d),
            "base": [_r(c, 3) for c in cyls[0]["base"]], "entry": "high" if entry_hi else "low", "faces": ids}


def _group(holes, axis):
    groups = {}
    for h in holes:
        key = (h["kind"], h["dia"], h["depth"], h["through"], json_key(h["cbore"]), json_key(h["csink"]),
               tuple(h["dir"]), h.get("on_axis", False))
        g = groups.setdefault(key, {k: h[k] for k in ("kind", "dia", "depth", "through", "cbore", "csink", "dir")}
                              | {"count": 0, "centres": [], "faces": [], "on_axis": h.get("on_axis", False),
                                 "length": h["length"]})
        g["count"] += 1
        g["centres"].append(h["centre"])
        g["faces"] += h["faces"]
    out = []
    for g in groups.values():
        g["pcd"] = None
        if g["count"] >= 3:
            if axis:
                c = _in_plane(axis["base"], axis["dir"])
            else:
                c = (sum(p[0] for p in g["centres"]) / g["count"], sum(p[1] for p in g["centres"]) / g["count"])
            rs = [math.dist(p, c) for p in g["centres"]]
            on_circle = max(rs) - min(rs) < 0.01 and min(rs) > 0.1
            if on_circle and g["count"] == 4:  # the corners of any rectangle lie on a circle: a bolt circle is even
                a = sorted(math.atan2(p[1] - c[1], p[0] - c[0]) for p in g["centres"])
                on_circle = all(abs(y - x - math.pi / 2) < 0.01 for x, y in zip(a, a[1:]))
            if on_circle:
                g["pcd"] = _r(2 * sum(rs) / len(rs), 2)
        g["tap_drill_for"] = None if g["on_axis"] or g["through"] else TAP_DRILLS.get(g["dia"])
        out.append(g)
    out.sort(key=lambda g: (-g["count"], -g["dia"]))
    return out


def json_key(v):
    return tuple(sorted(v.items())) if isinstance(v, dict) else v


def _profile(outward, axis, cross):
    """Turned profile along the axis: diameters with their lengths, grooves, chamfers and cross holes."""
    d = axis["dir"]
    cyls = sorted((f for f in outward if f["type"] == "CYLINDER"), key=lambda f: f["t0"])
    start = min(f["t0"] for f in outward)
    end = max(f["t1"] for f in outward)
    segs = []
    for f in cyls:
        dia = _r(2 * f["radius"])
        if segs and abs(segs[-1]["dia"] - dia) < TOL and abs(segs[-1]["_t1"] - f["t0"]) < 0.01:
            segs[-1]["_t1"] = f["t1"]
            segs[-1]["faces"].append(f["id"])
        else:
            segs.append({"dia": dia, "_t0": f["t0"], "_t1": f["t1"], "faces": [f["id"]]})
    # a chamfer on a diameter's end belongs to that diameter's length (the drawing dimensions it that way)
    cones = [f for f in outward if f["type"] == "CONE"]
    for s in segs:
        r = s["dia"] / 2
        for c in cones:
            (a0, r0), (a1, r1) = c["radii"]
            hi_end, lo_end = (a0, a1) if r0 > r1 else (a1, a0)
            if abs(max(r0, r1) - r) > 0.01:
                continue
            if any(abs(o["radius"] - min(r0, r1)) < 0.01 and min(abs(o["t0"] - lo_end), abs(o["t1"] - lo_end)) < 0.01
                   for o in cyls):
                continue  # a tapered shoulder between two diameters, not a chamfer
            if abs(hi_end - s["_t0"]) < 0.01 and lo_end < s["_t0"]:
                s["_t0"] = lo_end
            elif abs(hi_end - s["_t1"]) < 0.01 and lo_end > s["_t1"]:
                s["_t1"] = lo_end
    for s in segs:
        s["length"] = _r(s["_t1"] - s["_t0"])
        s["x"] = _r(s["_t0"] - start)
    grooves = []
    i = 1
    while i < len(segs) - 1:  # a groove cuts one diameter in two: report the groove, and the diameter whole
        s, a, b = segs[i], segs[i - 1], segs[i + 1]
        if s["length"] <= 4 and s["dia"] < a["dia"] and s["dia"] < b["dia"]:
            grooves.append({"width": s["length"], "dia": s["dia"], "x": s["x"], "faces": s["faces"]})
            if abs(a["dia"] - b["dia"]) < TOL:
                a["_t1"], a["length"] = b["_t1"], _r(b["_t1"] - a["_t0"])
                a["faces"] += s["faces"] + b["faces"]
                del segs[i:i + 2]
                continue
            del segs[i]
            continue
        i += 1
    chamfers = [{"faces": [f["id"]], "x": _r(f["t0"] - start)} for f in outward if f["type"] == "CONE"]
    crosses = [{"dia": h["dia"], "x": _r(_dot(h["base"], d) - start), "through": h["through"], "faces": h["faces"]}
               for h in cross]
    for s in segs:
        s.pop("_t0"), s.pop("_t1")
    return {"length": _r(end - start), "max_dia": max((s["dia"] for s in segs), default=None),
            "segments": segs, "grooves": grooves, "chamfers": chamfers, "cross_holes": crosses}


def _on_hole(f, axes):
    """A plane that only exists because of a hole: a counterbore step or a hole floor."""
    if f["type"] != "PLANE":
        return False
    for base, d, r in axes:
        rel = _sub(f["point"], base)
        along = _dot(rel, d)
        if math.dist(rel, (along * d[0], along * d[1], along * d[2])) <= r and f["area"] <= math.pi * r * r * 1.02:
            return True
    return False


def _on_bbox(f, bb):
    for ax, lo, hi in ((0, bb.xmin, bb.xmax), (1, bb.ymin, bb.ymax), (2, bb.zmin, bb.zmax)):
        if abs(abs(f["normal"][ax]) - 1) < 1e-3 and (abs(f["point"][ax] - lo) < 0.01 or abs(f["point"][ax] - hi) < 0.01):
            return True
    return False


def _open_along(caster, p, n, reach):
    """True when nothing of the part lies along n from p: a floor a cutter can reach, not a wall facing a wall.
    One ray per floor: testing points for being inside the solid takes minutes on parts with engraved text."""
    ray = gp_Lin(gp_Pnt(*(p[i] + n[i] * 0.05 for i in range(3))), gp_Dir(*n))
    caster.Perform(ray, 0.0, reach)
    return caster.NbPnt() == 0


def _pockets(shape, faces, infos, bb):
    """Milled floors inside the stock that a cutter can reach along their normal, each with the walls around it."""
    size = max(bb.xlen, bb.ylen, bb.zlen)
    caster = IntCurvesFace_ShapeIntersector()
    caster.Load(shape.wrapped, 1e-6)
    edges = {f["id"]: {hash(e) for e in faces[f["id"]].Edges()} for f in infos if f["type"] == "PLANE"}
    out = []
    for f in infos:
        if f["type"] != "PLANE" or _on_bbox(f, bb):
            continue
        n = f["normal"]
        ax = max(range(3), key=lambda k: abs(n[k]))
        if abs(abs(n[ax]) - 1) > 1e-3 or not _open_along(caster, f["point"], n, size):
            continue
        lo, hi = ((bb.xmin, bb.xmax), (bb.ymin, bb.ymax), (bb.zmin, bb.zmax))[ax]
        top = hi if n[ax] > 0 else lo
        depth = abs(top - f["point"][ax])
        walls = [g["id"] for g in infos if g["id"] != f["id"] and g["id"] in edges and edges[g["id"]] & edges[f["id"]]
                 and abs(_dot(g["normal"], n)) < 1e-3]
        out.append({"axis": ("+" if n[ax] > 0 else "-") + "xyz"[ax], "depth": _r(depth), "floor_area": _r(f["area"], 1),
                    "volume": _r(f["area"] * depth, 1), "faces": [f["id"]] + walls})
    return out
