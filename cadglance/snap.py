"""Check every printed string the model returns against the text that is really on the sheet.

  confirmed   the string is on the sheet
  corrected   one close match is on the sheet (84.88 -> 84.83): the sheet's string replaces the model's
  ambiguous   several equally close strings are on the sheet: kept as the model wrote it, flagged
  unverified  nothing close is on the sheet: kept (or, for title-block fields, optionally set to null), flagged

Only answers that are printed strings are snapped: dimensions, callouts and title-block fields. Numbers in the
structured answers (holes, envelope, profile) can be derived or converted (inch drawings are answered in mm), so
they are only marked as found / not found on the sheet.
"""
import re

from .text import norm

TITLE_FIELDS_NOT_PRINTED = {"projection"}  # answered from a symbol, not a printed string
_NUM = re.compile(r"\d+(?:\.\d+)?")
# a metric thread is "M4" or "M4x0.7", not a code such as "M61:" or "031-CPP-01-M61-MRW"
_CALLOUT = re.compile(r"THRU|Ø|⌀|∅|(?<![\w-])M\d+(?:\.\d+)?(?:\s*[xX×]\s*\d+(?:\.\d+)?)?(?![\w:-])|CBORE|C'BORE|CSK|"
                      r"DEEP|TAP|↧|⌴|⌵|\d+\s*[Xx]\s", re.I)


_SYMBOLS = "Ø±"  # many CAD PDFs draw these as shapes, so they are missing from the PDF's text
_COUNT = re.compile(r"^(\d+X)(.+)$")  # "3X" in front of a callout is often a separate text object
_SPLIT = re.compile(r"[\s▼▽⊥▷↧⌴⌵Ø⌀∅φΦ±]+")
_PREFIX = re.compile(r"^\s*(\d+\s*[xX×]\s*)?([Ø⌀∅±]\s*)?")


_PD_NUM = r"[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+"
_PLAIN_DIM = re.compile(rf"^\s*R?\s*(?:{_PD_NUM})\s*(?:mm|in|\")?\s*(?:(?:±|\+/-|[+\-−])\s*(?:{_PD_NUM})\s*)?°?\s*$", re.I)


def split_plain_dims(pred):
    """A callouts answer split into (callouts, plain dimensions). On real drawings the model also lists bare
    dimension values (".250", "70.4", "R5", "18.80 ±0.1"), which are not hole, thread, groove or chamfer callouts.
    Strings with a diameter sign, thread, count, words or brackets are kept. On the DimBench-RFQ real and synthetic
    sets this never removed a string that was in the answer key (vlm-drawing-rl, postprocess.py)."""
    if not isinstance(pred, list):
        return pred, []
    keep, drop = [], []
    for s in pred:
        (drop if isinstance(s, str) and _PLAIN_DIM.match(s) else keep).append(s)
    return keep, drop


def _bare(s):
    n = norm(s)
    for c in _SYMBOLS:
        n = n.replace(c, "")
    return n


_DEPTH = "↓↧⏷▼▽"  # printed depth marks; the model sometimes answers ± for them, which turns a depth into a tolerance


def _depth_key(s):
    """The string with depth marks and ± made the same, so "±0.5" can be matched to the sheet's "↓0.5"."""
    s = str(s)
    for c in _DEPTH:
        s = s.replace(c, "±")
    return norm(s).replace("Ø", "")


def _subs(a, b, cap):
    """Number of differing characters between equal-length strings; corrections only swap characters, so a
    string is never shortened or lengthened to fit the sheet."""
    if len(a) != len(b):
        return cap + 1
    d = 0
    for x, y in zip(a, b):
        d += x != y
        if d > cap:
            return d
    return d


def _cap(n):
    return 1 if len(n) <= 8 else 2


class Index:
    def __init__(self, texts):
        self.exact = {norm(t.text) for t in texts}
        self.by_depth = {}
        for t in texts:
            if any(c in t.text for c in _DEPTH):
                self.by_depth.setdefault(_depth_key(t.text), t)
        self.by_norm = {}  # keyed by the printed string with Ø removed: many CAD PDFs draw Ø as a shape, not text
        for t in texts:
            n = _bare(t.text)
            if n:
                self.by_norm.setdefault(n, t)
        self.numbers = sorted({float(x) for t in texts if t.kind == "word" for x in _NUM.findall(t.text)})
        self.lines = [t for t in texts if t.kind == "line"]
        self.words = {}
        for t in texts:
            if t.kind == "word" and _bare(t.text):
                self.words.setdefault(_bare(t.text), []).append(((t.box[0] + t.box[2]) / 2, (t.box[1] + t.box[3]) / 2))

    def _pieces(self, s, window=0.12):
        """A callout printed as separate text pieces (symbols drawn as shapes between them): every piece of the
        model's string is on the sheet, all within a small area."""
        atoms = [a for a in (_bare(x) for x in _SPLIT.split(s)) if a and a != "X"]
        if len(atoms) < 2 or any(a not in self.words for a in atoms):
            return False
        for cx, cy in self.words[atoms[0]]:
            if all(any(abs(x - cx) <= window and abs(y - cy) <= window for x, y in self.words[a]) for a in atoms[1:]):
                return True
        return False

    def snap(self, s):
        """(value, status, sheet_text or None, alternatives)."""
        n = _bare(s)
        if not n:
            return s, "unverified", None, []
        if "±" in norm(s) and norm(s) not in self.exact:
            t = self.by_depth.get(_depth_key(s))
            if t is not None:  # the sheet prints a depth mark where the model wrote ±
                return t.text, "corrected", t.text, []
        if n in self.by_norm:
            return s, "confirmed", self.by_norm[n].text, []
        m = _COUNT.match(n)
        core = m.group(2) if m else n
        if m and core in self.by_norm:
            return s, "confirmed", self.by_norm[core].text, []
        if self._pieces(s):
            return s, "confirmed", "(printed in pieces)", []
        cap = _cap(core)
        best, hits = cap + 1, []
        for key, t in self.by_norm.items():
            d = _subs(core, key, cap)
            if d < best:
                best, hits = d, [t]
            elif d == best and d <= cap:
                hits.append(t)
        if best > cap or best == 0:
            return s, "unverified", None, []
        if len(hits) == 1:
            prefix = _PREFIX.match(s).group(0)  # the model's own count and Ø / ±, which the PDF text may lack
            sheet = hits[0].text
            fixed = sheet if _bare(prefix) == "" and norm(prefix) == "" else prefix + _PREFIX.sub("", sheet, count=1)
            return fixed, "corrected", sheet, []
        return s, "ambiguous", None, sorted({h.text for h in hits})

    def has_number(self, v, tol=0.005):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return None
        return any(abs(x - y) <= tol for y in self.numbers)


def _item(field, model_value, value, status, sheet_text, alts):
    return {"field": field, "model": model_value, "value": value, "status": status, "sheet": sheet_text,
            "alternatives": alts}


def snap_answer(kind, pred, index, title_unverified="keep"):
    """Returns (snapped answer, items). The answer keeps the model's JSON shape."""
    items = []
    if kind in ("read_dims", "read_callouts") and isinstance(pred, list):
        out = []
        for i, s in enumerate(pred):
            if isinstance(s, (dict, list)) or s is None:
                out.append(s)
                continue
            v, st, sh, alts = index.snap(str(s))
            items.append(_item(i, s, v, st, sh, alts))
            out.append(v)
        return out, items
    if kind == "read_title" and isinstance(pred, dict):
        out = dict(pred)
        for k, s in pred.items():
            if s is None or isinstance(s, (dict, list)) or k in TITLE_FIELDS_NOT_PRINTED:
                continue
            v, st, sh, alts = index.snap(str(s))
            if st == "unverified" and title_unverified == "null":
                v = None
            items.append(_item(k, s, v, st, sh, alts))
            out[k] = v
        return out, items
    # structured answers: unchanged, numbers marked as printed on the sheet or not
    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")
        elif isinstance(o, (int, float)) and not isinstance(o, bool) and path.split(".")[-1] != "count":
            found = index.has_number(o)
            items.append(_item(path, o, o, "on sheet" if found else "not printed", None, []))
    walk(pred, "")
    return pred, items


def possibly_missed(kind, pred, index):
    """Callout-like lines on the sheet that the callouts answer does not contain."""
    if kind != "read_callouts" or not isinstance(pred, list):
        return []
    def core(s):  # without a leading hole count such as "3X", which the sheet often prints apart
        n = _bare(s)
        m = _COUNT.match(n)
        return m.group(2) if m else n

    got = {core(s) for s in pred if isinstance(s, str)}
    out = []
    for t in index.lines:
        if _CALLOUT.search(t.text) and core(t.text) not in got and t.text not in out:
            out.append(t.text)
    return out
