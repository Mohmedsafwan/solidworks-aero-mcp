"""Batch 3: assembly tools, weldment frames, more drawing items, aero analysis.

Mixin for AeroSession; same conventions (mm, degrees, active document).
"""

import csv
import math
import os

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

SW_DOC_PART, SW_DOC_ASSEMBLY, SW_DOC_DRAWING = 1, 2, 3
SW_BODY_SOLID = 0
SWBODYINTERSECT = 15901
SW_SAVE_SILENT, SW_SAVE_CURRENT = 1, 0
PROFILE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profiles")
GTOL_SYMBOLS = {"position": "<IGTOL-POSI>", "flatness": "<IGTOL-FLAT>", "perpendicularity": "<IGTOL-PERP>",
                "parallelism": "<IGTOL-PARL>", "concentricity": "<IGTOL-CONC>", "circularity": "<IGTOL-CIRC>",
                "cylindricity": "<IGTOL-CYL>", "straightness": "<IGTOL-STRA>", "angularity": "<IGTOL-ANGL>",
                "profile_surface": "<IGTOL-SPRO>", "profile_line": "<IGTOL-LPRO>", "runout": "<IGTOL-CRUN>",
                "total_runout": "<IGTOL-TRUN>", "symmetry": "<IGTOL-SYMM>"}


def _dispatches(objs):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH,
                                   [getattr(o, "_oleobj_", o) for o in objs])


def mac_geometry(root_chord_mm: float, tip_chord_mm: float, semi_span_mm: float, sweep_le_deg: float = 0.0,
                 dihedral_deg: float = 0.0) -> dict:
    """Trapezoidal wing panel: MAC length and where it sits, areas, aspect ratio (both sides)."""
    cr, ct, b2 = root_chord_mm, tip_chord_mm, semi_span_mm
    if cr <= 0 or ct < 0 or b2 <= 0:
        raise SolidWorksError("Chords and semi-span must be positive.")
    lam = ct / cr
    mac = 2 / 3 * cr * (1 + lam + lam**2) / (1 + lam)
    y_mac = b2 / 3 * (1 + 2 * lam) / (1 + lam)
    x_le_mac = y_mac * math.tan(math.radians(sweep_le_deg))
    area_total = (cr + ct) * b2  # both sides
    return {"mac_mm": round(mac, 4), "mac_spanwise_station_mm": round(y_mac, 4),
            "mac_le_x_mm": round(x_le_mac, 4), "mac_quarter_chord_x_mm": round(x_le_mac + 0.25 * mac, 4),
            "mac_le_height_mm": round(y_mac * math.tan(math.radians(dihedral_deg)), 4),
            "taper_ratio": round(lam, 4), "wing_area_both_sides_mm2": round(area_total, 3),
            "aspect_ratio": round((2 * b2) ** 2 / area_total, 4)}


class Batch3:
    # --- assembly --------------------------------------------------------------

    def _comp_local_to_asm(self, comp, p_m):
        d = self._transform_data(comp)
        return [sum(d[3 * j + i] * p_m[j] for j in range(3)) + d[9 + i] for i in range(3)]

    def _any_plane(self, plane: str):
        """front/top/right (first three planes, any document type) or a plane by name."""
        planes = [f for f in self._iter_features() if f.GetTypeName2() == "RefPlane"]
        key = str(plane).lower()
        std = {"front": 0, "top": 1, "right": 2}
        if key in std and len(planes) > std[key]:
            return planes[std[key]]
        for f in planes:
            if f.Name.lower() == key:
                return f
        raise SolidWorksError(f"No plane '{plane}'. Planes: {', '.join(f.Name for f in planes)}.")

    def pattern_components(self, component: str, count: int, step_mm: list | None = None,
                           axis: str | None = None, axis_point_mm: list = (0, 0, 0),
                           angle_step_deg: float = 0.0) -> dict:
        """Copies of a component: linear (step_mm [dx, dy, dz] per copy) or circular
        (about the assembly axis 'x'/'y'/'z' through axis_point_mm, angle_step_deg
        apart). Copies are independent fixed instances (count includes the original)."""
        asm = self._require_assembly()
        comp = self._component_by_name(asm, component)
        path = comp.GetPathName()
        base = self._placement(comp)
        p0 = base["position_mm"]
        r0 = base["rotation_deg"]
        made = []
        for k in range(1, int(count)):
            if step_mm is not None:
                pos = [p0[i] + k * step_mm[i] for i in range(3)]
                rot = list(r0)
            elif axis in ("x", "y", "z"):
                a = math.radians(angle_step_deg * k)
                c, s = math.cos(a), math.sin(a)
                rel = [p0[i] - axis_point_mm[i] for i in range(3)]
                i1, i2 = {"x": (1, 2), "y": (2, 0), "z": (0, 1)}[axis]
                new = list(rel)
                new[i1] = rel[i1] * c - rel[i2] * s
                new[i2] = rel[i1] * s + rel[i2] * c
                pos = [new[i] + axis_point_mm[i] for i in range(3)]
                rot = list(r0)
                rot["xyz".index(axis)] += angle_step_deg * k
            else:
                raise SolidWorksError("Give step_mm for a linear pattern or axis + angle_step_deg for a circular one.")
            ins = self.insert_component(path, pos[0], pos[1], pos[2], fixed=True)
            name = ins["component"]["name"]
            if any(rot):
                self.set_component_transform(name, pos[0], pos[1], pos[2], *rot)
            made.append(name)
        return {"ok": True, "seed": comp.Name2, "copies": made}

    def mirror_component(self, component: str, plane: str = "right", opposite_hand: bool = False,
                         suffix: str = "_mirror") -> dict:
        """Mirror a component about an assembly plane (front/top/right or by name).
        opposite_hand=False: another instance of the same part, turned to sit where the
        mirror would (right for symmetric parts: pins, brackets). opposite_hand=True: a
        new left-hand part file '<name><suffix>.sldprt' next to the original, a true
        mirror image (needed for wings, tails and anything cambered or swept)."""
        asm = self._require_assembly()
        model = self._model
        comp = self._component_by_name(asm, component)
        ref = self._any_plane(plane)
        before = {c.Name2 for c in self._components(asm)}
        if opposite_hand:
            folder = os.path.dirname(comp.GetPathName())
            all_opts = 1 | 2 | 4 | 8 | 16 | 32 | 64 | 128 | 256 | 512 | 1024 | 2048 | 32768
            res = asm.MirrorComponents3(ref, None, None, False, _dispatches([comp]), False, None, 1, suffix, folder,
                                        all_opts, False, False, False)
        else:
            res = asm.MirrorComponents3(ref, _dispatches([comp]), win32com.client.VARIANT(
                pythoncom.VT_ARRAY | pythoncom.VT_I4, [1]), False, None, False, None, 0, "", "", 0, False, False, False)
        model.ForceRebuild3(False)
        new = [c for c in self._components(asm) if c.Name2 not in before]
        if not new:
            raise SolidWorksError(f"SolidWorks could not mirror '{component}' (result {res}).")
        if opposite_hand:  # SolidWorks leaves the new left-hand part without the material
            for c in new:
                self._copy_material(comp.GetModelDoc2(), c.GetModelDoc2())
            model.ForceRebuild3(False)
        return {"ok": True, "opposite_hand": opposite_hand, "mirrored": [self._component_entry(c) for c in new]}

    def _copy_material(self, src, dst) -> None:
        src_part = binding.wrap(src, self._mod.IPartDoc)
        dst_part = binding.wrap(dst, self._mod.IPartDoc)
        if src_part is None or dst_part is None:
            return
        got = src_part.GetMaterialPropertyName2("")
        name, db = (got[0], got[1]) if isinstance(got, (list, tuple)) else (got, "")
        if not name:
            return
        dens = lambda d: binding.wrap(d.Extension, self._mod.IModelDocExtension).CreateMassProperty().Density
        want = dens(src)
        dst_part.SetMaterialPropertyName2("", db or "", name)
        if abs(dens(dst) - want) > 0.01 * want:  # a material made by set_material(density_kg_m3=...)
            self._assign_own_material(dst_part, name, want)
        binding.wrap(dst, self._mod.IModelDoc2).Save3(1, 0, 0)

    def explode(self, steps: list, name: str = "Exploded", replace: bool = True) -> dict:
        """An exploded view of the active assembly. steps: [{"components": [names],
        "direction": "x"|"y"|"z"|"-x"..., "distance_mm": 50}], in assembly axes.
        Each step is checked: only its components move, by exactly that vector.
        Collapse or show it from the ConfigurationManager in SolidWorks."""
        asm = self._require_assembly()
        model = self._model
        cfg = binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration)
        self._collapse(asm, cfg)
        home = self._positions(asm)
        if replace:  # clear the configuration's old explode steps (deleting the view by name is ignored)
            self._clear_explode_steps(cfg)
        asm.CreateExplodedView()
        # SolidWorks 2025 starts a new view with an automatic 'Chain' step that spreads every part
        # along one axis: remove it, then check every part is back where the model has it
        self._clear_explode_steps(cfg)
        off = {n: max(abs(a - b) for a, b in zip(p, home[n])) for n, p in self._positions(asm).items() if n in home}
        if any(d > 0.5 for d in off.values()):
            raise SolidWorksError(f"The new exploded view moved parts by itself: {off}.")
        out = []
        for i, st in enumerate(steps, 1):
            direction = str(st.get("direction", "z")).lower().strip()
            if direction.lstrip("+-") not in ("x", "y", "z"):
                raise SolidWorksError(f"Step {i}: direction must be x, y, z, -x, -y or -z (got '{direction}').")
            axis = "xyz".index(direction[-1])
            rev = direction.startswith("-")
            dist = float(st.get("distance_mm", 50))
            before = self._positions(asm)
            model.ClearSelection2(True)
            for n in st["components"]:
                if not self._component_by_name(asm, n).Select4(True, self._mark(1), False):
                    raise SolidWorksError(f"Could not select '{n}'.")
            # ExplDirIndex 0/1/2 = assembly x/y/z; selecting a plane as the direction moves the wrong parts
            res = cfg.AddExplodeStep2(mm_to_m(dist), axis, rev, 0.0, 0, False, False, False)
            model.ClearSelection2(True)
            step = res[0] if isinstance(res, tuple) else res
            if step is None:
                raise SolidWorksError(f"SolidWorks refused explode step {i}.")
            after = self._positions(asm)
            want = [0.0, 0.0, 0.0]
            want[axis] = -dist if rev else dist
            moved = {n: [round(after[n][k] - before[n][k], 3) for k in range(3)] for n in after}
            wrong = {n: d for n, d in moved.items()
                     if max(abs(d[k] - (want[k] if n in st["components"] else 0.0)) for k in range(3)) > 0.5}
            if wrong:
                raise SolidWorksError(f"Explode step {i} moved parts wrongly: {wrong} (wanted {want} for "
                                      f"{st['components']}).")
            out.append({"step": i, "components": st["components"], "moved_mm": want})
        return {"ok": True, "steps": out, "configuration": cfg.Name,
                "views": list(asm.GetExplodedViewNames2(cfg.Name) or ())}

    def _clear_explode_steps(self, cfg) -> None:
        for k in range(cfg.GetNumberOfExplodeSteps() - 1, -1, -1):
            st = cfg.GetExplodeStep(k)
            if st is not None:
                cfg.DeleteExplodeStep(binding.wrap(st, self._mod.IExplodeStep).Name)
        if cfg.GetNumberOfExplodeSteps():
            raise SolidWorksError(f"Could not clear the explode steps ({cfg.GetNumberOfExplodeSteps()} left).")

    def _positions(self, asm) -> dict:
        return {c.Name2: [m_to_mm(v) for v in self._transform_data(c)[9:12]] for c in self._components(asm)}

    def _collapse(self, asm, cfg) -> str | None:
        """Collapse a shown exploded view: component transforms carry the explode offsets."""
        if not self._model.IsExploded():  # IModelDoc2, not IAssemblyDoc
            return None
        for v in asm.GetExplodedViewNames2(cfg.Name) or ():
            asm.ShowExploded2(False, v)
            return v
        return None

    def _mass_entry(self, doc, config=""):
        ext = binding.wrap(doc.Extension, self._mod.IModelDocExtension)
        mp = binding.wrap(ext.CreateMassProperty(), self._mod.IMassProperty)
        mp.UseSystemUnits = True
        return mp

    def mass_report(self, mac: dict | None = None) -> dict:
        """Weight and balance of the active assembly (or part): every component's
        mass and CG in assembly axes, total mass, CG and inertia. mac (optional):
        {"le_x_mm": x of the MAC leading edge, "mac_mm": length, "axis": "x"} adds
        CG position as % MAC."""
        model = self._require_part_or_assembly()
        mp = self._mass_entry(model)
        cg = [m_to_mm(c) for c in mp.CenterOfMass]
        moi = mp.GetMomentOfInertia(0) or ()  # about the CG, output-aligned axes
        rows = []
        collapsed = None
        if int(model.GetType()) == SW_DOC_ASSEMBLY:
            asm = binding.wrap(model, self._mod.IAssemblyDoc)
            collapsed = self._collapse(asm, binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration))
            for c in asm.GetComponents(False) or ():
                comp = binding.wrap(c, self._mod.IComponent2)
                if comp.IsSuppressed():
                    continue
                doc = binding.wrap(comp.GetModelDoc2(), self._mod.IModelDoc2)
                if doc is None or int(doc.GetType()) != SW_DOC_PART:
                    continue
                cmp = self._mass_entry(doc)
                local = list(cmp.CenterOfMass)
                g = self._comp_local_to_asm(comp, local)
                rows.append({"component": comp.Name2, "mass_kg": round(cmp.Mass, 6),
                             "cg_mm": [round(m_to_mm(v), 3) for v in g]})
        out = {"ok": True, "total_mass_kg": round(mp.Mass, 6), "cg_mm": [round(v, 3) for v in cg],
               "inertia_about_cg_kg_m2": [round(v, 8) for v in moi][:9], "components": rows}
        if collapsed:
            out["collapsed_exploded_view"] = collapsed
        if rows:
            m_sum = sum(r["mass_kg"] for r in rows)
            out["components_mass_sum_kg"] = round(m_sum, 6)
        if mac:
            ax = "xyz".index(mac.get("axis", "x"))
            out["cg_percent_mac"] = round((cg[ax] - mac["le_x_mm"]) / mac["mac_mm"] * 100, 3)
        return out

    def pack_and_go(self, folder: str, prefix: str = "", suffix: str = "") -> dict:
        """Copy the active (saved) assembly or part and every file it references
        into one folder, renamed with a prefix/suffix, with the copies pointing at
        each other (SolidWorks' own Pack and Go call is broken in the API here).
        A drawing with the same name next to a file is copied too."""
        import shutil
        model = self._require_part_or_assembly()
        top = model.GetPathName()
        if not top:
            raise SolidWorksError("Save the document first.")
        if model.GetSaveFlag():
            raise SolidWorksError("The document has unsaved changes: save it first.")
        sw = self._ensure()
        deps = list(sw.GetDocumentDependencies2(top, True, True, False) or ())
        paths = [top] + [deps[i + 1] for i in range(0, len(deps) - 1, 2)]
        folder = os.path.abspath(folder)
        os.makedirs(folder, exist_ok=True)
        mapping = {}
        for p in dict.fromkeys(paths):
            stem, ext = os.path.splitext(os.path.basename(p))
            mapping[p] = os.path.join(folder, f"{prefix}{stem}{suffix}{ext}")
            dwg = os.path.splitext(p)[0] + ".slddrw"
            if os.path.isfile(dwg):
                mapping[dwg] = os.path.join(folder, f"{prefix}{stem}{suffix}.slddrw")
        missing = [p for p in mapping if not os.path.isfile(p)]
        if missing:
            raise SolidWorksError(f"Referenced files not found: {missing}")
        for src, dst in mapping.items():
            shutil.copy2(src, dst)
        fixed = 0
        for src, dst in mapping.items():
            if True:  # assemblies, drawings and derived/mirrored parts all hold references
                for old, new in mapping.items():
                    if old != src and sw.ReplaceReferencedDocument(dst, old, new):
                        fixed += 1
        new_top = mapping[top]
        nd = list(sw.GetDocumentDependencies2(new_top, True, True, False) or ())
        outside = [nd[i + 1] for i in range(0, len(nd) - 1, 2)
                   if os.path.dirname(os.path.abspath(nd[i + 1])).lower() != folder.lower()]
        return {"ok": not outside, "folder": folder, "files": sorted(os.path.basename(v) for v in mapping.values()),
                "references_updated": fixed, "still_pointing_outside": outside}

    # --- weldments ------------------------------------------------------------

    def make_weldment_profile(self, kind: str, size_mm: list, name: str | None = None) -> dict:
        """A weldment profile (.sldlfp) for add_structural_member, since no profile
        library is installed. kind and size_mm: round_tube [OD, wall],
        square_tube [side, wall], rect_tube [w, h, wall], round_bar [D],
        flat_bar [w, t], angle [w, h, t]. Saved in the project's profiles folder."""
        sw = self._ensure()
        kinds = {"round_tube": 2, "square_tube": 2, "rect_tube": 3, "round_bar": 1, "flat_bar": 2, "angle": 3}
        if kind not in kinds or len(size_mm) != kinds[kind]:
            raise SolidWorksError(f"kind must be one of {', '.join(kinds)} with sizes {kinds}.")
        name = name or f"{kind}_{'x'.join(f'{v:g}' for v in size_mm)}"
        path = os.path.join(PROFILE_DIR, f"{name}.sldlfp")
        if os.path.isfile(path):
            return {"ok": True, "profile": path, "existing": True}
        os.makedirs(PROFILE_DIR, exist_ok=True)
        previous = self._model
        self.new_part()
        try:
            model = self._require_model()
            front = self._default_plane("front")
            model.ClearSelection2(True)
            front.Select2(False, 0)
            sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
            sk.InsertSketch(True)
            sk.AddToDB = True
            m = mm_to_m
            s = size_mm
            if kind in ("round_tube", "round_bar"):
                sk.CreateCircleByRadius(0, 0, 0, m(s[0] / 2))
                if kind == "round_tube":
                    sk.CreateCircleByRadius(0, 0, 0, m(s[0] / 2 - s[1]))
            elif kind in ("square_tube", "rect_tube"):
                w, h, t = (s[0], s[0], s[1]) if kind == "square_tube" else s
                sk.CreateCenterRectangle(0, 0, 0, m(w / 2), m(h / 2), 0)
                sk.CreateCenterRectangle(0, 0, 0, m(w / 2 - t), m(h / 2 - t), 0)
            elif kind == "flat_bar":
                sk.CreateCenterRectangle(0, 0, 0, m(s[0] / 2), m(s[1] / 2), 0)
            else:  # angle, corner at the origin
                w, h, t = s
                pts = [(0, 0), (w, 0), (w, t), (t, t), (t, h), (0, h), (0, 0)]
                for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                    sk.CreateLine(m(x1), m(y1), 0, m(x2), m(y2), 0)
            sk.AddToDB = False
            sk.InsertSketch(True)
            self._write_via_saveas3(path)
        finally:
            self._sw.CloseDoc(self._model.GetTitle())
            self._model = previous
        return {"ok": True, "profile": path, "kind": kind, "size_mm": size_mm}

    def add_structural_member(self, sketch: str, profile: str, name: str | None = None) -> dict:
        """Weldment members along every segment of a sketch (2D or 3D, e.g. from
        add_3d_sketch polylines): profile is a .sldlfp path (make_weldment_profile).
        Corners are trimmed by SolidWorks' default end treatment."""
        model = self._require_model()
        self._require_part()
        if not os.path.isfile(profile):
            raise SolidWorksError(f"No profile file {profile}: make one with make_weldment_profile.")
        feat = self._history_feature(sketch)
        sk = binding.wrap(feat.GetSpecificFeature2(), self._mod.ISketch)
        segs = [s for s in (sk.GetSketchSegments() or ())
                if not binding.wrap(s, self._mod.ISketchSegment).ConstructionGeometry]
        if not segs:
            raise SolidWorksError(f"Sketch '{sketch}' has no segments.")
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        if not any(f.GetTypeName2() == "WeldmentFeature" for f in self._iter_features()):
            fm.InsertWeldmentFeature()
        group = binding.wrap(fm.CreateStructuralMemberGroup(), self._mod.IStructuralMemberGroup)
        group.Segments = _dispatches(segs)
        group.ApplyCornerTreatment = True
        group.CornerTreatmentType = 1  # end miter
        before = self._feature_names()
        res = fm.InsertStructuralWeldment5(profile, 1, True, _dispatches([group]), "")  # a config name fails
        model.ClearSelection2(True)
        feat = binding.wrap(res, self._mod.IFeature) if res is not None else self._take_new(before, "structural member", None)
        r = self._finish_feature(feat, name or "Member")
        r["members"] = len(segs)
        r["bodies"] = len(binding.wrap(model, self._mod.IPartDoc).GetBodies2(SW_BODY_SOLID, False) or ())
        return r

    def _tube_end_faces(self):
        part = binding.wrap(self._model, self._mod.IPartDoc)
        out = []
        for b in part.GetBodies2(SW_BODY_SOLID, False) or ():
            for f in binding.wrap(b, self._mod.IBody2).GetFaces() or ():
                f = binding.wrap(f, self._mod.IFace2)
                surf = binding.wrap(f.GetSurface(), self._mod.ISurface)
                if surf.IsPlane() and f.GetLoopCount() >= 2:
                    out.append(f)
        # faces that touch another member (mitred corners) come in coincident pairs: drop them
        boxes = [tuple(round(v, 7) for v in f.GetBox()) for f in out]
        return [f for f, b in zip(out, boxes) if boxes.count(b) == 1]

    def add_end_caps(self, thickness_mm: float, inset_mm: float = 0.0, name: str = "EndCaps") -> dict:
        """Close every open tube end (planar ring faces) with an end cap plate."""
        model = self._require_model()
        self._require_part()
        faces = self._tube_end_faces()
        if not faces:
            raise SolidWorksError("No open tube ends found.")
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        before = self._feature_names()
        res = fm.InsertEndCapFeature2(mm_to_m(thickness_mm), bool(inset_mm), False, mm_to_m(inset_mm), 0.5, 0.0,
                                      _dispatches(faces))
        model.ClearSelection2(True)
        feat = binding.wrap(res, self._mod.IFeature) if res is not None else self._take_new(before, "end cap", None)
        r = self._finish_feature(feat, name)
        r["ends_capped"] = len(faces)
        return r

    def cut_list(self, path: str | None = None) -> dict:
        """The weldment cut list: one row per group of identical members with
        quantity and length (longest body extent), optionally written to CSV."""
        model = self._require_model()
        self._require_part()
        rows = []
        for f in self._iter_features():
            if f.GetTypeName2() == "SolidBodyFolder":
                binding.wrap(f.GetSpecificFeature2(), self._mod.IBodyFolder).UpdateCutList()
        for f in self._iter_features():
            if f.GetTypeName2() != "CutListFolder":
                continue
            folder = binding.wrap(f.GetSpecificFeature2(), self._mod.IBodyFolder)
            bodies = [binding.wrap(b, self._mod.IBody2) for b in (folder.GetBodies() or ())]
            if not bodies:
                continue
            lengths = []
            for b in bodies:
                box = self._body_box(b)["size_mm"]
                lengths.append(max(box))
            pm = binding.wrap(f.CustomPropertyManager, self._mod.ICustomPropertyManager)
            names = pm.GetNames() or ()
            desc = pm.Get6("Description", False)[2] if "Description" in names else ""
            rows.append({"item": f.Name, "qty": len(bodies), "description": desc,
                         "length_mm": round(max(lengths), 3), "total_length_mm": round(sum(lengths), 3)})
        out = {"ok": True, "rows": rows, "total_length_mm": round(sum(r["total_length_mm"] for r in rows), 3)}
        if path:
            abs_path = os.path.abspath(path)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["item", "qty", "description", "length_mm", "total_length_mm"])
                w.writeheader()
                w.writerows(rows)
            out["path"] = abs_path
        return out

    # --- drawing items --------------------------------------------------------

    def _sheet_xy(self, view: str, model_point_mm: list) -> tuple:
        """Where a model point (mm) lands on the sheet (mm) in a drawing view."""
        _, dwg = self._drawing()
        v = self._view(dwg, view)
        xf = binding.wrap(v.ModelToViewTransform, self._mod.IMathTransform)
        mu = binding.wrap(self._ensure().GetMathUtility(), self._mod.IMathUtility)
        pt = binding.wrap(mu.CreatePoint(win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8,
                                                                 [mm_to_m(c) for c in model_point_mm])),
                          self._mod.IMathPoint)
        out = binding.wrap(pt.MultiplyTransform(xf), self._mod.IMathPoint).ArrayData
        return m_to_mm(out[0]), m_to_mm(out[1])

    def _pick_xy(self, at_mm, view, model_point_mm) -> tuple:
        if model_point_mm is not None:
            if not view:
                raise SolidWorksError("Give view together with model_point_mm.")
            return self._sheet_xy(view, model_point_mm)
        if at_mm is None:
            raise SolidWorksError("Give at_mm (sheet point) or view + model_point_mm (a point on the edge in part mm).")
        return float(at_mm[0]), float(at_mm[1])

    def _select_on_sheet(self, x_mm: float, y_mm: float, kind: str = "EDGE", append=False, mark=0) -> None:
        ext = binding.wrap(self._model.Extension, self._mod.IModelDocExtension)
        if not ext.SelectByID2("", kind, mm_to_m(x_mm), mm_to_m(y_mm), 0.0, append, mark, None, 0):
            raise SolidWorksError(f"Nothing of type {kind} at ({x_mm}, {y_mm}) mm on the sheet: pick a point on a "
                                  "visible edge of a view (list_drawing_views gives view outlines).")

    # Edge picks: view + model_point_mm (a point ON the edge, in part mm: easiest)
    # or at_mm (a sheet point in mm).

    def add_auxiliary_view(self, x_mm: float, y_mm: float, view: str | None = None,
                           model_point_mm: list | None = None, at_mm: list | None = None,
                           label: str = "C") -> dict:
        """A view looking square-on to an inclined straight edge, placed at (x, y) sheet mm."""
        model, dwg = self._drawing()
        ex, ey = self._pick_xy(at_mm, view, model_point_mm)
        model.ClearSelection2(True)
        self._select_on_sheet(ex, ey)
        v = binding.wrap(dwg.CreateAuxiliaryViewAt2(mm_to_m(x_mm), mm_to_m(y_mm), 0.0, False, label, True, False),
                         self._mod.IView)
        model.ClearSelection2(True)
        if v is None:
            raise SolidWorksError("SolidWorks could not create the auxiliary view (is the picked item a straight edge?).")
        return {"ok": True, "view": self._view_entry(v)}

    def crop_view(self, view: str, corner1_mm: list, corner2_mm: list, in_model: bool = True) -> dict:
        """Crop a view to a rectangle. Corners are part points in mm (in_model, the
        default: e.g. [0, 0, 10] and [50, 30, 10] keep that region) or sheet mm."""
        model, dwg = self._drawing()
        v = self._view(dwg, view)
        corners = [self._sheet_xy(view, c) if in_model else (c[0], c[1]) for c in (corner1_mm, corner2_mm)]
        dwg.ActivateView(v.GetName2())
        vsk = binding.wrap(v.GetSketch(), self._mod.ISketch)
        # a view's own sketch is the sheet shifted to the view's position: sheet point x ModelToSketchTransform
        to_sketch = binding.wrap(vsk.ModelToSketchTransform, self._mod.IMathTransform)
        mu = binding.wrap(self._ensure().GetMathUtility(), self._mod.IMathUtility)
        local = []
        for x, y in corners:
            pt = binding.wrap(mu.CreatePoint(win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8,
                                                                     [mm_to_m(x), mm_to_m(y), 0.0])), self._mod.IMathPoint)
            local.append(list(binding.wrap(pt.MultiplyTransform(to_sketch), self._mod.IMathPoint).ArrayData)[:2])
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        segs = sk.CreateCornerRectangle(local[0][0], local[0][1], 0, local[1][0], local[1][1], 0)
        model.ClearSelection2(True)
        for sg in segs or ():
            binding.wrap(sg, self._mod.ISketchSegment).Select4(True, None)
        ok = v.Crop()
        model.ClearSelection2(True)
        after = self._view(dwg, view)
        if not ok or not after.IsCropped():
            raise SolidWorksError("SolidWorks could not crop the view.")
        return {"ok": True, "view": self._view_entry(after)}

    def add_datum(self, label: str, view: str | None = None, model_point_mm: list | None = None,
                  at_mm: list | None = None, x_mm: float | None = None, y_mm: float | None = None) -> dict:
        """A datum feature symbol (A, B, C...) on an edge; (x, y) moves the symbol."""
        model, _ = self._drawing()
        ex, ey = self._pick_xy(at_mm, view, model_point_mm)
        model.ClearSelection2(True)
        self._select_on_sheet(ex, ey)
        tag = binding.wrap(model.InsertDatumTag2(), self._mod.IDatumTag)
        model.ClearSelection2(True)
        if tag is None:
            raise SolidWorksError("SolidWorks could not insert the datum symbol.")
        tag.SetLabel(label)
        if x_mm is not None and y_mm is not None:
            binding.wrap(tag.GetAnnotation(), self._mod.IAnnotation).SetPosition2(mm_to_m(x_mm), mm_to_m(y_mm), 0)
        return {"ok": True, "datum": label, "edge_at_mm": [round(ex, 2), round(ey, 2)]}

    def add_gtol(self, characteristic: str, tolerance_mm: float, x_mm: float, y_mm: float,
                 datums: list | None = None, diameter: bool = False, view: str | None = None,
                 model_point_mm: list | None = None, at_mm: list | None = None) -> dict:
        """A geometric tolerance frame (position, flatness, perpendicularity, ...)
        with up to 3 datums, placed at (x, y) sheet mm, with a leader to an edge if one is given."""
        model, _ = self._drawing()
        if characteristic not in GTOL_SYMBOLS:
            raise SolidWorksError(f"characteristic must be one of {', '.join(GTOL_SYMBOLS)}.")
        model.ClearSelection2(True)
        if model_point_mm is not None or at_mm is not None:
            self._select_on_sheet(*self._pick_xy(at_mm, view, model_point_mm))
        g = binding.wrap(model.InsertGtol(), self._mod.IGtol)
        model.ClearSelection2(True)
        if g is None:
            raise SolidWorksError("SolidWorks could not insert the tolerance frame.")
        d = (list(datums or []) + ["", "", ""])[:3]
        g.SetFrameSymbols2(1, GTOL_SYMBOLS[characteristic], diameter, "", False, "", "", "", "")
        g.SetFrameValues2(1, f"{tolerance_mm:g}", "", *d)
        binding.wrap(g.GetAnnotation(), self._mod.IAnnotation).SetPosition2(mm_to_m(x_mm), mm_to_m(y_mm), 0)
        model.GraphicsRedraw2()
        return {"ok": True, "gtol": characteristic, "tolerance_mm": tolerance_mm, "datums": [x for x in d if x]}

    def add_surface_finish(self, roughness: str, view: str | None = None, model_point_mm: list | None = None,
                           at_mm: list | None = None, machining_required: bool = True) -> dict:
        """A surface finish symbol (roughness text such as 'Ra 1.6') on an edge."""
        model, _ = self._drawing()
        ex, ey = self._pick_xy(at_mm, view, model_point_mm)
        model.ClearSelection2(True)
        self._select_on_sheet(ex, ey)
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        sym = ext.InsertSurfaceFinishSymbol3(1 if machining_required else 0, 0, mm_to_m(ex), mm_to_m(ey), 0,
                                             0, 0, "", "", "", "", roughness, "", "")
        model.ClearSelection2(True)
        if not sym:
            raise SolidWorksError("SolidWorks could not insert the surface finish symbol.")
        return {"ok": True, "roughness": roughness}

    def add_hole_callout(self, x_mm: float, y_mm: float, view: str | None = None,
                         model_point_mm: list | None = None, at_mm: list | None = None) -> dict:
        """A hole callout for the hole whose circular edge passes the picked point, placed at (x, y) sheet mm."""
        model, dwg = self._drawing()
        ex, ey = self._pick_xy(at_mm, view, model_point_mm)
        model.ClearSelection2(True)
        self._select_on_sheet(ex, ey)
        dim = dwg.AddHoleCallout2(mm_to_m(x_mm), mm_to_m(y_mm), 0)
        model.ClearSelection2(True)
        if dim is None:
            raise SolidWorksError("SolidWorks could not add a hole callout (is the picked edge a hole's circle?).")
        text = ""
        try:
            text = binding.wrap(dim, self._mod.IDisplayDimension).GetText(1)
        except Exception:  # noqa: BLE001
            pass
        return {"ok": True, "callout": text}

    def add_revision_table(self, revisions: list, x_mm: float | None = None, y_mm: float | None = None) -> dict:
        """A revision table (top-right by default) with rows [{"rev": "A",
        "description": "...", "date": "...", "approved": "..."}]."""
        model, dwg = self._drawing()
        sheet = binding.wrap(dwg.GetCurrentSheet(), self._mod.ISheet)
        w, h = self._sheet_size(dwg)
        x = mm_to_m(x_mm) if x_mm is not None else w - 0.01
        y = mm_to_m(y_mm) if y_mm is not None else h - 0.01
        template = r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english\standard revision block.sldrevtbt"
        table = sheet.InsertRevisionTable2(False, x, y, 2, template, 1, True)
        if table is None:
            raise SolidWorksError("SolidWorks could not insert the revision table.")
        rt = binding.wrap(table, self._mod.IRevisionTableAnnotation)
        ta = binding.wrap(table, self._mod.ITableAnnotation)
        header = []
        for hr in range(min(ta.RowCount, 3)):
            header = [str(ta.Text(hr, c)).upper().rstrip(".") for c in range(ta.ColumnCount)]
            if "DESCRIPTION" in header:
                break
        for r in revisions:
            rt.AddRevision(r.get("rev", ""))
            n = ta.RowCount - 1
            for key, col_name in (("description", "DESCRIPTION"), ("date", "DATE"), ("approved", "APPROVED")):
                if key in r and col_name in header:
                    ta.SetText(n, header.index(col_name), r[key])
        rows = [[ta.Text(rr, c) for c in range(ta.ColumnCount)] for rr in range(ta.RowCount)]
        return {"ok": True, "rows": rows}

    # --- aero analysis --------------------------------------------------------

    @staticmethod
    def mac(root_chord_mm: float, tip_chord_mm: float, semi_span_mm: float, sweep_le_deg: float = 0.0,
            dihedral_deg: float = 0.0) -> dict:
        return {"ok": True, **mac_geometry(root_chord_mm, tip_chord_mm, semi_span_mm, sweep_le_deg, dihedral_deg)}

    def wetted_area(self) -> dict:
        """Outside surface area of the active part (solid and surface bodies) or of
        every part in the active assembly (overlaps between parts are counted)."""
        model = self._require_part_or_assembly()
        if int(model.GetType()) == SW_DOC_PART:
            part = binding.wrap(model, self._mod.IPartDoc)
            total, per = 0.0, []
            for kind in (0, 1):
                for b in part.GetBodies2(kind, True) or ():
                    b = binding.wrap(b, self._mod.IBody2)
                    a = sum(binding.wrap(f, self._mod.IFace2).GetArea() for f in b.GetFaces() or ())
                    total += a
                    per.append({"body": b.Name, "area_mm2": round(a * 1e6, 3)})
            return {"ok": True, "wetted_area_mm2": round(total * 1e6, 3), "wetted_area_m2": round(total, 6),
                    "bodies": per}
        asm = binding.wrap(model, self._mod.IAssemblyDoc)
        total, per = 0.0, []
        for c in asm.GetComponents(False) or ():
            comp = binding.wrap(c, self._mod.IComponent2)
            if comp.IsSuppressed():
                continue
            doc = binding.wrap(comp.GetModelDoc2(), self._mod.IModelDoc2)
            if doc is None or int(doc.GetType()) != SW_DOC_PART:
                continue
            a = self._mass_entry(doc).SurfaceArea
            total += a
            per.append({"component": comp.Name2, "area_mm2": round(a * 1e6, 3)})
        return {"ok": True, "wetted_area_mm2": round(total * 1e6, 3), "wetted_area_m2": round(total, 6),
                "components": per, "note": "sum of part areas; faces hidden where parts touch still count"}

    def area_distribution(self, axis: str = "x", stations: int = 21, start_mm: float | None = None,
                          end_mm: float | None = None) -> dict:
        """Cross-section area of the active part's solids at stations along an
        axis (area-ruling / fuselage area plot). Uses thin temporary slabs; nothing
        is added to the part."""
        model = self._require_model()
        part = self._require_part()
        bodies = [binding.wrap(b, self._mod.IBody2) for b in (part.GetBodies2(SW_BODY_SOLID, True) or ())]
        if not bodies:
            raise SolidWorksError("The part has no solid body.")
        ai = "xyz".index(axis)
        boxes = [b.GetBodyBox() for b in bodies]
        lo = [min(bx[i] for bx in boxes) for i in range(3)]
        hi = [max(bx[i + 3] for bx in boxes) for i in range(3)]
        a0 = mm_to_m(start_mm) if start_mm is not None else lo[ai]
        a1 = mm_to_m(end_mm) if end_mm is not None else hi[ai]
        modeler = binding.wrap(self._ensure().GetModeler(), self._mod.IModeler)
        slab = 2e-5  # 0.02 mm
        pad = 0.01
        out = []
        n = max(2, int(stations))
        for k in range(n):
            pos = a0 + (a1 - a0) * (k + 0.5) / n if k not in (0, n - 1) else a0 + (a1 - a0) * (0.002 if k == 0 else 0.998)
            centre = [(lo[i] + hi[i]) / 2 for i in range(3)]
            centre[ai] = pos
            size = [hi[i] - lo[i] + 2 * pad for i in range(3)]
            size[ai] = slab
            axis_dir = [0.0, 0.0, 0.0]
            axis_dir[ai] = 1.0
            # box: centre, axis (its depth direction), width, length, height
            width, length = [size[i] for i in range(3) if i != ai]
            dims = [*centre, *axis_dir, width, length, slab]
            area = 0.0
            for b in bodies:
                tool = binding.wrap(modeler.CreateBodyFromBox3(win32com.client.VARIANT(
                    pythoncom.VT_ARRAY | pythoncom.VT_R8, dims)), self._mod.IBody2)
                copy = binding.wrap(b.Copy(), self._mod.IBody2)
                if tool is None or copy is None:
                    continue
                res = copy.Operations2(SWBODYINTERSECT, tool)
                pieces = res[0] if isinstance(res, tuple) else res
                for p in pieces or ():
                    vol = binding.wrap(p, self._mod.IBody2).GetMassProperties(1.0)[3]
                    area += vol / slab
            out.append({"station_mm": round(m_to_mm(pos), 3), "area_mm2": round(area * 1e6, 3)})
        peak = max(out, key=lambda r: r["area_mm2"])
        return {"ok": True, "axis": axis, "stations": out, "max_area_mm2": peak["area_mm2"],
                "max_at_mm": peak["station_mm"]}
