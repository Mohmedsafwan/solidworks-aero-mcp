"""Solid part features the other modules lack: internal volume, inserted, mirrored and simplified parts, shaped fillets,
patterns that fill a face or vary, stepped holes, tabs and slots, station planes, freeze, mate references."""

import math
import os

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from . import unfold as flat
from .session_surfaces import _point, _points

SHAPES = {"round": 0, "triangle": 3, "square": 4, "hexagon": 6}
LAYOUTS = ("staggered", "square", "rings")
BLEND = {"round": 0, "conic": 1, "smooth": 0}
ASYMMETRIC, CURVATURE = 16384, 256  # swFeatureFilletOptions_e
FM_VARIABLE = 107  # swFmDimPattern
FREEZE_AFTER, FREEZE_OFF, FREEZE_BAR = 3, 4, 461


def fill_points(size: list, spacing: float, layout: str = "staggered") -> list:
    """Places on a spacing that cover a rectangle [width, height] centred on 0, 0; pure, unit-tested."""
    w, h = size[0] / 2 + spacing, size[1] / 2 + spacing
    out = []
    if layout == "rings":
        r = 0
        while r * spacing <= math.hypot(w, h):
            n = max(1, round(2 * math.pi * r))
            out += [[r * spacing * math.cos(2 * math.pi * k / n), r * spacing * math.sin(2 * math.pi * k / n)] for k in range(n)]
            r += 1
        return out
    row = spacing * (math.sqrt(3) / 2 if layout == "staggered" else 1)
    for j in range(-int(h // row), int(h // row) + 1):
        shift = spacing / 2 if layout == "staggered" and j % 2 else 0.0
        out += [[i * spacing + shift, j * row] for i in range(-int(w // spacing) - 1, int(w // spacing) + 2)]
    return out


def outline(shape: str, size: float) -> list:
    """Corners of a shape of a given width across flats (a triangle: its height) round 0, 0; [] for a circle."""
    n = SHAPES[shape]
    if not n:
        return []
    across = size / 2 / math.cos(math.pi / n) if n != 3 else size * 2 / 3
    turn = {3: 90.0, 4: 45.0, 6: 30.0}[n]
    return [[across * math.cos(math.radians(turn + 360 * k / n)), across * math.sin(math.radians(turn + 360 * k / n))] for k in range(n)]


def stepped_profile(steps: list) -> tuple:
    """(half section [[radius, depth], ...] from the axis at the face to the axis at the bottom, volume) of a hole given as
    [diameter, depth] steps from the face, or [top diameter, depth, bottom diameter] for a cone; pure, unit-tested."""
    pts, volume, last = [[0.0, 0.0]], 0.0, 0.0
    for s in steps:
        if len(s) not in (2, 3) or min(s) < 0 or s[0] <= 0 or s[1] <= last:
            raise ValueError("steps are [diameter, depth from the face], deeper each time; a cone is [top diameter, depth, bottom diameter].")
        a, b, h = s[0] / 2, (s[2] if len(s) == 3 else s[0]) / 2, s[1] - last
        for p in ([a, last], [b, s[1]]):
            if math.dist(p, pts[-1]) > 1e-9:
                pts.append(p)
        volume += math.pi * h / 3 * (a * a + a * b + b * b)
        last = s[1]
    if pts[-1][0] > 0:
        pts.append([0.0, last])
    return pts, volume


class SolidTools:
    def internal_volume(self, planes: list | None = None, keep: bool = False, name: str = "InternalVolume") -> dict:
        body = self._one_solid()
        named = [self._named_plane(p)[0] for p in ([planes] if isinstance(planes, str) else planes or [])]
        volume = self._volume()
        before = self._start()
        body.Select2(False, self._mark(0))
        for p in named:
            p.Select2(True, 0)
        fm = self._fm()
        found = [binding.wrap(b, self._mod.IBody2) for b in fm.PreIntersect2(True, 1) or ()]
        every = [b.GetMassProperties(1.0)[3] * 1e9 for b in found]
        found = None
        own = min(range(len(every)), key=lambda k: abs(every[k] - volume), default=None)  # the wall itself is a region too
        if own is not None and abs(every[own] - volume) > 1e-6 * volume:
            own = None
        sizes = sorted((round(v, 4) for k, v in enumerate(every) if k != own), reverse=True)
        if not sizes:
            self._model.ClearSelection2(True)
            raise SolidWorksError("No closed space inside the part. Name planes that lie on its openings (add_plane, add_plane_from).")
        self._model.ClearSelection2(True)
        fm.PostIntersect(win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_BOOL, [k == own for k in range(len(every))]), False, False)
        out = {"ok": True, "volume_mm3": round(sum(sizes), 4), "litres": round(sum(sizes) / 1e6, 6), "spaces_mm3": sizes}
        made = self._made(before, "internal volume", name)
        new = [b.Name for b in self._part_bodies() if any(abs(b.GetMassProperties(1.0)[3] * 1e9 - v) < 1e-6 * v + 1e-4 for v in sizes)]
        if keep:
            return {**out, "feature": made["feature"], "bodies": new, "note": "The body of the fluid lies in the part: hide or delete it before mass reports."}
        self.delete_feature(made["feature"])
        if abs(self._volume() - volume) > 1e-6 * max(1.0, volume):
            raise SolidWorksError("The part did not come back as it was: use undo.")
        return out

    def insert_part(self, path: str, configuration: str = "", name: str = "InsertedPart") -> dict:
        self._require_part()
        target = os.path.abspath(path)
        if not os.path.isfile(target):
            raise SolidWorksError(f"No file {target}.")
        volume, old = self._volume(), {b.Name for b in self._all_bodies()}
        before = self._start()
        binding.wrap(self._model, self._mod.IPartDoc).InsertPart3(target, 1 | 4, configuration)  # solids and surfaces
        result = self._made(before, "inserted part", name, "Is it a SolidWorks part file?")
        return {**result, "bodies_added": [b.Name for b in self._all_bodies() if b.Name not in old],
                "volume_change_mm3": round(self._volume() - volume, 4)}

    def mirror_part(self, path: str, plane: str = "right", keep_open: bool = False) -> dict:
        target = self._new_file(path, (".sldprt",))
        volume = self._need_solid()
        title = self._model.GetTitle()
        if not self._model.GetPathName():
            raise SolidWorksError("save_part this part first: the mirrored part is linked to its file.")
        ref, label = self._named_plane(plane)
        self._model.ClearSelection2(True)
        ref.Select2(False, 0)
        known = {d.GetTitle() for d in self._open_documents()}
        binding.wrap(self._model, self._mod.IPartDoc).MirrorPart2(False, 1, pythoncom.Missing)
        doc = next((d for d in self._open_documents() if d.GetTitle() not in known), None)
        if doc is None:
            raise SolidWorksError(f"SolidWorks could not mirror the part about the {label}.")
        self._model = doc
        new_title = doc.GetTitle()
        try:
            got = self._volume()
            ok = binding.wrap(doc.Extension, self._mod.IModelDocExtension).SaveAs3(target, 0, 1, None, None, 0, 0)
            ok = ok[0] if isinstance(ok, tuple) else ok
            new_title = doc.GetTitle()
            if not ok or not os.path.isfile(target) or abs(got - volume) > 1e-5 * volume:
                raise SolidWorksError(f"The mirrored part did not come out right ({got:.3f} mm3 for {volume:.3f}).")
        except Exception:
            doc = self._model = None
            self._sw.CloseDoc(new_title)
            self._sw.ActivateDoc3(title, False, 1, 0)
            raise
        if not keep_open:
            doc = self._model = None
            self._sw.CloseDoc(new_title)
            self._sw.ActivateDoc3(title, False, 1, 0)
        return {"ok": True, "path": target, "volume_mm3": round(got, 4), "active": new_title if keep_open else title,
                "note": "Linked to this part: it follows its changes."}

    def simplify_part(self, path: str) -> dict:
        target = self._new_file(path, (".sldprt",))
        volume, faces = self._need_solid(), sum(b.GetFaceCount() for b in self._part_bodies())
        if not self._ext().SaveDeFeaturedFile(target) or not os.path.isfile(target):
            raise SolidWorksError("SolidWorks could not write the simplified part.")
        return {"ok": True, "path": target, "bytes": os.path.getsize(target), "original_volume_mm3": round(volume, 4), "original_faces": faces,
                "note": "A dumb solid without history: small inner detail is removed, the outside stays."}

    def blend_edges(self, edges_mm: list, radius_mm: float, radius2_mm: float | None = None, shape: str = "round", rho: float = 0.5,
                    name: str = "Blend") -> dict:
        if shape not in BLEND:
            raise SolidWorksError(f"shape is one of {', '.join(BLEND)}.")
        if radius_mm <= 0 or (radius2_mm is not None and radius2_mm <= 0):
            raise SolidWorksError("The radii must be above 0.")
        if shape == "conic" and not 0.05 <= rho <= 0.95:
            raise SolidWorksError("rho lies between 0.05 (flat) and 0.95 (sharp); 0.4142 is close to a circle.")
        volume = self._need_solid()
        edges = [self._near("edge", p, "solid") for p in _points(edges_mm, "edges_mm")]
        before = self._start()
        for e in edges:
            self._select(e, True, 1)
        options = 1 | 2 | 64 | 128 | (ASYMMETRIC if radius2_mm is not None else 0) | (CURVATURE if shape == "smooth" else 0)
        self._fm().FeatureFillet3(options, mm_to_m(radius_mm), mm_to_m(radius2_mm or 0.0), rho if shape == "conic" else 0.0, 0, 0,
                                  BLEND[shape], None, None, None, None, None, None, None)
        return self._shaped(before, volume, "blend", name, "Does the radius fit beside the neighbouring faces?")

    # --- patterns -------------------------------------------------------------------

    def add_fill_pattern(self, face_mm: list, size_mm: float, spacing_mm: float, shape: str = "round", layout: str = "staggered",
                         margin_mm: float = 5.0, depth_mm: float | None = None, name: str = "FillPattern") -> dict:
        if shape not in SHAPES or layout not in LAYOUTS:
            raise SolidWorksError(f"shape is one of {', '.join(SHAPES)}; layout one of {', '.join(LAYOUTS)}.")
        if size_mm <= 0 or spacing_mm <= size_mm or margin_mm < 0:
            raise SolidWorksError("spacing_mm runs from centre to centre and must be above size_mm; margin_mm must not be negative.")
        volume = self._need_solid()
        face = self._near("face", face_mm, "solid")
        if not binding.wrap(face.GetSurface(), self._mod.ISurface).IsPlane():
            raise SolidWorksError("The face is not flat.")
        edges = [binding.wrap(e, self._mod.IEdge) for e in face.GetEdges() or ()]
        corners, area = outline(shape, size_mm), face.GetArea() * 1e6
        reach = max((math.hypot(*c) for c in corners), default=size_mm / 2)
        normal = [float(c) for c in face.Normal]
        u = flat.unit(flat.cross([0.0, 1.0, 0.0] if abs(normal[1]) < 0.9 else [0.0, 0.0, 1.0], normal))
        v = flat.cross(normal, u)
        seen = [[flat.dot(p, u), flat.dot(p, v)] for e in edges for p in self._edge_points(e)]
        low, high = [min(p[i] for p in seen) for i in (0, 1)], [max(p[i] for p in seen) for i in (0, 1)]
        away = flat.dot(_point(face_mm, "face_mm"), normal)
        middle = [(a + b) / 2 for a, b in zip(low, high)]
        if (high[0] - low[0]) * (high[1] - low[1]) / spacing_mm ** 2 > 3000:
            raise SolidWorksError("That makes thousands of openings: take a larger spacing or a smaller face.")
        places = []
        for a, b in fill_points([h - q for h, q in zip(high, low)], spacing_mm, layout):
            p = flat.add(flat.add(flat.mul(u, middle[0] + a), flat.mul(v, middle[1] + b)), flat.mul(normal, away))
            m = [mm_to_m(c) for c in p]
            on = face.GetClosestPointOn(*m)
            if on is None or math.dist(m, on[:3]) > 1e-7:
                continue
            if min(m_to_mm(math.dist(m, e.GetClosestPointOn(*m)[:3])) for e in edges) >= reach + margin_mm - 1e-6:
                places.append(p)
        if not places:
            raise SolidWorksError("No opening fits on the face with that size and margin.")

        def draw(sk):
            sketch = binding.wrap(self._model.GetActiveSketch2(), self._mod.ISketch)
            made = []
            for p in places:
                if not corners:
                    c = self._in_sketch(sketch, p)
                    made.append(sk.CreateCircleByRadius(c[0], c[1], 0, mm_to_m(size_mm / 2)))
                    continue
                ring = [self._in_sketch(sketch, flat.add(p, flat.add(flat.mul(u, a), flat.mul(v, b)))) for a, b in corners]
                made += [sk.CreateLine(q[0], q[1], 0, r[0], r[1], 0) for q, r in zip(ring, ring[1:] + ring[:1])]
            return made
        sketch = self._drawn(f"{name}_Sketch", draw, face=face)["sketch"]
        result = self.cut_sketch(sketch, depth_mm, False, name)
        n = SHAPES[shape]
        one = math.pi * size_mm ** 2 / 4 if not n else n / 2 * reach ** 2 * math.sin(2 * math.pi / n)
        return {**result, "openings": len(places), "opening_mm2": round(one, 4), "open_area_mm2": round(one * len(places), 4),
                "open_share": round(one * len(places) / area, 4),
                "volume_change_mm3": round(self._volume() - volume, 4)}

    def add_variable_pattern(self, feature: str, instances: list, name: str = "VariablePattern") -> dict:
        volume = self._need_solid()
        feat = self._history_feature(feature)
        known = {d["name"]: d for d in self.list_dimensions()["dimensions"]}
        title = self._model.GetTitle()
        for k, one in enumerate(instances):
            if not isinstance(one, dict) or not one:
                raise SolidWorksError("instances is a list of {dimension: value}, one for each copy, such as {'x@Sketch2': 40, 'diameter@Sketch2': 6}.")
            wrong = [d for d in one if d not in known]
            if wrong:
                raise SolidWorksError(f"No dimension {wrong[0]!r}. list_dimensions gives the names.")
        before = self._start()
        feat.Select2(False, 4)
        fm = self._fm()
        for k, one in enumerate(instances):
            for dim, value in one.items():
                size = math.radians(value) if known[dim].get("unit") in ("deg", "°") else mm_to_m(value)
                if not fm.InsertVaryInstanceOverride(f"{dim}@{title}", 256, 1, 0, k + 1, 0, size):
                    raise SolidWorksError(f"SolidWorks does not let copy {k + 1} differ in {dim}.")
        fm.CreateFeature(fm.CreateDefinition(FM_VARIABLE))
        return {**self._shaped(before, volume, "variable pattern", name, "The dimensions must belong to the feature or its sketch."),
                "copies": len(instances)}

    def add_station_planes(self, spacing_mm: float | list, count: int | None = None, plane: str = "front", start_mm: float = 0.0,
                           prefix: str = "Station") -> dict:
        self._require_part()
        if isinstance(spacing_mm, (list, tuple)):
            places = [float(c) for c in spacing_mm]
        elif count and count > 0 and spacing_mm:
            places = [start_mm + k * spacing_mm for k in range(count)]
        else:
            raise SolidWorksError("Give spacing_mm and count, or a list of distances.")
        if len(places) > 100 or len(set(places)) != len(places):
            raise SolidWorksError("At most 100 planes, each at a distance of its own.")
        base, made = self._named_plane(plane)[0].Name if plane.lower() not in ("front", "top", "right") else plane, []
        for at in places:
            if at == 0:
                made.append({"plane": base, "at_mm": 0.0})
                continue
            new, _ = self._plane_at(base, at)
            new.Name = f"{prefix}_{at:g}"
            made.append({"plane": new.Name, "at_mm": at})
        self._model.ClearSelection2(True)
        return {"ok": True, "planes": made}

    # --- holes ----------------------------------------------------------------------

    def add_stepped_hole(self, point_mm: list, steps: list, name: str = "SteppedHole") -> dict:
        volume = self._need_solid()
        face = self._near("face", point_mm, "solid")
        if not binding.wrap(face.GetSurface(), self._mod.ISurface).IsPlane():
            raise SolidWorksError("The face at point_mm is not flat.")
        try:
            half, size = stepped_profile(steps)
        except (ValueError, TypeError) as exc:
            raise SolidWorksError(str(exc)) from exc
        p = _point(point_mm, "point_mm")
        normal = [float(c) for c in face.Normal]
        out = flat.unit(flat.cross([0.0, 1.0, 0.0] if abs(normal[1]) < 0.9 else [0.0, 0.0, 1.0], normal))
        plane = self.add_plane_from([p, flat.add(p, flat.mul(out, 10.0)), flat.add(p, flat.mul(normal, 10.0))], f"{name}_Plane")
        axis = self.add_axis(p, flat.add(p, flat.mul(normal, 10.0)), None, f"{name}_Axis")["feature"]
        ref = self._named_plane(plane.get("plane") or plane["feature"])[0]
        chain = [flat.add(p, flat.add(flat.mul(out, r), flat.mul(normal, -d))) for r, d in half]
        sketch = self._line_sketch(ref, chain + chain[:1], f"{name}_Sketch")
        result = self.revolve_sketch(sketch, axis, cut=True, name=name)
        for tool in (plane.get("plane") or plane["feature"], axis):
            f = self._feature_by_name(tool)
            f.Select2(False, 0)
            self._model.BlankRefGeom()
        self._model.ClearSelection2(True)
        return {**result, "hole_mm3": round(size, 4), "clean": abs(size + (self._volume() - volume)) < 1e-4 * size,
                **({} if abs(size + (self._volume() - volume)) < 1e-4 * size else
                   {"note": "Less metal went than the hole holds: it runs out of the part, or into another opening."})}

    def delete_hole(self, edge_mm: list, name: str = "DeleteHole") -> dict:
        self._require_part()
        edge = self._near("edge", edge_mm, "surface")
        before = self._start()
        self._select(edge, False, 0)
        self._fm().InsertDeleteHoleForSurface()
        return self._made(before, "filled hole", name, "Pick the edge of a hole inside a surface body (not its outer edge).")

    def add_tab_and_slot(self, edge_mm: list, slot_face_mm: list, count: int, length_mm: float, clearance_mm: float = 0.1,
                         height_mm: float | None = None, name: str = "TabSlot") -> dict:
        """Tabs on the narrow face at an edge, slots for them in the plate it stands on."""
        self._need_solid()
        if count < 1 or length_mm <= 0 or clearance_mm < 0:
            raise SolidWorksError("count and length_mm must be above 0, clearance_mm not negative.")
        plate_face = self._near("face", slot_face_mm, "solid")
        n = [float(c) for c in plate_face.Normal]
        plate = binding.wrap(plate_face.GetBody(), self._mod.IBody2)
        standing = [b for b in self._part_bodies() if b.Name != plate.Name]
        edge, tab = None, None
        for b in standing:
            for raw in b.GetEdges() or ():
                e = binding.wrap(raw, self._mod.IEdge)
                q = [mm_to_m(c) for c in edge_mm]
                near = e.GetClosestPointOn(*q)
                if near is not None and math.dist(q, near[:3]) < 1e-5:
                    edge, tab = e, b
                    break
            if edge is not None:
                break
        if edge is None or not binding.wrap(edge.GetCurve(), self._mod.ICurve).IsLine():
            raise SolidWorksError("edge_mm must lie on a straight edge of another body, where it stands on the plate.")
        foot = next((f for f in (binding.wrap(r, self._mod.IFace2) for r in edge.GetTwoAdjacentFaces2() or ())
                     if binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane() and flat.dot([float(c) for c in f.Normal], n) < -0.9999), None)
        a, b = self._edge_points(edge)[0], self._edge_points(edge)[-1]
        if foot is None or abs(flat.dot(flat.sub(a, slot_face_mm), n)) > 0.01:
            raise SolidWorksError("The foot of the standing body must lie flat on the plate's face (slot_face_mm).")
        along, run = flat.unit(flat.sub(b, a)), math.dist(a, b)
        side = flat.cross(n, along)
        foot_pts = [p for r in foot.GetEdges() or () for p in self._edge_points(binding.wrap(r, self._mod.IEdge))]
        across = [flat.dot(flat.sub(p, a), side) for p in foot_pts]
        thick = max(across, key=abs)
        deep = height_mm or self._depth_under(plate, slot_face_mm, n)
        gap = (run - count * length_mm) / (count + 1)
        if gap <= 2 * clearance_mm:
            raise SolidWorksError(f"{count} tabs of {length_mm:g} mm do not fit on {run:.3f} mm.")
        starts = [gap + k * (length_mm + gap) for k in range(count)]

        def boxes(grow):
            lo, hi = min(0.0, thick) - grow, max(0.0, thick) + grow
            return [[flat.add(a, flat.add(flat.mul(along, s + q), flat.mul(side, w))) for q, w in
                     ((-grow, lo), (length_mm + grow, lo), (length_mm + grow, hi), (-grow, hi))] for s in starts]

        def draw(grow):
            def inner(sk):
                sketch = binding.wrap(self._model.GetActiveSketch2(), self._mod.ISketch)
                made = []
                for box in boxes(grow):
                    ring = [self._in_sketch(sketch, p) for p in box]
                    made += [sk.CreateLine(q[0], q[1], 0, r[0], r[1], 0) for q, r in zip(ring, ring[1:] + ring[:1])]
                return made
            return inner
        sizes = {x.Name: x.GetMassProperties(1.0)[3] * 1e9 for x in (plate, tab)}
        plate_name, tab_name, out = plate.Name, tab.Name, []
        slots = self._drawn(f"{name}_SlotSketch", draw(clearance_mm), face=plate_face)["sketch"]
        for what, sketch in (("slot", slots), ("tab", None)):
            if sketch is None:
                foot = self._near_on(tab_name, a, n)
                sketch = self._drawn(f"{name}_TabSketch", draw(0.0), face=foot)["sketch"]
            before = self._start()
            self._select_sketch(sketch, False, 0)
            target = self._body_by_name(plate_name if what == "slot" else tab_name, "solid")
            target.Select2(True, self._mark(8))
            if what == "slot":
                self._fm().FeatureCut4(True, False, False, 0 if height_mm else 1, 0, mm_to_m(deep), 0.0, False, False, False, False, 0.0, 0.0,
                                       False, False, False, False, False, True, False, False, False, False, 0, 0.0, False, False)
            else:
                self._fm().FeatureExtrusion3(True, False, False, 0, 0, mm_to_m(deep), 0.0, False, False, False, False, 0.0, 0.0,
                                             False, False, False, False, True, True, False, 0, 0.0, False)
            made = self._made(before, what, f"{name}_{what.title()}s")
            out.append(made["feature"])
            now = {b.Name: b.GetMassProperties(1.0)[3] * 1e9 for b in self._part_bodies()}
            tab_name = next((b for b in now if b == tab_name or b not in sizes), tab_name)
            plate_name = plate_name if plate_name in now else next(b for b in now if b not in sizes and b != tab_name)
        want = {"slots": -count * (length_mm + 2 * clearance_mm) * (abs(thick) + 2 * clearance_mm) * deep, "tabs": count * length_mm * abs(thick) * deep}
        now = {b.Name: b.GetMassProperties(1.0)[3] * 1e9 for b in self._part_bodies()}
        change = sum(now.values()) - self._sum_before(sizes, now)
        return {"ok": True, "features": out, "tabs": count, "tab_mm": [length_mm, round(abs(thick), 4), round(deep, 4)], "clearance_mm": clearance_mm,
                "bodies_mm3": {k: round(v, 4) for k, v in now.items()}, "volume_change_mm3": round(change, 4),
                "as_expected": abs(change - sum(want.values())) < 1e-3 * abs(want["slots"])}

    @staticmethod
    def _sum_before(sizes: dict, now: dict) -> float:
        return sum(sizes.values()) + sum(v for k, v in now.items() if k not in sizes and len(now) > len(sizes))

    def _near_on(self, body: str, point_mm: list, against: list):
        """The flat face of one body at a point that looks against a direction."""
        for raw in self._body_by_name(body, "solid").GetFaces() or ():
            f = binding.wrap(raw, self._mod.IFace2)
            near = f.GetClosestPointOn(*(mm_to_m(c) for c in point_mm))
            if near is not None and math.dist([m_to_mm(c) for c in near[:3]], point_mm) < 0.01 \
                    and binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane() and flat.dot([float(c) for c in f.Normal], against) < -0.999:
                return f
        raise SolidWorksError("The foot of the standing body is not there any more.")

    def _depth_under(self, body, point_mm: list, normal: list) -> float:
        """How thick a body is below a point on its face."""
        p = flat.add(point_mm, flat.mul(normal, 0.01))
        hits = [h[1] for h in self._ray_hits(body, [mm_to_m(c) for c in p], flat.mul(normal, -1.0)) if h[2]]
        if not hits:
            raise SolidWorksError("Could not measure the plate at slot_face_mm: give height_mm.")
        return round(min(hits) - 0.01, 6)

    # --- the tree and the view ------------------------------------------------------

    def freeze_features(self, up_to: str | None = None) -> dict:
        self._require_part()
        turned_on = False
        if up_to is not None:
            self._history_feature(up_to)
            turned_on = not self._sw.GetUserPreferenceToggle(FREEZE_BAR)
            self._sw.SetUserPreferenceToggle(FREEZE_BAR, True)
        fm = self._fm()
        done = fm.EditFreeze2(FREEZE_AFTER if up_to else FREEZE_OFF, up_to or "", True, False)
        at = fm.GetFreezeLocation()
        at = binding.wrap(at, self._mod.IFeature).Name if at is not None else None
        if done or at != up_to:
            raise SolidWorksError(f"SolidWorks did not move the freeze bar (it stands after {at or 'nothing'}).")
        return {"ok": True, "frozen_up_to": at, "frozen": [f.Name for f in self._history() if f.IsFrozen()] if at else [],
                **({"note": "This switched on SolidWorks' option 'Enable Freeze bar' (System Options > General). It stays on: features are frozen only "
                            "while it is."} if turned_on else {})}

    def add_live_section(self, plane: str = "front", name: str = "LiveSection") -> dict:
        self._require_part()
        ref, label = self._named_plane(plane)
        known = {f.Name for f in self._ref_planes()}
        self._model.ClearSelection2(True)
        ref.Select2(False, 0)
        if self._fm().InsertLiveSectionPlane(0) is None:
            raise SolidWorksError(f"SolidWorks could not section the part live at the {label}.")
        self._model.ClearSelection2(True)
        new = [p for p in self._ref_planes() if p.Name not in known]
        if new:
            new[-1].Name = name
        return {"ok": True, "section": new[-1].Name if new else plane, "note": "Shows on the screen only; delete_feature takes it away."}

    def add_mate_reference(self, faces_mm: list, types: list | None = None, name: str = "MateReference") -> dict:
        kinds = {"default": 0, "tangent": 1, "coincident": 2, "concentric": 3, "parallel": 4}
        self._need_solid()
        points = _points(faces_mm, "faces_mm")
        types = list(types or ["default"] * len(points))
        if not 1 <= len(points) <= 3 or len(types) != len(points) or any(t not in kinds for t in types):
            raise SolidWorksError(f"Give one to three faces, and for each a type: {', '.join(kinds)}.")
        args = []
        for k in range(3):
            args += [self._near("face", points[k], "solid"), kinds[types[k]], 0] if k < len(points) else [None, 0, 0]
            if k < 2:
                args.append(False)
        self._model.ClearSelection2(True)
        made = self._fm().InsertMateReference2(name, *args)
        self._model.ClearSelection2(True)
        if made is None:
            raise SolidWorksError("SolidWorks could not add the mate reference.")
        return {"ok": True, "mate_reference": binding.wrap(made, self._mod.IFeature).Name, "faces": len(points),
                "note": "A person who drags the part into an assembly gets these mates; add_mate does not use it."}

    def save_bodies(self, folder: str, assembly: str | None = None) -> dict:
        self._need_solid()
        if not self._model.GetPathName():
            raise SolidWorksError("save_part this part first: the new parts are linked to its file.")
        bodies = self._part_bodies()
        if len(bodies) < 2:
            raise SolidWorksError("The part has one body; save_copy or save_body does that.")
        folder = os.path.abspath(folder)
        names = ["".join(c if c not in '<>:"/\\|?*' else "_" for c in b.Name) for b in bodies]
        paths = [self._new_file(os.path.join(folder, f"{n}.sldprt"), (".sldprt",)) for n in names]
        out = [{"body": b.Name, "path": p, "volume_mm3": round(b.GetMassProperties(1.0)[3] * 1e9, 4)} for b, p in zip(bodies, paths)]
        for b, p in zip([b.Name for b in bodies], paths):
            self.save_body(b, p)
        made = {"ok": True, "parts": out}
        if assembly:
            title = self._model.GetTitle()
            target = self._new_file(os.path.join(folder, assembly if assembly.lower().endswith(".sldasm") else assembly + ".sldasm"), (".sldasm",))
            self.new_assembly()
            for p in paths:
                self.insert_component(p)
            self.save_assembly(target)
            made["assembly"] = target
            made["active"] = self._model.GetTitle()
            made["note"] = f"The assembly is open now; '{title}' is open too."
        return made
