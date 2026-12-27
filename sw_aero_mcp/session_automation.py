"""Work that repeats: a study over dimensions, limits that are watched, mass overrides, templates, macros, selection sets, files
kept inside the document, where a part is used, part numbers."""

import itertools
import json
import os
import re

from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_forms import _doubles
from .session_surfaces import _points

MOST_CASES, MOST_FILES = 200, 2000
TEMPLATES = {1: ".prtdot", 2: ".asmdot", 3: ".drwdot"}
QUANTITIES = ("mass_kg", "volume_mm3", "surface_area_mm2", "size_x_mm", "size_y_mm", "size_z_mm", "center_x_mm", "center_y_mm", "center_z_mm")
LIMITS = "sw-aero limits"  # the custom property that keeps them


def outside(values: dict, limits: dict) -> list:
    """What breaks its [least, most] (either may be None); pure."""
    out = []
    for name, (least, most) in limits.items():
        v = values[name]
        if least is not None and v < least - 1e-9 or most is not None and v > most + 1e-9:
            out.append({"what": name, "is": v, "least": least, "most": most})
    return out


def next_number(names: list, prefix: str, digits: int) -> str:
    """The first number above all that the names use after the prefix: 'BRK-0042'; pure."""
    found = [int(m[1]) for n in names for m in [re.match(re.escape(prefix) + r"(\d+)", n, re.I)] if m]
    return f"{prefix}{max(found, default=0) + 1:0{digits}d}"


def _limits(limits: dict) -> dict:
    out = {}
    for name, pair in limits.items():
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or pair[0] is None and pair[1] is None:
            raise SolidWorksError(f"The limits of {name} are [least, most]; one of them may be null.")
        if None not in pair and pair[0] > pair[1]:
            raise SolidWorksError(f"{name}: the least is above the most.")
        out[name] = [None if v is None else float(v) for v in pair]
    return out


class AutomationTools:
    def _quantities(self, names) -> dict:
        """The named quantities now; any other name is a dimension."""
        m, out = self.get_mass_properties()["mass_properties"], {}
        for n in names:
            if n not in QUANTITIES:
                dim = self._dimension(n)
                out[n] = round(self._dimension_unit(dim)[2](dim.SystemValue), 6)
            elif n in m:
                out[n] = round(m[n], 6)
            else:
                kind, axis = n.split("_")[:2]
                out[n] = round((m["bounding_box_mm"]["size_mm"] if kind == "size" else m["center_of_mass_mm"])["xyz".index(axis)], 6)
        return out

    def design_study(self, dimensions: dict, measure: list | None = None, limits: dict | None = None, goal: str = "mass_kg",
                     highest: bool = False) -> dict:
        self._require_part_or_assembly()
        if not dimensions or not all(isinstance(v, (list, tuple)) and v for v in dimensions.values()):
            raise SolidWorksError("dimensions is {name: [values to try]}.")
        cases = list(itertools.product(*dimensions.values()))
        if len(cases) > MOST_CASES:
            raise SolidWorksError(f"{len(cases)} combinations; at most {MOST_CASES}.")
        bounds = _limits(limits or {})
        wanted = list(dict.fromkeys([goal, *(measure or ("mass_kg", "volume_mm3")), *bounds]))
        dims = [self._dimension(n) for n in dimensions]
        units, was = [self._dimension_unit(d) for d in dims], [d.SystemValue for d in dims]
        rows = []
        try:
            for case in cases:
                fine = True
                for dim, (_, to_system, _), value in zip(dims, units, case):
                    dim.SetSystemValue3(to_system(value), 1, None)
                fine = bool(self._model.ForceRebuild3(False)) and not self.whats_wrong()["errors"]
                row = {"dimensions": dict(zip(dimensions, case)), "builds": fine}
                if fine:
                    values = self._quantities(wanted)
                    bad = outside(values, bounds)
                    row.update(values=values, within_limits=not bad, **({"breaks": [b["what"] for b in bad]} if bad else {}))
                rows.append(row)
        finally:
            for dim, value in zip(dims, was):
                dim.SetSystemValue3(value, 1, None)
            self._model.ForceRebuild3(False)
        good = [r for r in rows if r["builds"] and r["within_limits"]]
        best = (max if highest else min)(good, key=lambda r: r["values"][goal]) if good else None
        return {"ok": True, "cases": len(rows), "goal": f"{'highest' if highest else 'lowest'} {goal}", "best": best, "table": rows,
                "note": "The model is as it was; set_dimension sets the best one." if best else "No case builds and keeps the limits."}

    def check_limits(self, limits: dict | None = None) -> dict:
        self._require_part_or_assembly()
        kept = self.get_custom_properties()["properties"].get(LIMITS)
        old = json.loads(kept["value"] if isinstance(kept, dict) else kept) if kept else {}
        if limits is not None:
            bounds = _limits({k: v for k, v in limits.items() if v is not None})
            bounds = {k: v for k, v in {**old, **bounds}.items() if k not in limits or limits[k] is not None}
            self._quantities(bounds)  # an unknown name fails before anything is kept
            if bounds:
                self.set_custom_properties({LIMITS: json.dumps(bounds)})
            elif old:
                self.delete_custom_property(LIMITS)
            old = bounds
        if not old:
            return {"ok": True, "limits": {}, "note": f"No limits are kept in this document. Quantities: {', '.join(QUANTITIES)}, or a dimension's name."}
        values = self._quantities(old)
        broken = outside(values, old)
        return {"ok": True, "limits": old, "values": values, "within_limits": not broken, "broken": broken}

    def _given_mass(self, doc) -> float | None:
        """The mass someone gave the document, which the plain mass properties do not know (they answer with a density of 1)."""
        ext = binding.wrap(doc.Extension, self._mod.IModelDocExtension)
        mp = binding.wrap(ext.CreateMassProperty2(), self._mod.IMassProperty2)
        if mp is None or not binding.wrap(mp.GetOverrideOptions(), self._mod.IMassPropertyOverrideOptions).OverrideMass:
            return None
        return mp.Mass

    def get_mass_properties(self) -> dict:
        out = super().get_mass_properties()
        given = self._given_mass(self._model)
        if given is not None:
            m = out["mass_properties"]
            m.update(mass_kg=given, density_kg_m3=given / (m["volume_mm3"] * 1e-9) if m["volume_mm3"] else None, mass_is="given with override_mass")
        return out

    def override_mass(self, mass_kg: float | None = None, center_mm: list | None = None) -> dict:
        self._require_part_or_assembly()
        if mass_kg is not None and mass_kg <= 0:
            raise SolidWorksError("mass_kg must be above 0.")
        mp = binding.wrap(self._ext().CreateMassProperty2(), self._mod.IMassProperty2)
        options = binding.wrap(mp.GetOverrideOptions(), self._mod.IMassPropertyOverrideOptions)
        options.OverrideMass = mass_kg is not None
        if mass_kg is not None and not options.SetOverrideMassValue(float(mass_kg)):
            raise SolidWorksError("SolidWorks did not take the mass.")
        options.OverrideCenterOfMass = center_mm is not None
        if center_mm is not None:
            [point] = _points([center_mm], "center_mm")
            if not options.SetOverrideCenterOfMassValue(_doubles([mm_to_m(c) for c in point]), ""):
                raise SolidWorksError("SolidWorks did not take the centre of mass.")
        if not mp.SetOverrideOptions(options, 1, None):
            raise SolidWorksError("SolidWorks did not change the mass properties.")
        self._model.ForceRebuild3(False)
        now = binding.wrap(self._ext().CreateMassProperty2(), self._mod.IMassProperty2)
        at = [round(m_to_mm(c), 4) for c in now.CenterOfMass]
        if mass_kg is not None and abs(now.Mass - mass_kg) > 1e-6 * mass_kg or center_mm is not None and max(abs(a - b) for a, b in zip(at, point)) > 1e-3:
            raise SolidWorksError(f"SolidWorks still says {now.Mass:g} kg at {at}.")
        return {"ok": True, "overridden": {"mass": mass_kg is not None, "center": center_mm is not None}, "mass_kg": round(now.Mass, 9), "center_mm": at}

    def save_template(self, path: str) -> dict:
        model = self._require_model()
        kind = TEMPLATES[int(model.GetType())]
        target, was, title = self._new_file(path, (kind,)), model.GetPathName(), model.GetTitle()
        res = self._ext().SaveAs3(target, 0, 1 | 2, None, None, 0, 0)  # silent, as a copy: the document keeps its own name
        if not (res[0] if isinstance(res, tuple) else res) or not os.path.isfile(target):
            raise SolidWorksError("SolidWorks did not write the template.")
        if model.GetTitle() != title:  # a document that was never saved takes the template's name
            model.SetTitle2(title)
        if model.GetPathName() != was or model.GetTitle() != title:
            raise SolidWorksError(f"The template is written, but the document itself is now called {model.GetTitle()}.")
        return {"ok": True, "path": target, "note": "It holds everything in the document, geometry too. New documents use it when it lies in a folder listed under File Locations > Document Templates."}

    def run_macro(self, path: str, procedure: str | None = None) -> dict:
        full = os.path.abspath(path)
        if not full.lower().endswith(".swp") or not os.path.isfile(full):
            raise SolidWorksError(f"No macro {full}: this runs recorded and VBA macros (.swp).")
        sw = self._ensure()
        have = [str(m) for m in sw.GetMacroMethods(full, 1) or ()]
        if procedure is None:
            return {"ok": True, "path": full, "procedures": have, "note": "Nothing ran: give one of these as procedure."}
        name = next((m for m in have if procedure.lower() in (m.lower(), m.split(".")[-1].lower())), None)
        if name is None:
            raise SolidWorksError(f"No procedure '{procedure}' (there are: {', '.join(have) or 'none that takes no arguments'}).")
        module, _, proc = name.rpartition(".")
        self._wake_all()
        res = sw.RunMacro2(full, module, proc, 1, 0)  # 1: unload it afterwards
        done, error = res if isinstance(res, tuple) else (res, 0)
        if not done:
            raise SolidWorksError(f"SolidWorks could not run {name} (error {error}).")
        doc = binding.wrap(sw.ActiveDoc, self._mod.IModelDoc2)
        self._model = doc
        return {"ok": True, "ran": name, "active_document": doc.GetTitle() if doc is not None else None}

    # --- selection sets, files in the document -------------------------------------------

    def _sets(self) -> dict:
        folder = next((f for f in self._all_features(self._model) if f.GetTypeName2() == "SelectionSetFolder"), None)
        inside = binding.wrap(folder.GetSpecificFeature2(), self._mod.ISelectionSetFolder) if folder is not None else None
        out = {}
        for s in (inside.GetSelectionSets() or ()) if inside is not None else ():
            s = binding.wrap(s, self._mod.ISelectionSet)
            out[re.sub(r"\(\d+\)$", "", s.GetName())] = s
        return out

    def selection_set(self, name: str | None = None, faces_mm: list | None = None, edges_mm: list | None = None,
                      features: list | None = None, components: list | None = None, delete: bool = False) -> dict:
        self._require_part_or_assembly()
        sets = self._sets()

        def listed():
            return [{"name": n, "items": len(s.GetSelectionSetItems() or ())} for n, s in self._sets().items()]
        things = [self._near("face", p, "solid") for p in (_points(faces_mm, "faces_mm") if faces_mm else ())]
        things += [self._near("edge", p, "solid") for p in (_points(edges_mm, "edges_mm") if edges_mm else ())]
        things += [self._feature_by_name(n) for n in features or ()]
        if components:
            asm = self._require_assembly()
            things += [self._component_by_name(asm, n) for n in components]
        if things:
            for i, t in enumerate(things):
                self._select(t, i > 0, 0)
            res = self._ext().SaveSelection()
            new = binding.wrap(res[0] if isinstance(res, tuple) else res, self._mod.ISelectionSet)
            self._model.ClearSelection2(True)
            made = [n for n in self._sets() if n not in sets]
            if new is None or not made:
                raise SolidWorksError("SolidWorks did not keep the selection.")
            return {"ok": True, "made": made[0], "sets": listed()}
        if name is None:
            return {"ok": True, "sets": listed()}
        if name not in sets:
            raise SolidWorksError(f"No selection set '{name}' (there are: {', '.join(sets) or 'none'}).")
        if delete:
            sets[name].RemoveSelectionSet()
            if name in self._sets():
                raise SolidWorksError("SolidWorks keeps this set.")
            return {"ok": True, "deleted": name, "sets": listed()}
        self._model.ClearSelection2(True)
        sets[name].Select()
        if not binding.wrap(self._model.SelectionManager, self._mod.ISelectionMgr).GetSelectedObjectCount2(-1):
            raise SolidWorksError("SolidWorks selected nothing: what the set held is gone.")
        return {"ok": True, "selected": len(sets[name].GetSelectionSetItems() or ()), "note": "They are selected in the window; get_selection reads them."}

    def design_binder(self, attach: str | None = None, link: bool = False, remove: str | None = None) -> dict:
        self._require_model()
        ext = self._ext()

        def files():
            res = ext.GetAttachments()
            names, linked = res if isinstance(res, tuple) and len(res) == 2 and not isinstance(res[0], str) else (res, None)
            return [{"file": n, "linked": bool(linked[i]) if linked else None} for i, n in enumerate(names or ())]
        if attach is not None:
            full = os.path.abspath(attach)
            if not os.path.isfile(full):
                raise SolidWorksError(f"There is no file {full}.")
            count = ext.GetAttachmentCount()
            if not ext.InsertAttachment(full, bool(link)) or ext.GetAttachmentCount() == count:
                raise SolidWorksError("SolidWorks did not take the file.")
        if remove is not None:
            entry = next((f["file"] for f in files() if remove.lower() in f["file"].lower()), None)
            if entry is None or not ext.DeleteAttachment(entry):
                raise SolidWorksError(f"SolidWorks could not remove '{remove}' (there are: {', '.join(f['file'] for f in files()) or 'none'}).")
        return {"ok": True, "files": files()}

    # --- files and numbers ----------------------------------------------------------------

    def find_where_used(self, path: str, folders: list) -> dict:
        full = os.path.normcase(os.path.abspath(path))
        sw, base = self._ensure(), os.path.basename(full).lower()
        files = []
        for folder in [folders] if isinstance(folders, str) else folders:
            if not os.path.isdir(folder):
                raise SolidWorksError(f"No folder {folder}.")
            for at, _, names in os.walk(folder):
                files += [os.path.join(at, n) for n in names if n.lower().endswith((".sldasm", ".slddrw", ".sldprt")) and not n.startswith("~$")]
        files = [f for f in files if os.path.normcase(os.path.abspath(f)) != full]
        if len(files) > MOST_FILES:
            raise SolidWorksError(f"{len(files)} files; at most {MOST_FILES}: name a smaller folder.")
        used = []
        for f in files:
            flat = list(sw.GetDocumentDependencies2(f, False, False, False) or ())
            for ref in flat[1::2]:
                if os.path.normcase(ref) == full or os.path.basename(ref).lower() == base:
                    used.append({"file": f, "points_to": ref, "same_file": os.path.normcase(ref) == full})
                    break
        return {"ok": True, "part": os.path.abspath(path), "searched": len(files), "used_in": used}

    def next_part_number(self, folder: str, prefix: str, digits: int = 4) -> dict:
        if not os.path.isdir(folder) or not prefix or not 1 <= digits <= 9:
            raise SolidWorksError("Give a folder that exists, a prefix such as 'BRK-' and 1 to 9 digits.")
        names = [n for _, _, files in os.walk(folder) for n in files]
        return {"ok": True, "number": next_number(names, prefix, digits), "files_seen": len(names)}
