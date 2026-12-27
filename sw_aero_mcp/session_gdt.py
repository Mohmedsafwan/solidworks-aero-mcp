"""Batch 8: geometric dimensioning and tolerancing, on a drawing and on the part itself (DimXpert).

Mixin for AeroSession. The rules and calculations live in gdt_math. A frame, datum or datum target of a drawing is
named 'DetailItem4@Drawing View1' (annotation names repeat from view to view), one of a part by its DimXpert name
('Position1@Simple Hole1').
"""

import math
import re

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m
from win32com.client import gencache

from . import gdt_math as gm
from .session_surfaces import _point

SW_DOC_PART, SW_DOC_DRAWING = 1, 3
LINEAR_UNIT = 47  # swUnitsLinear
MM_PER_UNIT = {0: 1.0, 1: 10.0, 2: 1000.0, 3: 25.4, 4: 304.8, 5: 25.4}  # swLengthUnit_e
DATUM_TAG, DATUM_TARGET, GTOL, SURFACE_FINISH = 2, 3, 5, 7  # swAnnotationType_e
KINDS = {DATUM_TAG: "datum", DATUM_TARGET: "datum_target", GTOL: "frame", SURFACE_FINISH: "surface_finish"}
NEW_FORMAT = 2  # swGtolFormatType_e: frames of SolidWorks 2022 and later, held as XML
BENT_LEADER = 2
FULL_LINE = 0  # swLineStyles_e; a dashed leader means the far side of the part
TEXT_ABOVE, TEXT_BELOW = 3, 4  # swGTolTextParts_e
TARGET_SHAPES = {"point": 0, "circle": 1, "rectangle": 2}
MOVABLE = {"": 0, "horizontal": 1, "rotational": 2}  # swMoveableDatumStyle_e
TOL_NONE, TOL_BASIC, TOL_BILATERAL, TOL_SYMMETRIC, TOL_FIT = 0, 1, 2, 4, 7  # swTolType_e
CALLOUT_BELOW = 4  # swDimensionTextParts_e
MARGIN_MM = 15.0  # of a sheet, for what comes in from the part
DIMXPERT_LIBRARY = "{582D0D5B-FF58-42CD-8968-A8A001A52454}"  # swdimxpert.tlb
DX_DATUM, DX_FRAMES = 150, 200  # swDimXpertAnnotationType_e: the datum, and what frames lie above
ANY_FEATURE = -1  # swDimXpertFeatureSelectorOption_Default
PATTERN_MANUAL = 1
SCHEMES = {"plus_minus": 0, "geometric": 1}  # swDimXpertAutoDimSchemeToleranceType_e
SHAPES = {"prismatic": 0, "turned": 1}  # swDimXpertAutoDimSchemePartType_e
DATUM_MARKS = (1, 2, 4)  # selection marks of the primary, secondary and tertiary datum of a scheme
# swUserPreferenceDoubleValue_e of the frames a scheme makes
FORM_PREFS, SECOND_PREFS, THIRD_PREFS, POSITION_PREF, PROFILE_PREF, RUNOUT_PREF = (135,), (136, 137), (138, 139), 140, 142, 144
AT_MMC_PREFS = (428, 431)  # swUserPreferenceToggle_e: MMC on the datum features, and on positions


class GdtTools:
    def _mm_per_unit(self) -> float:
        """What a number in a frame of this document counts, in mm."""
        return MM_PER_UNIT.get(self._ext().GetUserPreferenceInteger(LINEAR_UNIT, 0), 1.0)

    def set_units(self, system: str = "mmgs", decimals: int | None = None) -> dict:
        """The units the document shows. A frame holds its numbers as text: they are written anew in the new unit."""
        kind, before, frames = int(self._require_model().GetType()), self._mm_per_unit(), []
        for _, ann in self._all_gdt() if kind in (SW_DOC_PART, SW_DOC_DRAWING) else ():
            if int(ann.GetType()) == GTOL and (kind == SW_DOC_PART or not ann.IsDimXpert()):
                g = binding.wrap(ann.GetSpecificAnnotation(), self._mod.IGtol)
                specs = self._read_gtol(g)
                if all(s["characteristic"] in gm.CHARACTERISTICS and s["tolerance_mm"] is not None for s in specs):
                    frames.append((g, specs))
        out = super().set_units(system, decimals)
        if frames and abs(self._mm_per_unit() - before) > 1e-9:
            for g, specs in frames:
                for i, spec in enumerate(specs, 1):
                    self._write_frame(g, i, spec)
            self._model.ForceRebuild3(False)
            self._model.GraphicsRedraw2()
            out["frames_converted"] = len(frames)
        return out

    def _unit_note(self) -> dict:
        """A word on a part that shows inches, for the tools that write numbers on it."""
        return {} if self._mm_per_unit() == 1.0 else \
            {"note": "This part shows its sizes and frames in another unit than mm; set_units('mmgs') changes that."}

    def _annotation(self, item):
        return binding.wrap(item.GetAnnotation(), self._mod.IAnnotation)

    # --- the frames of a gtol ------------------------------------------------------------

    def _read_gtol(self, g) -> list:
        unit, new, out = self._mm_per_unit(), int(g.GetFormat()) == NEW_FORMAT, []
        for i in range(1, g.GetFrameCount() + 1):
            if new:
                frame = binding.wrap(g.GetFrame(i), self._mod.IGtolFrame)
                spec = gm.read_xml(frame.GetSymbolXml(), unit) if frame is not None else None
            else:
                round_zone, projected = g.GetFrameDiameterSymbols(i), g.GetPTZHeight2(i, 1)
                shown = isinstance(projected, tuple) and len(projected) > 2 and projected[1]
                spec = gm.read_symbols(g.GetFrameSymbols3(i), g.GetFrameValues(i), bool(round_zone and round_zone[0]),
                                       projected[2] if shown else None, unit)
            if spec is not None:
                out.append(spec)
        return out

    def _write_frame(self, g, number: int, spec: dict) -> None:
        unit = self._mm_per_unit()
        if int(g.GetFormat()) == NEW_FORMAT:
            binding.wrap(g.GetFrame(number), self._mod.IGtolFrame).SetSymbolXml(gm.frame_xml(spec, unit))
            return
        symbol, condition, value, datums = gm.symbol_frame(spec, unit)
        g.SetPTZHeight2(number, 1, False, "")  # first, or its (P) stays where the condition goes
        g.SetFrameSymbols2(number, symbol, spec["diameter"], condition, False, "", "", "", "")
        g.SetFrameValues2(number, value, "", *datums)
        if spec["projected_mm"]:
            g.SetPTZHeight2(number, 1, True, gm.value_text(spec["projected_mm"], unit))

    def _gtol_entry(self, g) -> dict:
        frames = self._read_gtol(g)
        out = {"frames": frames, "reads": [gm.frame_words(f) for f in frames]}
        for key, part in (("text_above", TEXT_ABOVE), ("text_below", TEXT_BELOW)):
            if g.GetText(part):
                out[key] = g.GetText(part)
        return out

    # --- finding what is there -----------------------------------------------------------

    def _drawing_gdt(self, dwg) -> list:
        """(name, annotation) of every GD&T symbol on the current sheet."""
        sheet, out = binding.wrap(dwg.GetFirstView(), self._mod.IView), []
        for v in [sheet, *self._views(dwg)]:
            for raw in v.GetAnnotations() or ():
                ann = binding.wrap(raw, self._mod.IAnnotation)
                if int(ann.GetType()) in KINDS:
                    out.append((f"{ann.GetName()}@{v.GetName2()}", ann))
        return out

    def _part_gdt(self) -> list:
        """(name, annotation) of the tolerances on the part: DimXpert's, then symbols put on it by hand."""
        out, seen = [], set()
        for item in self._dx_annotations():
            ann = binding.wrap(item.GetDisplayEntity(), self._mod.IAnnotation)
            if ann is not None:
                out.append((item.Name, ann))
                seen.add((ann.GetName(), int(ann.GetType())))
        raw = self._model.GetFirstAnnotation2()
        while raw is not None:
            ann = binding.wrap(raw, self._mod.IAnnotation)
            kind = int(ann.GetType())
            if kind in KINDS and (ann.GetName(), kind) not in seen:
                out.append((ann.GetDimXpertName() if ann.IsDimXpert() else ann.GetName(), ann))
            raw = ann.GetNext3()
        return out

    def _all_gdt(self) -> list:
        model = self._require_model()
        kind = int(model.GetType())
        if kind == SW_DOC_DRAWING:
            return self._drawing_gdt(self._drawing()[1])
        if kind != SW_DOC_PART:
            raise SolidWorksError("Open the part or its drawing: an assembly holds no tolerances here.")
        return self._part_gdt()

    def _find_gdt(self, name: str, kind: int | None = None):
        found = self._all_gdt()
        wanted = str(name).strip().lower()
        hits = [(n, a) for n, a in found if n.lower() == wanted] or \
               [(n, a) for n, a in found if n.lower().split("@")[0] == wanted]
        if kind is not None:
            hits = [h for h in hits if int(h[1].GetType()) == kind]
            found = [f for f in found if int(f[1].GetType()) == kind]
        if len(hits) > 1:
            raise SolidWorksError(f"'{name}' is not clear: {', '.join(n for n, _ in hits)}.")
        if not hits:
            raise SolidWorksError(f"No '{name}' here (there are: {', '.join(n for n, _ in found) or 'none'}); list_gdt shows all.")
        return hits[0]

    def _gdt_entry(self, name: str, ann) -> dict:
        kind = int(ann.GetType())
        entry = {"name": name, "kind": KINDS.get(kind, "dimension")}
        item = ann.GetSpecificAnnotation()
        if kind == GTOL:
            g = binding.wrap(item, self._mod.IGtol)
            entry.update(self._gtol_entry(g), attached=bool(ann.GetAttachedEntities3()) or bool(ann.IsDimXpert()))
        elif kind == DATUM_TAG:
            entry["label"] = binding.wrap(item, self._mod.IDatumTag).GetLabel()
        elif kind == DATUM_TARGET:
            target = binding.wrap(item, self._mod.IDatumTargetSym)
            entry["label"] = target.GetDatumReferenceLabel(0)
        elif kind == SURFACE_FINISH:
            sym = binding.wrap(item, self._mod.ISFSymbol)
            entry["texts"] = [t for t in (sym.GetTextAtIndex(i) for i in range(sym.GetTextCount())) if t]
        else:
            shown = binding.wrap(item, self._mod.IDisplayDimension)
            entry.update(self._tolerance_entry(shown))
        entry["at_mm"] = [round(m_to_mm(c), 2) for c in (ann.GetPosition() or ())[:2 if "Drawing" in name else 3]]
        return entry

    def _tolerance_entry(self, shown) -> dict:
        dim = binding.wrap(shown.GetDimension2(0), self._mod.IDimension)
        unit, _, from_system = self._dimension_unit(dim)
        tol = binding.wrap(dim.Tolerance, self._mod.IDimensionTolerance)
        out = {f"value_{unit}": round(from_system(dim.SystemValue), 4)}
        kind = int(tol.Type)
        if kind == TOL_BASIC:
            out["tolerance"] = "basic"
        elif kind == TOL_FIT:
            out["tolerance"] = tol.GetHoleFitValue() or tol.GetShaftFitValue()
        elif kind == TOL_SYMMETRIC:
            out["plus_minus"] = round(from_system(tol.GetMaxValue()), 5)
        elif kind != TOL_NONE:
            out["plus"], out["minus"] = round(from_system(tol.GetMaxValue()), 5), round(from_system(tol.GetMinValue()), 5)
        below = (shown.GetText(CALLOUT_BELOW) or "").strip()
        if gm.ZONE.fullmatch(below):
            out["fit"] = below
        return out

    def _delete_annotation(self, ann) -> None:
        self._model.ClearSelection2(True)
        if ann.Select3(False, self._mark(0)):
            self._ext().DeleteSelection2(0)
        self._model.ClearSelection2(True)

    # --- drawings --------------------------------------------------------------------------

    def _pick_for_symbol(self, dwg, view, model_point_mm, at_mm, dimension=None) -> bool:
        """Select what a symbol points at; False when it is to point at nothing."""
        self._model.ClearSelection2(True)
        if dimension:
            if model_point_mm is not None or at_mm is not None:
                raise SolidWorksError("Give a dimension or a point on an edge, not both.")
            shown = self._shown_dimension(dwg, dimension)[1]
            if not self._annotation(shown).Select3(False, self._mark(0)):
                raise SolidWorksError(f"SolidWorks could not select '{dimension}'.")
            return True
        if model_point_mm is None and at_mm is None:
            return False
        x, y = self._pick_xy(at_mm, view, model_point_mm)
        if model_point_mm is not None:
            self._pick_edge_in_view(view, model_point_mm, dwg)  # refuses a point beside the edges; its arrow ends at the edge's end
            self._model.ClearSelection2(True)
        try:
            self._select_on_sheet(x, y)  # the arrow ends at the point picked
        except SolidWorksError:
            if model_point_mm is None:
                raise
            self._pick_edge_in_view(view, model_point_mm, dwg)
        return True

    def add_datum(self, label: str, view: str | None = None, model_point_mm: list | None = None,
                  at_mm: list | None = None, x_mm: float | None = None, y_mm: float | None = None) -> dict:
        """A datum feature symbol (A, B, C...) on an edge; (x, y) moves the symbol."""
        label = gm.check_label(label)
        model, dwg = self._drawing()
        there = [n for n, a in self._drawing_gdt(dwg) if int(a.GetType()) == DATUM_TAG
                 and binding.wrap(a.GetSpecificAnnotation(), self._mod.IDatumTag).GetLabel() == label]
        ex, ey = self._pick_xy(at_mm, view, model_point_mm)
        model.ClearSelection2(True)
        self._select_on_sheet(ex, ey)
        tag = binding.wrap(model.InsertDatumTag2(), self._mod.IDatumTag)
        model.ClearSelection2(True)
        if tag is None:
            raise SolidWorksError("SolidWorks could not insert the datum symbol.")
        tag.SetLabel(label)
        ann = self._annotation(tag)
        if x_mm is not None and y_mm is not None:
            ann.SetPosition2(mm_to_m(x_mm), mm_to_m(y_mm), 0)
        if tag.GetLabel() != label:
            self._delete_annotation(ann)
            raise SolidWorksError(f"SolidWorks did not take the label '{label}'.")
        out = {"ok": True, "datum": label, "edge_at_mm": [round(ex, 2), round(ey, 2)]}
        if there:
            out["warning"] = f"Datum {label} was on this sheet already ({', '.join(there)})."
        return out

    def add_gtol(self, characteristic: str, tolerance_mm: float, x_mm: float | None = None, y_mm: float | None = None,
                 datums: list | None = None, diameter: bool = False, view: str | None = None,
                 model_point_mm: list | None = None, at_mm: list | None = None, dimension: str | None = None,
                 modifier: str = "", projected_mm: float | None = None, second: dict | None = None,
                 composite: bool = True, all_around: bool = False, between: list | None = None,
                 text_above: str = "", text_below: str = "") -> dict:
        """A feature control frame on a drawing, with a leader to an edge or under a dimension."""
        specs = [gm.frame_spec(characteristic, tolerance_mm, datums, diameter, modifier, projected_mm)]
        if second is not None:
            unknown = set(second) - {"characteristic", "tolerance_mm", "datums", "diameter", "modifier", "projected_mm"}
            if unknown or "tolerance_mm" not in second:
                raise SolidWorksError("second takes tolerance_mm, and datums, diameter, modifier, projected_mm, characteristic"
                                      + (f"; not {', '.join(sorted(unknown))}." if unknown else "."))
            specs.append(gm.frame_spec(**{"characteristic": characteristic, "diameter": diameter, "modifier": modifier, **second}))
        joined = len(specs) == 2 and composite and specs[0]["characteristic"] == specs[1]["characteristic"]
        if joined and specs[1]["tolerance_mm"] >= specs[0]["tolerance_mm"]:
            raise SolidWorksError("The second line of a composite frame must be tighter than the first.")
        if between is not None and len(between) != 2:
            raise SolidWorksError("between takes two letters, such as ['X', 'Y'].")
        if (all_around or between) and not characteristic.startswith("profile"):
            raise SolidWorksError("all_around and between go with profile_line and profile_surface.")
        model, dwg = self._drawing()
        if not dimension and (x_mm is None or y_mm is None):
            raise SolidWorksError("Give x_mm and y_mm for the frame's place on the sheet (or a dimension to hang it under).")
        place = self._on_paper(dwg, x_mm, y_mm) if x_mm is not None and y_mm is not None else None
        holds = self._pick_for_symbol(dwg, view, model_point_mm, at_mm, dimension)
        if all_around and (dimension or not holds):
            raise SolidWorksError("all_around needs a leader: give view and model_point_mm.")
        g = binding.wrap(model.InsertGtol(), self._mod.IGtol)
        model.ClearSelection2(True)
        if g is None:
            raise SolidWorksError("SolidWorks could not insert the tolerance frame.")
        ann = self._annotation(g)
        try:
            for i, spec in enumerate(specs, 1):
                self._write_frame(g, i, spec)
            if joined:
                g.SetCompositeFrame2(True, 1)
            for part, text in ((TEXT_ABOVE, text_above), (TEXT_BELOW, text_below)):
                if text:
                    g.SetText(part, str(text))
            if between:
                g.SetBetweenTwoPoints(True, str(between[0]), str(between[1]))
            if place and not dimension:
                ann.SetPosition2(*place, 0)
            if all_around:
                ann.SetLeader3(BENT_LEADER, 0, True, False, False, False)
                g.SetAllAroundThisSide(True)
            read, unit = self._read_gtol(g), self._mm_per_unit()
            if len(read) != len(specs) or not all(gm.same_frame(a, b, unit) for a, b in zip(read, specs)):
                raise SolidWorksError(f"SolidWorks drew {[gm.frame_words(f) for f in read]} instead of the frame asked for.")
            if joined and not g.GetCompositeFrame2(1) or all_around and not g.GetAllAroundThisSide():
                raise SolidWorksError("SolidWorks did not take " + ("the composite frame." if joined else "all_around."))
            if holds and not ann.GetAttachedEntities3():
                raise SolidWorksError("The frame holds on to nothing: pick a point on a visible edge.")
        except Exception:
            self._delete_annotation(ann)
            raise
        model.GraphicsRedraw2()
        name = next((n for n, a in self._drawing_gdt(dwg) if a.GetName() == ann.GetName() and int(a.GetType()) == GTOL
                     and self._same_place(a, ann)), ann.GetName())
        out = {"ok": True, "name": name, **self._gtol_entry(g)}
        out["at_mm"] = [round(m_to_mm(c), 2) for c in ann.GetPosition()[:2]]
        if dimension:
            out["dimension"] = dimension
        return out

    @staticmethod
    def _same_place(a, b) -> bool:
        p, q = a.GetPosition(), b.GetPosition()
        return bool(p and q) and math.dist(p, q) < 1e-9

    def add_datum_target(self, label: str, view: str, point_mm: list, x_mm: float, y_mm: float, shape: str = "point",
                         size_mm: list | None = None, movable: str = "") -> dict:
        """A datum target (A1, A2, ...) at a point of a face that a view shows."""
        text = str(label).strip().upper()
        found = re.fullmatch(r"([A-Z]{1,2})([1-9]\d?)", text)
        if not found:
            raise SolidWorksError("A datum target is a datum letter and a number: 'A1'.")
        gm.check_label(found[1])
        if shape not in TARGET_SHAPES or movable not in MOVABLE:
            raise SolidWorksError(f"shape is one of {', '.join(TARGET_SHAPES)}; movable '', 'horizontal' or 'rotational'.")
        size = [float(c) for c in size_mm or []]
        if len(size) != TARGET_SHAPES[shape] or any(c <= 0 for c in size):
            raise SolidWorksError("size_mm: none for a point, [diameter] for a circle, [width, height] for a rectangle.")
        model, dwg = self._drawing()
        place = self._on_paper(dwg, x_mm, y_mm)
        for n, a in self._drawing_gdt(dwg):
            if int(a.GetType()) == DATUM_TARGET and \
                    binding.wrap(a.GetSpecificAnnotation(), self._mod.IDatumTargetSym).GetDatumReferenceLabel(0) == text:
                raise SolidWorksError(f"Datum target {text} is on this sheet already ({n}).")
        v = self._view(dwg, view)
        x, y = self._sheet_xy(v.GetName2(), _point(point_mm, "point_mm"))
        dwg.ActivateView(v.GetName2())
        try:
            self._select_on_sheet(x, y, "FACE")
        except SolidWorksError:
            raise SolidWorksError(f"'{v.GetName2()}' shows no face at {list(point_mm)}.") from None
        texts = [f"{c:g}" for c in size] + ["", ""]
        sizes = [mm_to_m(c) for c in size] + [0.0, 0.0]
        sym = binding.wrap(self._ext().InsertDatumTargetSymbol3(text, "", "", TARGET_SHAPES[shape], False, sizes[0], sizes[1],
                                                                texts[0], texts[1], True, 1, FULL_LINE, True, True, True,
                                                                MOVABLE[movable]), self._mod.IDatumTargetSym)
        model.ClearSelection2(True)
        if sym is None:
            raise SolidWorksError("SolidWorks could not insert the datum target.")
        ann = self._annotation(sym)
        ann.SetPosition2(*place, 0)
        points = ann.GetLeaderPointsAtIndex(0) if ann.GetLeaderCount() else None
        off = math.dist([m_to_mm(c) for c in points[-3:-1]], (x, y)) if points else math.inf
        if sym.GetDatumReferenceLabel(0) != text or off > max([1.0, *size]) + 0.5:
            self._delete_annotation(ann)
            raise SolidWorksError("The datum target did not stay at the point: pick a point on a face the view shows.")
        model.GraphicsRedraw2()
        return {"ok": True, "label": text, "shape": shape, "size_mm": size, "at_mm": [x_mm, y_mm],
                "target_on_sheet_mm": [round(x, 2), round(y, 2)]}

    def add_general_tolerance_note(self, x_mm: float, y_mm: float, tolerance_class: str | None = None,
                                   linear_mm: float | None = None, angle_deg: float | None = None,
                                   profile_mm: float | None = None, datums: list | None = None,
                                   height_mm: float | None = None) -> dict:
        """The note with the tolerances that hold where a drawing gives none."""
        text = gm.general_note(tolerance_class, linear_mm, angle_deg, profile_mm, datums)
        _, dwg = self._drawing()
        self._on_paper(dwg, x_mm, y_mm)
        return {**self.add_note(text, x_mm, y_mm, height_mm), "text": text}

    # --- both ------------------------------------------------------------------------------

    def list_gdt(self) -> dict:
        """The frames, datums, datum targets and surface finishes of the drawing sheet or part."""
        items = [self._gdt_entry(n, a) for n, a in self._all_gdt()]
        out = {"ok": True, "count": len(items), "items": items}
        out["datums"] = sorted({i["label"] for i in items if i["kind"] == "datum"})
        return out

    def edit_gtol(self, name: str, tolerance_mm: float | None = None, datums: list | None = None,
                  modifier: str | None = None, diameter: bool | None = None, projected_mm: float | None = None,
                  characteristic: str | None = None, frame: int = 1, text_above: str | None = None,
                  text_below: str | None = None, place_mm: list | None = None) -> dict:
        """Change a frame of a drawing or part; what is not given stays."""
        model = self._require_model()
        name, ann = self._find_gdt(name, GTOL)
        g = binding.wrap(ann.GetSpecificAnnotation(), self._mod.IGtol)
        on_part = int(model.GetType()) == SW_DOC_PART
        if not on_part and ann.IsDimXpert():
            if place_mm is None or any(c is not None for c in (tolerance_mm, datums, modifier, diameter, projected_mm, characteristic,
                                                               text_above, text_below)):
                raise SolidWorksError(f"'{name}' comes from the part: change it there; here it can only be moved (place_mm).")
            self._place(ann, place_mm, on_part)
            return {"ok": True, **self._gdt_entry(name, ann)}
        frames = self._read_gtol(g)
        if not 1 <= frame <= len(frames):
            raise SolidWorksError(f"'{name}' has {len(frames)} frame(s).")
        old = frames[frame - 1]
        new = gm.frame_spec(characteristic or old["characteristic"],
                            old["tolerance_mm"] if tolerance_mm is None else tolerance_mm,
                            old["datums"] if datums is None else datums,
                            old["diameter"] if diameter is None else diameter,
                            old["modifier"] if modifier is None else modifier,
                            old["projected_mm"] if projected_mm is None else projected_mm or None)
        if on_part and ann.IsDimXpert():
            if new["characteristic"] != old["characteristic"]:
                raise SolidWorksError("A frame on a part keeps its characteristic: delete it and add another.")
            self._need_datums(new)
        texts = {TEXT_ABOVE: text_above, TEXT_BELOW: text_below}
        before = {part: g.GetText(part) for part in texts}
        unit, where = self._mm_per_unit(), ann.GetPosition()
        try:
            if new != old:
                self._write_frame(g, frame, new)
            for part, text in texts.items():
                if text is not None:
                    g.SetText(part, text)
            if on_part:
                model.ForceRebuild3(False)
            if not gm.same_frame(self._read_gtol(g)[frame - 1], new, unit) or on_part and not self._still_there(ann):
                raise SolidWorksError("SolidWorks did not take the change; the frame is as it was."
                                      + (" A frame with mmc or lmc needs a size on its feature (add_part_dimension)."
                                         if on_part and new["modifier"] else ""))
            if place_mm is not None:
                self._place(ann, place_mm, on_part)
        except SolidWorksError:
            self._write_frame(g, frame, old)
            for part, text in before.items():
                if texts[part] is not None:
                    g.SetText(part, text or "")
            ann.SetPosition2(*where)
            if on_part:
                model.ForceRebuild3(False)
            raise
        model.GraphicsRedraw2()
        return {"ok": True, **self._gdt_entry(name, ann)}

    def _place(self, ann, place_mm, on_part: bool) -> None:
        if on_part:
            ann.SetPosition2(*[mm_to_m(c) for c in _point(place_mm, "place_mm")])
        else:
            if len(place_mm) != 2:
                raise SolidWorksError("place_mm on a drawing is [x, y] in sheet mm.")
            ann.SetPosition2(*self._on_paper(self._drawing()[1], *place_mm), 0)

    def delete_gdt(self, name: str) -> dict:
        """Delete a frame, datum, datum target, or 'all' of them, from a drawing sheet or part."""
        model = self._require_model()
        on_part = int(model.GetType()) == SW_DOC_PART
        before = [n for n, _ in self._all_gdt()]
        if str(name).lower() == "all":
            if not before:
                raise SolidWorksError("There is nothing to delete.")
            if on_part and self._dx_annotations():
                self._dimxpert().DeleteAllTolerances()
            for _, ann in self._all_gdt():
                self._delete_annotation(ann)
        else:
            name, ann = self._find_gdt(name)
            self._delete_annotation(ann)
        if on_part:
            model.ForceRebuild3(False)
        after = [n for n, _ in self._all_gdt()]
        if len(after) >= len(before) or str(name).lower() == "all" and after:
            raise SolidWorksError(f"SolidWorks did not delete {name if str(name).lower() != 'all' else ', '.join(after)}.")
        return {"ok": True, "deleted": name, "left": len(after)}

    def check_gdt(self) -> dict:
        """What is wrong with the tolerances of the drawing sheet or part."""
        model = self._require_model()
        on_part = int(model.GetType()) == SW_DOC_PART
        items = [self._gdt_entry(n, a) for n, a in self._all_gdt()]
        of = {k: [i for i in items if i["kind"] == k] for k in (*KINDS.values(), "dimension")}
        out = {"ok": True, "frames": len(of["frame"]), "datums": sorted({d["label"] for d in of["datum"]})}
        if on_part:
            basic = 1  # the model itself gives the true positions
            covered, total = self._covered_faces()
            out.update(sizes_and_distances=len(of["dimension"]), faces=total, faces_with_tolerance=covered)
        else:
            basic = 0
            for v in self._views(self._drawing()[1]):
                for raw in v.GetDisplayDimensions() or ():
                    dim = binding.wrap(binding.wrap(raw, self._mod.IDisplayDimension).GetDimension2(0), self._mod.IDimension)
                    basic += int(binding.wrap(dim.Tolerance, self._mod.IDimensionTolerance).Type) == TOL_BASIC
            out["basic_dimensions"] = basic
        findings = gm.gdt_findings(of["frame"], of["datum"], of["datum_target"], basic)
        if not of["frame"]:
            findings.append({"level": "note", "where": "document", "problem": "There is no tolerance frame here."})
        out["findings"] = findings
        out["clean"] = not any(f["level"] in ("error", "warning") for f in findings)
        return out

    # --- the part (DimXpert) -----------------------------------------------------------------

    def _dx(self):
        """Wrapper classes of DimXpert's own type library."""
        major = int(str(self._sw.RevisionNumber()).split(".")[0])
        try:
            module = gencache.EnsureModule(DIMXPERT_LIBRARY, 0, major, 0)
        except pythoncom.com_error:
            module = None
        if module is None:
            raise SolidWorksError("The DimXpert type library of this SolidWorks is not registered.")
        return module

    def _dimxpert(self):
        """DimXpert of the active configuration; asked for anew each time, as it goes stale when a scheme is deleted."""
        config = binding.wrap(self._model.GetActiveConfiguration(), self._mod.IConfiguration).Name
        manager = binding.wrap(self._ext().DimXpertManager(config, True), self._mod.IDimXpertManager)
        part = binding.wrap(manager.DimXpertPart, self._dx().IDimXpertPart) if manager is not None else None
        if part is None:
            raise SolidWorksError("DimXpert is not to be had for this part.")
        return part

    def _dx_annotations(self) -> list:
        return [binding.wrap(a, self._dx().IDimXpertAnnotation) for a in self._dimxpert().GetAnnotations() or ()]

    def _dx_features(self) -> list:
        return [binding.wrap(f, self._dx().IDimXpertFeature) for f in self._dimxpert().GetFeatures() or ()]

    def _dx_option(self, at_mm=None):
        option = binding.wrap(self._dimxpert().GetDimOption(), self._dx().IDimXpertDimensionOption)
        # typed arrays: with a plain list SolidWorks hangs in the insert
        option.FeatureSelectorOptions = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_I4, [ANY_FEATURE])
        if at_mm is not None:
            option.TextPosition = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [mm_to_m(c) for c in at_mm])
        return option

    def _pick_faces(self, points: list, marks=(0, 0, 0)) -> None:
        faces = [self._near("face", p, "solid") for p in points]
        self._model.ClearSelection2(True)
        for i, (face, mark) in enumerate(zip(faces, marks)):
            data = self._mark(mark)
            data.X, data.Y, data.Z = (mm_to_m(c) for c in points[i])  # a leader ends here; without it at the origin
            if not binding.wrap(face, self._mod.IEntity).Select4(i > 0, data):
                raise SolidWorksError(f"SolidWorks could not select the face at {list(points[i])}.")

    def _part_datums(self) -> dict:
        """{label: name} of the datums on the part."""
        return {binding.wrap(a.GetSpecificAnnotation(), self._mod.IDatumTag).GetLabel(): n
                for n, a in self._part_gdt() if int(a.GetType()) == DATUM_TAG}

    def _need_datums(self, spec: dict) -> None:
        there = self._part_datums()
        missing = [letter for d in spec["datums"] for letter, _ in gm.parse_datum(d) if letter not in there]
        if missing:
            raise SolidWorksError(f"The part has no datum {', '.join(missing)} (it has {', '.join(sorted(there)) or 'none'}): "
                                  "add_part_datum first.")

    def _still_there(self, ann) -> bool:
        """Whether DimXpert still counts an annotation: one it cannot use stays on the part but leaves its list."""
        return not ann.IsDimXpert() or ann.GetDimXpertName() in {a.Name for a in self._dx_annotations()}

    def _free_place(self, point_mm: list, left: float = 0.0, right: float = 0.0,
                    axis: int | None = None) -> list:
        """A place beside the part, level with the picked point, clear of the annotations there are. left, right: how
        much further out it must lie on those sides, as a frame hangs by its left end and a size by its middle.
        axis: 0 for beside the part, 1 for above or below it, None for whichever is nearer."""
        box = binding.wrap(self._model, self._mod.IPartDoc).GetPartBox(True)
        low, high = [m_to_mm(c) for c in box[:3]], [m_to_mm(c) for c in box[3:]]
        gap, line = max(0.18 * math.dist(low, high), 10.0), max(0.08 * math.dist(low, high), 14.0)
        middle = [(a + b) / 2 for a, b in zip(low, high)]
        if axis is None:
            axis = max((0, 1), key=lambda i: abs(point_mm[i] - middle[i]) / max(high[i] - low[i], 1e-6))
        far = point_mm[axis] >= middle[axis]
        place = [float(c) for c in point_mm]
        place[axis] = high[axis] + gap if far else low[axis] - gap
        if axis == 0:
            place[0] += right if far else -left
        place[2] = high[2]  # in front of the part, where the texts face
        step = line if axis == 1 and far else -line  # texts lie level: the next one goes above or below
        taken = [[m_to_mm(c) for c in a.GetPosition()] for _, a in self._part_gdt()]
        for _ in range(60):
            if all(abs(place[1] - t[1]) > 0.9 * line or abs(place[0] - t[0]) > 60 for t in taken):
                break
            place[1] += step
        return place

    def add_part_datum(self, label: str, face_mm: list, at_mm: list | None = None) -> dict:
        """A datum on a face of the part itself."""
        self._require_part()
        label, point = gm.check_label(label), _point(face_mm, "face_mm")
        there = self._part_datums()
        if label in there:
            raise SolidWorksError(f"Datum {label} is on the part already ({there[label]}).")
        before = {a.Name for a in self._dx_annotations()}
        place = _point(at_mm, "at_mm") if at_mm is not None else self._free_place(point)
        self._pick_faces([point])
        self._dimxpert().InsertDatum(self._dx_option())
        self._model.ClearSelection2(True)
        new = [a for a in self._dx_annotations() if a.Name not in before]
        if len(new) != 1:
            raise SolidWorksError(f"SolidWorks put no datum on the face at {point}: a flat or round face takes one, "
                                  "and only one.")
        ann = binding.wrap(new[0].GetDisplayEntity(), self._mod.IAnnotation)
        tag = binding.wrap(ann.GetSpecificAnnotation(), self._mod.IDatumTag)
        tag.SetLabel(label)
        ann.SetPosition2(*[mm_to_m(c) for c in place])
        self._model.ForceRebuild3(False)
        if label not in self._part_datums():
            self._delete_annotation(ann)
            raise SolidWorksError(f"SolidWorks did not take the label '{label}'.")
        self._model.GraphicsRedraw2()
        return {"ok": True, "datum": label, "name": ann.GetDimXpertName(), "at_mm": [round(m_to_mm(c), 2) for c in ann.GetPosition()]}

    def add_part_dimension(self, face_mm: list, plus: float | None = None, minus: float | None = None, fit: str = "",
                           basic: bool = False, to_face_mm: list | None = None, alike: bool = True,
                           at_mm: list | None = None) -> dict:
        """A size (hole, shaft, slot, thickness) or a distance between two faces, with its tolerance, on the part."""
        self._require_part()
        point = _point(face_mm, "face_mm")
        if sum((plus is not None, bool(fit), basic)) != 1:
            raise SolidWorksError("Give one of plus (with minus when it differs), fit ('H7') or basic=True.")
        if plus is not None and (plus < 0 or minus is None and plus == 0):
            raise SolidWorksError("plus is the upper deviation, 0 or more; minus the lower one.")
        if minus is not None and plus is None:
            raise SolidWorksError("minus goes with plus.")
        before = {a.Name for a in self._dx_annotations()}
        if at_mm is not None:
            place = _point(at_mm, "at_mm")
        elif to_face_mm is not None:  # between the two, across the distance
            other = _point(to_face_mm, "to_face_mm")
            level = max((0, 1, 2), key=lambda i: abs(other[i] - point[i])) == 0
            place = self._free_place([(a + b) / 2 for a, b in zip(point, other)], 20, 20, 1 if level else 0)
        else:
            place = self._free_place(point, 20, 20)
        dx = self._dimxpert()
        if to_face_mm is not None:
            self._pick_faces([point, _point(to_face_mm, "to_face_mm")])
            option = self._dx_option(place)
            dx.InsertBasicDimension(option) if basic else dx.InsertLocationDimension(option)
        else:
            if basic:
                raise SolidWorksError("A size is never basic; basic goes with to_face_mm.")
            if alike:
                self._pick_faces([point])
                dx.InsertPattern(self._dx_option(), PATTERN_MANUAL, True)
            self._pick_faces([point])
            self._dimxpert().InsertSizeDimension(self._dx_option(place))
        self._model.ClearSelection2(True)
        new = [a for a in self._dx_annotations() if a.Name not in before]
        if len(new) != 1 or new[0].Type >= DX_DATUM:
            raise SolidWorksError("SolidWorks made no dimension: a size needs a hole, a shaft or another feature of size, a "
                                  "distance two faces that lie parallel (or a face and a hole).")
        ann = binding.wrap(new[0].GetDisplayEntity(), self._mod.IAnnotation)
        shown = binding.wrap(ann.GetSpecificAnnotation(), self._mod.IDisplayDimension)
        dim = binding.wrap(shown.GetDimension2(0), self._mod.IDimension)
        try:
            self._set_dx_tolerance(shown, plus, minus, fit, basic)
            self._model.ForceRebuild3(False)
            entry = self._tolerance_entry(shown)
            if basic and entry.get("tolerance") != "basic" or fit and entry.get("fit") != str(fit).strip() or not self._still_there(ann):
                raise SolidWorksError("SolidWorks did not keep the tolerance.")
        except Exception:
            self._delete_annotation(ann)
            raise
        self._model.GraphicsRedraw2()
        count = re.match(r"\s*(\d+)\s*[xX]", shown.GetText(1) or "")
        out = {"ok": True, "name": ann.GetDimXpertName(), "dimension": dim.GetNameForSelection(), **entry}
        if count:
            out["times"] = int(count[1])
        return {**out, **self._unit_note()}

    def _set_dx_tolerance(self, shown, plus, minus, fit: str, basic: bool) -> None:
        dim = binding.wrap(shown.GetDimension2(0), self._mod.IDimension)
        unit, to_system, from_system = self._dimension_unit(dim)
        tol = binding.wrap(dim.Tolerance, self._mod.IDimensionTolerance)
        if basic:
            tol.Type = TOL_BASIC
            fine = int(tol.Type) == TOL_BASIC
        else:
            low = -plus if plus is not None and minus is None else -abs(float(minus or 0))
            if fit:  # DimXpert's dimensions show no fit and take no suffix: the deviations, and the zone below the size
                low, plus = (c / 1000 for c in gm.zone(from_system(dim.SystemValue), fit))
                shown.SetText(CALLOUT_BELOW, str(fit).strip())
            tol.Type = TOL_SYMMETRIC if abs(low + plus) < 1e-12 else TOL_BILATERAL
            tol.SetValues(to_system(low), to_system(plus))
            fine = abs(from_system(tol.GetMaxValue()) - plus) < 1e-6
            fine = fine and (int(tol.Type) == TOL_SYMMETRIC or abs(from_system(tol.GetMinValue()) - low) < 1e-6)
            shown.SetPrecision3(shown.GetPrimaryPrecision2(), -1, self._places(unit, low, plus), -1)
        if not fine:
            raise SolidWorksError(f"SolidWorks did not take the tolerance ({unit}).")

    def _places(self, unit: str, *values) -> int:
        """Decimals that show these deviations whole."""
        scale = self._mm_per_unit() if unit == "mm" else 1.0
        texts = [gm.value_text(abs(v), scale) for v in values]
        return max(1, *(len(t.partition(".")[2]) for t in texts))

    def add_part_gtol(self, characteristic: str, tolerance_mm: float, face_mm: list, datums: list | None = None,
                      diameter: bool = False, modifier: str = "", projected_mm: float | None = None,
                      at_mm: list | None = None) -> dict:
        """A feature control frame on a face of the part itself."""
        self._require_part()
        spec, point = gm.frame_spec(characteristic, tolerance_mm, datums, diameter, modifier, projected_mm), _point(face_mm, "face_mm")
        gm.frame_xml(spec)  # refuses what a part's frame cannot hold
        self._need_datums(spec)
        place = _point(at_mm, "at_mm") if at_mm is not None else self._free_place(point, 45)
        self._pick_faces([point])
        made = self._dimxpert().InsertGtol(gm.CHARACTERISTICS[characteristic][2])
        self._model.ClearSelection2(True)
        made = binding.wrap(made, self._dx().IDimXpertAnnotation)
        ann = binding.wrap(made.GetDisplayEntity(), self._mod.IAnnotation) if made is not None else None
        if ann is None:
            raise SolidWorksError(f"SolidWorks put no {characteristic} on the face at {point}.")
        g = binding.wrap(ann.GetSpecificAnnotation(), self._mod.IGtol)
        try:
            self._write_frame(g, 1, spec)
            g.AddFrame()  # adding a frame and taking it off makes SolidWorks draw the value; before it shows 0
            g.DeleteFrame(2)
            self._model.ForceRebuild3(False)
            read = self._read_gtol(g)
            if not self._still_there(ann):
                raise SolidWorksError(f"DimXpert does not take {gm.frame_words(spec)} on the face at {point}."
                                      + (f" {modifier} needs a size on the feature first (add_part_dimension)."
                                         if modifier in ("mmc", "lmc")
                                         else " Does the characteristic suit this kind of face?"))
            if len(read) != 1 or not gm.same_frame(read[0], spec, self._mm_per_unit()):
                raise SolidWorksError(f"SolidWorks drew {[gm.frame_words(f) for f in read]} instead of the frame asked for.")
            ann.SetPosition2(*[mm_to_m(c) for c in place])
        except Exception:
            self._delete_annotation(ann)
            raise
        self._model.GraphicsRedraw2()
        return {"ok": True, **self._gdt_entry(ann.GetDimXpertName(), ann), **self._unit_note()}

    def auto_tolerance_part(self, datum_faces_mm: list, scheme: str = "geometric", shape: str = "prismatic",
                            size_mm: float = 0.1, position_mm: float = 0.2, datum_mm: list | None = None,
                            mmc: bool = True, replace: bool = False) -> dict:
        """Let DimXpert tolerance the whole part from up to three datum faces."""
        self._require_part()
        if scheme not in SCHEMES or shape not in SHAPES:
            raise SolidWorksError(f"scheme is one of {', '.join(SCHEMES)}; shape one of {', '.join(SHAPES)}.")
        if not 1 <= len(datum_faces_mm) <= 3:
            raise SolidWorksError("datum_faces_mm takes one to three points, each on a face: primary, secondary, tertiary.")
        forms = [float(c) for c in datum_mm or [0.05, 0.1, 0.1]]
        if len(forms) != 3 or min(size_mm, position_mm, *forms) <= 0:
            raise SolidWorksError("size_mm, position_mm and the three values of datum_mm must be above 0.")
        points = [_point(p, "datum_faces_mm") for p in datum_faces_mm]
        for p in points:
            self._near("face", p, "solid")  # refuse before anything is deleted
        if self._dx_annotations():
            if not replace:
                raise SolidWorksError("The part has tolerances already: replace=True deletes them first.")
            self._dimxpert().DeleteAllTolerances()
        ext = self._ext()
        wanted = {**dict.fromkeys(FORM_PREFS, forms[0]), **dict.fromkeys(SECOND_PREFS, forms[1]),
                  **dict.fromkeys(THIRD_PREFS, forms[2]), POSITION_PREF: position_mm, PROFILE_PREF: position_mm,
                  RUNOUT_PREF: position_mm}
        kept = {k: ext.GetUserPreferenceDouble(k, 0) for k in wanted}
        kept_on = {k: ext.GetUserPreferenceToggle(k, 0) for k in AT_MMC_PREFS}
        try:
            for k, v in wanted.items():
                ext.SetUserPreferenceDouble(k, 0, mm_to_m(v))
            for k in AT_MMC_PREFS:
                ext.SetUserPreferenceToggle(k, 0, bool(mmc))
            dx = self._dimxpert()
            option = binding.wrap(dx.GetAutoDimSchemeOption(), self._dx().IDimXpertAutoDimSchemeOption)
            option.PartType, option.ToleranceType, option.PatternType = SHAPES[shape], SCHEMES[scheme], 0
            option.ScopeAllFeature = True
            self._pick_faces(points, DATUM_MARKS)
            dx.AutoDimensionScheme(option)  # answers False also when it worked
            self._model.ClearSelection2(True)
        finally:
            for k, v in kept.items():
                ext.SetUserPreferenceDouble(k, 0, v)
            for k, v in kept_on.items():
                ext.SetUserPreferenceToggle(k, 0, v)
        made = self._dx_annotations()
        if not made:
            raise SolidWorksError("DimXpert found nothing to tolerance from these datum faces"
                                  + (": a turned part starts from a round face." if shape == "turned" else "."))
        for item in made:
            if item.Type < DX_DATUM:
                ann = binding.wrap(item.GetDisplayEntity(), self._mod.IAnnotation)
                shown = binding.wrap(ann.GetSpecificAnnotation(), self._mod.IDisplayDimension)
                dim = binding.wrap(shown.GetDimension2(0), self._mod.IDimension)
                tol = binding.wrap(dim.Tolerance, self._mod.IDimensionTolerance)
                if self._dimension_unit(dim)[0] == "mm" and int(tol.Type) != TOL_BASIC:
                    self._set_dx_tolerance(shown, size_mm, None, "", False)
            elif item.Type > DX_FRAMES:  # DimXpert rounds its values to the decimals the document shows
                ann = binding.wrap(item.GetDisplayEntity(), self._mod.IAnnotation)
                g = binding.wrap(ann.GetSpecificAnnotation(), self._mod.IGtol)
                for i, spec in enumerate(self._read_gtol(g), 1):
                    group = gm.CHARACTERISTICS.get(spec["characteristic"], ("", "", 0))[1]
                    value = forms[0] if group == "form" else forms[min(len(spec["datums"]), 2)] if group == "orientation" else position_mm
                    if group and spec["tolerance_mm"] != value:
                        self._write_frame(g, i, {**spec, "tolerance_mm": value})
        self._model.ForceRebuild3(False)
        self._model.GraphicsRedraw2()
        items = [self._gdt_entry(n, a) for n, a in self._part_gdt()]
        covered, total = self._covered_faces()
        return {"ok": True, "scheme": scheme, "datums": sorted({i["label"] for i in items if i["kind"] == "datum"}),
                "frames": {i["name"]: i["reads"][0] for i in items if i["kind"] == "frame" and i["reads"]},
                "sizes": [i["name"] for i in items if i["kind"] == "dimension"], "faces": total, "faces_with_tolerance": covered,
                **self._unit_note()}

    def _covered_faces(self) -> tuple:
        """(faces some tolerance speaks of, all faces) of the part."""
        total = sum(b.GetFaceCount() for b in self._all_bodies("solid"))
        spoken = set()

        def take(feature):
            for raw in feature.GetFaces() or ():
                face = binding.wrap(raw, self._mod.IFace2)
                box = face.GetBox()
                spoken.add((*(round(c, 7) for c in box), round(face.GetArea(), 10)))

        for feature in self._dx_features():
            if feature.GetAppliedAnnotationCount():
                take(feature)
                for raw in feature.GetAppliedFeatures() or ():
                    take(binding.wrap(raw, self._dx().IDimXpertFeature))
        return min(len(spoken), total), total

    def insert_part_tolerances(self, view: str | None = None) -> dict:
        """Bring the tolerances given on the part into the views of its drawing."""
        model, dwg = self._drawing()
        views = [self._view(dwg, view)] if view else self._views(dwg)

        for v in views:
            source = binding.wrap(v.ReferencedDocument, self._mod.IModelDoc2)
            if source is None:
                continue
            ext = binding.wrap(source.Extension, self._mod.IModelDocExtension)
            scale = MM_PER_UNIT.get(ext.GetUserPreferenceInteger(LINEAR_UNIT, 0), 1.0)
            if abs(scale - self._mm_per_unit()) > 1e-9:  # a frame's numbers are text and come over as they stand
                raise SolidWorksError(f"'{source.GetTitle()}' counts in another unit than the drawing, and its frames would show "
                                      "those numbers: activate the part, set_units('mmgs') and save, then come back.")

        def there():
            return {(v.GetName2(), a.GetName(), int(a.GetType())): a for v in views
                    for a in (binding.wrap(raw, self._mod.IAnnotation) for raw in v.GetAnnotations() or ())}

        before = there()
        for v in views:
            v.ImportAnnotations(False, False, True, False, False)
        model.ForceRebuild3(False)
        new = {k: a for k, a in there().items() if k not in before}
        if not new:
            raise SolidWorksError("Nothing came in: the part has no tolerances of its own (add_part_gtol, auto_tolerance_part), "
                                  "none that faces these views (front, top, right... of the model), or they are here already.")
        sheet = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet).GetProperties2()
        added, moved = {}, 0
        for (name, _, _), ann in new.items():
            added[name] = added.get(name, 0) + 1
            x, y = ann.GetPosition()[:2]
            edge = mm_to_m(MARGIN_MM)
            at = min(max(x, 2 * edge), sheet[5] - 4 * edge), min(max(y, edge), sheet[6] - edge)
            if math.dist(at, (x, y)) > 1e-6:
                ann.SetPosition2(*at, 0)
                moved += 1
        model.GraphicsRedraw2()
        out = {"ok": True, "added": len(new), "views": added,
               "note": "They lie as on the part; move_dimension and edit_gtol(place_mm) tidy them up."}
        if moved:
            out["moved_onto_the_sheet"] = moved
        return out
