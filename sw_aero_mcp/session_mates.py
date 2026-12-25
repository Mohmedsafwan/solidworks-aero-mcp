"""Batch 5a: every SolidWorks mate the API can create, plus tools to read, edit and check mates.

The base server's add_mate joins planar faces and concentric cylinders. This mixin adds the
rest (tangent, lock, limits, width, symmetric, profile centre, slot, cam, gear, rack and pinion,
screw, linear coupler, hinge, universal joint) and lets the ordinary mates use edges, vertices,
reference planes, axes and the origin as well as faces.

Mates are built with IAssemblyDoc.CreateMateData/CreateMate. A mate that fails, or that puts
another mate in error, is removed and the components go back to where they were.
"""

import math

import pythoncom
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_batch3 import _dispatches

# swMateType_e and the data interface CreateMateData returns for it
MATES = {
    "coincident": (0, "ICoincidentMateFeatureData"), "concentric": (1, "IConcentricMateFeatureData"),
    "perpendicular": (2, "IPerpendicularMateFeatureData"), "parallel": (3, "IParallelMateFeatureData"),
    "tangent": (4, "ITangentMateFeatureData"), "distance": (5, "IDistanceMateFeatureData"),
    "angle": (6, "IAngleMateFeatureData"), "symmetric": (8, "ISymmetricMateFeatureData"),
    "cam": (9, "ICamFollowerMateFeatureData"), "gear": (10, "IGearMateFeatureData"),
    "width": (11, "IWidthMateFeatureData"), "rack_pinion": (13, "IRackPinionMateFeatureData"),
    "lock": (16, "ILockMateFeatureData"), "screw": (17, "IScrewMateFeatureData"),
    "linear_coupler": (18, "ILinearCouplerMateFeatureData"),
    "universal_joint": (19, "IUniversalJointMateFeatureData"), "slot": (21, "ISlotMateFeatureData"),
    "hinge": (22, "IHingeMateFeatureData"), "profile_center": (24, "IProfileCenterMateFeatureData"),
}
STANDARD = ("coincident", "concentric", "perpendicular", "parallel", "tangent", "distance", "angle", "lock")
MATE_NAMES = {number: name for name, (number, _) in MATES.items()} | {15: "path", 25: "magnetic"}
# swMateAlign_e
ALIGNMENTS = {"aligned": 0, "anti_aligned": 1, "closest": 2}
# swMateWidthOptions_e, swSlotMateConstraintOptions_e
WIDTH_OPTIONS = {"centered": 0, "free": 1, "dimension": 2, "percent": 3}
SLOT_OPTIONS = {"free": 0, "centered": 1, "distance": 2, "percent": 3}
# swConstrainedStatus_e
CONSTRAINED = {1: "unknown", 2: "under defined", 3: "fully defined", 4: "over defined", 5: "no solution",
               6: "invalid solution", 7: "autosolve off"}
STANDARD_PLANES = {"front": 0, "top": 1, "right": 2}
ASSEMBLY_WORDS = ("", "assembly", "asm")
PICK_TOLERANCE_MM = 0.05


def parse_entity(selector: str) -> tuple:
    """What a mate selector names, as (kind, value); pure, unit-tested.

    '+x', '-z:inner', '#5', '@1,2,3' -> ('face', as given); 'edge@1,2,3' / 'vertex@1,2,3' ->
    (kind, [1, 2, 3]); 'front'/'top'/'right' -> ('standard_plane', index); 'plane:Name' /
    'axis:Name' -> (kind, 'Name'); 'origin' -> ('origin', None)."""
    text = str(selector or "").strip()
    low = text.lower()
    if not text:
        raise SolidWorksError("Name the face, edge, vertex, plane, axis or origin to mate.")
    if low in STANDARD_PLANES:
        return "standard_plane", STANDARD_PLANES[low]
    if low == "origin":
        return "origin", None
    for kind in ("plane", "axis"):
        if low.startswith(kind + ":"):
            name = text[len(kind) + 1:].strip()
            if not name:
                raise SolidWorksError(f"'{selector}' names no {kind}.")
            return kind, name
    for kind in ("edge", "vertex"):
        if low.startswith(kind + "@"):
            try:
                point = [float(c) for c in text[len(kind) + 1:].split(",")]
            except ValueError:
                point = []
            if len(point) != 3:
                raise SolidWorksError(f"An {kind} is picked by a point on it, '{kind}@x,y,z' in mm (got '{selector}').")
            return kind, point
    return "face", text


class MateTools:
    # --- picking ---------------------------------------------------------------

    def _pick_named(self, comp, name: str, kind: str):
        """A reference plane, axis or origin point, as the object SolidWorks puts in a selection."""
        model = self._model
        full = f"{name}@{comp.GetSelectByIDString()}" if comp is not None else name
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        model.ClearSelection2(True)
        if not ext.SelectByID2(full, kind, 0, 0, 0, False, 0, None, 0):
            where = f"component '{comp.Name2}'" if comp is not None else "the assembly"
            raise SolidWorksError(f"No {kind.lower()} '{name}' in {where}.")
        found = binding.wrap(model.SelectionManager, self._mod.ISelectionMgr).GetSelectedObject6(1, -1)
        model.ClearSelection2(True)
        return found

    def _features_of(self, comp) -> list:
        """A component's features, or the assembly's own for comp None."""
        if comp is None:
            return list(self._iter_features())
        out, feat = [], binding.wrap(comp.FirstFeature(), self._mod.IFeature)
        while feat is not None:
            out.append(feat)
            feat = binding.wrap(feat.GetNextFeature(), self._mod.IFeature)
        return out

    def _component_edge_or_vertex(self, comp, kind: str, point_mm: list):
        best = None
        for part in self._solid_parts(comp):
            rotation, shift = self._part_frame_in(comp, part)
            local = [sum(rotation[k][i] * (point_mm[k] - shift[k]) for k in range(3)) for i in range(3)]
            p = [mm_to_m(c) for c in local]
            for body in self._solid_bodies(part):
                for raw in body.GetEdges() or ():
                    edge = binding.wrap(raw, self._mod.IEdge)
                    if kind == "edge":
                        near = edge.GetClosestPointOn(*p)
                        found = [(math.dist(p, list(near)[:3]), edge)] if near is not None else []
                    else:
                        ends = [binding.wrap(v, self._mod.IVertex) for v in (edge.GetStartVertex(), edge.GetEndVertex())
                                if v is not None]
                        found = [(math.dist(p, list(v.GetPoint())[:3]), v) for v in ends]
                    for gap, obj in found:
                        if best is None or gap < best[0]:
                            best = (gap, obj)
        if best is None or m_to_mm(best[0]) > PICK_TOLERANCE_MM:
            near = f": the nearest lies {m_to_mm(best[0]):.3g} mm away" if best else ""
            raise SolidWorksError(f"No {kind} of '{comp.Name2}' at ({', '.join(f'{c:g}' for c in point_mm)}) "
                                  f"in its own coordinates{near}.")
        return best[1]

    def _mate_entity(self, component: str | None, selector: str) -> dict:
        """{object, component (None: the assembly's own), label, face, part} for one side of a mate."""
        asm = self._require_assembly()
        kind, value = parse_entity(selector)
        own = (component or "").strip().lower() in ASSEMBLY_WORDS
        comp = None if own else self._component_by_name(asm, component)
        entry = {"component": comp, "label": f"{comp.Name2 if comp is not None else 'assembly'}:{selector}",
                 "face": None, "part": None}
        if kind in ("face", "edge", "vertex"):
            if comp is None:
                raise SolidWorksError(f"'{selector}' needs a component; the assembly itself offers its planes "
                                      "(front, top, right, plane:Name), axis:Name and origin.")
            if kind == "face":
                entry["face"], entry["part"] = self._component_face(comp, value)
                entry["object"] = entry["face"]
            else:
                entry["object"] = self._component_edge_or_vertex(comp, kind, value)
            return entry
        if kind == "origin":
            origin = next((f.Name for f in self._features_of(comp) if f.GetTypeName2() == "OriginProfileFeature"), "Origin")
            entry["object"] = self._pick_named(comp, f"Point1@{origin}", "EXTSKETCHPOINT")
        elif kind == "axis":
            entry["object"] = self._pick_named(comp, value, "AXIS")
        else:
            if kind == "standard_plane":
                planes = [f.Name for f in self._features_of(comp) if f.GetTypeName2() == "RefPlane"]
                if len(planes) < 3:
                    raise SolidWorksError(f"'{entry['label']}' has no standard planes.")
                value = planes[value]
            entry["object"] = self._pick_named(comp, value, "PLANE")
        return entry

    def _pair(self, comp_a, entity_a, comp_b, entity_b) -> list:
        sides = [self._mate_entity(comp_a, entity_a), self._mate_entity(comp_b, entity_b)]
        names = [s["component"].Name2 if s["component"] is not None else None for s in sides]
        if names[0] == names[1]:
            raise SolidWorksError("A mate joins two DIFFERENT components (or a component and the assembly).")
        return sides

    def _need_surface(self, side: dict, what: str, *tests) -> None:
        """Refuse a face of the wrong kind before SolidWorks does it without a reason."""
        if side["face"] is None:
            return
        surface = binding.wrap(side["face"].GetSurface(), self._mod.ISurface)
        if not any(getattr(surface, t)() for t in tests):
            raise SolidWorksError(f"{what}; {side['label']} is not one. list_faces(component=...) shows the faces.")

    # --- building --------------------------------------------------------------

    def _mate_errors(self) -> dict:
        return {m.Name: m.GetErrorCode2()[0] for m in self._mates() if m.GetErrorCode2()[0]}

    def _build_mate(self, key: str, sides: list, fill, **extra) -> dict:
        """Create one mate: fill(data) sets its entities and values; extra['after'](mate) finishes it
        and says what is wrong, if anything. Undone when it does not hold."""
        asm = self._require_assembly()
        model = self._model
        comps = list({s["component"].Name2: s["component"] for s in sides if s["component"] is not None}.values())
        everyone = self._components(asm)
        placements = [(c, self._transform_data(c)) for c in everyone]
        before = {m.Name for m in self._mates()}
        errors_before = self._mate_errors()
        number, interface = MATES[key]
        labels = " and ".join(s["label"] for s in sides)
        model.ClearSelection2(True)
        raw = asm.CreateMateData(number)
        if raw is None:
            raise SolidWorksError(f"This SolidWorks does not offer a {key} mate through its API.")
        data = binding.wrap(raw, getattr(self._mod, interface))
        try:
            fill(data)
            mate = binding.wrap(asm.CreateMate(data), self._mod.IFeature)
        except pythoncom.com_error as exc:
            self._undo_mate(asm, before, placements)
            raise SolidWorksError(f"SolidWorks refused the {key} mate between {labels}: {exc}") from exc
        model.ClearSelection2(True)
        if mate is None:
            self._undo_mate(asm, before, placements)
            raise SolidWorksError(f"SolidWorks could not build the {key} mate between {labels}. Check that these "
                                  "entities suit that mate and that no other mate already fixes them.")
        asm.EditRebuild()
        bad = {n: code for n, code in self._mate_errors().items() if n not in errors_before}
        problem = f"it puts {', '.join(bad)} in error (over defined, or it contradicts another mate)" if bad else None
        problem = problem or self._standard_problem(key, sides, extra)
        if problem is None and "after" in extra:
            problem = extra["after"](mate)
        if problem:
            self._undo_mate(asm, before, placements)
            raise SolidWorksError(f"The {key} mate between {labels} was removed again: {problem}.")
        name = next((m.Name for m in self._mates() if m.Name not in before), mate.Name)
        result = {"ok": True, "mate": name, "mate_type": key, "entities": [s["label"] for s in sides],
                  "placements": {c.Name2: self._placement(c) for c in comps},
                  "status": {c.Name2: self._constrained(c) for c in comps}}
        if key in ("distance", "angle", "screw"):
            try:
                result["dimension"] = self._mate_dimension(self._mate_by_name(name).GetSpecificFeature2())
            except (SolidWorksError, pythoncom.com_error):
                pass
        return result

    def _standard_problem(self, key: str, sides: list, asked: dict) -> str | None:
        """Measure a mate between two planar faces or two cylinders back from the geometry."""
        if key not in ("coincident", "parallel", "perpendicular", "concentric", "distance", "angle"):
            return None
        if asked.get("limits") or any(s["face"] is None for s in sides):
            return None
        surfaces = [binding.wrap(s["face"].GetSurface(), self._mod.ISurface) for s in sides]
        flat, round_ = all(s.IsPlane() for s in surfaces), all(s.IsCylinder() for s in surfaces)
        if not (round_ if key == "concentric" else flat):
            return None
        return self._mate_problem(key, sides[0]["part"], sides[0]["face"], sides[1]["part"], sides[1]["face"],
                                  asked.get("distance_mm", 0.0), asked.get("angle_deg", 0.0))

    @staticmethod
    def _alignment(alignment: str) -> int:
        if alignment not in ALIGNMENTS:
            raise SolidWorksError(f"alignment must be one of {', '.join(ALIGNMENTS)} (got '{alignment}').")
        return ALIGNMENTS[alignment]

    def _constrained(self, comp) -> str:
        if comp.IsFixed():
            return "fixed"
        return CONSTRAINED.get(int(comp.GetConstrainedStatus()), "unknown")

    # --- standard and limit mates ----------------------------------------------

    def mate_entities(self, mate_type: str, comp_a: str, entity_a: str, comp_b: str, entity_b: str,
                      distance_mm: float = 0.0, angle_deg: float = 0.0, alignment: str = "closest",
                      flip: bool = False, lock_rotation: bool = False) -> dict:
        key = (mate_type or "").strip().lower()
        if key not in STANDARD:
            raise SolidWorksError(f"mate_type must be one of {', '.join(STANDARD)}; the advanced and mechanical mates "
                                  "have tools of their own.")
        align = self._alignment(alignment)
        if key == "distance" and distance_mm < 0:
            raise SolidWorksError("distance_mm must be 0 or more; flip=True takes the other side.")
        if key == "angle" and not 0 < angle_deg < 180:
            raise SolidWorksError("angle_deg must lie between 0 and 180; those two are a parallel mate.")
        if lock_rotation and key != "concentric":
            raise SolidWorksError("lock_rotation belongs to a concentric mate.")
        sides = self._pair(comp_a, entity_a, comp_b, entity_b)
        if key == "tangent" and all(s["face"] is not None for s in sides):
            if all(binding.wrap(s["face"].GetSurface(), self._mod.ISurface).IsPlane() for s in sides):
                raise SolidWorksError("A tangent mate needs at least one curved face (cylinder, cone, sphere).")

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            if key not in ("perpendicular", "lock"):
                d.MateAlignment = align
            if key == "concentric":
                d.LockRotation = bool(lock_rotation)
            if key == "distance":
                d.Distance = mm_to_m(distance_mm)
                d.FlipDimension = bool(flip)
            if key == "angle":
                d.Angle = math.radians(angle_deg)
                d.FlipDimension = bool(flip)

        return self._build_mate(key, sides, fill, distance_mm=distance_mm, angle_deg=angle_deg)

    def add_limit_mate(self, kind: str, comp_a: str, entity_a: str, comp_b: str, entity_b: str, minimum: float,
                       maximum: float, value: float | None = None, alignment: str = "closest",
                       flip: bool = False) -> dict:
        """A distance (mm) or angle (deg) free to move between two stops."""
        key = (kind or "").strip().lower()
        if key not in ("distance", "angle"):
            raise SolidWorksError("kind must be 'distance' or 'angle'.")
        if not 0 <= minimum < maximum:
            raise SolidWorksError(f"The limits must satisfy 0 <= minimum < maximum (got {minimum} and {maximum}).")
        if key == "angle" and maximum > 360:
            raise SolidWorksError("An angle limit goes up to 360 degrees.")
        start = minimum if value is None else value
        if not minimum <= start <= maximum:
            raise SolidWorksError(f"value {value} lies outside the limits {minimum} to {maximum}.")
        align = self._alignment(alignment)
        sides = self._pair(comp_a, entity_a, comp_b, entity_b)
        si = mm_to_m if key == "distance" else math.radians

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            d.IsAdvancedMate = True
            d.MateAlignment = align
            d.FlipDimension = bool(flip)
            if key == "distance":
                d.Distance, d.MaximumDistance, d.MinimumDistance = si(start), si(maximum), si(minimum)
            else:
                d.Angle, d.MaximumAngle, d.MinimumAngle = si(start), si(maximum), si(minimum)

        result = self._build_mate(key, sides, fill, limits=True)
        return {**result, "mate_type": f"limit_{key}", "minimum": minimum, "maximum": maximum, "value": start}

    # --- advanced mates --------------------------------------------------------

    def add_width_mate(self, width_component: str, width_faces: list, tab_component: str, tab_faces: list,
                       option: str = "centered", value: float = 0.0, flip: bool = False) -> dict:
        if option not in WIDTH_OPTIONS:
            raise SolidWorksError(f"option must be one of {', '.join(WIDTH_OPTIONS)}.")
        if len(width_faces) != 2 or len(tab_faces) not in (1, 2):
            raise SolidWorksError("width_faces takes the two groove faces; tab_faces the two tab faces, or one cylinder.")
        if option == "percent" and not 0 <= value <= 100:
            raise SolidWorksError("value is a percentage, 0 to 100.")
        widths = [self._mate_entity(width_component, f) for f in width_faces]
        tabs = [self._mate_entity(tab_component, f) for f in tab_faces]

        def fill(d):
            d.ConstraintType = WIDTH_OPTIONS[option]
            d.WidthSelection = _dispatches([w["object"] for w in widths])
            d.TabSelection = _dispatches([t["object"] for t in tabs])
            if option in ("dimension", "percent"):
                d.FlipDimension = bool(flip)
            if option == "dimension":
                d.DistanceFromEnd = mm_to_m(value)
            if option == "percent":
                d.PercentDistanceFromEnd = float(value)

        return {**self._build_mate("width", widths + tabs, fill), "option": option}

    def add_symmetric_mate(self, comp_a: str, entity_a: str, comp_b: str, entity_b: str, plane: str = "right",
                           plane_component: str = "assembly", alignment: str = "closest") -> dict:
        align = self._alignment(alignment)
        sides = self._pair(comp_a, entity_a, comp_b, entity_b)
        about = self._mate_entity(plane_component, plane)

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            d.SymmetryPlane = getattr(about["object"], "_oleobj_", about["object"])
            d.MateAlignment = align

        return {**self._build_mate("symmetric", sides, fill), "symmetry_plane": about["label"]}

    def add_profile_center_mate(self, comp_a: str, entity_a: str, comp_b: str, entity_b: str, offset_mm: float = 0.0,
                                flip: bool = False, lock_rotation: bool = False, alignment: str = "closest") -> dict:
        align = self._alignment(alignment)
        sides = self._pair(comp_a, entity_a, comp_b, entity_b)

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            d.MateAlignment = align
            d.OffsetDistance = mm_to_m(offset_mm)
            d.FlipDimension = bool(flip)
            d.LockRotation = bool(lock_rotation)

        return self._build_mate("profile_center", sides, fill)

    def add_slot_mate(self, slot_component: str, slot_face: str, comp_b: str, entity_b: str, option: str = "free",
                      value: float = 0.0, flip: bool = False) -> dict:
        if option not in SLOT_OPTIONS:
            raise SolidWorksError(f"option must be one of {', '.join(SLOT_OPTIONS)}.")
        sides = self._pair(slot_component, slot_face, comp_b, entity_b)

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            d.Constraint = SLOT_OPTIONS[option]
            if option in ("distance", "percent"):
                d.FlipDirection = bool(flip)
            if option == "distance":
                d.Distance = mm_to_m(value)
            if option == "percent":
                d.Percent = float(value)

        return {**self._build_mate("slot", sides, fill), "option": option}

    # --- mechanical mates ------------------------------------------------------

    def add_gear_mate(self, comp_a: str, entity_a: str, comp_b: str, entity_b: str, ratio_a: float = 1.0,
                      ratio_b: float = 1.0, reverse: bool = False) -> dict:
        """Tie two rotations together: ratio_a : ratio_b as pitch diameters or tooth counts."""
        if ratio_a <= 0 or ratio_b <= 0:
            raise SolidWorksError("ratio_a and ratio_b must be above 0 (pitch diameters or tooth counts).")
        sides = self._pair(comp_a, entity_a, comp_b, entity_b)
        # SolidWorks holds the ratio as two lengths in metres: keep them in a workable range
        scale = 0.1 / max(ratio_a, ratio_b)

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            d.GearRatioNumerator = ratio_a * scale
            d.GearRatioDenominator = ratio_b * scale
            d.Reverse = bool(reverse)

        return {**self._build_mate("gear", sides, fill), "ratio": [ratio_a, ratio_b],
                "turns_of_b_per_turn_of_a": round(ratio_a / ratio_b, 6)}

    def add_rack_pinion_mate(self, rack: str, rack_edge: str, pinion: str, pinion_face: str,
                             pitch_diameter_mm: float | None = None, travel_per_turn_mm: float | None = None,
                             reverse: bool = False) -> dict:
        if (pitch_diameter_mm is None) == (travel_per_turn_mm is None):
            raise SolidWorksError("Give pitch_diameter_mm or travel_per_turn_mm, one of the two.")
        value = pitch_diameter_mm if travel_per_turn_mm is None else travel_per_turn_mm
        if value <= 0:
            raise SolidWorksError("The pitch diameter or travel must be above 0.")
        sides = self._pair(rack, rack_edge, pinion, pinion_face)

        def fill(d):
            d.SetEntitiesToMate(0, sides[0]["object"]._oleobj_)  # one object, not an array (verified)
            d.SetEntitiesToMate(1, sides[1]["object"]._oleobj_)
            d.DiameterType = 0 if travel_per_turn_mm is None else 1
            d.DiameterVal = mm_to_m(value)
            d.Reverse = bool(reverse)

        travel = travel_per_turn_mm if travel_per_turn_mm is not None else math.pi * pitch_diameter_mm
        return {**self._build_mate("rack_pinion", sides, fill), "travel_per_turn_mm": round(travel, 6)}

    def add_screw_mate(self, comp_a: str, entity_a: str, comp_b: str, entity_b: str, pitch_mm: float,
                       reverse: bool = False, alignment: str = "closest") -> dict:
        if pitch_mm <= 0:
            raise SolidWorksError("pitch_mm (travel per turn) must be above 0.")
        align = self._alignment(alignment)
        sides = self._pair(comp_a, entity_a, comp_b, entity_b)
        for side in sides:
            self._need_surface(side, "A screw mate takes cylindrical faces", "IsCylinder")

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            d.RevolutionType = 1  # distance per revolution
            d.RevolutionVal = mm_to_m(pitch_mm)
            d.Reverse = bool(reverse)
            d.MateAlignment = align

        def set_pitch(mate):
            # the mate is always born with 1 mm per turn, whatever RevolutionVal says (verified);
            # its dimension does take the pitch
            data = binding.wrap(mate.GetSpecificFeature2(), self._mod.IMate2)
            display = binding.wrap(data.DisplayDimension2(0), self._mod.IDisplayDimension)
            dim = binding.wrap(display.GetDimension2(0), self._mod.IDimension)
            dim.SetSystemValue3(mm_to_m(pitch_mm), 2, None)
            self._require_assembly().EditRebuild()
            got = binding.wrap(mate.GetDefinition(), self._mod.IScrewMateFeatureData).RevolutionVal
            if abs(m_to_mm(got) - pitch_mm) > 1e-6:
                return f"SolidWorks keeps {m_to_mm(got):g} mm per turn instead of {pitch_mm:g}"
            return None

        return {**self._build_mate("screw", sides, fill, after=set_pitch), "pitch_mm": pitch_mm}

    def add_linear_coupler_mate(self, comp_a: str, entity_a: str, comp_b: str, entity_b: str, ratio_a: float = 1.0,
                                ratio_b: float = 1.0, reverse: bool = False) -> dict:
        """Tie two translations together: a moves ratio_a while b moves ratio_b."""
        if ratio_a <= 0 or ratio_b <= 0:
            raise SolidWorksError("ratio_a and ratio_b must be above 0; reverse=True turns the direction round.")
        sides = self._pair(comp_a, entity_a, comp_b, entity_b)

        def fill(d):
            d.MateEntity1 = sides[0]["object"]._oleobj_
            d.MateEntity2 = sides[1]["object"]._oleobj_
            d.CouplerRatioNumerator = mm_to_m(ratio_a)
            d.CouplerRatioDenominator = mm_to_m(ratio_b)
            d.Reverse = bool(reverse)

        return {**self._build_mate("linear_coupler", sides, fill), "ratio": [ratio_a, ratio_b]}

    def add_hinge_mate(self, comp_a: str, axis_face_a: str, stop_face_a: str, comp_b: str, axis_face_b: str,
                       stop_face_b: str, angle_face_a: str | None = None, angle_face_b: str | None = None,
                       angle_deg: float | None = None, min_deg: float | None = None,
                       max_deg: float | None = None) -> dict:
        """Concentric + coincident in one mate, leaving one turn; optional angle limits."""
        axis = self._pair(comp_a, axis_face_a, comp_b, axis_face_b)
        stop = self._pair(comp_a, stop_face_a, comp_b, stop_face_b)
        for side in axis:
            self._need_surface(side, "The hinge axis takes cylindrical faces", "IsCylinder")
        limits = (angle_face_a, angle_face_b, min_deg, max_deg)
        if any(v is not None for v in limits) and any(v is None for v in limits):
            raise SolidWorksError("Angle limits need angle_face_a, angle_face_b, min_deg and max_deg together.")
        if angle_deg is not None and angle_face_a is None:
            raise SolidWorksError("angle_deg needs the angle faces and limits; or turn the hinge with an angle mate.")
        if angle_face_a is not None and not 0 <= min_deg < max_deg <= 360:
            raise SolidWorksError("The hinge limits must satisfy 0 <= min_deg < max_deg <= 360.")

        def fill(d):
            d.SetEntitiesToMate(0, _dispatches([s["object"] for s in axis]))
            d.SetEntitiesToMate(1, _dispatches([s["object"] for s in stop]))
            d.MateAlignment = ALIGNMENTS["closest"]
            d.AngleSelection = False

        asm = self._require_assembly()
        placements = [(c, self._transform_data(c)) for c in self._components(asm)]
        before = {m.Name for m in self._mates()}
        hinge = self._build_mate("hinge", axis, fill)
        if angle_face_a is None:
            return hinge
        # The hinge's own limits come out wrong through the API: it reads back other numbers and
        # does not turn at all (verified). A limit angle mate beside it does what they should.
        try:
            stop = self.add_limit_mate("angle", comp_a, angle_face_a, comp_b, angle_face_b, min_deg, max_deg, angle_deg)
        except SolidWorksError:
            self._undo_mate(asm, before, placements)
            raise
        return {**hinge, "limit_mate": stop["mate"], "dimension": stop.get("dimension"), "minimum": min_deg,
                "maximum": max_deg, "value": stop["value"], "placements": stop["placements"], "status": stop["status"]}

    def add_universal_joint_mate(self, comp_a: str, shaft_face_a: str, comp_b: str, shaft_face_b: str) -> dict:
        sides = self._pair(comp_a, shaft_face_a, comp_b, shaft_face_b)
        for side in sides:
            self._need_surface(side, "A universal joint takes the shafts' cylindrical faces", "IsCylinder")

        def fill(d):
            d.EntitiesToMate = _dispatches([s["object"] for s in sides])
            d.DefineJointPoint = False

        return self._build_mate("universal_joint", sides, fill)

    def add_cam_mate(self, cam: str, cam_face: str, follower: str, follower_entity: str,
                     alignment: str = "closest") -> dict:
        """A follower face or vertex riding on a cam. One face of the track is enough: SolidWorks takes
        the closed run of tangent faces it belongs to (naming them all makes the mate fail, verified)."""
        align = self._alignment(alignment)
        sides = self._pair(cam, cam_face, follower, follower_entity)

        def fill(d):
            d.SetEntitiesToMate(0, sides[0]["object"]._oleobj_)
            d.SetEntitiesToMate(1, sides[1]["object"]._oleobj_)
            d.MateAlignment = align

        return self._build_mate("cam", sides, fill)

    # --- reading, editing, freedom ---------------------------------------------

    def list_mates(self, component: str | None = None) -> dict:
        """Every mate: type, components, value, suppression and any error."""
        asm = self._require_assembly()
        only = self._component_by_name(asm, component).Name2 if component else None
        known, out = {c.Name2 for c in self._components(asm)}, []
        for feat in self._mates():
            entry = {"name": feat.Name, "suppressed": bool(self._is_suppressed(feat))}
            mate = binding.wrap(feat.GetSpecificFeature2(), self._mod.IMate2)
            if mate is not None:
                entry["type"] = MATE_NAMES.get(int(mate.Type), f"type {mate.Type}")
                names = []
                for i in range(mate.GetMateEntityCount()):
                    ent = binding.wrap(mate.MateEntity(i), self._mod.IMateEntity2)
                    comp = binding.wrap(ent.ReferenceComponent, self._mod.IComponent2) if ent is not None else None
                    name = comp.Name2 if comp is not None else None
                    if name and name.split("/")[0] not in known:  # the assembly's own plane, axis or origin
                        name = "assembly"
                    if name and name not in names:
                        names.append(name)
                entry["components"] = names
                entry["alignment"] = {0: "aligned", 1: "anti_aligned"}.get(int(mate.Alignment), "closest")
                display = binding.wrap(mate.DisplayDimension2(0), self._mod.IDisplayDimension)
                if display is not None:
                    dim = binding.wrap(display.GetDimension2(0), self._mod.IDimension)
                    si = dim.SystemValue
                    entry["dimension"] = dim.GetNameForSelection()
                    entry["value"] = round(math.degrees(si) if entry["type"] in ("angle", "hinge") else m_to_mm(si), 6)
                    entry.update(self._limits(mate, si))
            code, warning = feat.GetErrorCode2()
            if code:
                entry["error" if not warning else "warning"] = int(code)
            if only is None or only in entry.get("components", ()):
                out.append(entry)
        return {"ok": True, "count": len(out), "mates": out,
                "in_error": [m["name"] for m in out if "error" in m]}

    @staticmethod
    def _limits(mate, value: float) -> dict:
        """minimum and maximum of a limit mate in mm or degrees, {} for any other mate. SolidWorks keeps
        them as distances from the value the mate stands at."""
        kind = MATE_NAMES.get(int(mate.Type))
        if kind not in ("distance", "angle") or mate.MaximumVariation - mate.MinimumVariation < 1e-9:
            return {}
        out = math.degrees if kind == "angle" else m_to_mm
        return {"minimum": round(out(value + mate.MinimumVariation), 6), "maximum": round(out(value + mate.MaximumVariation), 6)}

    def edit_mate(self, name: str, distance_mm: float | None = None, angle_deg: float | None = None,
                  minimum: float | None = None, maximum: float | None = None, alignment: str | None = None,
                  flip: bool | None = None, lock_rotation: bool | None = None) -> dict:
        """Change a mate in place: its value, limits, alignment, side or rotation lock."""
        asm = self._require_assembly()
        feat = self._mate_by_name(name)
        mate = binding.wrap(feat.GetSpecificFeature2(), self._mod.IMate2)
        key = MATE_NAMES.get(int(mate.Type))
        allowed = {"distance": {"distance_mm", "minimum", "maximum", "alignment", "flip"},
                   "angle": {"angle_deg", "minimum", "maximum", "alignment", "flip"},
                   "concentric": {"alignment", "lock_rotation"}, "coincident": {"alignment"},
                   "parallel": {"alignment"}, "tangent": {"alignment"},
                   "profile_center": {"alignment", "flip", "lock_rotation"}}.get(key, set())
        asked = {k: v for k, v in {"distance_mm": distance_mm, "angle_deg": angle_deg, "minimum": minimum,
                                   "maximum": maximum, "alignment": alignment, "flip": flip,
                                   "lock_rotation": lock_rotation}.items() if v is not None}
        if not asked:
            raise SolidWorksError("Say what to change.")
        if set(asked) - allowed:
            raise SolidWorksError(f"A {key} mate has no {', '.join(sorted(set(asked) - allowed))} to change here; it takes "
                                  f"{', '.join(sorted(allowed)) or 'no edits (delete it and add it again)'}.")
        placements = [(c, self._transform_data(c)) for c in self._components(asm)]
        data = binding.wrap(feat.GetDefinition(), getattr(self._mod, MATES[key][1]))
        si = mm_to_m if key == "distance" else math.radians
        old = {}

        def put(attribute, value):
            old[attribute] = getattr(data, attribute)
            setattr(data, attribute, value)

        if alignment is not None:
            put("MateAlignment", self._alignment(alignment))
        if flip is not None:
            put("FlipDimension", bool(flip))
        if lock_rotation is not None:
            put("LockRotation", bool(lock_rotation))
        noun = "Distance" if key == "distance" else "Angle"
        if (minimum is not None or maximum is not None) and not data.IsAdvancedMate:
            raise SolidWorksError(f"'{name}' has no limits; add_limit_mate makes a mate that does.")
        value = distance_mm if key == "distance" else angle_deg
        if key in ("distance", "angle") and data.IsAdvancedMate:
            # writing the value alone drops the limits (verified): all three go in, the value first
            wanted = [getattr(data, noun) if value is None else si(value),
                      getattr(data, f"Maximum{noun}") if maximum is None else si(maximum),
                      getattr(data, f"Minimum{noun}") if minimum is None else si(minimum)]
            if not wanted[2] - 1e-12 <= wanted[0] <= wanted[1] + 1e-12 or not wanted[2] < wanted[1]:
                now, high, low = (round(math.degrees(v) if key == "angle" else m_to_mm(v), 6) for v in wanted)
                raise SolidWorksError(f"'{name}' would stand at {now:g} with limits {low:g} to {high:g}: the value must lie "
                                      "between them.")
            old.update({k: getattr(data, k) for k in (noun, "IsAdvancedMate", f"Maximum{noun}", f"Minimum{noun}")})
            for attribute, new in ((noun, wanted[0]), ("IsAdvancedMate", True), (f"Maximum{noun}", wanted[1]),
                                   (f"Minimum{noun}", wanted[2])):
                setattr(data, attribute, new)
        elif value is not None:
            put(noun, si(value))
        errors_before = self._mate_errors()
        done = feat.ModifyDefinition(data, self._model, None)
        asm.EditRebuild()
        bad = [n for n in self._mate_errors() if n not in errors_before]
        if not done or bad:
            data = binding.wrap(feat.GetDefinition(), getattr(self._mod, MATES[key][1]))
            for attribute, value in old.items():
                setattr(data, attribute, value)
            feat.ModifyDefinition(data, self._model, None)
            for comp, transform in placements:
                comp.Transform2 = self._transform_from_data(transform)
            asm.EditRebuild()
            why = f"it puts {', '.join(bad)} in error" if bad else "SolidWorks did not accept the change"
            raise SolidWorksError(f"'{name}' was left as it was: {why}.")
        entry = next(m for m in self.list_mates()["mates"] if m["name"] == feat.Name)
        return {"ok": True, "mate": entry, "changed": sorted(asked)}

    def fix_component(self, component: str, fixed: bool = True) -> dict:
        """Fix a component where it stands, or float it so mates can move it."""
        asm = self._require_assembly()
        comp = self._component_by_name(asm, component)
        self._model.ClearSelection2(True)
        selmgr = binding.wrap(self._model.SelectionManager, self._mod.ISelectionMgr)
        if not comp.Select4(False, selmgr.CreateSelectData(), False):
            raise SolidWorksError(f"Could not select component '{comp.Name2}'.")
        asm.FixComponent() if fixed else asm.UnfixComponent()
        self._model.ClearSelection2(True)
        if bool(comp.IsFixed()) != bool(fixed):
            raise SolidWorksError(f"SolidWorks did not {'fix' if fixed else 'float'} '{comp.Name2}'.")
        return {"ok": True, "component": comp.Name2, "fixed": bool(fixed), "status": self._constrained(comp)}

    def component_freedom(self) -> dict:
        """Which components are fixed, fully defined or still free to move, and any mates in error."""
        asm = self._require_assembly()
        status = {c.Name2: self._constrained(c) for c in self._components(asm)}
        # SolidWorks calls a part that a limit mate holds 'fully defined', though it still moves
        limited = [m for m in self.list_mates()["mates"] if "maximum" in m and not m["suppressed"]]
        return {"ok": True, "components": status,
                "free": [n for n, s in status.items() if s == "under defined"],
                **({"moves_within_limits": {m["name"]: {k: m[k] for k in ("components", "minimum", "maximum")}
                                            for m in limited}} if limited else {}),
                "mate_errors": sorted(self._mate_errors())}
