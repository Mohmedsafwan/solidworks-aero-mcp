"""Tolerance rules and calculations that need no SolidWorks: ISO 286 fits, ISO 2768 general tolerances, stack-ups,
position tolerances, and what a feature control frame may hold. Pure, unit-tested in tests/test_gdt.py.
"""

import bisect
import math
import re
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from solidworks_mcp.errors import SolidWorksError

# --- feature control frames ------------------------------------------------------------------

# name: (symbol in gtol.sym, group, swDimXpertGtolType_e)
CHARACTERISTICS = {
    "straightness": ("STRAIGHT", "form", 0), "flatness": ("FLAT", "form", 1), "circularity": ("CIRC", "form", 2),
    "cylindricity": ("CYL", "form", 3), "profile_surface": ("SPROF", "profile", 4), "profile_line": ("LPROF", "profile", 5),
    "angularity": ("ANGULAR", "orientation", 6), "perpendicularity": ("PERP", "orientation", 7),
    "parallelism": ("PARA", "orientation", 8), "position": ("POSI", "location", 9), "symmetry": ("SYMMETRY", "location", 10),
    "concentricity": ("CONC", "location", 11), "runout": ("SRUN", "runout", 12), "total_runout": ("TRUN", "runout", 13)}
SYMBOL_NAMES = {**{v[0]: k for k, v in CHARACTERISTICS.items()}, "SORUN": "runout", "TORUN": "total_runout"}
MODIFIERS = {"mmc": "MMC", "lmc": "LMC", "free_state": "FREES", "tangent_plane": "TANP"}  # names in gtol.sym, library MOD
AXIS = {"position", "perpendicularity", "parallelism", "angularity", "straightness", "concentricity"}  # may be a round zone
SIZED = {"position", "perpendicularity", "parallelism", "angularity", "straightness", "flatness"}  # may take MMC or LMC
PROJECTED = {"position", "perpendicularity", "parallelism", "angularity"}
DATUM = re.compile(r"([A-HJ-NPR-Z]{1,2})(?:\((M|L)\))?")
LABEL = re.compile(r"[A-HJ-NPR-Z]{1,2}")
CONDITIONS = {"M": "MMC", "L": "LMC"}
XML_CONDITIONS = {"M": "MaximumMaterialCondition", "L": "LeastMaterialCondition"}


def check_label(label: str) -> str:
    """A datum letter as the standards allow it."""
    text = str(label).strip().upper()
    if not LABEL.fullmatch(text):
        raise SolidWorksError(f"'{label}' is no datum letter: one or two capitals, without I, O and Q.")
    return text


def parse_datum(text: str) -> list:
    """'A' -> [('A', '')], 'B(M)' -> [('B', 'M')], 'A-B' -> both (a common datum)."""
    parts = []
    for part in str(text).replace(" ", "").upper().split("-"):
        found = DATUM.fullmatch(part)
        if not found:
            raise SolidWorksError(f"'{text}' is no datum reference: 'A', 'B(M)', 'B(L)' or a common datum 'A-B'; no I, O, Q.")
        parts.append((found[1], found[2] or ""))
    return parts


def join_datum(parts: list) -> str:
    return "-".join(letter + (f"({mc})" if mc else "") for letter, mc in parts)


def frame_spec(characteristic: str, tolerance_mm: float, datums=None, diameter: bool = False, modifier: str = "",
               projected_mm: float | None = None) -> dict:
    """The contents of one frame, checked against what the standards allow."""
    spec = {"characteristic": characteristic, "tolerance_mm": float(tolerance_mm), "diameter": bool(diameter),
            "modifier": modifier or "", "datums": [join_datum(parse_datum(d)) for d in datums or []],
            "projected_mm": float(projected_mm) if projected_mm else None}
    if characteristic not in CHARACTERISTICS:
        raise SolidWorksError(f"characteristic must be one of {', '.join(CHARACTERISTICS)}.")
    if spec["modifier"] and spec["modifier"] not in MODIFIERS:
        raise SolidWorksError(f"modifier must be one of {', '.join(MODIFIERS)}.")
    problems = frame_problems(spec)
    if problems:
        raise SolidWorksError(" ".join(problems))
    return spec


def frame_problems(spec: dict) -> list:
    """What the standards (ASME Y14.5, ISO 1101) do not allow in a frame, as sentences."""
    name, out = spec["characteristic"], []
    if name not in CHARACTERISTICS:
        return ["The frame has no known symbol."]
    group, datums, value = CHARACTERISTICS[name][1], spec["datums"], spec["tolerance_mm"]
    label = name.replace("_", " ").capitalize()
    if value is None or value < 0 or value == 0 and spec["modifier"] not in ("mmc", "lmc"):
        out.append(f"{label} needs a tolerance above 0 (0 only goes with mmc or lmc).")
    if group == "form" and datums:
        out.append(f"{label} is a form tolerance and takes no datum.")
    if group in ("orientation", "runout") and not datums:
        out.append(f"{label} needs a datum.")
    if name in ("concentricity", "symmetry") and not datums:
        out.append(f"{label} needs a datum.")
    if len(datums) > 3:
        out.append("A frame holds at most three datums.")
    letters = [letter for d in datums for letter, _ in parse_datum(d)]
    if len(letters) != len(set(letters)):
        out.append("A datum is named twice in the frame.")
    if spec["diameter"] and name not in AXIS:
        out.append(f"{label} has no round tolerance zone (diameter).")
    if spec["modifier"] in ("mmc", "lmc") and name not in SIZED:
        out.append(f"{label} takes no {spec['modifier']}.")
    if group == "runout" and any(mc for d in datums for _, mc in parse_datum(d)):
        out.append(f"The datums of {label.lower()} take no (M) or (L).")
    if spec["modifier"] == "tangent_plane" and (group not in ("orientation", "profile") or spec["diameter"]):
        out.append("tangent_plane is for the orientation or profile of a flat face.")
    if spec["projected_mm"] is not None and (name not in PROJECTED or spec["projected_mm"] <= 0):
        out.append(f"{label} takes no projected zone." if name not in PROJECTED else "The projected zone needs a height above 0.")
    return out


def value_text(value_mm: float, mm_per_unit: float = 1.0) -> str:
    """A tolerance as the document writes it: 0.05 mm -> '0.05', in an inch document '0.00197'."""
    if abs(mm_per_unit - 1.0) < 1e-9:
        return f"{round(value_mm, 6):.6f}".rstrip("0").rstrip(".") or "0"
    return f"{value_mm / mm_per_unit:.5f}".rstrip("0").rstrip(".") or "0"


def symbol_frame(spec: dict, mm_per_unit: float = 1.0) -> tuple:
    """(symbol, condition symbol, value text, three datum texts) for IGtol's older calls."""
    value, condition = value_text(spec["tolerance_mm"], mm_per_unit), ""
    if spec["modifier"] in ("mmc", "lmc"):
        condition = f"<MOD-{MODIFIERS[spec['modifier']]}>"
    if spec["modifier"] and (not condition or spec["projected_mm"]):  # the (P) of a projected zone takes the condition's place
        value, condition = f"{value}<MOD-{MODIFIERS[spec['modifier']]}>", ""
    datums = ["-".join(letter + (f"<MOD-{CONDITIONS[mc]}>" if mc else "") for letter, mc in parse_datum(d))
              for d in spec["datums"]]
    return f"<IGTOL-{CHARACTERISTICS[spec['characteristic']][0]}>", condition, value, (datums + ["", "", ""])[:3]


def frame_xml(spec: dict, mm_per_unit: float = 1.0) -> str:
    """The same frame as the XML that frames of SolidWorks 2022 and later hold."""
    if spec["modifier"] in ("free_state", "tangent_plane"):
        raise SolidWorksError(f"SolidWorks draws no {spec['modifier']} in a frame on the part; put it in a drawing's frame.")

    def detail(letter, mc):
        extra = f"<DatumMaterialCondition>{XML_CONDITIONS[mc]}</DatumMaterialCondition>" if mc else ""
        return f"<DatumDetail><DatumLetter>{escape(letter)}</DatumLetter>{extra}</DatumDetail>"

    out = [f"<GtolFrame><ToleranceSymbol>GTOL-{CHARACTERISTICS[spec['characteristic']][0]}</ToleranceSymbol>",
           f"<ToleranceRangeInfo><PrimaryToleranceValue>{value_text(spec['tolerance_mm'], mm_per_unit)}</PrimaryToleranceValue>",
           f"<PrimaryRangeSymbol>{'phi' if spec['diameter'] else ''}</PrimaryRangeSymbol></ToleranceRangeInfo>"]
    if spec["projected_mm"]:
        out.append("<FeatureInfo><ProjectedToleranceZone>true</ProjectedToleranceZone><Projection>"
                   f"{value_text(spec['projected_mm'], mm_per_unit)}</Projection></FeatureInfo>")
    if spec["modifier"]:
        tag = XML_CONDITIONS[spec["modifier"][0].upper()]
        out.append(f"<MaterialCondition><{tag}>true</{tag}></MaterialCondition>")
    for i in range(3):
        parts = parse_datum(spec["datums"][i]) if i < len(spec["datums"]) else []
        inner = "".join(detail(*p) for p in parts)
        out.append(f"<DatumCompartment>{f'<Datums>{inner}</Datums>' if len(parts) > 1 else inner}</DatumCompartment>")
    return "".join(out) + "</GtolFrame>"


def _number(text, mm_per_unit: float):
    """The leading number of a frame text in mm, or None; of an inch text the round mm value it stands for, if there is one."""
    found = re.match(r"\s*(\d+(?:[.,]\d*)?|[.,]\d+)", str(text or ""))
    if not found:
        return None
    value = float(found[1].replace(",", ".")) * mm_per_unit
    if mm_per_unit != 1.0:
        for places in (1, 2, 3):
            if abs(round(value, places) - value) <= 0.51e-5 * mm_per_unit:
                return round(value, places)
    return round(value, 6)


def read_symbols(symbols, values, diameter: bool, projected=None, mm_per_unit: float = 1.0) -> dict | None:
    """A frame_spec from what IGtol's older calls give back; None for an empty frame."""
    symbols, values = [str(x or "") for x in symbols or ()], [str(x or "") for x in values or ()]
    symbols, values = (symbols + [""] * 6)[:6], (values + [""] * 5)[:5]
    name = re.sub(r"^<?I?G?GTOL-|>$", "", symbols[0])
    if not name and not values[0]:
        return None
    modifier = next((k for k, v in MODIFIERS.items() if f"<MOD-{v}>" in symbols[1] + values[0]), "")
    datums = []
    for i in range(3):
        text = values[2 + i] + (symbols[3 + i] if symbols[3 + i] not in values[2 + i] else "")
        text = text.replace("<MOD-MMC>", "(M)").replace("<MOD-LMC>", "(L)")
        if text.strip():
            datums.append(text.replace(" ", ""))
    return {"characteristic": SYMBOL_NAMES.get(name, name.lower() or "none"), "tolerance_mm": _number(values[0], mm_per_unit),
            "diameter": bool(diameter), "modifier": modifier, "datums": datums,
            "projected_mm": _number(projected, mm_per_unit) if projected else None}


def read_xml(text: str, mm_per_unit: float = 1.0) -> dict | None:
    """A frame_spec from the XML of a frame."""
    if not text:
        return None
    root = ET.fromstring(text)
    name = re.sub(r"^I?G?GTOL-", "", (root.findtext("ToleranceSymbol") or "").strip("<>"))
    datums = []
    for box in root.findall("DatumCompartment"):
        parts = []
        for d in box.iter("DatumDetail"):
            condition = d.findtext("DatumMaterialCondition") or ""
            parts.append(((d.findtext("DatumLetter") or "").strip(),
                          next((k for k, v in XML_CONDITIONS.items() if v == condition), "")))
        if any(letter for letter, _ in parts):
            datums.append(join_datum(parts))
    info = root.find("MaterialCondition")
    modifier = next((k for k, tag in (("mmc", "M"), ("lmc", "L"))
                     if info is not None and (info.findtext(XML_CONDITIONS[tag]) or "") == "true"), "")
    projected = root.findtext("FeatureInfo/Projection") if root.findtext("FeatureInfo/ProjectedToleranceZone") == "true" else None
    return {"characteristic": SYMBOL_NAMES.get(name, name.lower() or "none"),
            "tolerance_mm": _number(root.findtext("ToleranceRangeInfo/PrimaryToleranceValue"), mm_per_unit),
            "diameter": (root.findtext("ToleranceRangeInfo/PrimaryRangeSymbol") or "") == "phi", "modifier": modifier,
            "datums": datums, "projected_mm": _number(projected, mm_per_unit) if projected else None}


def same_frame(a: dict | None, b: dict | None, mm_per_unit: float = 1.0) -> bool:
    """Whether two frame specs say the same, the rounding of the document's unit aside."""
    if a is None or b is None:
        return a is b
    slack = 1e-6 if mm_per_unit == 1.0 else 1.1e-5 * mm_per_unit
    for key in ("tolerance_mm", "projected_mm"):
        x, y = a[key], b[key]
        if (x is None) != (y is None) or x is not None and abs(x - y) > slack:
            return False
    return all(a[k] == b[k] for k in ("characteristic", "diameter", "modifier", "datums"))


def frame_words(spec: dict) -> str:
    """'position dia 0.2 (M) | A | B(M) | C', for people."""
    value = "?" if spec["tolerance_mm"] is None else f"{spec['tolerance_mm']:g}"
    mark = {"mmc": " (M)", "lmc": " (L)", "free_state": " (F)", "tangent_plane": " (T)"}.get(spec["modifier"], "")
    projected = f" (P) {spec['projected_mm']:g}" if spec["projected_mm"] else ""
    return " | ".join([f"{spec['characteristic'].replace('_', ' ')} {'dia ' if spec['diameter'] else ''}{value}{mark}{projected}",
                       *spec["datums"]])


def gdt_findings(frames: list, datums: list, targets: list, basic_dimensions: int) -> list:
    """What is wrong with a set of tolerances. frames: [{name, frames: [spec], attached}], datums: [{name, label}],
    targets: [{name, label}] (their label is a datum letter and a number)."""
    out, labels, used = [], {}, set()

    def add(level, where, text):
        out.append({"level": level, "where": where, "problem": text})

    for d in datums:
        if d["label"] in labels:
            add("error", d["name"], f"Datum {d['label']} is there twice (also {labels[d['label']]}).")
        labels.setdefault(d["label"], d["name"])
    by_target = {}
    for t in targets:
        letter = re.sub(r"\d+$", "", t["label"])
        by_target[letter] = by_target.get(letter, 0) + 1
    for f in frames:
        if not f.get("attached", True):
            add("warning", f["name"], "The frame points at nothing.")
        for spec in f["frames"]:
            if spec["characteristic"] not in CHARACTERISTICS:
                add("error", f["name"], "The frame has no known symbol.")
                continue
            try:
                for text in frame_problems(spec):
                    add("error", f["name"], text)
                letters = [letter for d in spec["datums"] for letter, _ in parse_datum(d)]
            except SolidWorksError as exc:
                add("error", f["name"], str(exc))
                continue
            used.update(letters)
            for letter in letters:
                if letter not in labels and letter not in by_target:
                    add("error", f["name"], f"Datum {letter} is not on any feature.")
            if spec["characteristic"] == "position" and not basic_dimensions:
                add("warning", f["name"], "Position needs basic (boxed) dimensions to the true position; there are none here.")
            if spec["characteristic"] in ("concentricity", "symmetry"):
                add("note", f["name"], f"{spec['characteristic'].capitalize()} left ASME Y14.5 in 2018: position, profile or "
                                       "runout measures the same more easily.")
    for label, name in labels.items():
        if label not in used:
            add("note", name, f"No frame uses datum {label}.")
    for letter, count in by_target.items():
        if letter in used and count < 3 - _place(frames, letter):
            add("warning", f"{letter}1", f"Datum {letter} has {count} target(s); a primary datum needs 3 points (or an "
                                         "area), a secondary 2.")
    return out


def _place(frames: list, letter: str) -> int:
    """The highest rank (0 = primary) a datum has in any frame."""
    ranks = [i for f in frames for spec in f["frames"] for i, d in enumerate(spec["datums"]) if letter in d]
    return min(ranks, default=2)


# --- ISO 286: limits and fits ----------------------------------------------------------------

SIZES = [3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500]  # upper ends of the ranges, mm
FINE = [3, 6, 10, 14, 18, 24, 30, 40, 50, 65, 80, 100, 120, 140, 160, 180, 200, 225, 250, 280, 315, 355, 400, 450, 500]
IT = {  # standard tolerance grades, um, per range of SIZES
    1: [0.8, 1, 1, 1.2, 1.5, 1.5, 2, 2.5, 3.5, 4.5, 6, 7, 8], 2: [1.2, 1.5, 1.5, 2, 2.5, 2.5, 3, 4, 5, 7, 8, 9, 10],
    3: [2, 2.5, 2.5, 3, 4, 4, 5, 6, 8, 10, 12, 13, 15], 4: [3, 4, 4, 5, 6, 7, 8, 10, 12, 14, 16, 18, 20],
    5: [4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27], 6: [6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40],
    7: [10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63], 8: [14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97],
    9: [25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155],
    10: [40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250],
    11: [60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400],
    12: [100, 120, 150, 180, 210, 250, 300, 350, 400, 460, 520, 570, 630],
    13: [140, 180, 220, 270, 330, 390, 460, 540, 630, 720, 810, 890, 970],
    14: [250, 300, 360, 430, 520, 620, 740, 870, 1000, 1150, 1300, 1400, 1550],
    15: [400, 480, 580, 700, 840, 1000, 1200, 1400, 1600, 1850, 2100, 2300, 2500],
    16: [600, 750, 900, 1100, 1300, 1600, 1900, 2200, 2500, 2900, 3200, 3600, 4000]}
# fundamental deviation of shafts, um, per range of FINE: upper deviation (negative) for a..h, lower for k..u
ABOVE = {"a": [270, 270, 280, 290, 290, 300, 300, 310, 320, 340, 360, 380, 410, 460, 520, 580, 660, 740, 820, 920, 1050,
               1200, 1350, 1500, 1650],
         "b": [140, 140, 150, 150, 150, 160, 160, 170, 180, 190, 200, 220, 240, 260, 280, 310, 340, 380, 420, 480, 540,
               600, 680, 760, 840],
         "c": [60, 70, 80, 95, 95, 110, 110, 120, 130, 140, 150, 170, 180, 200, 210, 230, 240, 260, 280, 300, 330, 360,
               400, 440, 480],
         "d": [20, 30, 40, 50, 50, 65, 65, 80, 80, 100, 100, 120, 120, 145, 145, 145, 170, 170, 170, 190, 190, 210, 210,
               230, 230],
         "e": [14, 20, 25, 32, 32, 40, 40, 50, 50, 60, 60, 72, 72, 85, 85, 85, 100, 100, 100, 110, 110, 125, 125, 135, 135],
         "f": [6, 10, 13, 16, 16, 20, 20, 25, 25, 30, 30, 36, 36, 43, 43, 43, 50, 50, 50, 56, 56, 62, 62, 68, 68],
         "g": [2, 4, 5, 6, 6, 7, 7, 9, 9, 10, 10, 12, 12, 14, 14, 14, 15, 15, 15, 17, 17, 18, 18, 20, 20],
         "h": [0] * 25}
BELOW = {"k": [0, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 5, 5],
         "m": [2, 4, 6, 7, 7, 8, 8, 9, 9, 11, 11, 13, 13, 15, 15, 15, 17, 17, 17, 20, 20, 21, 21, 23, 23],
         "n": [4, 8, 10, 12, 12, 15, 15, 17, 17, 20, 20, 23, 23, 27, 27, 27, 31, 31, 31, 34, 34, 37, 37, 40, 40],
         "p": [6, 12, 15, 18, 18, 22, 22, 26, 26, 32, 32, 37, 37, 43, 43, 43, 50, 50, 50, 56, 56, 62, 62, 68, 68],
         "r": [10, 15, 19, 23, 23, 28, 28, 34, 34, 41, 43, 51, 54, 63, 65, 68, 77, 80, 84, 94, 98, 108, 114, 126, 132],
         "s": [14, 19, 23, 28, 28, 35, 35, 43, 43, 53, 59, 71, 79, 92, 100, 108, 122, 130, 140, 158, 170, 190, 208, 232, 252],
         "t": [None, None, None, None, None, None, 41, 48, 54, 66, 75, 91, 104, 122, 134, 146, 166, 180, 196, 218, 240, 268,
               294, 330, 360],
         "u": [18, 23, 28, 33, 33, 41, 48, 60, 70, 87, 102, 124, 144, 170, 190, 210, 236, 258, 284, 315, 350, 390, 435, 490,
               540]}
# no rule gives these: the lower deviation of j shafts and the upper one of J holes, um, per range of SIZES
J_SHAFT = {5: [-2, -2, -2, -3, -4, -5, -7, -9, -11, -13, -16, -18, -20], 6: [-2, -2, -2, -3, -4, -5, -7, -9, -11, -13, -16, -18, -20],
           7: [-4, -4, -5, -6, -8, -10, -12, -15, -18, -21, -26, -28, -32]}
J_HOLE = {6: [2, 5, 5, 6, 8, 10, 13, 16, 18, 22, 25, 29, 33], 7: [4, 6, 8, 10, 12, 14, 18, 22, 26, 30, 36, 39, 43],
          8: [6, 10, 12, 15, 20, 24, 28, 34, 41, 47, 55, 60, 66]}
ZONE = re.compile(r"([A-Za-z]{1,2})(\d{1,2})")


def zone(size_mm: float, code: str) -> tuple:
    """(lower, upper) deviation in um of an ISO 286 zone such as 'H7' (hole) or 'g6' (shaft)."""
    found = ZONE.fullmatch(str(code).strip())
    if not found or found[1] != found[1].upper() and found[1] != found[1].lower():
        raise SolidWorksError(f"'{code}' is no ISO tolerance zone: a letter and a grade, such as 'H7' (hole) or 'g6' (shaft).")
    if not 0 < size_mm <= 500:
        raise SolidWorksError("The ISO 286 table here goes from above 0 to 500 mm.")
    letter, grade, hole = found[1].lower(), int(found[2]), found[1].isupper()
    if grade not in IT:
        raise SolidWorksError(f"The grade must lie between {min(IT)} and {max(IT)}.")
    wide, fine = bisect.bisect_left(SIZES, size_mm), bisect.bisect_left(FINE, size_mm)
    width = IT[grade][wide]
    if letter == "js":
        return -width / 2, width / 2
    if letter in ABOVE:
        if letter in "ab" and size_mm <= 1:
            raise SolidWorksError(f"ISO 286 gives no '{code}' up to 1 mm.")
        gap = ABOVE[letter][fine]
        return (gap, gap + width) if hole else (-gap - width, -gap)
    if letter == "j":
        table = J_HOLE if hole else J_SHAFT
        if grade not in table:
            raise SolidWorksError(f"ISO 286 gives {'J6, J7 and J8' if hole else 'j5, j6 and j7'} only; js goes with every grade.")
        edge = table[grade][wide]
        return (edge - width, edge) if hole else (edge, edge + width)
    if letter not in BELOW:
        raise SolidWorksError(f"The letter of '{code}' is not in the table here: a to h, j, js, k, m, n, p, r, s, t, u.")
    edge = BELOW[letter][fine]
    if edge is None:
        raise SolidWorksError(f"ISO 286 gives no '{code}' up to 24 mm; take u.")
    if not hole:
        if letter == "k" and not 4 <= grade <= 7:
            edge = 0
        return edge, edge + width
    if letter == "k" and grade > 8 and size_mm > 3:
        raise SolidWorksError("ISO 286 gives no K hole above grade 8.")
    if letter == "n" and grade > 8:
        return (-4 - width, -4) if size_mm <= 3 else (-width, 0)
    # a hole gets the shaft's deviation mirrored, for the finer grades moved up by the difference of two grades
    shift = 0
    if size_mm > 3 and 3 <= grade <= (8 if letter in "kmn" else 7):
        shift = width - IT[grade - 1][wide]
    if code == "M6" and 250 < size_mm <= 315:
        shift += 2  # the one exception in the standard
    upper = -edge + shift
    return upper - width, upper


def iso_fit(size_mm: float, hole: str | None = "H7", shaft: str | None = None) -> dict:
    """Limits of an ISO 286 hole and shaft, and how loose or tight they go together."""
    if not hole and not shaft:
        raise SolidWorksError("Give a hole zone ('H7'), a shaft zone ('g6') or both.")
    out = {"ok": True, "size_mm": size_mm}
    limits = {}
    for what, code in (("hole", hole), ("shaft", shaft)):
        if not code:
            continue
        code = str(code).strip()
        if code[:1].isupper() != (what == "hole"):
            raise SolidWorksError(f"{what} takes a {'capital' if what == 'hole' else 'small'} letter ({'H7' if what == 'hole' else 'g6'}).")
        low, high = zone(size_mm, code)
        limits[what] = (low, high)
        out[what] = {"zone": code, "upper_um": round(high, 2), "lower_um": round(low, 2),
                     "max_mm": round(size_mm + high / 1000, 5), "min_mm": round(size_mm + low / 1000, 5)}
    if len(limits) == 2:
        loose = (limits["hole"][1] - limits["shaft"][0]) / 1000
        tight = (limits["hole"][0] - limits["shaft"][1]) / 1000
        out["fit"] = "clearance" if tight >= 0 else "interference" if loose <= 0 else "transition"
        out["max_clearance_mm"], out["min_clearance_mm"] = round(loose, 5), round(tight, 5)
        if tight < 0:
            out["max_interference_mm"] = round(-tight, 5)
    return out


# --- ISO 2768: general tolerances ------------------------------------------------------------

LINEAR = ([3, 6, 30, 120, 400, 1000, 2000, 4000], {
    "f": [0.05, 0.05, 0.1, 0.15, 0.2, 0.3, 0.5, None], "m": [0.1, 0.1, 0.2, 0.3, 0.5, 0.8, 1.2, 2],
    "c": [0.2, 0.3, 0.5, 0.8, 1.2, 2, 3, 4], "v": [None, 0.5, 1, 1.5, 2.5, 4, 6, 8]})
EDGES = ([3, 6, math.inf], {"f": [0.2, 0.5, 1], "m": [0.2, 0.5, 1], "c": [0.4, 1, 2], "v": [0.4, 1, 2]})
ANGLES = ([10, 50, 120, 400, math.inf], {  # degrees, by the length of the shorter leg
    "f": [1, 1 / 2, 1 / 3, 1 / 6, 1 / 12], "m": [1, 1 / 2, 1 / 3, 1 / 6, 1 / 12],
    "c": [1.5, 1, 1 / 2, 1 / 4, 1 / 6], "v": [3, 2, 1, 1 / 2, 1 / 3]})
FLAT = ([10, 30, 100, 300, 1000, 3000], {"H": [0.02, 0.05, 0.1, 0.2, 0.3, 0.4], "K": [0.05, 0.1, 0.2, 0.4, 0.6, 0.8],
                                         "L": [0.1, 0.2, 0.4, 0.8, 1.2, 1.6]})
SQUARE = ([100, 300, 1000, 3000], {"H": [0.2, 0.3, 0.4, 0.5], "K": [0.4, 0.6, 0.8, 1], "L": [0.6, 1, 1.5, 2]})
SYMMETRIC = ([100, 300, 1000, 3000], {"H": [0.5] * 4, "K": [0.6, 0.6, 0.8, 1], "L": [0.6, 1, 1.5, 2]})
RUNOUT = {"H": 0.1, "K": 0.2, "L": 0.5}


def split_class(text: str) -> tuple:
    """'mK' -> ('m', 'K'); 'm' -> ('m', None); also written 'ISO 2768-mK'."""
    found = re.fullmatch(r"(?:ISO\s*2768\s*-?\s*)?([fmcv])([HKL])?", str(text).strip())
    if not found:
        raise SolidWorksError("The class is f, m, c or v (sizes), with H, K or L after it for geometry: 'm' or 'mK'.")
    return found[1], found[2]


def general_tolerance(size_mm: float, tolerance_class: str = "mK") -> dict:
    """What ISO 2768 allows a size without a tolerance of its own."""
    fine, geometry = split_class(tolerance_class)
    if not 0.5 <= size_mm <= 4000:
        raise SolidWorksError("ISO 2768 goes from 0.5 to 4000 mm; a smaller size needs a tolerance of its own.")

    def look(table, key):
        rows = table[1][key]
        i = bisect.bisect_left(table[0], size_mm)
        return rows[i] if i < len(rows) else None

    linear, angle = look(LINEAR, fine), look(ANGLES, fine)
    out = {"ok": True, "size_mm": size_mm, "class": fine + (geometry or ""), "linear_plus_minus_mm": linear,
           "radius_or_chamfer_plus_minus_mm": look(EDGES, fine), "angle_plus_minus_deg": round(angle, 4)}
    if linear is None:
        out["note"] = f"Class {fine} gives no linear tolerance at {size_mm:g} mm: put one on the dimension."
    if geometry:
        out.update(flatness_mm=look(FLAT, geometry), straightness_mm=look(FLAT, geometry),
                   perpendicularity_mm=look(SQUARE, geometry), symmetry_mm=look(SYMMETRIC, geometry),
                   runout_mm=RUNOUT[geometry])
        out["about"] = "ISO 2768-2 (H, K, L) was withdrawn in 2021; ISO 22081 names one general profile tolerance instead."
    return out


def general_note(tolerance_class: str | None = None, linear_mm: float | None = None, angle_deg: float | None = None,
                 profile_mm: float | None = None, datums=None) -> str:
    """The text of a general tolerance note: a class of ISO 2768, or values of one's own (as ISO 22081 has it)."""
    own = [v for v in (linear_mm, angle_deg, profile_mm) if v is not None]
    if (tolerance_class is None) == (not own):
        raise SolidWorksError("Give tolerance_class ('mK'), or linear_mm, angle_deg and profile_mm of your own; not both.")
    if any(v <= 0 for v in own):
        raise SolidWorksError("The tolerances must be above 0.")
    if datums and profile_mm is None:
        raise SolidWorksError("datums go with profile_mm.")
    if tolerance_class is not None:
        fine, geometry = split_class(tolerance_class)
        return f"GENERAL TOLERANCES ISO 2768-{fine}{geometry or ''}"
    lines = ["GENERAL TOLERANCES" + (" ISO 22081" if profile_mm is not None else "")]
    if linear_mm is not None:
        lines.append(f"LINEAR SIZES \u00b1{value_text(linear_mm)}")
    if angle_deg is not None:
        lines.append(f"ANGULAR SIZES \u00b1{value_text(angle_deg)}\u00b0")
    if profile_mm is not None:
        lines.append(" | ".join([f"<IGTOL-SPROF> {value_text(profile_mm)}", *(join_datum(parse_datum(d)) for d in datums or [])]))
    return "\n".join(lines)


# --- stack-ups -------------------------------------------------------------------------------

def tolerance_stack(links: list, min_gap_mm: float | None = None, max_gap_mm: float | None = None) -> dict:
    """The gap at the end of a chain of sizes: worst case and statistical (root sum of squares)."""
    if not links:
        raise SolidWorksError("Give the chain as [{'name': 'housing', 'size_mm': 50, 'plus': 0.1, 'minus': 0.1}, "
                              "{'name': 'bearing', 'size_mm': -12, 'plus': 0, 'minus': 0.05}]; sizes that close the gap are negative.")
    nominal = low = high = middle = square = 0.0
    rows = []
    for i, link in enumerate(links, 1):
        unknown = set(link) - {"name", "size_mm", "plus", "minus", "times"}
        if unknown or "size_mm" not in link or "plus" not in link:
            raise SolidWorksError(f"Link {i} needs size_mm and plus; minus, name and times may follow"
                                  + (f" (not {', '.join(sorted(unknown))})." if unknown else "."))
        size, plus, times = float(link["size_mm"]), float(link["plus"]), int(link.get("times", 1))
        minus = -abs(plus) if link.get("minus") is None else -abs(float(link["minus"])) if plus >= 0 else float(link["minus"])
        if minus > plus or times < 1:
            raise SolidWorksError(f"Link {i}: the lower deviation {minus:g} lies above the upper {plus:g}." if times >= 1
                                  else f"Link {i}: times must be 1 or more.")
        sign, big = (-1 if size < 0 else 1), abs(size)
        ends = sorted((sign * (big + minus), sign * (big + plus)))
        half = (plus - minus) / 2
        nominal, low, high = nominal + times * size, low + times * ends[0], high + times * ends[1]
        middle, square = middle + times * sum(ends) / 2, square + times * half ** 2
        rows.append({"name": link.get("name", f"link {i}"), "size_mm": size, "times": times, "half": half})
    spread = math.sqrt(square)
    out = {"ok": True, "nominal_gap_mm": round(nominal, 5), "worst_case_mm": [round(low, 5), round(high, 5)],
           "statistical_mm": [round(middle - spread, 5), round(middle + spread, 5)], "middle_mm": round(middle, 5),
           "worst_case_plus_minus_mm": round((high - low) / 2, 5), "statistical_plus_minus_mm": round(spread, 5),
           "links": [{"name": r["name"], "size_mm": r["size_mm"], **({"times": r["times"]} if r["times"] > 1 else {}),
                      "share_percent": round(100 * r["times"] * r["half"] ** 2 / square, 1) if square else 0.0} for r in rows]}
    if min_gap_mm is not None or max_gap_mm is not None:
        floor, roof = (-math.inf if min_gap_mm is None else min_gap_mm), (math.inf if max_gap_mm is None else max_gap_mm)
        if floor > roof:
            raise SolidWorksError("min_gap_mm lies above max_gap_mm.")
        out["worst_case_holds"] = low >= floor - 1e-9 and high <= roof + 1e-9
        out["statistical_holds"] = middle - spread >= floor - 1e-9 and middle + spread <= roof + 1e-9
        if spread:  # each tolerance taken as three sigma, centred
            def below(x):
                return 0.0 if x == -math.inf else 1.0 if x == math.inf else 0.5 * (1 + math.erf((x - middle) / (spread / 3) / math.sqrt(2)))
            out["expected_rejects_percent"] = round(100 * (below(floor) + 1 - below(roof)), 4)
    out["about"] = "Statistical: every size normally spread, centred, its tolerance being three standard deviations."
    return out


# --- position --------------------------------------------------------------------------------

def position_tolerance(pin_max_mm: float, hole_min_mm: float | None = None, tolerance_mm: float | None = None,
                       joint: str = "floating", hole_share: float = 0.5) -> dict:
    """Position tolerance for holes that pins or screws must pass, or the hole a tolerance asks for."""
    if joint not in ("floating", "fixed"):
        raise SolidWorksError("joint is 'floating' (both parts have clearance holes) or 'fixed' (the pin sits in one part).")
    if (hole_min_mm is None) == (tolerance_mm is None):
        raise SolidWorksError("Give hole_min_mm to get the tolerance, or tolerance_mm to get the hole.")
    if pin_max_mm <= 0 or not 0 < hole_share < 1:
        raise SolidWorksError("pin_max_mm must be above 0 and hole_share between 0 and 1.")
    if hole_min_mm is None:
        if tolerance_mm < 0:
            raise SolidWorksError("tolerance_mm must not be negative.")
        hole_min_mm = pin_max_mm + (tolerance_mm if joint == "floating" else 2 * tolerance_mm)
    room = hole_min_mm - pin_max_mm
    if room <= 0:
        raise SolidWorksError(f"The hole ({hole_min_mm:g}) must be larger than the pin ({pin_max_mm:g}).")
    out = {"ok": True, "joint": joint, "pin_max_mm": pin_max_mm, "hole_min_mm": round(hole_min_mm, 5), "clearance_mm": round(room, 5)}
    if joint == "floating":
        out["position_dia_mm_each_part"] = round(room, 5)
        out["about"] = "Diameter zone at MMC for the holes of every part."
    else:
        share = 0.5 if tolerance_mm is not None else hole_share
        out["clearance_hole_dia_mm"], out["fixed_hole_dia_mm"] = round(room * share, 5), round(room * (1 - share), 5)
        out["about"] = ("Diameter zones at MMC; the fixed (threaded or press-fit) hole takes a projected zone as high as the "
                        "other part is thick.")
    return out


def check_position(dx_mm: float, dy_mm: float, tolerance_mm: float, modifier: str = "", feature: str = "hole",
                   actual_size_mm: float | None = None, min_size_mm: float | None = None,
                   max_size_mm: float | None = None) -> dict:
    """Whether a measured hole or pin lies within its position tolerance, with the bonus of MMC or LMC."""
    if feature not in ("hole", "pin") or modifier not in ("", "mmc", "lmc"):
        raise SolidWorksError("feature is 'hole' or 'pin'; modifier 'mmc', 'lmc' or empty.")
    if tolerance_mm < 0:
        raise SolidWorksError("tolerance_mm must not be negative.")
    off = 2 * math.hypot(dx_mm, dy_mm)
    out = {"ok": True, "deviation_dia_mm": round(off, 5), "bonus_mm": 0.0}
    size_fine = True
    if None not in (actual_size_mm, min_size_mm, max_size_mm):
        if min_size_mm > max_size_mm:
            raise SolidWorksError("min_size_mm lies above max_size_mm.")
        size_fine = min_size_mm - 1e-9 <= actual_size_mm <= max_size_mm + 1e-9
        out["size_within_limits"] = size_fine
    if modifier:
        if None in (actual_size_mm, min_size_mm, max_size_mm):
            raise SolidWorksError(f"{modifier} needs actual_size_mm, min_size_mm and max_size_mm.")
        most = min_size_mm if feature == "hole" else max_size_mm
        least = max_size_mm if feature == "hole" else min_size_mm
        start = most if modifier == "mmc" else least
        out["bonus_mm"] = round(abs(actual_size_mm - start), 5) if size_fine else 0.0
        inward = (feature == "hole") == (modifier == "mmc")
        out["virtual_condition_mm"] = round(start - tolerance_mm if inward else start + tolerance_mm, 5)
    allowed = tolerance_mm + out["bonus_mm"]
    out["allowed_dia_mm"] = round(allowed, 5)
    out["accepted"] = bool(size_fine and off <= allowed + 1e-9)
    out["margin_mm"] = round(allowed - off, 5)
    return out
