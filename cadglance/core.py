"""Read one drawing: ingest, ask the model, check its answers against the sheet's own text."""
import time

from .text import parse_json, salvage_list

from .ingest import load
from .model import KINDS
from .snap import Index, possibly_missed, snap_answer, split_plain_dims

NEEDS_REVIEW = {"corrected", "ambiguous", "unverified", "not printed"}


def read(path, client, kinds=KINDS, page=1, snap=True, title_unverified="keep"):
    sheet = load(path, page)
    index = Index(sheet.texts)
    use_text = snap and sheet.has_text
    results = {}
    for kind in kinds:
        t0 = time.time()
        raw = client.ask(sheet.image, kind)
        pred, cut_off = parse_json(raw), False
        if pred is None and kind in ("read_dims", "read_callouts"):
            pred = salvage_list(raw)
            cut_off = pred is not None
        if pred is None:
            results[kind] = {"raw": raw, "answer": None, "model_answer": None, "items": [], "missed": [],
                             "seconds": round(time.time() - t0, 1), "error": "no JSON answer"}
            continue
        model_pred, dropped = pred, []
        if kind == "read_callouts":
            pred, dropped = split_plain_dims(pred)
        if use_text:
            ans, items = snap_answer(kind, pred, index, title_unverified)
            missed = possibly_missed(kind, ans, index)
        else:
            ans, items, missed = pred, [], []
        results[kind] = {"raw": raw, "model_answer": model_pred, "answer": ans, "items": items, "missed": missed,
                         "dropped": dropped, "cut_off": cut_off, "seconds": round(time.time() - t0, 1)}
    counts = {}
    for r in results.values():
        for it in r["items"]:
            counts[it["status"]] = counts.get(it["status"], 0) + 1
    review = [{"question": k, **it} for k, r in results.items() for it in r["items"] if it["status"] in NEEDS_REVIEW]
    review += [{"question": k, "field": None, "model": None, "value": s, "status": "possibly missed", "sheet": s,
                "alternatives": []} for k, r in results.items() for s in r["missed"]]
    review += [{"question": k, "field": None, "model": s, "value": None, "status": "dropped as a dimension",
                "sheet": None, "alternatives": []} for k, r in results.items() for s in r.get("dropped", [])]
    review += [{"question": k, "field": None, "model": None, "value": None, "status": "reply cut off", "sheet": None,
                "alternatives": []} for k, r in results.items() if r.get("cut_off")]
    return {"source": sheet.source, "page": sheet.page, "pages": sheet.pages,
            "text_source": "pdf" if sheet.has_text else "none (image input: answers not checked)",
            "snapped": use_text, "answers": {k: r["answer"] for k, r in results.items()},
            "details": results, "status_counts": counts, "review": review}, sheet
