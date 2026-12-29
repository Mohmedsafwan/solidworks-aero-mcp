"""SolidWorks operations for sw-aero.

AeroSession extends solidworks-mcp's SolidWorksSession, so it inherits its COM
binding, guarded calls (a failed call is rolled back), plane helpers and every
modelling method; base_tools.py serves those as tools too. It works on SolidWorks'
ACTIVE document, so it also follows a person or another server that switches it.

solidworks-mcp is pinned (pyproject.toml) because this module uses its
internal helpers (_plane_at, _plane_frame, _finish_feature, ...).
"""

import csv
import math
import os

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.session import SolidWorksSession
from solidworks_mcp.units import m_to_mm, mm_to_m

from . import airfoil as af

SW_DOC_PART, SW_DOC_ASSEMBLY, SW_DOC_DRAWING = 1, 2, 3
SW_BODY_SHEET = 1
SW_CUSTOM_INFO_TEXT = 30
SW_CUSTOM_PROPERTY_REPLACE = 2
SW_SET_VALUE_SPECIFIC = 3
SW_SPECIFY_CONFIGURATION = 3
SW_SUPPRESS, SW_UNSUPPRESS = 0, 1
SW_OPEN_DOC_SILENT = 1
SW_DONT_REBUILD_ACTIVE_DOC = 1  # swRebuildOnActivation_e
SW_SKETCH_SPLINE = 3  # swSketchSegments_e
SW_DIMENSION_PARAM_ANGULAR = 1
SW_PREF_DEFAULT_TEMPLATE_DRAWING = 10  # swDefaultTemplateDrawing

# swDwgPaperSizes_e (landscape)
PAPER = {"A": 0, "B": 2, "C": 3, "D": 4, "E": 5, "A4": 6, "A3": 8, "A2": 9, "A1": 10, "A0": 11}
# swBomType_e
BOM_TYPES = {"top_level": 1, "parts_only": 2, "indented": 3}
# swInsertAnnotation_e, as swconst.tlb of SolidWorks 2025 has it
ANNOTATIONS = {"dimensions": 8 | 32768, "notes": 64, "hole_callouts": 1048576, "gtol": 32, "surface_finish": 128,
               "datums": 2, "weld_symbols": 256, "caterpillars": 2097152, "end_treatments": 8388608,
               "cosmetic_threads": 1}
DRAWING_SAVE_FORMATS = {"slddrw", "pdf", "dxf", "dwg"}


def _doubles(values):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(v) for v in values])


def _strings(values):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, [str(v) for v in values])


from .session_more import MoreTools  # noqa: E402
from .session_batch3 import Batch3  # noqa: E402
from .session_batch4 import Batch4  # noqa: E402
from .session_mates import MateTools  # noqa: E402
from .session_surfaces import SurfaceTools  # noqa: E402
from .session_materials import MaterialTools  # noqa: E402
from .session_shapes import ShapeTools  # noqa: E402
from .session_sheets import SheetTools  # noqa: E402
from .session_forms import FormTools  # noqa: E402
from .session_inspect import InspectTools  # noqa: E402
from .session_views import ViewTools  # noqa: E402
from .session_gdt import GdtTools  # noqa: E402
from .session_gears import GearTools  # noqa: E402
from .session_sketches import SketchTools  # noqa: E402
from .session_fabrication import FabricationTools  # noqa: E402
from .session_solids import SolidTools  # noqa: E402
from .session_assembly import AssemblyTools  # noqa: E402
from .session_paper import PaperTools  # noqa: E402
from .session_checks import CheckTools  # noqa: E402
from .session_library import LibraryTools  # noqa: E402
from .session_show import ShowTools  # noqa: E402
from .session_automation import AutomationTools  # noqa: E402
from .session_strength import StrengthTools  # noqa: E402


class AeroSession(StrengthTools, AutomationTools, ShowTools, LibraryTools, CheckTools, PaperTools, AssemblyTools,
                  SolidTools, FabricationTools, SketchTools,
                  GearTools, GdtTools, ViewTools, InspectTools, FormTools, SheetTools, ShapeTools, MaterialTools, SurfaceTools, MateTools, Batch4, Batch3, MoreTools,
                  SolidWorksSession):

    # --- follow SolidWorks' active document ----------------------------------

    def _adopt_active(self) -> None:
        sw = self._ensure()
        active = binding.wrap(sw.ActiveDoc, self._mod.IModelDoc2)
        if active is not None:
            self._model = active
        elif self._model is not None:
            # the document we last worked on may have been closed (by the user or another tool):
            # drop the dead reference instead of failing every later call
            try:
                self._model.GetTitle()
            except pythoncom.com_error:
                self._model = None

    def run_guarded(self, fn, *args, **kwargs):
        self._ensure()
        self._adopt_active()
        before = self._model
        result = super().run_guarded(fn, *args, **kwargs)
        if self._model is not None and self._model is not before:
            self._bring_to_front(self._model)
        return result

    def _bring_to_front(self, model) -> None:
        """A tool that opened or activated a document leaves it active: solidworks-mcp's open_part
        only notes one that was open already, and the next call would work on the one in front."""
        try:
            title = model.GetTitle()
            active = binding.wrap(self._sw.ActiveDoc, self._mod.IModelDoc2)
            if active is None or active.GetTitle() != title:
                self._sw.ActivateDoc3(title, False, SW_DONT_REBUILD_ACTIVE_DOC, 0)
        except pythoncom.com_error:  # closed by the call itself
            pass

    def close_document(self, discard_changes: bool = False) -> dict:
        """Close the active part or assembly. It may be one a person is working on, and CloseDoc
        never asks: unsaved changes are kept unless told otherwise."""
        model = self._require_model()
        title = model.GetTitle()
        if int(model.GetType()) == SW_DOC_DRAWING:
            raise SolidWorksError(f"'{title}' is a drawing; use close_drawing.")
        if model.GetSaveFlag() and not discard_changes:
            raise SolidWorksError(f"'{title}' has unsaved changes: save_part or save_assembly first, or close it with "
                                  "discard_changes=True to lose them.")
        return self.close_part()

    def _require_type(self, doc_type: int, what: str):
        model = self._require_model()
        if int(model.GetType()) != doc_type:
            raise SolidWorksError(f"The active document '{model.GetTitle()}' is not {what}. Open or activate one first.")
        return model

    def _require_part_or_assembly(self):
        model = self._require_model()
        if int(model.GetType()) not in (SW_DOC_PART, SW_DOC_ASSEMBLY):
            raise SolidWorksError(f"'{model.GetTitle()}' is a drawing; activate a part or assembly.")
        return model

    def _feature_by_name(self, name: str):
        for feat in self._iter_features():
            if feat.Name == name or feat.Name.lower() == name.lower():
                return feat
        raise SolidWorksError(f"No feature '{name}' in '{self._model.GetTitle()}'.")

    # --- airfoils and wings ---------------------------------------------------

    @staticmethod
    def airfoil_points(airfoil: str, n_points: int = 60, closed_te: bool = False) -> list:
        """Unit-chord points for a NACA code ('2412', '23012') or a .dat file path."""
        if str(airfoil).lower().endswith(".dat") or os.path.sep in str(airfoil) or "/" in str(airfoil):
            return af.read_dat(airfoil)
        return af.naca(airfoil, n=n_points, closed_te=closed_te)

    def airfoil_info(self, airfoil: str, chord_mm: float = 100.0, n_points: int = 60) -> dict:
        pts = self.airfoil_points(airfoil, n_points)
        ys = [y for _, y in pts]
        return {"ok": True, "airfoil": airfoil, "points": len(pts),
                "max_thickness_pct": round(af.max_thickness(pts) * 100, 3),
                "te_gap_mm": round(math.dist(pts[0], pts[-1]) * chord_mm, 4),
                "area_mm2": round(af.area(pts) * chord_mm**2, 4),
                "coordinates": [[round(x, 6), round(y, 6)] for x, y in pts]}

    def add_airfoil_sketch(self, airfoil: str, chord_mm: float, z_mm: float = 0.0, x_le_mm: float = 0.0,
                           y_le_mm: float = 0.0, twist_deg: float = 0.0, n_points: int = 60,
                           closed_te: bool = False, name: str | None = None) -> dict:
        """An airfoil section on a plane parallel to Front at z_mm: chord along +x,
        thickness along +y, leading edge at (x_le, y_le), twisted nose-up about
        the quarter chord. A spline through the points plus a trailing-edge line
        (when the TE is open), fixed in place."""
        self._require_part()
        if chord_mm <= 0:
            raise SolidWorksError("chord_mm must be above 0.")
        unit = self.airfoil_points(airfoil, n_points, closed_te)
        pts = af.place(unit, chord_mm, twist_deg, x_le_mm, y_le_mm)
        sketch = self._sketch_airfoil(pts, z_mm, name)
        return {"ok": True, "sketch": sketch, "z_mm": z_mm, "points": len(pts),
                "start_point_mm": [round(pts[0][0], 4), round(pts[0][1], 4), z_mm],
                "section_area_mm2": round(af.area(pts), 4)}

    def _sketch_airfoil(self, pts, z_mm: float, name: str | None) -> str:
        model = self._require_model()
        plane, _ = self._plane_at("front", z_mm)
        frame = self._plane_frame(plane)
        o, xa, ya = frame["origin_mm"], frame["x_axis"], frame["y_axis"]

        def uv(x, y):  # model mm (x, y, z_mm) -> sketch metres
            d = (x - o[0], y - o[1], z_mm - o[2])
            return mm_to_m(sum(a * b for a, b in zip(d, xa))), mm_to_m(sum(a * b for a, b in zip(d, ya)))

        sk_pts = [uv(x, y) for x, y in pts]
        closed = math.dist(pts[0], pts[-1]) < 1e-6
        if closed:  # a spline whose ends meet would turn periodic and round the TE: split at the LE
            le = min(range(len(sk_pts)), key=lambda i: pts[i][0])
            runs = [sk_pts[:le + 1], sk_pts[le:]]
        else:
            runs = [sk_pts]
        before = self._profile_feature_names()
        model.ClearSelection2(True)
        if not plane.Select2(False, 0):
            raise SolidWorksError("Could not select the section plane.")
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sk.InsertSketch(True)
        try:
            sk.AddToDB = True
            segments = []
            for run in runs:
                spline = sk.CreateSpline2(_doubles([c for u, v in run for c in (u, v, 0.0)]), False)
                if spline is None:
                    raise SolidWorksError("CreateSpline2 failed for the airfoil.")
                segments.append(spline)
            if not closed:
                line = sk.CreateLine(sk_pts[-1][0], sk_pts[-1][1], 0.0, sk_pts[0][0], sk_pts[0][1], 0.0)
                if line is None:
                    raise SolidWorksError("Could not draw the trailing-edge line.")
                segments.append(line)
            model.ClearSelection2(True)
            for seg in segments:
                binding.wrap(seg, self._mod.ISketchSegment).Select4(True, None)
            model.SketchAddConstraints("sgFIXED")
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            sk.InsertSketch(True)
        new = self._profile_feature_names() - before
        if len(new) != 1:
            raise SolidWorksError("Could not identify the airfoil sketch.")
        sketch = new.pop()
        if name:
            feat = self._history_feature(sketch)
            feat.Name = name
            sketch = feat.Name
        return sketch

    def _select_sections(self, sections: list, mark: int = 1) -> None:
        """Select sketches (name, start point mm) for a loft, appended with `mark`."""
        ext = binding.wrap(self._model.Extension, self._mod.IModelDocExtension)
        for sketch, (x, y, z) in sections:
            if not ext.SelectByID2(sketch, "SKETCH", mm_to_m(x), mm_to_m(y), mm_to_m(z), True, mark, None, 0):
                raise SolidWorksError(f"Could not select the sketch '{sketch}'.")

    def _loft(self, sections: list, surface: bool, guides: list | None, name: str):
        """The loft; once more from a slanted view when it fails, because a point is picked through the screen and
        sections one behind the other can then be matched wrongly."""
        try:
            return self._loft_once(sections, surface, guides)
        except SolidWorksError:
            with self._kept_view():
                self._model.ShowNamedView2("*Trimetric", -1)
                return self._loft_once(sections, surface, guides)

    def _loft_once(self, sections: list, surface: bool, guides: list | None):
        model = self._require_model()
        model.ClearSelection2(True)
        self._select_sections(sections, 1)
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        for g in guides or []:
            if not ext.SelectByID2(g, "SKETCH", 0, 0, 0, True, 2, None, 0):
                raise SolidWorksError(f"Could not select the guide curve '{g}'.")
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        if surface:
            before = self._newest_feature()
            model.InsertLoftRefSurface2(False, False, False, 1.0, 0, 0)  # on IModelDoc2; returns nothing
            feat = self._newest_feature()
            if feat is not None and before is not None and feat.Name == before.Name:
                feat = None  # an older loft: this one was not made
        else:
            feat = fm.InsertProtrusionBlend(False, False, False, 1.0, 0, 0, 0.0, 0.0, False, False,
                                            False, 0.0, 0.0, 0, True, True, True)
        model.ClearSelection2(True)
        if feat is None:
            raise SolidWorksError("SolidWorks could not loft through these sections.")
        return feat

    def _newest_feature(self, type_names=("LoftRefSurface", "BlendRefSurface")):
        last = None
        for feat in self._iter_features():
            if feat.GetTypeName2() in type_names:
                last = feat
        return last

    def loft_sections(self, sketches: list, surface: bool = False, guide_curves: list | None = None,
                      name: str = "Loft") -> dict:
        """Loft through sketches in order (picked at their first point, so airfoil
        sections from add_airfoil_sketch line up TE to TE). surface=True makes an
        open lofted surface (a skin) instead of a solid."""
        self._require_part()
        if len(sketches) < 2:
            raise SolidWorksError("A loft needs at least 2 sketches.")
        sections = [(s, self._loft_pick_point(s)) for s in sketches]
        feat = self._loft(sections, surface, guide_curves, name)
        result = self._finish(feat, name, surface)
        dimensions = {d["name"]: d["name"] for s in sketches for d in self._dimension_entries(self._sketch_by_name(s))}
        return {**result, **({"dimensions": dimensions} if dimensions else {})}

    def _loft_pick_point(self, name: str) -> list:
        """Lines, arcs and circles as solidworks-mcp picks them; a spline (an airfoil) at its first point."""
        sketch = binding.wrap(self._sketch_by_name(name).GetSpecificFeature2(), self._mod.ISketch)
        for raw in sketch.GetSketchSegments() or ():
            segment = binding.wrap(raw, self._mod.ISketchSegment)
            if not segment.ConstructionGeometry:
                spline = segment.GetType() == SW_SKETCH_SPLINE
                return self._first_point_mm(name) if spline else super()._loft_pick_point(name)
        raise SolidWorksError(f"Sketch '{name}' is empty.")

    def _first_point_mm(self, sketch_name: str) -> list:
        feat = self._history_feature(sketch_name)
        sketch = binding.wrap(feat.GetSpecificFeature2(), self._mod.ISketch)
        to_model = binding.wrap(binding.wrap(sketch.ModelToSketchTransform, self._mod.IMathTransform).Inverse(),
                                self._mod.IMathTransform)
        segs = [s for s in (sketch.GetSketchSegments() or ())
                if not binding.wrap(s, self._mod.ISketchSegment).ConstructionGeometry]
        if not segs:
            raise SolidWorksError(f"Sketch '{sketch_name}' is empty.")
        seg = segs[0]
        try:
            pt = binding.wrap(seg, self._mod.ISketchSpline).GetPoints2()[0]
        except Exception:  # noqa: BLE001 - a line or arc
            pt = binding.wrap(seg, self._mod.ISketchLine).GetStartPoint2()
        pt = binding.wrap(pt, self._mod.ISketchPoint)
        return self._to_model_mm(to_model, pt.X, pt.Y, pt.Z)

    def _finish(self, feat, name: str, surface: bool) -> dict:
        if not surface:
            return self._finish_feature(feat, name)
        try:
            feat.Name = name
        except pythoncom.com_error:
            pass
        ok = bool(self._model.ForceRebuild3(False))
        return {"ok": True, "feature": feat.Name, "rebuild_ok": ok, "surface_bodies": self._sheet_info()}

    def add_wing(self, root_airfoil: str, root_chord_mm: float, semi_span_mm: float,
                 tip_airfoil: str | None = None, tip_chord_mm: float | None = None,
                 sweep_le_deg: float = 0.0, dihedral_deg: float = 0.0, root_twist_deg: float = 0.0,
                 tip_twist_deg: float = 0.0, n_points: int = 60, surface: bool = False,
                 name: str = "Wing") -> dict:
        """A tapered, swept, twisted wing panel lofted root (z=0) to tip (z=semi_span)."""
        self._require_part()
        tip_airfoil = tip_airfoil or root_airfoil
        tip_chord_mm = tip_chord_mm or root_chord_mm
        if semi_span_mm <= 0:
            raise SolidWorksError("semi_span_mm must be above 0.")
        x_tip = semi_span_mm * math.tan(math.radians(sweep_le_deg))
        y_tip = semi_span_mm * math.tan(math.radians(dihedral_deg))
        root = self.add_airfoil_sketch(root_airfoil, root_chord_mm, 0.0, 0.0, 0.0, root_twist_deg, n_points,
                                       name=f"{name}_root")
        tip = self.add_airfoil_sketch(tip_airfoil, tip_chord_mm, semi_span_mm, x_tip, y_tip, tip_twist_deg,
                                      n_points, name=f"{name}_tip")
        feat = self._loft([(root["sketch"], root["start_point_mm"]), (tip["sketch"], tip["start_point_mm"])],
                          surface, None, name)
        result = self._finish(feat, name, surface)
        ar, at = root["section_area_mm2"], tip["section_area_mm2"]
        result.update({
            "sections": [root["sketch"], tip["sketch"]],
            "planform": {"wing_area_one_side_mm2": round((root_chord_mm + tip_chord_mm) / 2 * semi_span_mm, 3),
                         "taper_ratio": round(tip_chord_mm / root_chord_mm, 4),
                         "mac_mm": round(2 / 3 * root_chord_mm * (1 + (lam := tip_chord_mm / root_chord_mm) + lam**2)
                                         / (1 + lam), 3),
                         "tip_le_offset_mm": [round(x_tip, 3), round(y_tip, 3)]},
            # loft between two sections ~ prismoid: V = h/3 (A1 + A2 + sqrt(A1 A2))
            "expected_volume_mm3": None if surface else round(semi_span_mm / 3 * (ar + at + math.sqrt(ar * at)), 1),
        })
        return result

    # --- surfaces -------------------------------------------------------------

    def _mark(self, mark: int):
        sm = binding.wrap(self._model.SelectionManager, self._mod.ISelectionMgr)
        data = binding.wrap(sm.CreateSelectData(), self._mod.ISelectData)
        data.Mark = mark
        return data

    def _sheet_bodies(self) -> list:
        part = binding.wrap(self._model, self._mod.IPartDoc)
        return [binding.wrap(b, self._mod.IBody2) for b in (part.GetBodies2(SW_BODY_SHEET, False) or ())]

    def _sheet_info(self) -> list:
        out = []
        for b in self._sheet_bodies():
            faces = b.GetFaces() or ()
            area = sum(binding.wrap(f, self._mod.IFace2).GetArea() for f in faces)
            out.append({"name": b.Name, "faces": len(faces), "area_mm2": round(area * 1e6, 3)})
        return out

    def _sheet_body(self, body: str | None):
        bodies = self._sheet_bodies()
        if not bodies:
            raise SolidWorksError("The part has no surface bodies.")
        if body is None:
            return bodies[-1]
        for b in bodies:
            if b.Name == body:
                return b
        raise SolidWorksError(f"No surface body '{body}' (there are: {', '.join(b.Name for b in bodies)}).")

    def list_surface_bodies(self) -> dict:
        self._require_part()
        return {"ok": True, "surface_bodies": self._sheet_info()}

    def add_planar_surface(self, sketch: str, name: str = "PlanarSurface") -> dict:
        """Fill a closed sketch (an airfoil section, a cap) with a flat surface."""
        model = self._require_model()
        self._require_part()
        model.ClearSelection2(True)
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        if not ext.SelectByID2(sketch, "SKETCH", 0, 0, 0, False, 0, None, 0):
            raise SolidWorksError(f"Could not select the sketch '{sketch}'.")
        before = {f.Name for f in self._iter_features()}
        model.InsertPlanarRefSurface()  # on IModelDoc2
        model.ClearSelection2(True)
        new = [f for f in self._iter_features() if f.Name not in before]
        if not new:
            raise SolidWorksError(f"SolidWorks could not fill '{sketch}': is it one closed outline?")
        return self._finish(new[-1], name, True)

    def knit_surfaces(self, bodies: list | None = None, try_solid: bool = True, tolerance_mm: float = 0.0025,
                      name: str = "Knit") -> dict:
        """Knit surface bodies (all of them by default) into one; try_solid makes a
        solid when they close a volume (a wing skin plus root and tip caps)."""
        model = self._require_model()
        self._require_part()
        chosen = self._sheet_bodies() if not bodies else [self._sheet_body(b) for b in bodies]
        if len(chosen) < 1:
            raise SolidWorksError("No surface bodies to knit.")
        model.ClearSelection2(True)
        mark1 = self._mark(1)
        for b in chosen:
            if not b.Select2(True, mark1):  # knit wants its bodies with mark 1 (verified)
                raise SolidWorksError(f"Could not select the surface body '{b.Name}'.")
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        feat = fm.InsertSewRefSurface(False, try_solid, False, mm_to_m(tolerance_mm), mm_to_m(tolerance_mm * 10))
        model.ClearSelection2(True)
        if feat is None:
            raise SolidWorksError("SolidWorks could not knit these surfaces (gaps larger than the tolerance?).")
        feat = binding.wrap(feat, self._mod.IFeature)
        model.ForceRebuild3(False)
        solids = binding.wrap(model, self._mod.IPartDoc).GetBodies2(0, False) or ()
        knit = self._sheet_body(None) if not solids and self._sheet_bodies() else None
        if try_solid and not solids and knit is not None:
            # knit left a closed shell: fill it (Thicken with fill volume) to get the solid
            model.ClearSelection2(True)
            knit.Select2(False, self._mark(1))
            fill = fm.FeatureBossThicken(mm_to_m(0.01), 0, 0, True, True, True, True)
            model.ClearSelection2(True)
            if fill is not None:
                self._finish(feat, name, True)
                solids = (1,)
                feat = binding.wrap(fill, self._mod.IFeature)
                name = f"{name}_Solid"
        if solids:
            result = self._finish_feature(feat, name)
            result["surface_bodies"] = self._sheet_info()
            return result
        return self._finish(feat, name, True)

    def thicken_surface(self, thickness_mm: float, body: str | None = None, side: str = "inside",
                        merge: bool = True, name: str = "Thicken") -> dict:
        """Give a surface body a wall: side 'inside'/'outside' (relative to its
        normal) or 'both' (half each way). A lofted wing skin becomes a hollow shell."""
        model = self._require_model()
        self._require_part()
        direction = {"outside": 0, "inside": 1, "both": 2}.get(side)
        if direction is None:
            raise SolidWorksError("side must be 'inside', 'outside' or 'both'.")
        if thickness_mm <= 0:
            raise SolidWorksError("thickness_mm must be above 0.")
        b = self._sheet_body(body)
        model.ClearSelection2(True)
        if not b.Select2(False, self._mark(1)):  # thicken wants the body with mark 1 (verified)
            raise SolidWorksError(f"Could not select the surface body '{b.Name}'.")
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        feat = fm.FeatureBossThicken(mm_to_m(thickness_mm), direction, 0, False, merge, True, True)
        model.ClearSelection2(True)
        if feat is None:
            raise SolidWorksError("SolidWorks could not thicken the surface: an inward or two-sided wall thicker "
                                  "than the thinnest part of the shape (an airfoil's trailing edge is often under "
                                  "0.3 mm) folds over itself. Use side='outside' or a thinner wall.")
        return self._finish_feature(binding.wrap(feat, self._mod.IFeature), name)

    def offset_surface(self, distance_mm: float, body: str | None = None, name: str = "OffsetSurface") -> dict:
        """Copy a surface body's faces at a distance along their normals (negative: the other way)."""
        model = self._require_model()
        self._require_part()
        b = self._sheet_body(body)
        model.ClearSelection2(True)
        for f in b.GetFaces() or ():
            binding.wrap(f, self._mod.IEntity).Select4(True, None)
        before = {f.Name for f in self._iter_features()}
        model.InsertOffsetSurface(mm_to_m(abs(distance_mm)), distance_mm < 0)
        model.ClearSelection2(True)
        new = [f for f in self._iter_features() if f.Name not in before]
        if not new:
            raise SolidWorksError("SolidWorks could not offset the surface.")
        return self._finish(new[-1], name, True)

    # --- configurations -------------------------------------------------------

    def list_configurations(self) -> dict:
        model = self._require_part_or_assembly()
        active = binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration)
        out = []
        for n in model.GetConfigurationNames() or ():
            cfg = binding.wrap(model.GetConfigurationByName(n), self._mod.IConfiguration)
            out.append({"name": n, "description": cfg.Description if cfg else "", "active": n == active.Name})
        return {"ok": True, "document": model.GetTitle(), "configurations": out}

    def add_configuration(self, name: str, description: str = "") -> dict:
        model = self._require_part_or_assembly()
        if name in (model.GetConfigurationNames() or ()):
            raise SolidWorksError(f"Configuration '{name}' already exists.")
        mgr = binding.wrap(model.ConfigurationManager, self._mod.IConfigurationManager)
        cfg = mgr.AddConfiguration2(name, "", "", 0, "", description, True)
        if cfg is None:
            raise SolidWorksError(f"SolidWorks could not add the configuration '{name}'.")
        model.ShowConfiguration2(name)
        return self.list_configurations()

    def activate_configuration(self, name: str) -> dict:
        model = self._require_part_or_assembly()
        if name not in (model.GetConfigurationNames() or ()):
            raise SolidWorksError(f"No configuration '{name}'.")
        active = binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration).Name
        if active != name and not model.ShowConfiguration2(name):  # it answers False for the active one
            raise SolidWorksError(f"SolidWorks could not activate '{name}'.")
        model.ForceRebuild3(False)
        result = {"ok": True, "active": name}
        if int(model.GetType()) == SW_DOC_PART:
            result["mass_properties"] = self.get_mass_properties()["mass_properties"]
        return result

    def delete_configuration(self, name: str) -> dict:
        model = self._require_part_or_assembly()
        active = binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration).Name
        if name == active:
            raise SolidWorksError(f"'{name}' is active; activate another configuration first.")
        if not model.DeleteConfiguration2(name):
            raise SolidWorksError(f"SolidWorks could not delete '{name}'.")
        return self.list_configurations()

    def _config_names(self, configurations) -> list:
        model = self._model
        names = list(model.GetConfigurationNames() or ())
        if configurations in (None, "this", []):
            return [binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration).Name]
        if configurations == "all":
            return names
        if isinstance(configurations, str):
            configurations = [configurations]
        missing = [c for c in configurations if c not in names]
        if missing:
            raise SolidWorksError(f"No configuration {', '.join(missing)} (there are: {', '.join(names)}).")
        return list(configurations)

    def set_dimension_in_configurations(self, dimension: str, value: float, configurations=None) -> dict:
        """Set a dimension (mm or deg) in some configurations only."""
        model = self._require_part_or_assembly()
        names = self._config_names(configurations)
        dim = self._dimension(dimension)
        angular = dim.GetType() == SW_DIMENSION_PARAM_ANGULAR
        si = math.radians(value) if angular else mm_to_m(value)
        dim.SetSystemValue3(si, SW_SET_VALUE_SPECIFIC, _strings(names))
        model.ForceRebuild3(False)
        got = dim.GetSystemValue3(SW_SET_VALUE_SPECIFIC, _strings(names)) or ()
        conv = math.degrees if angular else m_to_mm
        return {"ok": True, "dimension": dimension, "unit": "deg" if angular else "mm",
                "values": {n: round(conv(v), 6) for n, v in zip(names, got)}}

    def suppress_in_configurations(self, feature: str, suppress: bool = True, configurations=None) -> dict:
        model = self._require_part_or_assembly()
        names = self._config_names(configurations)
        feat = self._feature_by_name(feature)
        ok = feat.SetSuppression2(SW_SUPPRESS if suppress else SW_UNSUPPRESS, SW_SPECIFY_CONFIGURATION, _strings(names))
        model.ForceRebuild3(False)
        if not ok:
            raise SolidWorksError(f"SolidWorks could not {'suppress' if suppress else 'unsuppress'} '{feature}'.")
        state = feat.IsSuppressed2(SW_SPECIFY_CONFIGURATION, _strings(names)) or ()
        return {"ok": True, "feature": feat.Name, "suppressed": dict(zip(names, [bool(s) for s in state]))}

    def make_variants(self, variants: list) -> dict:
        """A design table without Excel: each variant {name, description?,
        dimensions?: {dim: value}, suppress?: [features], unsuppress?: [...],
        properties?: {name: value}} becomes a configuration (created if new).
        Returns the mass properties of each, then reactivates the first."""
        model = self._require_part_or_assembly()
        is_part = int(model.GetType()) == SW_DOC_PART
        report = []
        for v in variants:
            name = v["name"]
            if name not in (model.GetConfigurationNames() or ()):
                self.add_configuration(name, v.get("description", ""))
            for dim, val in (v.get("dimensions") or {}).items():
                self.set_dimension_in_configurations(dim, val, [name])
            for f in v.get("suppress") or []:
                self.suppress_in_configurations(f, True, [name])
            for f in v.get("unsuppress") or []:
                self.suppress_in_configurations(f, False, [name])
            if v.get("properties"):
                self.set_custom_properties(v["properties"], name)
        for v in variants:
            act = self.activate_configuration(v["name"])
            entry = {"name": v["name"]}
            if is_part:
                mp = act["mass_properties"]
                entry.update({"mass_kg": round(mp["mass_kg"], 6), "volume_mm3": round(mp["volume_mm3"], 3),
                              "bounding_box_mm": mp["bounding_box_mm"]})
            report.append(entry)
        if variants:
            self.activate_configuration(variants[0]["name"])
        return {"ok": True, "variants": report}

    # --- custom properties ----------------------------------------------------

    def _prop_mgr(self, configuration: str):
        model = self._require_part_or_assembly()
        if configuration and configuration not in (model.GetConfigurationNames() or ()):
            raise SolidWorksError(f"No configuration '{configuration}'.")
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        return binding.wrap(ext.CustomPropertyManager(configuration or ""), self._mod.ICustomPropertyManager)

    def get_custom_properties(self, configuration: str = "") -> dict:
        """File properties (configuration '') or one configuration's: value and resolved value."""
        mgr = self._prop_mgr(configuration)
        out = {}
        for n in mgr.GetNames() or ():
            res = mgr.Get6(n, False)
            out[n] = {"value": res[1], "resolved": res[2]}
        return {"ok": True, "configuration": configuration or "(file)", "properties": out}

    def set_custom_properties(self, properties: dict, configuration: str = "") -> dict:
        """Set text properties ({'PartNo': 'WG-001', 'Material': '"SW-Material@part.SLDPRT"'})."""
        mgr = self._prop_mgr(configuration)
        for k, v in properties.items():
            mgr.Add3(k, SW_CUSTOM_INFO_TEXT, str(v), SW_CUSTOM_PROPERTY_REPLACE)
        return self.get_custom_properties(configuration)

    def delete_custom_property(self, name: str, configuration: str = "") -> dict:
        mgr = self._prop_mgr(configuration)
        if name not in (mgr.GetNames() or ()):
            raise SolidWorksError(f"No property '{name}'.")
        mgr.Delete2(name)
        return self.get_custom_properties(configuration)

    # --- drawings -------------------------------------------------------------

    def _drawing(self):
        model = self._require_type(SW_DOC_DRAWING, "a drawing")
        return model, binding.wrap(model, self._mod.IDrawingDoc)

    def _sheet_size(self, dwg) -> tuple:
        """(width, height) of the current sheet in metres (GetProperties2 [5], [6])."""
        props = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet).GetProperties2()
        return float(props[5]), float(props[6])

    def _views(self, dwg) -> list:
        views = []
        view = binding.wrap(dwg.GetFirstView(), self._mod.IView)  # the sheet first
        view = binding.wrap(view.GetNextView(), self._mod.IView) if view else None
        while view is not None:
            views.append(view)
            view = binding.wrap(view.GetNextView(), self._mod.IView)
        return views

    def _view(self, dwg, name: str | None):
        views = self._views(dwg)
        if not views:
            raise SolidWorksError("The drawing has no views.")
        if name is None:
            return views[0]
        for v in views:
            if v.GetName2() == name:
                return v
        raise SolidWorksError(f"No view '{name}' (there are: {', '.join(v.GetName2() for v in views)}).")

    def _view_entry(self, v) -> dict:
        outline = [round(m_to_mm(c), 2) for c in (v.GetOutline() or ())]
        return {"name": v.GetName2(), "type": int(v.Type), "outline_mm": outline,
                "scale": list(v.ScaleRatio or ()), "model": os.path.basename(v.GetReferencedModelName() or "")}

    def new_drawing(self, model_path: str, sheet: str = "A3", iso_view: bool = True,
                    projection: str = "third", save_path: str | None = None,
                    model_dimensions: bool = True) -> dict:
        """A drawing of a saved part or assembly, LEFT OPEN for the drawing tools:
        front/top/right views (third- or first-angle) plus an isometric, model
        dimensions inserted. Saved to save_path (.slddrw) when given."""
        sw = self._ensure()
        model_path = os.path.abspath(model_path)
        if not os.path.isfile(model_path):
            raise SolidWorksError(f"No file {model_path}: save the part or assembly first.")
        if sheet.upper() not in PAPER:
            raise SolidWorksError(f"sheet must be one of {', '.join(PAPER)}.")
        if sw.GetOpenDocumentByName(model_path) is None:
            # the views need the model loaded: open it silently (stays open in the background)
            kind = 2 if model_path.lower().endswith(".sldasm") else 1
            res = sw.OpenDoc6(model_path, kind, 1, "", 0, 0)
            if (res[0] if isinstance(res, tuple) else res) is None:
                raise SolidWorksError(f"SolidWorks could not open {model_path}.")
        template = sw.GetUserPreferenceStringValue(SW_PREF_DEFAULT_TEMPLATE_DRAWING)
        doc = binding.wrap(sw.NewDocument(template, PAPER[sheet.upper()], 0.0, 0.0), self._mod.IModelDoc2)
        if doc is None:
            raise SolidWorksError(f"SolidWorks could not start a drawing from '{template}'.")
        self._model = doc
        dwg = binding.wrap(doc, self._mod.IDrawingDoc)
        dext = binding.wrap(doc.Extension, self._mod.IModelDocExtension)
        dext.SetUserPreferenceInteger(263, 0, 5)  # swUnitSystem = MMGS (the template was inch)
        dext.SetUserPreferenceInteger(49, 0, 2)   # 2 decimal places
        ok = dwg.Create3rdAngleViews2(model_path) if projection == "third" else dwg.Create1stAngleViews2(model_path)
        if not ok:
            sw.CloseDoc(doc.GetTitle())
            raise SolidWorksError("SolidWorks could not place the standard views.")
        if iso_view:
            w, h = self._sheet_size(dwg)
            iso = dwg.CreateDrawViewFromModelView3(model_path, "*Isometric", w * 0.78, h * 0.72, 0.0)
            if iso is None:
                raise SolidWorksError("SolidWorks could not place the isometric view.")
            binding.wrap(iso, self._mod.IView).UseSheetScale = True
        dims = (dwg.InsertModelAnnotations3(0, ANNOTATIONS["dimensions"], True, True, False, False) or ()) \
            if model_dimensions else ()
        result = {"ok": True, "drawing": doc.GetTitle(), "views": [self._view_entry(v) for v in self._views(dwg)],
                  "dimensions": len(dims)}
        if save_path:
            result["saved"] = self.save_drawing(save_path)["path"]
        return result

    def open_drawing(self, path: str) -> dict:
        sw = self._ensure()
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            raise SolidWorksError(f"No file {path}.")
        res = sw.OpenDoc6(path, SW_DOC_DRAWING, SW_OPEN_DOC_SILENT, "", 0, 0)
        doc = binding.wrap(res[0] if isinstance(res, tuple) else res, self._mod.IModelDoc2)
        if doc is None:
            raise SolidWorksError(f"SolidWorks could not open {path}.")
        # by file name: the title alone ('uav') also matches the drawing's assembly or part
        sw.ActivateDoc3(os.path.basename(doc.GetPathName() or path), False, 0, 0)
        active = binding.wrap(sw.ActiveDoc, self._mod.IModelDoc2)
        if active is None or os.path.normcase(active.GetPathName()) != os.path.normcase(doc.GetPathName()):
            raise SolidWorksError(f"SolidWorks opened {path} but would not bring it to the front.")
        self._model = doc
        return self.list_drawing_views()

    def list_drawing_views(self) -> dict:
        model, dwg = self._drawing()
        sheet = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet)
        w, h = self._sheet_size(dwg)
        return {"ok": True, "drawing": model.GetTitle(), "sheet": sheet.GetName(), "sheets": list(dwg.GetSheetNames() or ()),
                "sheet_size_mm": [round(m_to_mm(w), 1), round(m_to_mm(h), 1)],
                "views": [self._view_entry(v) for v in self._views(dwg)]}

    def insert_model_items(self, types: list | None = None, view: str | None = None) -> dict:
        """Bring the model's annotations into the drawing: dimensions, hole_callouts,
        notes, gtol, datums, surface_finish, weld_symbols, caterpillars and
        end_treatments (weld beads drawn along the joint and at its end),
        cosmetic_threads. Into one view (by name) or all views."""
        model, dwg = self._drawing()
        types = types or ["dimensions"]
        bad = [t for t in types if t not in ANNOTATIONS]
        if bad:
            raise SolidWorksError(f"Unknown type {', '.join(bad)}; use {', '.join(ANNOTATIONS)}.")
        mask = 0
        for t in types:
            mask |= ANNOTATIONS[t]
        model.ClearSelection2(True)
        if view:
            self._view(dwg, view)  # check it exists
            ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
            ext.SelectByID2(view, "DRAWINGVIEW", 0, 0, 0, False, 0, None, 0)
        # 0: from the whole model (1 would be from the selected feature); without all views, into the selected one
        items = dwg.InsertModelAnnotations3(0, mask, not view, True, False, False) or ()
        model.ClearSelection2(True)
        return {"ok": True, "inserted": len(items), "types": types}

    def add_note(self, text: str, x_mm: float, y_mm: float, height_mm: float | None = None) -> dict:
        """A note on the sheet at (x, y) mm from the sheet's lower-left corner."""
        model, _ = self._drawing()
        model.ClearSelection2(True)
        note = binding.wrap(model.InsertNote(text), self._mod.INote)
        if note is None:
            raise SolidWorksError("SolidWorks could not insert the note.")
        ann = binding.wrap(note.GetAnnotation(), self._mod.IAnnotation)
        ann.SetPosition2(mm_to_m(x_mm), mm_to_m(y_mm), 0.0)
        if height_mm:
            fmt = binding.wrap(ann.GetTextFormat(0), self._mod.ITextFormat)
            fmt.CharHeight = mm_to_m(height_mm)
            ann.SetTextFormat(0, False, fmt)
        model.GraphicsRedraw2()
        return {"ok": True, "note": note.GetName(), "position_mm": [x_mm, y_mm]}

    def _in_view_sketch(self, view, *points) -> tuple:
        """Sheet points (m) as points of the sketch of `view`, and what a sheet length is multiplied by there.
        What is drawn in an activated view goes into that sketch: in model size, from the view's own origin,
        and turned with the view. Its ModelToSketchTransform leads there from the sheet."""
        to_sketch = binding.wrap(binding.wrap(view.GetSketch(), self._mod.ISketch).ModelToSketchTransform,
                                 self._mod.IMathTransform)
        moved = [binding.wrap(self._math_point(x, y).MultiplyTransform(to_sketch), self._mod.IMathPoint).ArrayData[:2]
                 for x, y in points]
        return moved, to_sketch.ArrayData[12]

    def add_section_view(self, view: str | None = None, direction: str = "horizontal", offset_mm: float = 0.0,
                         label: str = "A", x_mm: float | None = None, y_mm: float | None = None) -> dict:
        """A section view cut through `view` by a horizontal or vertical line
        offset_mm from the view's centre (sheet mm), placed at (x, y) on the sheet
        (default: beside the view)."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        x0, y0, x1, y1 = v.GetOutline()
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        pad = 0.005
        if direction == "horizontal":
            a, b = (x0 - pad, cy + mm_to_m(offset_mm)), (x1 + pad, cy + mm_to_m(offset_mm))
            place = (cx, y0 - (y1 - y0) * 0.75)
        elif direction == "vertical":
            a, b = (cx + mm_to_m(offset_mm), y0 - pad), (cx + mm_to_m(offset_mm), y1 + pad)
            place = (x1 + (x1 - x0) * 0.75, cy)
        else:
            raise SolidWorksError("direction must be 'horizontal' or 'vertical'.")
        if x_mm is not None and y_mm is not None:
            place = (mm_to_m(x_mm), mm_to_m(y_mm))
        model.ClearSelection2(True)
        dwg.ActivateView(v.GetName2())
        (a, b), _ = self._in_view_sketch(v, a, b)
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sk.AddToDB = True  # no snapping to what lies near
        try:
            line = sk.CreateLine(a[0], a[1], 0.0, b[0], b[1], 0.0)
        finally:
            sk.AddToDB = False
        if line is None:
            raise SolidWorksError("Could not draw the section line.")
        model.ClearSelection2(True)
        binding.wrap(line, self._mod.ISketchSegment).Select4(False, None)
        sv = binding.wrap(dwg.CreateSectionViewAt5(place[0], place[1], 0.0, label, 0, None, 0.0), self._mod.IView)
        model.ClearSelection2(True)
        if sv is None:
            raise SolidWorksError("SolidWorks could not create the section view (does the line cross the part?).")
        return {"ok": True, "view": self._view_entry(sv)}

    def add_detail_view(self, view: str | None, center_mm: list, radius_mm: float, scale: float = 2.0,
                        label: str = "B", x_mm: float | None = None, y_mm: float | None = None) -> dict:
        """A detail view of the circle (centre and radius on the sheet, mm) in `view`, at `scale` x."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        x0, y0, x1, y1 = v.GetOutline()
        dwg.ActivateView(v.GetName2())
        (centre,), size = self._in_view_sketch(v, (mm_to_m(center_mm[0]), mm_to_m(center_mm[1])))
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sk.AddToDB = True
        try:
            circle = sk.CreateCircleByRadius(centre[0], centre[1], 0.0, mm_to_m(radius_mm) * size)
        finally:
            sk.AddToDB = False
        if circle is None:
            raise SolidWorksError("Could not draw the detail circle.")
        model.ClearSelection2(True)
        binding.wrap(circle, self._mod.ISketchSegment).Select4(False, None)
        px = mm_to_m(x_mm) if x_mm is not None else x1 + (x1 - x0) * 0.6
        py = mm_to_m(y_mm) if y_mm is not None else y1
        num, den = (scale, 1.0) if scale >= 1 else (1.0, 1.0 / scale)
        dv = binding.wrap(dwg.CreateDetailViewAt4(px, py, 0.0, 0, num, den, label, 1, True, False, False, 5),
                          self._mod.IView)
        model.ClearSelection2(True)
        if dv is None:
            raise SolidWorksError("SolidWorks could not create the detail view.")
        return {"ok": True, "view": self._view_entry(dv)}

    def add_bom_table(self, view: str | None = None, bom_type: str = "parts_only", template: str | None = None,
                      x_mm: float | None = None, y_mm: float | None = None, balloons: bool = True) -> dict:
        """A BOM table for an assembly drawing view, at (x, y) (default: top-left
        of the sheet), with auto balloons."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        if bom_type not in BOM_TYPES:
            raise SolidWorksError(f"bom_type must be one of {', '.join(BOM_TYPES)}.")
        if template is None:
            sw = self._ensure()
            root = os.path.dirname(sw.GetExecutablePath() + os.sep) if hasattr(sw, "GetExecutablePath") else ""
            template = os.path.join(root, "lang", "english", "bom-standard.sldbomtbt")
            if not os.path.isfile(template):
                template = r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english\bom-standard.sldbomtbt"
        _, sheet_h = self._sheet_size(dwg)
        x = mm_to_m(x_mm) if x_mm is not None else 0.01
        y = mm_to_m(y_mm) if y_mm is not None else sheet_h - 0.01
        cfg = v.ReferencedConfiguration or ""
        bom = v.InsertBomTable4(False, x, y, 1, BOM_TYPES[bom_type], cfg, template, False, 1, False)
        if bom is None:
            raise SolidWorksError("SolidWorks could not insert the BOM (is the view of an assembly?).")
        table = binding.wrap(bom, self._mod.ITableAnnotation)
        rows = [[table.Text(r, c) for c in range(table.ColumnCount)] for r in range(table.RowCount)]
        if balloons:
            model.ClearSelection2(True)
            ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
            ext.SelectByID2(v.GetName2(), "DRAWINGVIEW", 0, 0, 0, False, 0, None, 0)
            try:
                opts = binding.wrap(dwg.CreateAutoBalloonOptions(), self._mod.IAutoBalloonOptions)
                dwg.AutoBalloon5(opts)
            except Exception:  # noqa: BLE001 - balloons are a nicety
                pass
            model.ClearSelection2(True)
        return {"ok": True, "rows": rows}

    def save_drawing(self, path: str) -> dict:
        """Save the active drawing as .slddrw, or export it as .pdf / .dxf / .dwg."""
        model, _ = self._drawing()
        abs_path = os.path.abspath(path)
        ext = os.path.splitext(abs_path)[1].lstrip(".").lower()
        if ext not in DRAWING_SAVE_FORMATS:
            raise SolidWorksError(f"Save a drawing as {', '.join(sorted(DRAWING_SAVE_FORMATS))}.")
        self._write_via_saveas3(abs_path, model)
        return {"ok": True, "path": abs_path, "bytes": os.path.getsize(abs_path)}

    def close_drawing(self) -> dict:
        model, _ = self._drawing()
        title = model.GetTitle()
        # by path when saved: a drawing usually shares its title with its model ('uav'),
        # and CloseDoc by title then closes the model's window instead
        self._sw.CloseDoc(model.GetPathName() or title)
        self._model = None
        still = [d for d in self._open_docs() if d is not None and int(d.GetType()) == 3 and d.GetTitle() == title]
        if still:
            raise SolidWorksError(f"SolidWorks did not close drawing '{title}'.")
        return {"ok": True, "closed": title}

    def _open_docs(self) -> list:
        out, d = [], self._sw.GetFirstDocument()
        while d is not None:
            w = binding.wrap(d, self._mod.IModelDoc2)
            out.append(w)
            d = w.GetNext()
        return out

    # --- BOM straight from an assembly ---------------------------------------

    def export_bom(self, path: str, top_level_only: bool = False,
                   properties: list | None = None) -> dict:
        """Write the active assembly's bill of materials to .csv: one row per
        part/configuration with quantity, mass and chosen custom properties."""
        model = self._require_type(SW_DOC_ASSEMBLY, "an assembly")
        asm = binding.wrap(model, self._mod.IAssemblyDoc)
        properties = properties or ["PartNo", "Description", "Material"]
        rows = {}
        for c in asm.GetComponents(top_level_only) or ():
            comp = binding.wrap(c, self._mod.IComponent2)
            if comp.IsSuppressed() or comp.ExcludeFromBOM:
                continue
            doc = binding.wrap(comp.GetModelDoc2(), self._mod.IModelDoc2)
            path_name = comp.GetPathName()
            cfg = comp.ReferencedConfiguration
            if not top_level_only and doc is not None and int(doc.GetType()) == SW_DOC_ASSEMBLY:
                continue  # sub-assemblies: their parts are counted
            key = (path_name, cfg)
            if key in rows:
                rows[key]["qty"] += 1
                continue
            entry = {"part": os.path.splitext(os.path.basename(path_name))[0], "configuration": cfg, "qty": 1,
                     "mass_kg": "", "file": path_name}
            if doc is not None:
                ext = binding.wrap(doc.Extension, self._mod.IModelDocExtension)
                for scope in (cfg, ""):
                    mgr = binding.wrap(ext.CustomPropertyManager(scope), self._mod.ICustomPropertyManager)
                    names = mgr.GetNames() or ()
                    for p in properties:
                        if p in names and not entry.get(p):
                            entry[p] = mgr.Get6(p, False)[2]
                if "Material" in properties and not entry.get("Material") and int(doc.GetType()) == SW_DOC_PART:
                    # no such property in the file: the material the part really has
                    part = binding.wrap(doc, self._mod.IPartDoc)
                    entry["Material"] = self._first(part.GetMaterialPropertyName2(cfg))
                try:
                    mp = binding.wrap(ext.CreateMassProperty(), self._mod.IMassProperty)
                    mp.UseSystemUnits = True
                    entry["mass_kg"] = round(mp.Mass, 6)
                except Exception:  # noqa: BLE001
                    pass
            rows[key] = entry
        out = list(rows.values())
        cols = ["item", "part", "configuration", "qty", *properties, "mass_kg", "file"]
        abs_path = os.path.abspath(path)
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        with open(abs_path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for i, r in enumerate(out, 1):
                w.writerow({"item": i, **r})
        total = sum((r["mass_kg"] or 0) * r["qty"] for r in out)
        return {"ok": True, "path": abs_path, "lines": len(out), "total_qty": sum(r["qty"] for r in out),
                "total_mass_kg": round(total, 6), "rows": out}
