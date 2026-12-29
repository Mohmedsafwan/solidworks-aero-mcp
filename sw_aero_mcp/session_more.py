"""Batch 2: sheet metal, more surfaces, reference geometry, analysis.

A mixin for AeroSession (session.py): same conventions, mm and degrees, works
on the active part. Faces and edges are picked by the index list_faces /
list_edges give, as '#5' or 5.
"""

import math

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from . import unfold as flat

SW_HEM_TYPES = {"open": 0, "closed": 1, "teardrop": 2, "rolled": 3, "double": 4}
SW_RELIEF_RECT = 1
SW_HELIX_PITCH_REV, SW_HELIX_SPIRAL = 0, 3
SW_REF_POINT_SKETCH_POINT = 7
SW_FACE_DELETE = {"delete": 0, "patch": 1, "fill": 2}
SW_EXPORT_SHEET_METAL = 1
SW_BODY_SOLID, SW_BODY_SHEET = 0, 1
PLACED_MM = 1e-3  # how far a reference point, axis or frame may lie from where it was asked for
TURNED = 1e-5  # and how far a frame's directions may be off, as a part of 1


def _doubles(values):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(v) for v in values])


def _dispatches(objs):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH,
                                   [getattr(o, "_oleobj_", o) for o in objs])


def _index(selector) -> int:
    text = str(selector).strip().lstrip("#")
    if not text.isdigit():
        raise SolidWorksError(f"Give a face/edge by its list_faces / list_edges index ('#5'), not {selector!r}.")
    return int(text)


def bent_path(points_mm: list, radius_mm: float) -> list:
    """An open polyline with its corners rounded: [start, end] for a line, [start, middle, end] for an arc, in order."""
    pts = [[float(c) for c in p] for p in points_mm]
    chain, here, used = [], pts[0], 0.0
    for i in range(1, len(pts) - 1):
        a, b, c = pts[i - 1:i + 2]
        into, out = math.dist(a, b), math.dist(b, c)
        if not into or not out:
            raise SolidWorksError(f"Points {i} and {i + 1} or {i + 2} are the same.")
        u, v = [(q - p) / into for p, q in zip(a, b)], [(q - p) / out for p, q in zip(b, c)]
        turn = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(u, v)))))
        if turn < 1e-6:
            continue
        if turn > math.pi - 1e-3:
            raise SolidWorksError(f"The path turns straight back at point {i + 1}, {b}.")
        cut = radius_mm * math.tan(turn / 2)
        after = 0.0 if i == len(pts) - 2 else cut_at(pts, i + 1, radius_mm)
        if used + cut > into + 1e-9 or cut + after > out + 1e-9:
            raise SolidWorksError(f"A bend of radius {radius_mm:g} does not fit at point {i + 1}, {b}: it takes {cut:.3g} mm of "
                                  f"the straight on either side ({into:.4g} and {out:.4g} mm, less what the next bends take).")
        start, end = [q - cut * x for q, x in zip(b, u)], [q + cut * x for q, x in zip(b, v)]
        inward = [y - x for x, y in zip(u, v)]  # from the corner to the centre of the bend
        size = math.hypot(*inward)
        sag = radius_mm / math.cos(turn / 2) - radius_mm
        if math.dist(here, start) > 1e-6:
            chain.append([here, start])
        chain.append([start, [q + sag * x / size for q, x in zip(b, inward)], end])
        here, used = end, cut
    if math.dist(here, pts[-1]) > 1e-6:
        chain.append([here, pts[-1]])
    return chain


def off_line(line: list, points: list) -> float:
    """The greatest distance of the points from the endless line through line[:3] and line[3:6]; pure, unit-tested."""
    along = flat.unit(flat.sub(line[3:6], line[:3]))
    if not any(along):
        return math.inf
    return max(math.hypot(*flat.cross(flat.sub(p, line[:3]), along)) for p in points)


def frame_axes(x_dir, y_dir) -> list:
    """The unit X, Y and Z of a frame as SolidWorks makes it: when the two are not square to each other, Y stays
    along y_dir and X gives way (verified); pure, unit-tested."""
    y = flat.unit([float(c) for c in y_dir])
    z = flat.cross(flat.unit([float(c) for c in x_dir]), y)
    if math.hypot(*z) < 1e-6:
        raise SolidWorksError("x_dir and y_dir must be two different directions.")
    z = flat.unit(z)
    return [flat.cross(y, z), y, z]


def cut_at(pts: list, i: int, radius_mm: float) -> float:
    """How much of the straights a bend at point i takes."""
    u, v = [[q - p for p, q in zip(a, b)] for a, b in ((pts[i - 1], pts[i]), (pts[i], pts[i + 1]))]
    size = math.hypot(*u) * math.hypot(*v)
    if not size:
        return 0.0
    turn = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(u, v)) / size)))
    return radius_mm * math.tan(turn / 2) if turn < math.pi - 1e-3 else 0.0


def _arc_length(a: list, m: list, b: list) -> float:
    half = math.dist(a, b) / 2
    sag = math.dist(m, [(x + y) / 2 for x, y in zip(a, b)])
    radius = (half * half + sag * sag) / (2 * sag)
    return 2 * radius * math.atan2(half, radius - sag)


class MoreTools:
    # --- shared helpers -------------------------------------------------------

    def _new_features_since(self, before: set) -> list:
        return [f for f in self._iter_features() if f.Name not in before]

    def _feature_names(self) -> set:
        return {f.Name for f in self._iter_features()}

    def _take_new(self, before: set, what: str, name: str | None):
        new = self._new_features_since(before)
        if not new:
            raise SolidWorksError(f"SolidWorks could not create the {what}.")
        feat = new[-1]
        if name:
            try:
                feat.Name = name
            except pythoncom.com_error:
                pass
        return feat

    def _solid(self):
        bodies = binding.wrap(self._model, self._mod.IPartDoc).GetBodies2(SW_BODY_SOLID, False) or ()
        if not bodies:
            raise SolidWorksError("The part has no solid body.")
        return binding.wrap(bodies[0], self._mod.IBody2)

    def _face(self, selector, body=None):
        faces = list((body or self._solid()).GetFaces() or ())
        i = _index(selector)
        if i >= len(faces):
            raise SolidWorksError(f"Face index {i} is out of range (0..{len(faces) - 1}).")
        return binding.wrap(faces[i], self._mod.IFace2)

    def _edge(self, selector, body=None):
        edges = list((body or self._solid()).GetEdges() or ())
        i = _index(selector)
        if i >= len(edges):
            raise SolidWorksError(f"Edge index {i} is out of range (0..{len(edges) - 1}).")
        return binding.wrap(edges[i], self._mod.IEdge)

    def _select(self, obj, append=True, mark=0) -> None:
        if not binding.wrap(obj, self._mod.IEntity).Select4(append, self._mark(mark)):
            raise SolidWorksError("Could not select the face/edge.")

    def _select_sketch(self, name: str, append=False, mark=0) -> None:
        ext = binding.wrap(self._model.Extension, self._mod.IModelDocExtension)
        self._history_feature(name)  # a clear error when it does not exist
        if not ext.SelectByID2(name, "SKETCH", 0, 0, 0, append, mark, None, 0):
            raise SolidWorksError(f"Could not select the sketch '{name}'.")

    def _sketch_2d(self, plane: str, offset_mm: float, chains: list, name: str | None) -> dict:
        """Draw on a plane (front/top/right or by name, moved offset_mm): chains
        of {'points': [[u, v], ...], 'kind': 'lines'|'spline'|'centerline',
        'closed': bool} in the plane's own 2D coordinates (Front: u = x, v = y).
        Segments are fixed in place. Returns sketch name and the plane frame."""
        model = self._require_model()
        self._require_part()
        ref, _ = self._plane_at(plane, offset_mm)
        frame = self._plane_frame(ref)
        before = self._profile_feature_names()
        model.ClearSelection2(True)
        if not ref.Select2(False, 0):
            raise SolidWorksError("Could not select the plane.")
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sk.InsertSketch(True)
        try:
            sk.AddToDB = True
            segs = []
            for chain in chains:
                pts = [(mm_to_m(u), mm_to_m(v)) for u, v in chain["points"]]
                kind = chain.get("kind", "lines")
                if len(pts) < 2:
                    raise SolidWorksError("Each chain needs at least 2 points.")
                if kind == "spline":
                    if chain.get("closed"):
                        pts = pts + [pts[0]]
                    s = sk.CreateSpline2(_doubles([c for u, v in pts for c in (u, v, 0.0)]), False)
                    if s is None:
                        raise SolidWorksError("CreateSpline2 failed.")
                    segs.append(s)
                else:
                    loop = pts + ([pts[0]] if chain.get("closed") else [])
                    for (u1, v1), (u2, v2) in zip(loop, loop[1:]):
                        seg = (sk.CreateCenterLine if kind == "centerline" else sk.CreateLine)(u1, v1, 0.0, u2, v2, 0.0)
                        if seg is None:
                            raise SolidWorksError("Could not draw a line (zero length?).")
                        segs.append(seg)
            model.ClearSelection2(True)
            for s in segs:
                binding.wrap(s, self._mod.ISketchSegment).Select4(True, None)
            model.SketchAddConstraints("sgFIXED")
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            sk.InsertSketch(True)
        new = self._profile_feature_names() - before
        if len(new) != 1:
            raise SolidWorksError("Could not identify the new sketch.")
        sketch = new.pop()
        if name:
            feat = self._history_feature(sketch)
            feat.Name = name
            sketch = feat.Name
        return {"sketch": sketch, "frame": frame}

    def add_profile_sketch(self, chains: list, plane: str = "front", offset_mm: float = 0.0,
                           name: str | None = None) -> dict:
        """A fixed sketch of line/spline/centerline chains (see _sketch_2d)."""
        r = self._sketch_2d(plane, offset_mm, chains, name)
        return {"ok": True, **r}

    def add_3d_sketch(self, points_mm: list, spline: bool = True, closed: bool = False,
                      name: str | None = None, bend_radius_mm: float = 0.0) -> dict:
        """A 3D sketch through model points: a spline (guide curve, sweep path,
        leading-edge line) or a polyline, its corners rounded with bend_radius_mm (a pipe's centreline)."""
        model = self._require_model()
        self._require_part()
        if len(points_mm) < 2:
            raise SolidWorksError("Give at least 2 points.")
        if bend_radius_mm and (spline or closed or bend_radius_mm < 0):
            raise SolidWorksError("bend_radius_mm rounds the corners of an open polyline: spline=False, closed=False.")
        chain = bent_path(points_mm, bend_radius_mm) if bend_radius_mm else []
        pts = [[mm_to_m(c) for c in p] for p in points_mm]
        if closed:
            pts.append(pts[0])
        before = self._profile_feature_names() | self._feature_names()
        model.ClearSelection2(True)
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sk.Insert3DSketch(True)
        try:
            sk.AddToDB = True
            segs = []
            if spline:
                s = sk.CreateSpline2(_doubles([c for p in pts for c in p]), False)
                if s is None:
                    raise SolidWorksError("CreateSpline2 failed in the 3D sketch.")
                segs.append(s)
            elif chain:
                for part in chain:
                    a, *mid, b = [[mm_to_m(c) for c in p] for p in part]
                    segs.append(sk.Create3PointArc(*a, *b, *mid[0]) if mid else sk.CreateLine(*a, *b))
            else:
                for a, b in zip(pts, pts[1:]):
                    segs.append(sk.CreateLine(*a, *b))
            if any(s is None for s in segs):
                raise SolidWorksError("SolidWorks did not draw the whole path. Two of the points may be the same.")
            model.ClearSelection2(True)
            for s in segs:
                binding.wrap(s, self._mod.ISketchSegment).Select4(True, None)
            model.SketchAddConstraints("sgFIXED")
            drawn = m_to_mm(sum(binding.wrap(s, self._mod.ISketchSegment).GetLength() for s in segs))
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            sk.Insert3DSketch(True)
        feat = self._take_new(before, "3D sketch", name)
        if chain:
            asked = sum(math.dist(*part) if len(part) == 2 else _arc_length(*part) for part in chain)
            if abs(drawn - asked) > 1e-3 * asked:
                raise SolidWorksError(f"The path came out {drawn:.3f} mm long instead of {asked:.3f}.")
        length = sum(math.dist(a, b) for a, b in zip(points_mm, points_mm[1:]))
        return {"ok": True, "sketch": feat.Name, "points": len(points_mm), "length_mm": round(drawn, 3),
                "polyline_length_mm": round(length, 3)}

    def _finish_any(self, feat, name: str) -> dict:
        solids = binding.wrap(self._model, self._mod.IPartDoc).GetBodies2(SW_BODY_SOLID, False) or ()
        if solids:
            r = self._finish_feature(feat, name)
            sheets = self._sheet_info()
            if sheets:
                r["surface_bodies"] = sheets
            return r
        return self._finish(feat, name, True)

    # --- sheet metal ----------------------------------------------------------

    def add_base_flange(self, points_mm: list, thickness_mm: float, bend_radius_mm: float,
                        closed: bool = True, depth_mm: float = 0.0, plane: str = "front",
                        k_factor: float | None = None, name: str = "BaseFlange") -> dict:
        """First sheet-metal feature. closed=True: a flat tab of the outline.
        closed=False: an open polyline (an L, U or hat section) bent with
        bend_radius and extruded depth_mm."""
        model = self._require_model()
        if thickness_mm <= 0:
            raise SolidWorksError("thickness_mm must be above 0.")
        if not closed and depth_mm <= 0:
            raise SolidWorksError("An open profile needs depth_mm.")
        sk = self._sketch_2d(plane, 0.0, [{"points": points_mm, "closed": closed}], f"{name}_Sketch")
        model.ClearSelection2(True)
        self._select_sketch(sk["sketch"])
        before = self._feature_names()
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        cba = fm.CreateCustomBendAllowance()  # None here makes SolidWorks refuse the flange (verified)
        if k_factor is not None:
            cba = binding.wrap(cba, self._mod.ICustomBendAllowance)
            cba.Type = 2  # swBendAllowanceKFactor
            cba.KFactor = float(k_factor)
        relief = mm_to_m(thickness_mm / 2)
        feat = fm.InsertSheetMetalBaseFlange2(
            mm_to_m(thickness_mm), False, mm_to_m(bend_radius_mm), mm_to_m(depth_mm), 0.0, False, 0, 0, 0,
            cba, False, SW_RELIEF_RECT, relief, relief, 0.5, True, False, False, False)
        model.ClearSelection2(True)
        feat = binding.wrap(feat, self._mod.IFeature) if feat is not None else self._take_new(before, "base flange", None)
        r = self._finish_feature(feat, name)
        r["sheet_metal"] = self._sm_summary()
        k = r["sheet_metal"].get("k_factor", k_factor or 0.5)
        if closed:
            xs, ys = [p[0] for p in points_mm], [p[1] for p in points_mm]
            r["flat_blank_mm"] = {"outline_box": [round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4)]}
        else:
            blank = self.flat_blank_length(points_mm, thickness_mm, bend_radius_mm, k)
            r["flat_blank_mm"] = {**blank, "width_mm": depth_mm,
                                  "expected_volume_mm3": round(blank["mid_length_mm"] * thickness_mm * depth_mm, 2)}
        return r

    def add_hem(self, edge, hem_type: str = "closed", length_mm: float = 5.0, gap_mm: float = 0.0,
                inside: bool = True, name: str = "Hem") -> dict:
        """Fold a sheet-metal edge back: open, closed, teardrop, rolled or double."""
        model = self._require_model()
        if hem_type not in SW_HEM_TYPES:
            raise SolidWorksError(f"hem_type must be one of {', '.join(SW_HEM_TYPES)}.")
        e = self._edge(edge)
        model.ClearSelection2(True)
        self._select(e, False)
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        before = self._feature_names()
        feat = fm.InsertSheetMetalHem2(SW_HEM_TYPES[hem_type], 0 if inside else 1, False, mm_to_m(length_mm),
                                       mm_to_m(gap_mm), math.radians(180), mm_to_m(max(gap_mm, 0.1)), 0.0,
                                       fm.CreateCustomBendAllowance(), True, SW_RELIEF_RECT, 0, True, 0.5, 0.0, 0.0)
        model.ClearSelection2(True)
        feat = binding.wrap(feat, self._mod.IFeature) if feat is not None else self._take_new(before, "hem", None)
        r = self._finish_feature(feat, name)
        r["sheet_metal"] = self._sm_summary()
        return r

    def _flat_pattern(self):
        for f in self._iter_features():
            if f.GetTypeName2() == "FlatPattern":
                return f
        raise SolidWorksError("This part has no flat pattern: is it sheet metal (add_base_flange)?")

    def _sm_summary(self) -> dict:
        out = {}
        for f in self._iter_features():
            if f.GetTypeName2() == "SheetMetal":
                d = binding.wrap(f.GetDefinition(), self._mod.ISheetMetalFeatureData)
                if d is not None:
                    out = {"thickness_mm": round(m_to_mm(d.Thickness), 4),
                           "bend_radius_mm": round(m_to_mm(d.BendRadius), 4)}
                    try:
                        out["k_factor"] = round(binding.wrap(d.GetCustomBendAllowance(),
                                                             self._mod.ICustomBendAllowance).KFactor, 4)
                    except Exception:  # noqa: BLE001
                        pass
                break
        return out

    @staticmethod
    def flat_blank_length(points_mm: list, thickness_mm: float, bend_radius_mm: float, k_factor: float = 0.5,
                          material_side: str = "right") -> dict:
        """Developed (flat) length of an open base-flange profile. SolidWorks puts the
        sheet on one side of the sketch line: material_side 'right' of the direction the
        points run (its default, checked live) or 'left'. Bends are measured at mid-
        thickness (radius R + T/2); the flat length uses BA = angle * (R + K*T).
        mid_length_mm * T * depth is the solid's volume."""
        if material_side not in ("right", "left"):
            raise ValueError("material_side must be 'right' or 'left'.")
        pts = [tuple(p) for p in points_mm]
        half = thickness_mm / 2
        sharp = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))  # sketch line, sharp corners
        r_mid = bend_radius_mm + half
        flat = mid = sharp
        bends = []
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            u = (b[0] - a[0], b[1] - a[1])
            v = (c[0] - b[0], c[1] - b[1])
            cos_t = (u[0] * v[0] + u[1] * v[1]) / (math.hypot(*u) * math.hypot(*v))
            theta = math.acos(max(-1.0, min(1.0, cos_t)))  # how far the profile turns
            if theta < 1e-6:
                continue
            tan_half = math.tan(theta / 2)
            right_turn = u[0] * v[1] - u[1] * v[0] < 0
            inside = right_turn == (material_side == "right")  # material on the inside of this turn
            shift = (-2 if inside else 2) * half * tan_half  # mid-thickness line vs sketch line
            setback = 2 * r_mid * tan_half
            ba = theta * (bend_radius_mm + k_factor * thickness_mm)
            mid += shift + theta * r_mid - setback
            flat += shift + ba - setback
            bends.append({"angle_deg": round(math.degrees(theta), 3), "bend_allowance_mm": round(ba, 4),
                          "sketch_face": "outer" if inside else "inner"})
        return {"flat_length_mm": round(flat, 4), "mid_length_mm": round(mid, 4), "bends": bends,
                "k_factor": k_factor, "material_side": material_side}

    # --- surfaces -------------------------------------------------------------

    def add_extruded_surface(self, sketch: str, depth_mm: float, both_directions: bool = False,
                             name: str = "SurfaceExtrude") -> dict:
        model = self._require_model()
        self._require_part()
        model.ClearSelection2(True)
        self._select_sketch(sketch)
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        before = self._feature_names()
        d = mm_to_m(depth_mm)
        fm.FeatureExtruRefSurface3(not both_directions, False, 0, 0.0, 0, 0, d, d, False, False, False, False,
                                   0.0, 0.0, False, False, False, False, False, False, False, False)
        model.ClearSelection2(True)
        return self._finish(self._take_new(before, "extruded surface", None), name, True)

    def add_revolved_surface(self, points_mm: list, angle_deg: float = 360.0, spline: bool = True,
                             name: str = "SurfaceRevolve") -> dict:
        """Revolve an open profile drawn on Front (x = radius, y = along the axis)
        about the Y axis: nose cones, spinners, fairings, nacelles."""
        model = self._require_model()
        ys = [p[1] for p in points_mm]
        axis = [[0.0, min(ys) - 1.0], [0.0, max(ys) + 1.0]]
        sk = self._sketch_2d("front", 0.0, [{"points": points_mm, "kind": "spline" if spline else "lines"},
                                            {"points": axis, "kind": "centerline"}], f"{name}_Sketch")
        model.ClearSelection2(True)
        self._select_sketch(sk["sketch"])
        before = self._feature_names()
        model.InsertRevolvedRefSurface(math.radians(angle_deg), False, 0.0, 0)
        model.ClearSelection2(True)
        return self._finish(self._take_new(before, "revolved surface", None), name, True)

    def add_swept_surface(self, profile_sketch: str, path_sketch: str, name: str = "SurfaceSweep") -> dict:
        """Sweep an open or closed profile sketch along a path sketch (2D or 3D)."""
        model = self._require_model()
        self._require_part()
        model.ClearSelection2(True)
        self._select_sketch(profile_sketch, False, 1)
        self._select_sketch(path_sketch, True, 4)
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        before = self._feature_names()
        fm.InsertSweepSurface3(False, 0, False, False, 0, 0, 0, True, True, 0.0, False, False, 0.0, 0)
        model.ClearSelection2(True)
        return self._finish(self._take_new(before, "swept surface", None), name, True)

    def _open_edges(self, body) -> list:
        return [e for e in (body.GetEdges() or ())
                if len(binding.wrap(e, self._mod.IEdge).GetTwoAdjacentFaces2() or ()) < 2
                or None in (binding.wrap(e, self._mod.IEdge).GetTwoAdjacentFaces2() or (None,))]

    def add_fill_surface(self, body: str | None = None, name: str = "FillSurface") -> dict:
        """Patch the open boundary of a surface body (a non-planar hole or end)."""
        model = self._require_model()
        self._require_part()
        b = self._sheet_body(body)
        edges = self._open_edges(b)
        if not edges:
            raise SolidWorksError(f"'{b.Name}' has no open edges to fill.")
        model.ClearSelection2(True)
        for e in edges:
            self._select(e, True, 1)
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        before = self._feature_names()
        n = len(edges)
        fm.InsertFillSurface2(1, 0, _doubles([0] * n), _doubles([0] * n), None, None)
        model.ClearSelection2(True)
        return self._finish(self._take_new(before, "fill surface", None), name, True)

    def extend_surface(self, distance_mm: float, body: str | None = None, linear: bool = False,
                       name: str = "SurfaceExtend") -> dict:
        """Extend every open edge of a surface body by distance_mm (same curvature, or linear)."""
        model = self._require_model()
        self._require_part()
        b = self._sheet_body(body)
        edges = self._open_edges(b)
        if not edges:
            raise SolidWorksError(f"'{b.Name}' has no open edges.")
        model.ClearSelection2(True)
        for e in edges:
            self._select(e, True)
        before = self._feature_names()
        model.InsertExtendSurface(linear, 0, mm_to_m(distance_mm))
        model.ClearSelection2(True)
        return self._finish(self._take_new(before, "surface extend", None), name, True)

    def delete_face(self, faces: list, option: str = "delete", surface_body: str | None = None,
                    name: str = "DeleteFace") -> dict:
        """Delete faces (list_faces indices): 'delete' leaves an open surface,
        'patch' heals the gap by extending neighbours, 'fill' fills it."""
        model = self._require_model()
        self._require_part()
        if option not in SW_FACE_DELETE:
            raise SolidWorksError(f"option must be one of {', '.join(SW_FACE_DELETE)}.")
        body = self._sheet_body(surface_body) if surface_body else self._solid()
        picked = [self._face(f, body) for f in faces]
        model.ClearSelection2(True)
        for f in picked:
            self._select(f, True)
        before = self._feature_names()
        model.InsertDeleteFace2(SW_FACE_DELETE[option])
        model.ClearSelection2(True)
        return self._finish_any(self._take_new(before, "delete face", None), name)

    # --- reference geometry ---------------------------------------------------

    def _sketch_parts(self, feat) -> tuple:
        """The points and the segments a sketch holds, to select the thing itself: SelectByID2 at a place picks
        through the screen and takes a neighbour on the same line of sight without a word."""
        sketch = binding.wrap(feat.GetSpecificFeature2(), self._mod.ISketch)
        return ([binding.wrap(p, self._mod.ISketchPoint) for p in sketch.GetSketchPoints2() or ()],
                [binding.wrap(s, self._mod.ISketchSegment) for s in sketch.GetSketchSegments() or ()])

    @staticmethod
    def _check_place(what: str, off_mm: float) -> None:
        """Refuse reference geometry that did not come out where it was asked for."""
        if not off_mm <= PLACED_MM:  # also when it is not a number
            raise SolidWorksError(f"SolidWorks put the {what} {off_mm:.4g} mm away from where it was asked for.")

    def add_axis(self, point_a_mm: list | None = None, point_b_mm: list | None = None, face=None,
                 name: str = "Axis") -> dict:
        """A reference axis through two points, or the axis of a cylindrical face (list_faces index)."""
        model = self._require_model()
        self._require_part()
        before = self._feature_names()
        if face is not None:
            model.ClearSelection2(True)
            self._select(self._face(face), False)
        elif point_a_mm and point_b_mm:
            sk = self.add_3d_sketch([point_a_mm, point_b_mm], spline=False, name=f"{name}_Line")
            _, lines = self._sketch_parts(self._history_feature(sk["sketch"]))
            model.ClearSelection2(True)
            if len(lines) != 1 or not lines[0].Select4(False, None):
                raise SolidWorksError("Could not select the line for the axis.")
            before = self._feature_names()
        else:
            raise SolidWorksError("Give two points or a cylindrical face.")
        if not model.InsertAxis2(True):
            model.ClearSelection2(True)
            raise SolidWorksError("SolidWorks could not make the axis.")
        model.ClearSelection2(True)
        feat = self._take_new(before, "axis", name)
        if face is None:
            line = binding.wrap(feat.GetSpecificFeature2(), self._mod.IRefAxis).GetRefAxisParams()
            self._check_place("axis", off_line([m_to_mm(c) for c in line], [point_a_mm, point_b_mm]))
        return {"ok": True, "feature": feat.Name}

    def add_reference_point(self, point_mm: list, name: str = "Point") -> dict:
        """A reference point at model coordinates (mm), e.g. a CG target or a hard point."""
        model = self._require_model()
        self._require_part()
        before = self._feature_names() | self._profile_feature_names()
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        model.ClearSelection2(True)
        sk.Insert3DSketch(True)
        try:
            sk.AddToDB = True
            p = sk.CreatePoint(*[mm_to_m(c) for c in point_mm])
            if p is None:
                raise SolidWorksError("Could not place the sketch point.")
            model.ClearSelection2(True)
            binding.wrap(p, self._mod.ISketchPoint).Select4(False, None)
            model.SketchAddConstraints("sgFIXED")
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            sk.Insert3DSketch(True)
        sketch = self._take_new(before, "point sketch", f"{name}_Sketch")
        points, _ = self._sketch_parts(sketch)
        model.ClearSelection2(True)
        if len(points) != 1 or not points[0].Select4(False, None):
            raise SolidWorksError("Could not select the sketch point.")
        before = self._feature_names()
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        fm.InsertReferencePoint(SW_REF_POINT_SKETCH_POINT, 0, 0.0, 1)
        model.ClearSelection2(True)
        feat = self._take_new(before, "reference point", name)
        made = binding.wrap(feat.GetSpecificFeature2(), self._mod.IRefPoint).GetRefPoint()
        at = [m_to_mm(c) for c in binding.wrap(made, self._mod.IMathPoint).ArrayData]
        self._check_place("reference point", math.dist(at, point_mm))
        return {"ok": True, "feature": feat.Name, "sketch": sketch.Name, "point_mm": point_mm}

    def add_coordinate_system(self, origin_mm: list, x_dir: list = (1, 0, 0), y_dir: list = (0, 1, 0),
                              name: str = "CoordSys") -> dict:
        """A coordinate system at origin_mm with its X and Y along the given
        directions (Z follows): for mass properties or export in an aircraft frame."""
        model = self._require_model()
        self._require_part()
        o = list(origin_mm)
        wanted = frame_axes(x_dir, y_dir)
        nx = math.sqrt(sum(c * c for c in x_dir)) or 1
        ny = math.sqrt(sum(c * c for c in y_dir)) or 1
        px = [o[i] + 50 * x_dir[i] / nx for i in range(3)]
        py = [o[i] + 50 * y_dir[i] / ny for i in range(3)]
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        before = self._feature_names() | self._profile_feature_names()
        model.ClearSelection2(True)
        sk.Insert3DSketch(True)
        try:
            sk.AddToDB = True
            lx = sk.CreateLine(*[mm_to_m(c) for c in o], *[mm_to_m(c) for c in px])
            ly = sk.CreateLine(*[mm_to_m(c) for c in o], *[mm_to_m(c) for c in py])
            model.ClearSelection2(True)
            for s in (lx, ly):
                binding.wrap(s, self._mod.ISketchSegment).Select4(True, None)
            model.SketchAddConstraints("sgFIXED")
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            sk.Insert3DSketch(True)
        points, lines = self._sketch_parts(self._take_new(before, "frame sketch", f"{name}_Sketch"))
        model.ClearSelection2(True)
        corner = min(points, key=lambda p: math.dist(o, [m_to_mm(c) for c in (p.X, p.Y, p.Z)]), default=None)
        if len(lines) != 2 or corner is None or not (  # the lines come in the order they were drawn: X, then Y
                corner.Select4(False, self._mark(1)) and lines[0].Select4(True, self._mark(2))
                and lines[1].Select4(True, self._mark(4))):
            model.ClearSelection2(True)
            raise SolidWorksError("Could not select the frame's origin and axes.")
        before = self._feature_names()
        fm = binding.wrap(model.FeatureManager, self._mod.IFeatureManager)
        fm.InsertCoordinateSystem(False, False, False)
        model.ClearSelection2(True)
        feat = self._take_new(before, "coordinate system", name)
        ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
        made = binding.wrap(ext.GetCoordinateSystemTransformByName(feat.Name), self._mod.IMathTransform).ArrayData
        self._check_place("coordinate system", math.dist([m_to_mm(c) for c in made[9:12]], o))
        if any(math.dist(made[3 * i:3 * i + 3], axis) > TURNED for i, axis in enumerate(wanted)):
            raise SolidWorksError("SolidWorks turned the coordinate system another way than asked for.")
        return {"ok": True, "feature": feat.Name, "origin_mm": o}

    def add_helix(self, diameter_mm: float, pitch_mm: float, revolutions: float, plane: str = "top",
                  offset_mm: float = 0.0, center_mm: list = (0, 0), clockwise: bool = False,
                  taper_deg: float = 0.0, spiral: bool = False, start_angle_deg: float = 0.0,
                  name: str = "Helix") -> dict:
        """A helix (springs, threads, cooling coils) or flat spiral from a circle on a plane."""
        model = self._require_model()
        self._require_part()
        r = diameter_mm / 2
        ref, _ = self._plane_at(plane, offset_mm)
        before = self._profile_feature_names()
        model.ClearSelection2(True)
        ref.Select2(False, 0)
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sk.InsertSketch(True)
        try:
            sk.AddToDB = True
            c = sk.CreateCircleByRadius(mm_to_m(center_mm[0]), mm_to_m(center_mm[1]), 0.0, mm_to_m(r))
            if c is None:
                raise SolidWorksError("Could not draw the helix circle.")
            model.ClearSelection2(True)
            binding.wrap(c, self._mod.ISketchSegment).Select4(False, None)
            model.SketchAddConstraints("sgFIXED")
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            sk.InsertSketch(True)
        new = self._profile_feature_names() - before
        sketch = new.pop()
        model.ClearSelection2(True)
        self._select_sketch(sketch)
        before = self._feature_names()
        height = pitch_mm * revolutions
        model.InsertHelix(False, clockwise, bool(taper_deg), False, SW_HELIX_SPIRAL if spiral else SW_HELIX_PITCH_REV,
                          mm_to_m(height), mm_to_m(pitch_mm), float(revolutions), math.radians(taper_deg),
                          math.radians(start_angle_deg))
        model.ClearSelection2(True)
        feat = self._take_new(before, "helix", name)
        return {"ok": True, "feature": feat.Name, "sketch": sketch, "height_mm": height,
                "length_mm": round(revolutions * math.hypot(math.pi * diameter_mm, pitch_mm), 3)}

    # --- analysis -------------------------------------------------------------

    def section_properties(self, face=None, sketch: str | None = None) -> dict:
        """Area, centroid and second moments of a planar face (list_faces index)
        or of a closed sketch (an airfoil section): I about the centroid and
        principal axes, mm units. For beam and wing-spar checks."""
        model = self._require_model()
        self._require_part()
        temp = None
        if sketch:
            before = self._feature_names()
            model.ClearSelection2(True)
            self._select_sketch(sketch)
            model.InsertPlanarRefSurface()
            model.ClearSelection2(True)
            temp = self._take_new(before, "temporary section surface", None)
            body = self._sheet_bodies()
            target = None
            for b in body:
                for f in b.GetFaces() or ():
                    target = f
            faces = [target]
        elif face is not None:
            faces = [self._face(face)]
        else:
            raise SolidWorksError("Give a planar face index or a closed sketch.")
        try:
            ext = binding.wrap(model.Extension, self._mod.IModelDocExtension)
            res = ext.GetSectionProperties2(_dispatches(faces))
        finally:
            if temp is not None:
                model.ClearSelection2(True)
                temp.Select2(False, 0)
                model.EditDelete()
                model.ClearSelection2(True)
        if not res or int(res[0]) != 0:
            raise SolidWorksError(f"SolidWorks could not compute section properties (status {res[0] if res else None}).")
        # [status, area, cx, cy, cz, Ixx, Iyy, Izz, Ixy, Izx, Iyz (centroid, model axes),
        #  polar J, principal-axis angle (rad), principal I1, I2] (checked on a rectangle)
        m4 = 1e12
        out = {"area_mm2": round(res[1] * 1e6, 4), "centroid_mm": [round(m_to_mm(c), 4) for c in res[2:5]],
               "inertia_centroid_mm4": {"Ixx": round(res[5] * m4, 2), "Iyy": round(res[6] * m4, 2),
                                        "Izz": round(res[7] * m4, 2), "Ixy": round(res[8] * m4, 2),
                                        "Izx": round(res[9] * m4, 2), "Iyz": round(res[10] * m4, 2)},
               "polar_mm4": round(res[11] * m4, 2) if len(res) > 11 else None}
        if len(res) > 14:
            out["principal_axis_angle_deg"] = round(math.degrees(res[12]), 4)
            out["principal_mm4"] = [round(res[13] * m4, 2), round(res[14] * m4, 2)]
        return {"ok": True, **out}

    def bending_check(self, sketch: str, semi_span_mm: float, load_n: float, distribution: str = "elliptical",
                      yield_mpa: float | None = None, youngs_gpa: float | None = None,
                      bending_axis: str = "x") -> dict:
        """Hand-calc root bending of a cantilever wing/beam of the given section
        (a closed sketch at the root; uniform section assumed): load_n on one
        side, 'uniform', 'elliptical' or 'tip' distribution. Root moment, max
        bending stress M*c/I, tip deflection (when youngs_gpa given) and margin
        of safety against yield_mpa. Not an FEA: a sizing check."""
        sp = self.section_properties(sketch=sketch)
        arms = {"uniform": 0.5, "elliptical": 4 / (3 * math.pi), "tip": 1.0}
        if distribution not in arms:
            raise SolidWorksError(f"distribution must be one of {', '.join(arms)}.")
        moment = load_n * arms[distribution] * semi_span_mm  # N*mm
        inertia = sp["inertia_centroid_mm4"]["Ixx" if bending_axis == "x" else "Iyy"]
        sk = binding.wrap(self._history_feature(sketch).GetSpecificFeature2(), self._mod.ISketch)
        to_model = binding.wrap(binding.wrap(sk.ModelToSketchTransform, self._mod.IMathTransform).Inverse(),
                                self._mod.IMathTransform)
        coords = []
        for p in sk.GetSketchPoints2() or ():
            p = binding.wrap(p, self._mod.ISketchPoint)
            coords.append(self._to_model_mm(to_model, p.X, p.Y, p.Z))
        for s in sk.GetSketchSegments() or ():
            try:
                for p in binding.wrap(s, self._mod.ISketchSpline).GetPoints2() or ():
                    p = binding.wrap(p, self._mod.ISketchPoint)
                    coords.append(self._to_model_mm(to_model, p.X, p.Y, p.Z))
            except Exception:  # noqa: BLE001
                pass
        axis = 1 if bending_axis == "x" else 0
        cen = sp["centroid_mm"][axis]
        c = max(abs(p[axis] - cen) for p in coords) if coords else None
        stress = moment * c / inertia if c and inertia else None  # N/mm^2 = MPa
        out = {"ok": True, "root_moment_Nm": round(moment / 1000, 3), "I_mm4": inertia,
               "c_mm": round(c, 4) if c else None, "max_bending_stress_MPa": round(stress, 3) if stress else None,
               "section": sp}
        if yield_mpa and stress:
            out["margin_of_safety"] = round(yield_mpa / stress - 1, 3)
        if youngs_gpa:
            e = youngs_gpa * 1000  # N/mm^2
            L = semi_span_mm
            factor = {"uniform": 1 / 8, "tip": 1 / 3, "elliptical": 0.1}[distribution]  # elliptical ~ approx.
            out["tip_deflection_mm"] = round(factor * load_n * L**3 / (e * inertia), 3)
        return out

    def _sample_normals(self, face, n: int = 5):
        surf = binding.wrap(face.GetSurface(), self._mod.ISurface)
        u0, u1, v0, v1 = (face.GetUVBounds() or (0, 1, 0, 1))[:4]
        flip = -1.0 if face.FaceInSurfaceSense() else 1.0  # gives the outward normal (verified on a box)
        for i in range(n):
            for j in range(n):
                u = u0 + (u1 - u0) * (i + 0.5) / n
                v = v0 + (v1 - v0) * (j + 0.5) / n
                ev = surf.Evaluate(u, v, 0, 0)
                if not ev:
                    continue
                nx, ny, nz = ev[-3:]
                pt = ev[:3]
                yield pt, [flip * nx, flip * ny, flip * nz]

    def draft_analysis(self, pull_direction: str = "+z", min_draft_deg: float = 1.0) -> dict:
        """Check each face of the solid against a mould pull direction: faces
        with less draft than min_draft_deg, and undercut faces (facing against
        the pull where something blocks them is not checked: negative draft only)."""
        self._require_model()
        self._require_part()
        d = self._parse_direction(pull_direction)
        out, counts = [], {"positive": 0, "insufficient": 0, "vertical": 0, "negative": 0}
        for i, f in enumerate(self._solid().GetFaces() or ()):
            f = binding.wrap(f, self._mod.IFace2)
            angles = []
            for _, nrm in self._sample_normals(f, 4):
                ln = math.sqrt(sum(c * c for c in nrm)) or 1
                dot = sum(a * b for a, b in zip(nrm, d)) / ln
                angles.append(90 - math.degrees(math.acos(max(-1, min(1, abs(dot))))) if abs(dot) < 1 else 90.0)
                angles[-1] = math.copysign(angles[-1], dot) if dot else 0.0
            if not angles:
                continue
            lo = min(angles, key=abs)
            if abs(lo) < 0.01:
                cls = "vertical"
            elif abs(lo) < min_draft_deg:
                cls = "insufficient"
            elif lo < 0 and max(angles) < 0 and abs(lo) < 89.9:
                cls = "negative"
            else:
                cls = "positive"
            counts[cls] += 1
            if cls != "positive":
                out.append({"face": i, "class": cls, "min_draft_deg": round(lo, 3),
                            "area_mm2": round(f.GetArea() * 1e6, 2)})
        return {"ok": True, "pull_direction": pull_direction, "min_draft_deg": min_draft_deg,
                "counts": counts, "faces_needing_draft": out}

    def thickness_analysis(self, min_thickness_mm: float) -> dict:
        """Wall thickness straight through the material (casting, sheet, print), by solidworks-mcp's
        measurement: rays from points min_thickness_mm apart over every face. The few rays per face we
        used before could miss a thin spot on a large face."""
        self._require_model()
        self._require_part()
        if min_thickness_mm <= 0:
            raise SolidWorksError(f"min_thickness_mm must be above 0 (got {min_thickness_mm}).")
        body = self._solid_body()
        triangles = [(index, *tri) for index, face in enumerate(self._body_faces(body))
                     for tri in self._face_triangles(binding.wrap(face, self._mod.IFace2))]
        walls = self._thin_walls(body, triangles, min_thickness_mm)
        return {"ok": True, "min_thickness_mm": min_thickness_mm, "thinnest_mm": walls["thinnest_mm"],
                "faces_below_min": walls["faces"], "sample_spacing_mm": walls["sample_spacing_mm"], "rays": walls["rays"]}

    def simulation_status(self) -> dict:
        """Whether SOLIDWORKS Simulation (FEA) can be driven: the add-in has to be
        installed, licensed and switched on (Tools > Add-ins > SOLIDWORKS Simulation)."""
        sw = self._ensure()
        obj = sw.GetAddInObject("SldWorks.Simulation")
        return {"ok": True, "simulation_available": obj is not None,
                "hint": None if obj is not None else
                "Turn on SOLIDWORKS Simulation in Tools > Add-ins (needs a Simulation licence: SOLIDWORKS Premium "
                "or Simulation Standard/Professional). Until then use bending_check and section_properties."}
