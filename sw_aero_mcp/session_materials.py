"""Batch 5c: finding, making and applying materials, and appearances on anything from a face to a component."""

import contextlib
import difflib
import os
import tempfile

import pythoncom
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError

from . import materials_db as db
from .paths import MATERIALS_FILE as OWN_DATABASE

SW_DOC_PART, SW_DOC_ASSEMBLY = 1, 2
SW_FILE_LOCATIONS_MATERIALS = 28
SW_THIS_DISPLAY_STATE, SW_ALL_DISPLAY_STATES = 1, 2
SW_ALL_CONFIGURATIONS = 2
SW_TWO_COLOURS = 2
# swBodyMaterialApplicationError_e
BODY_ERRORS = {-1: "unknown error", 2: "the part is read-only", 3: "an external reference is in the way",
               4: "the part is rolled back", 5: "no such configuration", 6: "no such material or database"}


def _letters(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum())


class MaterialTools:
    # --- the databases ---------------------------------------------------------

    def _database_paths(self) -> list:
        paths = [p for p in (self._ensure().GetMaterialDatabases() or ()) if p and os.path.isfile(p)]
        if os.path.isfile(OWN_DATABASE):
            paths.append(OWN_DATABASE)
        out, seen = [], set()
        for p in paths:
            key = os.path.normcase(os.path.abspath(p))
            if key not in seen:
                seen.add(key)
                out.append(p)
        return out

    def _catalogue(self) -> list:
        out = []
        for path in self._database_paths():
            try:
                stamp = (path, os.path.getmtime(path))
                cache = self.__dict__.setdefault("_material_cache", {})
                if stamp not in cache:
                    cache[stamp] = db.load(path)
                out += cache[stamp]
            except (OSError, ValueError, SyntaxError):  # an unreadable database hides only itself
                continue
        if not out:
            raise SolidWorksError("No readable material database (Tools > Options > File Locations > Material Databases).")
        return out

    def _find_material(self, name: str, database: str | None = None) -> dict:
        local = self._localized_material(name, self._local_materials()) if not database else None
        name = local or name  # an English name on a SolidWorks in another language
        catalogue = [m for m in self._catalogue() if not database or database.lower() in m["database"].lower()]
        found = [m for m in catalogue if m["name"].strip().lower() == name.strip().lower()]
        if not found:  # SolidWorks' own names have odd spaces and commas ('Ti-6Al-4VSolution treated ...')
            loose = [m for m in catalogue if _letters(m["name"]) == _letters(name)]
            found = loose if len({m["name"] for m in loose}) == 1 else []
        if not found:
            close = difflib.get_close_matches(name, [m["name"] for m in catalogue], 5, 0.4)
            holding = [m["name"] for m in db.search(catalogue, name)][:5]
            names = list(dict.fromkeys([*holding, *close]))[:6]
            raise SolidWorksError(f"No material '{name}'. Close names: {', '.join(names) or 'none'}. "
                                  "create_material adds one.")
        return found[0]

    def list_materials(self, search: str = "", category: str = "", minimum: dict | None = None,
                       maximum: dict | None = None, sort_by: str | None = None, descending: bool = True,
                       limit: int = 25) -> dict:
        try:
            found = db.search(self._catalogue(), search, category, minimum, maximum, sort_by, descending)
        except ValueError as exc:
            raise SolidWorksError(str(exc)) from exc
        keys = ("name", "category", "density_kg_m3", "youngs_gpa", "yield_mpa", "tensile_mpa", *db.DERIVED)
        return {"ok": True, "count": len(found), "materials": [{k: m[k] for k in keys if k in m} for m in found[:limit]],
                **({} if found else {"categories": sorted({m["category"] for m in self._catalogue()})})}

    def material_info(self, name: str) -> dict:
        return {"ok": True, **self._find_material(name)}

    def create_material(self, name: str, properties: dict, category: str = "Custom", based_on: str | None = None,
                        overwrite: bool = False) -> dict:
        """Add a material to this server's own database; based_on fills in what properties leaves out."""
        if not name.strip():
            raise SolidWorksError("The material needs a name.")
        base = self._find_material(based_on) if based_on else {}
        props = {k: v for k, v in base.items() if k in db.NAMES} | dict(properties or {})
        try:
            db.check(props)
        except (ValueError, TypeError) as exc:
            raise SolidWorksError(str(exc)) from exc
        taken = [m for m in self._catalogue() if m["name"].lower() == name.strip().lower() and m["database"] != OWN_DATABASE]
        if taken:
            raise SolidWorksError(f"SolidWorks has a '{taken[0]['name']}' of its own; choose another name.")
        material = {"name": name.strip(), "category": category or "Custom", **props}
        if base.get("appearance"):
            material["appearance"] = base["appearance"]
        try:
            count = db.store(OWN_DATABASE, material, overwrite)
        except ValueError as exc:
            raise SolidWorksError(str(exc)) from exc
        return {"ok": True, **material, **db.derived(material), "database": OWN_DATABASE, "materials_in_database": count}

    @contextlib.contextmanager
    def _one_off_material(self, name: str, density_kg_m3: float):
        """A material of its own that carries only a density, in a database that lives for this call."""
        if density_kg_m3 <= 0:
            raise SolidWorksError(f"density_kg_m3 must be above 0 (got {density_kg_m3}).")
        with tempfile.TemporaryDirectory(prefix="sw_aero_") as folder:
            material = {"name": name, "category": "Density only", "density_kg_m3": density_kg_m3}
            path = os.path.join(folder, "sw-aero density only.sldmat")
            db.store(path, material)
            yield {**material, "database": path}

    @contextlib.contextmanager
    def _database_visible(self, path: str, ours: bool):
        """SolidWorks reads a .sldmat only from its material folders: ours joins them for one call,
        so the user's options stay as they are. The part keeps the material's values."""
        folder = os.path.dirname(path)
        folders = self._sw.GetUserPreferenceStringValue(SW_FILE_LOCATIONS_MATERIALS)
        listed = {os.path.normcase(f.strip()) for f in folders.split(";")}
        own = ours and os.path.normcase(folder) not in listed
        if own:
            self._sw.SetUserPreferenceStringValue(SW_FILE_LOCATIONS_MATERIALS, f"{folders};{folder}" if folders else folder)
        try:
            yield
        finally:
            if own:
                self._sw.SetUserPreferenceStringValue(SW_FILE_LOCATIONS_MATERIALS, folders)

    # --- applying --------------------------------------------------------------

    @staticmethod
    def _first(value) -> str:
        return (value[0] if isinstance(value, (list, tuple)) else value) or ""

    def _part_docs(self, components: list | None) -> list:
        """(part document, label, configuration) for the active part, or for an assembly's named components."""
        model = self._require_part_or_assembly()
        if int(model.GetType()) == SW_DOC_PART:
            if components:
                raise SolidWorksError("components is for an assembly; the active document is a part.")
            return [(model, model.GetTitle(), None)]
        asm = binding.wrap(model, self._mod.IAssemblyDoc)
        if not components:
            raise SolidWorksError("In an assembly, name the components (or ['all']).")
        chosen = self._components_named(asm, components)
        out, seen = [], set()
        for comp in chosen:
            for part in self._solid_parts(comp):
                doc = binding.wrap(part.GetModelDoc2(), self._mod.IModelDoc2)
                if doc is None:
                    raise SolidWorksError(f"'{part.Name2}' is not loaded; open it or resolve it first.")
                key = (doc.GetPathName() or doc.GetTitle(), part.ReferencedConfiguration)
                if key not in seen:
                    seen.add(key)
                    out.append((doc, part.Name2, part.ReferencedConfiguration))
        return out

    def _components_named(self, asm, names: list) -> list:
        """'bracket-2' is one instance, 'bracket' every instance of it, 'all' everything."""
        everything, out = self._components(asm), []
        for name in names:
            same = [c for c in everything if c.Name2.rpartition("-")[0].lower() == str(name).lower()]
            out += everything if str(name).lower() == "all" else same or [self._component_by_name(asm, name)]
        return out

    def _mass_of(self, doc) -> dict:
        ext = binding.wrap(doc.Extension, self._mod.IModelDocExtension)
        mp = binding.wrap(ext.CreateMassProperty(), self._mod.IMassProperty)
        mp.UseSystemUnits = True
        return {"mass_kg": round(mp.Mass, 9), "density_kg_m3": round(mp.Density, 4)}

    def apply_material(self, name: str, bodies: list | None = None, components: list | None = None,
                       configurations: list | None = None, database: str | None = None,
                       density_kg_m3: float | None = None) -> dict:
        """Put a material on the part, on some of its bodies, or on parts of the active assembly."""
        if density_kg_m3 is None:
            return self._apply_material(self._find_material(name, database), bodies, components, configurations)
        if database:
            raise SolidWorksError("Give a database or a density_kg_m3, not both.")
        with self._one_off_material(name, density_kg_m3) as material:
            return self._apply_material(material, bodies, components, configurations)

    def _apply_material(self, material: dict, bodies: list | None, components: list | None,
                        configurations: list | None) -> dict:
        path, exact = material["database"], material["name"]
        docs = self._part_docs(components)
        if bodies and components:
            raise SolidWorksError("Open the part to give its bodies materials of their own.")
        done = []
        with self._database_visible(path, ours=path == OWN_DATABASE or material["category"] == "Density only"):
            for doc, label, referenced in docs:
                part = binding.wrap(doc, self._mod.IPartDoc)
                existing = list(doc.GetConfigurationNames() or ())
                configs = configurations or ([referenced] if referenced else [""])
                missing = [c for c in configs if c and c not in existing]
                if missing:
                    raise SolidWorksError(f"'{label}' has no configuration {', '.join(missing)} (it has {', '.join(existing)}).")
                before = self._mass_of(doc)
                for config in configs:
                    if bodies:
                        self._material_on_bodies(part, bodies, config, path, exact)
                    else:
                        part.SetMaterialPropertyName2(config, path, exact)
                        got = self._first(part.GetMaterialPropertyName2(config))
                        if got.lower() != exact.lower():
                            raise SolidWorksError(f"'{label}' did not take '{exact}' (it has '{got or 'no material'}').")
                doc.ForceRebuild3(False)
                done.append({"part": label, "configurations": [c for c in configs if c] or ["active"],
                             **({"bodies": bodies} if bodies else {}), "before": before, "after": self._mass_of(doc)})
        if not bodies:
            for entry in done:
                want = material.get("density_kg_m3")
                own = self._bodies_with_own(next(d for d, label, _ in docs if label == entry["part"]))
                if own:
                    entry["note"] = f"These bodies keep a material of their own: {', '.join(own)}."
                elif want and not configurations and abs(entry["after"]["density_kg_m3"] - want) > max(0.01, 1e-4 * want):
                    entry["note"] = (f"The mass uses {entry['after']['density_kg_m3']:g} kg/m3, not the material's {want:g}: "
                                     "check for a mass override.")
        return {"ok": True, "material": exact, "category": material["category"], "applied": done,
                **({"unsaved": "The part files changed; save them (or the assembly) to keep it."} if components else {})}

    def _material_on_bodies(self, part, bodies: list, config: str, path: str, exact: str) -> None:
        config = config or self._active_configuration(part)  # a body takes no '' for the active one
        for body in self._selected_bodies(part, bodies):
            status = int(body.SetMaterialProperty(config, path, exact))
            got = self._first(body.GetMaterialPropertyName(config))
            if status != 1 or got.lower() != exact.lower():
                raise SolidWorksError(f"Body '{body.Name}' did not take '{exact}': {BODY_ERRORS.get(status, f'status {status}')}.")

    def _selected_bodies(self, doc, names: list):
        """The named solid bodies, one at a time. GetBodies2 hands out copies: a material set on
        one answers 'no error' and changes nothing; the selected body is the real one."""
        model = binding.wrap(doc, self._mod.IModelDoc2)
        there = [binding.wrap(b, self._mod.IBody2).Name
                 for b in (binding.wrap(doc, self._mod.IPartDoc).GetBodies2(0, False) or ())]
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        picker = binding.wrap(model.SelectionManager, self._mod.ISelectionMgr)
        for wanted in names:
            exact = next((n for n in there if n.lower() == str(wanted).lower()), None)
            if exact is None:
                raise SolidWorksError(f"No solid body '{wanted}' (there are: {', '.join(there)}).")
            model.ClearSelection2(True)
            if not ext.SelectByID2(exact, "SOLIDBODY", 0, 0, 0, False, 0, None, 0):
                raise SolidWorksError(f"SolidWorks could not select the body '{exact}'.")
            body = binding.wrap(picker.GetSelectedObject6(1, -1), self._mod.IBody2)
            try:
                yield body
            finally:
                model.ClearSelection2(True)

    def _active_configuration(self, doc) -> str:
        model = binding.wrap(doc, self._mod.IModelDoc2)
        return binding.wrap(model.GetActiveConfiguration(), self._mod.IConfiguration).Name

    def _bodies_with_own(self, doc) -> list:
        part = binding.wrap(doc, self._mod.IPartDoc)
        whole = self._first(part.GetMaterialPropertyName2(""))
        bodies = [binding.wrap(b, self._mod.IBody2) for b in (part.GetBodies2(0, False) or ())]
        config = self._active_configuration(doc)
        return [b.Name for b in bodies if self._first(b.GetMaterialPropertyName(config)) not in ("", whole)]

    def get_materials(self) -> dict:
        """The material and mass of the active part and its bodies, or of every part in the assembly."""
        model = self._require_part_or_assembly()
        whole = int(model.GetType()) == SW_DOC_PART
        out = []
        for doc, label, config in self._part_docs(None if whole else ["all"]):
            part = binding.wrap(doc, self._mod.IPartDoc)
            entry = {"part": label, "material": self._first(part.GetMaterialPropertyName2(config or "")) or None,
                     **self._mass_of(doc)}
            own = {b.Name: self._first(b.GetMaterialPropertyName(config or self._active_configuration(doc))) for b in
                   (binding.wrap(b, self._mod.IBody2) for b in (part.GetBodies2(0, False) or ()))}
            own = {n: m for n, m in own.items() if m and m != entry["material"]}
            if own:
                entry["body_materials"] = own
            out.append(entry)
        return {"ok": True, "parts": out,
                "without_material": [e["part"] for e in out if not e["material"] and "body_materials" not in e]}

    def remove_material(self, bodies: list | None = None, components: list | None = None) -> dict:
        """Take the material off again (density goes back to the 1000 kg/m3 default)."""
        if bodies and components:
            raise SolidWorksError("Open the part to clear its bodies.")
        done = []
        for doc, label, config in self._part_docs(components):
            part = binding.wrap(doc, self._mod.IPartDoc)
            if bodies:
                config = self._active_configuration(doc)
                for body in self._selected_bodies(doc, bodies):
                    body.SetMaterialProperty(config, "", "")
                    if self._first(body.GetMaterialPropertyName(config)):
                        raise SolidWorksError(f"SolidWorks kept the material on the body '{body.Name}'.")
            else:
                part.SetMaterialPropertyName2(config or "", "", "")
                if self._first(part.GetMaterialPropertyName2(config or "")):
                    raise SolidWorksError(f"SolidWorks kept the material on '{label}'.")
            doc.ForceRebuild3(False)
            done.append({"part": label, **self._mass_of(doc)})
        return {"ok": True, "removed_from": done}

    # --- appearances -----------------------------------------------------------

    def _appearance_root(self) -> str:
        return os.path.join(self._ensure().GetExecutablePath(), "data", "graphics", "Materials")

    def _appearances(self) -> dict:
        """{'metal/aluminum/polished aluminum': file} of the appearances SolidWorks ships."""
        if "_appearance_cache" not in self.__dict__:
            root, found = self._appearance_root(), {}
            for folder, _, files in os.walk(root):
                for f in files:
                    if f.lower().endswith(".p2m"):
                        rel = os.path.relpath(os.path.join(folder, f), root)
                        found[os.path.splitext(rel)[0].replace("\\", "/").lower()] = os.path.join(folder, f)
            self._appearance_cache = found
        return self._appearance_cache

    def list_appearances(self, search: str = "", limit: int = 40) -> dict:
        words = search.lower().split()
        found = sorted(k for k in self._appearances() if all(w in k for w in words))
        return {"ok": True, "count": len(found), "appearances": found[:limit],
                "groups": sorted({k.split("/")[0] for k in self._appearances() if "/" in k})}

    def _appearance_file(self, name: str) -> str:
        shipped, key = self._appearances(), name.strip().replace("\\", "/").lower().removesuffix(".p2m").strip("/")
        if os.path.isfile(name) and name.lower().endswith(".p2m"):
            return name
        hits = [p for k, p in shipped.items() if k == key] or [p for k, p in sorted(shipped.items()) if k.rsplit("/", 1)[-1] == key]
        if not hits:
            near = [k for k in sorted(shipped) if all(w in k for w in key.split())][:6]
            raise SolidWorksError(f"No appearance '{name}'. Close: {', '.join(near) or 'none'}; list_appearances searches them.")
        return hits[0]

    def _appearance_targets(self, faces_mm, bodies, features, components) -> tuple:
        model = self._require_part_or_assembly()
        if int(model.GetType()) == SW_DOC_ASSEMBLY:
            if faces_mm or bodies or features:
                raise SolidWorksError("In an assembly, colour components; open the part for its faces, bodies or features.")
            if not components:
                raise SolidWorksError("Name the components to colour.")
            asm = binding.wrap(model, self._mod.IAssemblyDoc)
            found = self._components_named(asm, components)
            return found, [c.Name2 for c in found]
        if components:
            raise SolidWorksError("components is for an assembly; the active document is a part.")
        from .session_surfaces import _points
        targets, labels = [], []
        for p in _points(faces_mm, "faces_mm") if faces_mm else ():
            targets.append(self._near("face", p))
            labels.append(f"face at {p}")
        for b in bodies or ():
            targets.append(self._body_by_name(b))
            labels.append(f"body {b}")
        for f in features or ():
            targets.append(self._feature_by_name(f))
            labels.append(f"feature {f}")
        return (targets, labels) if targets else ([model], ["the whole part"])

    def _look_values(self, target) -> list | None:
        """The nine colour values an entity has of its own (None: it shows what lies under it)."""
        kind = type(target).__name__
        values = (target.MaterialPropertyValues if kind == "IModelDoc2" else
                  target.MaterialPropertyValues2 if kind == "IBody2" else
                  target.GetMaterialPropertyValues2(SW_ALL_CONFIGURATIONS, None))
        return [float(v) for v in values] if values and values[0] >= 0 else None

    def _look_below(self, target) -> list | None:
        """The colour values an entity shows: its own, else those of its part."""
        below = target.GetModelDoc2() if type(target).__name__ == "IComponent2" else self._model
        below = binding.wrap(below, self._mod.IModelDoc2)
        return self._look_values(target) or (self._look_values(below) if below is not None else None)

    def _set_look_values(self, target, values: list) -> None:
        kind, doubles = type(target).__name__, self._doubles(values)
        if kind == "IModelDoc2":
            target.MaterialPropertyValues = doubles
        elif kind == "IBody2":
            target.MaterialPropertyValues2 = doubles
        else:
            target.SetMaterialPropertyValues2(doubles, SW_ALL_CONFIGURATIONS, None)

    def apply_appearance(self, appearance: str | None = None, rgb: list | None = None, faces_mm: list | None = None,
                         bodies: list | None = None, features: list | None = None, components: list | None = None,
                         transparency: float | None = None, this_display_state: bool = False) -> dict:
        """Colour or finish faces, bodies, features, components or the whole part; mass is not touched.
        A colour with a finish tints it. this_display_state leaves the other display states as they are."""
        if appearance is None and rgb is None and transparency is None:
            raise SolidWorksError("Give an appearance name, an rgb colour or a transparency.")
        self._appearance_values(self._DEFAULT_APPEARANCE, rgb, transparency)  # refuses values out of range
        rgb = None if rgb is None else [round(c) for c in rgb]
        path = self._appearance_file(appearance) if appearance else None
        targets, labels = self._appearance_targets(faces_mm, bodies, features, components)
        if this_display_state and not path:  # colour values go to every display state, an appearance need not
            path = self._appearance_file("color")
            if rgb is None:
                looks = {tuple(round(255 * v) for v in (self._look_below(t) or self._DEFAULT_APPEARANCE)[:3]) for t in targets}
                if len(looks) > 1:
                    raise SolidWorksError("These have different colours now: give rgb too, or change them one at a time.")
                rgb = list(looks.pop())
        ext = binding.wrap(self._model.Extension, self._mod.IModelDocExtension)
        if path:
            look = binding.wrap(ext.CreateRenderMaterial(path), self._mod.IRenderMaterial)
            if look is None:
                raise SolidWorksError(f"SolidWorks could not load '{path}'.")
            if rgb is not None:  # a library finish keeps its own colour unless its colour form is set as well
                look.ColorForm = SW_TWO_COLOURS
                look.PrimaryColor = look.SecondaryColor = look.TertiaryColor = rgb[0] | rgb[1] << 8 | rgb[2] << 16
            if transparency is not None:
                look.Transparency = float(transparency)
            for target, label in zip(targets, labels):
                if not look.AddEntity(target._oleobj_):
                    raise SolidWorksError(f"SolidWorks could not put an appearance on {label}.")
            if not self._first_of(ext.AddDisplayStateSpecificRenderMaterial(
                    look, SW_THIS_DISPLAY_STATE if this_display_state else SW_ALL_DISPLAY_STATES, None)):
                raise SolidWorksError("SolidWorks did not take the appearance.")
            name = os.path.splitext(os.path.basename(path))[0]
            if not any(a["appearance"].lower() == name.lower() and (rgb is None or a["rgb"] == list(rgb))
                       and (transparency is None or abs(a["transparency"] - transparency) < 0.01)
                       for a in self.list_applied_appearances()["applied"]):
                raise SolidWorksError(f"The appearance '{name}' did not stay on as asked.")
        else:  # a plain colour; on a body or face these values would replace a finish
            for target, label in zip(targets, labels):
                current = self._look_below(target) or self._DEFAULT_APPEARANCE
                values = self._appearance_values(current, rgb, transparency)
                self._set_look_values(target, values)
                stored = self._look_values(target)
                if stored is None or any(abs(a - b) > 1.01 / 255 for a, b in zip(stored, values)):
                    raise SolidWorksError(f"SolidWorks did not take the colour on {label}: it reads {stored}.")
        self._model.GraphicsRedraw2()
        return {"ok": True, "on": labels, **({"appearance": os.path.splitext(os.path.basename(path))[0]} if path else {}),
                **({"rgb": rgb} if rgb is not None else {}),
                **({"transparency": transparency} if transparency is not None else {}),
                **({"display_state": self.display_state()["current"]} if this_display_state else {}),
                "applied": self.list_applied_appearances()["applied"]}

    @staticmethod
    def _first_of(answer):
        return answer[0] if isinstance(answer, (list, tuple)) else answer

    def list_applied_appearances(self) -> dict:
        model = self._require_part_or_assembly()
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        out = []
        for raw in ext.GetRenderMaterials2(SW_ALL_DISPLAY_STATES, None) or ():
            look = binding.wrap(raw, self._mod.IRenderMaterial)
            colour = int(look.PrimaryColor)
            out.append({"appearance": os.path.splitext(os.path.basename(look.FileName or ""))[0],
                        "rgb": [colour & 255, colour >> 8 & 255, colour >> 16 & 255],
                        "transparency": round(look.Transparency, 3), "entities": int(look.GetEntitiesCount())})
        return {"ok": True, "applied": out}

    def remove_appearances(self, faces_mm: list | None = None, bodies: list | None = None,
                           features: list | None = None, components: list | None = None) -> dict:
        """Take face, body, feature or component colours off, so what lies under them shows again."""
        if not (faces_mm or bodies or features or components):
            raise SolidWorksError("Name the faces, bodies, features or components to clear.")
        targets, labels = self._appearance_targets(faces_mm, bodies, features, components)
        for target, label in zip(targets, labels):
            try:
                remove = target.RemoveMaterialProperty if type(target).__name__ == "IBody2" else target.RemoveMaterialProperty2
                remove(SW_ALL_CONFIGURATIONS, None)
            except (pythoncom.com_error, AttributeError) as exc:
                raise SolidWorksError(f"SolidWorks could not clear {label}: {exc}") from exc
        self._model.GraphicsRedraw2()
        return {"ok": True, "cleared": labels, "applied": self.list_applied_appearances()["applied"]}
