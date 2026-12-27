"""Batch 5b: the rest of the Surfaces toolbar, curves on surfaces, and surface checks.

Mixin for AeroSession. Faces and edges are picked by a point on them ([x, y, z] in mm), which
works alike on solid and surface bodies and survives a rebuild; inspect_surface lists the points.
Every tool measures its result and refuses one that changed nothing.
"""

import contextlib
import math

import pythoncom
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

SW_BODY_SOLID, SW_BODY_SHEET = 0, 1
PICK_MM = 0.1
# InsertRuledSurfaceFromEdge2's own numbering (one lower than swRuledSurfaceType_e)
RULED = {"tangent": 0, "normal": 1, "tapered": 2, "perpendicular": 3, "sweep": 4}
UNTRIM_FACE = {"all": 0, "internal": 1, "external": 2}
SIDES = {"outside": 0, "inside": 1, "both": 2}
# swFeatureFilletOptions_e: propagate + uniform radius + attach edges + keep features
FILLET_OPTIONS = 1 | 2 | 64 | 128
FILLET_EDGE, FILLET_FACE = 0, 2


def _point(value, what: str) -> list:
    """[x, y, z] in mm as floats; pure, unit-tested."""
    try:
        point = [float(c) for c in value]
    except (TypeError, ValueError):
        point = []
    if len(point) != 3:
        raise SolidWorksError(f"{what} is a point [x, y, z] in mm (got {value!r}).")
    return point


def _points(values, what: str) -> list:
    """A list of points; one bare point counts as a list of one. Pure, unit-tested."""
    if isinstance(values, (list, tuple)) and len(values) == 3 and not any(isinstance(v, (list, tuple)) for v in values):
        values = [values]
    if not values:
        raise SolidWorksError(f"{what} is empty.")
    return [_point(v, what) for v in values]


class SurfaceTools:
    # --- picking ---------------------------------------------------------------

    def _all_bodies(self, kind: str = "any") -> list:
        part = binding.wrap(self._require_model(), self._mod.IPartDoc)
        self._require_part()
        kinds = {"any": (SW_BODY_SHEET, SW_BODY_SOLID), "surface": (SW_BODY_SHEET,), "solid": (SW_BODY_SOLID,)}[kind]
        return [binding.wrap(b, self._mod.IBody2) for k in kinds for b in (part.GetBodies2(k, False) or ())]

    def _body_by_name(self, name: str, kind: str = "any"):
        bodies = self._all_bodies(kind)
        for b in bodies:
            if b.Name.lower() == name.strip().lower():
                return b
        raise SolidWorksError(f"No {'' if kind == 'any' else kind + ' '}body '{name}' "
                              f"(there are: {', '.join(b.Name for b in bodies) or 'none'}).")

    def _near(self, what: str, point_mm, kind: str = "any", skip=()):
        """The face or edge within PICK_MM of a point; surface bodies win a tie with solids."""
        p = [mm_to_m(c) for c in _point(point_mm, f"A picked {what}")]
        best = None
        for b in self._all_bodies(kind):
            if b.Name in skip:
                continue
            for raw in (b.GetFaces() if what == "face" else b.GetEdges()) or ():
                obj = binding.wrap(raw, self._mod.IFace2 if what == "face" else self._mod.IEdge)
                near = obj.GetClosestPointOn(*p)
                if near is None:
                    continue
                gap = m_to_mm(math.dist(p, list(near)[:3]))
                if best is None or gap < best[0] - 1e-6:
                    best = (gap, obj)
        if best is None or best[0] > PICK_MM:
            more = f"; the nearest lies {best[0]:.3g} mm away" if best else ""
            raise SolidWorksError(f"No {what} at {list(point_mm)}{more}. inspect_surface and list_edges give points.")
        return best[1]

    def _fm(self):
        return binding.wrap(self._model.FeatureManager, self._mod.IFeatureManager)

    def _ext(self):
        return binding.wrap(self._model.Extension, self._mod.IModelDocExtension)

    def _start(self):
        """Clear the selection and note the features there are, for _made."""
        self._require_part()
        self._model.ClearSelection2(True)
        return self._feature_names()

    def _made(self, before: set, what: str, name: str, hint: str = "") -> dict:
        self._model.ClearSelection2(True)
        new = self._new_features_since(before)
        if not new:
            raise SolidWorksError(f"SolidWorks could not create the {what}. {hint}".strip())
        code, warning = new[-1].GetErrorCode2()
        if code and not warning:
            raise SolidWorksError(f"The {what} was built with error {int(code)}. {hint}".strip())
        return self._finish_any(new[-1], name)

    def _select_tool(self, tool: str, mark: int = 0) -> str:
        """Select a cutting tool by name: front/top/right, a plane, a sketch or a surface body."""
        key = str(tool).strip()
        if any(b.Name.lower() == key.lower() for b in self._sheet_bodies()):
            if not self._body_by_name(key, "surface").Select2(True, self._mark(mark)):
                raise SolidWorksError(f"Could not select the surface body '{key}'.")
            return "surface"
        try:
            plane = self._any_plane(key)
        except SolidWorksError:
            plane = None
        if plane is not None:
            if not plane.Select2(True, mark):
                raise SolidWorksError(f"Could not select the plane '{key}'.")
            return "plane"
        feat = next((f for f in self._iter_features() if f.Name.lower() == key.lower()), None)
        if feat is None or feat.GetTypeName2() not in ("ProfileFeature", "3DProfileFeature"):
            raise SolidWorksError(f"'{tool}' is not a surface body, plane or sketch of this part.")
        self._select_sketch(feat.Name, True, mark)
        return "sketch"

    def _sheet_area(self) -> float:
        return sum(b["area_mm2"] for b in self._sheet_info())

    # --- trimming --------------------------------------------------------------

    def trim_surface(self, tool: str | list, keep_points_mm: list | None = None, remove_points_mm: list | None = None,
                     name: str = "SurfaceTrim") -> dict:
        """Cut surfaces with a plane, sketch or surface body (or two or more surfaces with each
        other) and keep, or remove, the pieces at the given points."""
        if (keep_points_mm is None) == (remove_points_mm is None):
            raise SolidWorksError("Give keep_points_mm or remove_points_mm, one of the two.")
        remove = remove_points_mm is not None
        points = _points(remove_points_mm if remove else keep_points_mm, "The pieces' points")
        tools = [tool] if isinstance(tool, str) else list(tool)
        area = self._sheet_area()
        if not area:
            raise SolidWorksError("The part has no surface bodies to trim.")
        normals = [self._normal_near(p) for p in points]  # also a clear error for a point off every surface
        with self._kept_view():
            for side in (1, -1):  # look at each piece from its front, then from its back
                before = self._start()
                kinds = [self._select_tool(t) for t in tools]
                if len(tools) > 1 and set(kinds) != {"surface"}:
                    raise SolidWorksError("Several tools trim each other (mutual trim), so they must all be surface bodies.")
                fm = self._fm()
                if not fm.PreTrimSurface(len(tools) > 1, True, False, remove):
                    raise SolidWorksError(f"SolidWorks could not prepare the trim with {', '.join(tools)}: "
                                          "does it cross the surface?")
                ext = self._ext()
                for p, n in zip(points, normals):
                    # a piece is picked as on screen, so it must face the viewer; the call picks it and
                    # still answers False (verified), so the outcome is judged by the geometry below
                    self._face_viewer([side * c for c in n])
                    ext.SelectByID2("", "SURFACEBODY", *(mm_to_m(c) for c in p), True, 0, None, 0)
                fm.PostTrimSurface(True)
                self._model.ClearSelection2(True)
                new = self._new_features_since(before)
                left = self._sheet_area()
                if new and left < area - 1e-3 and all(self._on_sheet(p) != remove for p in points):
                    result = self._made(before, "surface trim", name)
                    return {**result, "area_before_mm2": round(area, 3), "area_after_mm2": round(left, 3)}
                for feat in new:
                    feat.Select2(False, 0)
                    ext.DeleteSelection2(0)
        raise SolidWorksError("SolidWorks could not trim to the pieces asked for: does the tool cross the whole surface, "
                              "and does each point lie well inside its piece?")

    def _on_sheet(self, point_mm) -> bool:
        try:
            return self._near("face", point_mm, "surface") is not None
        except SolidWorksError:
            return False

    def _normal_near(self, point_mm) -> list:
        face = self._near("face", point_mm, "surface")
        surface = binding.wrap(face.GetSurface(), self._mod.ISurface)
        return list(surface.EvaluateAtPoint(*(mm_to_m(c) for c in point_mm)))[:3]

    # standard view that looks at a face pointing along each axis (swStandardViews_e)
    _VIEW_TOWARDS = {(0, 1): 4, (0, -1): 3, (1, 1): 5, (1, -1): 6, (2, 1): 1, (2, -1): 2}

    def _face_viewer(self, normal: list) -> None:
        axis = max(range(3), key=lambda i: abs(normal[i]))
        self._model.ShowNamedView2("", self._VIEW_TOWARDS[axis, 1 if normal[axis] >= 0 else -1])
        self._model.ViewZoomtofit2()

    @contextlib.contextmanager
    def _kept_view(self):
        """Put the user's view back after a tool had to turn the model to pick on it."""
        view = binding.wrap(self._model.ActiveView, self._mod.IModelView)
        saved = (view.Orientation3, view.Scale2, view.Translation3) if view is not None else None
        try:
            yield
        finally:
            if saved is not None:
                try:
                    view.Orientation3, view.Scale2, view.Translation3 = saved
                    self._model.GraphicsRedraw2()
                except pythoncom.com_error:
                    pass

    def untrim_surface(self, face_point_mm: list | None = None, edges_mm: list | None = None, boundary: str = "all",
                       extend_mm: float = 0.0, merge: bool = True, name: str = "SurfaceUntrim") -> dict:
        """Give a trimmed surface its natural boundary back, or fill its holes ('internal')."""
        if (face_point_mm is None) == (edges_mm is None):
            raise SolidWorksError("Give face_point_mm or edges_mm, one of the two.")
        if boundary not in UNTRIM_FACE:
            raise SolidWorksError(f"boundary must be one of {', '.join(UNTRIM_FACE)}.")
        area = self._sheet_area()
        picked = ([self._near("face", face_point_mm, "surface")] if edges_mm is None
                  else [self._near("edge", p, "surface") for p in _points(edges_mm, "edges_mm")])
        before = self._start()
        for obj in picked:
            self._select(obj, True, 0)
        self._fm().InsertUntrimSurface2(UNTRIM_FACE[boundary], 2, mm_to_m(extend_mm), bool(merge), False)
        result = self._made(before, "surface untrim", name, "Only a trimmed surface has a boundary to give back.")
        return {**result, "area_before_mm2": round(area, 3), "area_after_mm2": round(self._sheet_area(), 3)}

    # --- new surfaces from geometry --------------------------------------------

    def add_boundary_surface(self, direction1: list, direction2: list | None = None, name: str = "Boundary") -> dict:
        """A surface through curves in one or two directions: the smoothest way to span a net of sketches."""
        rows = [list(direction1 or ()), list(direction2 or ())]
        if len(rows[0]) + len(rows[1]) < 2 or not rows[0]:
            raise SolidWorksError("A boundary surface needs two or more curves, at least one in direction1.")
        area = self._sheet_area()
        before = self._start()
        for d, sketches in enumerate(rows):
            for i, sketch in enumerate(sketches):
                # by the feature, not by a point: the point's place on the screen then decides whether it works
                if not self._history_feature(sketch).Select2(True, 8193 + d + 8192 * i):
                    raise SolidWorksError(f"Could not select the sketch '{sketch}'.")
        fm = self._fm()
        for d, sketches in enumerate(rows):
            for i in range(len(sketches)):
                fm.SetNetBlendCurveData(d, i, 0, 0.0, 1.0, True)
            fm.SetNetBlendDirectionData(d, 32, 0, False, False)
        fm.InsertNetBlend2(2, len(rows[0]), len(rows[1]), False, 0.0001, False, True, True, True, False, -1, -1, False,
                           -1, False, False, -1, False, -1, True, False)
        result = self._made(before, "boundary surface", name,
                            "Curves in the two directions must touch each other, and be listed in order.")
        return {**result, "area_added_mm2": round(self._sheet_area() - area, 3)}

    def add_ruled_surface(self, edges_mm: list, distance_mm: float, kind: str = "normal", direction: str | None = None,
                          angle_deg: float = 0.0, flip: bool = False, other_face: bool = False, knit: bool = True,
                          name: str = "RuledSurface") -> dict:
        """A flat-ruled strip off edges: tangent or normal to their face, or along a direction."""
        if kind not in RULED:
            raise SolidWorksError(f"kind must be one of {', '.join(RULED)}.")
        if distance_mm <= 0:
            raise SolidWorksError("distance_mm must be above 0.")
        if kind in ("tapered", "perpendicular", "sweep") and not direction:
            raise SolidWorksError(f"A {kind} ruled surface needs direction: the plane whose normal it follows.")
        picked = [self._near("edge", p) for p in _points(edges_mm, "edges_mm")]
        area = self._sheet_area()
        before = self._start()
        for e in picked:
            self._select(e, True, 6 if other_face else 4)
        if direction and not self._any_plane(direction).Select2(True, 1):
            raise SolidWorksError(f"Could not select the plane '{direction}'.")
        self._fm().InsertRuledSurfaceFromEdge2(RULED[kind], mm_to_m(distance_mm), bool(flip), bool(flip), bool(knit),
                                               math.radians(angle_deg), False, 0.0, 0.0, 0.0, True)
        result = self._made(before, "ruled surface", name)
        return {**result, "area_added_mm2": round(self._sheet_area() - area, 3)}

    def add_mid_surface(self, position: float = 0.5, knit: bool = True, name: str = "MidSurface") -> dict:
        """The sheet halfway between a thin solid's parallel faces, for shell analysis."""
        if not 0 <= position <= 1:
            raise SolidWorksError("position runs from 0 (one face) to 1 (the other); 0.5 is the middle.")
        if not self._all_bodies("solid"):
            raise SolidWorksError("A mid-surface needs a solid body.")
        area = self._sheet_area()
        before = self._start()
        self._fm().InsertMidSurface(None, None, 2 * position - 1, bool(knit))
        result = self._made(before, "mid-surface", name, "It needs pairs of parallel faces.")
        return {**result, "area_added_mm2": round(self._sheet_area() - area, 3)}

    def copy_faces(self, faces_mm: list, offset_mm: float = 0.0, name: str = "FaceCopy") -> dict:
        """Lift faces off a solid or surface as a new surface body, in place (0) or offset."""
        picked = [self._near("face", p) for p in _points(faces_mm, "faces_mm")]
        area = self._sheet_area()
        before = self._start()
        for f in picked:
            self._select(f, True, 0)
        self._model.InsertOffsetSurface(mm_to_m(abs(offset_mm)), offset_mm < 0)
        result = self._made(before, "face copy", name, "Offset less than the smallest radius of curvature.")
        return {**result, "area_added_mm2": round(self._sheet_area() - area, 3)}

    def flatten_surface(self, face_mm: list, anchor_vertex_mm: list | None = None, accuracy: int = 3,
                        name: str = "SurfaceFlatten") -> dict:
        """Unroll a (doubly) curved face to its flat pattern: skins, gores, fabric and composite plies."""
        if not 1 <= int(accuracy) <= 10:
            raise SolidWorksError("accuracy runs from 1 (finest) to 10 (coarsest).")
        face = self._near("face", face_mm)
        source = face.GetArea() * 1e6
        vertices = []
        for raw in face.GetEdges() or ():
            edge = binding.wrap(raw, self._mod.IEdge)
            vertices += [binding.wrap(v, self._mod.IVertex) for v in (edge.GetStartVertex(), edge.GetEndVertex()) if v]
        if not vertices:
            raise SolidWorksError("The face has no corner to flatten from (a closed face such as a full cylinder): "
                                  "split it with split_faces first.")
        target = [mm_to_m(c) for c in anchor_vertex_mm] if anchor_vertex_mm else list(vertices[0].GetPoint())
        anchor = min(vertices, key=lambda v: math.dist(target, list(v.GetPoint())))
        area = self._sheet_area()
        before = self._start()
        self._select(face, True, 1)
        self._select(anchor, True, 16)
        self._fm().InsertFlattenSurface2(int(accuracy), False)
        result = self._made(before, "surface flatten", name, "This tool belongs to SOLIDWORKS Premium.")
        flat = self._sheet_area() - area
        return {**result, "curved_area_mm2": round(source, 3), "flat_area_mm2": round(flat, 3),
                "area_change_pct": round((flat / source - 1) * 100, 4)}

    # --- surfaces acting on solids ---------------------------------------------

    def cut_with_surface(self, tool: str, flip: bool = False, name: str = "SurfaceCut") -> dict:
        """Slice the solid with a surface body or plane and drop one side."""
        if not self._all_bodies("solid"):
            raise SolidWorksError("There is no solid body to cut.")
        volume = self.get_mass_properties()["mass_properties"]["volume_mm3"]
        before = self._start()
        if self._select_tool(tool) == "sketch":
            raise SolidWorksError("Cut with a surface body or a plane; for a sketch use cut_sketch.")
        self._fm().InsertCutSurface(bool(flip), 0, False, True, None)
        result = self._made(before, "surface cut", name, "The surface must cross the whole solid.")
        after = result["mass_properties"]["volume_mm3"]
        if after >= volume - 1e-6:
            raise SolidWorksError("The cut removed nothing.")
        return {**result, "volume_removed_mm3": round(volume - after, 4)}

    def thicken_cut(self, thickness_mm: float, body: str | None = None, side: str = "both",
                    name: str = "ThickenCut") -> dict:
        """Cut a slot the shape of a surface body, thickness_mm wide, out of the solid."""
        if side not in SIDES:
            raise SolidWorksError(f"side must be one of {', '.join(SIDES)}.")
        if thickness_mm <= 0:
            raise SolidWorksError("thickness_mm must be above 0.")
        if not self._all_bodies("solid"):
            raise SolidWorksError("There is no solid body to cut.")
        sheet = self._sheet_body(body)
        volume = self.get_mass_properties()["mass_properties"]["volume_mm3"]
        before = self._start()
        if not sheet.Select2(False, self._mark(1)):
            raise SolidWorksError(f"Could not select the surface body '{sheet.Name}'.")
        # two-sided puts the thickness on EACH side
        t = thickness_mm / 2 if side == "both" else thickness_mm
        self._fm().FeatureCutThicken(mm_to_m(t), SIDES[side], 0, False, False, True)
        result = self._made(before, "thickened cut", name)
        after = result["mass_properties"]["volume_mm3"]
        if after >= volume - 1e-6:
            raise SolidWorksError("The cut removed nothing: the surface does not reach the solid.")
        return {**result, "volume_removed_mm3": round(volume - after, 4)}

    def replace_face(self, faces_mm: list, surface_body: str, name: str = "ReplaceFace") -> dict:
        """Swap faces of a solid for a surface body; the neighbours extend or trim to meet it."""
        picked = [self._near("face", p, "solid") for p in _points(faces_mm, "faces_mm")]
        sheet = self._body_by_name(surface_body, "surface")
        volume = self.get_mass_properties()["mass_properties"]["volume_mm3"]
        before = self._start()
        for f in picked:
            self._select(f, True, 1)
        if not sheet.Select2(True, self._mark(2)):
            raise SolidWorksError(f"Could not select the surface body '{sheet.Name}'.")
        self._model.InsertFeatureReplaceFace()
        result = self._made(before, "face replacement", name,
                            "The surface must be wide enough for the neighbouring faces to reach it.")
        after = result["mass_properties"]["volume_mm3"]
        return {**result, "volume_change_mm3": round(after - volume, 4)}

    # --- blending --------------------------------------------------------------

    def fillet_surface(self, radius_mm: float, edges_mm: list | None = None, face1_mm: list | None = None,
                       face2_mm: list | None = None, curvature_continuous: bool = False,
                       name: str = "SurfaceFillet") -> dict:
        """Round edges inside a knitted surface, or blend two faces that need not touch."""
        if radius_mm <= 0:
            raise SolidWorksError("radius_mm must be above 0.")
        by_face = face1_mm is not None and face2_mm is not None
        if by_face == (edges_mm is not None):
            raise SolidWorksError("Give edges_mm, or face1_mm and face2_mm.")
        options = FILLET_OPTIONS | (256 if curvature_continuous else 0)
        if by_face:
            picked = [(self._near("face", face1_mm), 2), (self._near("face", face2_mm), 4)]
        else:
            picked = [(self._near("edge", p), 1) for p in _points(edges_mm, "edges_mm")]
        before = self._start()
        for obj, mark in picked:
            self._select(obj, True, mark)
        self._fm().FeatureFillet3(options, mm_to_m(radius_mm), 0.0, 0.0, FILLET_FACE if by_face else FILLET_EDGE, 0, 0,
                                  None, None, None, None, None, None, None)
        return self._made(before, "surface fillet", name,
                          "The radius must fit both faces, and an edge must join two faces of ONE body (knit first).")

    # --- bodies ----------------------------------------------------------------

    def move_copy_body(self, bodies: list, translate_mm: list | None = None, rotate_deg: list | None = None,
                       about_mm: list = (0, 0, 0), copies: int = 0, name: str = "BodyMove") -> dict:
        """Shift or turn solid or surface bodies; copies > 0 leaves the original and adds that many."""
        if (translate_mm is None) == (rotate_deg is None):
            raise SolidWorksError("Give translate_mm or rotate_deg; one feature does one of the two.")
        if copies < 0:
            raise SolidWorksError("copies must be 0 (move) or more.")
        shift = _point(translate_mm, "translate_mm") if translate_mm is not None else [0.0] * 3
        turn = _point(rotate_deg, "rotate_deg") if rotate_deg is not None else [0.0] * 3
        if not any(shift) and not any(turn):
            raise SolidWorksError("That moves nothing.")
        picked = [self._body_by_name(b) for b in ([bodies] if isinstance(bodies, str) else bodies)]
        count = len(self._all_bodies())
        before = self._start()
        for b in picked:
            if not b.Select2(True, self._mark(1)):
                raise SolidWorksError(f"Could not select the body '{b.Name}'.")
        self._fm().InsertMoveCopyBody2(*(mm_to_m(c) for c in shift), 0.0, *(mm_to_m(c) for c in _point(about_mm, "about_mm")),
                                       # SolidWorks takes the angles Z, Y, X (measured)
                                       *(math.radians(a) for a in reversed(turn)), copies > 0, max(copies, 1))
        result = self._made(before, "body move", name)
        now = [b.Name for b in self._all_bodies()]
        if copies and len(now) != count + copies * len(picked):
            raise SolidWorksError(f"Expected {copies * len(picked)} new bodies, found {len(now) - count}.")
        return {**result, "bodies": now}

    def delete_body(self, bodies: list, keep: bool = False, name: str = "BodyDelete") -> dict:
        """Remove bodies with a feature (undo it with delete_feature), or keep only the ones named."""
        picked = [self._body_by_name(b) for b in ([bodies] if isinstance(bodies, str) else bodies)]
        everything = self._all_bodies()
        if not picked or len(picked) == len(everything):
            raise SolidWorksError("Name some of the bodies, not none or all of them: "
                                  + ", ".join(b.Name for b in everything))
        want = len(picked) if keep else len(everything) - len(picked)
        before = self._start()
        for b in picked:
            if not b.Select2(True, self._mark(0)):
                raise SolidWorksError(f"Could not select the body '{b.Name}'.")
        self._fm().InsertDeleteBody2(bool(keep))
        result = self._made(before, "body delete", name)
        now = [b.Name for b in self._all_bodies()]
        if len(now) != want:
            raise SolidWorksError(f"Expected {want} bodies to remain, found {len(now)}.")
        return {**result, "bodies": now}

    # --- curves on surfaces ----------------------------------------------------

    def split_faces(self, sketch: str, faces_mm: list, both_directions: bool = True, flip: bool = False,
                    name: str = "SplitLine") -> dict:
        """Divide faces along a projected sketch: separate colours, loads, drafts or flat patterns."""
        picked = [self._near("face", p) for p in _points(faces_mm, "faces_mm")]
        count = sum(len(b.GetFaces() or ()) for b in self._all_bodies())
        before = self._start()
        self._select_sketch(sketch, True, 4)
        for f in picked:
            self._select(f, True, 1)
        self._model.InsertSplitLineProject(not both_directions, bool(flip))
        result = self._made(before, "split line", name, "The sketch must cross the faces from edge to edge.")
        now = sum(len(b.GetFaces() or ()) for b in self._all_bodies())
        if now <= count:
            raise SolidWorksError("The sketch split no face.")
        return {**result, "faces_before": count, "faces_after": now}

    def project_curve(self, sketch: str, faces_mm: list, reverse: bool | None = None, name: str = "ProjectedCurve") -> dict:
        """Wrap a flat sketch onto faces as a 3D curve: a sweep path, trim line or stripe."""
        picked = [self._near("face", p) for p in _points(faces_mm, "faces_mm")]
        # the sketch goes one way along its normal: unless told which, try both
        for way in ((1, 0) if reverse is None else (int(reverse),)):
            before = self._start()
            self._select_sketch(sketch, True, 0)
            for f in picked:
                self._select(f, True, 0)
            self._model.InsertProjectedSketch2(way)
            self._model.ClearSelection2(True)
            if self._new_features_since(before):
                break
        return self._curve_result(self._take_new(before, "projected curve (does the sketch lie over the face?)", name))

    def add_composite_curve(self, curves: list, edges_mm: list | None = None, name: str = "CompositeCurve") -> dict:
        """Join sketches, curves and edges that meet end to end into one path."""
        edges = [self._near("edge", p) for p in _points(edges_mm, "edges_mm")] if edges_mm else []
        if len(curves or ()) + len(edges) < 2:
            raise SolidWorksError("Name two or more curves, sketches or edges that meet end to end.")
        before = self._start()
        for c in curves or ():
            if not self._feature_by_name(c).Select2(True, 1):
                raise SolidWorksError(f"Could not select '{c}'.")
        for e in edges:
            self._select(e, True, 1)
        self._model.InsertCompositeCurve()
        self._model.ClearSelection2(True)
        return self._curve_result(self._take_new(before, "composite curve (do the pieces meet?)", name))

    def _curve_result(self, feat) -> dict:
        curve = binding.wrap(feat.GetSpecificFeature2(), self._mod.IReferenceCurve)
        length = 0.0
        for raw in (curve.GetSegments() if curve is not None else None) or ():
            segment = binding.wrap(binding.wrap(raw, self._mod.IEdge).GetCurve(), self._mod.ICurve)
            params = binding.wrap(raw, self._mod.IEdge).GetCurveParams2()
            length += segment.GetLength3(params[6], params[7])
        return {"ok": True, "feature": feat.Name, "length_mm": round(m_to_mm(length), 4) if length else None}

    # --- checks ----------------------------------------------------------------

    def inspect_surface(self, body: str | None = None, samples: int = 9) -> dict:
        """A body's faces and edges with a point on each, open edges, and the tightest curvature."""
        b = self._sheet_body(body) if body is None else self._body_by_name(body)
        n = max(3, min(int(samples), 25))
        faces = []
        for raw in b.GetFaces() or ():
            face = binding.wrap(raw, self._mod.IFace2)
            surface = binding.wrap(face.GetSurface(), self._mod.ISurface)
            u0, u1, v0, v1 = list(face.GetUVBounds())[:4]
            tightest, middle, centre = None, None, None
            for i in range(n):
                for j in range(n):
                    u, v = u0 + (u1 - u0) * (i + .5) / n, v0 + (v1 - v0) * (j + .5) / n
                    p = list(surface.Evaluate(u, v, 0, 0))[:3]
                    near = face.GetClosestPointOn(*p)
                    if near is None or math.dist(p, list(near)[:3]) > 1e-6:
                        continue  # outside the trimmed boundary
                    off = (i + .5 - n / 2) ** 2 + (j + .5 - n / 2) ** 2
                    if centre is None or off < centre:
                        centre, middle = off, p
                    k = surface.EvaluateAtPoint(*p)
                    if k is not None and len(k) >= 11:
                        bend = max(abs(k[9]), abs(k[10]))
                        if bend > 1e-6 and (tightest is None or bend > tightest):
                            tightest = bend
            faces.append({"point_mm": [round(m_to_mm(c), 4) for c in middle] if middle else None,
                          "area_mm2": round(face.GetArea() * 1e6, 3),
                          "min_radius_mm": round(m_to_mm(1 / tightest), 4) if tightest else None})
        edges = []
        for raw in b.GetEdges() or ():
            edge = binding.wrap(raw, self._mod.IEdge)
            curve = binding.wrap(edge.GetCurve(), self._mod.ICurve)
            data = binding.wrap(edge.GetCurveParams3(), self._mod.ICurveParamData)
            t0, t1 = data.UMinValue, data.UMaxValue
            # an edge that runs against its curve can report mirrored parameters: keep the one on the edge
            middles = [list(curve.Evaluate(t))[:3] for t in ((t0 + t1) / 2, -(t0 + t1) / 2)]
            point = min(middles, key=lambda q: math.dist(q, list(edge.GetClosestPointOn(*q))[:3]))
            sides = [f for f in (edge.GetTwoAdjacentFaces2() or ()) if f is not None]
            edges.append({"point_mm": [round(m_to_mm(c), 4) for c in point], "open": len(sides) < 2,
                          "length_mm": round(m_to_mm(abs(curve.GetLength3(t0, t1))), 4)})
        open_edges = [e for e in edges if e["open"]]
        radii = [f["min_radius_mm"] for f in faces if f["min_radius_mm"]]
        return {"ok": True, "body": b.Name, "closed": not open_edges, "faces": faces, "edges": edges,
                "open_edges": len(open_edges), "open_length_mm": round(sum(e["length_mm"] for e in open_edges), 4),
                "min_radius_mm": min(radii) if radii else None,
                "note": "An offset or thicken towards the hollow side must stay below min_radius_mm (sampled)."}
