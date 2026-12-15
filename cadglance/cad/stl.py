"""STL meshes: size, volume and area only. A mesh has no faces, holes or threads to recognise, so it gives the
envelope and the material volume, and the drawing has to supply the rest."""
import struct

import numpy as np


def read(path):
    """(vertices N x 3, triangles M x 3) from a binary or ASCII STL."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) >= 84:
        n = struct.unpack("<I", data[80:84])[0]
        if 84 + 50 * n == len(data):
            rec = np.frombuffer(data[84:], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
            tri = rec["v"].reshape(-1, 3).astype(np.float64)
            return _weld(tri)
    pts = []
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line.startswith("vertex"):
            pts.append([float(x) for x in line.split()[1:4]])
    if not pts or len(pts) % 3:
        raise ValueError("not a readable STL file")
    return _weld(np.array(pts, dtype=np.float64))


def _weld(corners):
    """Merge identical corners so the mesh is indexed."""
    key = np.round(corners, 5)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    return uniq, inv.reshape(-1, 3)


def features(verts, tris):
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    cross = np.cross(b - a, c - a)
    area = float(np.linalg.norm(cross, axis=1).sum() / 2)
    volume = float(abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6)
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    size = hi - lo
    return {"bbox": {"min": [round(float(x), 3) for x in lo], "max": [round(float(x), 3) for x in hi],
                     "size": [round(float(x), 3) for x in size]},
            "volume_mm3": round(volume, 2), "area_mm2": round(area, 2), "triangles": int(len(tris)),
            "part_type": None, "holes": None, "mesh_only": True}


def mesh(verts, tris, max_tris=400_000):
    if len(tris) > max_tris:
        raise ValueError(f"mesh has {len(tris)} triangles; the limit is {max_tris}")
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    return {"faces": [{"id": 0, "type": "mesh", "positions": [round(float(x), 3) for x in verts.ravel()],
                       "indices": [int(i) for i in tris.ravel()]}], "edges": [],
            "bbox": {"min": [round(float(x), 3) for x in lo], "max": [round(float(x), 3) for x in hi]}}
