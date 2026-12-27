"""Assembly work the other modules lack: parts made in place, feature-driven patterns, cuts through the assembly, light
versions of large assemblies, finding components, belts and explode lines."""

import math
import os

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_batch3 import _dispatches
from .session_forms import _doubles
from .session_surfaces import _point

FM_DERIVED, FM_BELT = 28, 119  # swFeatureNameID_e
PATTERN_TYPES = {"LPattern", "CirPattern", "SketchPattern", "CurvePattern", "TablePattern", "FillPattern", "DimPattern", "HoleWzd"}
AS_PART = {"everything": 1, "outside_components": 2, "outside_faces": 3}
AS_PART_PREF = 201  # swSaveAssemblyAsPartOptions
DEFAULT_PLANES = {"front": 0, "top": 1, "right": 2}


class AssemblyTools:
    def _assembly_plane(self, plane: str, offset_mm: float = 0.0):
        """A plane of the assembly: front, top, right or by name; with an offset a new one."""
        self._require_assembly()
        planes = [f for f in self._iter_features() if f.GetTypeName2() == "RefPlane"]
        key = str(plane).strip().lower()
        found = planes[DEFAULT_PLANES[key]] if key in DEFAULT_PLANES else next((p for p in planes if p.Name.lower() == key), None)
        if found is None:
            raise SolidWorksError(f"No plane '{plane}' in the assembly: front, top, right or {', '.join(p.Name for p in planes[3:]) or 'none of its own'}.")
        if not offset_mm:
            return found
        known = {p.Name for p in planes}
        self._model.ClearSelection2(True)
        found.Select2(False, 0)
        self._asm_fm().InsertRefPlane(8 | (256 if offset_mm < 0 else 0), mm_to_m(abs(offset_mm)), 0, 0.0, 0, 0.0)
        new = [f for f in self._iter_features() if f.GetTypeName2() == "RefPlane" and f.Name not in known]
        if len(new) != 1:
            raise SolidWorksError("Could not place the plane.")
        return new[0]

    def _asm_fm(self):
        return binding.wrap(self._model.FeatureManager, self._mod.IFeatureManager)

    def _asm_volume(self) -> float:
        mp = binding.wrap(self._ext().CreateMassProperty2(), self._mod.IMassProperty2)
        return mp.Volume * 1e9

    def _file_title(self) -> str:
        return os.path.splitext(self._model.GetTitle())[0]

    def _pick_component(self, comp, append: bool, mark: int) -> None:
        if not self._ext().SelectByID2(f"{comp.Name2}@{self._file_title()}", "COMPONENT", 0, 0, 0, append, mark, None, 0):
            raise SolidWorksError(f"Could not select the component '{comp.Name2}'.")

    def new_part_in_assembly(self, path: str, outline_mm: list | None = None, depth_mm: float | None = None, plane: str = "front",
                             offset_mm: float = 0.0, reverse: bool = False) -> dict:
        if (outline_mm is None) != (depth_mm is None):
            raise SolidWorksError("Give outline_mm and depth_mm together, or neither for an empty part.")
        asm = self._require_assembly()
        if not self._model.GetPathName():
            raise SolidWorksError("save_assembly first: the new part refers to this file.")
        target = self._new_file(path, (".sldprt",))
        ref = self._assembly_plane(plane, offset_mm)
        before = set(self._names(asm))
        self._model.ClearSelection2(True)
        code = asm.InsertNewPart2(target, ref.GetSpecificFeature2())
        new = [c for c in self._components(asm) if c.Name2 not in before]
        try:
            if len(new) != 1:
                raise SolidWorksError(f"SolidWorks could not start a new part there (code {code}).")
            sm = binding.wrap(self._model.SketchManager, self._mod.ISketchManager)
            if outline_mm is not None:
                if self._model.GetActiveSketch2() is None:
                    sm.InsertSketch(True)
                pts = [[mm_to_m(float(c)) for c in p] for p in outline_mm]
                sm.AddToDB = True
                for a, b in zip(pts, pts[1:] + pts[:1]):
                    sm.CreateLine(a[0], a[1], 0, b[0], b[1], 0)
                sm.AddToDB = False
                if self._asm_fm().FeatureExtrusion3(True, False, bool(reverse), 0, 0, mm_to_m(depth_mm), 0, False, False, False, False, 0, 0,
                                                    False, False, False, False, True, True, True, 0, 0, False) is None:
                    raise SolidWorksError("The outline did not extrude: is it one loop that does not cross itself?")
            elif self._model.GetActiveSketch2() is not None:
                sm.InsertSketch(True)
        finally:
            binding.wrap(self._model.SketchManager, self._mod.ISketchManager).AddToDB = False
            if self._model.GetActiveSketch2() is not None:
                binding.wrap(self._model.SketchManager, self._mod.ISketchManager).InsertSketch(True)
            asm.EditAssembly()
        comp = self._component_by_name(asm, new[0].Name2)
        doc = binding.wrap(comp.GetModelDoc2(), self._mod.IModelDoc2)
        doc.Save3(1, 0, 0)
        return {"ok": True, "component": comp.Name2, "path": target, "saved": os.path.isfile(target),
                "bounding_box_mm": self._component_box(comp), "note": "The part stands on the plane of the assembly and follows it. open_part works on it."}

    def pattern_with_feature(self, component: str, pattern_component: str, pattern_feature: str, name: str = "DerivedPattern") -> dict:
        asm = self._require_assembly()
        seed, host = self._component_by_name(asm, component), self._component_by_name(asm, pattern_component)
        feats = [f for f in self._features_of(host)]
        if pattern_feature not in [f.Name for f in feats]:
            offer = [f.Name for f in feats if "attern" in f.GetTypeName2()]
            raise SolidWorksError(f"No feature '{pattern_feature}' in {host.Name2}; its patterns: {', '.join(offer) or 'none'}.")
        before, features = set(self._names(asm)), {f.Name for f in self._iter_features()}
        self._pick_component(seed, False, 1)
        if not self._ext().SelectByID2(f"{pattern_feature}@{host.Name2}@{self._file_title()}", "BODYFEATURE", 0, 0, 0, True, 2, None, 0):
            raise SolidWorksError(f"Could not select the pattern '{pattern_feature}'.")
        fm = self._asm_fm()
        fm.CreateFeature(fm.CreateDefinition(FM_DERIVED))
        self._model.ClearSelection2(True)
        added = [c.Name2 for c in self._components(asm) if c.Name2 not in before]
        new = [f for f in self._iter_features() if f.Name not in features]
        if not added or not new:
            raise SolidWorksError("SolidWorks made no copies: the component must sit at the pattern's first hole, and the feature must be a pattern.")
        new[-1].Name = name
        return {"ok": True, "pattern": new[-1].Name, "added": added, "note": "The copies follow the pattern in the part when it changes."}

    def cut_assembly(self, plane: str = "front", offset_mm: float = 0.0, circles_mm: list | None = None, outline_mm: list | None = None,
                     depth_mm: float | None = None, reverse: bool = False, into_parts: bool = False, name: str = "AssemblyCut") -> dict:
        if (circles_mm is None) == (outline_mm is None):
            raise SolidWorksError("Give circles_mm [[u, v, diameter], ...] or outline_mm [[u, v], ...].")
        self._require_assembly()
        ref = self._assembly_plane(plane, offset_mm)
        volume, features = self._asm_volume(), {f.Name for f in self._iter_features()}
        self._model.ClearSelection2(True)
        ref.Select2(False, 0)
        sm = binding.wrap(self._model.SketchManager, self._mod.ISketchManager)
        sm.InsertSketch(True)
        try:
            sm.AddToDB = True
            for u, v, d in circles_mm or ():
                sm.CreateCircleByRadius(mm_to_m(u), mm_to_m(v), 0, mm_to_m(d / 2))
            pts = [[mm_to_m(float(c)) for c in p] for p in outline_mm or ()]
            for a, b in zip(pts, pts[1:] + pts[:1]):
                sm.CreateLine(a[0], a[1], 0, b[0], b[1], 0)
        finally:
            sm.AddToDB = False
            sm.InsertSketch(True)
        sketch = [f for f in self._iter_features() if f.GetTypeName2() == "ProfileFeature" and f.Name not in features]
        if not sketch:
            raise SolidWorksError("SolidWorks left no sketch for the cut.")
        self._model.ClearSelection2(True)
        sketch[-1].Select2(False, 0)
        through = depth_mm is None
        made = self._asm_fm().FeatureCut4(not through, False, bool(reverse), 1 if through else 0, 1 if through else 0, mm_to_m(depth_mm or 0.0), 0.0,
                                          False, False, False, False, 0, 0, False, False, False, False, False, True, True, True, True,
                                          bool(into_parts), 0, 0, False, False)
        self._model.ClearSelection2(True)
        change = self._asm_volume() - volume
        if made is None or change > -1e-6:
            for f in [f for f in self._iter_features() if f.Name not in features]:
                f.Select2(False, 0)
                self._ext().DeleteSelection2(2)
            raise SolidWorksError("The cut met no component. Points are in the plane's own axes (Front: x, y); reverse=True cuts the other way.")
        feat = binding.wrap(made, self._mod.IFeature)
        feat.Name = name
        return {"ok": True, "feature": feat.Name, "volume_change_mm3": round(change, 4), "in_the_part_files": bool(into_parts)}

    def save_assembly_as_part(self, path: str, keep: str = "everything") -> dict:
        self._require_assembly()
        if keep not in AS_PART:
            raise SolidWorksError(f"keep is one of {', '.join(AS_PART)}.")
        target, title = self._new_file(path, (".sldprt",)), self._model.GetTitle()
        old = self._sw.GetUserPreferenceIntegerValue(AS_PART_PREF)
        self._wake_all()  # the outside faces are found in the drawn view
        try:
            self._sw.SetUserPreferenceIntegerValue(AS_PART_PREF, AS_PART[keep])
            self._ext().SaveAs3(target, 0, 1 | 2, None, None, 0, 0)
        finally:
            self._sw.SetUserPreferenceIntegerValue(AS_PART_PREF, old)
        if not os.path.isfile(target):
            raise SolidWorksError("SolidWorks wrote no part file.")
        out = {"ok": True, "path": target, "bytes": os.path.getsize(target), "active": title}
        doc = binding.wrap(self._sw.OpenDoc6(target, 1, 1 | 2, "", 0, 0)[0], self._mod.IPartDoc)
        bodies = [binding.wrap(b, self._mod.IBody2) for b in doc.GetBodies2(-1, False) or ()]
        out["solid_bodies"] = sum(1 for b in bodies if int(b.GetType()) == 0)
        out["surface_bodies"] = len(bodies) - out["solid_bodies"]
        out["volume_mm3"] = round(sum(b.GetMassProperties(1.0)[3] for b in bodies if int(b.GetType()) == 0) * 1e9, 4)
        empty = not bodies
        bodies = doc = None
        self._sw.CloseDoc(target)
        self._sw.ActivateDoc3(title, False, 1, 0)
        if empty:
            os.remove(target)
            raise SolidWorksError(f"SolidWorks found nothing to keep as {keep}. Take another keep.")
        return out

    def isolate_components(self, components: list | None = None, display_state: str | None = None) -> dict:
        asm = self._require_assembly()
        if not components:
            asm.ExitIsolate()
            return {"ok": True, "isolated": []}
        picked = self._components_named(asm, [components] if isinstance(components, str) else components)
        self._model.ClearSelection2(True)
        for c in picked:
            self._pick_component(c, True, 0)
        if not asm.Isolate():
            raise SolidWorksError("SolidWorks could not isolate them.")
        self._model.ClearSelection2(True)
        out = {"ok": True, "isolated": [c.Name2 for c in picked]}
        if display_state:
            if not asm.SaveIsolate(display_state):
                raise SolidWorksError(f"SolidWorks could not save the display state '{display_state}'.")
            asm.ExitIsolate()
            out["display_state"] = display_state
        return {**out, "note": "Call it without components to see everything again."}

    def set_envelope(self, component: str, on: bool = True) -> dict:
        asm = self._require_assembly()
        comp = self._component_by_name(asm, component)
        self._model.ClearSelection2(True)
        self._pick_component(comp, False, 0)
        asm.CompConfigProperties6(2, 0, True, False, "", bool(on), bool(on), 0)
        self._model.ClearSelection2(True)
        comp = self._component_by_name(asm, component)
        if bool(comp.IsEnvelope()) != bool(on):
            raise SolidWorksError("SolidWorks did not change it.")
        return {"ok": True, "component": comp.Name2, "envelope": bool(on), "note": "An envelope is no mass and not in the BOM: a keep-out zone or reference."}

    def set_lightweight(self, on: bool = True) -> dict:
        asm = self._require_assembly()
        if on:
            asm.LightweightAllResolved()
        else:
            asm.ResolveAllLightweight()
            for c in [binding.wrap(c, self._mod.IComponent2) for c in asm.GetComponents(False) or ()]:
                if c.GetSuppression2() == 1:
                    c.SetSuppression2(2)  # ResolveAllLightweight leaves some
        return {"ok": True, "lightweight": asm.GetLightWeightComponentCount(), "components": len(asm.GetComponents(False) or ()),
                **({"note": "Measuring and mating need resolved components: set_lightweight(False). Parts open in a window of their own stay resolved."}
                   if on else {})}

    def make_speedpak(self, threshold: float = 0.0, graphics_only: bool = False) -> dict:
        self._require_assembly()
        if not 0 <= threshold <= 1:
            raise SolidWorksError("threshold lies between 0 (keep every part) and 1 (none).")
        cm = binding.wrap(self._model.ConfigurationManager, self._mod.IConfigurationManager)
        before = set(self._model.GetConfigurationNames() or ())
        cm.AddSpeedPak2(2 if graphics_only else 1, float(threshold))
        new = [c for c in self._model.GetConfigurationNames() or () if c not in before]
        if not new:
            raise SolidWorksError("SolidWorks made no SpeedPak: save the assembly first; a configuration can have one only.")
        return {"ok": True, "configuration": new[0], "note": "Insert the assembly elsewhere with this configuration; activate_configuration goes back to the full one."}

    def find_components(self, name: str | None = None, property_name: str | None = None, value: str | None = None, material: str | None = None,
                        smaller_than_mm: float | None = None, larger_than_mm: float | None = None, inside_mm: list | None = None) -> dict:
        asm = self._require_assembly()
        if all(v is None for v in (name, property_name, material, smaller_than_mm, larger_than_mm, inside_mm)):
            raise SolidWorksError("Give at least one thing to look for.")
        box = [_point(p, "inside_mm") for p in inside_mm] if inside_mm else None
        out = []
        for c in [binding.wrap(c, self._mod.IComponent2) for c in asm.GetComponents(False) or ()]:
            if c.IsSuppressed() or c.GetPathName().lower().endswith(".sldasm"):
                continue
            row = {"component": c.Name2}
            if name is not None and name.lower() not in c.Name2.lower():
                continue
            doc = c.GetModelDoc2()
            doc = binding.wrap(doc, self._mod.IModelDoc2) if doc is not None else None
            if property_name is not None:
                got = self._property_of(doc, c.ReferencedConfiguration, property_name) if doc is not None else None
                if got is None or (value is not None and str(value).lower() not in got.lower()):
                    continue
                row[property_name] = got
            if material is not None:
                got = binding.wrap(doc, self._mod.IPartDoc).GetMaterialPropertyName2(c.ReferencedConfiguration, "")[0] if doc is not None else ""
                if material.lower() not in (got or "").lower():
                    continue
                row["material"] = got
            if smaller_than_mm is not None or larger_than_mm is not None or box:
                b = self._component_box(c)
                if b is None:
                    continue
                diagonal = math.hypot(*b["size_mm"])
                if (smaller_than_mm is not None and diagonal >= smaller_than_mm) or (larger_than_mm is not None and diagonal <= larger_than_mm):
                    continue
                if box and any(b["min_mm"][i] < min(box[0][i], box[1][i]) - 1e-6 or b["max_mm"][i] > max(box[0][i], box[1][i]) + 1e-6 for i in range(3)):
                    continue
                row["diagonal_mm"] = round(diagonal, 3)
            out.append(row)
        return {"ok": True, "count": len(out), "components": out}

    def _property_of(self, doc, configuration: str, key: str) -> str | None:
        ext = binding.wrap(doc.Extension, self._mod.IModelDocExtension)
        for cfg in (configuration, ""):
            m = binding.wrap(ext.CustomPropertyManager(cfg), self._mod.ICustomPropertyManager)
            if key.lower() in [n.lower() for n in m.GetNames() or ()]:
                got = m.Get5(key, False, "", "", False)
                return str(got[2] if isinstance(got, tuple) and len(got) > 2 else got)
        return None

    def assembly_report(self) -> dict:
        asm = self._require_assembly()
        comps = [binding.wrap(c, self._mod.IComponent2) for c in asm.GetComponents(False) or ()]
        parts, subs, state = {}, {}, {"suppressed": 0, "lightweight": 0, "hidden": 0, "fixed": 0, "virtual": 0, "envelopes": 0}
        deepest, missing = 0, []
        for c in comps:
            path = c.GetPathName()
            deepest = max(deepest, c.Name2.count("/") + 1)
            if c.IsSuppressed():
                state["suppressed"] += 1
                continue
            (subs if path.lower().endswith(".sldasm") else parts).setdefault(os.path.basename(path), []).append(c.Name2)
            state["lightweight"] += int(c.GetSuppression2() == 1)
            state["hidden"] += int(c.IsHidden(False))
            state["fixed"] += int(bool(c.IsFixed()))
            state["virtual"] += int(bool(c.IsVirtual))
            state["envelopes"] += int(bool(c.IsEnvelope()))
            if not c.IsVirtual and path and not os.path.isfile(path):
                missing.append(path)
        return {"ok": True, "components": len(comps), "parts": sum(map(len, parts.values())), "different_parts": len(parts),
                "subassemblies": sum(map(len, subs.values())), "different_subassemblies": len(subs), "levels": deepest, **state,
                "mates": len(self._mates()), "mates_with_errors": self._mate_errors(), "missing_files": sorted(set(missing)),
                "most_used": sorted(({"file": f, "times": len(n)} for f, n in parts.items()), key=lambda r: -r["times"])[:10]}

    def add_belt(self, pulleys: list, plane: str = "front", thickness_mm: float = 0.0, engage: bool = True, name: str = "Belt") -> dict:
        asm = self._require_assembly()
        if len(pulleys) < 2 or any("component" not in p or "diameter_mm" not in p for p in pulleys):
            raise SolidWorksError("pulleys is a list, in the order the belt runs, of {component, diameter_mm, inside: true}.")
        comps = [self._component_by_name(asm, p["component"]) for p in pulleys]
        features = {f.Name for f in self._iter_features()}
        ref = self._assembly_plane(plane)
        fm = self._asm_fm()
        d = binding.wrap(fm.CreateDefinition(FM_BELT), self._mod.IBeltChainFeatureData)
        faces = [self._round_face(c, p["diameter_mm"]) for c, p in zip(comps, pulleys)]
        d.PulleyComponents = _dispatches(faces)
        d.PulleyDiameters = _doubles([mm_to_m(p["diameter_mm"]) for p in pulleys])
        d.FlipSides = win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BOOL, [not p.get("inside", True) for p in pulleys])
        d.BeltLocationPlane = ref
        d.EngageBelt = bool(engage)
        d.UseBeltThickness = thickness_mm > 0
        if thickness_mm > 0:
            d.BeltThickness = mm_to_m(thickness_mm)
        made = fm.CreateFeature(d)
        self._model.ClearSelection2(True)
        new = [f for f in self._iter_features() if f.Name not in features]
        if made is None or not new:
            raise SolidWorksError("SolidWorks made no belt: the pulleys need a round face each, with parallel axes square to the plane.")
        feat = binding.wrap(made, self._mod.IFeature)
        feat.Name = name
        length = binding.wrap(feat.GetDefinition(), self._mod.IBeltChainFeatureData).BeltLength
        return {"ok": True, "belt": feat.Name, "length_mm": round(m_to_mm(length), 4), "pulleys": [c.Name2 for c in comps], "engaged": bool(engage)}

    def _round_face(self, comp, diameter_mm: float):
        for body in comp.GetBodies3(0, pythoncom.Missing)[0] or ():
            for raw in binding.wrap(body, self._mod.IBody2).GetFaces() or ():
                f = binding.wrap(raw, self._mod.IFace2)
                s = binding.wrap(f.GetSurface(), self._mod.ISurface)
                if s.IsCylinder() and abs(m_to_mm(s.CylinderParams[6]) * 2 - diameter_mm) < 1e-3:
                    return f
        raise SolidWorksError(f"{comp.Name2} has no round face of {diameter_mm:g} mm diameter.")

    def add_explode_lines(self, name: str = "ExplodeLines") -> dict:
        asm = self._require_assembly()
        self.show_exploded(False)
        home = {c.Name2: self._component_box(c) for c in self._components(asm)}
        self.show_exploded(True)
        lines = []
        for c in self._components(asm):
            a, b = home[c.Name2], self._component_box(c)
            if not a or not b:
                continue
            p, q = ([(lo + hi) / 2 for lo, hi in zip(x["min_mm"], x["max_mm"])] for x in (a, b))
            if math.dist(p, q) > 0.01:
                lines.append((c.Name2, p, q))
        if not lines:
            raise SolidWorksError("No component moves in the exploded view: make one with explode first.")
        self._model.ClearSelection2(True)
        sm = binding.wrap(self._model.SketchManager, self._mod.ISketchManager)
        sm.InsertExplodeLineSketch()
        drawn = 0
        try:
            sm.AddToDB = True
            for _, p, q in lines:
                seg = sm.CreateLine(*(mm_to_m(c) for c in p), *(mm_to_m(c) for c in q))
                drawn += int(seg is not None)
        finally:
            sm.AddToDB = False
            sm.Insert3DSketch(True)
        if drawn != len(lines):
            raise SolidWorksError(f"SolidWorks drew {drawn} of {len(lines)} lines.")
        return {"ok": True, "lines": [{"component": n, "from_mm": [round(c, 3) for c in p], "to_mm": [round(c, 3) for c in q]} for n, p, q in lines]}
