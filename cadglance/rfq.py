"""Read the RFQ text that comes with a drawing (an email or the RFQ form, pasted as text) and compare it with the drawing.

This is pattern matching, not a model: it finds quantities, dates, material, treatments, certificates and delivery
terms, and returns each with the sentence it came from so you can check it. What it does not find, it does not
report. The comparison with the drawing flags where the two disagree, which is where quotes usually go wrong.
"""
import re

from . import specs

_SENT = re.compile(r"\S[^\n]*?(?:[.;!?](?=\s|$)|(?=\n)|$)")  # a full stop inside "3.1" does not end a sentence

_QTY_LIST = re.compile(r"\b(?:qty|qtys|quantit(?:y|ies)|order quantit(?:y|ies)|lot sizes?|batch(?: sizes?)?|"
                       r"price breaks?)\b\s*(?:of|:|-|=|for)?\s*((?:\d[\d,.]*\s*k?\s*(?:pcs|pieces|pc|nos|units|ea|"
                       r"off)?\s*(?:,|/|;|\band\b|\bor\b|\+|&)?\s*){1,8})", re.I)
# "50 pcs", and lists sharing one unit: "10 / 50 pcs", "5, 20 and 100 pieces"
_QTY_UNIT = re.compile(r"(?<![\w.])((?:\d[\d,]*\s*(?:/|;|&|,\s|\band\b|\bor\b)\s*){0,7}\d[\d,]*)\s*"
                       r"(?:pcs|pieces|pc|nos|units|ea|off)\b", re.I)
_ANNUAL = re.compile(r"\b(?:EAU|annual(?:ly)?(?: usage| volume| demand| quantity| requirement)?|per year|/\s*year|"
                     r"p\.?a\.?)\b", re.I)
_DATE_WORDS = (r"(?:deliver(?:y|ed)?(?: date)?|lead ?time|required by|need(?:ed)? by|due(?: date)?|ship(?:ment|ped)? by|"
               r"dispatch(?:ed)? by|in hand by)")
_DELIVERY = re.compile(_DATE_WORDS + r"\s*(?:is|of|:|-|=|by|within)?\s*([^\n;]{2,50}?)(?=[.;\n]|$)", re.I)
_QUOTE_DUE = re.compile(r"(?:quot(?:e|ation)s?(?: is| are)? (?:due|needed|required)|respond by|reply by|"
                        r"submit (?:your )?(?:quot\w*|offer|bid) by|bid due|rfq (?:closes|deadline|due))\s*"
                        r"(?:on|by|:|-)?\s*([^\n;]{2,40}?)(?=[.;\n]|$)", re.I)
_DOCS = [
    ("material certificate", r"material cert|mill cert|\b3\.1\b|10204|\bMTR\b|\bMTC\b"),
    ("certificate of conformity", r"\bC\.?o\.?C\b|certificate of conformity|conformance cert"),
    ("first article inspection", r"\bFAI\b|first article|\bAS ?9102\b"),
    ("PPAP", r"\bPPAP\b"),
    ("inspection report", r"inspection report|dimensional report|measurement report|\bCMM report|\bISIR\b"),
    ("ISO 9001", r"ISO ?9001"),
    ("IATF 16949", r"IATF ?16949|TS ?16949"),
    ("AS9100", r"AS ?9100"),
    ("RoHS / REACH", r"\bRoHS\b|\bREACH\b"),
    ("export control", r"\bITAR\b|\bEAR\b|export control|DFARS"),
    ("NDA", r"\bNDA\b|non-disclosure|confidential"),
]
_INCOTERMS = re.compile(r"\b(EXW|FCA|FAS|FOB|CFR|CIF|CPT|CIP|DAP|DPU|DDP)\b")
_PACKING = re.compile(r"[^\n.;]*(?:packag|packing|individually (?:wrapped|bagged)|\bVCI\b|bubble wrap|crate|pallet)"
                      r"[^\n.;]*", re.I)


def _sentence(text, start, end):
    for m in _SENT.finditer(text):
        if m.start() <= start < m.end() + 1:
            return m.group().strip()
    return text[max(0, start - 60):end + 60].strip()


def _numbers(s):
    out = []
    for n, k in re.findall(r"(\d[\d,.]*)\s*(k)?\b", s, re.I):
        n = n.rstrip(".,")
        try:
            v = float(n.replace(",", "")) if re.fullmatch(r"\d{1,3}(,\d{3})+", n) or "," not in n else float(
                n.replace(",", "."))
        except ValueError:
            continue
        v = v * 1000 if k else v
        if v >= 1 and v == int(v):
            out.append(int(v))
    return out


def read(text):
    """Fields found in the RFQ text: {"quantities": [...], "annual": int|None, "material": ..., ...}, each with the
    sentence it came from under "source"."""
    t = text or ""
    found = {"quantities": [], "annual": None, "material": None, "treatments": [], "delivery": None,
             "quote_due": None, "documents": [], "incoterm": None, "packaging": None}
    qty_src = []
    for m in _QTY_LIST.finditer(t):
        sent = _sentence(t, m.start(), m.end())
        if _ANNUAL.search(sent):
            continue
        nums = [n for n in _numbers(m.group(1)) if n < 10_000_000]
        if nums:
            found["quantities"] += nums
            qty_src.append(sent)
    for m in _QTY_UNIT.finditer(t):
        sent = _sentence(t, m.start(), m.end())
        if _ANNUAL.search(sent) or sent in qty_src:
            continue
        found["quantities"] += _numbers(m.group(1))
        qty_src.append(sent)
    found["quantities"] = sorted(set(found["quantities"]))
    if found["quantities"]:
        found["quantities_source"] = " | ".join(dict.fromkeys(qty_src))
    for m in _ANNUAL.finditer(t):
        sent = _sentence(t, m.start(), m.end())
        nums = [n for n in _numbers(sent) if n >= 10]
        if nums:
            found["annual"] = {"value": max(nums), "source": sent}
            break
    for sent in (s.group().strip() for s in _SENT.finditer(t)):
        named = re.search(r"material|grade|\balloy\b", sent, re.I)
        spelled = re.search(r"ALUMIN|STAINLESS|BRASS|TITAN|STEEL|COPPER|INCONEL|DELRIN|ACETAL|\bPOM\b|PEEK|NYLON",
                            sent, re.I)
        if found["material"] is None and (named or spelled):
            cls = specs.material_class(re.sub(r"(?i)material", "", sent))
            if cls:
                # quantities and drawing numbers in the same sentence ("OP0-MECH-003 in 100 pcs") are not grades
                named = specs.grades(re.sub(r"\b\w+(?:-\w+){2,}\b", " ", sent)) - {str(q) for q in found["quantities"]}
                found["material"] = {"class": cls, "grades": sorted(named), "source": sent}
        for tr in specs.treatments(sent):
            if tr not in [x["value"] for x in found["treatments"]]:
                found["treatments"].append({"value": tr, "source": sent})
    for key, rx in (("delivery", _DELIVERY), ("quote_due", _QUOTE_DUE)):
        m = rx.search(t)
        if m:
            found[key] = {"value": m.group(m.lastindex).strip(" :-"), "source": _sentence(t, m.start(), m.end())}
    for name, pat in _DOCS:
        m = re.search(pat, t, re.I)
        if m:
            found["documents"].append({"value": name, "source": _sentence(t, m.start(), m.end())})
    m = _INCOTERMS.search(t)
    if m:
        found["incoterm"] = {"value": m.group(1), "source": _sentence(t, m.start(), m.end())}
    m = _PACKING.search(t)
    if m:
        found["packaging"] = {"value": m.group().strip(), "source": m.group().strip()}
    return found


def compare(found, answers):
    """Where the RFQ and the drawing disagree, or one says what the other leaves out."""
    title = (answers or {}).get("read_title") if isinstance((answers or {}).get("read_title"), dict) else {}
    out = []
    dmat = title.get("material")
    dcls = specs.material_class(dmat)
    if found.get("material"):
        rcls = found["material"]["class"]
        rg, dg = set(found["material"].get("grades") or []), specs.grades(dmat)
        if dcls and rcls != dcls:
            out.append({"level": "risk", "finding": f"RFQ asks for {rcls}; the drawing says {dmat} ({dcls}).",
                        "why": "Confirm which one governs before quoting.", "source": found["material"]["source"]})
        elif rg and dg and not rg & dg:
            out.append({"level": "risk", "finding": f"Different grades: the RFQ names {', '.join(sorted(rg))}, the "
                        f"drawing {dmat}.", "why": "Same family, different grade: price and machinability can "
                        "differ. Confirm which one governs.", "source": found["material"]["source"]})
        elif not dmat:
            out.append({"level": "check", "finding": f"Material only in the RFQ ({rcls}).",
                        "why": "The drawing has none: quote to the RFQ and ask for a drawing update.",
                        "source": found["material"]["source"]})
    dtr = set(specs.treatments(title.get("finish")))
    rtr = {x["value"] for x in found.get("treatments", [])}
    for tr in sorted(rtr - dtr):
        src = next(x["source"] for x in found["treatments"] if x["value"] == tr)
        out.append({"level": "check", "finding": f"{tr.capitalize()} is in the RFQ but not on the drawing.",
                    "why": "Include it in the quote, or confirm it is not needed.", "source": src})
    for tr in sorted(dtr - rtr) if found.get("treatments") else []:
        out.append({"level": "check", "finding": f"{tr.capitalize()} is on the drawing but not in the RFQ.",
                    "why": "Usually the drawing governs; worth confirming.", "source": f"read_title.finish: "
                                                                                    f"{title.get('finish')}"})
    if any(d["value"] == "export control" for d in found.get("documents", [])):
        src = next(d["source"] for d in found["documents"] if d["value"] == "export control")
        out.append({"level": "risk", "finding": "Export-controlled part.",
                    "why": "Check you are allowed to handle it before reading or quoting it, and keep it off "
                           "shared services.", "source": src})
    if not found.get("quantities"):
        out.append({"level": "ask", "finding": "No order quantity found in the RFQ.",
                    "why": "The price per part depends on it: setup is shared across the lot.", "source": ""})
    return out
