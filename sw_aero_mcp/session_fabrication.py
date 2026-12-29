"""Sheet metal, weldments and moulds: flanges, forming tools, the flat pattern, trimmed tubes, weld beads, split moulds."""

import glob
import math
import os

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from . import unfold as flat
from .session_batch3 import _dispatches
from .session_forms import _doubles
from .session_surfaces import _point, _points

SW_DATA = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "SOLIDWORKS", "SOLIDWORKS 2025")
FORMING = os.path.join(SW_DATA, "design library", "forming tools")
PROFILES = os.path.join(SW_DATA, "weldment profiles")
FLANGE_AT = {"inside": 1, "outside": 2, "bend_outside": 3}  # swFlangePositionTypes_e
TRIM = {"trim": 4, "miter": 1, "butt": 2, "butt_other": 3}  # swSolidworksWeldmentEndCondOptions_e
COPED = 4
SIDE_MARK, PULL_MARK, PARTING_MARK = 0, 1, 4
SHEET, SOLID = 1, 0


def _file_by_stem(folder: str, pattern: str, name: str, what: str) -> str:
    """A library file by path or by (part of) its name."""
    if os.path.isfile(name):
        return os.path.abspath(name)
    files = glob.glob(os.path.join(folder, "**", pattern), recursive=True)
    key = name.lower().replace("\\", "/").removesuffix(pattern[1:].lower())
    exact = [f for f in files if os.path.splitext(os.path.basename(f))[0].lower() == key]
    found = exact or [f for f in files if key in os.path.relpath(f, folder).lower().replace("\\", "/")]
    if len(found) == 1:
        return found[0]
    names = sorted(os.path.splitext(os.path.relpath(f, folder))[0].replace("\\", "/") for f in (found or files))
    raise SolidWorksError(f"{'Several' if found else 'No'} {what} '{name}'. There {'are' if names else 'is nothing in ' + folder}: "
                          f"{', '.join(names[:40])}{' ...' if len(names) > 40 else ''}")


class FabricationTools:
    # --- sheet metal ----------------------------------------------------------------

    def _need_sheet_metal(self) -> dict:
        self._require_part()
        facts = self._sm_summary()
        if not facts:
            raise SolidWorksError("This part is not sheet metal: start with add_base_flange or convert_to_sheet_metal.")
        return facts

    def add_edge_flange(self, edges_mm: list, length_mm: float | list, angle_deg: float = 90.0, position: str = "inside",
                        inset_mm: float = 0.0, bend_radius_mm: float | None = None, name: str = "EdgeFlange") -> dict:
        facts = self._need_sheet_metal()
        if position not in FLANGE_AT:
            raise SolidWorksError(f"position is one of {', '.join(FLANGE_AT)}.")
        if not 0 < angle_deg < 180:
            raise SolidWorksError("angle_deg must lie between 0 and 180 (90 stands upright).")
        edges = _points(edges_mm, "edges_mm")
        lengths = list(length_mm) if isinstance(length_mm, (list, tuple)) else [length_mm] * len(edges)
        if len(lengths) != len(edges) or min(lengths) <= 0:
            raise SolidWorksError("length_mm is one length, or one for each edge, above 0.")
        radius = bend_radius_mm if bend_radius_mm is not None else facts["bend_radius_mm"]
        result, volume = None, self._volume()
        for k, (at, length) in enumerate(zip(edges, lengths)):
            edge = self._near("edge", at, "solid")
            curve = binding.wrap(edge.GetCurve(), self._mod.ICurve)
            if not curve.IsLine():
                raise SolidWorksError(f"The edge at {at} is not straight; curved flanges: extrude_thin or add_ruled_surface.")
            before = self._start()
            sketch = self._flange_sketch(edge, math.radians(angle_deg), length, inset_mm)
            fm = self._fm()
            fm.InsertSheetMetalEdgeFlange2(_dispatches([edge]), _dispatches([sketch]), 1, math.radians(angle_deg),
                                           mm_to_m(radius), FLANGE_AT[position], 0.0, 1, 0.5, 0.0005, 0.0005, 1,
                                           fm.CreateCustomBendAllowance())
            if not any(f.GetTypeName2() == "EdgeFlange" for f in self._new_features_since(before)):
                raise SolidWorksError(f"SolidWorks could not make the flange at {at}: is it a long edge of the sheet's face, "
                                      "with room for the bend?")
            result = self._made(before, "edge flange", name if len(edges) == 1 else f"{name}{k + 1}")
        return {**result, "flanges": len(edges), "volume_change_mm3": round(self._volume() - volume, 4),
                "sheet_metal": self._sm_summary()}

    def _flange_sketch(self, edge, angle: float, length: float, inset: float):
        """The profile sketch SolidWorks asks for: a rectangle on the picked edge."""
        model = self._model
        raw = model.InsertSketchForEdgeFlange(edge, angle, False)
        if raw is None:
            raise SolidWorksError("SolidWorks could not start a flange on this edge.")
        binding.wrap(raw, self._mod.IFeature).Select2(False, 0)
        model.EditSketch()
        sm = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        try:
            binding.wrap(edge, self._mod.IEntity).Select4(False, None)
            sm.SketchUseEdge(False)
            sketch = binding.wrap(model.GetActiveSketch2(), self._mod.ISketch)
            seg = binding.wrap((sketch.GetSketchSegments() or (None,))[0], self._mod.ISketchSegment)
            ends = self._ends(seg)
            a, b = [(ends[k].X, ends[k].Y) for k in ("start", "end")]
            if inset:
                long = math.dist(a, b)
                step = mm_to_m(inset) / long
                if not 0 < step < 0.5:
                    raise SolidWorksError("inset_mm must be above 0 and less than half the edge.")
                a, b = ([p + (q - p) * step for p, q in zip(a, b)], [q + (p - q) * step for p, q in zip(a, b)])
                model.ClearSelection2(True)
                seg.Select4(False, None)
                model.EditDelete()
            up = mm_to_m(length)
            corners = [(*a, a[0], a[1] + up), (a[0], a[1] + up, b[0], b[1] + up), (b[0], b[1] + up, *b)]
            if inset:
                corners.append((*b, *a))
            sm.AddToDB = True
            for x1, y1, x2, y2 in corners:
                sm.CreateLine(x1, y1, 0, x2, y2, 0)
        finally:
            sm.AddToDB = False
            sm.InsertSketch(True)
            model.ClearSelection2(True)
        return raw

    def add_miter_flange(self, edges_mm: list, length_mm: float, up: bool = True, angle_deg: float = 90.0,
                         position: str = "inside", gap_mm: float = 0.25, name: str = "MiterFlange") -> dict:
        facts = self._need_sheet_metal()
        if position not in FLANGE_AT:
            raise SolidWorksError(f"position is one of {', '.join(FLANGE_AT)}.")
        if length_mm <= 0 or not 0 < angle_deg < 180:
            raise SolidWorksError("length_mm must be above 0 and angle_deg between 0 and 180.")
        edges = [self._near("edge", p, "solid") for p in _points(edges_mm, "edges_mm")]
        first, middles = edges[0], [self._edge_middle(e) for e in edges]
        if not binding.wrap(first.GetCurve(), self._mod.ICurve).IsLine():
            raise SolidWorksError("The first edge must be straight.")
        a = [m_to_mm(c) for c in binding.wrap(first.GetStartVertex(), self._mod.IVertex).GetPoint()]
        b = [m_to_mm(c) for c in binding.wrap(first.GetEndVertex(), self._mod.IVertex).GetPoint()]
        along = flat.unit(flat.sub(b, a))
        sheet, wall = self._sheet_side(first)
        turn = math.radians(angle_deg)
        way = flat.add(flat.mul(wall, math.cos(turn)), flat.mul(sheet, math.sin(turn) * (1 if up else -1)))
        before, volume = self._start(), self._volume()
        plane = self._plane_across(a, along, f"{name}_Plane")
        profile = self._line_sketch(plane, [a, flat.add(a, flat.mul(way, length_mm))], f"{name}_Profile")
        self._model.ClearSelection2(True)
        self._select_sketch(profile)
        for p in middles:  # the edges are new objects after the sketch
            self._select(self._near("edge", p, "solid"), True, 0)
        fm = self._fm()
        fm.InsertSheetMetalMiterFlange(True, mm_to_m(facts["bend_radius_mm"]), mm_to_m(gap_mm), True, True, 0.5, 0.001, 0.001, 1,
                                       False, FLANGE_AT[position], 0, 0, fm.CreateCustomBendAllowance())
        if not any(f.GetTypeName2() in ("MiterFlange", "SMMiteredFlange") or "iter" in f.GetTypeName2()
                   for f in self._new_features_since(before)):
            raise SolidWorksError("SolidWorks could not make the miter flange: pick the edges of one face, on the side the "
                                  "flange rises from (up=False: the other way), joined end to end.")
        out = self._made(before, "miter flange", name)
        return {**out, "edges": len(edges), "volume_change_mm3": round(self._volume() - volume, 4)}

    def _edge_middle(self, edge) -> list:
        pts = self._edge_points(edge)
        return pts[len(pts) // 2] if len(pts) > 2 else flat.mul(flat.add(pts[0], pts[-1]), 0.5)

    def _sheet_side(self, edge) -> tuple:
        """(normal of the sheet's broad face, outward normal of the narrow wall) beside an edge."""
        found = []
        for raw in edge.GetTwoAdjacentFaces2() or ():
            f = binding.wrap(raw, self._mod.IFace2)
            if binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane():
                found.append((f.GetArea(), [float(c) for c in f.Normal]))
        if len(found) != 2:
            raise SolidWorksError("The edge must lie between two flat faces of the sheet.")
        found.sort(reverse=True)
        return found[0][1], found[1][1]

    def _plane_across(self, at_mm: list, normal: list, name: str):
        """A plane through a point, square to a direction (a line drawn there carries it)."""
        line = self.add_3d_sketch([at_mm, flat.add(at_mm, flat.mul(normal, 10.0))], spline=False, name=f"{name}_Line")
        self._model.ClearSelection2(True)
        sketch = binding.wrap(self._history_feature(line["sketch"]).GetSpecificFeature2(), self._mod.ISketch)
        seg = self._segments(sketch)[0]
        ends = self._ends(seg)
        near = min(ends.values(), key=lambda p: math.dist([m_to_mm(c) for c in (p.X, p.Y, p.Z)], at_mm))
        seg.Select4(False, self._mark(0))
        near.Select4(True, self._mark(1))
        raw = self._fm().InsertRefPlane(2, 0, 4, 0, 0, 0)  # square to the line, through its end
        if raw is None:
            raise SolidWorksError("SolidWorks could not put a plane across the edge.")
        self._model.ClearSelection2(True)
        plane = self._last_ref_plane()
        plane.Name = name
        return plane

    def _line_sketch(self, plane, points_mm: list, name: str) -> str:
        """An open chain drawn on a plane from points in the model."""
        known = self._profile_feature_names()
        model = self._model
        model.ClearSelection2(True)
        plane.Select2(False, 0)
        sm = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        sketch = self._open_face_sketch(sm, plane.Name)
        try:
            flat_pts = [self._in_sketch(sketch, p) for p in points_mm]
            sm.AddToDB = True
            for p, q in zip(flat_pts, flat_pts[1:]):
                sm.CreateLine(p[0], p[1], 0, q[0], q[1], 0)
        finally:
            sm.AddToDB = False
            model.ClearSelection2(True)
            sm.InsertSketch(True)
        new = self._profile_feature_names() - known
        if len(new) != 1:
            raise SolidWorksError("SolidWorks left no sketch.")
        feat = self._history_feature(new.pop())
        feat.Name = name
        return feat.Name

    def add_forming_tool(self, tool: str, point_mm: list, angle_deg: float = 0.0,
                         name: str | None = None) -> dict:
        self._need_sheet_metal()
        path = _file_by_stem(FORMING, "*.sldftp", tool, "forming tool")
        p = _point(point_mm, "point_mm")
        face = self._near("face", p, "solid")
        if not binding.wrap(face.GetSurface(), self._mod.ISurface).IsPlane():
            raise SolidWorksError("A forming tool goes on a flat face.")
        faces = sum(b.GetFaceCount() for b in self._part_bodies())
        spot = list(face.GetClosestPointOn(*(mm_to_m(c) for c in p)))[:3]
        volume, before = self._volume(), self._start()
        # the tool goes where the face is picked, and SelectByID2 picks the nearest pixel: 5 mm away on a 3 m sheet (verified)
        pick = self._mark(0)
        pick.X, pick.Y, pick.Z = spot
        if not binding.wrap(face, self._mod.IEntity).Select4(False, pick):
            raise SolidWorksError(f"Could not pick the face at {p}.")
        self._fm().InsertFormToolFeature(path, False, math.radians(angle_deg), "", True, True, True, True, False)
        new = self._new_features_since(before)
        out = self._made(before, "forming tool", name or os.path.splitext(os.path.basename(path))[0])
        if sum(b.GetFaceCount() for b in self._part_bodies()) <= faces:
            raise SolidWorksError("The tool changed nothing: it does not fit on the face there.")
        self._check_place("forming tool", math.dist(self._tool_origin(new[-1]), [m_to_mm(c) for c in spot]))
        return {**out, "tool": path, "volume_change_mm3": round(self._volume() - volume, 4)}

    def _tool_origin(self, feat) -> list:
        """Where a forming tool sits, in mm: the origin of the sketch it keeps (verified with every tool of the library)."""
        sub = feat.GetFirstSubFeature()
        while sub is not None:
            sub = binding.wrap(sub, self._mod.IFeature)
            if sub.GetTypeName2() == "ProfileFeature":
                sketch = binding.wrap(sub.GetSpecificFeature2(), self._mod.ISketch)
                to_model = binding.wrap(binding.wrap(sketch.ModelToSketchTransform, self._mod.IMathTransform).Inverse(),
                                        self._mod.IMathTransform)
                return [m_to_mm(c) for c in to_model.ArrayData[9:12]]
            sub = sub.GetNextSubFeature()
        raise SolidWorksError("The forming tool shows no sketch to read its place from.")

    def add_cross_break(self, face_mm: list, angle_deg: float = 2.0, radius_mm: float = 1.0, name: str = "CrossBreak") -> dict:
        self._need_sheet_metal()
        face = self._near("face", face_mm, "solid")
        before = self._start()
        self._select(face, False, 0)
        self._fm().InsertCrossBreak(math.radians(angle_deg), mm_to_m(radius_mm))
        return {**self._made(before, "cross break", name, "It goes on a flat four-sided face."),
                "note": "SolidWorks shows a cross break as lines for the workshop; the sheet itself stays flat."}

    def add_sheet_gusset(self, bend_mm: list, from_end_mm: float, depth_mm: float = 5.0, width_mm: float = 5.0,
                         flat_back: bool = False, name: str = "SheetGusset") -> dict:
        facts = self._need_sheet_metal()
        bend = self._near("face", bend_mm, "solid")
        if not binding.wrap(bend.GetSurface(), self._mod.ISurface).IsCylinder():
            raise SolidWorksError("bend_mm must be a point on the round inside face of the bend.")
        walls = []
        for raw in bend.GetEdges() or ():
            for f in binding.wrap(raw, self._mod.IEdge).GetTwoAdjacentFaces2() or ():
                if f is None:
                    continue
                f = binding.wrap(f, self._mod.IFace2)
                if binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane():
                    walls.append(f)
        walls = sorted(walls, key=lambda f: -f.GetArea())[:2]
        if len(walls) != 2:
            raise SolidWorksError("The bend has no two flat sides.")
        volume, before = self._volume(), self._start()
        self._select(walls[0], False, 0)
        self._select(walls[1], True, 0)
        t = facts["thickness_mm"]
        self._fm().InsertSheetMetalGussetFeature3(True, mm_to_m(from_end_mm), False, 0, mm_to_m(depth_mm), 0, False, 0, 0, False,
                                                  mm_to_m(width_mm), mm_to_m(t), False, 0, False, 0, False, 0,
                                                  int(bool(flat_back)), False, 0, True, True, True)
        out = self._made(before, "sheet gusset", name, "depth_mm must reach past the bend, and width_mm must leave room for the "
                                                       "sheet's thickness.")
        change = self._volume() - volume
        if abs(change) < 1e-6:
            raise SolidWorksError("The gusset changed nothing.")
        return {**out, "volume_change_mm3": round(change, 4)}

    def break_sheet_corners(self, corners_mm: list, size_mm: float, chamfer: bool = False, name: str = "BreakCorner") -> dict:
        self._need_sheet_metal()
        if size_mm <= 0:
            raise SolidWorksError("size_mm must be above 0.")
        picked = [self._near("edge", p, "solid") for p in _points(corners_mm, "corners_mm")]
        volume, before = self._volume(), self._start()
        for k, e in enumerate(picked):
            self._select(e, k > 0, 0)
        self._model.InsertSheetMetalBreakCorner(int(bool(chamfer)), mm_to_m(size_mm))
        return self._shaped(before, volume, "broken corners", name, "Pick the short edges through the sheet's thickness.")

    def add_lofted_bend(self, sketch1: str, sketch2: str, thickness_mm: float, bend_radius_mm: float = 1.0,
                        inside: bool = False, chord_tolerance_mm: float = 0.5, name: str = "LoftedBend") -> dict:
        self._require_part()
        if thickness_mm <= 0 or chord_tolerance_mm <= 0:
            raise SolidWorksError("thickness_mm and chord_tolerance_mm must be above 0.")
        before = self._start()
        self._select_sketch(sketch1, False, 1)
        self._select_sketch(sketch2, True, 1)
        self._fm().InsertSheetMetalLoftedBend2(int(bool(inside)), mm_to_m(thickness_mm), False, mm_to_m(bend_radius_mm), True, 0,
                                               mm_to_m(chord_tolerance_mm), 2, 0.01, math.radians(10))
        new = [f for f in self._new_features_since(before) if "oft" in f.GetTypeName2()]
        if not new:
            raise SolidWorksError("SolidWorks could not make the lofted bend: both sketches must be open (leave the gap for "
                                  "the seam), one curve each, with the same number of corners, and on parallel planes.")
        self._model.ClearSelection2(True)
        return {**self._finish_any(new[-1], name), "sheet_metal": self._sm_summary()}

    # --- the flat pattern, by calculation -------------------------------------------

    def _edge_points(self, edge) -> list:
        """An edge as points (mm): its ends for a line, more for a curve."""
        curve = binding.wrap(edge.GetCurve(), self._mod.ICurve)
        if curve.IsLine():
            return [[m_to_mm(c) for c in binding.wrap(v, self._mod.IVertex).GetPoint()] for v in (edge.GetStartVertex(), edge.GetEndVertex())]
        if curve.IsCircle():
            return self._arc_points(edge, curve)
        data = binding.wrap(edge.GetCurveParams3(), self._mod.ICurveParamData)
        ends = [list(data.StartPoint)[:3], list(data.EndPoint)[:3]]
        tess = list(curve.GetTessPts(1e-5, 0.0, _doubles(ends[0]), _doubles(ends[1])) or ())
        pts = [tess[k:k + 3] for k in range(0, len(tess), 3)]
        middle = pts[len(pts) // 2] if len(pts) > 2 else None
        near = edge.GetClosestPointOn(*middle) if middle else None
        if near is None or math.dist(middle, near[:3]) > 1e-5:  # the other way round, or too short to tell
            tess = list(curve.GetTessPts(1e-5, 0.0, _doubles(ends[1]), _doubles(ends[0])) or ())
            pts = [tess[k:k + 3] for k in range(0, len(tess), 3)] or ends
        return [[m_to_mm(c) for c in p] for p in pts]

    @staticmethod
    def _arc_points(edge, curve, n: int = 48) -> list:
        """A circle or arc as points (mm). Its parameters cannot be trusted (they may be turned against the curve),
        so the arc is drawn from its ends, on the side where the edge is."""
        p = curve.CircleParams
        centre, axis, radius = list(p[:3]), flat.unit(p[3:6]), p[6]
        if edge.GetStartVertex() is None:
            side = [1.0, 0.0, 0.0] if abs(axis[0]) < 0.9 else [0.0, 1.0, 0.0]
            out, sweep = flat.mul(flat.unit(flat.cross(axis, side)), radius), 2 * math.pi
        else:
            data = edge.GetCurveParams3()
            start, end = (list(data.StartPoint)[:3], list(data.EndPoint)[:3])
            out, last = flat.sub(start, centre), flat.sub(end, centre)
            sweep = math.atan2(flat.dot(flat.cross(out, last), axis), flat.dot(out, last)) % (2 * math.pi)
            middle = flat.add(centre, flat.turned(out, axis, sweep / 2))
            near = edge.GetClosestPointOn(*middle)
            if near is None or math.dist(middle, near[:3]) > 1e-6:
                sweep -= 2 * math.pi
        return [[m_to_mm(c) for c in flat.add(centre, flat.turned(out, axis, sweep * k / n))] for k in range(n + 1)]

    def _sheet_faces(self, body) -> tuple:
        """The faces of a sheet body for unfold.unfold, and the thickness its faces lie apart."""
        faces, planes = [], []
        for raw in body.GetFaces() or ():
            f = binding.wrap(raw, self._mod.IFace2)
            surface = binding.wrap(f.GetSurface(), self._mod.ISurface)
            entry = {"kind": "other", "area": f.GetArea() * 1e6, "edges": []}
            for e in f.GetEdges() or ():
                e = binding.wrap(e, self._mod.IEdge)
                curve = binding.wrap(e.GetCurve(), self._mod.ICurve)
                circle = None
                if curve.IsCircle():
                    p = curve.CircleParams
                    circle = [[m_to_mm(c) for c in p[:3]], m_to_mm(p[6])]
                entry["edges"].append({"points": self._edge_points(e), "line": bool(curve.IsLine()), "circle": circle})
            if surface.IsPlane():
                entry.update(kind="plane", normal=[float(c) for c in f.Normal])
                planes.append(len(faces))
            elif surface.IsCylinder():
                p = surface.CylinderParams
                u0, u1, v0, v1 = f.GetUVBounds()[:4]
                middle = surface.Evaluate((u0 + u1) / 2, (v0 + v1) / 2, 0, 0)
                if abs(u1 - u0) < 2 * math.pi - 1e-6:
                    entry.update(kind="bend", centre=[m_to_mm(c) for c in p[:3]], axis=list(p[3:6]), radius=m_to_mm(p[6]),
                                 angle=abs(u1 - u0), middle=[m_to_mm(c) for c in middle[:3]])
            faces.append(entry)
        return faces, planes

    def _sheet_thickness(self, faces: list, planes: list, start: int) -> float:
        """The distance to the nearest plane that faces the other way."""
        n, p = faces[start]["normal"], faces[start]["edges"][0]["points"][0]
        gaps = [flat.dot(flat.sub(p, faces[i]["edges"][0]["points"][0]), n) for i in planes
                if flat.dot(faces[i]["normal"], n) < -0.999999]
        gaps = [g for g in gaps if g > 1e-6]
        if not gaps:
            raise SolidWorksError("The body has no second side: is it a sheet of even thickness?")
        return min(gaps)

    def flat_pattern(self, path: str | None = None, body: str | None = None, side_mm: list | None = None,
                     k_factor: float | None = None) -> dict:
        self._require_part()
        bodies = self._part_bodies()
        if body is None and len(bodies) > 1:
            raise SolidWorksError(f"Which body? body is one of {', '.join(b.Name for b in bodies)}.")
        if not bodies:
            raise SolidWorksError("The part has no solid body.")
        solid = self._body_by_name(body, "solid") if body else bodies[0]
        if path is not None:
            path = self._new_file(path, (".dxf",))
        faces, planes = self._sheet_faces(solid)
        if not planes:
            raise SolidWorksError("The body has no flat face to start from.")
        if side_mm is not None:
            at = _point(side_mm, "side_mm")
            picked = self._near("face", at, "solid")
            n = [float(c) for c in picked.Normal]
            area = picked.GetArea() * 1e6
            match = [i for i in planes if abs(faces[i]["area"] - area) < 1e-6 and flat.dot(faces[i]["normal"], n) > 0.999999]
            if not match:
                raise SolidWorksError("side_mm must be a point on a flat face of the body.")
            start = match[0]
        else:
            start = max(planes, key=lambda i: (round(faces[i]["area"], 3), faces[i]["normal"][2], faces[i]["normal"][1]))
        t = self._sheet_thickness(faces, planes, start)
        facts = self._sm_summary()
        k = k_factor if k_factor is not None else facts.get("k_factor", 0.44)
        if not 0 <= k <= 1:
            raise SolidWorksError("k_factor must lie between 0 and 1.")
        try:
            r = flat.unfold(faces, t, k, start)
        except flat.Unfolding as exc:
            raise SolidWorksError(str(exc)) from exc
        sheet_volume, volume = r["area_mm2"] * t, solid.GetMassProperties(1.0)[3] * 1e9
        outlines, loose = flat.loops(r["lines"])
        bends = [{"number": n + 1, "angle_deg": round(b["angle_deg"], 3), "inside_radius_mm": round(b["inside_radius_mm"], 4),
                  "way": "up" if b["up"] else "down", "length_mm": round(b["length_mm"], 3),
                  "allowance_mm": round(b["allowance_mm"], 4),
                  "from_mm": [round(c, 3) for c in b["line"][0]], "to_mm": [round(c, 3) for c in b["line"][1]]}
                 for n, b in enumerate(r["bends"])]
        out = {"ok": True, "body": solid.Name, "thickness_mm": round(t, 4), "k_factor": k,
               "blank_mm": [round(c, 3) for c in r["size_mm"]], "area_mm2": round(r["area_mm2"], 3),
               "cut_length_mm": round(flat.cut_length(r["lines"]), 3), "outlines": outlines, "bends": bends}
        notes = []
        if loose:
            notes.append(f"{loose} loose ends: some faces are neither flat nor simple bends (a formed or lofted shape) and are "
                         "left out")
        if abs(sheet_volume - volume) > 0.05 * volume:
            notes.append(f"the laid-out sheet weighs {sheet_volume / volume - 1:+.1%} against the body: part of it could not be "
                         "unfolded, or this is not a sheet of even thickness")
        if notes:
            out["warning"] = "; ".join(notes) + "."
        if path is not None:
            layers = {"CUT": r["lines"]}
            for way, name in ((True, "BEND_UP"), (False, "BEND_DOWN")):
                lines = [{"points": b["line"], "circle": None} for b in r["bends"] if b["up"] is way]
                if lines:
                    layers[name] = lines
            with open(path, "w", encoding="ascii", newline="\r\n") as f:
                f.write(flat.dxf(layers))
            out["path"] = path
        return out

    # --- weldments ------------------------------------------------------------------

    def trim_members(self, bodies: list, to_bodies: list | None = None, to_faces_mm: list | None = None, corner: str = "trim",
                     coped: bool = True, gap_mm: float = 0.0, name: str = "TrimMembers") -> dict:
        if corner not in TRIM:
            raise SolidWorksError(f"corner is one of {', '.join(TRIM)}.")
        volume = self._need_solid()
        cut = [self._body_by_name(b, "solid") for b in bodies]
        tools = [self._body_by_name(b, "solid") for b in to_bodies or []]
        if to_faces_mm:
            tools += [self._near("face", p, "solid") for p in _points(to_faces_mm, "to_faces_mm")]
        if not cut or not tools:
            raise SolidWorksError("Give the bodies to trim, and to_bodies or to_faces_mm to trim them against.")
        before = self._start()
        options = 1 | (COPED if coped else 0) | (8 if gap_mm else 0)
        self._fm().InsertWeldmentTrimFeature2(TRIM[corner], options, mm_to_m(gap_mm), _dispatches(cut), _dispatches(tools))
        out = self._shaped(before, volume, "trimmed members", name, "Do the bodies touch or cross? Coped cuts need two bodies.")
        return {**out, "bodies": [b.Name for b in self._part_bodies()]}

    def add_weld_bead(self, face1_mm: list, face2_mm: list, size_mm: float, name: str = "WeldBead") -> dict:
        self._need_solid()
        if size_mm <= 0:
            raise SolidWorksError("size_mm must be above 0.")
        a, b = self._near("face", face1_mm, "solid"), self._near("face", face2_mm, "solid")
        before = self._start()
        self._select(a, False, 0)
        self._select(b, True, 0)
        made = self._fm().InsertCosmeticWeldBead(mm_to_m(size_mm))
        feats = [binding.wrap(f, self._mod.IFeature) for f in (made if isinstance(made, (list, tuple)) else [made]) if f is not None]
        self._model.ClearSelection2(True)
        if not feats:
            raise SolidWorksError("SolidWorks could not put a weld there: do the two faces meet in an edge?")
        out, total = [], 0.0
        for k, f in enumerate(feats):
            try:
                f.Name = name if k == 0 else f"{name}{k + 1}"
            except pythoncom.com_error:
                pass
            data = binding.wrap(f.GetDefinition(), self._mod.ICosmeticWeldBeadFeatureData)
            length = sum(m_to_mm(self._edge_length(e)) for e in data.GetReferenceEdges() or ())
            total += length
            out.append({"name": f.Name, "length_mm": round(length, 3)})
        area = size_mm ** 2 / 2
        return {"ok": True, "welds": out, "size_mm": size_mm, "length_mm": round(total, 3), "throat_mm": round(size_mm / 2 ** .5, 4),
                "metal_volume_mm3": round(total * area, 3), "new_features": len(self._new_features_since(before))}

    def _edge_length(self, raw) -> float:
        e = binding.wrap(raw, self._mod.IEdge)
        data = binding.wrap(e.GetCurveParams3(), self._mod.ICurveParamData)
        return binding.wrap(e.GetCurve(), self._mod.ICurve).GetLength3(data.UMinValue, data.UMaxValue)

    def tube_notch(self, tube_mm: float, wall_mm: float, onto_mm: float, angle_deg: float = 90.0, offset_mm: float = 0.0,
                   path: str | None = None) -> dict:
        try:
            pts = flat.notch(tube_mm, wall_mm, onto_mm, angle_deg, offset_mm)
        except ValueError as exc:
            raise SolidWorksError(str(exc)) from exc
        depth = max(y for _, y in pts)
        round_ = pts[-1][0]
        out = {"ok": True, "wrap_width_mm": round(round_, 3), "notch_depth_mm": round(depth, 3), "points": pts[::3]}
        if path:
            path = self._new_file(path, (".dxf",))
            above = 40.0  # paper left above the cut line
            lines = [{"points": pts, "circle": None},
                     {"points": [[0, 0], [0, depth + above], [round_, depth + above], [round_, 0]], "circle": None}]
            marks = [{"points": [[round_ * k / 4, depth + above - 10], [round_ * k / 4, depth + above]], "circle": None} for k in (1, 2, 3)]
            with open(path, "w", encoding="ascii", newline="\r\n") as f:
                f.write(flat.dxf({"CUT": lines, "MARK": marks}))
            out["path"] = path
        return out

    def tube_bend_table(self, tube_mm: float, bend_radius_mm: float, sketch: str | None = None,
                        points_mm: list | None = None, path: str | None = None) -> dict:
        if (sketch is None) == (points_mm is None):
            raise SolidWorksError("Give a sketch of straight lines joined end to end, or points_mm.")
        if points_mm is None:
            feat = next((f for f in self._history() if f.Name == sketch), None)
            if feat is None or feat.GetTypeName2() not in ("ProfileFeature", "3DProfileFeature"):
                raise SolidWorksError(f"No sketch '{sketch}'.")
            sk = binding.wrap(feat.GetSpecificFeature2(), self._mod.ISketch)
            points_mm = self._chain(sk)
        pts = [_point(p, "A tube point") for p in points_mm]
        try:
            rows = flat.tube_bends(pts, bend_radius_mm)
        except ValueError as exc:
            raise SolidWorksError(str(exc)) from exc
        length = sum(r["feed_mm"] + math.radians(r.get("bend_deg", 0.0)) * bend_radius_mm for r in rows)
        out = {"ok": True, "tube_mm": tube_mm, "bend_radius_mm": bend_radius_mm, "cut_length_mm": round(length, 3), "rows": rows,
               "points_mm": [[round(c, 3) for c in p] for p in pts]}
        if bend_radius_mm < 1.5 * tube_mm:
            out["warning"] = "A bend tighter than 1.5 times the tube's diameter needs a mandrel or will kink."
        if path:
            path = self._new_file(path, (".csv",))
            with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
                f.write("leg,feed_mm,rotate_deg,bend_deg\n")
                f.writelines(f"{r['leg']},{r['feed_mm']},{r.get('rotate_deg', '')},{r.get('bend_deg', '')}\n" for r in rows)
            out["path"] = path
        return out

    def _chain(self, sketch) -> list:
        """The points of straight sketch lines joined end to end, in the model (mm)."""
        back = None
        if not sketch.Is3D():
            back = binding.wrap(binding.wrap(sketch.ModelToSketchTransform, self._mod.IMathTransform).Inverse(), self._mod.IMathTransform)

        def place(p):
            return self._to_model_mm(back, p.X, p.Y, p.Z) if back is not None else [round(m_to_mm(c), 6) for c in (p.X, p.Y, p.Z)]
        legs = []
        for s in self._segments(sketch):
            if s.ConstructionGeometry:
                continue
            if int(s.GetType()) != 0:
                raise SolidWorksError("The tube's sketch must hold straight lines only: their corners become the bends.")
            e = self._ends(s)
            legs.append([place(e["start"]), place(e["end"])])
        if not legs:
            raise SolidWorksError("The sketch is empty.")
        chain = legs.pop(0)
        while legs:
            for leg in legs:
                for a, b in (leg, leg[::-1]):
                    if math.dist(a, chain[-1]) < 1e-3:
                        chain.append(b)
                    elif math.dist(a, chain[0]) < 1e-3:
                        chain.insert(0, b)
                    else:
                        continue
                    break
                else:
                    continue
                legs.remove(leg)
                break
            else:
                raise SolidWorksError("The lines do not form one chain.")
        return chain

    # --- moulds ---------------------------------------------------------------------

    def _pull(self, pull: str) -> list:
        return [float(c) for c in self._parse_direction(pull)]

    def _parting_edges(self, pull: list, height_mm: float) -> list:
        """The outermost loop of edges lying in a plane square to the pull."""
        body = self._one_solid()
        flat_edges = []
        for raw in body.GetEdges() or ():
            e = binding.wrap(raw, self._mod.IEdge)
            pts = self._edge_points(e)
            if all(abs(flat.dot(p, pull) - height_mm) < 1e-3 for p in pts):
                flat_edges.append((e, pts))
        if not flat_edges:
            raise SolidWorksError(f"No edges lie at {height_mm:g} mm along the pull direction.")
        groups = []
        for e, pts in flat_edges:
            ends = [pts[0], pts[-1]]
            touching = [g for g in groups if any(math.dist(a, b) < 1e-3 for a in ends for b in g["ends"])]
            merged = {"edges": [(e, pts)], "ends": ends}
            for g in touching:
                merged["edges"] += g["edges"]
                merged["ends"] += g["ends"]
                groups.remove(g)
            groups.append(merged)

        def spread(g):
            pts = [p for _, q in g["edges"] for p in q]
            return math.dist([min(c) for c in zip(*pts)], [max(c) for c in zip(*pts)])
        best = max(groups, key=spread)
        return best["edges"]

    def _inner_loops(self, body) -> list:
        """The holes in the flat faces of a body: their edges and the way the face looks."""
        out = []
        for raw in body.GetFaces() or ():
            f = binding.wrap(raw, self._mod.IFace2)
            if not binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane():
                continue
            for lp in f.GetLoops() or ():
                lp = binding.wrap(lp, self._mod.ILoop2)
                if not lp.IsOuter():
                    out.append({"normal": [float(c) for c in f.Normal], "edges": [binding.wrap(e, self._mod.IEdge) for e in lp.GetEdges() or ()]})
        return out

    def _one_solid(self):
        bodies = self._part_bodies()
        if len(bodies) != 1:
            raise SolidWorksError(f"The part must have one solid body (it has {len(bodies)}).")
        return bodies[0]

    def split_mould(self, height_mm: float, pull: str = "+z", margin_mm: float = 20.0, cavity_depth_mm: float | None = None,
                    core_depth_mm: float | None = None, name: str = "Mould") -> dict:
        self._require_part()
        way = self._pull(pull)
        axis = max(range(3), key=lambda i: abs(way[i]))
        part = self._one_solid()
        volume = self._volume()
        if margin_mm <= 0:
            raise SolidWorksError("margin_mm must be above 0.")
        rim = self._parting_edges(way, height_mm)
        box = self._body_box(part)
        sign = 1 if way[axis] > 0 else -1
        low, high = box["min_mm"], box["max_mm"]
        top = max(low[axis] * sign, high[axis] * sign)
        bottom = min(low[axis] * sign, high[axis] * sign)
        up = cavity_depth_mm if cavity_depth_mm is not None else top - height_mm + margin_mm
        down = core_depth_mm if core_depth_mm is not None else height_mm - bottom + margin_mm
        if up <= top - height_mm or down <= height_mm - bottom - 1e-9 or down <= 0:
            raise SolidWorksError("The halves must be deeper than the part on their side of the parting line.")
        # 1. SolidWorks finds which faces belong to which half
        edges = [e for e, _ in rim]
        far = max((f for f in (binding.wrap(r, self._mod.IFace2) for r in part.GetFaces() or ())
                   if binding.wrap(f.GetSurface(), self._mod.ISurface).IsPlane()
                   and flat.dot([float(c) for c in f.Normal], way) > 0.999999), key=lambda f: f.GetArea(), default=None)
        before = self._start()
        if far is not None:
            self._select(far, False, PULL_MARK)
        else:
            plane = {0: "right", 1: "top", 2: "front"}[axis]
            self._named_plane(plane)[0].Select2(False, PULL_MARK)
        for e in edges:
            self._select(e, True, PARTING_MARK)
        if self._fm().InsertMoldPartingLine(False) is None:
            raise SolidWorksError("SolidWorks could not put a parting line there: edges must run all the way round the part.")
        self._made(before, "parting line", f"{name}_PartingLine")
        halves = self._all_bodies("surface")
        if len(halves) != 2:  # openings from one half to the other: close them
            loops = [lp for lp in self._inner_loops(self._one_solid()) if flat.dot(lp["normal"], way) > 0.5]
            before = self._start()
            for k, lp in enumerate(loops):
                for e in lp["edges"]:
                    self._select(e, True, 0)
            self._fm().InsertMoldShutOffSurface()
            new = self._new_features_since(before)
            halves = self._all_bodies("surface")
            if new:
                new[-1].Name = f"{name}_ShutOff"
        self._model.ClearSelection2(True)
        if len(halves) != 2:
            raise SolidWorksError(f"SolidWorks found {len(halves)} half shells instead of 2: the openings between the two halves of the "
                                  "mould must be holes in flat faces that look along the pull, all closed by shut-off surfaces.")
        if len(self._part_bodies()) != 1:
            raise SolidWorksError("The part fell into several bodies.")
        cavity = max(halves, key=lambda b: sum(binding.wrap(r, self._mod.IFace2).GetArea() for r in b.GetFaces() or ())).Name
        # 2. a flat parting surface round the part, wider than the block
        label = {0: "right", 1: "top", 2: "front"}[axis]
        plane = self._plane_at(label, height_mm * sign)[0]
        plane.Name = f"{name}_PartingPlane"
        others = [i for i in range(3) if i != axis]

        def corner(a, b):
            p = [0.0, 0.0, 0.0]
            p[axis], p[others[0]], p[others[1]] = height_mm * sign, a, b
            return p
        def ring(m):  # noqa: E306
            a0, a1, b0, b1 = low[others[0]] - m, high[others[0]] + m, low[others[1]] - m, high[others[1]] + m
            return [corner(a0, b0), corner(a1, b0), corner(a1, b1), corner(a0, b1), corner(a0, b0)]
        around = self._line_sketch(plane, ring(margin_mm + 5.0), f"{name}_PartingSketch")
        with self._edited(around) as (_, sm):
            for _, pts in rim:
                middle = pts[len(pts) // 2] if len(pts) > 2 else flat.mul(flat.add(pts[0], pts[-1]), 0.5)
                self._select(self._near("edge", middle, "solid"), True, 0)
            if not sm.SketchUseEdge3(False, False):
                raise SolidWorksError("Could not take the parting line into the sketch.")
        self.add_planar_surface(around, f"{name}_PartingSurface")
        sheet = next(b for b in self._all_bodies("surface") if b.Name.startswith(f"{name}_PartingSurface"))
        self.knit_surfaces([cavity, sheet.Name], False, name=f"{name}_Knit")
        # 3. the block, cut in two along it, and the part taken out of the lower half
        known = {b.Name for b in self._part_bodies()}
        base = self._line_sketch(plane, ring(margin_mm), f"{name}_BlockSketch")
        self._model.ClearSelection2(True)
        self._select_sketch(base)
        flip = self._PLANE_NORMALS[label][axis] * sign < 0
        first, second = (down, up) if flip else (up, down)
        if self._fm().FeatureExtrusion3(False, False, False, 0, 0, mm_to_m(first), mm_to_m(second), False, False, False, False,
                                        0, 0, False, False, False, False, False, True, True, 0, 0, False) is None:
            raise SolidWorksError("SolidWorks could not make the block.")
        block = next(b for b in self._part_bodies() if b.Name not in known)
        block_volume = block.GetMassProperties(1.0)[3] * 1e9
        self._model.ClearSelection2(True)
        self._body_by_name(f"{name}_Knit", "surface").Select2(False, self._mark(1))
        pieces = self._fm().PreSplitBody2() or ()
        array = win32com.client.VARIANT
        split = self._fm().PostSplitBody(
            _dispatches(pieces), False, array(pythoncom.VT_ARRAY | pythoncom.VT_DISPATCH, [None] * len(pieces)),
            array(pythoncom.VT_ARRAY | pythoncom.VT_BSTR, [""] * len(pieces))) if len(pieces) >= 3 else None
        if split is None:
            raise SolidWorksError("The parting surface did not cut the block in two.")
        binding.wrap(split, self._mod.IFeature).Name = f"{name}_Split"
        bodies = {b.Name: (b.GetMassProperties(1.0), b) for b in self._part_bodies()}
        its = min(bodies, key=lambda n: abs(bodies[n][0][3] * 1e9 - volume))
        halves = sorted((n for n in bodies if n != its), key=lambda n: flat.dot(bodies[n][0][:3], way))
        if len(halves) != 2:
            raise SolidWorksError(f"The block fell into {len(halves)} pieces instead of 2.")
        # keep a copy of the part: subtracting uses it up
        self._start()
        bodies[its][1].Select2(False, self._mark(1))
        if self._fm().InsertMoveCopyBody2(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, True, 1) is None:
            raise SolidWorksError("SolidWorks could not copy the part.")
        after = [b.Name for b in self._part_bodies()]
        copy = next(n for n in after if n not in bodies)
        self.combine_bodies("subtract", halves[0], [copy], f"{name}_CoreCut")
        out = {}
        left = {b.Name: b for b in self._part_bodies()}
        part_name = min(left, key=lambda n: abs(left[n].GetMassProperties(1.0)[3] * 1e9 - volume))
        rest = sorted((n for n in left if n != part_name), key=lambda n: flat.dot(left[n].GetMassProperties(1.0)[:3], way))
        for n, label2 in ((rest[0], f"{name}_Core"), (rest[-1], f"{name}_Cavity"), (part_name, f"{name}_Part")):
            left[n].Name = label2
            out[label2] = round(left[n].GetMassProperties(1.0)[3] * 1e9, 3)
        total = sum(out.values())
        result = {"ok": True, "bodies": out, "block_mm3": round(block_volume, 3), "parting_edges": len(edges),
                  "adds_up": abs(total - block_volume) < 1e-4 * block_volume and len(left) == 3}
        if not result["adds_up"]:
            raise SolidWorksError(f"The halves and the part ({total:.1f} mm3) do not fill the block ({block_volume:.1f} mm3): the part "
                                  "has undercuts or the parting line does not go all the way round (check_undercuts).")
        return {**result, "next": "check_undercuts tells whether it opens; scale_body the part first for shrinkage"}

    def check_undercuts(self, pull: str = "+z", samples: int = 4) -> dict:
        self._require_part()
        way = self._pull(pull)
        kinds = {"cavity": 0, "core": 0, "vertical": 0, "undercut": 0}
        areas = dict.fromkeys(kinds, 0.0)
        trapped = []
        body = self._one_solid()
        for index, raw in enumerate(body.GetFaces() or ()):
            f = binding.wrap(raw, self._mod.IFace2)
            starts, rays, points, sides = [], [], [], set()
            for p, n in self._face_samples(f, max(2, min(samples, 10))):
                lean = flat.dot(n, way)
                if abs(lean) < 1e-4:
                    sides.add(0)
                    d = way
                else:
                    sides.add(1 if lean > 0 else -1)
                    d = way if lean > 0 else flat.mul(way, -1)
                starts += [c + 1e-6 * e + 1e-6 * g for c, e, g in zip(p, n, d)]
                rays += d
                points.append([round(m_to_mm(c), 3) for c in p])
            if not points:
                continue
            hits = {r for r, away, _ in self._ray_hits(body, starts, rays) if away > 0.01}
            if sides == {0}:  # a wall along the pull: free one way is enough
                back = {r for r, away, _ in self._ray_hits(body, starts, [-c for c in rays]) if away > 0.01}
                hits &= back
                kind = "vertical"
            elif sides >= {1, -1}:
                kind = "undercut"
                hits = hits or {0}
            else:
                kind = "cavity" if 1 in sides else "core"
            if hits and (kind == "undercut" or len(hits) > 0):
                kind = "undercut"
                k = sorted(hits)[0]
                trapped.append({"face": f"#{index}", "point_mm": points[k], "area_mm2": round(f.GetArea() * 1e6, 3),
                                **({"why": "it faces both ways: a parting line must split it"} if sides >= {1, -1} else {})})
            kinds[kind] += 1
            areas[kind] += f.GetArea() * 1e6
        return {"ok": True, "pull": pull, "opens": not trapped, "faces": kinds,
                "area_mm2": {k: round(v, 2) for k, v in areas.items()}, "undercuts": trapped,
                **({"note": "Vertical faces rub when the mould opens: give them draft (add_draft)."} if kinds["vertical"] else {})}

    def _face_samples(self, face, n: int):
        """Points inside a face with the outward normal there (m)."""
        surface = binding.wrap(face.GetSurface(), self._mod.ISurface)
        flip = -1.0 if face.FaceInSurfaceSense() else 1.0
        u0, u1, v0, v1 = face.GetUVBounds()[:4]
        for i in range(n):
            for j in range(n):
                ev = surface.Evaluate(u0 + (u1 - u0) * (i + 0.5) / n, v0 + (v1 - v0) * (j + 0.5) / n, 0, 0)
                if not ev:
                    continue
                p = list(ev[:3])
                near = face.GetClosestPointOn(*p)
                if near and math.dist(p, near[:3]) < 1e-7:
                    yield p, flat.unit([flip * c for c in ev[3:6]])
