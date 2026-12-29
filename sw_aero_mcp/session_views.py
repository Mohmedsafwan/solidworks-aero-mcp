"""Batch 7c: drawing views (more of them, moved, aligned, cut open), dimensions already on the sheet, and
notes, symbols, tables, clouds and layers.

Mixin for AeroSession. Edges of a view are picked by a point in part mm, as in session_sheets.
"""

import math
import os

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_inspect import _new_name
from .session_sheets import SHEET_VIEWS

STYLES = {"wireframe": 0, "hidden_gray": 1, "hidden_removed": 2, "shaded": 3, "shaded_edges": 3}  # swDisplayMode_e
TANGENT_EDGES = {"hidden": 0, "phantom": 1, "visible": 2}  # swDisplayTangentEdges_e
SIDES = {"right": (1, 0), "left": (-1, 0), "above": (0, 1), "below": (0, -1)}
ALIGN = {"horizontal": 2, "vertical": 3}  # swAlignViewTypes_e, by the views' centres
TEXT_PARTS = {"prefix": 1, "suffix": 2, "above": 3, "below": 4}  # swDimensionTextParts_e
# Names in gtol.sym, set as <WELD-name>: SolidWorks also takes the bare name but then draws no symbol.
WELDS = {"fillet": "FILL", "square": "BUSQ", "v": "BUSV", "bevel": "BUSB", "u": "BUSU", "j": "BUSJ", "backing": "BACK",
         "plug": "PLUG", "spot": "SPOT", "seam": "SEAM"}
CLOUDS = {"ellipse": 1, "rectangle": 2}  # swRevisionCloudShape_e
LINES = {"continuous": 0, "hidden": 1, "phantom": 2, "chain": 3, "center": 4}  # swLineStyles_e
TOLERANCE_NAMES = {1: "basic", 2: "bilateral", 3: "limit", 4: "symmetric", 5: "min", 6: "max", 7: "fit"}
PROJECTED_VIEW = 4  # swDrawingViewTypes_e
AUTO_ARRANGE = 0
DIMENSION_GAP, FOR_DIMENSIONS, FOR_LINEAR = 16, 200, 206  # swDetailingDimToDimOffset, swUserPreferenceOption_e


def _doubles(values):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(v) for v in values])


def _table_rows(rows) -> list:
    """Rows of text of equal length; pure, unit-tested."""
    out = [["" if c is None else str(c) for c in row] for row in rows or () if isinstance(row, (list, tuple))]
    if not out or len(out) != len(rows) or not max(map(len, out)):
        raise SolidWorksError("rows is a list of rows, each a list of texts.")
    width = max(map(len, out))
    if len(out) > 200 or width > 30:
        raise SolidWorksError(f"A table takes up to 200 rows and 30 columns (got {len(out)} x {width}).")
    return [row + [""] * (width - len(row)) for row in out]


class ViewTools:
    # --- views ----------------------------------------------------------------------

    def _on_paper(self, dwg, x_mm: float, y_mm: float) -> tuple:
        width, height = (m_to_mm(c) for c in self._sheet_size(dwg))
        if not (0 <= x_mm <= width and 0 <= y_mm <= height):
            raise SolidWorksError(f"({x_mm:g}, {y_mm:g}) mm lies off the {width:g} x {height:g} mm sheet.")
        return mm_to_m(x_mm), mm_to_m(y_mm)

    def _warn_off_sheet(self, dwg, view) -> dict:
        """A note when a view reaches over the edge of the sheet."""
        width, height = self._sheet_size(dwg)
        box = view.GetOutline()
        off = box[0] < -1e-6 or box[1] < -1e-6 or box[2] > width + 1e-6 or box[3] > height + 1e-6
        return {"warning": "The view reaches over the edge of the sheet: a smaller scale or another place."} if off else {}

    def add_model_view(self, view: str = "iso", x_mm: float | None = None, y_mm: float | None = None, scale: list | None = None,
                       model_path: str | None = None, configuration: str | None = None) -> dict:
        """One more view of a model on the current sheet, also of another part or configuration."""
        model, dwg = self._drawing()
        if view.lower() not in SHEET_VIEWS:
            raise SolidWorksError(f"No view '{view}'; use {', '.join(SHEET_VIEWS)}.")
        path = os.path.abspath(model_path) if model_path else next(
            (n for n in (v.GetReferencedModelName() for v in self._views(dwg)) if n), None)
        if path is None or not os.path.isfile(path):
            raise SolidWorksError(f"No file {path}." if path else "This sheet shows no model: give model_path.")
        width, height = (m_to_mm(c) for c in self._sheet_size(dwg))
        x, y = self._on_paper(dwg, width * 0.75 if x_mm is None else x_mm, height * 0.3 if y_mm is None else y_mm)
        self._load_model(path)
        placed = binding.wrap(dwg.CreateDrawViewFromModelView3(path, SHEET_VIEWS[view.lower()], x, y, 0.0), self._mod.IView)
        if placed is None:
            raise SolidWorksError(f"SolidWorks could not place the {view} view of {path}.")
        name = placed.GetName2()
        if configuration or scale:
            try:
                return {**self.adjust_view(name, scale=scale, configuration=configuration), "at_mm": [round(m_to_mm(c), 2) for c in placed.Position[:2]]}
            except SolidWorksError:
                self.delete_view(name)
                raise
        model.ClearSelection2(True)
        return {"ok": True, "view": self._view_entry(placed), **self._warn_off_sheet(dwg, placed)}

    def add_projected_view(self, view: str, side: str = "right", gap_mm: float = 15.0) -> dict:
        """The view next to another as seen from that side, kept in line with it."""
        if side not in SIDES:
            raise SolidWorksError(f"side must be one of {', '.join(SIDES)}.")
        model, dwg = self._drawing()
        parent = self._view(dwg, view)
        box = [m_to_mm(c) for c in parent.GetOutline()]
        dx, dy = SIDES[side]
        size = (box[2] - box[0], box[3] - box[1])
        centre = [m_to_mm(c) for c in parent.Position[:2]]
        x, y = centre[0] + dx * (size[0] + gap_mm), centre[1] + dy * (size[1] + gap_mm)
        dwg.ActivateView(parent.GetName2())
        self._pick_view(parent)
        made = binding.wrap(dwg.CreateUnfoldedViewAt3(mm_to_m(x), mm_to_m(y), 0.0, False), self._mod.IView)
        model.ClearSelection2(True)
        if made is None or int(made.Type) != PROJECTED_VIEW:
            raise SolidWorksError(f"SolidWorks could not project '{view}' to the {side}.")
        # place it by its own size: gap_mm between the two outlines
        new = [m_to_mm(c) for c in made.GetOutline()]
        at = [m_to_mm(c) for c in made.Position[:2]]
        if dx:
            at[0] += (box[2] + gap_mm - new[0]) if dx > 0 else (box[0] - gap_mm - new[2])
        else:
            at[1] += (box[3] + gap_mm - new[1]) if dy > 0 else (box[1] - gap_mm - new[3])
        made.Position = _doubles(mm_to_m(c) for c in at)
        return {"ok": True, "view": self._view_entry(made), "of": parent.GetName2(), **self._warn_off_sheet(dwg, made)}

    def _pick_view(self, view, append: bool = False) -> None:
        if not append:
            self._model.ClearSelection2(True)
        if not self._ext().SelectByID2(view.GetName2(), "DRAWINGVIEW", 0, 0, 0, append, 0, None, 0):
            raise SolidWorksError(f"Could not select the view '{view.GetName2()}'.")

    def adjust_view(self, view: str, x_mm: float | None = None, y_mm: float | None = None, scale: list | None = None,
                    angle_deg: float | None = None, style: str | None = None, tangent_edges: str | None = None,
                    configuration: str | None = None) -> dict:
        """Move, scale or turn a view, or change how it is drawn and which configuration it shows."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        if style is not None and style not in STYLES:
            raise SolidWorksError(f"style must be one of {', '.join(STYLES)}.")
        if tangent_edges is not None and tangent_edges not in TANGENT_EDGES:
            raise SolidWorksError(f"tangent_edges must be one of {', '.join(TANGENT_EDGES)}.")
        if scale is not None and (len(scale) != 2 or min(scale) <= 0):
            raise SolidWorksError("scale is [1, 2] for 1:2.")
        if all(a is None for a in (x_mm, y_mm, scale, angle_deg, style, tangent_edges, configuration)):
            raise SolidWorksError("Say what to change.")
        if configuration is not None:
            doc = binding.wrap(v.ReferencedDocument, self._mod.IModelDoc2)
            have = list(doc.GetConfigurationNames() or ()) if doc is not None else []
            if configuration not in have:
                raise SolidWorksError(f"No configuration '{configuration}' (there are: {', '.join(have)}).")
            v.ReferencedConfiguration = configuration
            model.ForceRebuild3(False)
            if v.ReferencedConfiguration != configuration:
                raise SolidWorksError(f"The view keeps '{v.ReferencedConfiguration}'.")
        if scale is not None:
            v.ScaleRatio = _doubles(scale)
            if abs(self._view_scale(v) - scale[0] / scale[1]) > 1e-6:
                raise SolidWorksError(f"The view stays at {v.ScaleRatio}.")
        if angle_deg is not None:
            v.Angle = math.radians(angle_deg)
            if abs(math.remainder(math.degrees(v.Angle) - angle_deg, 360)) > 1e-4:
                raise SolidWorksError(f"The view stays at {math.degrees(v.Angle):.3f} degrees.")
        if style is not None:
            v.SetDisplayMode4(False, STYLES[style], False, style == "shaded_edges", True)
            if int(v.GetDisplayMode2()) != STYLES[style]:
                raise SolidWorksError(f"The view did not take the style {style}.")
        if tangent_edges is not None:
            v.SetDisplayTangentEdges2(TANGENT_EDGES[tangent_edges])
            if int(v.GetDisplayTangentEdges2()) != TANGENT_EDGES[tangent_edges]:
                raise SolidWorksError(f"The view did not take tangent edges {tangent_edges}.")
        if x_mm is not None or y_mm is not None:
            old = [m_to_mm(c) for c in v.Position[:2]]
            want = [old[0] if x_mm is None else x_mm, old[1] if y_mm is None else y_mm]
            v.Position = _doubles(self._on_paper(dwg, *want))
            got = [m_to_mm(c) for c in v.Position[:2]]
            if math.dist(got, want) > 0.01:
                raise SolidWorksError(f"The view went to {[round(c, 2) for c in got]}, not {want}: a projected view only slides "
                                      "along its line; move the view it came from, or align_view(how='none') first.")
        model.GraphicsRedraw2()
        return {"ok": True, "view": self._view_entry(v), "center_mm": [round(m_to_mm(c), 2) for c in v.Position[:2]],
                "angle_deg": round(math.degrees(v.Angle), 4) + 0.0, "configuration": v.ReferencedConfiguration,
                **self._warn_off_sheet(dwg, v)}

    def align_view(self, view: str, to_view: str | None = None, how: str = "horizontal") -> dict:
        """Bring a view in line with another and keep it there, or let it go free."""
        if how not in (*ALIGN, "none"):
            raise SolidWorksError(f"how must be one of {', '.join([*ALIGN, 'none'])}.")
        if (to_view is None) != (how == "none"):
            raise SolidWorksError("Give to_view for horizontal and vertical, and none with how='none'.")
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        base = self._view(dwg, to_view) if to_view else None
        if base is not None and base.GetName2() == v.GetName2():
            raise SolidWorksError("A view cannot be aligned with itself.")
        done = v.AlignWithView(ALIGN.get(how, 0), base)
        model.GraphicsRedraw2()
        if not done:
            raise SolidWorksError(f"SolidWorks could not align '{view}'" + (f" with '{to_view}'." if to_view else "."))
        return {"ok": True, "view": self._view_entry(v), "center_mm": [round(m_to_mm(c), 2) for c in v.Position[:2]],
                "aligned": how if base is not None else "free"}

    def delete_view(self, view: str) -> dict:
        """Take a view off the sheet, with what was drawn on it."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        name = v.GetName2()
        self._pick_view(v)
        self._ext().DeleteSelection2(0)
        model.ClearSelection2(True)
        left = [o.GetName2() for o in self._views(dwg)]
        if name in left:
            raise SolidWorksError(f"SolidWorks did not delete '{name}': a view that others come from needs those gone first.")
        return {"ok": True, "deleted": name, "views": left}

    def add_broken_out_section(self, view: str, center_mm: list, radius_mm: float, depth_mm: float) -> dict:
        """Cut a round window into a view, to a depth, so that what lies inside shows."""
        if radius_mm <= 0 or depth_mm <= 0:
            raise SolidWorksError("radius_mm and depth_mm must be above 0.")
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        had = v.GetBreakOutSectionCount()
        x, y = self._sheet_xy(view, [float(c) for c in center_mm])
        dwg.ActivateView(v.GetName2())
        flat = binding.wrap(binding.wrap(v.GetSketch(), self._mod.ISketch).ModelToSketchTransform, self._mod.IMathTransform)
        local = self._to_model_mm(flat, mm_to_m(x), mm_to_m(y), 0.0)
        model.ClearSelection2(True)
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sk.AddToDB = True  # no snapping: near a hole or corner the circle fails or gets another size
        try:
            circle = binding.wrap(sk.CreateCircleByRadius(mm_to_m(local[0]), mm_to_m(local[1]), 0.0, mm_to_m(radius_mm)),
                                  self._mod.ISketchSegment)
        finally:
            sk.AddToDB = False
        model.ClearSelection2(True)
        if circle is None or not circle.Select4(False, None):
            raise SolidWorksError("SolidWorks could not draw the outline of the window.")
        done = dwg.CreateBreakOutSection(mm_to_m(depth_mm))
        model.ClearSelection2(True)
        if not done or v.GetBreakOutSectionCount() != had + 1:
            raise SolidWorksError("SolidWorks could not cut the view open: depth_mm counts from the front of the part and must "
                                  "reach into it.")
        return {"ok": True, "view": self._view_entry(v), "window_at_mm": [round(x, 2), round(y, 2)], "depth_mm": depth_mm}

    def _line_direction(self, raw):
        """The unit direction of a straight edge, None for a curved one."""
        curve = binding.wrap(binding.wrap(raw, self._mod.IEdge).GetCurve(), self._mod.ICurve)
        return tuple(curve.LineParams[3:6]) if curve.IsLine() else None

    def add_centerline(self, view: str, edge_a_mm: list, edge_b_mm: list | None = None) -> dict:
        """The axis of a round face the view shows from the side, or the line halfway between two straight edges."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        if edge_b_mm is None:
            hint = "Give one point on a round face seen from the side, or a point on each of two edges."
            x, y = self._sheet_xy(v.GetName2(), edge_a_mm)
        else:
            hint = "Pick two straight edges that run the same way."
            picks = [self._pick_shown(v, p, [], "An edge") for p in (edge_a_mm, edge_b_mm)]
            if any(k == "corner" for k, _ in picks):
                raise SolidWorksError("Pick points in the middle of the edges, not on a corner.")
            a, b = (self._line_direction(raw) for _, raw in picks)
            if a is None or b is None or math.hypot(*(a[i - 2] * b[i - 1] - a[i - 1] * b[i - 2] for i in range(3))) > 1e-6:
                raise SolidWorksError(hint)
        had = v.GetCenterLineCount()
        dwg.ActivateView(v.GetName2())
        model.ClearSelection2(True)
        if edge_b_mm is None:
            if not self._ext().SelectByID2("", "FACE", mm_to_m(x), mm_to_m(y), 0.0, False, 0, None, 0):
                raise SolidWorksError(f"'{view}' shows no face at {list(edge_a_mm)}. {hint}")
        else:
            for i, (_, raw) in enumerate(picks):
                self._select_shown(v, raw, i > 0)
        made = dwg.InsertCenterLine2()
        model.ClearSelection2(True)
        if made is None or v.GetCenterLineCount() <= had:
            raise SolidWorksError(f"SolidWorks drew no center line. {hint}")
        return {"ok": True, "view": v.GetName2(), "center_lines": v.GetCenterLineCount()}

    # --- dimensions on the sheet ---------------------------------------------------------

    def _shown_dimensions(self, dwg, view: str | None = None) -> list:
        """(view name, display dimension, dimension) of the current sheet."""
        out = []
        for v in [self._view(dwg, view)] if view else self._views(dwg):
            for raw in v.GetDisplayDimensions() or ():
                shown = binding.wrap(raw, self._mod.IDisplayDimension)
                out.append((v.GetName2(), shown, binding.wrap(shown.GetDimension2(0), self._mod.IDimension)))
        return out

    def _shown_dimension(self, dwg, name: str) -> tuple:
        have = self._shown_dimensions(dwg)
        found = [e for e in have if e[2].GetNameForSelection().lower() == name.strip().lower()]
        if not found:
            listed = ", ".join(e[2].GetNameForSelection() for e in have[:30]) or "none"
            raise SolidWorksError(f"No dimension '{name}' on this sheet (there are: {listed}).")
        return found[0]

    def _dimension_line(self, entry) -> dict:
        view, shown, dim = entry
        unit, _, from_system = self._dimension_unit(dim)
        at = binding.wrap(shown.GetAnnotation(), self._mod.IAnnotation).GetPosition()
        texts = {k: shown.GetText(i) for k, i in TEXT_PARTS.items()}
        kind = TOLERANCE_NAMES.get(int(binding.wrap(dim.Tolerance, self._mod.IDimensionTolerance).Type))
        return {"dimension": dim.GetNameForSelection(), "view": view, f"value_{unit}": round(from_system(dim.SystemValue), 4),
                "at_mm": [round(m_to_mm(c), 2) for c in at[:2]], **{k: t for k, t in texts.items() if t},
                **({"tolerance": kind} if kind else {})}

    def list_drawing_dimensions(self, view: str | None = None) -> dict:
        """The dimensions on the current sheet: name, value, place, extra text, tolerance."""
        _, dwg = self._drawing()
        out = [self._dimension_line(e) for e in self._shown_dimensions(dwg, view)]
        return {"ok": True, "count": len(out), "dimensions": out}

    def set_dimension_text(self, dimension: str, prefix: str | None = None, suffix: str | None = None, above: str | None = None,
                           below: str | None = None) -> dict:
        """Text round a dimension's value, such as '4x ' before it or ' TYP' after it; '' takes it off."""
        texts = {k: t for k, t in (("prefix", prefix), ("suffix", suffix), ("above", above), ("below", below)) if t is not None}
        if not texts:
            raise SolidWorksError("Give prefix, suffix, above or below.")
        model, dwg = self._drawing()
        entry = self._shown_dimension(dwg, dimension)
        for part, text in texts.items():
            entry[1].SetText(TEXT_PARTS[part], text)
            if entry[1].GetText(TEXT_PARTS[part]) != text:
                raise SolidWorksError(f"SolidWorks did not take the {part} {text!r}; a hole callout keeps its own text.")
        model.GraphicsRedraw2()
        return {"ok": True, **self._dimension_line(entry)}

    def move_dimension(self, dimension: str, x_mm: float, y_mm: float) -> dict:
        """Put a dimension's text somewhere else on the sheet."""
        model, dwg = self._drawing()
        entry = self._shown_dimension(dwg, dimension)
        x, y = self._on_paper(dwg, x_mm, y_mm)
        note = binding.wrap(entry[1].GetAnnotation(), self._mod.IAnnotation)
        note.SetPosition2(x, y, 0.0)
        model.GraphicsRedraw2()
        if math.dist([m_to_mm(c) for c in note.GetPosition()[:2]], [x_mm, y_mm]) > 0.5:
            raise SolidWorksError(f"The dimension went to {[round(m_to_mm(c), 2) for c in note.GetPosition()[:2]]}.")
        return {"ok": True, **self._dimension_line(entry)}

    def delete_drawing_dimension(self, dimension: str) -> dict:
        """Take a dimension off the sheet; the model keeps its own."""
        model, dwg = self._drawing()
        _, shown, dim = self._shown_dimension(dwg, dimension)
        name, had = dim.GetNameForSelection(), len(self._shown_dimensions(dwg))
        model.ClearSelection2(True)
        if not binding.wrap(shown.GetAnnotation(), self._mod.IAnnotation).Select3(False, self._mark(0)):
            raise SolidWorksError(f"Could not select '{name}'.")
        self._ext().DeleteSelection2(0)
        model.ClearSelection2(True)
        left = self._shown_dimensions(dwg)
        if len(left) != had - 1:
            raise SolidWorksError(f"SolidWorks did not delete '{name}'.")
        return {"ok": True, "deleted": name, "left": len(left)}

    def arrange_dimensions(self, view: str | None = None, spacing_mm: float = 8.0) -> dict:
        """Spread the dimensions of a view, or of the sheet, so that they do not lie on each other."""
        if not 1 <= spacing_mm <= 100:
            raise SolidWorksError("spacing_mm must lie between 1 and 100.")
        model, dwg = self._drawing()
        entries = self._shown_dimensions(dwg, view)
        if len(entries) < 2:
            raise SolidWorksError("There are not two dimensions to arrange.")
        before = [self._dimension_line(e)["at_mm"] for e in entries]
        for kind in (FOR_DIMENSIONS, FOR_LINEAR):  # AlignDimensions goes by this setting, not by its own distance
            self._ext().SetUserPreferenceDouble(DIMENSION_GAP, kind, mm_to_m(spacing_mm))
        for name in dict.fromkeys(e[0] for e in entries):  # view by view: one selection over views is not arranged
            model.ClearSelection2(True)
            for e in entries:
                if e[0] == name:
                    binding.wrap(e[1].GetAnnotation(), self._mod.IAnnotation).Select3(True, self._mark(0))
            if sum(e[0] == name for e in entries) > 1 and not self._ext().AlignDimensions(AUTO_ARRANGE, mm_to_m(spacing_mm)):
                raise SolidWorksError(f"SolidWorks could not arrange the dimensions of '{name}'.")
        model.ClearSelection2(True)
        model.GraphicsRedraw2()
        after = [self._dimension_line(e) for e in entries]
        return {"ok": True, "moved": sum(math.dist(a["at_mm"], b) > 0.01 for a, b in zip(after, before)), "dimensions": after}

    def add_chamfer_dimension(self, view: str, chamfer_mm: list, edge_mm: list, x_mm: float | None = None,
                              y_mm: float | None = None) -> dict:
        """The size of a chamfer, such as 5 x 45 degrees, from its slanted edge and an edge next to it."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        picks = [self._pick_shown(v, p, [], "An edge") for p in (chamfer_mm, edge_mm)]
        if any(k != "edge" for k, _ in picks):
            raise SolidWorksError("Pick points in the middle of the two edges.")
        x, y = self._sheet_xy(view, chamfer_mm)
        place = self._on_paper(dwg, x + 15 if x_mm is None else x_mm, y + 10 if y_mm is None else y_mm)
        had = len(self._shown_dimensions(dwg, view))
        dwg.ActivateView(v.GetName2())
        model.ClearSelection2(True)
        for i, (_, raw) in enumerate(picks):
            self._select_shown(v, raw, i > 0)
        made = binding.wrap(dwg.AddChamferDim(*place, 0.0), self._mod.IDisplayDimension)
        model.ClearSelection2(True)
        if made is None or len(self._shown_dimensions(dwg, view)) <= had:
            raise SolidWorksError("SolidWorks made no chamfer dimension: the two edges must share a corner at a slant.")
        binding.wrap(made.GetAnnotation(), self._mod.IAnnotation).SetPosition2(*place, 0.0)  # it lands by the edge
        angle, slant = (binding.wrap(made.GetDimension2(i), self._mod.IDimension) for i in (0, 1))
        turn = angle.SystemValue  # between the edges; the sheet shows the leg along the second edge x the acute angle
        return {"ok": True, "view": v.GetName2(), "dimension": angle.GetNameForSelection(),
                "leg_mm": round(m_to_mm(slant.SystemValue) * abs(math.cos(turn)), 4),
                "angle_deg": round(math.degrees(min(turn, math.pi - turn)), 4)}

    # --- notes, symbols, tables ---------------------------------------------------------------

    def _pick_edge_in_view(self, view: str, point_mm: list, dwg) -> tuple:
        """Select an edge of a view for something to point at; gives the view."""
        v = self._view(dwg, view)
        kind, raw = self._pick_shown(v, point_mm, [], "point_mm")
        dwg.ActivateView(v.GetName2())
        self._model.ClearSelection2(True)
        self._select_shown(v, raw, False)
        return v, kind

    def add_leader_note(self, text: str, view: str, point_mm: list, x_mm: float, y_mm: float) -> dict:
        """A note with an arrow to an edge or corner of a view."""
        if not str(text).strip():
            raise SolidWorksError("The note is empty.")
        model, dwg = self._drawing()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        self._pick_edge_in_view(view, point_mm, dwg)
        note = binding.wrap(model.InsertNote(str(text)), self._mod.INote)
        model.ClearSelection2(True)
        if note is None:
            raise SolidWorksError("SolidWorks could not insert the note.")
        ann = binding.wrap(note.GetAnnotation(), self._mod.IAnnotation)
        ann.SetLeader3(1, 0, True, False, False, False)
        ann.SetPosition2(x, y, 0.0)
        model.GraphicsRedraw2()
        if not ann.GetLeaderCount() or not ann.GetAttachedEntities3():
            raise SolidWorksError("The note holds on to nothing: pick a point on a visible edge.")
        return {"ok": True, "note": note.GetName(), "text": note.GetText(), "at_mm": [x_mm, y_mm]}

    def add_weld_symbol(self, view: str, point_mm: list, x_mm: float, y_mm: float, kind: str = "fillet", size: str = "",
                        length: str = "", both_sides: bool = False, all_around: bool = False, field: bool = False,
                        note: str = "") -> dict:
        """A weld symbol with an arrow to an edge."""
        if kind not in WELDS:
            raise SolidWorksError(f"kind must be one of {', '.join(WELDS)}.")
        model, dwg = self._drawing()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        self._pick_edge_in_view(view, point_mm, dwg)
        weld = binding.wrap(model.InsertWeldSymbol3(), self._mod.IWeldSymbol)
        model.ClearSelection2(True)
        if weld is None:
            raise SolidWorksError("SolidWorks could not insert the weld symbol.")
        for top in (True, False) if both_sides else (True,):
            if not weld.SetText(top, str(size), f"<WELD-{WELDS[kind]}>", str(length), "", 0):
                raise SolidWorksError("SolidWorks did not take the weld's text.")
        weld.SetPeripheral(bool(all_around))
        weld.SetFieldWeld(bool(field))
        if note:
            weld.SetProcess(True, str(note), False)
        binding.wrap(weld.GetAnnotation(), self._mod.IAnnotation).SetPosition2(x, y, 0.0)
        model.GraphicsRedraw2()
        return {"ok": True, "weld": kind, "texts": [t for t in map(weld.GetText, range(1, 10)) if t],
                "all_around": bool(weld.GetPeripheral()), "at_mm": [x_mm, y_mm]}

    def add_text_table(self, rows: list, x_mm: float, y_mm: float, column_widths_mm: list | None = None) -> dict:
        """A table with your own text, its upper left corner at (x, y)."""
        texts = _table_rows(rows)
        if column_widths_mm is not None and (len(column_widths_mm) != len(texts[0]) or min(column_widths_mm) <= 0):
            raise SolidWorksError(f"column_widths_mm needs {len(texts[0])} widths above 0.")
        model, dwg = self._drawing()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        table = binding.wrap(self._ext().InsertGeneralTableAnnotation(False, x, y, 1, "", len(texts), len(texts[0])),
                             self._mod.ITableAnnotation)
        if table is None:
            raise SolidWorksError("SolidWorks could not insert the table.")
        for r, row in enumerate(texts):
            for c, text in enumerate(row):
                table.SetText2(r, c, True, text)
        for c, width in enumerate(column_widths_mm or ()):
            table.SetColumnWidth(c, mm_to_m(width), 0)
        read = [[str(table.Text2(r, c, True)) for c in range(table.ColumnCount)] for r in range(table.RowCount)]
        model.GraphicsRedraw2()
        if read != texts:
            raise SolidWorksError(f"The table reads {read}.")
        return {"ok": True, "rows": len(texts), "columns": len(texts[0]),
                "width_mm": round(sum(m_to_mm(table.GetColumnWidth(c)) for c in range(table.ColumnCount)), 2)}

    def add_revision_cloud(self, corner1_mm: list, corner2_mm: list, shape: str = "rectangle", arc_mm: float = 4.0) -> dict:
        """A cloud round a region of the sheet, to show what changed."""
        if shape not in CLOUDS:
            raise SolidWorksError(f"shape must be one of {', '.join(CLOUDS)}.")
        model, dwg = self._drawing()
        a, b = (self._on_paper(dwg, float(c[0]), float(c[1])) for c in (corner1_mm, corner2_mm))
        if min(abs(a[0] - b[0]), abs(a[1] - b[1])) < 1e-3 or arc_mm <= 0:
            raise SolidWorksError("The corners must lie apart in both directions, and arc_mm be above 0.")
        model.ClearSelection2(True)
        cloud = binding.wrap(dwg.InsertRevisionCloud(CLOUDS[shape]), self._mod.IRevisionCloud)
        if cloud is None:
            raise SolidWorksError("SolidWorks could not start the cloud.")
        ann = binding.wrap(cloud.GetAnnotation(), self._mod.IAnnotation)
        start, end = a, b
        if shape == "ellipse":  # from its centre to a corner of the rectangle inside it
            start = [(p + q) / 2 for p, q in zip(a, b)]
            end = [c + abs(p - q) / 2 / math.sqrt(2) for c, p, q in zip(start, a, b)]
        ann.SetPosition(start[0], start[1], 0.0)
        cloud.ArcRadius = mm_to_m(arc_mm)
        if not cloud.SetPathPointAtIndex(-1, end[0], end[1], 0.0) or not cloud.Finalize():
            raise SolidWorksError("SolidWorks could not close the cloud.")
        model.GraphicsRedraw2()
        return {"ok": True, "cloud": ann.GetName(), "shape": shape}

    def set_layer(self, name: str, rgb: list | None = None, line: str = "continuous", description: str = "") -> dict:
        """Go to a layer, made when there is none of that name: what is added next lands on it."""
        model, dwg = self._drawing()
        manager = binding.wrap(model.GetLayerManager(), self._mod.ILayerMgr)
        have = list(manager.GetLayerList() or ())
        if line not in LINES:
            raise SolidWorksError(f"line must be one of {', '.join(LINES)}.")
        made = False
        if name.strip().lower() in ("", "none"):
            target = "-None-"
        else:
            target = next((n for n in have if n.lower() == name.strip().lower()), None)
            if target is None:
                target = _new_name(name, "A layer's name")
                colour = [int(c) for c in rgb or (0, 0, 0)]
                if len(colour) != 3 or not all(0 <= c <= 255 for c in colour):
                    raise SolidWorksError("rgb is three numbers from 0 to 255.")
                made = bool(dwg.CreateLayer2(target, description, colour[0] | colour[1] << 8 | colour[2] << 16, LINES[line], 1, True, True))
                if not made:
                    raise SolidWorksError(f"SolidWorks could not make the layer '{target}'.")
            elif rgb is not None:
                raise SolidWorksError(f"The layer '{target}' exists already; its colour is changed in SolidWorks.")
        manager.SetCurrentLayer(target)
        now = manager.GetCurrentLayer()
        if (now or "-None-").lower() != target.lower():
            raise SolidWorksError(f"SolidWorks stays on the layer '{now}'.")
        return {"ok": True, "current": now or "none", "created": made, "layers": list(manager.GetLayerList() or ())}

    # --- sheets ----------------------------------------------------------------------------------

    def _sheet_named(self, dwg, name: str) -> str:
        have = list(dwg.GetSheetNames() or ())
        found = next((s for s in have if s.lower() == name.strip().lower()), None)
        if found is None:
            raise SolidWorksError(f"No sheet '{name}' (there are: {', '.join(have)}).")
        return found

    def rename_sheet(self, name: str, new_name: str) -> dict:
        _, dwg = self._drawing()
        old, new = self._sheet_named(dwg, name), _new_name(new_name, "A sheet's name")
        if any(s.lower() == new.lower() and s != old for s in dwg.GetSheetNames()):
            raise SolidWorksError(f"There is a sheet '{new}' already.")
        binding.wrap(dwg.Sheet(old), self._mod.ISheet).SetName(new)
        if new not in dwg.GetSheetNames():
            raise SolidWorksError(f"SolidWorks keeps the name '{old}'.")
        return {"ok": True, "sheet": new, "was": old, "sheets": list(dwg.GetSheetNames())}

    def delete_sheet(self, name: str) -> dict:
        """Delete a sheet with everything on it."""
        model, dwg = self._drawing()
        target = self._sheet_named(dwg, name)
        others = [s for s in dwg.GetSheetNames() if s != target]
        if not others:
            raise SolidWorksError("A drawing needs one sheet.")
        dwg.ActivateSheet(others[0])
        model.ClearSelection2(True)
        if not self._ext().SelectByID2(target, "SHEET", 0, 0, 0, False, 0, None, 0):
            raise SolidWorksError(f"Could not select the sheet '{target}'.")
        self._ext().DeleteSelection2(0)
        model.ClearSelection2(True)
        if target in dwg.GetSheetNames():
            raise SolidWorksError(f"SolidWorks did not delete '{target}'.")
        return {"ok": True, "deleted": target, "sheets": list(dwg.GetSheetNames()), "current": others[0]}
