"""Batch 6b: dimensions between edges, tolerances, hole tables, extra sheets and center marks.

Mixin for AeroSession. Edges, corners and holes are picked by a point in part mm among what a view really
shows, not by a click on the sheet, so overlapping lines are not mixed up.
"""

import math
import os

from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_surfaces import _point

VIEW_EDGES = 1  # swViewEntityType_e
ANNOTATION_CENTER_MARK = 13  # swAnnotationType_e
CENTER_MARK_SINGLE = 2  # swCenterMarkStyle_e
PICK_TOLERANCE_MM = 0.05
DIMENSIONS = {"auto": "AddDimension2", "horizontal": "AddHorizontalDimension2", "vertical": "AddVerticalDimension2",
              "diameter": "AddDiameterDimension2", "radius": "AddRadialDimension2"}
TOLERANCES = {"none": 0, "basic": 1, "bilateral": 2, "limit": 3, "symmetric": 4, "min": 5, "max": 6, "fit": 7}  # swTolType_e
SHEET_VIEWS = {"front": "*Front", "back": "*Back", "left": "*Left", "right": "*Right", "top": "*Top", "bottom": "*Bottom",
               "iso": "*Isometric", "dimetric": "*Dimetric", "trimetric": "*Trimetric"}
HOLE_TABLES = {"letters": "standard hole table--letters.sldholtbt", "numbers": "standard hole table--numbers.sldholtbt",
               "combined": "hole table--sizes combined--letters.sldholtbt"}
SCALES = [(10, 1), (5, 1), (2, 1), (1, 1), (1, 2), (1, 5), (1, 10), (1, 20), (1, 50), (1, 100), (1, 200), (1, 500)]
PROGRAM = r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS"


def _limits(kind: str, plus, minus) -> tuple:
    """(lower, upper) deviation for a tolerance: 'symmetric' takes plus only, 'bilateral' and 'limit' plus and
    minus, each with its sign (minus=-0.1 or 0.1 both mean 0.1 below). Pure, unit-tested."""
    if kind == "symmetric":
        if plus is None or plus <= 0 or minus is not None:
            raise SolidWorksError("symmetric needs plus above 0, and no minus.")
        return -float(plus), float(plus)
    if kind in ("bilateral", "limit"):
        if plus is None or minus is None:
            raise SolidWorksError(f"{kind} needs plus and minus.")
        upper, lower = float(plus), -abs(float(minus)) if plus >= 0 else float(minus)
        if lower >= upper:
            raise SolidWorksError(f"The lower deviation {lower:g} is not below the upper {upper:g}.")
        return lower, upper
    if plus is not None or minus is not None:
        raise SolidWorksError(f"{kind} takes no plus or minus.")
    return 0.0, 0.0


def _grid(count: int, width: float, height: float) -> list:
    """Centres of `count` views spread over a sheet; pure, unit-tested."""
    columns = math.ceil(math.sqrt(count))
    rows = math.ceil(count / columns)
    return [(width * (i % columns + 0.5) / columns, height * (1 - (i // columns + 0.5) / rows)) for i in range(count)]


class SheetTools:
    # --- what a view shows -----------------------------------------------------------

    def _shown_edges(self, view) -> list:
        """(edge, component transform or None) of every edge the view shows."""
        out, exploded = [], bool(view.IsExploded())
        if exploded and not binding.wrap(view.ReferencedDocument, self._mod.IModelDoc2).IsExploded():
            raise SolidWorksError(f"'{view.GetName2()}' shows the assembly exploded: explode it in its own window too "
                                  "(show_exploded), or its parts cannot be found.")
        for comp in view.GetVisibleComponents() or (None,):
            edges = [e for e in view.GetVisibleEntities2(comp, VIEW_EDGES) or () if e is not None]
            # the components a view lists do not tell their place; the one in the model that owns the edge does
            owner = binding.wrap(edges[0], self._mod.IEntity).GetComponent() if edges else None
            place = None
            if owner is not None:  # Transform2 is where the model shows it now, exploded or not
                owner = binding.wrap(owner, self._mod.IComponent2)
                place = binding.wrap(owner.Transform2 if exploded else owner.GetSpecificTransform(True), self._mod.IMathTransform)
            out += [(e, place) for e in edges]
        return out

    def _shown_corners(self, view) -> list:
        """(vertex, point in model mm) of the ends of those edges. A view's own list of vertices gives their
        points shifted by the place of the view on the sheet."""
        out, seen = [], set()
        for raw, place in self._shown_edges(view):
            edge = binding.wrap(raw, self._mod.IEdge)
            for end in (edge.GetStartVertex(), edge.GetEndVertex()):
                if end is None:
                    continue
                at = self._in_view(place, binding.wrap(end, self._mod.IVertex).GetPoint())
                if tuple(at) not in seen:
                    seen.add(tuple(at))
                    out.append((end, at))
        return out

    def _in_view(self, place, xyz_m) -> list:
        """A point of a component (m) in the coordinates of the model in the view, mm."""
        return self._to_model_mm(place, *xyz_m) if place is not None else [m_to_mm(c) for c in xyz_m]

    def _circles(self, view) -> list:
        """The full circles a view shows round: entity, centre (model mm), centre on the sheet (mm), radius, hole or not."""
        name, out = view.GetName2(), []
        for raw, place in self._shown_edges(view):
            edge = binding.wrap(raw, self._mod.IEdge)
            curve = binding.wrap(edge.GetCurve(), self._mod.ICurve)
            if curve is None or not curve.IsCircle() or edge.GetStartVertex() is not None:
                continue
            c = curve.CircleParams
            centre = self._in_view(place, c[:3])
            tip = self._in_view(place, [c[i] + c[3 + i] * 0.01 for i in range(3)])  # 10 mm along the axis
            on_sheet = self._sheet_xy(name, centre)
            if math.dist(on_sheet, self._sheet_xy(name, tip)) > 0.01:
                continue  # seen at an angle: an ellipse or a line
            out.append({"entity": raw, "centre": centre, "sheet": on_sheet, "radius": m_to_mm(c[6]),
                        "hole": self._bounds_hole(edge, c)})
        return out

    def _bounds_hole(self, edge, circle) -> bool:
        """Does a face round this circle look towards the axis, as the wall of a hole does?"""
        for raw in edge.GetTwoAdjacentFaces2() or ():
            face = binding.wrap(raw, self._mod.IFace2)
            if face is None:
                continue
            surface = binding.wrap(face.GetSurface(), self._mod.ISurface)
            if not (surface.IsCylinder() or surface.IsCone()):
                continue
            box = face.GetBox()
            mid = [(box[i] + box[3 + i]) / 2 for i in range(3)]
            on = face.GetClosestPointOn(mid[0] + circle[6] * 0.3, mid[1] + circle[6] * 0.2, mid[2] + circle[6] * 0.1)
            normal = surface.EvaluateAtPoint(*on[:3])
            sign = -1 if face.FaceInSurfaceSense() else 1
            along = sum((on[i] - circle[i]) * circle[3 + i] for i in range(3))
            outward = [on[i] - circle[i] - along * circle[3 + i] for i in range(3)]
            if sum(sign * normal[i] * outward[i] for i in range(3)) < 0:
                return True
        return False

    def _pick_shown(self, view, point_mm, circles: list, what: str):
        """The corner, hole centre or edge a view shows at a point (part mm): (kind, entity)."""
        p = _point(point_mm, what)
        name = view.GetName2()
        target = self._sheet_xy(name, p)
        reach = PICK_TOLERANCE_MM * max(1.0, self._view_scale(view))
        for raw, at in self._shown_corners(view):
            if math.dist(self._sheet_xy(name, at), target) <= reach:
                return "corner", raw
        for c in circles:
            if math.dist(c["sheet"], target) <= reach:
                return "circle", c["entity"]
        best = None
        for raw, place in self._shown_edges(view):
            local = [mm_to_m(c) for c in p]
            if place is not None:
                back = binding.wrap(place.Inverse(), self._mod.IMathTransform)
                local = [mm_to_m(c) for c in self._to_model_mm(back, *local)]
            near = binding.wrap(raw, self._mod.IEdge).GetClosestPointOn(*local)
            if not near:
                continue
            at = self._in_view(place, near[:3])
            gap = (round(math.dist(self._sheet_xy(name, at), target), 3), math.dist(at, p))
            if best is None or gap < best[0]:
                best = (gap, raw)
        if best is None or best[0][0] > reach:
            off = "" if best is None else f" (the nearest edge is {best[0][0] / max(self._view_scale(view), 1e-9):.2f} mm away)"
            raise SolidWorksError(f"'{name}' shows no corner, edge or hole centre at {p}{off}.")
        curve = binding.wrap(binding.wrap(best[1], self._mod.IEdge).GetCurve(), self._mod.ICurve)
        return ("circle" if curve.IsCircle() else "edge"), best[1]

    @staticmethod
    def _view_scale(view) -> float:
        ratio = view.ScaleRatio or (1.0, 1.0)
        return float(ratio[0]) / float(ratio[1])

    def _select_shown(self, view, raw, append: bool, mark: int = 0) -> None:
        data = self._mark(mark)
        data.View = view
        if not binding.wrap(raw, self._mod.IEntity).Select4(append, data):
            raise SolidWorksError("SolidWorks could not select the edge in the view.")

    # --- dimensions ---------------------------------------------------------------------

    def add_drawing_dimension(self, view: str, points_mm: list, kind: str = "auto", at_mm: list | None = None) -> dict:
        """A dimension between two edges, corners or hole centres of a view, or of one edge."""
        if kind not in DIMENSIONS:
            raise SolidWorksError(f"kind must be one of {', '.join(DIMENSIONS)}.")
        points = [points_mm] if points_mm and not isinstance(points_mm[0], (list, tuple)) else list(points_mm or ())
        if len(points) not in (1, 2) or (kind in ("diameter", "radius") and len(points) != 1):
            raise SolidWorksError("Give one point (the length of an edge, a diameter or radius) or two (the distance).")
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        circles = self._circles(v)
        picked = [self._pick_shown(v, p, circles, "points_mm") for p in points]
        if len(picked) == 1 and picked[0][0] == "corner":
            raise SolidWorksError(f"{points[0]} is a corner: pick a point in the middle of the edge.")
        if kind in ("diameter", "radius") and picked[0][0] != "circle":
            raise SolidWorksError(f"There is no circle or arc at {points[0]}.")
        dwg.ActivateView(v.GetName2())
        model.ClearSelection2(True)
        for i, (_, raw) in enumerate(picked):
            self._select_shown(v, raw, i > 0)
        x0, y0, x1, y1 = (m_to_mm(c) for c in v.GetOutline())
        on_sheet = [self._sheet_xy(view, p) for p in points]
        mx, my = (sum(c[i] for c in on_sheet) / len(on_sheet) for i in (0, 1))
        flat = abs(on_sheet[0][0] - on_sheet[-1][0]) < abs(on_sheet[0][1] - on_sheet[-1][1])
        beside = (x1 + 8, my) if kind == "vertical" or kind == "auto" and flat else (mx, y1 + 8)
        if kind in ("diameter", "radius"):
            beside = (mx + 15, my + 15)
        x, y = at_mm or beside
        raw = getattr(model, DIMENSIONS[kind])(mm_to_m(x), mm_to_m(y), 0.0)
        model.ClearSelection2(True)
        model.SetPickMode()
        shown = binding.wrap(raw, self._mod.IDisplayDimension) if raw is not None else None
        if shown is None:
            raise SolidWorksError(f"SolidWorks made no {kind} dimension from {points}.")
        dim = binding.wrap(shown.GetDimension2(0), self._mod.IDimension)
        unit, _, from_system = self._dimension_unit(dim)
        value = from_system(dim.SystemValue)
        if abs(value) < 1e-6:
            binding.wrap(shown.GetAnnotation(), self._mod.IAnnotation).Select3(False, None)
            model.EditDelete()
            raise SolidWorksError(f"The {kind} distance between {points} is 0.")
        return {"ok": True, "dimension": dim.GetNameForSelection(), f"value_{unit}": round(value, 4), "kind": kind,
                "picked": [k for k, _ in picked], "at_mm": [round(x, 2), round(y, 2)]}

    def _drawing_dimension(self, dwg, name: str):
        """A dimension shown on the current sheet, by name."""
        known = []
        for v in self._views(dwg):
            for raw in v.GetDisplayDimensions() or ():
                dim = binding.wrap(binding.wrap(raw, self._mod.IDisplayDimension).GetDimension2(0), self._mod.IDimension)
                known.append(dim.GetNameForSelection())
                if known[-1].lower() == name.lower():
                    return dim
        raise SolidWorksError(f"No dimension '{name}' on this sheet (there are: {', '.join(known) or 'none'}).")

    def set_tolerance(self, dimension: str, kind: str = "symmetric", plus: float | None = None,
                      minus: float | None = None, hole_fit: str | None = None, shaft_fit: str | None = None) -> dict:
        """Give a dimension of a drawing, part or assembly a tolerance; kind='none' takes it off."""
        if kind not in TOLERANCES:
            raise SolidWorksError(f"kind must be one of {', '.join(TOLERANCES)}.")
        if (kind == "fit") != bool(hole_fit or shaft_fit):
            raise SolidWorksError("fit needs hole_fit (such as 'H7') or shaft_fit ('g6'); other kinds take neither.")
        lower, upper = _limits(kind, plus, minus)
        model = self._require_model()
        if int(model.GetType()) == 3:
            dim = self._drawing_dimension(self._drawing()[1], dimension)
        else:
            dim = self._dimension(dimension)
        unit, to_system, from_system = self._dimension_unit(dim)
        tol = binding.wrap(dim.Tolerance, self._mod.IDimensionTolerance)
        old = (tol.Type, tol.GetMinValue(), tol.GetMaxValue())
        tol.Type = TOLERANCES[kind]
        fine = tol.Type == TOLERANCES[kind]
        if fine and kind in ("bilateral", "limit", "symmetric"):
            tol.SetValues(to_system(lower), to_system(upper))
            fine = abs(from_system(tol.GetMaxValue()) - upper) < 1e-6
            if kind != "symmetric":
                fine = fine and abs(from_system(tol.GetMinValue()) - lower) < 1e-6
        if fine and kind == "fit":
            tol.SetFitValues(hole_fit or "", shaft_fit or "")
            fine = (tol.GetHoleFitValue(), tol.GetShaftFitValue()) == (hole_fit or "", shaft_fit or "")
        if not fine:
            tol.Type = old[0]
            if old[0] in (2, 3, 4):
                tol.SetValues(old[1], old[2])
            raise SolidWorksError(f"SolidWorks did not take the {kind} tolerance on '{dimension}'; it is as it was.")
        model.GraphicsRedraw2()
        result = {"ok": True, "dimension": dim.GetNameForSelection(), f"value_{unit}": round(from_system(dim.SystemValue), 4),
                  "tolerance": kind}
        if kind in ("bilateral", "limit", "symmetric"):
            result.update(plus=round(upper, 6), minus=round(lower, 6))
        if kind == "fit":
            result.update({k: v for k, v in (("hole_fit", hole_fit), ("shaft_fit", shaft_fit)) if v})
        return result

    # --- holes ------------------------------------------------------------------------------

    def add_hole_table(self, view: str, origin_mm: list | None = None, holes_mm: list | None = None,
                       x_mm: float | None = None, y_mm: float | None = None, style: str = "letters") -> dict:
        """A table with the place and size of every hole a view shows, tagged on the view."""
        if style not in HOLE_TABLES:
            raise SolidWorksError(f"style must be one of {', '.join(HOLE_TABLES)}.")
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        circles = self._circles(v)
        if holes_mm is None:
            holes = [c for c in circles if c["hole"]]
            # a counterbore or countersink shows several circles round one centre: SolidWorks wants one of them
            holes = [c for i, c in enumerate(holes) if all(math.dist(c["sheet"], o["sheet"]) > 0.01 for o in holes[:i])]
        else:
            holes = []
            for p in holes_mm:
                at = self._sheet_xy(view, _point(p, "holes_mm"))
                found = [c for c in circles if math.dist(c["sheet"], at) <= max(PICK_TOLERANCE_MM, c["radius"] *
                         self._view_scale(v) + PICK_TOLERANCE_MM)]
                if not found:
                    raise SolidWorksError(f"'{view}' shows no round hole at {p}.")
                holes.append(min(found, key=lambda c: c["radius"]))
        if not holes:
            raise SolidWorksError(f"'{view}' shows no round holes from the front; take the view that looks into them.")
        corners = [(self._sheet_xy(view, at), at, raw) for raw, at in self._shown_corners(v)]
        if origin_mm is not None:
            want = self._sheet_xy(view, _point(origin_mm, "origin_mm"))
            corners = [c for c in corners if math.dist(c[0], want) <= PICK_TOLERANCE_MM]
        if not corners:
            raise SolidWorksError("The table measures from a corner of the part: give origin_mm, a visible corner."
                                  if origin_mm is None else f"'{view}' shows no corner at {origin_mm}.")
        sheet_at, origin, corner = min(corners, key=lambda c: (round(c[0][0] + c[0][1], 3), c[0][0]))
        width, height = (m_to_mm(c) for c in self._sheet_size(dwg))
        x, y = 10.0 if x_mm is None else x_mm, height - 10.0 if y_mm is None else y_mm
        if not (0 <= x <= width and 0 <= y <= height):
            raise SolidWorksError(f"({x:g}, {y:g}) mm lies off the {width:g} x {height:g} mm sheet.")
        dwg.ActivateView(v.GetName2())
        model.ClearSelection2(True)
        self._select_shown(v, corner, False, 1)
        for h in holes:
            self._select_shown(v, h["entity"], True, 2)
        raw = v.InsertHoleTable2(False, mm_to_m(x), mm_to_m(y), 1, "1" if style == "numbers" else "A", self._table_template(HOLE_TABLES[style]))
        model.ClearSelection2(True)
        table = binding.wrap(raw, self._mod.ITableAnnotation) if raw is not None else None
        if table is None:
            raise SolidWorksError("SolidWorks could not make the hole table.")
        rows = [[str(table.Text(r, c)).replace("<MOD-DIAM>", "Ø").replace("<HOLE-DEPTH>", "↧") for c in range(table.ColumnCount)]
                for r in range(table.RowCount)]
        return {"ok": True, "holes": len(holes), "origin_mm": [round(c, 4) + 0.0 for c in origin], "rows": rows}

    def _table_template(self, file: str) -> str:
        path = os.path.join(PROGRAM, "lang", "english", file)
        if not os.path.isfile(path):
            raise SolidWorksError(f"The table template {path} is missing.")
        return path

    def _marks(self, view) -> list:
        """Sheet points (mm) of the center marks in a view."""
        out, name = [], view.GetName2()
        for raw in view.GetAnnotations() or ():
            ann = binding.wrap(raw, self._mod.IAnnotation)
            if int(ann.GetType()) != ANNOTATION_CENTER_MARK:
                continue
            for item in ann.GetAttachedEntities3() or ():
                edge = binding.wrap(item, self._mod.IEdge)
                curve = binding.wrap(edge.GetCurve(), self._mod.ICurve) if edge is not None else None
                if curve is not None and curve.IsCircle():
                    out.append(self._sheet_xy(name, [m_to_mm(c) for c in curve.CircleParams[:3]]))
        return out

    def add_center_marks(self, view: str | None = None, holes_mm: list | None = None) -> dict:
        """Center marks on the round holes and bosses of a view (all views without a name)."""
        model, dwg = self._drawing()
        if holes_mm is not None and view is None:
            raise SolidWorksError("Give view together with holes_mm.")
        made, had = {}, 0
        for v in [self._view(dwg, view)] if view else self._views(dwg):
            name = v.GetName2()
            circles = self._circles(v)
            if holes_mm is not None:
                wanted = [self._sheet_xy(name, _point(p, "holes_mm")) for p in holes_mm]
                for p, at in zip(holes_mm, wanted):
                    if not any(math.dist(c["sheet"], at) <= PICK_TOLERANCE_MM for c in circles):
                        raise SolidWorksError(f"'{name}' shows no circle with its centre at {p}.")
                circles = [c for c in circles if any(math.dist(c["sheet"], at) <= PICK_TOLERANCE_MM for at in wanted)]
            marked = self._marks(v)
            dwg.ActivateView(name)
            for c in sorted(circles, key=lambda c: -c["radius"]):  # round concentric circles: one mark, on the largest
                if any(math.dist(c["sheet"], m) <= PICK_TOLERANCE_MM for m in marked):
                    had += 1
                    continue
                model.ClearSelection2(True)
                self._select_shown(v, c["entity"], False)
                if dwg.InsertCenterMark3(CENTER_MARK_SINGLE, False, False) is None:
                    raise SolidWorksError(f"SolidWorks made no center mark at {[round(x, 3) for x in c['centre']]}.")
                marked.append(c["sheet"])
                made[name] = made.get(name, 0) + 1
        model.ClearSelection2(True)
        if not made and not had:
            raise SolidWorksError("No view shows a circle from the front." if view is None else f"'{view}' shows no circle from the front.")
        return {"ok": True, "added": sum(made.values()), "views": made, "already_marked": had}

    # --- sheets ---------------------------------------------------------------------------------

    def add_sheet(self, name: str, views: list | None = None, model_path: str | None = None, sheet: str | None = None,
                  scale: list | None = None) -> dict:
        """Another sheet with views of a model; a name that exists just goes to that sheet."""
        from .session import PAPER
        model, dwg = self._drawing()
        have = list(dwg.GetSheetNames() or ())
        same = next((s for s in have if s.lower() == name.strip().lower()), None)
        if same:
            if views or model_path or sheet or scale:
                raise SolidWorksError(f"There is a sheet '{same}' already. Give only its name to go to it.")
            dwg.ActivateSheet(same)
            return {"ok": True, "created": False, **self.list_drawing_views()}
        if not name.strip():
            raise SolidWorksError("Give the sheet a name.")
        if sheet is not None and sheet.upper() not in PAPER:
            raise SolidWorksError(f"sheet must be one of {', '.join(PAPER)}.")
        wanted = ["iso"] if views is None else list(views)
        bad = [w for w in wanted if str(w).lower() not in SHEET_VIEWS]
        if bad:
            raise SolidWorksError(f"No view {', '.join(map(str, bad))}; use {', '.join(SHEET_VIEWS)}.")
        if scale is not None and (len(scale) != 2 or min(scale) <= 0):
            raise SolidWorksError("scale is [1, 2] for 1:2.")
        if model_path is None and wanted:
            shown = [v.GetReferencedModelName() for v in self._views(dwg)]
            model_path = next((m for m in shown if m), None)
            if model_path is None:
                raise SolidWorksError("This sheet shows no model: give model_path.")
        if model_path and not os.path.isfile(model_path):
            raise SolidWorksError(f"No file {model_path}.")
        start = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet)
        back, props = start.GetName(), start.GetProperties2()
        size = int(props[0]) if sheet is None else PAPER[sheet.upper()]
        num, den = scale or (props[2], props[3])
        made = dwg.NewSheet4(name.strip(), size, int(props[1]) if sheet is None else 13, float(num), float(den), bool(props[4]),
                             start.GetTemplateName() if sheet is None else "", float(props[5]), float(props[6]), "",
                             0, 0, 0, 0, 0, 0)
        if not made or name.strip() not in (dwg.GetSheetNames() or ()):
            raise SolidWorksError(f"SolidWorks could not add the sheet '{name}'.")
        dwg.ActivateSheet(name.strip())
        try:
            if model_path:
                self._load_model(model_path)
            width, height = self._sheet_size(dwg)
            fitted = []
            for which, (x, y) in zip(wanted, _grid(len(wanted), width, height) if wanted else ()):
                placed = binding.wrap(dwg.CreateDrawViewFromModelView3(model_path, SHEET_VIEWS[str(which).lower()], x, y, 0.0), self._mod.IView)
                if placed is None:
                    raise SolidWorksError(f"SolidWorks could not place the {which} view of {model_path}.")
                fitted.append(placed)
            if fitted:
                self._scale_sheet(dwg, fitted, scale)
        except Exception:
            dwg.ActivateSheet(back)
            model.ClearSelection2(True)
            if self._ext().SelectByID2(name.strip(), "SHEET", 0, 0, 0, False, 0, None, 0):
                model.EditDelete()
            raise
        model.ForceRebuild3(False)
        return {"ok": True, "created": True, **self.list_drawing_views()}

    def _scale_sheet(self, dwg, views: list, scale: list | None) -> None:
        """Give the sheet and its views one scale: the one asked for, or the largest usual one that fits. SolidWorks
        sizes the first view on an empty sheet as it likes, whatever scale the sheet was made with."""
        now = min(self._view_scale(v) for v in views)
        width, height = self._sheet_size(dwg)
        columns = math.ceil(math.sqrt(len(views)))
        cell = (width / columns, height / math.ceil(len(views) / columns))
        if scale is None:
            room = [min(cell[i] * 0.85 / (box[2 + i] - box[i]) for i in (0, 1)) * self._view_scale(v)
                    for v in views for box in (v.GetOutline(),)]
            scale = next(((n, d) for n, d in SCALES if n / d <= min(room)), SCALES[-1])
        sheet = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet)
        sheet.SetScale(float(scale[0]), float(scale[1]), False, False)
        for v in views:
            v.UseSheetScale = True
        got = {round(self._view_scale(v), 6) for v in views}
        if got != {round(scale[0] / scale[1], 6)}:
            raise SolidWorksError(f"The views stand at scale {got} (they were at {now:g}), not at {scale[0]:g}:{scale[1]:g}.")

    def _load_model(self, path: str) -> None:
        """Open a model silently when it is not open: a view needs it loaded."""
        sw = self._ensure()
        if sw.GetOpenDocumentByName(os.path.abspath(path)) is None:
            res = sw.OpenDoc6(os.path.abspath(path), 2 if path.lower().endswith(".sldasm") else 1, 1, "", 0, 0)
            if (res[0] if isinstance(res, tuple) else res) is None:
                raise SolidWorksError(f"SolidWorks could not open {path}.")
