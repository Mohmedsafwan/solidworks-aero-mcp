"""Checks: gaps in assemblies, holes that do not line up, imported bodies, skins along an edge, symmetry, two versions of a part,
machining rules, a rough cost, document standards, measured results."""

import csv
import math
import os
import re

import pythoncom
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_forms import _doubles

SWBODYCUT = 15902
MAX_PAIRS = 400
# metric twist drills in stock: 0.1 mm steps to 13 mm, half mm steps to 25 mm, whole mm above
REMOVAL_CM3_MIN = {"aluminium": 60.0, "steel": 15.0, "stainless": 8.0, "titanium": 4.0, "plastic": 90.0, "brass": 40.0}
CUT_MM_MIN = {"aluminium": 3000.0, "steel": 2500.0, "stainless": 1800.0, "titanium": 1500.0, "plastic": 4000.0, "brass": 1500.0}


def standard_drill(diameter_mm: float) -> float:
    """The nearest metric drill; pure, unit-tested."""
    step = 0.1 if diameter_mm <= 13 else 0.5 if diameter_mm <= 25 else 1.0
    return round(max(step, round(diameter_mm / step) * step), 3)


def axis_offset(p, d, q) -> tuple:
    """(distance of point q from the line through p along unit d, position along it); pure, unit-tested."""
    v = [b - a for a, b in zip(p, q)]
    along = sum(a * b for a, b in zip(v, d))
    return math.sqrt(max(0.0, sum(c * c for c in v) - along * along)), along


def judge(measured: str, low: str, high: str) -> str:
    """'yes', 'no' or '' for one line of an inspection list; pure, unit-tested."""
    try:
        value = float(str(measured).replace(",", "."))
    except ValueError:
        return ""
    if low in ("", None) and high in ("", None):
        return ""
    return "yes" if (low in ("", None) or value >= float(low) - 1e-9) and (high in ("", None) or value <= float(high) + 1e-9) else "no"


def rough_cost(process: str, part_cm3: float, stock_cm3: float, density_g_cm3: float, price_per_kg: float, rate_per_hour: float,
               removal_cm3_min: float, surface_cm2: float, setups: int, setup_min: float, quantity: int, cut_mm: float = 0.0,
               cut_mm_min: float = 3000.0, bends: int = 0, holes: int = 0, finishing_cm2_min: float = 40.0) -> dict:
    """Material and machine time of one part, with the setups shared over the batch; pure, unit-tested."""
    minutes = {}
    if process == "sheet":
        minutes["cutting"] = cut_mm / cut_mm_min + 0.05 * holes
        minutes["bending"] = 0.5 * bends
    else:
        minutes["roughing"] = max(0.0, stock_cm3 - part_cm3) / removal_cm3_min
        minutes["finishing"] = surface_cm2 / finishing_cm2_min
        minutes["holes"] = 0.3 * holes
    minutes["setups"] = setups * setup_min / quantity
    material = stock_cm3 * density_g_cm3 / 1000 * price_per_kg
    machine = sum(minutes.values()) / 60 * rate_per_hour
    return {"material": round(material, 2), "machine": round(machine, 2), "each": round(material + machine, 2),
            "batch": round((material + machine) * quantity, 2), "minutes": {k: round(v, 2) for k, v in minutes.items()}}


class CheckTools:
    # --- assemblies -----------------------------------------------------------------

    def _leaves(self) -> list:
        """The parts of the assembly at every level that are there and shown."""
        asm = self._require_assembly()
        out = [binding.wrap(c, self._mod.IComponent2) for c in asm.GetComponents(False) or ()]
        return [c for c in out if not c.IsSuppressed() and not c.IsHidden(True) and c.GetPathName().lower().endswith(".sldprt")]

    def check_clearance(self, limit_mm: float = 1.0, components: list | None = None) -> dict:
        if limit_mm <= 0:
            raise SolidWorksError("limit_mm must be above 0.")
        leaves = self._leaves()
        want = {c.Name2 for c in leaves}
        if components:
            asm = self._require_assembly()
            tops = [self._component_by_name(asm, n).Name2 for n in components]
            want = {c.Name2 for c in leaves if any(c.Name2 == t or c.Name2.startswith(t + "/") for t in tops)}
        boxes = {c.Name2: self._component_box(c) for c in leaves}
        pairs = []
        for i, a in enumerate(leaves):
            for b in leaves[i + 1:]:
                if a.Name2 not in want and b.Name2 not in want:
                    continue
                x, y = boxes[a.Name2], boxes[b.Name2]
                if x and y and all(x["min_mm"][k] <= y["max_mm"][k] + limit_mm and y["min_mm"][k] <= x["max_mm"][k] + limit_mm for k in range(3)):
                    pairs.append((a, b))
        if len(pairs) > MAX_PAIRS:
            raise SolidWorksError(f"{len(pairs)} pairs lie near one another: name the components to check, or a smaller limit_mm.")
        close, touching = [], []
        for a, b in pairs:
            d, p, q = self._model.ClosestDistance(a, b)
            if d < 0 or m_to_mm(d) >= limit_mm:
                continue
            entry = {"components": [a.Name2, b.Name2], "gap_mm": round(m_to_mm(d), 4), "at_mm": [round(m_to_mm(c), 3) for c in p]}
            (touching if m_to_mm(d) < 1e-4 else close).append(entry)
        close.sort(key=lambda e: e["gap_mm"])
        return {"ok": True, "clear": not close, "limit_mm": limit_mm, "pairs_looked_at": len(pairs), "too_close": close,
                "touching": [e["components"] for e in touching], **({"note": "Touching parts may also overlap: check_interference."} if touching else {})}

    def _round_holes(self, body, matrix=None) -> list:
        """Every hole wall of a body as one entry per axis and radius: point, unit axis, radius, length (metres)."""
        found = []
        for raw in body.GetFaces() or ():
            face = binding.wrap(raw, self._mod.IFace2)
            surface = binding.wrap(face.GetSurface(), self._mod.ISurface)
            if not surface.IsCylinder():
                continue
            c = surface.CylinderParams
            centre, axis, radius = list(c[:3]), list(c[3:6]), c[6]
            edges = [binding.wrap(e, self._mod.IEdge) for e in face.GetEdges() or ()]
            points = [p for e in edges for p in self._edge_ends(e)]
            if not points:
                continue
            spot = face.GetClosestPointOn(*points[0])[:3]
            normal = self._outward(face, spot)
            away = [a - b for a, b in zip(spot, centre)]
            k = sum(a * b for a, b in zip(away, axis))
            if sum((v - k * u) * n for v, u, n in zip(away, axis, normal)) > 0:
                continue  # a shaft
            along = [axis_offset(centre, axis, p)[1] for p in points]
            angle = face.GetArea() / (radius * max(1e-12, max(along) - min(along)))
            if matrix:
                centre, axis = matrix(centre, True), matrix(axis, False)
            for h in found:
                if abs(h["radius"] - radius) < 1e-7 and axis_offset(h["centre"], h["axis"], centre)[0] < 1e-7 and \
                        abs(sum(a * b for a, b in zip(h["axis"], axis))) > 0.999999:
                    side = 1 if sum(a * b for a, b in zip(h["axis"], axis)) > 0 else -1
                    shift = axis_offset(h["centre"], h["axis"], centre)[1]
                    span = sorted(shift + side * a for a in (min(along), max(along)))
                    h["angle"] += angle
                    h["span"] = [min(h["span"][0], span[0]), max(h["span"][1], span[1])]
                    break
            else:
                found.append({"centre": centre, "axis": axis, "radius": radius, "span": [min(along), max(along)], "angle": angle})
        return [h for h in found if h["angle"] > 1.9 * math.pi]  # all round, a corner radius is not

    def _edge_ends(self, edge) -> list:
        """Three points of an edge, metres."""
        p = binding.wrap(edge.GetCurveParams3(), self._mod.ICurveParamData)
        lo, hi = p.UMinValue, p.UMaxValue
        return [list(edge.Evaluate2(lo + (hi - lo) * k, 0)[:3]) for k in (0.0, 0.5, 1.0)]

    @staticmethod
    def _key(p) -> tuple:
        """A point (metres) as whole micrometres, to find it again."""
        return tuple(round(c * 1e6) for c in p)

    def _outward(self, face, at) -> list:
        """The unit normal of a face at a point of it (metres), out of the material."""
        n = binding.wrap(face.GetSurface(), self._mod.ISurface).EvaluateAtPoint(*at)
        if n is None:
            raise SolidWorksError("SolidWorks gives no normal there.")
        s = -1.0 if face.FaceInSurfaceSense() else 1.0
        return [s * c for c in n[:3]]

    def check_hole_alignment(self, limit_mm: float = 1.0, components: list | None = None) -> dict:
        leaves = self._leaves()
        if components:
            asm = self._require_assembly()
            tops = [self._component_by_name(asm, n).Name2 for n in components]
            leaves = [c for c in leaves if any(c.Name2 == t or c.Name2.startswith(t + "/") for t in tops)]
        holes = []
        for c in leaves:
            m = list(binding.wrap(c.Transform2, self._mod.IMathTransform).ArrayData)

            def place(v, point, m=m):
                return [sum(v[r] * m[3 * r + k] for r in range(3)) * (m[12] if point else 1.0) + (m[9 + k] if point else 0.0) for k in range(3)]
            for body in c.GetBodies3(0, pythoncom.Missing)[0] or ():
                holes += [{**h, "component": c.Name2} for h in self._round_holes(binding.wrap(body, self._mod.IBody2), place)]
        aligned, off = 0, []
        for i, a in enumerate(holes):
            for b in holes[i + 1:]:
                if a["component"] == b["component"] or abs(sum(x * y for x, y in zip(a["axis"], b["axis"]))) < math.cos(math.radians(5)):
                    continue
                side = 1 if sum(x * y for x, y in zip(a["axis"], b["axis"])) > 0 else -1
                middle = [c + d * sum(b["span"]) / 2 for c, d in zip(b["centre"], b["axis"])]
                gap, along = axis_offset(a["centre"], a["axis"], middle)
                half = (b["span"][1] - b["span"][0]) / 2
                apart = max(a["span"][0] - (along + half), (along - half) - a["span"][1])
                if m_to_mm(apart) > 5.0 or m_to_mm(gap) > max(limit_mm, 0.0):
                    continue  # not one bolt's holes
                tilt = math.degrees(math.acos(min(1.0, side * sum(x * y for x, y in zip(a["axis"], b["axis"])))))
                if m_to_mm(gap) < 1e-3 and tilt < 0.01:
                    aligned += 1
                    continue
                off.append({"components": [a["component"], b["component"]], "diameters_mm": [round(m_to_mm(2 * h["radius"]), 3) for h in (a, b)],
                            "offset_mm": round(m_to_mm(gap), 4), **({"tilt_deg": round(tilt, 3)} if tilt >= 0.01 else {}),
                            "at_mm": [round(m_to_mm(c), 3) for c in middle]})
        off.sort(key=lambda e: -e["offset_mm"])
        return {"ok": True, "holes": len(holes), "aligned_pairs": aligned, "misaligned": off, "looked_within_mm": limit_mm}

    # --- one part -------------------------------------------------------------------

    def repair_import(self, path: str | None = None) -> dict:
        if path is not None:  # open_part turns away a file that brings in surfaces only: this is what mends one
            abs_path, imported = self._native_or_neutral(path, "sldprt", "a part")
            if not imported:
                raise SolidWorksError("path is a STEP, IGES or Parasolid file; open a .sldprt with open_part.")
            self._model = self._import_document(self._ensure(), abs_path, 1)
        part, model = self._require_part(), self._model

        def state():
            solids, sheets = self._all_bodies("solid"), self._all_bodies("surface")
            faults = sum(binding.wrap(b.Check3, self._mod.IFaultEntity).Count if b.Check3 is not None else 0 for b in solids + sheets)
            return {"solids": len(solids), "surface_bodies": len(sheets), "faults": faults}
        before = state()
        if not before["solids"] and not before["surface_bodies"]:
            raise SolidWorksError("The part has no bodies.")
        code = part.ImportDiagnosis(True, False, True, 0)
        model.ForceRebuild3(False)
        after = state()
        if code < 0:
            raise SolidWorksError("Import Diagnostics works on an imported body that has no features after it yet.")
        return {"ok": True, "before": before, "after": after, "changed": before != after, "title": model.GetTitle(),
                "healthy": after["faults"] == 0 and after["surface_bodies"] == 0}

    def edge_deviation(self, point_mm: list | None = None, limit_deg: float = 10.0, points: int = 9) -> dict:
        """The angle between the faces on both sides of an edge: 0 is a smooth joint."""
        self._require_part()
        edges = [self._near("edge", point_mm)] if point_mm is not None else \
            [binding.wrap(e, self._mod.IEdge) for b in self._all_bodies() for e in b.GetEdges() or ()]
        if not 2 <= points <= 100:
            raise SolidWorksError("points must lie between 2 and 100.")
        rows, smooth, sharp = [], 0, 0
        for e in edges:
            pair = [binding.wrap(f, self._mod.IFace2) for f in e.GetTwoAdjacentFaces2() or () if f is not None]
            if len(pair) != 2:
                if point_mm is not None:
                    raise SolidWorksError("That edge has a face on one side only.")
                continue
            p = binding.wrap(e.GetCurveParams3(), self._mod.ICurveParamData)
            angles, at = [], []
            for k in range(points):
                spot = list(e.Evaluate2(p.UMinValue + (p.UMaxValue - p.UMinValue) * k / (points - 1), 0)[:3])
                n, m = (self._outward(f, spot) for f in pair)
                angles.append(math.degrees(math.atan2(math.hypot(n[1] * m[2] - n[2] * m[1], n[2] * m[0] - n[0] * m[2], n[0] * m[1] - n[1] * m[0]),
                                                      sum(a * b for a, b in zip(n, m)))))
                at.append(spot)
            worst = max(range(points), key=lambda k: angles[k])
            if point_mm is None and max(angles) < 0.01:
                smooth += 1
                continue
            if point_mm is None and max(angles) > limit_deg:
                sharp += 1
                continue
            rows.append({"max_deg": round(angles[worst], 4), "min_deg": round(min(angles), 4), "mean_deg": round(sum(angles) / points, 4),
                         "worst_at_mm": [round(m_to_mm(c), 3) for c in at[worst]]})
        rows.sort(key=lambda r: -r["max_deg"])
        if point_mm is not None:
            return {"ok": True, **rows[0], "smooth": rows[0]["max_deg"] < 0.1}
        return {"ok": True, "edges": len(edges), "smooth": smooth, "real_corners": sharp, "nearly_smooth": rows[:50], "limit_deg": limit_deg}

    def _leftover(self, a, b) -> float:
        """Volume of body a that is not in body b (mm3); neither changes."""
        res = binding.wrap(a.Copy(), self._mod.IBody2).Operations2(SWBODYCUT, binding.wrap(b.Copy(), self._mod.IBody2))
        pieces, code = res if isinstance(res, tuple) else (res, 0)
        if code in (5, 1067):  # they do not meet
            return a.GetMassProperties(1.0)[3] * 1e9
        if code not in (0, 545):  # 545: one and the same shape
            raise SolidWorksError(f"SolidWorks could not compare the bodies (code {code}).")
        return sum(binding.wrap(p, self._mod.IBody2).GetMassProperties(1.0)[3] for p in pieces or ()) * 1e9

    def check_symmetry(self, plane: str = "right", offset_mm: float = 0.0, tolerance_mm3: float = 0.01) -> dict:
        axis = {"right": 0, "top": 1, "front": 2}.get(plane.lower())
        if axis is None:
            raise SolidWorksError("plane is right (left against right), top or front.")
        self._require_part()
        bodies = self._all_bodies("solid")
        if not bodies:
            raise SolidWorksError("The part has no solid body.")
        turn, move = [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0], [0.0, 0.0, 0.0]
        turn[4 * axis], move[axis] = -1.0, 2 * mm_to_m(offset_mm)
        mu = binding.wrap(self._ensure().GetMathUtility(), self._mod.IMathUtility)
        mirror = mu.CreateTransform(_doubles([*turn, *move, 1.0, 0, 0, 0]))
        images = []
        for b in bodies:
            c = binding.wrap(b.Copy(), self._mod.IBody2)
            if not c.ApplyTransform(mirror):
                raise SolidWorksError("SolidWorks could not mirror the body.")
            images.append(c)
        rows = []
        for b in bodies:
            volume = b.GetMassProperties(1.0)[3] * 1e9
            left = min(self._leftover(b, i) for i in images)
            rows.append({"body": b.Name, "volume_mm3": round(volume, 3), "without_twin_mm3": round(left, 4), "symmetric": left <= tolerance_mm3})
        return {"ok": True, "symmetric": all(r["symmetric"] for r in rows), "plane": plane, "offset_mm": offset_mm, "bodies": rows}

    def compare_parts(self, other: str) -> dict:
        """What differs between the active part and another file (its older issue)."""
        self._require_part()
        model, target = self._model, os.path.abspath(other)
        if not os.path.isfile(target):
            raise SolidWorksError(f"No file {target}.")
        if os.path.normcase(target) == os.path.normcase(model.GetPathName()):
            raise SolidWorksError("That is the part itself.")
        title = model.GetPathName() or model.GetTitle()
        here, was_open = self._part_facts(), self._sw.GetOpenDocumentByName(target) is not None
        if not target.lower().endswith(".sldprt"):
            raise SolidWorksError("other must be a .sldprt file; open an import and save_part it first.")
        res = self._sw.OpenDoc6(target, 1, 1 | 2, "", 0, 0)
        doc = binding.wrap(res[0] if isinstance(res, tuple) else res, self._mod.IModelDoc2)
        if doc is None:
            raise SolidWorksError(f"SolidWorks could not open {target}.")
        try:
            self._model = doc
            there = self._part_facts()
            gone = added = None
            if len(here["bodies"]) == len(there["bodies"]) == 1:
                a, b = here["bodies"][0], there["bodies"][0]
                added, gone = self._leftover(a, b), self._leftover(b, a)
            there["bodies"] = len(there["bodies"])  # lets go of them before the file closes
            a = b = None
        finally:
            self._model, doc = model, None
            if not was_open:
                self._sw.CloseDoc(target)
            self._sw.ActivateDoc3(title, False, 1, 0)
        out = {"ok": True, "other": target, "volume_mm3": {"here": here["volume"], "there": there["volume"]}}
        if added is not None:
            out["shape"] = {"same": added + gone < 0.01, "only_here_mm3": round(added, 3), "only_there_mm3": round(gone, 3)}
        else:
            out["shape"] = {"bodies_here": len(here["bodies"]), "bodies_there": there["bodies"]}
        for part in ("features", "dimensions", "properties"):
            a, b = here[part], there[part]
            diff = {"only_here": [k for k in a if k not in b], "only_there": [k for k in b if k not in a],
                    "changed": [{"name": k, "here": a[k], "there": b[k]} for k in a if k in b and a[k] != b[k]]}
            if any(diff.values()):
                out[part] = diff
        if here["material"] != there["material"]:
            out["material"] = {"here": here["material"], "there": there["material"]}
        out["same"] = not any(k in out for k in ("features", "dimensions", "properties", "material")) and out["shape"].get("same", False)
        return out

    def _part_facts(self) -> dict:
        part = binding.wrap(self._model, self._mod.IPartDoc)
        bodies = self._all_bodies("solid")
        dims = {}
        for f in self._iter_features():
            for d in self._dimension_entries(f):
                dims[re.sub(r"@[^@]*\.(part|sldprt)$", "", d["name"], flags=re.I)] = d["value"]
        cfg = binding.wrap(self._model.GetActiveConfiguration(), self._mod.IConfiguration).Name
        props = {k: v["resolved"] for k, v in self.get_custom_properties()["properties"].items()}
        return {"bodies": bodies, "volume": round(sum(b.GetMassProperties(1.0)[3] for b in bodies) * 1e9, 3), "dimensions": dims,
                "features": {f.Name: f.GetTypeName2() for f in self._history()}, "properties": props, "material": part.GetMaterialPropertyName2(cfg, "")[0]}

    # --- making it ------------------------------------------------------------------

    def _concave(self, edge, faces, step: float = 2e-5) -> bool:
        """Does the material fill more than half round this edge, as in the corner of a pocket?"""
        a, spot, b = self._edge_ends(edge)
        along = [y - x for x, y in zip(a, b)]
        if math.hypot(*along) < 1e-9:  # a closed edge
            p = binding.wrap(edge.GetCurveParams3(), self._mod.ICurveParamData)
            q = edge.Evaluate2(p.UMinValue + (p.UMaxValue - p.UMinValue) * 0.501, 0)[:3]
            along = [y - x for x, y in zip(spot, q)]
        n, m = (self._outward(f, spot) for f in faces)
        t = [n[1] * along[2] - n[2] * along[1], n[2] * along[0] - n[0] * along[2], n[0] * along[1] - n[1] * along[0]]
        size = math.hypot(*t) or 1.0
        t = [c / size for c in t]

        def off(sign):
            p = [c + sign * step * d for c, d in zip(spot, t)]
            return math.dist(p, list(faces[0].GetClosestPointOn(*p))[:3])
        inward = t if off(1) < off(-1) else [-c for c in t]
        return sum(x * y for x, y in zip(inward, m)) > 1e-6

    def check_machining(self, min_corner_radius_mm: float = 1.5, max_depth_ratio: float = 5.0, max_pocket_ratio: float = 4.0,
                        smallest_hole_mm: float = 1.0) -> dict:
        self._require_part()
        bodies = self._all_bodies("solid")
        if not bodies:
            raise SolidWorksError("The part has no solid body.")
        findings, holes, corners, radii, inside = [], [], [], [], 0
        for body in bodies:
            for h in self._round_holes(body):
                d, depth = m_to_mm(2 * h["radius"]), m_to_mm(h["span"][1] - h["span"][0])
                at = [round(m_to_mm(c + a * h["span"][0]), 3) for c, a in zip(h["centre"], h["axis"])]
                holes.append({"diameter_mm": round(d, 4), "depth_mm": round(depth, 3), "at_mm": at})
                if depth / d > max_depth_ratio:
                    findings.append({"rule": "deep hole", "why": f"{depth:.4g} mm deep is {depth / d:.1f} x its {d:.4g} mm diameter (limit {max_depth_ratio:g})", "at_mm": at})
                if d < smallest_hole_mm:
                    findings.append({"rule": "small hole", "why": f"{d:.4g} mm is under {smallest_hole_mm:g} mm", "at_mm": at})
                elif d <= 25 and abs(d - standard_drill(d)) > 1e-3:
                    findings.append({"rule": "odd drill size", "why": f"{d:.4g} mm: the nearest drill is {standard_drill(d):g} mm", "at_mm": at})
            closed = {self._key(p) for loop in self._inner_loops(body) for e in loop["edges"] for p in self._edge_ends(e)}
            meeting = {}
            for raw in body.GetEdges() or ():
                e = binding.wrap(raw, self._mod.IEdge)
                if not binding.wrap(e.GetCurve(), self._mod.ICurve).IsLine():
                    continue
                faces = [binding.wrap(f, self._mod.IFace2) for f in e.GetTwoAdjacentFaces2() or () if f is not None]
                if len(faces) != 2 or not all(binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane() for f in faces) or not self._concave(e, faces):
                    continue
                inside += 1
                a, mid, b = self._edge_ends(e)
                if self._key(a) in closed and self._key(b) in closed:  # a corner of a window
                    corners.append([round(m_to_mm(c), 3) for c in mid])
                for p in (a, b):
                    meeting[self._key(p)] = meeting.get(self._key(p), 0) + 1
            corners += [[c / 1000 for c in k] for k, n in meeting.items() if n >= 3]
            for raw in body.GetFaces() or ():
                f = binding.wrap(raw, self._mod.IFace2)
                s = binding.wrap(f.GetSurface(), self._mod.ISurface)
                if not s.IsCylinder():
                    continue
                c = s.CylinderParams
                pts = [p for x in f.GetEdges() or () for p in self._edge_ends(binding.wrap(x, self._mod.IEdge))]
                along = [axis_offset(c[:3], c[3:6], p)[1] for p in pts]
                length = max(along) - min(along) if along else 0.0
                if not length or f.GetArea() / (c[6] * length) > 1.02 * math.pi:
                    continue  # a hole or a shaft
                spot = list(f.GetClosestPointOn(*pts[0]))[:3]
                k = axis_offset(c[:3], c[3:6], spot)[1]
                if sum((p - q - k * u) * n for p, q, u, n in zip(spot, c[:3], c[3:6], self._outward(f, spot))) > 0:
                    continue  # an outside rounding
                r, deep = m_to_mm(c[6]), m_to_mm(length)
                radii.append(r)
                at = [round(m_to_mm(q + u * sum(along) / len(along)), 3) for q, u in zip(c[:3], c[3:6])]
                if r < min_corner_radius_mm - 1e-6:
                    findings.append({"rule": "small inside radius", "why": f"{r:.4g} mm needs a cutter under {2 * r:.4g} mm", "at_mm": at})
                elif deep / (2 * r) > max_pocket_ratio:
                    findings.append({"rule": "deep pocket corner", "why": f"{deep:.4g} mm deep with a {2 * r:.4g} mm cutter ({deep / (2 * r):.1f} x, limit {max_pocket_ratio:g})", "at_mm": at})
        findings += [{"rule": "sharp inside corner", "why": "a pocket or window with square corners: no round cutter makes them", "at_mm": at} for at in corners]
        return {"ok": True, "fine": not findings, "findings": findings[:60], "count": len(findings), "holes": len(holes),
                "hole_sizes_mm": sorted({h["diameter_mm"] for h in holes}), "smallest_inside_radius_mm": round(min(radii), 4) if radii else None,
                "sharp_inside_edges": inside,
                "note": "Rules of thumb for milling. Thin walls: thickness_analysis; reach from one side: check_undercuts, draft_analysis."}

    def estimate_cost(self, price_per_kg: float, rate_per_hour: float, material: str = "aluminium", process: str = "milling", quantity: int = 1,
                      setups: int = 2, setup_min: float = 30.0, allowance_mm: float = 3.0, removal_cm3_min: float | None = None) -> dict:
        if process not in ("milling", "sheet") or material not in REMOVAL_CM3_MIN:
            raise SolidWorksError(f"process is milling or sheet, material one of {', '.join(REMOVAL_CM3_MIN)}.")
        if quantity < 1 or price_per_kg < 0 or rate_per_hour < 0 or setups < 0:
            raise SolidWorksError("quantity must be 1 or more, prices and setups not below 0.")
        self._require_part()
        m = self.get_mass_properties()["mass_properties"]
        size = [c for c in m["bounding_box_mm"]["size_mm"]]
        holes = sum(len(self._round_holes(b)) for b in self._all_bodies("solid"))
        speeds = {"removal_cm3_min": removal_cm3_min or REMOVAL_CM3_MIN[material], "cut_mm_min": CUT_MM_MIN[material]}
        cut, bends = 0.0, 0
        if process == "sheet":
            flat = self.flat_pattern()
            stock = math.prod(c + 2 * allowance_mm for c in flat["blank_mm"][:2]) * flat["thickness_mm"] / 1000
            cut, bends, size = flat["cut_length_mm"], len(flat.get("bends") or ()), flat["blank_mm"]
        else:
            stock = math.prod(c + 2 * allowance_mm for c in size) / 1000
        cost = rough_cost(process, m["volume_mm3"] / 1000, stock, m["density_kg_m3"] / 1000, price_per_kg, rate_per_hour, speeds["removal_cm3_min"],
                          m["surface_area_mm2"] / 100, setups, setup_min, quantity, cut, speeds["cut_mm_min"], bends, holes)
        return {"ok": True, **cost, "stock_kg": round(stock * m["density_kg_m3"] / 1e6, 4), "part_kg": round(m["mass_kg"], 4), "holes": holes,
                **({"bends": bends, "cut_length_mm": cut} if process == "sheet" else {}), "assumed": {**speeds, "setups": setups, "setup_min": setup_min, "allowance_mm": allowance_mm},
                "note": "A rough figure to compare designs with, not a quotation: no tooling, programming, finishing or profit."}

    # --- documents ------------------------------------------------------------------

    def check_document(self, units: str | None = None, standard: str | None = None, properties: list | None = None, name_pattern: str | None = None,
                       material: bool = True, sketches_defined: bool = True) -> dict:
        from .session_paper import STANDARD_PREF, STANDARDS
        model, rows = self._require_model(), []
        kind = int(model.GetType())

        def rule(name, good, found):
            rows.append({"rule": name, "ok": bool(good), "found": found})
        if units is not None:
            now = self._units()
            rule("units", now["system"] == units, now["system"])
        if standard is not None:
            code = self._ext().GetUserPreferenceInteger(STANDARD_PREF, 0)
            got = next((k for k, v in STANDARDS.items() if v == code), "own")
            rule("drafting standard", got == standard.upper(), got)
        if name_pattern is not None:
            name = os.path.splitext(os.path.basename(model.GetPathName() or model.GetTitle()))[0]
            try:
                rule("file name", re.fullmatch(name_pattern, name), name)
            except re.error as e:
                raise SolidWorksError(f"name_pattern is no valid pattern: {e}.") from e
        if properties:
            have = {k.lower(): v["resolved"] for k, v in self.get_custom_properties()["properties"].items()}
            missing = [p for p in properties if not str(have.get(p.lower(), "")).strip()]
            rule("properties filled in", not missing, f"missing: {', '.join(missing)}" if missing else "all")
        if kind in (1, 2):
            wrong = self.whats_wrong()
            rule("no errors in the tree", not wrong["errors"], [e["feature"] for e in wrong["errors"]] or "none")
        if kind == 1:
            if material:
                got = self._part_facts()["material"]
                rule("material set", got, got or "none")
            if sketches_defined:
                loose = wrong.get("loose_sketches") or []
                rule("sketches fully defined", not loose, loose or "all")
        if kind == 3:
            dwg = self._drawing()[1]
            off = [v.GetName2() for v in self._views(dwg) if self._warn_off_sheet(dwg, v)]
            rule("views on the sheet", not off, off or "all")
            dangling = [d for _, shown, dim in self._shown_dimensions(dwg) if binding.wrap(shown.GetAnnotation(), self._mod.IAnnotation).IsDangling()
                        for d in [dim.GetNameForSelection()]]
            rule("no dangling dimensions", not dangling, dangling or "none")
        if not rows:
            raise SolidWorksError("There is nothing to check: give units, standard, properties or name_pattern.")
        return {"ok": True, "passed": all(r["ok"] for r in rows), "rules": rows}

    def check_measurements(self, path: str) -> dict:
        target = os.path.abspath(path)
        if not os.path.isfile(target):
            raise SolidWorksError(f"No file {target}.")
        with open(target, newline="", encoding="utf-8-sig") as f:
            text = f.read()
        rows = list(csv.reader(text.splitlines(), delimiter=";" if text.split("\n", 1)[0].count(";") > text.split("\n", 1)[0].count(",") else ","))
        head = [h.strip().lower() for h in rows[0]] if rows else []
        try:
            low, high, got, verdict = (head.index(h) for h in ("lower limit", "upper limit", "measured", "accepted"))
        except ValueError:
            raise SolidWorksError("The file needs the columns of inspection_sheet: Lower limit, Upper limit, Measured, Accepted.") from None
        out, bad, open_ = 0, [], []
        for r in rows[1:]:
            r += [""] * (len(head) - len(r))
            answer = judge(r[got], r[low], r[high])
            if answer:
                r[verdict], out = answer, out + 1
            else:
                open_.append(r[0])
            if answer == "no":
                bad.append(dict(zip(rows[0], r)))
        with open(target, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows(rows)
        return {"ok": True, "path": target, "checked": out, "accepted": out - len(bad), "rejected": bad, "still_open": open_}
