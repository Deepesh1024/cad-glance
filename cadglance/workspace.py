"""One part, end to end: the drawing reading and the 3D model merged, checked, costed and tied to model faces."""
from . import dfm, estimate, rfq, specs
from .cad import merge


def analyze(reading=None, features=None, shop=None, material=None, quantities=None, treatments=None, rfq_text=None,
            qty_index=0):
    """reading: answers read off the drawing (may be None); features: brep.features of the 3D model (may be None)."""
    model = merge.model_answers(features) if features and features.get("holes") is not None else None
    merged, agreement = merge.combine(reading or {}, model)
    if model:
        merged["_model"] = True
        if features["part_type"] == "prismatic":
            merged["_pockets"] = features.get("pockets") or []
            merged["_marking"] = features.get("marking")
        else:
            merged["_volume_mm3"] = features["volume_mm3"]
    found = rfq.read(rfq_text) if rfq_text and rfq_text.strip() else None
    qty_from = "you"
    if not quantities and found and found.get("quantities"):
        quantities, qty_from = found["quantities"], "rfq"
    elif not quantities:
        qty_from = "shop default"
    title = merged.get("read_title") if isinstance(merged.get("read_title"), dict) else {}
    if treatments is None and found and found.get("treatments"):
        treatments = sorted(set(specs.treatments(title.get("finish"))) | {x["value"] for x in found["treatments"]})
    est = estimate.estimate(merged, shop, material=material, quantities=quantities, treatments=treatments)
    est = merge.attach_faces(est, merged, features)
    costs = merge.face_costs(est, features["face_area"], qty_index) if features and "routing" in est else {}
    return {"merged": _public(merged), "agreement": agreement, "checks": dfm.check(merged, shop), "estimate": est,
            "face_cost": costs, "quantities_from": qty_from,
            "rfq": {"found": found, "compare": rfq.compare(found, merged)} if found else None}


def _public(a):
    """The merged answers without the internal keys, for showing and saving."""
    if isinstance(a, dict):
        return {k: _public(v) for k, v in a.items() if not k.startswith("_") or k in ("_faces", "_centres")}
    if isinstance(a, list):
        return [_public(v) for v in a]
    return a
