"""Reading the model's reply and comparing printed strings (the same rules as the DimBench-RFQ scorer)."""
import json
import re

_ANS = re.compile(r"<answer>(.*?)</answer>", re.I | re.S)


def parse_json(text):
    """The JSON inside the last <answer></answer>, or None. Tolerates ```json fences and text around the JSON."""
    m = _ANS.findall(text or "")
    if not m:
        return None
    s = re.sub(r"^```(?:json)?|```$", "", m[-1].strip(), flags=re.I).strip()
    try:
        return json.loads(s)
    except ValueError:
        for o, c in (("[", "]"), ("{", "}")):
            a, b = s.find(o), s.rfind(c)
            if 0 <= a < b:
                try:
                    return json.loads(s[a:b + 1])
                except ValueError:
                    pass
    return None


def salvage_list(text):
    """The complete strings of a list reply that was cut off (the model can repeat one value until it runs out of
    tokens), with the repeated tail reduced to one. None when the reply is not a cut-off list of strings."""
    t = text or ""
    if "</answer>" in t or "<answer>" not in t:
        return None
    body = t.rsplit("<answer>", 1)[1]
    if "[" not in body or "{" in body:
        return None
    out = [json.loads(m) for m in re.findall(r'"(?:[^"\\\n]|\\.)*"(?=\s*(?:,|\]|$))', body.split("[", 1)[1])]
    while len(out) > 1 and out[-1] == out[-2]:
        out.pop()
    return out or None


def norm(s):
    """Printed strings compare after case folding and removing spaces, with common spellings unified."""
    s = str(s).upper()
    for a, b in (("⌀", "Ø"), ("∅", "Ø"), ("Φ", "Ø"), ("φ", "Ø"), ("⌵", ""), ("⌴", ""), ("↧", ""), ("▼", ""),
                 ("▽", ""), ("⊥", ""), ("▷", ""), ("⏷", ""), ("DIA", "Ø"), ("×", "X"), ("+/-", "±"), ("+-", "±"),
                 ("Μ", "µ"), ("THROUGH", "THRU"), ("−", "-"), ("–", "-"), (",", ".")):
        s = s.replace(a, b)
    return re.sub(r"\s+", "", s)
