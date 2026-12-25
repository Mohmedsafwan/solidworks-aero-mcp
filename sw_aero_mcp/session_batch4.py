"""Batch 4: weldment finishing, more drawing tools, aero sizing, fuselage and nose-cone builder."""

import datetime
import math
import re

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from . import aero_calc
from .session_batch3 import _dispatches

SW_BODY_SOLID = 0

# drawing property -> which document carries it in SolidWorks' standard title block
MODEL_PROPS = {"description": "Description", "part_number": "PartNo", "material": "Material",
               "finish": "Finish", "weight": "Weight", "title": "Title"}
DRAWING_PROPS = {"drawn_by": "DrawnBy", "drawn_date": "DrawnDate", "checked_by": "CheckedBy",
                 "checked_date": "CheckedDate", "approved_by": "EngineeringApproval",
                 "approved_date": "EngAppDate", "company": "CompanyName", "revision": "Revision"}


class Batch4:
    # --- picking ---------------------------------------------------------------

    def _b4_solids(self):
        part = self._require_part()
        return [binding.wrap(b, self._mod.IBody2) for b in (part.GetBodies2(SW_BODY_SOLID, True) or ())]

    def _face_at(self, point_mm: list):
        """The solid face nearest a point (mm) across all bodies, and its body."""
        p = [mm_to_m(c) for c in point_mm]
        best = (None, None, 1e9)
        for b in self._b4_solids():
            for f in b.GetFaces() or ():
                f = binding.wrap(f, self._mod.IFace2)
                q = f.GetClosestPointOn(*p)
                if q is None:
                    continue
                d = math.dist(p, list(q)[:3])
                if d < best[2]:
                    best = (f, b, d)
        if best[0] is None or best[2] > mm_to_m(2.0):
            raise SolidWorksError(f"No face within 2 mm of {point_mm}.")
        return best[0], best[1]

    def _body_at(self, point_mm: list):
        return self._face_at(point_mm)[1]

    # --- weldments -------------------------------------------------------------

    def add_gusset(self, face1_point_mm: list, face2_point_mm: list, leg1_mm: float, leg2_mm: float,
                   thickness_mm: float, triangle: bool = True, location: str = "center",
                   chamfer_mm: float = 0.0, name: str = "Gusset") -> dict:
        """A gusset plate between two planar faces of two members meeting at a
        corner: legs along each face, plate thickness (both sides of the centre).
        triangle=False gives a polygon (clipped) gusset with chamfer_mm."""
        model = self._require_model()
        f1, _ = self._face_at(face1_point_mm)
        f2, _ = self._face_at(face2_point_mm)
        model.ClearSelection2(True)
        if not (binding.wrap(f1, self._mod.IEntity).Select4(False, self._mark(1))
                and binding.wrap(f2, self._mod.IEntity).Select4(True, self._mark(1))):
            raise SolidWorksError("Could not select the two faces.")
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        before = self._feature_names()
        loc = {"start": 0, "center": 1, "end": 2}[location]
        d3 = mm_to_m(chamfer_mm or min(leg1_mm, leg2_mm) / 3)
        res = fm.InsertGussetFeature3(mm_to_m(thickness_mm), 1, loc, not triangle, mm_to_m(leg1_mm),
                                      mm_to_m(leg2_mm), d3, math.radians(45), d3, False, 0.0, 0, False, False,
                                      False, 0.0, 0.0, math.radians(45), False, False)
        model.ClearSelection2(True)
        feat = binding.wrap(res, self._mod.IFeature) if res is not None else self._take_new(before, "gusset", None)
        return self._finish_feature(feat, name)

    # --- drawings --------------------------------------------------------------

    def add_break(self, view: str, orientation: str, from_mm: float, to_mm: float, gap_mm: float = 10.0,
                  style: str = "zigzag") -> dict:
        """Broken view: remove the middle of a long view between two part coordinates
        (from_mm..to_mm along the part's x for orientation='vertical' break lines, y
        for 'horizontal')."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        o = {"horizontal": 1, "vertical": 2}[orientation]
        st = {"straight": 1, "zigzag": 2, "curve": 3, "small_zigzag": 4, "jagged": 5}[style]
        pos = v.Position  # break positions are measured from the view's centre on the sheet
        if o == 2:
            p1 = self._sheet_xy(view, [from_mm, 0, 0])[0] - m_to_mm(pos[0])
            p2 = self._sheet_xy(view, [to_mm, 0, 0])[0] - m_to_mm(pos[0])
        else:
            p1 = self._sheet_xy(view, [0, from_mm, 0])[1] - m_to_mm(pos[1])
            p2 = self._sheet_xy(view, [0, to_mm, 0])[1] - m_to_mm(pos[1])
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        model.ClearSelection2(True)
        ext.SelectByID2(v.GetName2(), "DRAWINGVIEW", 0, 0, 0, False, 0, None, 0)
        brk = v.InsertBreak(o, mm_to_m(min(p1, p2)), mm_to_m(max(p1, p2)), st)
        if brk is None:
            raise SolidWorksError("SolidWorks could not insert the break lines.")
        if gap_mm:
            try:
                binding.wrap(brk, self._mod.IBreakLine).Gap = mm_to_m(gap_mm)  # may not exist in every version
            except Exception:  # noqa: BLE001
                pass
        dwg.BreakView()
        model.ClearSelection2(True)
        model.ForceRebuild3(False)
        after = self._view(dwg, view)
        return {"ok": True, "view": self._view_entry(after), "broken": bool(after.IsBroken()) if hasattr(after, "IsBroken") else None}

    def add_ordinate_dimensions(self, view: str, model_points_mm: list, direction: str = "horizontal",
                                at_mm: list | None = None) -> dict:
        """Ordinate (baseline) dimensions in a view: the first point is the zero
        datum, the rest are measured from it. Points lie on edges or vertices
        (part mm). direction 'horizontal' measures x, 'vertical' y. at_mm: where the
        dimension line goes on the sheet (default just below/left of the view)."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        pts = [self._sheet_xy(view, p) for p in model_points_mm]
        model.ClearSelection2(True)
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        for i, (x, y) in enumerate(pts):
            ok = ext.SelectByID2("", "VERTEX", mm_to_m(x), mm_to_m(y), 0, i > 0, 0, None, 0) or \
                ext.SelectByID2("", "EDGE", mm_to_m(x), mm_to_m(y), 0, i > 0, 0, None, 0)
            if not ok:
                raise SolidWorksError(f"Nothing to dimension at part point {model_points_mm[i]}.")
        out = v.GetOutline()
        if at_mm is None:
            at = (m_to_mm(out[0]) + 5, m_to_mm(out[1]) - 10) if direction == "horizontal" else \
                (m_to_mm(out[0]) - 10, m_to_mm(out[1]) + 5)
        else:
            at = at_mm
        kind = 3 if direction == "horizontal" else 2
        n0 = v.GetDisplayDimensionCount()
        dwg.AddOrdinateDimension2(kind, mm_to_m(at[0]), mm_to_m(at[1]), 0)  # returns False even when it works
        model.ClearSelection2(True)
        model.SetPickMode()  # leave the ordinate tool, or later edge picks select nothing
        added = self._view(dwg, view).GetDisplayDimensionCount() - n0
        if added <= 0:
            raise SolidWorksError("SolidWorks could not add the ordinate dimensions.")
        return {"ok": True, "dimensions_added": added, "direction": direction}

    def add_balloons(self, view: str, layout: str = "square") -> dict:
        """Auto balloons (BOM item numbers) on one assembly drawing view."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        model.ClearSelection2(True)
        if not ext.SelectByID2(v.GetName2(), "DRAWINGVIEW", 0, 0, 0, False, 0, None, 0):
            raise SolidWorksError(f"Could not select view '{view}'.")
        opts = binding.wrap(dwg.CreateAutoBalloonOptions(), self._mod.IAutoBalloonOptions)
        opts.Layout = {"square": 1, "circle": 2, "top": 3, "bottom": 4, "right": 5, "left": 6}[layout]
        res = dwg.AutoBalloon5(opts)
        model.ClearSelection2(True)
        n = len(res) if res else 0
        if not n:
            raise SolidWorksError("No balloons were added: every part in this view is already ballooned, or it is not "
                                  "an assembly view with a BOM table.")
        return {"ok": True, "balloons": n}

    def fill_title_block(self, values: dict) -> dict:
        """Fill the title block: keys description, part_number, material, finish,
        weight, title (stored on the part/assembly, as the standard template reads
        them) and drawn_by, drawn_date, checked_by, checked_date, approved_by,
        approved_date, company, revision (stored on the drawing). drawn_date defaults
        to today. Unknown keys are written to the drawing as-is."""
        model, dwg = self._drawing()
        v = binding.wrap(dwg.GetFirstView(), self._mod.IView)
        v = binding.wrap(v.GetNextView(), self._mod.IView)
        if v is None:
            raise SolidWorksError("The drawing has no model view.")
        ref = binding.wrap(v.ReferencedDocument, self._mod.IModelDoc2)
        values = dict(values)
        values.setdefault("drawn_date", datetime.date.today().strftime("%d-%m-%Y"))
        written = {"model": {}, "drawing": {}}
        for key, val in values.items():
            if key in MODEL_PROPS and ref is not None:
                doc, prop, where = ref, MODEL_PROPS[key], "model"
            else:
                doc, prop, where = model, DRAWING_PROPS.get(key, key), "drawing"
            pm = binding.wrap(binding.wrap(doc.Extension, self._mod.IModelDocExtension).CustomPropertyManager(""),
                              self._mod.ICustomPropertyManager)
            pm.Add3(prop, 30, str(val), 2)
            written[where][prop] = str(val)
        if ref is not None and written["model"]:
            ref.SetSaveFlag()
        model.ForceRebuild3(False)
        model.GraphicsRedraw2()
        out = {"ok": True, "written": written,
               "note": "part/assembly properties are saved with that file; save it too"}
        sheet = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet)
        fmt = str(sheet.GetTemplateName() or "")
        if not fmt or fmt.startswith("*"):
            out["warning"] = ("This sheet has no sheet format (title block), so nothing shows yet. The values are "
                              "stored as properties and appear once a sheet format with a title block is used.")
        return out

    # --- aero sizing -----------------------------------------------------------

    @staticmethod
    def atmosphere(altitude_m: float = 0.0, delta_t_k: float = 0.0) -> dict:
        return {"ok": True, **aero_calc.isa(altitude_m, delta_t_k)}

    @staticmethod
    def flight_performance(mass_kg: float, wing_area_m2: float, speed_ms: float, altitude_m: float = 0.0,
                           cl_max: float = 1.4, cd0: float = 0.03, aspect_ratio: float | None = None,
                           oswald_e: float = 0.8, mac_m: float | None = None, propulsive_eff: float = 0.7) -> dict:
        return {"ok": True, **aero_calc.flight_performance(mass_kg, wing_area_m2, speed_ms, altitude_m, cl_max, cd0,
                                                           aspect_ratio, oswald_e, mac_m, propulsive_eff)}

    @staticmethod
    def tail_volumes(wing_area_m2: float, mac_m: float, span_m: float, h_tail_area_m2: float,
                     h_tail_arm_m: float, v_tail_area_m2: float, v_tail_arm_m: float) -> dict:
        return {"ok": True, **aero_calc.tail_volumes(wing_area_m2, mac_m, span_m, h_tail_area_m2, h_tail_arm_m,
                                                     v_tail_area_m2, v_tail_arm_m)}

    # --- fuselage / nacelle ----------------------------------------------------

    def add_fuselage(self, stations: list, name: str = "Fuselage", surface: bool = False) -> dict:
        """Loft a fuselage/nacelle along +X through cross-sections. stations:
        [{"x_mm": 0, "width_mm": 80, "height_mm": 100, "y_mm": 0, "z_mm": 0,
        "exponent": 2}, ...]: width along Z, height along Y, centre (y, z);
        exponent 2 = ellipse, 3-5 = boxier. Use add_nose_cone for a pointed nose."""
        self._require_part()
        if len(stations) < 2:
            raise SolidWorksError("Give at least 2 stations.")
        st = sorted(stations, key=lambda s: s["x_mm"])
        sections = []
        for i, s in enumerate(st):
            pts = aero_calc.superellipse(s["width_mm"], s["height_mm"], s.get("exponent", 2.0), 32)
            yc, zc = s.get("y_mm", 0.0), s.get("z_mm", 0.0)
            # Right-plane sketches: u = -z, v = y
            uv = [(-(zc + du), yc + dv) for du, dv in pts]
            sk = self._sketch_2d("right", s["x_mm"], [{"points": uv, "kind": "spline", "closed": True}],
                                 f"{name}_S{i + 1}")
            p0 = pts[0]
            sections.append((sk["sketch"], (s["x_mm"], yc + p0[1], zc + p0[0])))
        feat = self._loft(sections, surface, None, name)
        r = self._finish(feat, name, surface)
        r["stations"] = len(st)
        r["length_mm"] = st[-1]["x_mm"] - st[0]["x_mm"]
        return r

    def add_nose_cone(self, shape: str, length_mm: float, radius_mm: float, x_mm: float = 0.0,
                      y_mm: float = 0.0, z_mm: float = 0.0, tail: bool = False, param: float = 0.5,
                      name: str = "NoseCone") -> dict:
        """A solid body of revolution about an axis parallel to X: shape conical,
        tangent_ogive, elliptical, parabolic (param K'), power (param n),
        von_karman or lv_haack. The tip is at x_mm and the base (radius_mm) at
        x_mm + length_mm; tail=True points it the other way (tail cone/boat tail)."""
        self._require_part()
        prof = aero_calc.nose_profile(shape, length_mm, radius_mm, 25, param)
        if tail:
            prof = [(length_mm - x, r) for x, r in prof][::-1]  # base at start, tip at end
        pts = [(x_mm + x, y_mm + r) for x, r in prof]
        axis_pt = (x_mm, y_mm) if tail else (x_mm + length_mm, y_mm)
        # Front-plane sketch moved to z: u = x, v = y; spline + closing lines + centreline on the axis
        spline_pts = [list(p) for p in pts]
        lines = [list(pts[-1]), list(axis_pt), list(pts[0])]
        chains = [{"points": spline_pts, "kind": "spline"}, {"points": lines, "kind": "lines"},
                  {"points": [[x_mm - 1, y_mm], [x_mm + length_mm + 1, y_mm]], "kind": "centerline"}]
        sk = self._sketch_2d("front", z_mm, chains, f"{name}_Sketch")
        model = self._require_model()
        model.ClearSelection2(True)
        self._select_sketch(sk["sketch"])
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        before = self._feature_names()
        res = fm.FeatureRevolve2(True, True, False, False, False, False, 0, 0, 2 * math.pi, 0.0, False, False,
                                 0.0, 0.0, 0, 0.0, 0.0, True, True, True)
        model.ClearSelection2(True)
        feat = binding.wrap(res, self._mod.IFeature) if res is not None else self._take_new(before, "revolve", None)
        r = self._finish_feature(feat, name)
        r["expected_volume_mm3"] = round(self._revolved_volume(prof), 1)
        return r

    @staticmethod
    def _revolved_volume(prof: list) -> float:
        """Volume of the solid of revolution of a sampled radius profile (frustum sum)."""
        v = 0.0
        for (x1, r1), (x2, r2) in zip(prof, prof[1:]):
            v += math.pi * abs(x2 - x1) * (r1 * r1 + r1 * r2 + r2 * r2) / 3
        return v
