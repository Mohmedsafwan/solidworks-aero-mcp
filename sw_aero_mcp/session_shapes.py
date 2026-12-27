"""Batch 6a: draft, dome, scale, wrap, sweep and loft cuts, point patterns; undo and other work on the
feature tree; showing and suppressing components.

Mixin for AeroSession. Faces are picked by a point on them, as in session_surfaces. Every tool measures
its result and refuses one that changed nothing.
"""

import itertools
import math
import os

from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_surfaces import _points

SW_DOC_PART, SW_DOC_ASSEMBLY, SW_DOC_DRAWING = 1, 2, 3
SCALE_ABOUT = {"centroid": 0, "origin": 1}  # swScaleType_e
WRAP = {"emboss": 0, "deboss": 1, "scribe": 2}  # swWrapSketchType_e
ROLL_TO_END, ROLL_BEFORE, ROLL_AFTER = 1, 3, 4  # swMoveRollbackBarTo_e
OPEN_SILENT = 1
FOLDER_CONTAINING = 2  # swFeatureTreeFolderType_e
FOLDER_END = "___EndTag___"
UNDO_TRIES = 25  # SolidWorks actions that change nothing to see, skipped in one step
# changes SolidWorks keeps no undo step for, or one that does not show; and calls that change nothing
UNRECORDED = {"rename_feature", "group_features", "roll_back", "suppress_feature", "set_equation", "set_equations",
              "delete_equation", "set_custom_properties", "delete_custom_property", "add_configuration",
              "activate_configuration", "delete_configuration", "set_appearance", "show_components",
              "suppress_components", "fix_component", "add_comment", "rename_dimension", "rename_body", "show_bodies",
              "rename_configuration", "ungroup_features", "set_units", "save_view", "display_state", "rename_component",
              "set_component_configuration", "exclude_from_bom", "set_flexible", "show_exploded", "rename_sheet", "set_layer",
              "add_datum", "edit_gtol", "delete_gdt", "add_part_datum", "add_part_dimension", "add_part_gtol",
              "auto_tolerance_part", "insert_part_tolerances",
              # sketches: undo takes back what is drawn in them, never the sketch itself
              "add_sketch", "add_profile_sketch", "add_3d_sketch", "add_airfoil_sketch", "add_section_sketch", "add_slot_sketch",
              "add_polygon_sketch", "add_ellipse_sketch", "add_equation_curve", "add_conic_sketch", "sketch_from_face", "sketch_from_edges",
              "import_dxf", "add_sketch_relation", "delete_sketch_relation", "define_sketch", "set_construction",
              "add_live_section", "add_mate_reference", "override_mass", "selection_set", "design_binder", "picture_on_face", "annotation_views",
              "set_light", "set_display", "set_drafting_standard", "set_envelope", "set_lightweight", "isolate_components", "make_speedpak",
              "format_edges", "change_sheet", "run_macro", "design_study"}
# their many small steps in a sketch become one, or undo would leave it half done
ONE_STEP = {"offset_sketch", "trim_sketch", "extend_sketch", "split_sketch", "round_sketch", "mirror_sketch", "pattern_sketch", "move_in_sketch",
            "add_sketch_dimension", "add_station_planes"}
READING = ("get_", "list_", "check_", "read_", "measure_", "inspect_", "component_freedom", "screenshot", "section_",
           "material_info", "export", "save_", "mass_report", "wetted_", "area_", "draft_analysis", "thickness_", "measure",
           "whats_wrong", "rebuild_times", "feature_info", "highlight", "document_info", "convert_files", "set_view",
           "component_tree", "iso_fit", "general_tolerance", "tolerance_stack", "position_tolerance", "flat_pattern", "tube_", "find_",
           "assembly_report", "internal_volume", "simplify_part", "mirror_part", "compare_", "estimate_cost", "edge_deviation",
           "inspection_sheet", "search_library", "library_sizes", "animate", "trace_path", "export_3d",
           "next_part_number", "frame_analysis", "beam_check", "column_check", "panel_check", "fastener_check", "lug_check", "fatigue_life",
           "mount_check", "pressure_check", "wall_heat", "thermal_growth", "laminate_check", "bearing_life", "sheet_gauge", "cutting_data",
           "duct_flow", "airfoil_", "buoyancy", "modelling_guide")
COMPONENT_SUPPRESSED, COMPONENT_RESOLVED, SUPPRESSION_OK = 0, 2, 2
CURVE_TYPES = {"ProfileFeature": "SKETCH", "3DProfileFeature": "SKETCH"}  # anything else: a reference curve


def _factors(factor) -> list:
    """[x, y, z] scale factors from one number or three; pure, unit-tested."""
    values = list(factor) if isinstance(factor, (list, tuple)) else [factor] * 3
    try:
        values = [float(v) for v in values]
    except (TypeError, ValueError):
        values = []
    if len(values) != 3 or min(values) <= 0:
        raise SolidWorksError(f"factor is one number above 0, or three [x, y, z] (got {factor!r}).")
    return values


def _changes(before: dict, after: dict) -> dict:
    """What differs between two _state() readings: {'added': [...], 'removed': [...], 'changed': [...]};
    empty when nothing does. Pure, unit-tested."""
    out = {"added": [k for k in after if k not in before], "removed": [k for k in before if k not in after],
           "changed": [k for k in after if k in before and after[k] != before[k]]}
    return {k: v for k, v in out.items() if v}


class ShapeTools:
    # --- shapes ------------------------------------------------------------------

    def _volume(self) -> float:
        return sum(b.GetMassProperties(1.0)[3] for b in self._part_bodies()) * 1e9

    def _need_solid(self) -> float:
        self._require_part()
        if not self._part_bodies():
            raise SolidWorksError("The part has no solid body.")
        return self._volume()

    def _shaped(self, before: set, volume: float, what: str, name: str, hint: str, sign: int = 0) -> dict:
        """_made, and the volume must have changed (sign: only up, or only down)."""
        result = self._made(before, what, name, hint)
        change = self._volume() - volume
        if abs(change) < 1e-6 * max(1.0, volume) or change * sign < 0:
            raise SolidWorksError(f"The {what} changed nothing. {hint}" if abs(change) < 1e-6 * max(1.0, volume)
                                  else f"The {what} went the wrong way ({change:+.3f} mm3). {hint}")
        return {**result, "volume_change_mm3": round(change, 4)}

    def add_draft(self, faces_mm: list, angle_deg: float, neutral_face_mm: list | None = None,
                  neutral_plane: str | None = None, flip: bool = False, name: str = "Draft") -> dict:
        """Tilt faces by an angle about where they meet a neutral face or plane, which keeps its size."""
        if (neutral_face_mm is None) == (neutral_plane is None):
            raise SolidWorksError("Give neutral_face_mm or neutral_plane, one of the two.")
        if not 0 < angle_deg < 60:
            raise SolidWorksError("angle_deg must lie between 0 and 60.")
        volume = self._need_solid()
        faces = [self._near("face", p, "solid") for p in _points(faces_mm, "faces_mm")]
        neutral = self._near("face", neutral_face_mm, "solid") if neutral_plane is None else self._named_plane(neutral_plane)[0]
        before = self._start()
        if neutral_plane is None:
            self._select(neutral, False, 1)
        elif not neutral.Select2(False, 1):
            raise SolidWorksError(f"Could not select the plane '{neutral_plane}'.")
        for f in faces:
            self._select(f, True, 2)
        # SolidWorks pulls along the neutral normal, which on a face points away from the material
        reverse = bool(flip) == (neutral_plane is not None)
        self._fm().InsertMultiFaceDraft(math.radians(angle_deg), reverse, False, 0, False, False)
        return self._shaped(before, volume, "draft", name, "The faces must cross the neutral face or plane (or its "
                            "extension), and not be parallel to it; draft before filleting.")

    def add_dome(self, face_mm: list, height_mm: float, concave: bool = False, elliptical: bool = False,
                 name: str = "Dome") -> dict:
        """A dome on a face: outwards, or hollowed into the part with concave=True."""
        if height_mm <= 0:
            raise SolidWorksError("height_mm must be above 0; concave=True goes into the part.")
        volume = self._need_solid()
        face = self._near("face", face_mm, "solid")
        before = self._start()
        self._select(face, False, 1)
        self._model.InsertDome(mm_to_m(height_mm), bool(concave), bool(elliptical))
        return self._shaped(before, volume, "dome", name, "Try a lower height; elliptical domes need a round face.",
                            -1 if concave else 1)

    def scale_body(self, factor, about: str = "centroid", name: str = "Scale") -> dict:
        """Scale the part's solid by one factor, or by [x, y, z] factors."""
        if about not in SCALE_ABOUT:
            raise SolidWorksError(f"about must be one of {', '.join(SCALE_ABOUT)}.")
        f = _factors(factor)
        volume = self._need_solid()
        if len(self._part_bodies()) > 1:
            raise SolidWorksError("The part has several solid bodies: combine_bodies first, or scale before splitting.")
        before = self._start()
        self._fm().InsertScale(SCALE_ABOUT[about], len(set(f)) == 1, *f)
        result = self._made(before, "scale", name)
        ratio, wanted = self._volume() / volume, math.prod(f)
        if abs(ratio - wanted) > 1e-3 * wanted:
            raise SolidWorksError(f"The volume grew {ratio:.5f} times, not {wanted:.5f}.")
        return {**result, "volume_ratio": round(ratio, 6)}

    def wrap_sketch(self, sketch: str, faces_mm: list, depth_mm: float = 1.0, kind: str = "emboss",
                    name: str = "Wrap") -> dict:
        """Wrap a closed sketch round faces: raised, sunk or as lines only."""
        if kind not in WRAP:
            raise SolidWorksError(f"kind must be one of {', '.join(WRAP)}.")
        if depth_mm <= 0:
            raise SolidWorksError("depth_mm must be above 0.")
        volume = self._need_solid()
        faces = [self._near("face", p, "solid") for p in _points(faces_mm, "faces_mm")]
        count = sum(len(b.GetFaces() or ()) for b in self._part_bodies())
        hint = "The sketch must be closed and lie over the picked face, on a plane that does not cut it."
        for method in (0, 1):  # analytical first; the spline method also takes free-form faces
            before = self._start()
            for f in faces:
                self._select(f, True, 1)
            self._select_sketch(sketch, True, 4)
            self._fm().InsertWrapFeature2(WRAP[kind], mm_to_m(depth_mm), False, method, 5)
            if self._new_features_since(before):
                break
        if kind != "scribe":
            return self._shaped(before, volume, "wrap", name, hint, -1 if kind == "deboss" else 1)
        result = self._made(before, "wrap", name, hint)
        now = sum(len(b.GetFaces() or ()) for b in self._part_bodies())
        if now <= count:
            raise SolidWorksError(f"The wrap scribed nothing. {hint}")
        return {**result, "faces_before": count, "faces_after": now}

    def _select_curve(self, name: str, mark: int) -> None:
        """A sketch or a reference curve (helix, projected or composite curve) by name, appended."""
        feat = self._feature_by_name(name)
        kind = CURVE_TYPES.get(feat.GetTypeName2(), "REFERENCECURVES")
        if not self._ext().SelectByID2(feat.Name, kind, 0, 0, 0, True, mark, None, 0):
            raise SolidWorksError(f"'{name}' is not a sketch or curve that can be a path.")

    def add_sweep(self, path: str, diameter_mm: float | None = None, profile_sketch: str | None = None,
                  wall_mm: float | None = None, merge: bool = True, name: str = "Sweep") -> dict:
        """A solid along a path (sketch, 3D sketch, helix, curve): a round rod, a tube, or a profile sketch."""
        if (diameter_mm is None) == (profile_sketch is None):
            raise SolidWorksError("Give diameter_mm (a round rod or tube) or profile_sketch, one of the two.")
        if diameter_mm is not None and diameter_mm <= 0:
            raise SolidWorksError("diameter_mm must be above 0.")
        if wall_mm is not None and (wall_mm <= 0 or diameter_mm is None or wall_mm * 2 >= diameter_mm):
            raise SolidWorksError("wall_mm goes with diameter_mm, the outside of the tube, and is above 0 and below half of it.")
        self._require_part()
        volume = self._volume() if self._part_bodies() else 0.0
        before = self._start()
        if profile_sketch:
            self._select_sketch(profile_sketch, True, 1)
        self._select_curve(path, 4)
        bore = (diameter_mm or 0.0) - 2 * (wall_mm or 0.0)  # SolidWorks puts the wall outside the circle it is given
        self._fm().InsertProtrusionSwept4(False, False, 0, False, False, 0, 0, wall_mm is not None, mm_to_m(wall_mm or 0.0),
                                          0.0, 0, 0, merge, True, True, 0.0, True, diameter_mm is not None, mm_to_m(bore), 0)
        return self._shaped(before, volume, "sweep", name, "The path must have no bend tighter than half the profile's "
                            "width and must not cross itself; a profile sketch is closed and lies at the path's start, "
                            "across it.", 1)

    def add_sweep_cut(self, path: str, diameter_mm: float | None = None, profile_sketch: str | None = None,
                      name: str = "SweepCut") -> dict:
        """Cut along a path (sketch, 3D sketch, helix, curve): a round groove, or a profile sketch."""
        if (diameter_mm is None) == (profile_sketch is None):
            raise SolidWorksError("Give diameter_mm (a round cut) or profile_sketch, one of the two.")
        if diameter_mm is not None and diameter_mm <= 0:
            raise SolidWorksError("diameter_mm must be above 0.")
        volume = self._need_solid()
        before = self._start()
        if profile_sketch:
            self._select_sketch(profile_sketch, True, 1)
        self._select_curve(path, 4)
        self._fm().InsertCutSwept5(False, True, 0, False, False, 0, 0, False, 0.0, 0.0, 0, 0, True, True, 0.0, True,
                                   True, True, False, diameter_mm is not None, mm_to_m(diameter_mm or 0.0), 0)
        return self._shaped(before, volume, "sweep cut", name, "The path must run through the part, without bends "
                            "tighter than the profile, and the groove must not just touch a face along its side; a "
                            "profile sketch lies at the path's start, across it.", -1)

    def add_loft_cut(self, sketches: list, guide_curves: list | None = None, name: str = "LoftCut") -> dict:
        """Cut away the loft through closed sketches, in order."""
        if len(sketches or ()) < 2:
            raise SolidWorksError("A loft cut needs at least 2 sketches.")
        volume = self._need_solid()
        sections = [(s, self._loft_pick_point(s)) for s in sketches]
        with self._kept_view():
            for turned in (False, True):  # once more from a slanted view, as in _loft
                if turned:
                    self._model.ShowNamedView2("*Trimetric", -1)
                before = self._start()
                self._select_sections(sections, 1)
                for g in guide_curves or ():
                    self._select_curve(g, 2)
                self._fm().InsertCutBlend(False, True, False, 1.0, 0, 0, False, 0.0, 0.0, 0, True, True)
                if self._new_features_since(before):
                    break
        return self._shaped(before, volume, "loft cut", name, "Each sketch must be one closed loop, and the loft must "
                            "cross the part.", -1)

    def add_point_pattern(self, features: list, points_mm: list | None = None, sketch: str | None = None,
                          name: str = "PointPattern") -> dict:
        """Copy features to the points of a sketch, or to points given on a flat face."""
        if (points_mm is None) == (sketch is None):
            raise SolidWorksError("Give points_mm or sketch, one of the two.")
        seeds = [self._history_feature(f) for f in ([features] if isinstance(features, str) else features or ())]
        if not seeds:
            raise SolidWorksError("Name the features to copy.")
        volume = self._need_solid()
        if points_mm is not None:
            points = _points(points_mm, "points_mm")
            sketch = self._sketch_points(points, f"{name}_Points")
        count = sum(1 for p in binding.wrap(self._sketch_by_name(sketch).GetSpecificFeature2(),
                                            self._mod.ISketch).GetSketchPoints2() or ())
        if not count:
            raise SolidWorksError(f"The sketch '{sketch}' has no points.")
        before = self._start()
        for seed in seeds:
            if not seed.Select2(True, 4):
                raise SolidWorksError(f"Could not select '{seed.Name}'.")
        self._select_sketch(sketch, True, 64)
        self._fm().FeatureSketchDrivenPattern(True, False)
        result = self._shaped(before, volume, "point pattern", name, "Do the copies land in the material? The centre of "
                              "the feature goes to each point.")
        return {**result, "sketch": sketch, "copies": count}

    def _sketch_points(self, points: list, name: str) -> str:
        """A sketch of fixed points on the flat face under the first one."""
        face = self._near("face", points[0], "solid")
        if not binding.wrap(face.GetSurface(), self._mod.ISurface).IsPlane():
            raise SolidWorksError(f"The face at {points[0]} is not flat; draw the points with a sketch of your own.")
        known = self._profile_feature_names()
        self._model.ClearSelection2(True)
        self._select(face, False)
        sk = binding.wrap(self._model.SketchManager, self._mod.ISketchManager)
        flat = binding.wrap(self._open_face_sketch(sk, "picked").ModelToSketchTransform, self._mod.IMathTransform)
        try:
            sk.AddToDB = True
            drawn = []
            for p in points:
                u, v, off = self._to_model_mm(flat, *(mm_to_m(c) for c in p))
                if abs(off) > 0.01:
                    raise SolidWorksError(f"{p} lies {abs(off):g} mm off the face of the first point.")
                drawn.append(sk.CreatePoint(mm_to_m(u), mm_to_m(v), 0.0))
            self._model.ClearSelection2(True)
            for d in drawn:
                binding.wrap(d, self._mod.ISketchPoint).Select4(True, None)
            self._model.SketchAddConstraints("sgFIXED")
        finally:
            sk.AddToDB = False
            self._model.ClearSelection2(True)
            sk.InsertSketch(True)
        feat = self._history_feature((self._profile_feature_names() - known).pop())
        feat.Name = name
        return feat.Name

    # --- the feature tree ----------------------------------------------------------

    def list_features(self) -> dict:
        """The base list, with folders and the rollback bar shown as such."""
        result = super().list_features()
        by_name = {f.Name: f for f in self._history()}
        folder, listed = None, []
        for entry in result["features"]:
            if entry["type"] == "FtrFolder":
                folder = None if entry["name"].endswith(FOLDER_END) else entry["name"]
                if folder is None:
                    continue
            elif folder:
                entry["folder"] = folder
            if by_name[entry["name"]].IsRolledBack():
                entry["rolled_back"] = True
            listed.append(entry)
        return {**result, "count": len(listed), "features": listed}

    _unrecorded = None  # (document, tool) when the last change here left no undo step

    def run_guarded(self, method, *args, **kwargs):
        name = getattr(method, "__name__", "")
        ext = self._ext() if name in ONE_STEP and self._model is not None else None
        if ext is not None:
            ext.StartRecordingUndoObject()
        try:
            result = super().run_guarded(method, *args, **kwargs)
        finally:
            if ext is not None:
                ext.FinishRecordingUndoObject2(name.replace("_", " "), False)
        if name in UNRECORDED:
            self._unrecorded = (self._model.GetTitle(), name) if self._model is not None else None
        elif name != "undo" and not name.startswith(READING):
            self._unrecorded = None
        return result

    def _state(self) -> dict:
        """What a person sees of the active document, for undo to tell a change by."""
        model = self._require_model()
        kind, out = int(model.GetType()), {}
        if kind == SW_DOC_DRAWING:
            dwg = binding.wrap(model, self._mod.IDrawingDoc)
            out["sheets"] = tuple(dwg.GetSheetNames() or ())
            for v in self._views(dwg):
                out[v.GetName2()] = (tuple(round(c, 5) for c in v.GetOutline() or ()), v.GetAnnotationCount())
            out["sheet notes"] = binding.wrap(dwg.GetFirstView(), self._mod.IView).GetAnnotationCount()
            return out
        for f in self._iter_features():
            if f.Name.endswith(FOLDER_END):
                continue
            dims = tuple((d["name"], d["value"]) for d in self._dimension_entries(f))
            out[f.Name] = (self._is_suppressed(f), bool(f.IsRolledBack()), dims, self._drawn_state(f) if kind == SW_DOC_PART else None)
        out["colour"] = tuple(round(c, 4) for c in model.MaterialPropertyValues or ())
        out["configuration"] = binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration).Name
        if kind == SW_DOC_PART:
            name = binding.wrap(model, self._mod.IPartDoc).GetMaterialPropertyName2("", "")
            out["material"] = name[0] if isinstance(name, tuple) else name
            notes, raw = [], model.GetFirstAnnotation2()  # tolerances, notes and sizes put on the part itself
            while raw is not None:
                ann = binding.wrap(raw, self._mod.IAnnotation)
                notes.append((ann.GetName(), int(ann.GetType())))
                raw = ann.GetNext3()
            out["annotations"] = tuple(sorted(notes))
        else:
            for c in self._components(self._require_assembly()):
                out[c.Name2] = (int(c.GetSuppression2()), int(c.Visible), bool(c.IsFixed()),
                                tuple(round(v, 7) for v in self._transform_data(c) or ()))
        return out

    def _drawn_state(self, feature):
        """The lines, arcs and relations of a sketch, cheaply; None for another feature."""
        if feature.GetTypeName2() not in CURVE_TYPES:
            return None
        sk = binding.wrap(feature.GetSpecificFeature2(), self._mod.ISketch)
        relations = binding.wrap(sk.RelationManager, self._mod.ISketchRelationManager).GetRelationsCount(0)
        numbers = [c for data in (sk.GetLines2(0), sk.GetLines2(1), sk.GetArcs2()) for c in data or ()]
        return len(sk.GetSketchSegments() or ()), relations, hash(tuple(round(c, 7) for c in numbers))

    def undo(self, steps: int = 1) -> dict:
        """Undo the last visible changes of the active document, one per step, also a person's."""
        if not 1 <= int(steps) <= 20:
            raise SolidWorksError("steps must lie between 1 and 20.")
        model = self._require_model()
        skipped, self._unrecorded = self._unrecorded, None
        if skipped and skipped[0] == model.GetTitle():
            raise SolidWorksError(f"The last change was {skipped[1]}, for which SolidWorks keeps no undo step: undo would "
                                  "take back the change before it. Reverse it with its own tool (a new sketch: delete_feature), or call "
                                  "undo again to go on.")
        model.ClearSelection2(True)
        first = last = self._state()
        absorbed = {}
        if int(model.GetType()) == SW_DOC_PART:
            absorbed = {f.Name: [s.Name for s in self._sub_features(f) if s.GetTypeName2() in CURVE_TYPES]
                        for f in self._history()}
        done = 0
        for _ in range(int(steps)):
            for _ in range(UNDO_TRIES):
                model.EditUndo2(1)
                now = self._state()
                if now != last:
                    break
            else:
                break
            last, done = now, done + 1
        if not done:
            raise SolidWorksError("SolidWorks has nothing to undo that shows in this document. For an older step use "
                                  "delete_feature, set_dimension or roll_back.")
        if int(model.GetType()) == SW_DOC_DRAWING:
            model.GraphicsRedraw2()
        else:
            model.ForceRebuild3(False)
        difference = _changes(first, self._state())
        # the sketch of an undone feature is an action of its own, which SolidWorks leaves in the tree
        left = [s for f in difference.get("removed", ()) for s in absorbed.get(f, ()) if s in last]
        result = {"ok": True, "steps": done, **difference}
        if left:
            result["sketches_left"] = left
        if int(model.GetType()) == SW_DOC_PART and self._part_bodies():
            result["mass_properties"] = self.get_mass_properties()["mass_properties"]
        return result

    def roll_back(self, feature: str | None = None, after: bool = False) -> dict:
        """Move the rollback bar to just before (or after) a feature; without a name back to the end."""
        self._require_part()
        fm = self._fm()
        if feature is None:
            moved = fm.EditRollback(ROLL_TO_END, "")
        else:
            moved = fm.EditRollback(ROLL_AFTER if after else ROLL_BEFORE, self._history_feature(feature).Name)
        entries = self.list_features()["features"]
        back = [e["name"] for e in entries if e.get("rolled_back")]
        if feature is not None and (feature in back) == bool(after) or feature is None and back:
            raise SolidWorksError(f"SolidWorks did not move the rollback bar{'' if moved else ' (it refused)'}.")
        result = {"ok": True, "active": [e["name"] for e in entries if not e.get("rolled_back")], "rolled_back": back}
        if self._part_bodies():
            result["mass_properties"] = self.get_mass_properties()["mass_properties"]
        return result

    def rename_feature(self, name: str, new_name: str) -> dict:
        """Give a feature, sketch or plane another name; its dimensions and equations follow."""
        model = self._require_part_or_assembly()
        new_name = str(new_name).strip()
        if not new_name or any(c in new_name for c in '@/"\\'):
            raise SolidWorksError("A feature name cannot be empty or hold @ / \\ or a double quote.")
        feat = self._feature_by_name(name)
        old = feat.Name
        if any(f.Name.lower() == new_name.lower() and f.Name != old for f in self._iter_features()):
            raise SolidWorksError(f"There is a '{new_name}' already.")
        feat.Name = new_name
        if feat.Name != new_name:
            raise SolidWorksError(f"SolidWorks keeps the name '{feat.Name}'.")
        rebuilt = bool(model.ForceRebuild3(False))
        return {"ok": True, "feature": new_name, "was": old, "rebuild_ok": rebuilt,
                "dimensions": [d["name"] for d in self._dimension_entries(feat)]}

    def group_features(self, features: list, folder: str) -> dict:
        """Put consecutive features in a folder of the feature tree."""
        self._require_part()
        feats = [self._history_feature(f) for f in features or ()]
        folder = str(folder).strip()
        if not feats or not folder:
            raise SolidWorksError("Name the features to group, and the folder.")
        if any(f.Name.lower() == folder.lower() for f in self._iter_features()):
            raise SolidWorksError(f"There is a '{folder}' already.")
        # SolidWorks would quietly move features that lie apart next to each other, and rebuild in that order
        named = {f.Name for f in feats}
        own = named | {s.Name for f in feats for s in self._sub_features(f)}
        order = [f.Name for f in self._history()]
        places = [order.index(n) for n in named]
        between = [n for n in order[min(places):max(places)] if n not in own]
        if between:
            raise SolidWorksError(f"Only features that follow each other fit in one folder; between them lie "
                                  f"{', '.join(n for n in between if not n.endswith(FOLDER_END)) or 'a folder end'}. "
                                  "reorder_feature brings them together.")
        self._model.ClearSelection2(True)
        for f in feats:
            if not f.Select2(True, 0):
                raise SolidWorksError(f"Could not select '{f.Name}'.")
        made = binding.wrap(self._fm().InsertFeatureTreeFolder2(FOLDER_CONTAINING), self._mod.IFeature)
        self._model.ClearSelection2(True)
        if made is None:
            raise SolidWorksError("SolidWorks could not make the folder: are the features in a folder already?")
        made.Name = folder
        inside = [binding.wrap(f, self._mod.IFeature).Name for f in
                  binding.wrap(made.GetSpecificFeature2(), self._mod.IFeatureFolder).GetFeatures() or ()]
        return {"ok": True, "folder": made.Name, "features": inside,
                **({"left_out": sorted(named - set(inside))} if named - set(inside) else {})}

    # --- views and bodies ------------------------------------------------------------

    def section_screenshot(self, path: str, plane: str = "front", offset_mm: float = 0.0, flip: bool = False,
                           view: str | None = None, zoom_mm: list | None = None) -> dict:
        """A picture of the part or assembly cut open at a plane; the model itself is not cut."""
        model = self._require_part_or_assembly()
        cut = self._any_plane(plane)
        manager = binding.wrap(model.ModelViewManager, self._mod.IModelViewManager)
        data = binding.wrap(manager.CreateSectionViewData(), self._mod.ISectionViewData)
        turn = binding.wrap(binding.wrap(cut.GetSpecificFeature2(), self._mod.IRefPlane).Transform, self._mod.IMathTransform).ArrayData
        normal, origin = [float(c) for c in turn[6:9]], turn[9:12]
        data.FirstPlane = cut
        data.FirstOffset = mm_to_m(offset_mm)
        data.FirstReverseDirection = bool(flip)
        at = [m_to_mm(o) + n * offset_mm for o, n in zip(origin, normal)]
        whole = self.get_bounding_box if int(model.GetType()) == SW_DOC_PART else self.get_assembly_bounding_box
        box = whole()["bounding_box_mm"]
        corners = [[box[k][i] for i, k in enumerate(ks)] for ks in itertools.product(("min_mm", "max_mm"), repeat=3)]
        reach = [sum((c[i] - at[i]) * normal[i] for i in range(3)) for c in corners]
        if min(reach) >= -1e-3 or max(reach) <= 1e-3:
            raise SolidWorksError(f"The plane '{plane}' {offset_mm:+g} mm does not cut the model: it reaches from "
                                  f"{offset_mm + min(reach):.2f} to {offset_mm + max(reach):.2f} mm there.")
        model.ClearSelection2(True)
        if not manager.CreateSectionView(data):
            raise SolidWorksError(f"SolidWorks could not cut the view at '{plane}' {offset_mm:+g} mm.")
        try:
            look = [-c for c in normal] if flip else normal  # straight onto the cut
            shot = self.screenshot(path, view or "iso", zoom_mm, False, None if view else list(look))
        finally:
            manager.RemoveSectionView()
            model.GraphicsRedraw2()
        return {**shot, "cut_through_mm": [round(c, 4) + 0.0 for c in at], "cut_normal": [round(c, 6) + 0.0 for c in normal]}

    def save_body(self, body: str, path: str, keep_open: bool = False) -> dict:
        """Save one body as a part file of its own, linked to this part."""
        part = self._require_part()
        title = self._model.GetTitle()
        target = os.path.abspath(path)
        if not target.lower().endswith(".sldprt"):
            raise SolidWorksError("Save a body as .sldprt; for STEP or STL open that part and use export.")
        if os.path.exists(target):
            raise SolidWorksError(f"{target} exists already: choose another name.")
        if not self._model.GetPathName():
            raise SolidWorksError("save_part this part first: the new part is linked to its file.")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        picked = self._body_by_name(body)
        self._model.ClearSelection2(True)
        if not picked.Select2(False, self._mark(0)):
            raise SolidWorksError(f"Could not select the body '{body}'.")
        volume = picked.GetMassProperties(1.0)[3] * 1e9 if int(picked.GetType()) == 0 else None
        ok, errors, _ = part.SaveToFile3(target, 1, 0, False, "", 0, 0)
        doc = next((d for d in self._open_documents() if os.path.normcase(d.GetPathName()) == os.path.normcase(target)), None)
        if not ok or doc is None or not os.path.isfile(target):
            raise SolidWorksError(f"SolidWorks could not save '{body}' to {target} (error {errors}).")
        bodies = [binding.wrap(b, self._mod.IBody2) for b in
                  binding.wrap(doc, self._mod.IPartDoc).GetBodies2(-1, False) or ()]
        saved = sum(b.GetMassProperties(1.0)[3] for b in bodies if int(b.GetType()) == 0) * 1e9
        new_title = doc.GetTitle()
        if keep_open:
            self._model = doc
        else:
            doc = None
            self._sw.CloseDoc(new_title)
            self._sw.ActivateDoc3(title, False, 1, 0)
        if volume is not None and abs(saved - volume) > 1e-4 * max(1.0, volume):
            raise SolidWorksError(f"The saved part has {saved:.3f} mm3, the body {volume:.3f}: check {target}.")
        result = {"ok": True, "path": target, "bytes": os.path.getsize(target), "active": new_title if keep_open else title}
        return {**result, **({"volume_mm3": round(saved, 4)} if volume is not None else {})}

    def open_part(self, path: str, allow_large: bool = False) -> dict:
        """The base call, but silent: a part that refers to another file, such as one save_body made, otherwise waits
        for ever on SolidWorks' question which documents to open with it."""
        abs_path, imported = self._native_or_neutral(path, "sldprt", "a part", allow_large)
        if not imported:
            self._ensure().OpenDoc6(abs_path, SW_DOC_PART, OPEN_SILENT, "", 0, 0)
        return super().open_part(path, allow_large)

    # --- components --------------------------------------------------------------------

    def _component_states(self, asm) -> dict:
        comps = self._components(asm)
        return {"hidden": [c.Name2 for c in comps if not c.IsSuppressed() and int(c.Visible) == 0],
                "suppressed": [c.Name2 for c in comps if c.IsSuppressed()]}

    def show_components(self, components: list, visible: bool = True, only: bool = False) -> dict:
        """Show or hide components; only=True shows these and hides all the others."""
        asm = self._require_assembly()
        named = [self._component_by_name(asm, c) for c in ([components] if isinstance(components, str) else components or ())]
        if not named:
            raise SolidWorksError("Name the components.")
        if only and not visible:
            raise SolidWorksError("only=True goes with visible=True.")
        names = {c.Name2 for c in named}
        todo = [(c, visible) for c in named]
        if only:
            todo += [(c, False) for c in self._components(asm)
                     if c.Name2 not in names and not any(n.startswith(c.Name2 + "/") for n in names)]
        for comp, wanted in todo:
            if comp.IsSuppressed():
                if comp.Name2 in names:
                    raise SolidWorksError(f"'{comp.Name2}' is suppressed: suppress_components(suppress=False) first.")
                continue
            comp.Visible = 1 if wanted else 0
            if int(comp.Visible) != int(wanted):
                raise SolidWorksError(f"SolidWorks did not {'show' if wanted else 'hide'} '{comp.Name2}'.")
        self._model.GraphicsRedraw2()
        return {"ok": True, **self._component_states(asm)}

    def suppress_components(self, components: list, suppress: bool = True) -> dict:
        """Take components out of the assembly (mass, mates, checks) without deleting them, or bring them back."""
        asm = self._require_assembly()
        named = [self._component_by_name(asm, c) for c in ([components] if isinstance(components, str) else components or ())]
        if not named:
            raise SolidWorksError("Name the components.")
        errors = self._mate_errors()
        state = COMPONENT_SUPPRESSED if suppress else COMPONENT_RESOLVED
        for comp in named:
            if int(comp.SetSuppression2(state)) != SUPPRESSION_OK or bool(comp.IsSuppressed()) != bool(suppress):
                raise SolidWorksError(f"SolidWorks did not {'suppress' if suppress else 'bring back'} '{comp.Name2}'.")
        asm.EditRebuild()
        new = sorted(m for m in self._mate_errors() if m not in errors)
        return {"ok": True, **self._component_states(asm), **({"mate_errors": new} if new else {})}
