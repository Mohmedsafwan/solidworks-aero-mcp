"""Batch 7b: measuring, checking and looking up; names, comments, units, views, copies and file conversion;
the structure of an assembly.

Mixin for AeroSession.
"""

import math
import os
import re

from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_sheets import SHEET_VIEWS
from .session_surfaces import _point, _points

SW_DOC_PART, SW_DOC_ASSEMBLY, SW_DOC_DRAWING = 1, 2, 3
DOCUMENTS = {".sldprt": 1, ".sldasm": 2, ".slddrw": 3}
PICK_MM = 0.05
CIRCLES = {"center": 0, "min": 1, "max": 2}  # swMeasureArcCircleOption_e
UNIT_SYSTEM, LINEAR_UNIT, LINEAR_DECIMALS = 263, 47, 49
SYSTEMS = {"mmgs": 5, "cgs": 1, "mks": 2, "ips": 3}  # swUnitSystem_e
LENGTH_UNITS = {0: "mm", 1: "cm", 2: "m", 3: "inch", 4: "foot", 5: "foot and inch"}
SILENT, COPY, READ_ONLY = 1, 2, 2
SAVE_PARTS_TOO = 4  # swSaveAsOptions_SaveReferenced
CONVERT = {1: ("step", "stp", "igs", "iges", "x_t", "x_b", "stl", "3mf", "sat"),
           2: ("step", "stp", "igs", "iges", "x_t", "x_b", "stl", "3mf", "sat"), 3: ("pdf", "dxf", "dwg")}
FILES_AT_ONCE = 100
UPDATE_NAMES = 18  # swExtRefUpdateCompNames: component names follow their files
RESOLVED, FLEXIBLE, RIGID = 2, 1, 0
SELECTED = {1: "edge", 2: "face", 3: "corner", 4: "plane", 5: "axis", 6: "point", 9: "sketch", 10: "sketch segment",
            11: "sketch point", 12: "drawing view", 14: "dimension", 15: "note", 20: "component", 21: "mate", 22: "feature",
            23: "curve", 24: "sketch segment", 25: "sketch point", 26: "curve", 75: "surface body", 76: "solid body"}
CAUSES = {  # swFeatureError_e, beyond the ones solidworks-mcp words
    10: "the fillet finds no loop", 11: "the fillet's face is gone", 13: "the fillet's edge is gone",
    14: "the fillet fails on the shape around it", 15: "the fillet radius is too small", 16: "the fillet cannot be extended",
    17: "the fillet would swallow a face or edge", 18: "the fillet radius is too large", 19: "the fillet radius is too large",
    30: "the extrusion does not touch the body", 31: "the extrusion finds no face to end on",
    32: "the extrusion ends in a shape SolidWorks cannot build", 34: "the cut's outline is not valid",
    35: "the cut's outline is open", 37: "the extrusion's outline is not valid", 51: "the sketch lost a face or edge it used",
    71: "the cut does not meet the body", 72: "the sketch outline crosses itself"}
RENAME_ERRORS = {2: "nothing fit to rename was picked", 5: "the component is not resolved", 6: "the component is lightweight",
                 8: "a file of that name exists", 9: "the name holds a character files cannot have", 12: "that name is in use",
                 13: "that name is in use", 14: "the file is read-only", 15: "save the assembly first",
                 16: "a virtual component is renamed with rename_file=False", 19: "it is the copy of a pattern"}


def _new_name(value, what: str) -> str:
    """A name SolidWorks and Windows both take; pure, unit-tested."""
    name = str(value).strip()
    if not name or re.search(r'[\\/:*?"<>|@]', name):
        raise SolidWorksError(f'{what} cannot be empty or hold \\ / : * ? " < > | @ (got {value!r}).')
    return name


def _shift_inertia(moments: list, mass: float, centre) -> list:
    """A 3 x 3 inertia matrix about the centre of mass moved to the origin (parallel axes), with products as
    + sum(x y dm), the way SolidWorks prints them. Pure, unit-tested."""
    x, y, z = centre
    add = [[y * y + z * z, x * y, x * z], [x * y, x * x + z * z, y * z], [x * z, y * z, x * x + y * y]]
    return [[moments[i][j] + mass * add[i][j] for j in range(3)] for i in range(3)]


class InspectTools:
    # --- picking anywhere ----------------------------------------------------------

    def _placed_bodies(self) -> list:
        """(body, component or None, transform into the assembly or None) for every solid shown or not."""
        model = self._require_part_or_assembly()
        if int(model.GetType()) == SW_DOC_PART:
            return [(b, None, None) for b in self._all_bodies()]
        out = []
        for top in self._components(self._require_assembly()):
            if top.IsSuppressed():
                continue
            for part in self._solid_parts(top):
                place = binding.wrap(part.Transform2, self._mod.IMathTransform)
                out += [(b, part, place) for b in self._solid_bodies(part)]
        return out

    def _pick_at(self, point_mm, kind: str | None = None) -> tuple:
        """(kind, entity, component) of the corner, edge or face at a point of the part or assembly; a corner
        goes before the edges that end there, an edge before its faces."""
        if kind not in (None, "corner", "edge", "face"):
            raise SolidWorksError("A kind is corner, edge or face.")
        p = _point(point_mm, "A picked point")
        best = {}
        for body, comp, place in self._placed_bodies():
            local = [mm_to_m(c) for c in p]
            if place is not None:
                back = binding.wrap(place.Inverse(), self._mod.IMathTransform)
                local = [mm_to_m(c) for c in self._to_model_mm(back, *local)]
            for what, raws, cls in (("corner", body.GetVertices(), self._mod.IVertex), ("edge", body.GetEdges(), self._mod.IEdge),
                                    ("face", body.GetFaces(), self._mod.IFace2)):
                if kind not in (None, what):
                    continue
                for raw in raws or ():
                    obj = binding.wrap(raw, cls)
                    near = obj.GetPoint() if what == "corner" else obj.GetClosestPointOn(*local)
                    if near is None:
                        continue
                    gap = m_to_mm(math.dist(local, list(near)[:3]))
                    if what not in best or gap < best[what][0] - 1e-6:
                        best[what] = (gap, obj, comp)
        for what in ("corner", "edge", "face"):
            if what in best and best[what][0] <= PICK_MM:
                return what, best[what][1], best[what][2]
        near = min((g for g, _, _ in best.values()), default=None)
        raise SolidWorksError(f"No {kind or 'corner, edge or face'} at {p}"
                              + (f"; the nearest lies {near:.3g} mm away." if near is not None else "."))

    # --- measuring and checking -------------------------------------------------------

    def measure(self, point_a_mm: list, point_b_mm: list | None = None, kind_a: str | None = None, kind_b: str | None = None,
                circles: str = "center") -> dict:
        """Measure one face, edge or corner, or the distance and angle between two."""
        if circles not in CIRCLES:
            raise SolidWorksError(f"circles must be one of {', '.join(CIRCLES)}.")
        picks = [self._pick_at(point_a_mm, kind_a)] + ([self._pick_at(point_b_mm, kind_b)] if point_b_mm is not None else [])
        self._model.ClearSelection2(True)
        for i, (_, entity, _) in enumerate(picks):
            self._select(entity, i > 0)
        tool = binding.wrap(self._ext().CreateMeasure(), self._mod.IMeasure)
        tool.ArcOption = CIRCLES[circles]
        done = tool.Calculate(None)
        out = {"ok": True, "picked": [{"kind": k, **({"component": c.Name2} if c is not None else {})} for k, _, c in picks]}
        if done:
            for key, name in (("distance_mm", "Distance"), ("normal_distance_mm", "NormalDistance"),
                              ("center_distance_mm", "CenterDistance"), ("length_mm", "Length"), ("arc_length_mm", "ArcLength"),
                              ("radius_mm", "Radius"), ("diameter_mm", "Diameter"), ("perimeter_mm", "Perimeter")):
                value = getattr(tool, name)
                if value >= 0:
                    out[key] = round(m_to_mm(value), 5)
            for key, name in (("area_mm2", "Area"), ("total_area_mm2", "TotalArea")):
                if getattr(tool, name) >= 0:
                    out[key] = round(getattr(tool, name) * 1e6, 4)
            if "distance_mm" in out:
                out["delta_mm"] = [round(m_to_mm(getattr(tool, f"Delta{a}")), 5) + 0.0 for a in "XYZ"]
            if len(picks) == 2:
                if tool.Angle >= 0:
                    out["angle_deg"] = round(math.degrees(tool.Angle), 5)
                out.update({k: True for k, n in (("parallel", "IsParallel"), ("perpendicular", "IsPerpendicular"),
                                                 ("touching", "IsIntersect")) if getattr(tool, n)})
        self._model.ClearSelection2(True)
        if len(out) == 2 or not done:
            raise SolidWorksError("SolidWorks can measure nothing on that pick"
                                  + (": a single corner has no size, give a second point." if len(picks) == 1 else "."))
        return out

    def get_inertia(self) -> dict:
        """Mass, centre of mass and moments of inertia of the part or assembly."""
        self._require_part_or_assembly()
        props = binding.wrap(self._ext().CreateMassProperty2(), self._mod.IMassProperty2)
        if props is None:
            raise SolidWorksError("There is no solid body to weigh.")
        props.UseSystemUnits = True
        props.Recalculate()
        mass, centre = props.Mass, [m_to_mm(c) for c in props.CenterOfMass]
        raw = [c * 1e6 for c in props.GetMomentOfInertia(0)]  # kg m2 -> kg mm2
        about_centre = [raw[i:i + 3] for i in (0, 3, 6)]
        principal = [c * 1e6 for c in props.PrincipalMomentsOfInertia]

        def neat(rows):
            return [[float(f"{c:.7g}") + 0.0 for c in row] for row in rows]
        return {"ok": True, "mass_kg": round(mass, 9), "density_kg_m3": round(props.Density, 4),
                "center_of_mass_mm": [round(c, 5) + 0.0 for c in centre],
                "principal_moments_kg_mm2": neat([principal])[0],
                "principal_axes": [[round(c, 6) + 0.0 for c in props.PrincipalAxesOfInertia(i)] for i in range(3)],
                "about_center_of_mass_kg_mm2": neat(about_centre),
                "about_origin_kg_mm2": neat(_shift_inertia(about_centre, mass, centre)),
                "radii_of_gyration_mm": [round(math.sqrt(p / mass), 5) for p in principal]}

    def check_geometry(self, small_mm: float = 0.05) -> dict:
        """Look for faults in the solids and surfaces, and for edges and faces too small to be meant."""
        self._require_part()
        faults, short, slivers = [], [], []
        bodies = self._all_bodies()
        if not bodies:
            raise SolidWorksError("The part has no bodies.")
        for body in bodies:
            check = binding.wrap(body.Check3, self._mod.IFaultEntity)
            for i in range(check.Count if check is not None else 0):
                faults.append({"body": body.Name, "code": int(check.ErrorCode(i))})
            for raw in body.GetEdges() or ():
                edge = binding.wrap(raw, self._mod.IEdge)
                curve = edge.GetCurveParams3()
                params = binding.wrap(curve, self._mod.ICurveParamData)
                length = m_to_mm(binding.wrap(edge.GetCurve(), self._mod.ICurve).GetLength3(params.UMinValue, params.UMaxValue))
                if length < small_mm:
                    short.append({"body": body.Name, "length_mm": round(length, 6),
                                  "at_mm": [round(m_to_mm(c), 4) for c in params.StartPoint]})
            for raw in body.GetFaces() or ():
                face = binding.wrap(raw, self._mod.IFace2)
                box = [m_to_mm(c) for c in face.GetBox()]
                around = sum(m_to_mm(binding.wrap(binding.wrap(e, self._mod.IEdge).GetCurve(), self._mod.ICurve).GetLength3(
                    *(lambda q: (q.UMinValue, q.UMaxValue))(binding.wrap(binding.wrap(e, self._mod.IEdge).GetCurveParams3(),
                                                                        self._mod.ICurveParamData)))) for e in face.GetEdges() or ())
                area = face.GetArea() * 1e6
                if around and 2 * area / around < small_mm:  # the mean width of a long thin face
                    slivers.append({"body": body.Name, "area_mm2": round(area, 6),
                                    "near_mm": [round((box[k] + box[k + 3]) / 2, 3) for k in range(3)]})
        return {"ok": True, "bodies": len(bodies), "sound": not faults, "faults": faults, "short_edges": short[:50],
                "sliver_faces": slivers[:50], **({"more": True} if max(len(short), len(slivers)) > 50 else {})}

    def whats_wrong(self) -> dict:
        """Everything SolidWorks marks with an error or a warning after a rebuild, with its reason."""
        model = self._require_part_or_assembly()
        rebuilt = bool(model.ForceRebuild3(False))
        errors, warnings, seen = [], [], set()

        def note(feat, owner=None):
            code, warning = feat.GetErrorCode2()
            key = (owner, feat.Name)
            if not code or key in seen:
                return
            seen.add(key)
            entry = {"feature": feat.Name, "type": feat.GetTypeName2(), **({"component": owner} if owner else {}),
                     "cause": CAUSES.get(int(code)) or self._error_entry(code, warning)["cause"], "code": int(code)}
            (warnings if warning else errors).append(entry)
        for f in self._iter_features():
            note(f)
            for sub in self._sub_features(f):
                note(sub)
        if int(model.GetType()) == SW_DOC_ASSEMBLY:
            for comp in self._components(self._require_assembly()):
                if not comp.IsSuppressed():
                    for f in self._features_of(comp):
                        note(f, comp.Name2)
        result = {"ok": True, "rebuild_ok": rebuilt, "errors": errors, "warnings": warnings}
        if int(model.GetType()) == SW_DOC_PART:
            loose = self._under_defined_sketches()
            if loose:
                result["loose_sketches"] = loose
        return result

    def rebuild_times(self, limit: int = 20) -> dict:
        """Which features take how long to rebuild, the slowest first."""
        self._require_part()
        self._model.ForceRebuild3(False)
        stats = binding.wrap(self._fm().FeatureStatistics, self._mod.IFeatureStatistics)
        stats.Refresh()
        rows = sorted(zip(stats.FeatureNames or (), stats.FeatureUpdateTimes or (), stats.FeatureUpdatePercentageTimes or ()),
                      key=lambda r: -r[1])
        return {"ok": True, "total_s": round(stats.TotalRebuildTime, 4), "features": len(rows),
                "slowest": [{"feature": n, "seconds": round(t, 4), "percent": round(p, 1)} for n, t, p in rows[:max(1, int(limit))]]}

    # --- looking things up ----------------------------------------------------------------

    def _comments(self) -> list:
        out = []
        for f in self._iter_features():
            if f.GetTypeName2() != "CommentsFolder":
                continue
            for raw in binding.wrap(f.GetSpecificFeature2(), self._mod.ICommentFolder).GetComments() or ():
                comment = binding.wrap(raw, self._mod.IComment)
                owner = binding.wrap(comment.FeatureOwner, self._mod.IFeature)
                out.append({"feature": owner.Name if owner is not None else None, "text": comment.Text})
        return out

    def feature_info(self, name: str) -> dict:
        """What a feature is built on and what depends on it, its dimensions, sketches, dates and comments."""
        self._require_part_or_assembly()
        feat = self._feature_by_name(name)
        code, warning = feat.GetErrorCode2()

        def names(items):
            return [binding.wrap(i, self._mod.IFeature).Name for i in items or ()]
        return {"ok": True, "feature": feat.Name, "type": feat.GetTypeName2(), "suppressed": bool(self._is_suppressed(feat)),
                "built_on": names(feat.GetParents()), "used_by": names(feat.GetChildren()),
                "sketches": [s.Name for s in self._sub_features(feat) if s.GetTypeName2() in ("ProfileFeature", "3DProfileFeature")],
                "dimensions": [{k: d[k] for k in ("name", "value", "unit")} for d in self._dimension_entries(feat)],
                "created": feat.DateCreated, "modified": feat.DateModified,
                "comments": [c["text"] for c in self._comments() if c["feature"] == feat.Name],
                **({"problem": self._error_entry(code, warning)} if code else {})}

    def get_selection(self) -> dict:
        """What the person has selected in SolidWorks right now, with points the other tools can use."""
        model = self._require_model()
        manager = binding.wrap(model.SelectionManager, self._mod.ISelectionMgr)
        out = []
        for i in range(1, min(manager.GetSelectedObjectCount2(-1), 100) + 1):
            code, raw = int(manager.GetSelectedObjectType3(i, -1)), manager.GetSelectedObject6(i, -1)
            entry = {"kind": SELECTED.get(code, f"type {code}")}
            comp = binding.wrap(manager.GetSelectedObjectsComponent4(i, -1), self._mod.IComponent2)
            if comp is not None and int(model.GetType()) == SW_DOC_ASSEMBLY:
                entry["component"] = comp.Name2
            spot = manager.GetSelectionPoint2(i, -1)
            if spot and any(spot):
                entry["clicked_mm"] = [round(m_to_mm(c), 4) for c in spot]
            if code == 2:
                face = binding.wrap(raw, self._mod.IFace2)
                box = face.GetBox()
                near = face.GetClosestPointOn(*[(box[k] + box[k + 3]) / 2 for k in range(3)])
                entry.update(point_mm=[round(m_to_mm(c), 4) + 0.0 for c in near[:3]], area_mm2=round(face.GetArea() * 1e6, 4),
                             flat=bool(binding.wrap(face.GetSurface(), self._mod.ISurface).IsPlane()))
                owner = binding.wrap(face.GetFeature(), self._mod.IFeature)
                if owner is not None:
                    entry["feature"] = owner.Name
            elif code == 1:
                edge = binding.wrap(raw, self._mod.IEdge)
                data = binding.wrap(edge.GetCurveParams3(), self._mod.ICurveParamData)
                middle = edge.Evaluate2((data.UMinValue + data.UMaxValue) / 2, 0)
                curve = binding.wrap(edge.GetCurve(), self._mod.ICurve)
                entry.update(point_mm=[round(m_to_mm(c), 4) + 0.0 for c in middle[:3]],
                             length_mm=round(m_to_mm(curve.GetLength3(data.UMinValue, data.UMaxValue)), 4))
                if curve.IsCircle():
                    entry["diameter_mm"] = round(2 * m_to_mm(curve.CircleParams[6]), 4)
            elif code == 3:
                entry["point_mm"] = [round(m_to_mm(c), 4) + 0.0 for c in binding.wrap(raw, self._mod.IVertex).GetPoint()]
            elif code in (4, 5, 6, 9, 21, 22, 23, 26):
                feat = binding.wrap(raw, self._mod.IFeature)
                if feat is not None:
                    entry.update(name=feat.Name, type=feat.GetTypeName2())
            elif code == 20:
                entry["component"] = binding.wrap(raw, self._mod.IComponent2).Name2
            elif code == 12:
                entry["name"] = binding.wrap(raw, self._mod.IView).GetName2()
            elif code in (75, 76):
                entry["name"] = binding.wrap(raw, self._mod.IBody2).Name
            elif code == 14:
                entry["name"] = binding.wrap(binding.wrap(raw, self._mod.IDisplayDimension).GetDimension2(0),
                                             self._mod.IDimension).GetNameForSelection()
            out.append(entry)
        return {"ok": True, "document": model.GetTitle(), "count": len(out), "selected": out}

    def highlight(self, points_mm: list | None = None, features: list | None = None, components: list | None = None,
                  kind: str | None = None, zoom: bool = False) -> dict:
        """Select faces, edges, features or components in SolidWorks, so that the person sees which are meant."""
        model = self._require_part_or_assembly()
        picks = [self._pick_at(p, kind) for p in _points(points_mm, "points_mm")] if points_mm else []
        feats = [self._feature_by_name(f) for f in ([features] if isinstance(features, str) else features or ())]
        comps = [self._component_by_name(self._require_assembly(), c)
                 for c in ([components] if isinstance(components, str) else components or ())]
        model.ClearSelection2(True)
        for _, entity, _ in picks:
            self._select(entity, True)
        for f in feats:
            f.Select2(True, 0)
        for c in comps:
            c.Select4(True, None, False)
        count = binding.wrap(model.SelectionManager, self._mod.ISelectionMgr).GetSelectedObjectCount2(-1)
        if count != len(picks) + len(feats) + len(comps) or not count:
            raise SolidWorksError(f"SolidWorks selected {count} of {len(picks) + len(feats) + len(comps)} things."
                                  if picks or feats or comps else "Give points_mm, features or components.")
        if zoom:
            model.ViewZoomToSelection()
        model.GraphicsRedraw2()
        return {"ok": True, "selected": count, "kinds": [k for k, _, _ in picks] + ["feature"] * len(feats) + ["component"] * len(comps)}

    def document_info(self) -> dict:
        """The active document: file, dates, SolidWorks version, units, configuration, and how big it is."""
        model = self._require_model()
        kind, path = int(model.GetType()), model.GetPathName()
        out = {"ok": True, "title": model.GetTitle(), "type": self._DOC_TYPES.get(kind, "other"), "path": path,
               "unsaved_changes": bool(model.GetSaveFlag())}
        if path and os.path.isfile(path):
            out["file_bytes"] = os.path.getsize(path)
        out.update(created=model.SummaryInfo(6), saved=model.SummaryInfo(7))
        history = [str(v) for v in model.VersionHistory() or ()]
        if history:
            out["last_saved_in"] = (re.search(r"\[(\d{4})", history[-1]) or [None, history[-1]])[1]
        out["units"] = self._units()
        if kind != SW_DOC_DRAWING:
            out["configuration"] = binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration).Name
            out["configurations"] = len(model.GetConfigurationNames() or ())
        if kind == SW_DOC_PART:
            bodies = self._all_bodies()
            out.update(features=len(self._history()), bodies=len(bodies),
                       faces=sum(b.GetFaceCount() for b in bodies), edges=sum(b.GetEdgeCount() for b in bodies))
        elif kind == SW_DOC_ASSEMBLY:
            tops = self._components(self._require_assembly())
            out.update(components=len(tops), components_at_all_levels=len(self._nested_components(tops)), mates=len(list(self._mates())))
        else:
            dwg = binding.wrap(model, self._mod.IDrawingDoc)
            out.update(sheets=list(dwg.GetSheetNames() or ()), views_on_this_sheet=len(self._views(dwg)))
        return out

    def _units(self) -> dict:
        ext = self._ext()
        system = ext.GetUserPreferenceInteger(UNIT_SYSTEM, 0)
        length = ext.GetUserPreferenceInteger(LINEAR_UNIT, 0)
        return {"system": next((k for k, v in SYSTEMS.items() if v == system), "custom"), "length": LENGTH_UNITS.get(length, str(length)),
                "decimals": ext.GetUserPreferenceInteger(LINEAR_DECIMALS, 0)}

    def set_units(self, system: str = "mmgs", decimals: int | None = None) -> dict:
        """The units SolidWorks shows in this document; the tools go on in mm."""
        if system not in SYSTEMS:
            raise SolidWorksError(f"system must be one of {', '.join(SYSTEMS)}.")
        if decimals is not None and not 0 <= int(decimals) <= 8:
            raise SolidWorksError("decimals must lie between 0 and 8.")
        model, ext = self._require_model(), self._ext()
        ext.SetUserPreferenceInteger(UNIT_SYSTEM, 0, SYSTEMS[system])
        if decimals is not None:
            ext.SetUserPreferenceInteger(LINEAR_DECIMALS, 0, int(decimals))
        now = self._units()
        if now["system"] != system or decimals is not None and now["decimals"] != int(decimals):
            raise SolidWorksError(f"SolidWorks kept {now}.")
        model.GraphicsRedraw2()
        return {"ok": True, "units": now}

    def list_references(self) -> dict:
        """The files the active document needs, and which of them are missing."""
        model = self._require_model()
        if not model.GetPathName():
            raise SolidWorksError("Save the document first: until then SolidWorks lists no files for it.")
        flat = list(model.GetDependencies2(True, True, False) or ())
        files, seen = [], set()
        for path in flat[1::2]:
            if os.path.normcase(path) in seen:
                continue
            seen.add(os.path.normcase(path))
            virtual = "^" in os.path.basename(path)
            files.append({"path": path, "found": virtual or os.path.isfile(path), **({"virtual": True} if virtual else {})})
        return {"ok": True, "document": model.GetPathName(), "count": len(files), "files": files,
                "missing": [f["path"] for f in files if not f["found"]]}

    # --- names, comments, folders ------------------------------------------------------------

    def add_comment(self, feature: str, text: str) -> dict:
        """Leave a comment on a feature, as a person does with a right click."""
        self._require_part_or_assembly()
        feat = self._feature_by_name(feature)
        if not str(text).strip():
            raise SolidWorksError("The comment is empty.")
        feat.AddComment(str(text))
        comments = self._comments()
        if {"feature": feat.Name, "text": str(text)} not in comments:
            raise SolidWorksError("SolidWorks did not keep the comment.")
        return {"ok": True, "comments": comments}

    def rename_dimension(self, dimension: str, new_name: str) -> dict:
        """Call a dimension 'thickness' where it was 'D1', so that equations and tables read well."""
        name = _new_name(new_name, "A dimension's name")
        model = self._require_part_or_assembly()
        dim = self._dimension(dimension)
        old, owner = dim.GetNameForSelection(), dim.GetNameForSelection().partition("@")[2]
        if name.lower() != old.partition("@")[0].lower() and model.Parameter(f"{name}@{owner}") is not None:
            raise SolidWorksError(f"There is a '{name}@{owner}' already.")
        dim.Name = name
        now = dim.GetNameForSelection()
        if now.partition("@")[0] != name:
            raise SolidWorksError(f"SolidWorks keeps the name '{now}'.")
        return {"ok": True, "dimension": now, "was": old, "rebuild_ok": bool(model.ForceRebuild3(False))}

    def rename_body(self, body: str, new_name: str) -> dict:
        """Give a solid or surface body a name of its own."""
        name = _new_name(new_name, "A body's name")
        picked = self._body_by_name(body)
        old = picked.Name
        if any(b.Name.lower() == name.lower() and b.Name != old for b in self._all_bodies()):
            raise SolidWorksError(f"There is a body '{name}' already.")
        picked.Name = name
        names = [b.Name for b in self._all_bodies()]
        if name not in names:
            raise SolidWorksError(f"SolidWorks keeps the name '{old}'.")
        return {"ok": True, "body": name, "was": old, "bodies": names}

    def show_bodies(self, bodies: list, visible: bool = True, only: bool = False) -> dict:
        """Show or hide bodies of the part; only=True shows these and hides the rest."""
        named = {self._body_by_name(b).Name for b in ([bodies] if isinstance(bodies, str) else bodies or ())}
        if not named or only and not visible:
            raise SolidWorksError("Name the bodies; only=True goes with visible=True.")
        for b in self._all_bodies():
            if b.Name in named or only:
                b.HideBody(not visible if b.Name in named else True)
        self._model.GraphicsRedraw2()
        hidden = [b.Name for b in self._all_bodies() if not b.Visible]
        if bool(named & set(hidden)) == bool(visible):
            raise SolidWorksError(f"SolidWorks did not {'show' if visible else 'hide'} {', '.join(sorted(named))}.")
        return {"ok": True, "hidden": hidden, "visible": [b.Name for b in self._all_bodies() if b.Visible]}

    def rename_configuration(self, name: str, new_name: str) -> dict:
        model = self._require_part_or_assembly()
        new = _new_name(new_name, "A configuration's name")
        have = list(model.GetConfigurationNames() or ())
        if name not in have:
            raise SolidWorksError(f"No configuration '{name}' (there are: {', '.join(have)}).")
        if new in have:
            raise SolidWorksError(f"There is a configuration '{new}' already.")
        binding.wrap(model.GetConfigurationByName(name), self._mod.IConfiguration).Name = new
        if new not in (model.GetConfigurationNames() or ()):
            raise SolidWorksError(f"SolidWorks keeps the name '{name}'.")
        return {"ok": True, "configurations": list(model.GetConfigurationNames()), "was": name}

    def ungroup_features(self, folder: str) -> dict:
        """Take a folder out of the feature tree; what is in it stays."""
        self._require_part()
        feat = self._history_feature(folder)
        if feat.GetTypeName2() != "FtrFolder":
            raise SolidWorksError(f"'{folder}' is not a folder.")
        inside = [e["name"] for e in self.list_features()["features"] if e.get("folder") == feat.Name]
        self._model.ClearSelection2(True)
        feat.Select2(False, 0)
        self._ext().DeleteSelection2(0)
        names = {f.Name for f in self._iter_features()}
        if folder in names or not set(inside) <= names:
            raise SolidWorksError(f"SolidWorks did not take the folder '{folder}' away.")
        return {"ok": True, "folder_removed": folder, "features": inside}

    # --- files ------------------------------------------------------------------------------------

    def save_copy(self, path: str) -> dict:
        """Write a copy of the active document to another file and go on in this one."""
        model = self._require_model()
        kind = int(model.GetType())
        target = os.path.abspath(path)
        native = next(e for e, k in DOCUMENTS.items() if k == kind)
        if not target.lower().endswith(native):
            raise SolidWorksError(f"A copy of this document ends in {native}; for other formats use export or save_drawing.")
        if os.path.exists(target):
            raise SolidWorksError(f"{target} exists already: choose another name.")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        before = model.GetPathName()
        model.SaveAs3(target, 0, SILENT | COPY)
        if not os.path.isfile(target):
            raise SolidWorksError(f"SolidWorks wrote no {target}.")
        if model.GetPathName() != before:
            raise SolidWorksError(f"The document itself now stands at {model.GetPathName()}, not {before}.")
        return {"ok": True, "copy": target, "bytes": os.path.getsize(target), "still_in": before or model.GetTitle()}

    def convert_files(self, paths: list, file_format: str, output_folder: str | None = None) -> dict:
        """Write many SolidWorks files, or all in a folder, in another format, one after the other."""
        sw = self._ensure()
        wanted = file_format.lower().lstrip(".")
        if not any(wanted in formats for formats in CONVERT.values()):
            raise SolidWorksError(f"file_format is one of {', '.join(CONVERT[1])} for parts and assemblies, {', '.join(CONVERT[3])} for drawings.")
        kinds = {e for e, k in DOCUMENTS.items() if wanted in CONVERT[k]}
        files = []
        for p in [paths] if isinstance(paths, str) else paths or ():
            full = os.path.abspath(p)
            if os.path.isdir(full):
                files += [os.path.join(full, n) for n in sorted(os.listdir(full))
                          if os.path.splitext(n)[1].lower() in kinds and not n.startswith("~$")]
            elif os.path.isfile(full) and os.path.splitext(full)[1].lower() in kinds:
                files.append(full)
            else:
                raise SolidWorksError(f"{full} is not a folder or a file that can become .{wanted}.")
        if not files or len(files) > FILES_AT_ONCE:
            raise SolidWorksError(f"Found {len(files)} files to convert; 1 to {FILES_AT_ONCE} go at once.")
        front = self._model.GetTitle() if self._model is not None else None
        done, failed = [], []
        for full in files:
            target = os.path.join(os.path.abspath(output_folder) if output_folder else os.path.dirname(full),
                                  f"{os.path.splitext(os.path.basename(full))[0]}.{wanted}")
            if os.path.exists(target):
                failed.append({"file": full, "reason": f"{target} exists already"})
                continue
            doc = binding.wrap(sw.GetOpenDocumentByName(full), self._mod.IModelDoc2)
            opened = doc is None
            try:
                if opened:
                    answer = sw.OpenDoc6(full, DOCUMENTS[os.path.splitext(full)[1].lower()], SILENT | READ_ONLY, "", 0, 0)
                    doc = binding.wrap(answer[0] if isinstance(answer, tuple) else answer, self._mod.IModelDoc2)
                    if doc is None:
                        raise SolidWorksError("SolidWorks could not open it")
                sw.ActivateDoc3(doc.GetTitle(), False, 1, 0)  # some formats are only written for the front document
                self._write_via_saveas3(target, doc)
                done.append({"file": full, "path": target, "bytes": os.path.getsize(target)})
            except SolidWorksError as error:
                failed.append({"file": full, "reason": str(error)})
            finally:
                if opened and doc is not None:
                    title, doc = doc.GetTitle(), None
                    sw.CloseDoc(title)
        if front is not None:
            sw.ActivateDoc3(front, False, 1, 0)
        if not done:
            raise SolidWorksError(f"No file was converted: {failed[0]['file']}: {failed[0]['reason']}.")
        return {"ok": True, "converted": len(done), "files": done, "failed": failed}

    # --- views ----------------------------------------------------------------------------------------

    def _saved_views(self, model) -> list:
        return [n for n in model.GetModelViewNames() or () if not n.startswith("*")]

    def set_view(self, view: str = "iso", fit: bool = True) -> dict:
        """Turn the person's window to a standard view, or one saved by name."""
        model = self._require_part_or_assembly()
        own = next((n for n in self._saved_views(model) if n.lower() == view.lower()), None)
        name = own or SHEET_VIEWS.get(view.lower())
        if name is None:
            raise SolidWorksError(f"No view '{view}'; use {', '.join([*SHEET_VIEWS, *self._saved_views(model)])}.")
        model.ShowNamedView2(name, -1)
        if fit and own is None:
            model.ViewZoomtofit2()
        model.GraphicsRedraw2()
        return {"ok": True, "view": own or view.lower(), "saved_views": self._saved_views(model)}

    def save_view(self, name: str) -> dict:
        """Keep the way the window looks at the model now, under a name for set_view."""
        model = self._require_part_or_assembly()
        name = _new_name(name, "A view's name")
        if name.lower() in SHEET_VIEWS or name.lower() in [n.lower() for n in self._saved_views(model)]:
            raise SolidWorksError(f"There is a view '{name}' already.")
        model.NameView(name)
        if name not in self._saved_views(model):
            raise SolidWorksError("SolidWorks did not keep the view.")
        return {"ok": True, "view": name, "saved_views": self._saved_views(model)}

    def display_state(self, name: str | None = None, create: bool = False) -> dict:
        """List the display states (colours, what is hidden), make one, or go to one."""
        model = self._require_part_or_assembly()
        cfg = binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration)
        have = list(cfg.GetDisplayStates() or ())
        if name is None:
            return {"ok": True, "configuration": cfg.Name, "current": have[0] if have else None, "display_states": have}
        if create:
            name = _new_name(name, "A display state's name")
            if name in have or not cfg.CreateDisplayState(name):
                raise SolidWorksError(f"SolidWorks could not make the display state '{name}'" + (": it exists." if name in have else "."))
        elif name not in have:
            raise SolidWorksError(f"No display state '{name}' (there are: {', '.join(have)}).")
        cfg.ApplyDisplayState(name)
        now = list(cfg.GetDisplayStates() or ())
        if not now or now[0] != name:  # SolidWorks lists the current one first
            raise SolidWorksError(f"SolidWorks did not go to the display state '{name}'.")
        return {"ok": True, "configuration": cfg.Name, "current": name, "display_states": now}

    # --- the structure of an assembly ------------------------------------------------------------------------

    def _names(self, asm) -> list:
        return [c.Name2 for c in self._components(asm)]

    def _pick_components(self, asm, components) -> list:
        named = [self._component_by_name(asm, c) for c in ([components] if isinstance(components, str) else components or ())]
        if not named:
            raise SolidWorksError("Name the components.")
        self._model.ClearSelection2(True)
        for c in named:
            if not c.Select4(True, None, False):
                raise SolidWorksError(f"Could not select '{c.Name2}'.")
        return named

    def component_tree(self, depth: int = 10) -> dict:
        """The assembly with its sub-assemblies as a tree, and how often each file is used."""
        asm = self._require_assembly()
        counts = {}

        def entry(comp, level):
            path = comp.GetPathName()
            file = os.path.basename(path)
            children = [binding.wrap(c, self._mod.IComponent2) for c in comp.GetChildren() or ()]
            out = {"name": comp.Name2.split("/")[-1], "file": file, "configuration": comp.ReferencedConfiguration}
            if comp.IsSuppressed():
                out["suppressed"] = True
            else:
                counts[file] = counts.get(file, 0) + 1
                out.update({k: True for k, on in (("hidden", int(comp.Visible) == 0), ("fixed", comp.IsFixed()), ("virtual", comp.IsVirtual),
                                                  ("not_in_bom", comp.ExcludeFromBOM)) if on})
            if children:
                out["flexible"] = int(comp.Solving) == FLEXIBLE
                out["parts"] = [entry(c, level + 1) for c in children] if level < depth else len(children)
            return out
        tree = [entry(c, 1) for c in self._components(asm)]
        return {"ok": True, "assembly": self._model.GetTitle(), "tree": tree, "used": counts}

    def set_component_configuration(self, component: str, configuration: str) -> dict:
        """Which configuration of its file a component shows."""
        asm = self._require_assembly()
        comp = self._component_by_name(asm, component)
        doc = binding.wrap(comp.GetModelDoc2(), self._mod.IModelDoc2)
        if doc is None:
            raise SolidWorksError(f"'{comp.Name2}' is suppressed or lightweight: bring it back first.")
        have = list(doc.GetConfigurationNames() or ())
        if configuration not in have:
            raise SolidWorksError(f"'{comp.Name2}' has no configuration '{configuration}' (there are: {', '.join(have)}).")
        old, errors = comp.ReferencedConfiguration, self._mate_errors()
        comp.ReferencedConfiguration = configuration
        self._model.ForceRebuild3(False)
        if comp.ReferencedConfiguration != configuration:
            raise SolidWorksError(f"SolidWorks keeps '{comp.ReferencedConfiguration}'.")
        new = sorted(m for m in self._mate_errors() if m not in errors)
        return {"ok": True, "component": comp.Name2, "configuration": configuration, "was": old,
                **({"mate_errors": new} if new else {})}

    def rename_component(self, component: str, new_name: str, rename_file: bool = False) -> dict:
        """Another name for a component in the tree, or for its file (every copy, with all references)."""
        asm = self._require_assembly()
        name = _new_name(new_name, "A component's name")
        comp = self._component_by_name(asm, component)
        old, path = comp.Name2, comp.GetPathName()
        if rename_file:
            if not self._model.GetPathName():
                raise SolidWorksError("save_assembly first: renaming a file changes the assembly that uses it.")
            target = os.path.join(os.path.dirname(path), name + os.path.splitext(path)[1])
            self._free_name(target)
            self._pick_components(asm, [old])
            code = int(self._ext().RenameDocument(name))
            self._model.ClearSelection2(True)
            if code:
                raise SolidWorksError(f"SolidWorks did not rename the file: {RENAME_ERRORS.get(code, f'error {code}')}.")
            answer = self._model.Save3(SILENT | SAVE_PARTS_TOO, 0, 0)  # the file gets its name when it is saved with the assembly
            if not os.path.isfile(target):
                raise SolidWorksError(f"SolidWorks renamed '{old}' in the assembly but wrote no {target} ({answer}).")
            now = sorted({c.GetPathName() for c in self._components(asm)})
            return {"ok": True, "file": target, "was": path, "old_file_left": os.path.isfile(path), "saved": self._model.GetPathName(),
                    "files": now, "components": self._names(asm)}
        toggle = bool(self._sw.GetUserPreferenceToggle(UPDATE_NAMES))
        self._sw.SetUserPreferenceToggle(UPDATE_NAMES, False)  # otherwise names always follow the files
        try:
            self._pick_components(asm, [old])  # SolidWorks only takes the name for a component that is selected
            comp.Name2 = name
            now = comp.Name2
        finally:
            self._model.ClearSelection2(True)
            self._sw.SetUserPreferenceToggle(UPDATE_NAMES, toggle)
        if now.rpartition("-")[0] != name:
            raise SolidWorksError(f"SolidWorks keeps the name '{now}'.")
        return {"ok": True, "component": now, "was": old, "file": path, "components": self._names(asm)}

    def make_virtual(self, component: str) -> dict:
        """Keep a component's file inside the assembly; the file on disk stays, no longer linked."""
        asm = self._require_assembly()
        comp = self._component_by_name(asm, component)
        if comp.IsVirtual:
            raise SolidWorksError(f"'{comp.Name2}' is virtual already.")
        old, path = comp.Name2, comp.GetPathName()
        if not comp.MakeVirtual2(False) or not comp.IsVirtual:
            raise SolidWorksError(f"SolidWorks did not take '{old}' into the assembly.")
        return {"ok": True, "component": comp.Name2, "was": old, "file_left_alone": path,
                "virtual": [c.Name2 for c in self._components(asm) if c.IsVirtual], "components": self._names(asm)}

    def make_independent(self, component: str, path: str) -> dict:
        """Give one copy of a part a file of its own, so that it can change without the others."""
        asm = self._require_assembly()
        target = self._new_file(path, (".sldprt", ".sldasm"))
        comp = self._component_by_name(asm, component)
        if os.path.splitext(comp.GetPathName())[1].lower() != os.path.splitext(target)[1].lower():
            raise SolidWorksError(f"'{comp.Name2}' is a {os.path.splitext(comp.GetPathName())[1].lower()}: path must end in the same.")
        if comp.IsVirtual:
            before = set(self._names(asm))
            done = comp.SaveVirtualComponent(target)  # already apart, it only needs its file
        else:
            before = set(self._names(asm))
            self._pick_components(asm, [comp.Name2])
            done = asm.MakeIndependent(target)
            self._model.ClearSelection2(True)
        users = [c.Name2 for c in self._components(asm) if os.path.normcase(c.GetPathName()) == os.path.normcase(target)]
        if not done or not users or not os.path.isfile(target):
            raise SolidWorksError(f"SolidWorks did not give '{component}' the file {target}.")
        return {"ok": True, "component": users[0] if len(users) == 1 else users, "file": target,
                "renamed_from": sorted(before - set(self._names(asm))), "components": self._names(asm)}

    def _new_file(self, path: str, extensions: tuple) -> str:
        target = os.path.abspath(path)
        if not target.lower().endswith(extensions):
            raise SolidWorksError(f"path must end in {' or '.join(extensions)}.")
        self._free_name(target)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        return target

    def _free_name(self, target: str) -> None:
        """Refuse a file that exists, or whose name an open document has: SolidWorks holds a name only once,
        whatever folder it is in."""
        if os.path.exists(target):
            raise SolidWorksError(f"{target} exists already: choose another name.")
        same = next((d.GetPathName() for d in self._open_documents()
                     if os.path.basename(d.GetPathName()).lower() == os.path.basename(target).lower()), None)
        if same:
            raise SolidWorksError(f"{same} is open: SolidWorks takes no second '{os.path.basename(target)}'. Choose another name.")

    def set_flexible(self, component: str, flexible: bool = True) -> dict:
        """Let the parts inside a sub-assembly move in this assembly, or hold it as one rigid piece."""
        asm = self._require_assembly()
        comp = self._component_by_name(asm, component)
        if not comp.GetPathName().lower().endswith(".sldasm"):
            raise SolidWorksError(f"'{comp.Name2}' is a part: only a sub-assembly can be flexible.")
        self._pick_components(asm, [comp.Name2])
        asm.CompConfigProperties6(RESOLVED, FLEXIBLE if flexible else RIGID, int(comp.Visible) != 0, False,
                                  comp.ReferencedConfiguration, bool(comp.ExcludeFromBOM), bool(comp.IsEnvelope()), 0)
        self._model.ClearSelection2(True)
        if (int(comp.Solving) == FLEXIBLE) != bool(flexible):
            raise SolidWorksError(f"SolidWorks keeps '{comp.Name2}' {'rigid' if flexible else 'flexible'}.")
        return {"ok": True, "component": comp.Name2, "flexible": bool(flexible)}

    def form_subassembly(self, components: list, path: str | None = None) -> dict:
        """Put components of this assembly in a new sub-assembly: inside this file, or a file of its own."""
        asm = self._require_assembly()
        target = self._new_file(path, (".sldasm",)) if path else None
        if len([components] if isinstance(components, str) else components or ()) < 2:
            raise SolidWorksError("Name at least 2 components.")
        before, errors = set(self._names(asm)), self._mate_errors()
        moved = [c.Name2 for c in self._pick_components(asm, components)]
        done = asm.MakeAssemblyFromSelectedComponents(target or "")
        self._model.ClearSelection2(True)
        new = [c for c in self._components(asm) if c.Name2 not in before and c.GetPathName().lower().endswith(".sldasm")]
        if not done or len(new) != 1:
            raise SolidWorksError("SolidWorks made no sub-assembly: the components must stand at the top level of this assembly.")
        if target and new[0].IsVirtual and not new[0].SaveVirtualComponent(target):
            raise SolidWorksError(f"The sub-assembly '{new[0].Name2}' was made, but not saved to {target}.")
        inside = [binding.wrap(c, self._mod.IComponent2).Name2.split("/")[-1] for c in new[0].GetChildren() or ()]
        lost = sorted(m for m in self._mate_errors() if m not in errors)
        return {"ok": True, "component": new[0].Name2, "holds": inside, "moved": moved, "file": target or "inside this assembly",
                "components": self._names(asm), **({"mate_errors": lost} if lost else {})}

    def dissolve_subassembly(self, component: str) -> dict:
        """Bring the parts of a sub-assembly up into this assembly; its file stays."""
        asm = self._require_assembly()
        comp = self._component_by_name(asm, component)
        if not comp.GetPathName().lower().endswith(".sldasm"):
            raise SolidWorksError(f"'{comp.Name2}' is a part, not a sub-assembly.")
        name, before, inside = comp.Name2, set(self._names(asm)), len(comp.GetChildren() or ())
        self._pick_components(asm, [name])
        done = asm.DissolveSubAssembly()
        self._model.ClearSelection2(True)
        now = self._names(asm)
        if not done or name in now:
            raise SolidWorksError(f"SolidWorks did not dissolve '{name}'.")
        new = [n for n in now if n not in before]
        return {"ok": True, "dissolved": name, "brought_up": new, "components": now,
                **({} if len(new) == inside else {"note": f"{inside} parts were inside; names of the same part are counted on."})}

    def show_exploded(self, explode: bool = True, name: str | None = None) -> dict:
        """Show the assembly exploded, or put it together again."""
        asm = self._require_assembly()
        cfg = binding.wrap(self._model.GetActiveConfiguration(), self._mod.IConfiguration)
        views = self._exploded_views(asm, cfg)
        if not views:
            raise SolidWorksError("This configuration has no exploded view: explode makes one.")
        if name is not None and name not in views:
            raise SolidWorksError(f"No exploded view '{name}' (there are: {', '.join(views)}).")
        if explode and name is None:
            name = self._show_filled_view(asm, cfg)
        else:
            asm.ShowExploded2(bool(explode), name or views[0])
        if bool(self._model.IsExploded()) != bool(explode):
            raise SolidWorksError(f"SolidWorks did not {'explode' if explode else 'collapse'} the assembly.")
        self._model.GraphicsRedraw2()
        return {"ok": True, "exploded": bool(explode), "view": name or views[0], "views": views,
                "bounding_box_mm": self.get_assembly_bounding_box()["bounding_box_mm"]}

    def exclude_from_bom(self, components: list, exclude: bool = True) -> dict:
        """Leave components out of parts lists, or take them in again."""
        asm = self._require_assembly()
        for comp in self._pick_components(asm, components):
            comp.ExcludeFromBOM = bool(exclude)
            if bool(comp.ExcludeFromBOM) != bool(exclude):
                raise SolidWorksError(f"SolidWorks did not change '{comp.Name2}'.")
        self._model.ClearSelection2(True)
        return {"ok": True, "not_in_bom": [c.Name2 for c in self._components(asm) if c.ExcludeFromBOM]}
