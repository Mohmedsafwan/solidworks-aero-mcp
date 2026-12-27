"""How a model is shown and passed on: the look of the window, lights, moving pictures, traced paths, viewer files, other CAD
and mesh formats, annotation views for a drawing-less model."""

import glob
import math
import os
import shutil
import tempfile

from solidworks_mcp import binding
from solidworks_mcp.constants import SW_DOC_ASSEMBLY, SW_DOC_PART, SW_TOGGLE_DISPLAY_AXES, SW_TOGGLE_DISPLAY_PLANES, VIEWS
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import mm_to_m

from .gif import animated_gif
from .session_surfaces import _point

STYLES = {"wireframe": 1, "hidden lines removed": 2, "hidden lines visible": 3, "shaded": 4, "shaded with edges": 5}
VIEWER = {"pdf": "a 3D PDF", "glb": "glTF in one file, for AR, VR and web viewers", "ifc": "a building model", "sat": "ACIS",
          "eprt": "an eDrawings part", "easm": "an eDrawings assembly", "wrl": "VRML", "vda": "VDA-FS", "amf": "a 3D print", "ply": "a mesh",
          "xaml": "Microsoft XAML", "3dxml": "3DXML"}
MESHES = (".stl", ".obj", ".off", ".ply", ".ply2", ".3mf", ".glb", ".gltf")
OPENS = (".sat", ".vda", ".ifc", ".jt", ".catpart", ".catproduct", ".cgr", ".ipt", ".iam", ".par", ".psm", ".asm", ".prt", ".3dm", *MESHES)
MESH_KIND, MESH_UNIT = 208, 210  # swImportStlVrmlModelType, swImportStlVrmlUnits
UNITS = {"mm": 0, "cm": 1, "m": 2, "in": 3, "ft": 4}
DIRECTIONAL = 4
MOST_FRAMES = 120


def path_facts(points: list) -> dict:
    """The length, the box and the farthest distance between two points of a path; pure."""
    box = [[min(p[i] for p in points) for i in range(3)], [max(p[i] for p in points) for i in range(3)]]
    return {"length_mm": round(sum(math.dist(a, b) for a, b in zip(points, points[1:])), 3),
            "box_mm": [[round(c, 3) for c in b] for b in box],
            "widest_mm": round(max(math.dist(a, b) for a in points for b in points), 3)}


def carried(point: list, before: list, after: list) -> list:
    """Where a point fixed to a component goes when its transform (16 numbers, metres) changes; pure, mm."""
    shift = [point[i] - before[9 + i] * 1000 for i in range(3)]
    local = [sum(shift[k] * before[3 * i + k] for k in range(3)) for i in range(3)]
    return [sum(local[i] * after[3 * i + k] for i in range(3)) + after[9 + k] * 1000 for k in range(3)]


class ShowTools:
    def _window(self):
        return binding.wrap(self._model.ActiveView, self._mod.IModelView)

    # --- the look of the window ---------------------------------------------------------

    def set_display(self, style: str | None = None, perspective: float | None = None, scene: str | None = None) -> dict:
        model = self._require_part_or_assembly()
        if style is None and perspective is None and scene is None:
            raise SolidWorksError("Give style, perspective or scene.")
        if style is not None and style not in STYLES:
            raise SolidWorksError(f"style is one of {', '.join(STYLES)}.")
        if perspective is not None and perspective and not 0.3 <= perspective <= 10:
            raise SolidWorksError("perspective is how many object sizes away the eye is, 0.3 to 10; 0 turns it off.")
        found = None
        if scene is not None:
            folder = os.path.join(self._sw.GetExecutablePath(), "data", "graphics", "Scenes")
            files = sorted(glob.glob(os.path.join(folder, "**", "*.p2s"), recursive=True))
            found = scene if os.path.isfile(scene) else next((f for f in files if scene.lower() in os.path.basename(f).lower()), None)
            if found is None:
                raise SolidWorksError(f"No scene '{scene}': {', '.join(os.path.splitext(os.path.basename(f))[0] for f in files)}.")
        self._wake_all()
        view, out = self._window(), {"ok": True}
        if style is not None:
            view.DisplayMode = STYLES[style]
            if view.DisplayMode != STYLES[style]:
                raise SolidWorksError("SolidWorks did not change the style.")
            out["style"] = style
        if perspective is not None:
            view.RemovePerspective()
            if perspective:
                view.AddPerspective()
                view.ObjectSizesAway = float(perspective)
            if bool(view.HasPerspective()) != bool(perspective):
                raise SolidWorksError("SolidWorks did not change the perspective.")
            out["perspective"] = round(view.ObjectSizesAway, 3) if perspective else 0
        if found is not None:
            if not self._ext().InsertScene(found):
                raise SolidWorksError(f"SolidWorks could not show the scene {found}.")
            out["scene"] = os.path.splitext(os.path.basename(found))[0]
        model.GraphicsRedraw2()
        return out

    def _lights(self) -> list:
        m, out = self._model, []
        for i in range(m.GetLightSourceCount()):
            v = m.LightSourcePropertyValues(i)
            colour = [round(c * 255) for c in v[2:5]]
            out.append({"name": m.LightSourceUserName(i), "kind": m.GetLightSourceName(i).split("-")[0].lower(), "rgb": colour,
                        "brightness": round(v[1], 3), "from_direction": [round(c, 4) for c in v[5:8]]})
        return out

    def list_lights(self) -> dict:
        self._require_part_or_assembly()
        return {"ok": True, "lights": self._lights()}

    def set_light(self, name: str, from_direction: list | None = None, rgb: list = (255, 255, 255), brightness: float = 0.7,
                  delete: bool = False) -> dict:
        model = self._require_part_or_assembly()
        names = [e["name"] for e in self._lights()]
        if delete:
            if name not in names:
                raise SolidWorksError(f"No light '{name}' (there are: {', '.join(names)}).")
            model.DeleteLightSource(names.index(name))
            if name in [e["name"] for e in self._lights()]:
                raise SolidWorksError("SolidWorks keeps this light.")
            return {"ok": True, "deleted": name, "lights": self._lights()}
        way = _point(from_direction, "from_direction")
        size = math.hypot(*way)
        if size < 1e-9 or not 0 <= brightness <= 1 or len(rgb) != 3 or not all(0 <= c <= 255 for c in rgb):
            raise SolidWorksError("from_direction is where the light comes from, brightness 0 to 1, rgb three numbers 0 to 255.")
        if name in names:
            raise SolidWorksError(f"There is a light '{name}' already: delete it first.")
        used = {model.GetLightSourceName(i) for i in range(model.GetLightSourceCount())}
        ident = next(f"Directional-{k}" for k in range(5, 100) if f"Directional-{k}" not in used)
        if not model.AddLightSource(ident, DIRECTIONAL, name):
            raise SolidWorksError("SolidWorks did not add the light.")
        colour = int(rgb[0]) | int(rgb[1]) << 8 | int(rgb[2]) << 16
        model.SetLightSourcePropertyValuesVB(ident, DIRECTIONAL, float(brightness), colour, 1.0, *(c / size for c in way),
                                             0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.2, 0.0, False)
        model.GraphicsRedraw2()
        lights = self._lights()
        if name not in [e["name"] for e in lights]:
            raise SolidWorksError("SolidWorks did not keep the light.")
        return {"ok": True, "light": next(e for e in lights if e["name"] == name), "lights": lights}

    # --- moving pictures ----------------------------------------------------------------

    def animate(self, path: str, motion: str = "turntable", dimension: str | None = None, values: list | None = None,
                view: str = "iso", frames: int = 36, seconds: float = 4.0, width: int = 640, height: int = 400,
                back_and_forth: bool = False) -> dict:
        model = self._require_part_or_assembly()
        target = self._new_file(path, (".gif",))
        if motion not in ("turntable", "explode", "joint"):
            raise SolidWorksError("motion is turntable, explode or joint.")
        if view not in VIEWS:
            raise SolidWorksError(f"view is one of {', '.join(VIEWS)}.")
        if not 2 <= frames <= MOST_FRAMES or not 100 <= width <= 1280 or not 100 <= height <= 960 or seconds <= 0:
            raise SolidWorksError(f"2 to {MOST_FRAMES} frames, 100 to 1280 x 960 pixels, a time above 0.")
        if motion == "joint" and (dimension is None or not values or len(values) != 2):
            raise SolidWorksError("joint needs the dimension of an angle or distance mate and values [from, to].")
        depth, self._quiet_depth = self._quiet_depth, 0  # what is measured on the way must not still the window again
        self._wake_all()
        folder, win, pictures = tempfile.mkdtemp(prefix="sw_aero_gif_"), self._window(), []

        def snap():
            file = os.path.join(folder, f"{len(pictures)}.bmp")
            model.GraphicsRedraw2()
            if not model.SaveBMP(file, width, height):
                raise SolidWorksError("SolidWorks did not write a picture.")
            with open(file, "rb") as f:
                pictures.append(f.read())
        ext, shown = self._ext(), {}
        try:
            for toggle in (SW_TOGGLE_DISPLAY_PLANES, SW_TOGGLE_DISPLAY_AXES, 6):  # planes, axes and origins run through the picture
                shown[toggle] = bool(ext.GetUserPreferenceToggle(toggle, 0))
                ext.SetUserPreferenceToggle(toggle, 0, False)
            model.ShowNamedView2("", VIEWS[view])
            if motion == "turntable":
                model.ViewZoomtofit2()
                win.Scale2 = win.Scale2 * 0.8  # corners swing out while it turns
                box = self._bounding_box() if int(model.GetType()) == SW_DOC_PART else self.get_assembly_bounding_box()["bounding_box_mm"]
                mid = [mm_to_m((a + b) / 2) for a, b in zip(box["min_mm"], box["max_mm"])]
                for _ in range(frames):
                    snap()
                    win.RotateAboutAxis(2 * math.pi / frames, *mid, 0.0, 1.0, 0.0)
            elif motion == "explode":
                self._animate_explode(frames, snap)
            else:
                self._animate_joint(dimension, values, frames, snap, win)
        finally:
            for toggle, value in shown.items():
                ext.SetUserPreferenceToggle(toggle, 0, value)
            self._quiet_depth = depth
            shutil.rmtree(folder, ignore_errors=True)
        order = pictures + pictures[-2:0:-1] if back_and_forth and motion != "turntable" else pictures
        with open(target, "wb") as f:
            f.write(animated_gif(order, seconds / len(pictures)))
        return {"ok": True, "path": target, "frames": len(order), "bytes": os.path.getsize(target)}

    def _animate_explode(self, frames: int, snap) -> None:
        asm = self._require_assembly()
        cfg = binding.wrap(self._model.GetActiveConfiguration(), self._mod.IConfiguration)
        names = list(asm.GetExplodedViewNames2(cfg.Name) or ())
        if not names:
            raise SolidWorksError("This configuration has no exploded view: explode makes one.")
        was = bool(self._model.IsExploded())
        asm.ShowExploded2(True, names[0])
        steps = [binding.wrap(cfg.GetExplodeStep(k), self._mod.IExplodeStep) for k in range(cfg.GetNumberOfExplodeSteps())]
        full = [st.ExplodeDistance for st in steps]
        try:
            self._model.ViewZoomtofit2()
            for k in range(frames):
                part = len(steps) * k / (frames - 1)  # the steps one after the other, as they are listed
                for i, (st, d) in enumerate(zip(steps, full)):
                    st.ExplodeDistance = max(1e-6, d * min(1.0, max(0.0, part - i)))
                self._model.ForceRebuild3(False)
                snap()
        finally:
            for st, d in zip(steps, full):
                st.ExplodeDistance = d
            asm.ShowExploded2(was, names[0])
            self._model.ForceRebuild3(False)

    def _animate_joint(self, dimension: str, values: list, frames: int, snap, win) -> None:
        self._require_assembly()
        self._refuse_broken_mates()
        dim = self._dimension(dimension)
        unit, to_system, _ = self._dimension_unit(dim)
        original = dim.SystemValue
        at = [values[0] + (values[1] - values[0]) * k / (frames - 1) for k in range(frames)]
        try:
            views = []
            for value in (at[0], at[frames // 2], at[-1]):  # the window stays put and takes in the whole motion
                self._write_dimension(dim, to_system(self._joint_angle(dim, unit, value)))
                self._model.ViewZoomtofit2()
                views.append((win.Scale2, win.Translation3))
            win.Scale2, win.Translation3 = min(views, key=lambda v: v[0])
            win.Scale2 = win.Scale2 * 0.85
            for value in at:
                self._write_dimension(dim, to_system(self._joint_angle(dim, unit, value)))
                snap()
        finally:
            self._write_dimension(dim, original)

    def trace_path(self, dimension: str, values: list, component: str, point_mm: list) -> dict:
        asm = self._require_assembly()
        point = _point(point_mm, "point_mm")
        if not values or len(values) < 2:
            raise SolidWorksError("Give two or more values to step through.")
        self._refuse_broken_mates()
        comp, dim = self._component_by_name(asm, component), self._dimension(dimension)
        unit, to_system, from_system = self._dimension_unit(dim)
        original, home, path = dim.SystemValue, list(self._transform_data(comp)), []
        try:
            for value in values:
                goal = self._joint_angle(dim, unit, value)
                self._write_dimension(dim, to_system(goal))
                if abs(from_system(dim.SystemValue) - goal) > 1e-6:
                    raise SolidWorksError(f"'{dimension}' did not take {value:g} {unit}.")
                path.append(carried(point, home, list(self._transform_data(comp))))
        finally:
            self._write_dimension(dim, original)
        facts = path_facts(path)
        if facts["widest_mm"] < 1e-6:
            raise SolidWorksError(f"'{component}' did not move.")
        return {"ok": True, "component": component, **facts,
                "path": [{f"value_{unit}": v, "at_mm": [round(c, 4) for c in p]} for v, p in zip(values, path)]}

    # --- passing it on, taking it in ----------------------------------------------------

    def export_3d(self, path: str) -> dict:
        model = self._require_part_or_assembly()
        kind = os.path.splitext(path)[1].lstrip(".").lower()
        if kind not in VIEWER:
            raise SolidWorksError(f"path ends in one of {', '.join('.' + k for k in VIEWER)}; export writes STEP, IGES, Parasolid and STL.")
        if kind == ("easm" if int(model.GetType()) == SW_DOC_PART else "eprt"):
            raise SolidWorksError("A part becomes an .eprt, an assembly an .easm.")
        target = self._new_file(path, ("." + kind,))
        self._wake_all()  # viewer files take the colours and the mesh from the window
        data = None
        if kind == "pdf":
            data = binding.wrap(self._sw.GetExportFileData(1), self._mod.IExportPdfData)
            data.ExportAs3D = True
        before = {f for f in os.listdir(os.path.dirname(target))}
        res = self._ext().SaveAs3(target, 0, 1, data, None, 0, 0)
        new = [os.path.join(os.path.dirname(target), f) for f in os.listdir(os.path.dirname(target)) if f not in before]
        if not (res[0] if isinstance(res, tuple) else res) or not new:
            raise SolidWorksError(f"SolidWorks did not write the .{kind} ({res[1:] if isinstance(res, tuple) else res}).")
        return {"ok": True, "path": target if os.path.exists(target) else new[0], "is": VIEWER[kind], "bytes": sum(os.path.getsize(f) for f in new if os.path.isfile(f)),
                **({"files": new} if len(new) > 1 else {})}

    def import_file(self, path: str, mesh_as: str = "solid", unit: str = "mm") -> dict:
        full = os.path.abspath(path)
        kind = os.path.splitext(full)[1].lower()
        if not os.path.isfile(full):
            raise SolidWorksError(f"There is no file {full}.")
        if kind not in OPENS:
            raise SolidWorksError(f"This opens {', '.join(OPENS)}; open_part and open_assembly open SolidWorks, STEP, IGES and Parasolid files.")
        if mesh_as not in ("solid", "surface", "picture") or unit not in UNITS:
            raise SolidWorksError(f"mesh_as is solid, surface or picture; unit is {', '.join(UNITS)}.")
        sw, before = self._ensure(), {d.GetTitle() for d in self._open_documents()}
        old = {k: sw.GetUserPreferenceIntegerValue(k) for k in (MESH_KIND, MESH_UNIT)}
        if kind in MESHES:
            sw.SetUserPreferenceIntegerValue(MESH_KIND, {"solid": 2, "surface": 1, "picture": 0}[mesh_as])
            sw.SetUserPreferenceIntegerValue(MESH_UNIT, UNITS[unit])
        try:
            res = sw.LoadFile4(full, "r", None, 0)
        finally:
            for k, v in old.items():
                sw.SetUserPreferenceIntegerValue(k, v)
        doc = binding.wrap(res[0] if isinstance(res, tuple) else res, self._mod.IModelDoc2)
        if doc is None:
            raise SolidWorksError(f"SolidWorks could not import {os.path.basename(full)}{self._close_new_documents(before)}")
        self._model = doc
        if int(doc.GetType()) == SW_DOC_ASSEMBLY:
            return {"ok": True, "document": doc.GetTitle(), "type": "assembly", "components": len(self._components(self._require_assembly()))}
        solids, sheets = self._all_bodies("solid"), self._all_bodies("surface")
        out = {"ok": True, "document": doc.GetTitle(), "type": "part", "solid_bodies": len(solids), "surface_bodies": len(sheets),
               "faces": sum(b.GetFaceCount() for b in solids + sheets)}
        if not solids and not sheets:
            return {**out, "note": "Only a picture of the shape came in: it can be looked at, not edited."}
        return {**out, "bounding_box_mm": self._bounding_box(), **({"volume_mm3": round(self._volume(), 3)} if solids else {})}

    def slice_model(self, plane: str = "front", first_mm: float = 0.0, spacing_mm: float = 10.0, count: int = 5, name: str = "Slice") -> dict:
        if not 1 <= count <= 60 or (count > 1 and abs(spacing_mm) < 1e-6):
            raise SolidWorksError("1 to 60 slices, a spacing other than 0.")
        made, empty = [], []
        for k in range(count):
            at = first_mm + k * spacing_mm
            try:
                r = self.add_section_sketch(plane, at, f"{name}{k + 1}")
            except SolidWorksError as e:
                if "does not cut through" not in str(e):
                    raise
                empty.append(at)
                continue
            made.append({"sketch": r["sketch"], "offset_mm": at})
        if not made:
            raise SolidWorksError("No slice meets the part.")
        return {"ok": True, "slices": made, **({"nothing_at_mm": empty} if empty else {})}

    # --- annotation views ---------------------------------------------------------------

    def annotation_views(self, add: str | None = None, face_mm: list | None = None, show: int | None = None) -> dict:
        self._require_part_or_assembly()
        way, ext, made = {"front": 1, "back": 2, "left": 3, "right": 4, "top": 5, "bottom": 6}, self._ext(), None
        if add is not None and add not in way:
            raise SolidWorksError(f"add is one of {', '.join(way)}; face_mm adds one that looks at a flat face.")
        if add is not None or face_mm is not None:
            count = ext.AnnotationViewCount
            face = None if face_mm is None else self._near("face", _point(face_mm, "face_mm"), "solid")
            made = ext.InsertAnnotationView(0 if face is not None else way[add], face, False, None, 0.0)
            if made is None or ext.AnnotationViewCount == count:
                raise SolidWorksError("SolidWorks did not add the view: it wants a flat face and has one view for each direction.")
        views = [binding.wrap(v, self._mod.IAnnotationView) for v in ext.AnnotationViews or ()]
        if show is not None:
            if not 1 <= show <= len(views):
                raise SolidWorksError(f"show is 1 to {len(views)}.")
            self._wake_all()
            views[show - 1].ActivateAndReorient()
        listed = []
        for k, v in enumerate(views, 1):
            turn = v.GetViewRotation()
            turn = list(binding.wrap(turn, self._mod.IMathTransform).ArrayData if hasattr(turn, "_oleobj_") else turn or ())
            listed.append({"number": k, "annotations": v.AnnotationCount, "shown": bool(v.IsShown()), "looks_along": [round(-c, 4) + 0.0 for c in turn[2:9:3]] or None})
        return {"ok": True, "views": listed, **({"showing": show} if show else {})}

    def picture_on_face(self, image: str, face_mm: list, scale: float = 1.0, angle_deg: float = 0.0) -> dict:
        self._require_part()
        full = os.path.abspath(image)
        if not os.path.isfile(full):
            raise SolidWorksError(f"There is no file {full}.")
        face = self._near("face", _point(face_mm, "face_mm"), "solid")
        texture = self._ext().CreateTexture(full, float(scale), float(angle_deg) % 360, False)
        if texture is None or not face.SetTexture(self._model.GetActiveConfiguration().Name, texture):
            raise SolidWorksError("SolidWorks did not take the picture (bmp, jpg, png or tif).")
        self._model.GraphicsRedraw2()
        return {"ok": True, "image": full, "scale": scale, "angle_deg": angle_deg}
