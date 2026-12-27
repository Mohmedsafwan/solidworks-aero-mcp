"""Drawings: relative and alternate-position views, series of dimensions, symbols, cut-list and weld tables, hatches, blocks,
line formats, another model in the views, drafting standards, inspection sheets, comparing two drawings."""

import csv
import math
import os

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_batch3 import _dispatches
from .session_forms import _doubles
from .session_surfaces import _points

BALLOONS = {"none": 0, "circle": 1, "triangle": 2, "hexagon": 3, "square": 4, "diamond": 5, "split": 6, "pentagon": 7,
            "flag_pentagon": 8, "flag_triangle": 9, "underline": 10}  # swBalloonStyle_e
STANDARDS = {"ANSI": 1, "ISO": 2, "DIN": 3, "JIS": 4, "BS": 5, "GOST": 6, "GB": 7}  # swDetailingStandard_e
STANDARD_PREF = 13
LINE_STYLES = {"solid": "CONTINUOUS", "dashed": "HIDDEN", "phantom": "PHANTOM", "chain": "CHAIN", "center": "CENTER", "stitch": "STITCH",
               "thin_thick_chain": "CHAINTHICK"}
FAB_TABLES = {"cut_list": "cut list.sldwldtbt", "weld": "weldtable-standard.sldwldtbt"}
STACK = {"up": 1, "down": 2, "left": 3, "right": 4}  # swStackedBalloonDirection_e
ALTERNATE_VIEW = 10


def limits_of(nominal: float, both: float | None, plus: float | None, minus: float | None, general: float | None) -> tuple:
    """(lowest, highest) allowed value of a dimension; without a tolerance of its own the general one; pure, unit-tested."""
    if plus is None and minus is None:
        band = general if both is None else both
        return (None, None) if band is None else (nominal - band, nominal + band)
    return nominal + (minus or 0.0), nominal + (plus or 0.0)


class PaperTools:
    # --- views ----------------------------------------------------------------------

    def add_relative_view(self, front_face_mm: list, right_face_mm: list, x_mm: float, y_mm: float, model_path: str | None = None,
                          scale: list | None = None) -> dict:
        model, dwg = self._drawing()
        title = model.GetTitle()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        path = os.path.abspath(model_path) if model_path else next((n for n in (v.GetReferencedModelName() for v in self._views(dwg)) if n), None)
        if not path or not path.lower().endswith(".sldprt") or not os.path.isfile(path):
            raise SolidWorksError("Give model_path of a saved part.")
        known, drawing = {v.GetName2() for v in self._views(dwg)}, model
        self._sw.ActivateDoc3(path, False, 1, 0)
        part = binding.wrap(self._sw.ActiveDoc, self._mod.IModelDoc2)
        try:
            self._model = part
            front, right = (self._near("face", p, "solid") for p in (front_face_mm, right_face_mm))
            for f in (front, right):
                if not binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane():
                    raise SolidWorksError("Both faces must be flat.")
            if abs(sum(a * b for a, b in zip(front.Normal, right.Normal))) > 1e-6:
                raise SolidWorksError("The two faces must stand square to one another.")
            self._select(front, False, 1)
            self._select(right, True, 2)
            self._model = drawing
            self._sw.ActivateDoc3(title, False, 1, 0)
            view = dwg.CreateRelativeView(path, x, y, 0, 1)
        finally:
            self._model = drawing
            self._sw.ActivateDoc3(title, False, 1, 0)
            part.ClearSelection2(True)
        new = [v for v in self._views(dwg) if v.GetName2() not in known]
        if view is None or not new:
            raise SolidWorksError("SolidWorks could not make the relative view.")
        if scale:
            new[0].ScaleRatio = _doubles([float(scale[0]), float(scale[1])])
        return {"ok": True, **self._view_entry(new[0]), **self._warn_off_sheet(dwg, new[0])}

    def add_alternate_position(self, view: str, configuration: str) -> dict:
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        doc = binding.wrap(v.ReferencedDocument, self._mod.IModelDoc2)
        if doc is None or int(doc.GetType()) != 2:
            raise SolidWorksError("The view must show an assembly.")
        names = list(doc.GetConfigurationNames() or ())
        if configuration not in names:
            raise SolidWorksError(f"No configuration '{configuration}' (there are: {', '.join(names)}). add_configuration and move the parts in it first.")
        if configuration == v.ReferencedConfiguration:
            raise SolidWorksError("The view shows this configuration already.")
        known = {x.GetName2() for x in self._views(dwg)}
        dwg.ActivateView(v.GetName2())
        self._pick_view(v, False)
        made = v.InsertAlternateView(configuration)
        model.ClearSelection2(True)
        if made is None:
            raise SolidWorksError("SolidWorks could not lay the other position over the view.")
        w = binding.wrap(made, self._mod.IView)
        return {"ok": True, "view": w.GetName2(), "over": view, "configuration": configuration, "alternate": int(w.Type) == ALTERNATE_VIEW,
                "new": w.GetName2() not in known}

    def replace_view_model(self, model_path: str, views: list | None = None) -> dict:
        model, dwg = self._drawing()
        target = os.path.abspath(model_path)
        if not os.path.isfile(target):
            raise SolidWorksError(f"No file {target}.")
        picked = [self._view(dwg, v) for v in views] if views else self._views(dwg)
        old = picked[0].GetReferencedModelName()
        if os.path.splitext(old)[1].lower() != os.path.splitext(target)[1].lower():
            raise SolidWorksError("A part can only take the place of a part, an assembly that of an assembly.")
        if self._sw.GetOpenDocumentByName(target) is None:
            self._sw.OpenDoc6(target, 2 if target.lower().endswith(".sldasm") else 1, 1, "", 0, 0)
            self._sw.ActivateDoc3(model.GetTitle(), False, 1, 0)
        whole = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [None])  # the view's model itself, no component of it
        for v in picked:  # a projected view goes with the one it comes from
            if os.path.normcase(v.GetReferencedModelName()) != os.path.normcase(target):
                dwg.ReplaceViewModel(target, _dispatches([v]), whole)
        model.EditRebuild3()
        now = {v.GetName2(): v.GetReferencedModelName() for v in self._views(dwg)}
        missed = [v.GetName2() for v in picked if os.path.normcase(now[v.GetName2()]) != os.path.normcase(target)]
        if len(missed) == len(picked):
            raise SolidWorksError(f"SolidWorks did not change {', '.join(missed)}.")
        return {"ok": True, "model": target, "was": old, "views": [v.GetName2() for v in picked if v.GetName2() not in missed],
                **({"not_changed": missed, "why": "a relative view hangs on faces of the old part: delete and add it again"} if missed else {}),
                "note": "Dimensions whose edges are gone turn brown: list_drawing_dimensions, delete_drawing_dimension."}

    # --- dimensions and symbols -----------------------------------------------------

    def add_dimension_series(self, view: str, points_mm: list, style: str = "chain", direction: str = "horizontal", gap_mm: float = 8.0) -> dict:
        if style not in ("chain", "baseline") or direction not in ("horizontal", "vertical"):
            raise SolidWorksError("style is chain or baseline, direction horizontal or vertical.")
        points = _points(points_mm, "points_mm")
        if len(points) < 3:
            raise SolidWorksError("Give at least 3 points; add_drawing_dimension makes one dimension.")
        _, dwg = self._drawing()
        v = self._view(dwg, view)
        box = [m_to_mm(c) for c in v.GetOutline()]
        i = 0 if direction == "horizontal" else 1
        places = sorted(((self._sheet_xy(view, p), p) for p in points), key=lambda r: r[0][i])
        first, made = places[0], []
        try:
            for k, (at, p) in enumerate(places[1:]):
                start = first if style == "baseline" else places[k]
                middle, off = (start[0][i] + at[i]) / 2, gap_mm * (k + 1 if style == "baseline" else 1)
                where = [middle, box[3] + off] if i == 0 else [box[2] + off, middle]
                made.append(self.add_drawing_dimension(view, [start[1], p], direction, where))
        except SolidWorksError:
            for d in made:
                self.delete_drawing_dimension(d["dimension"])
            raise
        return {"ok": True, "style": style, "dimensions": made}

    def add_revision_symbol(self, x_mm: float, y_mm: float, revision: str | None = None) -> dict:
        model, dwg = self._drawing()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        model.ClearSelection2(True)
        note = binding.wrap(dwg.InsertRevisionSymbol(x, y), self._mod.INote)
        if note is None:
            raise SolidWorksError("SolidWorks made no symbol: add_revision_table first.")
        if revision:
            note.SetText(str(revision))
        model.ClearSelection2(True)
        return {"ok": True, "text": note.GetText(), "at_mm": [x_mm, y_mm]}

    def add_flag_note(self, text: str, x_mm: float, y_mm: float, shape: str = "flag_triangle", view: str | None = None, point_mm: list | None = None) -> dict:
        if shape not in BALLOONS:
            raise SolidWorksError(f"shape is one of {', '.join(BALLOONS)}.")
        if not str(text).strip():
            raise SolidWorksError("The note is empty.")
        if (view is None) != (point_mm is None):
            raise SolidWorksError("Give view and point_mm together, for an arrow to an edge.")
        model, dwg = self._drawing()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        model.ClearSelection2(True)
        if view is not None:
            self._pick_edge_in_view(view, point_mm, dwg)
        note = binding.wrap(model.InsertNote(str(text)), self._mod.INote)
        if note is None:
            raise SolidWorksError("SolidWorks could not insert the note.")
        note.SetBalloon(BALLOONS[shape], 0)
        ann = binding.wrap(note.GetAnnotation(), self._mod.IAnnotation)
        ann.SetPosition2(x, y, 0.0)
        model.ClearSelection2(True)
        if note.GetBalloonStyle() != BALLOONS[shape]:
            raise SolidWorksError(f"SolidWorks did not draw the {shape}.")
        return {"ok": True, "note": note.GetName(), "text": str(text), "shape": shape, "at_mm": [x_mm, y_mm]}

    def add_stacked_balloon(self, view: str, points_mm: list, x_mm: float, y_mm: float, direction: str = "right") -> dict:
        if direction not in STACK:
            raise SolidWorksError(f"direction is one of {', '.join(STACK)}.")
        points = _points(points_mm, "points_mm")
        model, dwg = self._drawing()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        self._view(dwg, view)
        ext = self._ext()
        model.ClearSelection2(True)
        self._pick_edge_in_view(view, points[0], dwg)
        opts = binding.wrap(ext.CreateStackedBalloonOptions(), self._mod.IStackedBalloonOptions)
        opts.BalloonsPerLine, opts.StackDirection, opts.Style, opts.Size = 10, STACK[direction], 1, 2
        opts.UpperTextContent, opts.ShowQuantity = 1, False
        note = binding.wrap(ext.InsertStackedBalloon2(opts), self._mod.INote)
        if note is None:
            raise SolidWorksError("SolidWorks made no balloon: the view must show an assembly, best with a BOM.")
        binding.wrap(note.GetAnnotation(), self._mod.IAnnotation).SetPosition2(x, y, 0.0)
        stack = binding.wrap(note.GetBalloonStack(), self._mod.IBalloonStack)
        for p in points[1:]:
            model.ClearSelection2(True)
            self._pick_edge_in_view(view, p, dwg)
            if stack is None or not stack.AddTo(1, "", 0, ""):
                raise SolidWorksError("SolidWorks did not add a balloon to the stack.")
        model.ClearSelection2(True)
        return {"ok": True, "balloons": len(points), "first": note.GetText(), "at_mm": [x_mm, y_mm]}

    def add_dowel_symbol(self, view: str, hole_mm: list, flip: bool = False) -> dict:
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        kind, raw = self._pick_shown(v, hole_mm, self._circles(v), "hole_mm")
        if kind != "circle":
            raise SolidWorksError("hole_mm must be the centre of a hole the view shows round, or a point on its edge.")
        dwg.ActivateView(v.GetName2())
        model.ClearSelection2(True)
        self._select_shown(v, raw, False)
        made = binding.wrap(dwg.InsertDowelSymbol(), self._mod.IDowelSymbol)
        model.ClearSelection2(True)
        if made is None:
            raise SolidWorksError("SolidWorks made no dowel symbol.")
        if flip:
            made.Flipped = True
        return {"ok": True, "view": view, "symbols_in_view": v.GetDowelSymbolCount()}

    def add_fabrication_table(self, kind: str = "cut_list", view: str | None = None, x_mm: float | None = None, y_mm: float | None = None) -> dict:
        if kind not in FAB_TABLES:
            raise SolidWorksError(f"kind is one of {', '.join(FAB_TABLES)}.")
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        width, height = (m_to_mm(c) for c in self._sheet_size(dwg))
        x, y = self._on_paper(dwg, 10.0 if x_mm is None else x_mm, height - 10.0 if y_mm is None else y_mm)
        template = self._table_template(FAB_TABLES[kind])
        dwg.ActivateView(v.GetName2())
        self._pick_view(v, False)
        raw = v.InsertWeldmentTable(False, x, y, 1, "", template) if kind == "cut_list" else v.InsertWeldTable(False, False, False, x, y, 1, v.ReferencedConfiguration or "", template)
        model.ClearSelection2(True)
        t = None
        if raw is not None and raw is not False:
            sheet = binding.wrap(dwg.GetFirstView(), self._mod.IView)
            t = binding.wrap([a for w in (sheet, *self._views(dwg)) for a in w.GetTableAnnotations() or ()][-1] if isinstance(raw, bool) else raw,
                             self._mod.ITableAnnotation)
        if t is not None and t.RowCount < 2:
            binding.wrap(t.GetAnnotation(), self._mod.IAnnotation).Select3(False, None)
            model.EditDelete()
            t = None
        if t is None:
            raise SolidWorksError("SolidWorks made no table: the part needs "
                                  + ("weldment members or several bodies in a cut list." if kind == "cut_list" else "weld beads (add_weld_bead)."))
        return {"ok": True, "kind": kind, "rows": [[t.Text(r, c) for c in range(t.ColumnCount)] for r in range(t.RowCount)]}

    # --- lines, hatches, blocks -----------------------------------------------------

    def hatch_area(self, outline_mm: list, pattern: str = "ANSI31 (Iron BrickStone)", angle_deg: float = 0.0, scale: float = 1.0,
                   color: list | None = None) -> dict:
        model, dwg = self._drawing()
        if len(outline_mm) < 3:
            raise SolidWorksError("outline_mm needs at least 3 points on the sheet.")
        pts = [self._on_paper(dwg, *p) for p in outline_mm]
        dwg.EditSheet()
        dwg.ActivateView("")
        model.ClearSelection2(True)
        sm = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        segs = []
        sm.AddToDB = True
        try:
            for a, b in zip(pts, pts[1:] + pts[:1]):
                segs.append(sm.CreateLine(a[0], a[1], 0, b[0], b[1], 0))
        finally:
            sm.AddToDB = False
        model.ClearSelection2(True)
        for s in segs:
            binding.wrap(s, self._mod.ISketchSegment).Select4(True, None)
        rgb = color or [0, 0, 0]
        made = sm.CreateBoundaryHatch(math.radians(angle_deg), float(scale), int(rgb[0]) | int(rgb[1]) << 8 | int(rgb[2]) << 16, pattern, "")
        model.ClearSelection2(True)
        if not made:
            for s in segs:
                binding.wrap(s, self._mod.ISketchSegment).Select4(True, None)
            model.EditDelete()
            raise SolidWorksError(f"SolidWorks made no hatch: is '{pattern}' a pattern of its list (ANSI31 (Iron BrickStone), ANSI32 (Steel), "
                                  "ANSI34 (Bronze Brass), Solid, Honeycomb ...)?")
        area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(outline_mm, outline_mm[1:] + outline_mm[:1]))) / 2
        return {"ok": True, "pattern": pattern, "area_mm2_on_sheet": round(area, 3)}

    def format_edges(self, view: str, points_mm: list, color: list | None = None, thickness_mm: float | None = None, line: str | None = None,
                     hide: bool | None = None) -> dict:
        if all(v is None for v in (color, thickness_mm, line, hide)):
            raise SolidWorksError("Give color, thickness_mm, line or hide.")
        if line is not None and line not in LINE_STYLES:
            raise SolidWorksError(f"line is one of {', '.join(LINE_STYLES)}.")
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        shown = len(self._shown_edges(v))
        dwg.ActivateView(v.GetName2())
        model.ClearSelection2(True)
        points = _points(points_mm, "points_mm")
        if hide is False:
            raise SolidWorksError("Hidden edges cannot be picked any more: use undo, or show them by hand (Show Edge).")
        for k, p in enumerate(points):
            kind, raw = self._pick_shown(v, p, [], "points_mm")
            if kind == "corner":
                raise SolidWorksError(f"{p} is a corner: pick a point in the middle of the edge.")
            self._select_shown(v, raw, k > 0)
        if color is not None:
            dwg.SetLineColor(int(color[0]) | int(color[1]) << 8 | int(color[2]) << 16)
        if thickness_mm is not None:
            dwg.SetLineWidthCustom(mm_to_m(thickness_mm))
        if line is not None:
            dwg.SetLineStyle(LINE_STYLES[line])
        if hide:
            dwg.HideEdge()
        model.ClearSelection2(True)
        model.GraphicsRedraw2()
        out = {"ok": True, "view": view, "edges": len(points)}
        if hide:
            now = len(self._shown_edges(self._view(dwg, view)))
            if now >= shown:
                raise SolidWorksError("SolidWorks did not hide them.")
            out["hidden"] = shown - now
        return out

    def add_block(self, path: str, x_mm: float, y_mm: float, scale: float = 1.0, angle_deg: float = 0.0) -> dict:
        target = os.path.abspath(path)
        if not os.path.isfile(target) or not target.lower().endswith((".sldblk", ".dwg", ".dxf")):
            raise SolidWorksError("path must be an existing .sldblk, .dwg or .dxf file.")
        model, dwg = self._drawing()
        x, y = self._on_paper(dwg, x_mm, y_mm)
        dwg.EditSheet()
        dwg.ActivateView("")
        model.ClearSelection2(True)
        sm = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        made = binding.wrap(sm.MakeSketchBlockFromFile(self._math_point(x, y), target, False, float(scale), math.radians(angle_deg)), self._mod.ISketchBlockDefinition)
        model.ClearSelection2(True)
        if made is None:
            raise SolidWorksError("SolidWorks could not insert the block.")
        return {"ok": True, "block": os.path.basename(target), "copies": made.GetInstanceCount(), "at_mm": [x_mm, y_mm]}

    def save_block(self, path: str, lines_mm: list, texts: list | None = None, base_mm: list = (0, 0)) -> dict:
        target = self._new_file(path, (".sldblk",))
        model, dwg = self._drawing()
        dwg.EditSheet()
        dwg.ActivateView("")
        sm = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        chains = [c for c in lines_mm or () if len(c) > 1]
        if not chains:
            raise SolidWorksError("lines_mm is a list of chains [[x, y], ...], in mm from the block's base point.")
        width, height = self._sheet_size(dwg)
        ox, oy = width / 2, height / 2
        segs = []
        sm.AddToDB = True
        try:
            for chain in chains:
                pts = [(ox + mm_to_m(p[0] - base_mm[0]), oy + mm_to_m(p[1] - base_mm[1])) for p in chain]
                segs += [sm.CreateLine(a[0], a[1], 0, b[0], b[1], 0) for a, b in zip(pts, pts[1:])]
        finally:
            sm.AddToDB = False
        model.ClearSelection2(True)
        for s in segs:
            binding.wrap(s, self._mod.ISketchSegment).Select4(True, None)
        block = binding.wrap(sm.MakeSketchBlockFromSelected(self._math_point(ox, oy)), self._mod.ISketchBlockDefinition)
        if block is None:
            raise SolidWorksError("SolidWorks made no block of them.")
        if texts:  # a note only goes into a block that is being edited
            model.ClearSelection2(True)
            binding.wrap(block.GetInstances()[0], self._mod.ISketchBlockInstance).Select(False, None)
            sm.EditSketchBlock()
            for text, tx, ty in texts:
                note = binding.wrap(model.InsertNote(str(text)), self._mod.INote)
                binding.wrap(note.GetAnnotation(), self._mod.IAnnotation).SetPosition2(ox + mm_to_m(tx - base_mm[0]), oy + mm_to_m(ty - base_mm[1]), 0.0)
            model.ClearSelection2(True)
            sm.EndEditSketchBlock(True)
        if block.GetNoteCount() != len(texts or ()):
            raise SolidWorksError("SolidWorks did not take the texts into the block.")
        saved = block.Save(target)
        for raw in block.GetInstances() or ():
            binding.wrap(raw, self._mod.ISketchBlockInstance).Select(False, None)
            model.EditDelete()
        model.ClearSelection2(True)
        if not os.path.isfile(target):
            raise SolidWorksError(f"SolidWorks did not save the block ({saved}).")
        return {"ok": True, "path": target, "lines": len(segs), "texts": len(texts or ()), "note": "add_block puts it on a drawing."}

    def _math_point(self, x: float, y: float, z: float = 0.0):
        mu = binding.wrap(self._ensure().GetMathUtility(), self._mod.IMathUtility)
        return mu.CreatePoint(_doubles([x, y, z]))

    # --- the sheet and the whole drawing --------------------------------------------

    def set_drafting_standard(self, standard: str) -> dict:
        if standard.upper() not in STANDARDS:
            raise SolidWorksError(f"standard is one of {', '.join(STANDARDS)}.")
        self._require_model()
        ext = self._ext()
        old = ext.GetUserPreferenceInteger(STANDARD_PREF, 0)
        ext.SetUserPreferenceInteger(STANDARD_PREF, 0, STANDARDS[standard.upper()])
        now = ext.GetUserPreferenceInteger(STANDARD_PREF, 0)
        if now != STANDARDS[standard.upper()]:
            raise SolidWorksError(f"SolidWorks kept standard {now}.")
        self._model.GraphicsRedraw2()
        return {"ok": True, "standard": standard.upper(), "was": next((k for k, v in STANDARDS.items() if v == old), "own")}

    def change_sheet(self, scale: list | None = None, sheet: str | None = None, projection: str | None = None, format_path: str | None = None) -> dict:
        from .session import PAPER
        model, dwg = self._drawing()
        s = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet)
        size, _, a, b, first, w, h = list(s.GetProperties2())[:7]
        if scale is None and sheet is None and projection is None and format_path is None:
            raise SolidWorksError("Give scale, sheet, projection or format_path.")
        if scale is not None and (len(scale) != 2 or min(scale) <= 0):
            raise SolidWorksError("scale is [1, 2] for 1:2.")
        if sheet is not None and sheet.upper() not in PAPER:
            raise SolidWorksError(f"sheet must be one of {', '.join(PAPER)}.")
        if projection not in (None, "first", "third"):
            raise SolidWorksError("projection is first or third.")
        path = os.path.abspath(format_path) if format_path else None
        if path and not (os.path.isfile(path) and path.lower().endswith(".slddrt")):
            raise SolidWorksError(f"No sheet format (.slddrt) {path}.")
        a, b = (float(c) for c in scale or (a, b))
        if sheet:
            size = PAPER[sheet.upper()]
            s.SetSize(size, 0.0, 0.0)
            w, h = list(s.GetProperties2())[5:7]
        first = projection == "first" if projection else bool(first)
        if path:
            dwg.SetupSheet5(s.GetName(), int(size), 12, a, b, first, path, w, h, "Default", False)
            s = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet)
            if s.GetTemplateSketch() is None:
                raise SolidWorksError(f"SolidWorks did not draw the sheet format {path}.")
            size = s.GetProperties2()[0]
        elif projection or scale:
            s.SetProperties2(int(size), 12 if s.GetTemplateSketch() is not None else 13, a, b, first, w, h, True)
        model.EditRebuild3()
        now = list(s.GetProperties2())
        if abs(now[2] / now[3] - a / b) > 1e-9 or bool(now[4]) != first or int(now[0]) != int(size) \
                or path and os.path.normcase(s.GetTemplateName()) != os.path.normcase(path):
            raise SolidWorksError(f"SolidWorks kept paper {now[0]:g}, scale {now[2]:g}:{now[3]:g}, {'first' if now[4] else 'third'} angle, format {s.GetTemplateName()}.")
        width, height = self._sheet_size(dwg)
        off = [v.GetName2() for v in self._views(dwg) if self._warn_off_sheet(dwg, v)]
        return {"ok": True, "sheet": s.GetName(), "size_mm": [round(m_to_mm(width), 2), round(m_to_mm(height), 2)], "scale": [now[2], now[3]],
                "projection": "first" if now[4] else "third", "format": s.GetTemplateName() if os.path.isfile(s.GetTemplateName() or "") else None, **({"views_off_the_sheet": off} if off else {})}

    def inspection_sheet(self, path: str, general_tolerance_mm: float | None = None, general_tolerance_deg: float | None = None,
                         balloons: bool = True, start: int = 1) -> dict:
        target = self._new_file(path, (".csv",))
        model, dwg = self._drawing()
        rows, n, seen = [], start, {}
        for entry in self._shown_dimensions(dwg):
            view, shown, dim = entry
            line = self._dimension_line(entry)
            key = next(k for k in line if k.startswith("value_"))
            unit, value = key[6:], line[key]
            tol = self._tolerance_entry(shown)
            low, high = limits_of(value, tol.get("plus_minus"), tol.get("plus"), tol.get("minus"), general_tolerance_deg if unit == "deg" else general_tolerance_mm)
            rows.append([n, os.path.basename(view), line["dimension"], "dimension", f"{line.get('prefix', '')}{value:g}{line.get('suffix', '')}" + "".join(f" {tol[k]}" for k in ("tolerance", "fit") if k in tol), unit,
                         *("" if v is None else round(v, 6) for v in (low, high)), "", ""])
            seen[n] = line["at_mm"]
            n += 1
        for item in self.list_gdt()["items"]:
            if item["kind"] in ("dimension", "datum", "datum target"):
                continue
            text = "; ".join(item.get("reads") or item.get("texts") or ())
            rows.append([n, "", item["name"], item["kind"], text, "", "", "", "", ""])
            seen[n] = item["at_mm"][:2]
            n += 1
        if not rows:
            raise SolidWorksError("There is nothing to inspect: the sheet has no dimensions or tolerances.")
        with open(target, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["No.", "View", "Name", "Kind", "Requirement", "Unit", "Lower limit", "Upper limit", "Measured", "Accepted"])
            w.writerows(rows)
        if balloons:
            width, height = (m_to_mm(c) for c in self._sheet_size(dwg))
            for k, (x, y) in seen.items():
                self.add_flag_note(str(k), min(max(x - 13, 3), width - 8), min(max(y + 9, 8), height - 3), "circle")
        return {"ok": True, "path": target, "characteristics": len(rows), "without_limits": sum(1 for r in rows if r[3] == "dimension" and r[6] == ""),
                "balloons": bool(balloons), "note": "Numbered as for a first article inspection; fill in Measured and Accepted."}

    def compare_drawings(self, other: str) -> dict:
        """What differs between the active drawing and another file (its older issue)."""
        model, _ = self._drawing()
        title, target = model.GetTitle(), os.path.abspath(other)
        if not os.path.isfile(target) or not target.lower().endswith(".slddrw"):
            raise SolidWorksError("other must be an existing .slddrw file.")
        if os.path.normcase(target) == os.path.normcase(model.GetPathName()):
            raise SolidWorksError("That is the drawing itself.")
        here = self._drawing_facts()
        was_open = self._sw.GetOpenDocumentByName(target) is not None
        res = self._sw.OpenDoc6(target, 3, 1 | 2, "", 0, 0)
        doc = binding.wrap(res[0] if isinstance(res, tuple) else res, self._mod.IModelDoc2)
        if doc is None:
            raise SolidWorksError(f"SolidWorks could not open {target}.")
        try:
            self._model = doc
            self._sw.ActivateDoc3(target, False, 1, 0)
            there = self._drawing_facts()
        finally:
            self._model, doc = model, None
            if not was_open:
                self._sw.CloseDoc(target)
            self._sw.ActivateDoc3(model.GetPathName() or title, False, 1, 0)
        out = {}
        for part in here:
            a, b = here[part], there[part]
            out[part] = {"only_here": sorted(k for k in a if k not in b), "only_there": sorted(k for k in b if k not in a),
                         "changed": [{"name": k, "here": a[k], "there": b[k]} for k in sorted(a) if k in b and a[k] != b[k]]}
        same = all(not v for part in out.values() for v in part.values())
        return {"ok": True, "same": same, "other": target, **({} if same else out)}

    def _drawing_facts(self) -> dict:
        model, dwg = self._drawing()
        views, dims, notes, tables = {}, {}, {}, {}
        now = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet).GetName()
        for sheet in list(dwg.GetSheetNames() or ()):
            dwg.ActivateSheet(sheet)
            for v in [binding.wrap(dwg.GetFirstView(), self._mod.IView), *self._views(dwg)]:
                name = v.GetName2()
                if v.GetReferencedModelName():
                    views[f"{sheet}/{name}"] = {"model": os.path.basename(v.GetReferencedModelName()), "scale": [round(c, 4) for c in v.ScaleRatio],
                                                "centre_mm": [round(m_to_mm(c), 1) for c in v.Position[:2]]}
                k = 0
                for raw in v.GetNotes() or ():
                    n = binding.wrap(raw, self._mod.INote)
                    k += 1
                    notes[f"{sheet}/{n.GetName()}"] = n.GetText()
                for i, raw in enumerate(v.GetTableAnnotations() or ()):
                    t = binding.wrap(raw, self._mod.ITableAnnotation)
                    tables[f"{sheet}/{name}/table {i + 1}"] = [[t.Text(r, c) for c in range(t.ColumnCount)] for r in range(t.RowCount)]
            for e in self._shown_dimensions(dwg):
                line = self._dimension_line(e)
                line.pop("at_mm")
                name = f"{sheet}/{line.pop('dimension')}"
                dims[name] = {**line, **{k: v for k, v in self._tolerance_entry(e[1]).items() if k in ("plus_minus", "plus", "minus")}}
        dwg.ActivateSheet(now)
        return {"views": views, "dimensions": dims, "notes": notes, "tables": tables}
