"""Editing a sketch that is already there: offset, trim, corners, copies, relations, dimensions."""

import contextlib
import math

import pythoncom
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_batch3 import _dispatches
from .session_forms import _doubles
from .session_surfaces import _point

LINE, ARC, ELLIPSE, SPLINE, TEXT, PARABOLA = range(6)
RELATIONS = {"horizontal": 4, "vertical": 5, "tangent": 6, "parallel": 7, "perpendicular": 8, "coincident": 9,
             "concentric": 10, "symmetric": 11, "midpoint": 12, "equal": 14, "fixed": 17, "collinear": 27,
             "coradial": 28, "merge": 42, "equal_curvature": 61}
RELATION_NAMES = {v: k for k, v in RELATIONS.items()} | {
    1: "distance", 2: "angle", 3: "radius", 15: "diameter", 16: "offset edge", 25: "horizontal points",
    26: "vertical points", 32: "on edge", 40: "pierce", 47: "offset", 57: "patterned", 76: "linear pattern count",
    77: "circular pattern count"}
ONE = {"horizontal", "vertical", "fixed"}  # relations that one segment can have by itself
THREE = {"symmetric"}
USES = {"extrude": 3, "cut": 11, "revolve": 8, "cut_revolve": 13, "thin": 4, "sweep_section": 15, "sweep_path": 17,
        "loft": 18, "loft_guide": 20, "rib": 21, "base_flange": 22, "surface": 5}
PROBLEMS = {1: "two segments cross each other", 2: "a segment crosses itself", 3: "a segment is not valid",
            4: "three segments meet in one point", 5: "the sketch is empty", 6: "the wrong number of open contours",
            7: "the wrong number of contours", 8: "a segment has no length", 9: "there are several open contours",
            10: "there is no open contour", 11: "open and closed contours are mixed", 12: "contours cross each other",
            13: "the contours lie apart", 14: "the contour is open and must be closed",
            15: "the contour is closed and must be open", 16: "contours lie in one another more than one deep",
            17: "there is more than one contour", 18: "one open contour is needed", 19: "one closed contour is needed",
            20: "one open or several separate closed contours are needed", 21: "it needs an axis (a centreline)",
            22: "contours are open or unclear", 23: "a contour crosses the centreline"}
JOIN_MM = 1e-3  # ends closer than this count as joined
NEAR_MM = 0.5  # how far off a picked point may lie


def _conic_points(start, apex, end, rho: float, count: int = 40) -> list:
    """Points on a conic from start to end whose end tangents meet in apex; rho 0..1 is how close it comes to
    the apex (0.5 a parabola, less an ellipse, more a hyperbola). Pure, unit-tested."""
    if not 0 < rho < 1:
        raise SolidWorksError(f"rho must lie between 0 and 1 (got {rho}): 0.5 is a parabola, 0.4142 a quarter circle.")
    w, out = rho / (1 - rho), []
    for i in range(count + 1):
        t = i / count
        a, b, c = (1 - t) ** 2, 2 * w * t * (1 - t), t * t
        out.append([(a * p + b * q + c * r) / (a + b + c) for p, q, r in zip(start, apex, end)])
    return out


def _gaps(ends: list, near_mm: float = 1.0) -> list:
    """Loose ends of a chain of (segment index, point) and the nearest other loose end. Pure, unit-tested."""
    loose = [(i, p) for k, (i, p) in enumerate(ends)
             if not any(k != n and math.dist(p, q) <= JOIN_MM for n, (_, q) in enumerate(ends))]
    out = []
    for i, p in loose:
        others = [(math.dist(p, q), j) for j, q in loose if j != i or q is not p and q != p]
        gap = min(others, default=None)
        entry = {"segment": f"#{i}", "end_mm": p}
        if gap is not None and gap[0] <= near_mm:
            entry.update(gap_mm=round(gap[0], 5), to=f"#{gap[1]}")
        out.append(entry)
    return out


class SketchTools:
    # --- reaching into a sketch -----------------------------------------------------

    @contextlib.contextmanager
    def _edited(self, name: str):
        """Open the sketch for editing; hands out (sketch, sketch manager)."""
        feat = self._sketch_by_name(name)
        model = self._model
        model.ClearSelection2(True)
        if not feat.Select2(False, 0):
            raise SolidWorksError(f"Could not select the sketch '{name}'.")
        model.EditSketch()
        active = model.GetActiveSketch2()
        if active is None:
            raise SolidWorksError(f"SolidWorks could not open the sketch '{name}' for editing.")
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        try:
            yield binding.wrap(active, self._mod.ISketch), sk
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            if model.GetActiveSketch2() is not None:
                sk.InsertSketch(True)

    def _in_sketch(self, sketch, point_mm) -> list:
        """A model point (mm) in the sketch's own coordinates (m)."""
        to_sketch = binding.wrap(sketch.ModelToSketchTransform, self._mod.IMathTransform)
        return [mm_to_m(c) for c in self._to_model_mm(to_sketch, *(mm_to_m(c) for c in _point(point_mm, "A sketch point")))]

    def _segments(self, sketch) -> list:
        return [binding.wrap(s, self._mod.ISketchSegment) for s in sketch.GetSketchSegments() or ()]

    def _ends(self, seg) -> dict:
        """The points a segment has: start, end, centre."""
        kind = int(seg.GetType())
        cls = {LINE: self._mod.ISketchLine, ARC: self._mod.ISketchArc, ELLIPSE: self._mod.ISketchEllipse,
               PARABOLA: self._mod.ISketchParabola}.get(kind)
        if kind == SPLINE:
            pts = binding.wrap(seg, self._mod.ISketchSpline).GetPoints2() or ()
            ends = {"start": pts[0], "end": pts[-1]} if len(pts) > 1 else {}
        elif cls is None:
            ends = {}
        else:
            obj = binding.wrap(seg, cls)
            ends = {}
            if kind in (LINE, ARC, ELLIPSE, PARABOLA):
                ends = {"start": obj.GetStartPoint2(), "end": obj.GetEndPoint2()}
            if kind in (ARC, ELLIPSE):
                ends["centre"] = obj.GetCenterPoint2()
            if kind == ARC and obj.IsCircle():
                ends = {"centre": ends["centre"]}
        return {k: binding.wrap(p, self._mod.ISketchPoint) for k, p in ends.items() if p is not None}

    def _away(self, seg, p) -> float:
        """How far (m) a point in sketch coordinates lies from a segment."""
        if int(seg.GetType()) == LINE:
            e = self._ends(seg)
            a, b = [(e[k].X, e[k].Y, e[k].Z) for k in ("start", "end")]
            d = [y - x for x, y in zip(a, b)]
            length = sum(c * c for c in d)
            t = min(1.0, max(0.0, sum((q - x) * c for q, x, c in zip(p, a, d)) / length)) if length else 0.0
            return math.dist(p, [x + t * c for x, c in zip(a, d)])
        curve = seg.GetCurve()
        near = binding.wrap(curve, self._mod.ICurve).GetClosestPointOn(*p) if curve is not None else None
        return math.dist(p, near[:3]) if near else math.inf

    def _sketch_item(self, sketch, item, points: bool = True):
        """A segment or point of the open sketch: '#2' (read_sketch's order), '#2:start', 'origin', or a point
        [x, y, z] in the model: on an end it takes the end, elsewhere the segment."""
        segments = self._segments(sketch)
        if isinstance(item, str):
            if item == "origin" and points:
                return "origin", None
            index, _, end = item.lstrip("#").partition(":")
            if not index.isdigit() or int(index) >= len(segments):
                raise SolidWorksError(f"No segment '{item}' in the sketch: it has #0 to #{len(segments) - 1} (read_sketch).")
            seg = segments[int(index)]
            if not end:
                return "segment", seg
            ends = self._ends(seg)
            if end not in ends:
                raise SolidWorksError(f"Segment #{index} has no '{end}', only: {', '.join(ends) or 'none'}.")
            return "point", ends[end]
        p = self._in_sketch(sketch, item)
        if points:
            for raw in sketch.GetSketchPoints2() or ():
                pt = binding.wrap(raw, self._mod.ISketchPoint)
                if math.dist(p, (pt.X, pt.Y, pt.Z)) <= mm_to_m(0.01):
                    return "point", pt
        gaps = [(self._away(s, p), k) for k, s in enumerate(segments)]
        best = min(gaps, default=(math.inf, 0))
        if m_to_mm(best[0]) > NEAR_MM:
            raise SolidWorksError(f"The sketch has nothing at {list(item)}"
                                  + (f"; the nearest segment, #{best[1]}, is {m_to_mm(best[0]):.3g} mm away."
                                     if best[0] < math.inf else "."))
        return "segment", segments[best[1]]

    def _pick_in_sketch(self, sketch, items, points: bool = False, mark: int = 0) -> int:
        """Select segments (all when items is None), after clearing the selection."""
        self._model.ClearSelection2(True)
        if items is None:
            found = [("segment", s) for s in self._segments(sketch) if not s.ConstructionGeometry]
        else:
            found = [self._sketch_item(sketch, i, points) for i in items]
        for kind, obj in found:
            self._add_to_selection(kind, obj, mark)
        return len(found)

    def _add_to_selection(self, kind: str, obj, mark: int = 0) -> None:
        if kind == "origin":
            ok = self._ext().SelectByID2("Point1@Origin", "EXTSKETCHPOINT", 0, 0, 0, True, mark, None, 0)
        else:
            ok = obj.Select4(True, self._mark(mark) if mark else None)
        if not ok:
            raise SolidWorksError("Could not select the sketch segment.")

    def _sketch_result(self, name: str, **more) -> dict:
        """What the sketch holds now, and whether the features built on it survived."""
        model = self._model
        model.ForceRebuild3(False)
        feat = self._sketch_by_name(name)
        out = {"ok": True, **self._sketch_content(feat), **more}
        out["status"] = self.read_sketch(name)["status"]
        broken = [f.Name for f in self._iter_features() if f.GetErrorCode2()[0] and not f.GetErrorCode2()[1]]
        if broken:
            out["warning"] = f"These features no longer build: {', '.join(broken)}. undo takes the change back."
        return out

    def _changed(self, sketch, before: list, what: str) -> None:
        if self._lengths(sketch) == before:
            raise SolidWorksError(f"SolidWorks could not {what}.")

    def _lengths(self, sketch) -> list:
        return [(int(s.GetType()), round(m_to_mm(s.GetLength()), 5), bool(s.ConstructionGeometry)) for s in self._segments(sketch)]

    # --- shape ----------------------------------------------------------------------

    def offset_sketch(self, sketch: str, offset_mm: float, segments: list | None = None, both: bool = False,
                      caps: str = "none", construction: str = "none") -> dict:
        ends = {"none": 0, "arc": 1, "line": 2}
        helper = {"none": 0, "original": 1, "offset": 2, "both": 3}
        if caps not in ends or construction not in helper:
            raise SolidWorksError(f"caps is one of {', '.join(ends)}; construction one of {', '.join(helper)}.")
        if not offset_mm:
            raise SolidWorksError("offset_mm must not be 0; negative offsets to the other side.")
        with self._edited(sketch) as (sk, sm):
            before = self._lengths(sk)
            self._pick_in_sketch(sk, segments)
            if not sm.SketchOffset2(mm_to_m(offset_mm), both, True, ends[caps] if both else 0, helper[construction], True):
                raise SolidWorksError("SolidWorks could not offset it: the offset may be larger than an inner radius, or the "
                                      "segments do not form one chain.")
            self._changed(sk, before, "offset it")
        return self._sketch_result(sketch)

    def _each_point(self, sketch: str, points: list, what: str, act) -> dict:
        with self._edited(sketch) as (sk, sm):
            for p in points if isinstance(points[0], (list, tuple)) else [points]:
                before = self._lengths(sk)
                self._pick_in_sketch(sk, [p])
                act(sm, self._in_sketch(sk, p))
                self._changed(sk, before, f"{what} at {list(p)}")
        return self._sketch_result(sketch)

    def trim_sketch(self, sketch: str, points_mm: list) -> dict:
        return self._each_point(sketch, points_mm, "trim the segment", lambda sm, p: sm.SketchTrim(0, *p))

    def extend_sketch(self, sketch: str, points_mm: list) -> dict:
        return self._each_point(sketch, points_mm, "extend the segment", lambda sm, p: sm.SketchExtend(*p))

    def split_sketch(self, sketch: str, points_mm: list) -> dict:
        return self._each_point(sketch, points_mm, "split the segment", lambda sm, p: sm.SplitOpenSegment(*p))

    def round_sketch(self, sketch: str, corners_mm: list, radius_mm: float | None = None,
                     chamfer_mm: float | None = None, chamfer2_mm: float | None = None) -> dict:
        if (radius_mm is None) == (chamfer_mm is None):
            raise SolidWorksError("Give radius_mm (rounded corners) or chamfer_mm (cut corners).")
        if (radius_mm or chamfer_mm) <= 0:
            raise SolidWorksError("The size must be larger than 0.")
        corners = corners_mm if isinstance(corners_mm[0], (list, tuple)) else [corners_mm]
        with self._edited(sketch) as (sk, sm):
            for c in corners:
                p = self._in_sketch(sk, c)
                meet = [s for s in self._segments(sk) for e in self._ends(s).values()
                        if math.dist(p, (e.X, e.Y, e.Z)) <= mm_to_m(0.01)]
                if len(meet) != 2:
                    raise SolidWorksError(f"{len(meet)} segments end at {list(c)}; a corner has two.")
                self._model.ClearSelection2(True)
                for s in meet:
                    self._add_to_selection("segment", s)
                made = sm.CreateFillet(mm_to_m(radius_mm), 1) if radius_mm is not None else \
                    sm.CreateChamfer(1, mm_to_m(chamfer_mm), mm_to_m(chamfer2_mm or chamfer_mm))
                if made is None:
                    raise SolidWorksError(f"SolidWorks could not {'round' if radius_mm else 'chamfer'} the corner at {list(c)}: "
                                          "the size may be too large for its segments.")
        return self._sketch_result(sketch)

    # --- copies ---------------------------------------------------------------------

    def mirror_sketch(self, sketch: str, line: str | list, segments: list | None = None) -> dict:
        with self._edited(sketch) as (sk, _):
            before = self._lengths(sk)
            kind, axis = self._sketch_item(sk, line, points=False)
            if int(axis.GetType()) != LINE:
                raise SolidWorksError("The mirror line must be a line of the sketch, such as a centreline.")
            axis_id = tuple(axis.GetID())
            chosen = [s for s in self._segments(sk) if not s.ConstructionGeometry] if segments is None else \
                [self._sketch_item(sk, i, False)[1] for i in segments]
            self._model.ClearSelection2(True)
            for s in chosen:
                if tuple(s.GetID()) != axis_id:
                    self._add_to_selection("segment", s)
            self._add_to_selection(kind, axis)
            self._model.SketchMirror()
            self._changed(sk, before, "mirror it")
        return self._sketch_result(sketch)

    def pattern_sketch(self, sketch: str, count: int, spacing_mm: float | None = None, count2: int = 1,
                       spacing2_mm: float = 0.0, angle_deg: float = 0.0, angle2_deg: float = 90.0,
                       circular: bool = False, centre_mm: list | None = None, total_deg: float = 360.0,
                       segments: list | None = None) -> dict:
        if count < 1 or count2 < 1 or count * count2 < 2:
            raise SolidWorksError("A pattern needs at least 2 copies (count includes the original).")
        if not circular and spacing_mm is None:
            raise SolidWorksError("Give spacing_mm, or circular=True.")
        with self._edited(sketch) as (sk, sm):
            before = self._lengths(sk)
            if circular:
                self._turned_copies(sk, count, centre_mm, total_deg, segments)
            else:
                self._pick_in_sketch(sk, segments)
                sm.CreateLinearSketchStepAndRepeat(count, count2, mm_to_m(spacing_mm), mm_to_m(spacing2_mm),
                                                   math.radians(angle_deg), math.radians(angle2_deg), "", count > 1,
                                                   count2 > 1, False, count > 1, count2 > 1)
            self._changed(sk, before, "make the copies")
        return self._sketch_result(sketch)

    def _turned_copies(self, sk, count, centre_mm, total_deg, segments) -> None:
        """Copies about a point: RotateOrCopy takes any centre, SolidWorks' circular pattern call does not."""
        centre = self._in_sketch(sk, centre_mm or [0, 0, 0])
        step = total_deg / count if abs(abs(total_deg) - 360) < 1e-9 else total_deg / (count - 1)
        ids = [tuple(s.GetID()) for s in self._segments(sk) if not s.ConstructionGeometry] if segments is None else \
            [tuple(self._sketch_item(sk, i, False)[1].GetID()) for i in segments]
        for k in range(1, count):
            self._model.ClearSelection2(True)
            for s in self._segments(sk):
                if tuple(s.GetID()) in ids:
                    self._add_to_selection("segment", s)
            self._ext().RotateOrCopy(True, 1, False, *centre, 0.0, 0.0, 1.0, math.radians(step * k))

    def move_in_sketch(self, sketch: str, offset_mm: list | None = None, rotate_deg: float = 0.0, scale: float = 1.0,
                       centre_mm: list | None = None, copy: bool = False, segments: list | None = None) -> dict:
        if not offset_mm and not rotate_deg and scale == 1.0:
            raise SolidWorksError("Give offset_mm, rotate_deg or scale.")
        if scale <= 0:
            raise SolidWorksError("scale must be larger than 0.")
        with self._edited(sketch) as (sk, _):
            where = lambda: [[round(v, 9) for e in self._ends(s).values() for v in (e.X, e.Y)] for s in self._segments(sk)]  # noqa: E731
            before, lengths = where(), self._lengths(sk)
            centre = self._in_sketch(sk, centre_mm or [0, 0, 0])
            ext = self._ext()
            if offset_mm:
                a, b = self._in_sketch(sk, [0, 0, 0]), self._in_sketch(sk, offset_mm)
                self._pick_in_sketch(sk, segments)
                ext.MoveOrCopy(copy, 1, not copy, *a, *b)
            if rotate_deg:
                self._pick_in_sketch(sk, segments)
                ext.RotateOrCopy(copy, 1, False, *centre, 0.0, 0.0, 1.0, math.radians(rotate_deg))
            if scale != 1.0:
                self._pick_in_sketch(sk, segments)
                ext.ScaleOrCopy(copy, 1, *centre, scale)
            if where() == before and self._lengths(sk) == lengths:
                raise SolidWorksError("Nothing moved: relations or dimensions hold these segments (list_sketch_relations).")
        return self._sketch_result(sketch)

    # --- relations and dimensions ---------------------------------------------------

    def _relations(self, sketch) -> list:
        manager = binding.wrap(sketch.RelationManager, self._mod.ISketchRelationManager)
        return [binding.wrap(r, self._mod.ISketchRelation) for r in manager.GetRelations(0) or ()]

    def list_sketch_relations(self, sketch: str) -> dict:
        with self._edited(sketch) as (sk, _):
            names = {("s", *s.GetID()): f"#{k}" for k, s in enumerate(self._segments(sk))}
            for k, s in enumerate(self._segments(sk)):
                for end, p in self._ends(s).items():
                    names.setdefault(("p", *p.GetID()), f"#{k}:{end}")
            out = []
            for k, r in enumerate(self._relations(sk)):
                kind, of = int(r.GetRelationType()), []
                for raw in r.GetEntities() or ():
                    if raw is None:
                        continue
                    try:
                        key = ("s", *binding.wrap(raw, self._mod.ISketchSegment).GetID())
                    except (pythoncom.com_error, AttributeError, TypeError):
                        try:
                            key = ("p", *binding.wrap(raw, self._mod.ISketchPoint).GetID())
                        except (pythoncom.com_error, AttributeError, TypeError):
                            key = None
                    of.append(names.get(key, "origin or outside the sketch"))
                out.append({"number": k, "relation": RELATION_NAMES.get(kind, f"type {kind}"), "of": of,
                            **({"suppressed": True} if r.Suppressed else {})})
        return {"ok": True, "sketch": sketch, "relations": out}

    def add_sketch_relation(self, sketch: str, relation: str, items: list) -> dict:
        if relation not in RELATIONS:
            raise SolidWorksError(f"Unknown relation '{relation}'. Use {', '.join(RELATIONS)}.")
        need = 3 if relation in THREE else 1 if relation in ONE else 2
        if len(items) < need:
            raise SolidWorksError(f"'{relation}' needs at least {need} items"
                                  f"{': two and the centreline between them' if need == 3 else ''}.")
        with self._edited(sketch) as (sk, _):
            before = len(self._relations(sk))
            found = [self._sketch_item(sk, i) for i in items]
            self._model.ClearSelection2(True)
            for kind, obj in found:
                self._add_to_selection(kind, obj)
            manager = binding.wrap(self._model.SelectionManager, self._mod.ISelectionMgr)
            picked = [manager.GetSelectedObject6(k + 1, -1) for k in range(manager.GetSelectedObjectCount2(-1))]
            code = RELATIONS[relation]
            if relation in ONE and len(items) == 2 and all(kind != "segment" for kind, _ in found):
                code = {"horizontal": 25, "vertical": 26}.get(relation, code)
            relations = binding.wrap(sk.RelationManager, self._mod.ISketchRelationManager)
            relations.AddRelation(_dispatches(picked), code)
            if len(self._relations(sk)) <= before:
                raise SolidWorksError(f"SolidWorks did not take '{relation}': the sketch has it already, it does not fit these "
                                      "items, or it would over-define the sketch.")
        return self._sketch_result(sketch, relation=relation)

    def delete_sketch_relation(self, sketch: str, number: int) -> dict:
        with self._edited(sketch) as (sk, _):
            there = self._relations(sk)
            if not 0 <= number < len(there):
                raise SolidWorksError(f"The sketch has relations 0 to {len(there) - 1} (list_sketch_relations).")
            kind = RELATION_NAMES.get(int(there[number].GetRelationType()), "relation")
            binding.wrap(sk.RelationManager, self._mod.ISketchRelationManager).DeleteRelation(there[number])
            if len(self._relations(sk)) >= len(there):
                raise SolidWorksError(f"SolidWorks did not delete relation {number}.")
        return self._sketch_result(sketch, deleted=kind)

    def add_sketch_dimension(self, sketch: str, items: list, value: float | None = None, name: str | None = None,
                             direction: str = "auto") -> dict:
        calls = {"auto": "AddDimension2", "horizontal": "AddHorizontalDimension2", "vertical": "AddVerticalDimension2"}
        if direction not in calls:
            raise SolidWorksError(f"direction is one of {', '.join(calls)}.")
        if not 1 <= len(items) <= 2:
            raise SolidWorksError("A dimension measures one segment, or between two items.")
        feat = self._sketch_by_name(sketch)
        had = {d["name"] for d in self._dimension_entries(feat)}
        with self._edited(sketch) as (sk, _):
            found = [self._sketch_item(sk, i) for i in items]
            self._model.ClearSelection2(True)
            for kind, obj in found:
                self._add_to_selection(kind, obj)
            spots = []
            for kind, obj in found:
                if kind == "origin":
                    spots.append((0.0, 0.0))
                elif kind == "point":
                    spots.append((obj.X, obj.Y))
                else:
                    ends = [(e.X, e.Y) for e in self._ends(obj).values()]
                    spots.append([sum(c) / len(ends) for c in zip(*ends)] if ends else (0.0, 0.0))
            beside = [sum(c) / len(spots) + mm_to_m(8.0) for c in zip(*spots)]
            back = binding.wrap(binding.wrap(sk.ModelToSketchTransform, self._mod.IMathTransform).Inverse(), self._mod.IMathTransform)
            place = [mm_to_m(c) for c in self._to_model_mm(back, *beside, 0.0)]
            shown = getattr(self._model, calls[direction])(*place)
            if shown is None:
                raise SolidWorksError("SolidWorks could not put a dimension on these.")
        new = [d for d in self._dimension_entries(self._sketch_by_name(sketch)) if d["name"] not in had]
        if len(new) != 1:
            raise SolidWorksError("SolidWorks did not keep the dimension: the sketch may be fully defined already.")
        dim_name = new[0]["name"]
        if name:
            dim_name = self.rename_dimension(dim_name, name)["dimension"]
        if value is not None:
            try:
                self.set_dimension(dim_name, value)
            except SolidWorksError as exc:
                with self._edited(sketch):  # outside the sketch SolidWorks keeps the dimension
                    if self._ext().SelectByID2(dim_name, "DIMENSION", 0, 0, 0, False, 0, None, 0):
                        self._model.EditDelete()
                raise SolidWorksError(f"The size cannot be {value:g}: the sketch fixes it already ({exc})") from exc
        now = next(d for d in self._dimension_entries(self._sketch_by_name(sketch)) if d["name"] == dim_name)
        return self._sketch_result(sketch, dimension=now)

    def define_sketch(self, sketch: str) -> dict:
        with self._edited(sketch) as (sk, sm):
            self._model.ClearSelection2(True)
            self._ext().SelectByID2("Point1@Origin", "EXTSKETCHPOINT", 0, 0, 0, False, 6, None, 0)
            sm.FullyDefineSketch(True, True, 1023, True, 1, None, 1, None, 1, 1)
        out = self._sketch_result(sketch)
        if out["status"] != "fully defined":
            out["note"] = "SolidWorks could not define all of it: splines and imported curves keep loose points."
        out["dimensions"] = self._dimension_entries(self._sketch_by_name(sketch))
        return out

    def set_construction(self, sketch: str, segments: list, construction: bool = True) -> dict:
        with self._edited(sketch) as (sk, _):
            for i in segments:
                self._sketch_item(sk, i, False)[1].ConstructionGeometry = construction
        return self._sketch_result(sketch)

    def check_sketch(self, sketch: str, use: str = "extrude") -> dict:
        if use not in USES:
            raise SolidWorksError(f"use is one of {', '.join(USES)}.")
        feat = self._sketch_by_name(sketch)
        sk = binding.wrap(feat.GetSpecificFeature2(), self._mod.ISketch)
        answer = sk.CheckFeatureUse(USES[use], 0, 0)
        code, opened, closed = (list(answer) + [0, 0])[:3] if isinstance(answer, (list, tuple)) else (answer, None, None)
        ends = []
        for k, s in enumerate(self._segments(sk)):
            if not s.ConstructionGeometry:
                back = binding.wrap(binding.wrap(sk.ModelToSketchTransform, self._mod.IMathTransform).Inverse(), self._mod.IMathTransform)
                for end, p in self._ends(s).items():
                    if end != "centre":
                        ends.append((k, self._to_model_mm(back, p.X, p.Y, p.Z)))
        loose = _gaps(ends)
        out = {"ok": True, "sketch": sketch, "use": use, "fits": int(code) == 0, "open_contours": opened, "closed_contours": closed}
        if int(code):
            out["problem"] = PROBLEMS.get(int(code), f"SolidWorks' code {int(code)}")
        if loose:
            out["loose_ends"] = loose
        return out

    # --- new curves -----------------------------------------------------------------

    def add_conic_sketch(self, start_mm: list, apex_mm: list, end_mm: list, rho: float = 0.5, plane: str = "front",
                         offset_mm: float = 0.0, name: str = "Conic") -> dict:
        ends = [[float(c) for c in p] for p in (start_mm, apex_mm, end_mm)]
        if any(len(p) != 2 for p in ends):
            raise SolidWorksError("start_mm, apex_mm and end_mm are [u, v] on the plane.")
        pts = _conic_points(*ends, rho)

        def draw(sm):
            return [sm.CreateSpline2(_doubles([mm_to_m(c) for u, v in pts for c in (u, v, 0.0)]), False)]
        return {**self._drawn(name, draw, plane, offset_mm), "rho": rho,
                "shoulder_mm": [round(c, 4) for c in pts[len(pts) // 2]]}

    def move_sketch_to_plane(self, sketch: str, plane: str, offset_mm: float = 0.0) -> dict:
        feat = self._sketch_by_name(sketch)
        ref = self._plane_at(plane, offset_mm)[0]
        self._model.ClearSelection2(True)
        if not (feat.Select2(False, 0) and ref.Select2(True, 0)):
            raise SolidWorksError("Could not select the sketch and the plane.")
        if not self._ext().ChangeSketchPlane(2, None):
            raise SolidWorksError(f"SolidWorks could not move '{sketch}' to '{plane}'.")
        return self._sketch_result(sketch, plane=ref.Name)
