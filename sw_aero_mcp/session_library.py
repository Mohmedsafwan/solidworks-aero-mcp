"""SolidWorks' own libraries: finding what is installed, standard parts from Toolbox, library features, installed profiles."""

import glob
import os
import shutil

import pythoncom
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import mm_to_m

from . import toolbox
from .session_batch3 import _dispatches
from .session_fabrication import SW_DATA, _file_by_stem
from .session_surfaces import _point, _points

FEATURES = os.path.join(SW_DATA, "design library", "features")
PROFILES = os.path.join(SW_DATA, "weldment profiles")
KINDS = {"forming tools": (os.path.join(SW_DATA, "design library", "forming tools"), ("*.sldftp",)),
         "features": (FEATURES, ("*.sldlfp",)), "profiles": (PROFILES, ("*.sldlfp",)),
         "parts": (os.path.join(SW_DATA, "design library"), ("*.sldprt", "*.sldasm")),
         "sheet formats": (os.path.join(SW_DATA, "lang"), ("*.slddrt",)), "templates": (os.path.join(SW_DATA, "templates"), ("*.prtdot", "*.asmdot", "*.drwdot")),
         "thread profiles": (os.path.join(SW_DATA, "Thread Profiles"), ("*.sldlfp",))}
LIBRARY_FEATURE = 69  # swFmLibraryFeature
TOOLBOX_PLACES = (r"C:\SOLIDWORKS Data", r"C:\SOLIDWORKS Data 2025", r"C:\SolidWorks Data")


class LibraryTools:
    _toolbox = None

    def _tools(self) -> toolbox.Toolbox:
        if LibraryTools._toolbox is None:
            places = [p for p in (os.environ.get("SW_AERO_TOOLBOX"), *TOOLBOX_PLACES, *sorted(glob.glob(r"C:\SOLIDWORKS Data*"), reverse=True)) if p]
            root = next((p for p in places if glob.glob(os.path.join(p, "lang", "*", "swbrowser.sldedb"))), None)
            if root is None:
                raise SolidWorksError("No Toolbox found: it comes with SolidWorks Professional. Set SW_AERO_TOOLBOX to its folder if it lies elsewhere.")
            LibraryTools._toolbox = toolbox.Toolbox(root)
        return LibraryTools._toolbox

    def search_library(self, query: str = "", kind: str = "toolbox", limit: int = 40) -> dict:
        words = query.lower().replace("\\", "/").split()
        if kind == "toolbox":
            found = [{"item": i["item"], "title": i["title"], "standard": i["standard"], "units": "inch" if i["inch"] else "mm"} for i in self._tools().items(query)]
        elif kind in KINDS:
            folder, patterns = KINDS[kind]
            files = sorted({f for p in patterns for f in glob.glob(os.path.join(folder, "**", p), recursive=True) if not os.path.basename(f).startswith("~$")})
            found = [{"name": os.path.splitext(os.path.relpath(f, folder))[0].replace("\\", "/"), "path": f} for f in files
                     if all(w in os.path.relpath(f, folder).lower().replace("\\", "/") for w in words)]
        else:
            raise SolidWorksError(f"kind is toolbox, {', '.join(KINDS)}.")
        return {"ok": True, "kind": kind, "count": len(found), "found": found[:max(1, limit)]}

    def library_sizes(self, item: str, size: str | None = None) -> dict:
        """The sizes of a Toolbox item, the lengths of one of them, or the sizes in a profile or feature file."""
        if os.path.isfile(item):
            names = [str(n) for n in self._ensure().GetConfigurationNames(os.path.abspath(item)) or ()]
            return {"ok": True, "path": os.path.abspath(item), "count": len(names), "sizes": names}
        try:
            box = self._tools()
            if size is None:
                sizes = box.sizes(item)
                return {"ok": True, "item": item, "count": len(sizes), "sizes": sizes}
            try:
                r = box.resolve(item, size)
            except toolbox.ToolboxError as e:
                if not str(e).startswith("Give length: "):
                    raise
                lengths = str(e)[13:].rsplit(" (", 1)
                first = toolbox.number(lengths[0].split(",")[0])
                r = {**box.resolve(item, size, first), "lengths": lengths[0].split(", ")}
        except toolbox.ToolboxError as e:
            raise SolidWorksError(str(e)) from e
        factor = 25.4 if r["inch"] else 1.0
        return {"ok": True, "item": item, "title": r["title"], "size": size, "units": "inch" if r["inch"] else "mm",
                **({"lengths": r["lengths"]} if "lengths" in r else {}), "choices": r["choices"],
                "dimensions_mm": {n.split("@")[0]: round(v * factor, 4) for n, v, raw in r["dimensions"] if not raw}}

    def make_standard_part(self, item: str, size: str, path: str, length: float | None = None, choices: dict | None = None) -> dict:
        target = self._new_file(path, (".sldprt",))
        try:
            box = self._tools()
            r = box.resolve(item, size, length, choices)
            source = box.part_file(r["file"])
        except toolbox.ToolboxError as e:
            raise SolidWorksError(str(e)) from e
        sw = self._ensure()
        shutil.copyfile(source, target)  # the library's own file is never opened
        try:
            res = sw.OpenDoc6(target, 1, 1, "", 0, 0)
            model = binding.wrap(res[0] if isinstance(res, tuple) else res, self._mod.IModelDoc2)
            if model is None:
                raise SolidWorksError(f"SolidWorks could not open the copy of {os.path.basename(source)}.")
            self._model = model
            wide, known = (0.0254 if r["inch"] else 0.001), {f.Name.lower(): f for f in self._all_features(model)}
            for names, state in ((r["off"], 0), (r["on"], 1)):
                for n in names:
                    if n.lower() in known:
                        known[n.lower()].SetSuppression2(state, 1, None)
            missing = []
            for _ in range(2):  # a size far from the last one can stop half way: the second time everything around it fits
                missing = []
                for name, value, raw in r["dimensions"]:
                    dim = binding.wrap(model.Parameter(name), self._mod.IDimension)
                    if dim is None:
                        missing.append(name)
                    elif raw:
                        dim.SetValue3(value, 1, None)
                    elif self._dimension_unit(dim)[0] == "deg":
                        dim.SetSystemValue3(self._dimension_unit(dim)[1](value), 1, None)
                    else:
                        dim.SetSystemValue3(value * wide, 1, None)
                model.ForceRebuild3(False)
            wrong = [f.Name for f in self._all_features(model) if f.GetErrorCode2()[0] not in (0,) and not f.GetErrorCode2()[1]]
            off = [n for n, v, raw in r["dimensions"] if not raw and n not in missing
                   and self._dimension_unit(binding.wrap(model.Parameter(n), self._mod.IDimension))[0] == "mm"
                   and abs(binding.wrap(model.Parameter(n), self._mod.IDimension).SystemValue - v * wide) > 1e-7]
            if wrong or off or not self._all_bodies("solid"):
                raise SolidWorksError(f"SolidWorks could not build this size ({', '.join((wrong or off)[:5]) or 'no body'}).")
            ext = self._ext()
            ext.ToolboxPartType = 0  # an ordinary part from now on: Toolbox leaves it alone
            label = r["name"] or f"{r['title']} {size}"
        except (SolidWorksError, pythoncom.com_error):
            self._drop_copy(target)
            raise
        for key, value in (("Description", r["designation"] or f"{r['title']} {size}" + (f" x {length:g}" if length else "")), ("Standard", r["standard"]), ("Size", label)):
            self.set_custom_properties({key: value})
        self.save_part(target)
        return {"ok": True, "path": target, "title": r["title"], "size": size, **({"length": length} if length is not None else {}),
                "units": "inch" if r["inch"] else "mm", "name": label, "choices": r["choices"], "bounding_box_mm": self._bounding_box(),
                **({"not_in_the_part": missing} if missing else {}), "note": "Saved and open; insert_component puts it in an assembly."}

    def _drop_copy(self, target: str) -> None:
        self._model = None
        self._sw.CloseDoc(target)
        if os.path.exists(target):
            os.remove(target)

    def _all_features(self, model) -> list:
        """Every feature of a document, those inside others too."""
        out, f = [], model.FirstFeature()
        while f is not None:
            f = binding.wrap(f, self._mod.IFeature)
            out.append(f)
            s = f.GetFirstSubFeature()
            while s is not None:
                s = binding.wrap(s, self._mod.IFeature)
                out.append(s)
                s = s.GetNextSubFeature()
            f = f.GetNextFeature()
        return out

    def insert_library_feature(self, feature: str, face_mm: list, size: str | None = None, references_mm: list | None = None,
                               offsets_mm: list | None = None, name: str | None = None) -> dict:
        self._require_part()
        path = _file_by_stem(FEATURES, "*.sldlfp", feature, "library feature")
        face = self._near("face", _point(face_mm, "face_mm"), "solid")
        volume, before = self._need_solid(), self._start()
        data = binding.wrap(self._fm().CreateDefinition(LIBRARY_FEATURE), self._mod.ILibraryFeatureData)
        if data is None or not data.Initialize(path):
            raise SolidWorksError(f"SolidWorks could not read {path}.")
        sizes = [str(c) for c in data.GetAllConfigurationNames() or ()]
        if size is None and len(sizes) > 1 and "Default" not in sizes:
            raise SolidWorksError(f"Give size: {', '.join(sizes[:60])}{' ...' if len(sizes) > 60 else ''}.")
        if size is not None and size not in sizes:
            near = [c for c in sizes if size.lower().replace(" ", "") in c.lower().replace(" ", "")]
            raise SolidWorksError(f"No size '{size}' (there are: {', '.join((near or sizes)[:60])}).")
        size = size or ("Default" if "Default" in sizes else sizes[0])
        data.ConfigurationName = size
        wanted = data.GetReferencesCount()
        places = data.GetDimensions(0, pythoncom.Missing)
        labels = list(places[1] or ()) if isinstance(places, tuple) else []
        points = _points(references_mm, "references_mm") if references_mm else []
        if points and len(points) != wanted:
            raise SolidWorksError(f"This feature takes {wanted} reference(s), each a point on an edge.")
        if offsets_mm is not None and (len(offsets_mm) != len(labels) or not points):
            raise SolidWorksError(f"offsets_mm takes {len(labels)} distance(s), one from each reference; give references_mm too.")
        self._select(face, False, 0)
        feat = binding.wrap(self._fm().CreateFeature(data), self._mod.IFeature)
        if feat is None:
            raise SolidWorksError("SolidWorks could not put it on that face: some features (grooves in a bore or on a shaft) can only be dropped by hand.")
        if points:
            d = binding.wrap(feat.GetDefinition(), self._mod.ILibraryFeatureData)
            if not d.AccessSelections(self._model, None):
                raise SolidWorksError("SolidWorks does not open the feature for editing.")
            d.ConfigurationName = size
            try:
                d.SetReferences(_dispatches([self._near("edge", p, "solid") for p in points]))
                for label, value in zip(labels, offsets_mm or ()):
                    if not d.SetDimension(0, label, mm_to_m(value)):
                        raise SolidWorksError(f"SolidWorks did not take the offset {value}.")
                changed = feat.ModifyDefinition(d, self._model, None)
            except pythoncom.com_error as e:
                d.ReleaseSelectionAccess()
                raise SolidWorksError("SolidWorks did not take these references: this feature wants others than edges.") from e
            if not changed:
                raise SolidWorksError("SolidWorks did not take these references.")
        self._model.ForceRebuild3(False)
        now = self._volume()
        if feat.GetErrorCode2()[0] or abs(now - volume) < 1e-6:
            hint = f" It takes {wanted} reference(s): points on edges it is measured from" + (f", and offsets for {', '.join(x.split('@')[0] for x in labels)}" if labels else "") if not points else ""
            raise SolidWorksError(f"The feature cut nothing or lost its place.{hint}")
        out = self._finish_feature(feat, name or os.path.splitext(os.path.basename(path))[0].title())
        return {**out, "size": size, "volume_change_mm3": round(now - volume, 3), "new_features": len(self._feature_names() - before)}
