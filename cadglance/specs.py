"""Turn printed strings into numbers a planner can use: tolerance bands, threads, roughness and material classes.

Everything here is plain parsing and standard tables (ISO 286 tolerance grades, ISO metric coarse pitches). It never
guesses a value that is not printed: when a string cannot be parsed, the functions return None.
"""
import re

_NUM = r"[-+]?\d+(?:[.,]\d+)?"

# ISO 286-1 standard tolerance grades, in micrometres, for nominal sizes up to 500 mm.
_IT_SIZES = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500)
_IT = {
    5: (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27),
    6: (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40),
    7: (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63),
    8: (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97),
    9: (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155),
    10: (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400),
}

# ISO metric coarse pitches (mm).
COARSE_PITCH = {1.6: 0.35, 2: 0.4, 2.5: 0.45, 3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0,
                16: 2.0, 18: 2.5, 20: 2.5, 22: 2.5, 24: 3.0, 27: 3.0, 30: 3.5, 36: 4.0, 42: 4.5, 48: 5.0}


def num(v):
    """A number from 12, "12", "12,5" or "Ø12 h6" (the first number), else None."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"\d+(?:[.,]\d+)?", str(v))
    return float(m.group().replace(",", ".")) if m else None


def it_band(nominal, grade):
    """Width of ISO tolerance grade IT<grade> at this nominal size, in mm, or None outside the table."""
    if grade not in _IT or nominal is None or nominal <= 0 or nominal > 500:
        return None
    for i, top in enumerate(_IT_SIZES):
        if nominal <= top:
            return _IT[grade][i] / 1000
    return None


_FIT = re.compile(r"(?<![A-Za-z])(js|[A-HJ-NP-Za-hj-np-z]{1,2})(\d{1,2})(?![\d.])")


def fit(s):
    """("H", 7) from "Ø20 H7", ("js", 6) from "js6", else None. Thread classes such as 6H/6g are not fits."""
    s = str(s)
    if re.search(r"\bM\d", s):
        return None
    for m in _FIT.finditer(s):
        letters, grade = m.group(1), int(m.group(2))
        if letters.upper() in ("M", "X", "R", "RA", "RZ", "C", "SR", "MM", "HRC", "HB"):
            continue
        if 4 <= grade <= 11:
            return letters, grade
    return None


def tolerance(s):
    """How tight a printed dimension is: {"nominal": mm, "band": mm, "how": "±0.05" | "H7" | "+0.1/-0"} or None
    when the string carries no tolerance (it then falls under the general tolerance)."""
    s = str(s).replace("−", "-").replace("–", "-").replace("+/-", "±").replace("+-", "±")
    nominal = num(s)
    m = re.search(r"±\s*(\d+(?:[.,]\d+)?)", s)
    if m:
        t = float(m.group(1).replace(",", "."))
        return {"nominal": nominal, "band": round(2 * t, 4), "how": f"±{m.group(1)}"}
    devs = re.findall(r"(?<![\w.])([+-]\s*\d+(?:[.,]\d+)?)", s)
    if len(devs) >= 2:
        a, b = (float(d.replace(" ", "").replace(",", ".")) for d in devs[-2:])
        return {"nominal": nominal, "band": round(abs(a - b), 4), "how": f"{devs[-2]}/{devs[-1]}"}
    if len(devs) == 1 and abs(float(devs[0].replace(" ", "").replace(",", "."))) > 0:
        d = float(devs[0].replace(" ", "").replace(",", "."))  # "+0.021/0": the other limit is the nominal
        return {"nominal": nominal, "band": round(abs(d), 4), "how": f"{devs[0]}/0"}
    f = fit(s)
    if f and nominal:
        band = it_band(nominal, f[1])
        if band:
            return {"nominal": nominal, "band": band, "how": f"{f[0]}{f[1]}"}
    return None


def thread(s):
    """{"dia": 8, "pitch": 1.25, "fine": False, "text": "M8x1.25"} from "M8x1.25" or "M8", else None."""
    m = re.search(r"\bM\s*(\d+(?:[.,]\d+)?)(?:\s*[xX×]\s*(\d+(?:[.,]\d+)?))?", str(s or ""))
    if not m:
        return None
    d = float(m.group(1).replace(",", "."))
    coarse = COARSE_PITCH.get(d if d % 1 else int(d))
    p = float(m.group(2).replace(",", ".")) if m.group(2) else coarse
    return {"dia": d, "pitch": p, "fine": bool(coarse and p and p < coarse - 1e-9), "text": m.group(0).replace(" ", "")}


def roughness(s):
    """Ra in µm from "Ra 1.6", "Ra1,6", "N7" (ISO 1302 N-grades), else None."""
    s = str(s or "")
    m = re.search(r"Ra\s*=?\s*(\d+(?:[.,]\d+)?)", s, re.I)
    if m:
        return float(m.group(1).replace(",", "."))
    m = re.search(r"\bN(\d{1,2})\b", s)
    if m:
        n = int(m.group(1))
        return round(0.025 * 2 ** (n - 1), 3) if 1 <= n <= 12 else None
    return None


# Material classes, checked in order. Patterns are matched against the upper-cased material string.
MATERIALS = [
    ("plastic", r"\b(POM|DELRIN|ACETAL|PA ?6|PA ?66|NYLON|PEEK|PTFE|TEFLON|UHMW|PE-?HD|HDPE|PP|PVC|PC|ABS|PMMA|ACRYLIC)\b"),
    ("nickel alloy", r"INCONEL|HASTELLOY|MONEL|\b(2\.4668|2\.4856|N07718|N06625)\b"),
    ("titanium", r"TITAN|\bTI ?6AL|\bTI-?6|\bTI\b|GRADE ?[25]\b|\b3\.71\d\d\b"),
    ("stainless steel", r"STAINLESS|\bINOX\b|\bSS ?\d{3}\b|\b(303|304L?|316L?|410|416|420|430|17-4)\b|\b1\.4\d{3}\b|"
                        r"X\d+CR|\bA[24]\b"),
    ("brass", r"BRASS|MESSING|CUZN|\bCW6\d\dN\b|\bC3[0-9]{4}\b|\b2\.04\d\d\b"),
    ("copper", r"COPPER|\bCU-?ETP\b|\bC1[01]\d{3}\b|\bCU\b"),
    ("aluminium", r"ALUMIN|\bALU\b|\bAL\b|EN ?AW|\bALMG|\bALSI|\bALZN|\b(1050|2017|2024|5052|5083|5754|6060|6061|6063|"
                  r"6082|7020|7075)\b|\b3\.\d{4}\b"),
    ("tool steel", r"\b1\.2\d{3}\b|\b(D2|O1|A2|H13|S7)\b|TOOL STEEL|\bHRC\b"),
    ("free-cutting steel", r"11SMN|12L14|1215\b|\b1\.07\d\d\b|AUTOMAT|FREE[- ]?CUT"),
    ("steel", r"STEEL|STAHL|\bC\d{2}E?\b|\b(1018|1020|1045|4140|4340|S235|S275|S355|ST ?37|ST ?52|EN ?8|EN ?24|"
              r"42CRMO4|16MNCR5|20MNCR5|34CRNIMO6)\b|\b1\.[0-7]\d{3}\b|MILD"),
]


def material_class(s):
    """("aluminium", "6061") style classification of a printed material string, or None."""
    if not s:
        return None
    u = str(s).upper()
    for name, pat in MATERIALS:
        if re.search(pat, u):
            return name
    return None


TREATMENTS = [
    ("hard anodise", r"HARD ?ANODI|HARDCOAT|TYPE ?III"),
    ("anodise", r"ANODI|ELOX"),
    ("passivate", r"PASSIVAT"),
    ("zinc plate", r"ZINC|ZN ?PLAT|GALVANI"),
    ("nickel plate", r"NICKEL PLAT|ELECTROLESS|\bENP\b|NI ?PLAT"),
    ("chrome plate", r"CHROM(E|IUM) PLAT|HARD CHROM"),
    ("black oxide", r"BLACK OXIDE|BLACKEN|BRUNIER|GUN ?BLU"),
    ("powder coat", r"POWDER"),
    ("paint", r"\bPAINT|LACQUER|RAL ?\d{4}"),
    ("heat treat", r"HARDEN|HEAT ?TREAT|QUENCH|TEMPER|\bHRC\b|CASE|CARBURI|NITRID|INDUCTION"),
]


def treatments(s):
    """Outside treatments named in a finish or note string, e.g. ["anodise"]."""
    if not s:
        return []
    u = str(s).upper()
    found = []
    for name, pat in TREATMENTS:
        if re.search(pat, u) and not (name == "anodise" and "hard anodise" in found):
            found.append(name)
    return found


def general_tolerance(s):
    """ISO 2768 class letter ("f", "m", "c", "v") from "ISO 2768-mK", else None."""
    m = re.search(r"2768\s*-?\s*([fmcv])", str(s or ""), re.I)
    return m.group(1).lower() if m else None


# Common grade equivalents (EN number, EN name, AISI/UNS or AA). Two strings name the same grade when their sets meet.
_EQUIV = [
    {"1.4305", "303", "X8CRNIS18-9"}, {"1.4301", "304", "X5CRNI18-10"}, {"1.4307", "304L", "X2CRNI18-9"},
    {"1.4401", "316", "X5CRNIMO17-12-2"}, {"1.4404", "316L", "X2CRNIMO17-12-2"}, {"1.4571", "316TI"},
    {"1.4542", "17-4", "17-4PH", "630"}, {"1.4021", "420"}, {"1.4005", "416"}, {"1.4016", "430"},
    {"1.0503", "C45", "1045", "C45E", "1.1191", "EN8"}, {"1.7225", "42CRMO4", "4140"}, {"1.0570", "S355", "ST52"},
    {"1.0038", "S235", "ST37"}, {"1.0718", "11SMNPB30", "12L14"}, {"1.0715", "11SMN30", "1215"},
    {"1.2379", "D2"}, {"1.2510", "O1"}, {"1.2344", "H13"},
    {"6061", "3.3211", "ALMG1SICU"}, {"6082", "3.2315", "ALSI1MGMN"}, {"7075", "3.4365", "ALZN5.5MGCU"},
    {"5083", "3.3547", "ALMG4.5MN"}, {"2024", "3.1355"}, {"6060", "3.3206"}, {"6063", "3.3206"},
    {"CW614N", "CUZN39PB3", "2.0401", "C38500"}, {"C36000", "CUZN36PB3", "CW603N"},
    {"TI6AL4V", "GRADE 5", "3.7165"}, {"GRADE 2", "3.7035"},
]
_GRADE_TOKEN = re.compile(r"\b(?:\d\.\d{4}|\d{3,4}L?(?:TI|PH)?|17-4(?:PH)?|C\d{2}E?|S\d{3}|ST\s?\d{2}|EN\s?\d{1,2}|"
                          r"[A-Z0-9]*CR[A-Z0-9-]+|ALMG[\d.]*\w*|ALSI\w+|ALZN[\w.]+|CUZN\w+|CW\d{3}N|C\d{5}|"
                          r"TI6AL4V|GRADE\s?\d|D2|O1|H13|11SMN\w*|12L14)\b")


def grades(s):
    """Canonical grade ids named in a material string, e.g. {"1.4305"} for "1.4305" or "AISI 303"."""
    out = set()
    for tok in _GRADE_TOKEN.findall(str(s or "").upper()):
        tok = re.sub(r"\s+", "" if not tok.startswith("GRADE") else " ", tok)
        for eq in _EQUIV:
            if tok in eq:
                out.add(sorted(eq)[0])
                break
        else:
            if re.fullmatch(r"\d\.\d{4}|\d{4}|\d{3}L?", tok):
                out.add(tok)
    return out
