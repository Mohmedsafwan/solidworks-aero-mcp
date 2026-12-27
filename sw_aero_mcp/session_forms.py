"""Batch 7a: moving faces, more fillets, chamfers and patterns, bodies, threads, planes, and sketches made
from edges, sections, formulas, pictures and DXF files.

Mixin for AeroSession. Faces and edges are picked by a point on them. Every tool measures its result and
refuses one that changed nothing.
"""

import ast
import math
import os
import re
import tempfile

import pythoncom
import win32com.client
from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from .session_surfaces import _point, _points

MOVE_OFFSET, MOVE_TRANSLATE, MOVE_ROTATE = 0, 1, 2  # swMoveFaceType_e
FACE_FILLET, FILLET_OPTIONS = 2, 195
CHAMFER_VERTEX, CHAMFER_PROPAGATE = 3, 4
PLANE_PARALLEL, PLANE_COINCIDENT, PLANE_ANGLE, PLANE_MID, PLANE_FLIP = 1, 4, 16, 128, 256
AXIS_PLANES = {"x": "right", "y": "top", "z": "front"}  # the default plane across each axis
UNIT_VECTORS = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
SEGMENTS = {0: "line", 1: "arc", 2: "ellipse", 3: "spline", 4: "text", 5: "parabola"}  # swSketchSegments_e
SLOT_LINE, SLOT_ARC = 0, 2
THIN_SIDES = {"one": 0, "other": 1, "both": 2}  # swThinWallType_e
FLEX_BEND = 0
LINEAR_UNIT, LINEAR_DECIMALS = 47, 49  # swUnitsLinear, swUnitsLinearDecimalPlaces
UNIT_MM = {0: 1.0, 1: 10.0, 2: 1000.0, 3: 25.4, 4: 304.8}  # swLengthUnit_e: mm, cm, m, inch, foot
DXF_UNITS = {"mm": 4, "cm": 5, "m": 6, "inch": 1, "foot": 2}  # $INSUNITS
COARSE_PITCH = {1.6: 0.35, 2: 0.4, 2.5: 0.45, 3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0,
                16: 2.0, 18: 2.5, 20: 2.5, 22: 2.5, 24: 3.0, 27: 3.0, 30: 3.5, 33: 3.5, 36: 4.0, 42: 4.5, 48: 5.0,
                56: 5.5, 64: 6.0}
FUNCTIONS = {"sin": math.sin, "cos": math.cos, "tan": math.tan, "exp": math.exp, "ln": math.log, "sqr": math.sqrt,
             "abs": abs, "arcsin": math.asin, "arccos": math.acos, "atn": math.atan}


def _doubles(values):
    return win32com.client.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, [float(v) for v in values])


def _polygon(sides: int, size_mm: float, across: str = "corners", center_mm=(0.0, 0.0), angle_deg: float = 0.0) -> list:
    """Corners of a regular polygon, the first one angle_deg from the horizontal; size over its corners or
    its flats. Pure, unit-tested."""
    if not 3 <= int(sides) <= 100:
        raise SolidWorksError("sides must lie between 3 and 100.")
    if across not in ("corners", "flats"):
        raise SolidWorksError("across must be corners or flats.")
    if size_mm <= 0:
        raise SolidWorksError("size_mm must be above 0.")
    radius = size_mm / 2 / (math.cos(math.pi / sides) if across == "flats" else 1.0)
    turn = [math.radians(angle_deg) + 2 * math.pi * i / sides for i in range(int(sides))]
    return [[center_mm[0] + radius * math.cos(a), center_mm[1] + radius * math.sin(a)] for a in turn]


def _thread(size: str) -> tuple:
    """(nominal diameter, pitch) in mm of a metric thread, 'M8' or 'M8x1'. Pure, unit-tested."""
    match = re.fullmatch(r"\s*[Mm]\s*(\d+(?:\.\d+)?)\s*(?:[xX×]\s*(\d+(?:\.\d+)?))?\s*", str(size))
    if not match:
        raise SolidWorksError(f"size is a metric thread such as 'M8' or 'M8x1' (got {size!r}).")
    nominal = float(match[1])
    pitch = float(match[2]) if match[2] else COARSE_PITCH.get(nominal)
    if pitch is None:
        raise SolidWorksError(f"No coarse pitch known for M{nominal:g}: give it, as in 'M{nominal:g}x1'.")
    if not 0 < pitch < nominal / 2:
        raise SolidWorksError(f"A pitch of {pitch:g} mm does not fit M{nominal:g}.")
    return nominal, pitch


def _formula(text: str, variable: str) -> str:
    """The formula with its variable called t, checked for what SolidWorks knows: numbers, + - * / ^, pi and
    its functions. Pure, unit-tested."""
    source = str(text).strip().replace("**", "^")
    if not source:
        raise SolidWorksError("A formula is empty.")
    unknown = {w for w in re.findall(r"[A-Za-z_]\w*", re.sub(r"\d+(?:\.\d+)?[eE][+-]?\d+", "", source))} - set(FUNCTIONS) - {"pi", variable}
    if unknown:
        raise SolidWorksError(f"'{text}' uses {', '.join(sorted(unknown))}; a formula knows {variable}, pi and "
                              f"{', '.join(FUNCTIONS)} (angles in radians).")
    return re.sub(rf"(?<![\w.]){variable}(?!\w)", "t", source)


def _value(formula: str, t: float) -> float:
    """What a formula from _formula gives at t. Pure, unit-tested."""
    def at(node):
        if isinstance(node, ast.Expression):
            return at(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in ("t", "pi"):
            return t if node.id == "t" else math.pi
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -at(node.operand) if isinstance(node.op, ast.USub) else at(node.operand)
        if isinstance(node, ast.BinOp):
            a, b = at(node.left), at(node.right)
            for kind, result in ((ast.Add, lambda: a + b), (ast.Sub, lambda: a - b), (ast.Mult, lambda: a * b),
                                 (ast.Div, lambda: a / b), (ast.Pow, lambda: a ** b)):
                if isinstance(node.op, kind):
                    return result()
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and len(node.args) == 1:
            return FUNCTIONS[node.func.id](at(node.args[0]))
        raise SolidWorksError(f"'{formula}' is not a formula SolidWorks can draw.")
    try:
        result = at(ast.parse(formula.replace("^", "**"), mode="eval"))
    except (SyntaxError, ZeroDivisionError, OverflowError, ValueError) as error:
        raise SolidWorksError(f"'{formula}' cannot be worked out at {t:g}: {error}.") from None
    if isinstance(result, complex):
        raise SolidWorksError(f"'{formula}' has no real value at {t:g}.")
    return result


def _curve_points(text: str) -> list:
    """Points from the lines of a text file: x, y, z in mm, parted by commas, semicolons or blanks; lines
    without numbers are skipped. Pure, unit-tested."""
    points = []
    for number, line in enumerate(text.splitlines(), 1):
        parts = [p for p in re.split(r"[\s,;]+", line.strip()) if p]
        try:
            values = [float(re.sub(r"(?i)mm$", "", p)) for p in parts]
        except ValueError:
            if points:
                raise SolidWorksError(f"Line {number} of the file is not a point: {line.strip()[:60]!r}.") from None
            continue  # a heading
        if not values:
            continue
        if len(values) not in (2, 3):
            raise SolidWorksError(f"Line {number} of the file holds {len(values)} numbers, not x, y, z.")
        points.append(values + [0.0] * (3 - len(values)))
    return points


def _dxf_unit(text: str, unit: str) -> tuple:
    """(unit the DXF text names, None) or (None, the text with `unit` written into its header) when it names
    none, which SolidWorks would read as inches. Pure, unit-tested."""
    lines = text.splitlines()
    code = str(DXF_UNITS[unit])
    for i, line in enumerate(lines[:-2]):
        if line.strip() == "$INSUNITS" and lines[i + 1].strip() == "70":
            named = lines[i + 2].strip()
            if named != "0":
                return next((k for k, v in DXF_UNITS.items() if str(v) == named), f"code {named}"), None
            lines[i + 2] = code
            return None, "\n".join(lines) + "\n"
    entry = ["9", "$INSUNITS", "70", code]
    for i, line in enumerate(lines[:-1]):
        if line.strip() == "2" and lines[i + 1].strip() == "HEADER":
            return None, "\n".join(lines[:i + 2] + entry + lines[i + 2:]) + "\n"
    return None, "\n".join(["0", "SECTION", "2", "HEADER", *entry, "0", "ENDSEC", *lines]) + "\n"


class FormTools:
    # --- shapes ------------------------------------------------------------------

    def move_face(self, faces_mm: list, offset_mm: float | None = None, move_mm: list | None = None,
                  rotate_deg: float | None = None, axis_edge_mm: list | None = None, name: str = "MoveFace") -> dict:
        """Move faces of the solid: along their normals, by a vector, or turned about an edge."""
        if sum(v is not None for v in (offset_mm, move_mm, rotate_deg)) != 1:
            raise SolidWorksError("Give one of offset_mm, move_mm and rotate_deg.")
        if (rotate_deg is None) != (axis_edge_mm is None):
            raise SolidWorksError("rotate_deg and axis_edge_mm (a point on the edge to turn about) go together.")
        volume = self._need_solid()
        faces = [self._near("face", p, "solid") for p in _points(faces_mm, "faces_mm")]
        edge = self._near("edge", axis_edge_mm, "solid") if axis_edge_mm is not None else None
        before = self._start()
        for f in faces:
            self._select(f, True, 1)
        if offset_mm is not None:
            args = (MOVE_OFFSET, offset_mm < 0, 0.0, mm_to_m(abs(offset_mm)), None)
        elif move_mm is not None:
            args = (MOVE_TRANSLATE, False, 0.0, 0.0, _doubles(mm_to_m(c) for c in _point(move_mm, "move_mm")))
        else:
            self._select(edge, True, 4)
            args = (MOVE_ROTATE, rotate_deg < 0, math.radians(abs(rotate_deg)), 0.0, None)
        self._fm().InsertMoveFace3(*args, None, 0, 0.0)
        return self._shaped(before, volume, "face move", name, "The faces next to it must be able to follow; a move along "
                            "the face itself changes nothing.")

    def add_face_fillet(self, face_a_mm: list, face_b_mm: list, radius_mm: float, name: str = "FaceFillet") -> dict:
        """A fillet between two faces, also where they do not share one clean edge."""
        if radius_mm <= 0:
            raise SolidWorksError("radius_mm must be above 0.")
        volume = self._need_solid()
        a, b = self._near("face", face_a_mm, "solid"), self._near("face", face_b_mm, "solid")
        before = self._start()
        self._select(a, False, 2)
        self._select(b, True, 4)
        self._fm().FeatureFillet3(FILLET_OPTIONS, mm_to_m(radius_mm), 0.01, 0, FACE_FILLET, 0, 0, *[None] * 7)
        return self._shaped(before, volume, "face fillet", name, "The faces must meet, or come within the radius of each other.")

    def add_vertex_chamfer(self, corners_mm: list, distance_mm: float, name: str = "CornerChamfer") -> dict:
        """Cut corners of the solid off flat, the same distance along each edge."""
        if distance_mm <= 0:
            raise SolidWorksError("distance_mm must be above 0.")
        volume = self._need_solid()
        corners = _points(corners_mm, "corners_mm")
        for p in corners:
            self._corner(p)  # all there before the first is cut
        made = []
        d = mm_to_m(distance_mm)
        for i, corner in enumerate(corners, 1):  # one feature takes one corner
            before = self._start()
            self._select(self._corner(corner), False, 0)
            self._fm().InsertFeatureChamfer(CHAMFER_PROPAGATE, CHAMFER_VERTEX, d, 0.0, 0.0, d, d, d)
            result = self._shaped(before, volume, "corner chamfer", name if len(corners) == 1 else f"{name}{i}",
                                  "Three edges must meet at the corner, each longer than the distance.", -1)
            made.append(result["feature"])
        return {**result, "features": made, "volume_change_mm3": round(self._volume() - volume, 4)}

    def _corner(self, point_mm):
        """The vertex of the solid at a point."""
        p = _point(point_mm, "A corner")
        best = min(((math.dist(p, [m_to_mm(c) for c in v.GetPoint()]), i, v) for i, v in enumerate(
            binding.wrap(v, self._mod.IVertex) for b in self._part_bodies() for v in b.GetVertices() or ())), default=None)
        if best is None or best[0] > 0.05:
            raise SolidWorksError(f"No corner at {p}" + (f"; the nearest lies {best[0]:.3g} mm away." if best else "."))
        return best[2]

    def revolve_sketch(self, sketch: str, axis: str | None = None, angle_deg: float = 360.0, cut: bool = False,
                       reverse: bool = False, name: str = "Revolve") -> dict:
        """Turn an existing closed sketch about an axis: material, or a cut."""
        if not 0 < angle_deg <= 360:
            raise SolidWorksError("angle_deg must lie above 0 and up to 360.")
        self._require_part()
        volume = self._need_solid() if cut else self._volume()
        self._sketch_by_name(sketch)
        made_axis = None
        if axis is not None and axis.lower() in UNIT_VECTORS:
            made_axis = self.add_axis([0, 0, 0], [10 * c for c in UNIT_VECTORS[axis.lower()]], None, f"{name}_Axis")["feature"]
        before = self._start()
        self._select_sketch(sketch, False, 0)
        if axis is not None:
            line = self._feature_by_name(made_axis or axis)
            if line.GetTypeName2() != "RefAxis" or not line.Select2(True, 16):
                raise SolidWorksError(f"'{axis}' is not an axis: use x, y, z or the name add_axis gave.")
        self._fm().FeatureRevolve2(True, True, False, bool(cut), bool(reverse), False, 0, 0, math.radians(angle_deg), 0.0,
                                   False, False, 0.0, 0.0, 0, 0.0, 0.0, True, True, True)
        return self._shaped(before, volume, "revolve", name, "The sketch must be closed, lie in one plane with the axis and "
                            "not cross it; without axis it needs one centerline of its own.", -1 if cut else 1)

    def extrude_thin(self, sketch: str, depth_mm: float, thickness_mm: float, side: str = "one", reverse: bool = False,
                     name: str = "ThinExtrude") -> dict:
        """A wall of one thickness along an open or closed sketch."""
        if side not in THIN_SIDES:
            raise SolidWorksError(f"side must be one of {', '.join(THIN_SIDES)}.")
        if depth_mm <= 0 or thickness_mm <= 0:
            raise SolidWorksError("depth_mm and thickness_mm must be above 0.")
        self._require_part()
        volume = self._volume()
        before = self._start()
        self._select_sketch(sketch, False, 0)
        # half on each side when 'both': SolidWorks takes the whole thickness
        self._fm().FeatureExtrusionThin2(True, False, bool(reverse), 0, 0, mm_to_m(depth_mm), 0.0, False, False, False, False,
                                         0.0, 0.0, False, False, False, False, True, mm_to_m(thickness_mm), 0.0, 0.0,
                                         THIN_SIDES[side], False, False, 0.0, True, True, 0, 0.0, False)
        return self._shaped(before, volume, "thin extrude", name, "The sketch must be one chain that does not cross itself.", 1)

    def bend_body(self, angle_deg: float, length_axis: str = "z", toward: str = "+y", range_mm: list | None = None,
                  name: str = "Bend") -> dict:
        """Bend the solid along its length, as a bar round a former (Flex): the middle of the range stays
        where it is, both ends go toward the given side."""
        along, sign, side = length_axis.lower(), toward[:1], toward.lstrip("+-").lower()
        if along not in UNIT_VECTORS or side not in UNIT_VECTORS or along == side:
            raise SolidWorksError("length_axis is x, y or z; toward is one of the two others, with + or -.")
        if not 0 < angle_deg <= 330:
            raise SolidWorksError("angle_deg must lie above 0 and up to 330; toward gives the side.")
        volume = self._need_solid()
        if len(self._part_bodies()) > 1:
            raise SolidWorksError("The part has several solid bodies: bend_body takes one.")
        box = self.get_bounding_box()["bounding_box_mm"]
        i = "xyz".index(along)
        low, high = range_mm or (box["min_mm"][i], box["max_mm"][i])
        if not box["min_mm"][i] - 1e-6 <= low < high <= box["max_mm"][i] + 1e-6:
            raise SolidWorksError(f"range_mm must lie within {box['min_mm'][i]:g} to {box['max_mm'][i]:g} on {along}.")
        centre = [(a + b) / 2 for a, b in zip(box["min_mm"], box["max_mm"])]
        centre[i] = (low + high) / 2
        tangent = UNIT_VECTORS[along]
        radial = [(c if sign == "-" else -c) for c in UNIT_VECTORS[side]]  # points away from the side the ends go to
        turn = [radial[1] * tangent[2] - radial[2] * tangent[1], radial[2] * tangent[0] - radial[0] * tangent[2],
                radial[0] * tangent[1] - radial[1] * tangent[0]]
        before = self._start()
        if not self._part_bodies()[0].Select2(False, self._mark(1)):
            raise SolidWorksError("Could not select the body.")
        half = mm_to_m((high - low) / 2)
        self._fm().InsertFlexFeature(*turn, *tangent, *radial, math.radians(angle_deg), *(mm_to_m(c) for c in centre),
                                     FLEX_BEND, half, half, False)
        hint = "The bend must not fold the body into itself: a smaller angle or a longer range_mm."
        result = self._made(before, "bend", name, hint)
        ratio = self._volume() / volume
        after = self.get_bounding_box()["bounding_box_mm"]
        if abs(ratio - 1) > 0.02 or max(abs(a - b) for k in ("min_mm", "max_mm") for a, b in zip(after[k], box[k])) < 1e-3:
            raise SolidWorksError(f"The bend went wrong (volume x {ratio:.4f}). {hint}")
        return {**result, "volume_ratio": round(ratio, 5), "bounding_box_mm": after}

    # --- bodies --------------------------------------------------------------------

    def _pick_bodies(self, names, mark: int) -> list:
        picked = [self._body_by_name(n, "solid") for n in ([names] if isinstance(names, str) else names or ())]
        if not picked:
            raise SolidWorksError("Name the solid bodies (list_bodies).")
        for b in picked:
            if not b.Select2(True, self._mark(mark)):
                raise SolidWorksError(f"Could not select the body '{b.Name}'.")
        return picked

    def pattern_bodies(self, bodies: list, count: int, spacing_mm: float, direction: str = "x", name: str = "BodyPattern") -> dict:
        """Copies of whole solid bodies in a row."""
        sign, axis = direction[:1], direction.lstrip("+-").lower()
        if axis not in AXIS_PLANES:
            raise SolidWorksError("direction is x, y or z, with a minus to go the other way.")
        if not 2 <= int(count) <= 1000 or spacing_mm <= 0:
            raise SolidWorksError("count (with the original) must be 2 or more, spacing_mm above 0.")
        volume = self._need_solid()
        had, box = len(self._part_bodies()), self.get_bounding_box()["bounding_box_mm"]
        before = self._start()
        picked = self._pick_bodies(bodies, 256)
        if not self._any_plane(AXIS_PLANES[axis]).Select2(True, 1):
            raise SolidWorksError("Could not select the direction.")
        self._fm().FeatureLinearPattern5(int(count), mm_to_m(spacing_mm), 1, 0.0, sign == "-", False, "NULL", "NULL",
                                         *[False] * 10, 0.0, 0.0, False, False)
        result = self._shaped(before, volume, "body pattern", name, "", 1)
        after = self.get_bounding_box()["bounding_box_mm"]
        i = "xyz".index(axis)
        grown = after["min_mm"][i] < box["min_mm"][i] - 1e-6 if sign == "-" else after["max_mm"][i] > box["max_mm"][i] + 1e-6
        if len(self._part_bodies()) != had + len(picked) * (int(count) - 1) or not grown and had == len(picked):
            raise SolidWorksError(f"SolidWorks made {len(self._part_bodies()) - had} copies, not "
                                  f"{len(picked) * (int(count) - 1)} in direction {direction}.")
        return {**result, "bodies": [b.Name for b in self._part_bodies()], "bounding_box_mm": after}

    def mirror_bodies(self, bodies: list, plane: str = "right", offset_mm: float = 0.0, name: str = "BodyMirror") -> dict:
        """Mirror copies of whole solid bodies, left as bodies of their own."""
        volume = self._need_solid()
        had = len(self._part_bodies())
        mirror, _ = self._plane_at(plane, offset_mm)
        before = self._start()
        picked = self._pick_bodies(bodies, 256)
        if not mirror.Select2(True, 2):
            raise SolidWorksError(f"Could not select the plane '{plane}'.")
        self._fm().InsertMirrorFeature2(True, False, False, False, 0)
        result = self._shaped(before, volume, "body mirror", name, "", 1)
        if len(self._part_bodies()) != had + len(picked):
            raise SolidWorksError(f"SolidWorks made {len(self._part_bodies()) - had} copies, not {len(picked)}.")
        return {**result, "bodies": [b.Name for b in self._part_bodies()]}

    def add_indent(self, target_body: str, tool_body: str, clearance_mm: float = 0.0, name: str = "Indent") -> dict:
        """Press the shape of one body into another: a pocket that fits it, with clearance."""
        if clearance_mm < 0:
            raise SolidWorksError("clearance_mm cannot be below 0.")
        self._need_solid()
        target, tool = self._body_by_name(target_body, "solid"), self._body_by_name(tool_body, "solid")
        if target.Name == tool.Name:
            raise SolidWorksError("target_body and tool_body must differ.")
        volume = target.GetMassProperties(1.0)[3] * 1e9
        others = {b.Name for b in self._part_bodies()} - {target.Name}
        before = self._start()
        if not target.Select2(False, self._mark(1)):
            raise SolidWorksError(f"Could not select the body '{target.Name}'.")
        # any face of the tool takes the whole body
        self._select(binding.wrap((tool.GetFaces() or (None,))[0], self._mod.IFace2), True, 4)
        self._fm().InsertIndent(mm_to_m(1.0), mm_to_m(clearance_mm), False, True, True, False)
        result = self._made(before, "indent", name, "The tool body must reach into the target body.")
        left = sum(b.GetMassProperties(1.0)[3] for b in self._part_bodies() if b.Name not in others) * 1e9
        if left >= volume * (1 - 1e-6):
            raise SolidWorksError("The indent cut nothing: the tool body must reach into the target body.")
        return {**result, "cut_mm3": round(volume - left, 4), "bodies": [b.Name for b in self._part_bodies()]}

    def convert_to_sheet_metal(self, fixed_face_mm: list, bend_edges_mm: list, thickness_mm: float, radius_mm: float,
                               name: str = "SheetMetal") -> dict:
        """Turn a solid block into bent sheet: the fixed face stays, the sheet folds at the edges."""
        if thickness_mm <= 0 or radius_mm <= 0:
            raise SolidWorksError("thickness_mm and radius_mm must be above 0.")
        volume = self._need_solid()
        face = self._near("face", fixed_face_mm, "solid")
        edges = [self._near("edge", p, "solid") for p in _points(bend_edges_mm, "bend_edges_mm")]
        before = self._start()
        self._select(face, False, 1)
        for e in edges:
            self._select(e, True, 2)
        # answers False also when it worked (verified), so the outcome is judged by the geometry
        self._fm().InsertConvertToSheetMetal2(mm_to_m(thickness_mm), False, False, mm_to_m(radius_mm), mm_to_m(1.0), 0, 0.5,
                                              1, 0.5, False)
        return self._shaped(before, volume, "sheet metal part", name, "Each edge must border the fixed face, or a face that is "
                            "folded already; the radius must fit the block.", -1)

    # --- threads and helices ------------------------------------------------------------

    def _cosmetic_threads(self) -> list:
        return [s for f in self._history() for s in self._sub_features(f) if s.GetTypeName2() == "CosmeticThread"]

    def add_cosmetic_thread(self, edge_mm: list, size: str, depth_mm: float | None = None) -> dict:
        """A thread as drawings show it, on a hole or shaft, without cutting the real spiral."""
        nominal, pitch = _thread(size)
        self._need_solid()
        edge = self._near("edge", edge_mm, "solid")
        curve = binding.wrap(edge.GetCurve(), self._mod.ICurve)
        if not curve.IsCircle():
            raise SolidWorksError(f"The edge at {list(edge_mm)} is not round: pick the rim where the thread starts.")
        diameter = 2 * m_to_mm(curve.CircleParams[6])
        inner = nominal - 1.0825 * pitch
        shaft = diameter >= nominal * 0.98
        if not inner * 0.95 <= diameter <= nominal * 1.02:
            raise SolidWorksError(f"The edge measures {diameter:.3f} mm; M{nominal:g}x{pitch:g} needs a hole of about "
                                  f"{nominal - pitch:g} mm or a shaft of {nominal:g} mm.")
        label = f"M{nominal:g}x{pitch:g}"
        had = {f.Name for f in self._cosmetic_threads()}
        self._start()
        self._select(edge, False, 0)
        # end condition 0 = to a depth, 2 = as far as the cylinder goes
        self._fm().InsertCosmeticThread3(8, 24, label, mm_to_m(inner if shaft else nominal), 0 if depth_mm else 2,
                                         mm_to_m(depth_mm or 0.0), label)
        self._model.ClearSelection2(True)
        new = [f for f in self._cosmetic_threads() if f.Name not in had]
        if not new:
            raise SolidWorksError("SolidWorks could not add the cosmetic thread: does the cylinder start at this edge, and has "
                                  "it no thread yet?")
        return {"ok": True, "feature": new[-1].Name, "thread": label, "on": "shaft" if shaft else "hole",
                "drawn_diameter_mm": round(inner if shaft else nominal, 4), "depth_mm": depth_mm or "whole length"}

    def add_variable_helix(self, sections: list, plane: str = "top", offset_mm: float = 0.0, center_mm: list = (0, 0),
                           clockwise: bool = False, name: str = "VariableHelix") -> dict:
        """A helix whose pitch and diameter change with height, such as a spring with closed ends."""
        try:
            rows = [[float(c) for c in row] for row in sections]
        except (TypeError, ValueError):
            rows = []
        if len(rows) < 2 or any(len(r) != 3 or min(r[1:]) <= 0 for r in rows) or rows[0][0] != 0 \
                or any(b[0] <= a[0] for a, b in zip(rows, rows[1:])):
            raise SolidWorksError("sections is a list of [height, pitch, diameter] in mm, the first at height 0, going up.")
        self._require_part()
        circle = self._drawn(f"{name}_Circle", lambda sk: [sk.CreateCircleByRadius(
            mm_to_m(center_mm[0]), mm_to_m(center_mm[1]), 0.0, mm_to_m(rows[0][2] / 2))], plane, offset_mm)["sketch"]
        before = self._start()
        self._select_sketch(circle, False, 0)
        fm = self._fm()
        fm.InsertVariablePitchHelix(False, bool(clockwise), 1, 0.0)
        fm.AddVariablePitchHelixFirstPitchAndDiameter(mm_to_m(rows[0][1]), mm_to_m(rows[0][2]))
        turns = 0.0
        for low, high in zip(rows, rows[1:]):  # SolidWorks takes height, diameter and the turns so far, and finds the pitch
            turns += (high[0] - low[0]) / ((low[1] + high[1]) / 2)
            fm.AddVariablePitchHelixSegment(mm_to_m(high[0]), mm_to_m(high[2]), turns)
        fm.EndVariablePitchHelix()
        self._model.ClearSelection2(True)
        feat = self._take_new(before, "helix", name)
        data = binding.wrap(feat.GetDefinition(), self._mod.IHelixFeatureData)
        made = [[m_to_mm(data.GetRegionParameterAtIndex(i, k)) for k in (2, 1, 3)] for i in range(1, data.PitchCount + 1)]
        if len(made) != len(rows) or any(abs(x - y) > 0.01 * max(1.0, y) for a, b in zip(made, rows) for x, y in zip(a, b)):
            raise SolidWorksError(f"SolidWorks made another helix than asked: [height, pitch, diameter] {made}. Change the "
                                  "pitch over a longer height.")
        return {"ok": True, "feature": feat.Name, "sketch": circle, "height_mm": round(made[-1][0], 4), "turns": round(turns, 3)}

    # --- reference geometry -----------------------------------------------------------------

    def add_plane_from(self, points_mm: list, name: str = "PlaneFrom") -> dict:
        """A plane through three points."""
        points = _points(points_mm, "points_mm")
        if len(points) != 3:
            raise SolidWorksError("Give three points.")
        a, b, c = points
        u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
        cross = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        if math.hypot(*cross) < 1e-6 * max(1.0, math.hypot(*u) * math.hypot(*v)):
            raise SolidWorksError("The three points lie on one line.")
        self._require_part()
        sketch = self.add_3d_sketch([a, b, c], False, False, f"{name}_Points")["sketch"]
        held = binding.wrap(self._feature_by_name(sketch).GetSpecificFeature2(), self._mod.ISketch)
        spots = [binding.wrap(p, self._mod.ISketchPoint) for p in held.GetSketchPoints2() or ()]
        before = self._start()
        for i, p in enumerate(points):
            spot = min(spots, key=lambda s: math.dist(p, [m_to_mm(c) for c in (s.X, s.Y, s.Z)]))
            if not spot.Select4(i > 0, self._mark(i)):
                raise SolidWorksError(f"Could not select the point {p}.")
        self._fm().InsertRefPlane(*[PLANE_COINCIDENT, 0.0] * 3)
        return self._plane_made(before, name, points)

    def add_mid_plane(self, face_a_mm: list, face_b_mm: list, name: str = "MidPlane") -> dict:
        """The plane halfway between two faces."""
        self._require_part()
        a, b = self._near("face", face_a_mm, "solid"), self._near("face", face_b_mm, "solid")
        before = self._start()
        self._select(a, False, 0)
        self._select(b, True, 1)
        self._fm().InsertRefPlane(PLANE_MID, 0.0, PLANE_MID, 0.0, 0, 0.0)
        return self._plane_made(before, name)

    def add_angled_plane(self, edge_mm: list, face_mm: list, angle_deg: float, name: str = "AngledPlane") -> dict:
        """A plane through a straight edge, turned from a flat face."""
        if not -360 < angle_deg < 360 or angle_deg == 0:
            raise SolidWorksError("angle_deg must differ from 0 and lie within 360.")
        self._require_part()
        edge, face = self._near("edge", edge_mm, "solid"), self._near("face", face_mm, "solid")
        before = self._start()
        self._select(edge, False, 0)
        self._select(face, True, 1)
        self._fm().InsertRefPlane(PLANE_COINCIDENT, 0.0, PLANE_ANGLE | (PLANE_FLIP if angle_deg < 0 else 0),
                                  math.radians(abs(angle_deg)), 0, 0.0)
        return self._plane_made(before, name, [_point(edge_mm, "edge_mm")])

    def _plane_made(self, before: set, name: str, through=()) -> dict:
        self._model.ClearSelection2(True)
        feat = self._take_new(before, "plane", name)
        frame = self._plane_frame(feat)
        for p in through:
            gap = sum((a - o) * n for a, o, n in zip(p, frame["origin_mm"], frame["normal"]))
            if abs(gap) > 0.01:
                raise SolidWorksError(f"The plane misses {p} by {gap:.3f} mm.")
        return {"ok": True, "feature": feat.Name, **frame}

    def add_center_of_mass(self, name: str = "CenterOfMass") -> dict:
        """A point that stays at the centre of mass as the part changes."""
        self._need_solid()
        before = self._start()
        self._fm().InsertCenterOfMassReferencePoint()
        self._model.ClearSelection2(True)
        if not self._new_features_since(before):
            raise SolidWorksError("SolidWorks could not add the centre of mass point: the part may have one already.")
        feat = self._take_new(before, "centre of mass", name)
        return {"ok": True, "feature": feat.Name, "mass_properties": self.get_mass_properties()["mass_properties"]}

    def add_bounding_box(self, name: str = "Bounding Box") -> dict:
        """The smallest block the part fits in, turned as needed: the stock size, kept up to date."""
        self._need_solid()
        old = next((f for f in self._iter_features() if f.GetTypeName2() == "BoundingBox"), None)
        if old is None:
            before = self._start()
            self._fm().InsertGlobalBoundingBox(1, False, False)
            self._model.ClearSelection2(True)
            old = self._take_new(before, "bounding box", name)
        ext, size = self._ext(), {}
        manager = binding.wrap(ext.CustomPropertyManager(
            binding.wrap(self._model.GetActiveConfiguration(), self._mod.IConfiguration).Name), self._mod.ICustomPropertyManager)
        decimals = ext.GetUserPreferenceInteger(LINEAR_DECIMALS, 0)
        ext.SetUserPreferenceInteger(LINEAR_DECIMALS, 0, 8)  # the size is only kept as text, rounded as the document shows it
        self._model.ForceRebuild3(False)
        try:
            self._read_box(manager, size)
        finally:
            ext.SetUserPreferenceInteger(LINEAR_DECIMALS, 0, decimals)
            self._model.ForceRebuild3(False)
        return {"ok": True, "feature": old.Name, **size}

    def _read_box(self, manager, size: dict) -> None:
        for key in ("Length", "Width", "Thickness"):
            answer = manager.Get5(f"Total Bounding Box {key}", False)
            text = next((a for a in reversed(answer) if isinstance(a, str) and a), "") if isinstance(answer, tuple) else ""
            number = re.search(r"-?\d+(?:\.\d+)?", text)
            if number:
                unit = self._ext().GetUserPreferenceInteger(LINEAR_UNIT, 0)
                size[f"{key.lower()}_mm"] = round(float(number[0]) * UNIT_MM.get(unit, 1.0), 4)

    # --- sketches ------------------------------------------------------------------------------

    def _drawn(self, name: str, draw, plane: str = "front", offset_mm: float = 0.0, face=None, fix: bool = True) -> dict:
        """Open a sketch on a plane or face, let draw(sketch manager) draw in it, close it, name it and
        say what it holds. draw returns its segments, or a true value when it converted some."""
        self._require_part()
        model = self._model
        ref = None if face is not None else self._plane_at(plane, offset_mm)[0]
        known = self._profile_feature_names()
        model.ClearSelection2(True)
        if face is not None:
            self._select(face, False)
        elif not ref.Select2(False, 0):
            raise SolidWorksError(f"Could not select the plane '{plane}'.")
        sk = binding.wrap(model.SketchManager, self._mod.ISketchManager)
        self._open_face_sketch(sk, "picked" if face is not None else plane)
        try:
            sk.AddToDB = bool(fix)
            made = draw(sk)
            if not made or isinstance(made, (list, tuple)) and any(m is None for m in made):
                raise SolidWorksError("SolidWorks could not draw it.")
            if fix:
                model.ClearSelection2(True)
                for m in made:
                    binding.wrap(m, self._mod.ISketchSegment).Select4(True, None)
                model.SketchAddConstraints("sgFIXED")
        finally:
            sk.AddToDB = False
            model.ClearSelection2(True)
            sk.InsertSketch(True)
        new = self._profile_feature_names() - known
        if len(new) != 1:
            raise SolidWorksError("SolidWorks left no sketch: there was nothing to draw.")
        feat = self._history_feature(new.pop())
        feat.Name = name
        return {"ok": True, **self._sketch_content(feat)}

    def _sketch_content(self, feat) -> dict:
        """Name, segment kinds, total length and closed regions of a sketch feature."""
        sketch = binding.wrap(feat.GetSpecificFeature2(), self._mod.ISketch)
        kinds, length = {}, 0.0
        for raw in sketch.GetSketchSegments() or ():
            seg = binding.wrap(raw, self._mod.ISketchSegment)
            if seg.ConstructionGeometry:
                continue
            kind = SEGMENTS.get(int(seg.GetType()), "other")
            kinds[kind] = kinds.get(kind, 0) + 1
            length += m_to_mm(seg.GetLength())
        return {"sketch": feat.Name, "segments": kinds, "length_mm": round(length, 4),
                "closed_regions": len(sketch.GetSketchRegions() or ())}

    def sketch_from_face(self, face_mm: list, offset_mm: float = 0.0, holes: bool = False, name: str = "FaceOutline") -> dict:
        """The outline of a flat face as a sketch on it, as it is or moved outwards or inwards."""
        self._need_solid()
        face = self._near("face", face_mm, "solid")
        if not binding.wrap(face.GetSurface(), self._mod.ISurface).IsPlane():
            raise SolidWorksError(f"The face at {list(face_mm)} is not flat.")
        if offset_mm and holes:
            raise SolidWorksError("With offset_mm only the outer outline is drawn: leave holes out.")

        def draw(sk):
            self._model.ClearSelection2(True)
            if not offset_mm:
                self._select(face, False)
                return sk.SketchUseEdge3(False, bool(holes))
            loops = [binding.wrap(loop, self._mod.ILoop2) for loop in face.GetLoops() or ()]
            for edge in next(loop for loop in loops if loop.IsOuter()).GetEdges() or ():
                binding.wrap(edge, self._mod.IEntity).Select4(True, None)
            return self._model.SketchOffsetEntities2(mm_to_m(offset_mm), False, True)
        return self._drawn(name, draw, face=face, fix=False)

    def sketch_from_edges(self, edges_mm: list, plane: str = "front", offset_mm: float = 0.0, name: str = "ProjectedEdges") -> dict:
        """Edges of the part projected square onto a plane, as a sketch that follows them."""
        self._need_solid()
        edges = [self._near("edge", p, "solid") for p in _points(edges_mm, "edges_mm")]

        def draw(sk):
            self._model.ClearSelection2(True)
            for e in edges:
                self._select(e, True)
            return sk.SketchUseEdge3(False, False)
        return self._drawn(name, draw, plane, offset_mm, fix=False)

    def add_section_sketch(self, plane: str = "front", offset_mm: float = 0.0, name: str = "Section") -> dict:
        """The outline of the part where a plane cuts it, as a sketch on that plane."""
        self._need_solid()
        ref, _ = self._plane_at(plane, offset_mm)
        frame = self._plane_frame(ref)
        at, normal = frame["origin_mm"], frame["normal"]
        crossing = []
        for body in self._part_bodies():
            for raw in body.GetFaces() or ():
                face = binding.wrap(raw, self._mod.IFace2)
                box = [m_to_mm(c) for c in face.GetBox()]
                reach = [sum(((box[i + 3 * ((k >> i) & 1)]) - at[i]) * normal[i] for i in range(3)) for k in range(8)]
                if min(reach) < -1e-4 and max(reach) > 1e-4:
                    crossing.append(face)
        if not crossing:
            raise SolidWorksError(f"The plane '{plane}' {offset_mm:+g} mm does not cut through the part.")

        def draw(sk):
            self._model.ClearSelection2(True)
            for f in crossing:
                self._select(f, True)
            self._model.Sketch3DIntersections()
            return True
        return {**self._drawn(name, draw, ref.Name, 0.0, fix=False), "frame": frame}

    def add_polygon_sketch(self, sides: int, size_mm: float, across: str = "corners", center_mm: list = (0, 0),
                           angle_deg: float = 0.0, plane: str = "front", offset_mm: float = 0.0, name: str = "Polygon") -> dict:
        """A regular polygon, such as the hexagon of a nut."""
        corners = _polygon(sides, size_mm, across, center_mm, angle_deg)
        made = self._sketch_2d(plane, offset_mm, [{"points": corners, "closed": True}], name)
        return {"ok": True, **self._sketch_content(self._history_feature(made["sketch"])), "frame": made["frame"]}

    def add_ellipse_sketch(self, width_mm: float, height_mm: float, center_mm: list = (0, 0), angle_deg: float = 0.0,
                           plane: str = "front", offset_mm: float = 0.0, name: str = "Ellipse") -> dict:
        """An ellipse, width along the sketch's horizontal before it is turned."""
        if width_mm <= 0 or height_mm <= 0:
            raise SolidWorksError("width_mm and height_mm must be above 0.")
        if abs(width_mm - height_mm) < 1e-6:
            raise SolidWorksError("That is a circle: use add_disc or add_cylinder.")
        a = math.radians(angle_deg)
        ends = [(math.cos(a) * width_mm / 2, math.sin(a) * width_mm / 2), (-math.sin(a) * height_mm / 2, math.cos(a) * height_mm / 2)]
        if height_mm > width_mm:
            ends = [ends[1], (-ends[0][0], -ends[0][1])]  # the long half axis first
        cx, cy = (mm_to_m(c) for c in center_mm)
        points = [c for x, y in ends for c in (cx + mm_to_m(x), cy + mm_to_m(y), 0.0)]
        return self._drawn(name, lambda sk: [sk.CreateEllipse(cx, cy, 0.0, *points)], plane, offset_mm)

    def add_slot_sketch(self, start_mm: list, end_mm: list, width_mm: float, center_mm: list | None = None,
                        clockwise: bool = False, plane: str = "front", offset_mm: float = 0.0, name: str = "Slot") -> dict:
        """A slot with round ends between two points: straight, or curved round a centre."""
        if width_mm <= 0 or math.dist(start_mm, end_mm) < 1e-6:
            raise SolidWorksError("width_mm must be above 0, and the two ends must differ.")
        if center_mm is not None:
            r1, r2 = math.dist(center_mm, start_mm), math.dist(center_mm, end_mm)
            if abs(r1 - r2) > 1e-3 or r1 <= width_mm / 2:
                raise SolidWorksError(f"Both ends must lie equally far from center_mm (they lie at {r1:.4f} and {r2:.4f} mm), "
                                      "further than half the width.")
        chain = [start_mm, end_mm, (0, 0)] if center_mm is None else [center_mm, start_mm, end_mm]
        points = [mm_to_m(c) for p in chain for c in (p[0], p[1], 0.0)]

        def draw(sk):
            return sk.CreateSketchSlot(SLOT_LINE if center_mm is None else SLOT_ARC, 0, mm_to_m(width_mm), *points,
                                       -1 if clockwise else 1, False) is not None
        return self._drawn(name, draw, plane, offset_mm, fix=False)

    def add_equation_curve(self, y: str, x: str | None = None, start: float = 0.0, end: float = 1.0, plane: str = "front",
                           offset_mm: float = 0.0, name: str = "EquationCurve") -> dict:
        """A curve from formulas in mm: y of x, or x and y of t."""
        if end <= start:
            raise SolidWorksError("end must be above start.")
        fy = _formula(y, "x" if x is None else "t")
        fx = "t" if x is None else _formula(x, "t")
        steps = 400
        points = [(_value(fx, t), _value(fy, t)) for t in (start + (end - start) * i / steps for i in range(steps + 1))]
        wanted = sum(math.dist(a, b) for a, b in zip(points, points[1:]))
        self._require_part()
        # SolidWorks reads the numbers of a formula in the document's own unit
        unit = UNIT_MM.get(self._ext().GetUserPreferenceInteger(LINEAR_UNIT, 0), 1.0)
        scaled = [f if unit == 1.0 else f"({f})/{unit:g}" for f in (fx, fy)]
        result = self._drawn(name, lambda sk: sk.CreateEquationSpline2(
            scaled[0], scaled[1], "", f"{start:.12g}", f"{end:.12g}", False, 0.0, 0.0, 0.0, True, True) is not None,
            plane, offset_mm, fix=False)
        if abs(result["length_mm"] - wanted) > 0.01 * wanted:
            raise SolidWorksError(f"The curve came out {result['length_mm']:.3f} mm long, not {wanted:.3f}: does the formula "
                                  "jump or turn sharply between start and end?")
        return {**result, "from_mm": [round(c, 4) for c in points[0]], "to_mm": [round(c, 4) for c in points[-1]]}

    def add_curve_from_points(self, points_mm: list | None = None, path: str | None = None, name: str = "PointCurve") -> dict:
        """A smooth curve in space through points, given here or read from a text file."""
        if (points_mm is None) == (path is None):
            raise SolidWorksError("Give points_mm or path, one of the two.")
        if path is not None:
            if not os.path.isfile(path):
                raise SolidWorksError(f"No file {path}.")
            with open(path, encoding="utf-8-sig", errors="replace") as file:
                points = _curve_points(file.read(2_000_000))
        else:
            points = _points(points_mm, "points_mm")
        if len(points) < 3 or len(points) > 5000:
            raise SolidWorksError(f"A curve takes 3 to 5000 points (got {len(points)}).")
        if any(math.dist(a, b) < 1e-4 for a, b in zip(points, points[1:])):
            raise SolidWorksError("Two points after each other are the same.")
        before = self._start()
        self._model.InsertCurveFileBegin()
        for p in points:
            self._model.InsertCurveFilePoint(*(mm_to_m(c) for c in p))
        done = self._model.InsertCurveFileEnd()
        self._model.ClearSelection2(True)
        if not done:
            raise SolidWorksError("SolidWorks could not lay a curve through the points.")
        feat = self._take_new(before, "curve", name)
        return {"ok": True, "feature": feat.Name, "points": len(points), "from_mm": points[0], "to_mm": points[-1],
                "polyline_length_mm": round(sum(math.dist(a, b) for a, b in zip(points, points[1:])), 3)}

    def add_sketch_picture(self, path: str, width_mm: float, plane: str = "front", offset_mm: float = 0.0,
                           at_mm: list = (0, 0), name: str = "Picture") -> dict:
        """A picture on a plane to draw over, sized to its real width."""
        full = os.path.abspath(path)
        if not os.path.isfile(full):
            raise SolidWorksError(f"No file {full}.")
        if width_mm <= 0:
            raise SolidWorksError("width_mm must be above 0.")
        size = []

        def draw(sk):
            picture = binding.wrap(sk.InsertSketchPicture(full), self._mod.ISketchPicture)
            if picture is None:
                raise SolidWorksError("SolidWorks could not read the picture: use bmp, gif, jpg, tif, png or wmf.")
            w, h = picture.GetSize(0.0, 0.0)
            picture.SetSize(mm_to_m(width_mm), mm_to_m(width_mm) * h / w, True)
            picture.SetOrigin(mm_to_m(at_mm[0]), mm_to_m(at_mm[1]))
            size.extend(m_to_mm(c) for c in picture.GetSize(0.0, 0.0))
            return True
        result = self._drawn(name, draw, plane, offset_mm, fix=False)
        return {"ok": True, "sketch": result["sketch"], "size_mm": [round(c, 3) for c in size], "lower_left_mm": list(at_mm)}

    def import_dxf(self, path: str, plane: str = "front", unit: str = "mm", name: str = "Imported") -> dict:
        """The lines of a DXF or DWG file as a sketch on a plane."""
        full = os.path.abspath(path)
        if not full.lower().endswith((".dxf", ".dwg")) or not os.path.isfile(full):
            raise SolidWorksError(f"No .dxf or .dwg file {full}.")
        if unit not in DXF_UNITS:
            raise SolidWorksError(f"unit must be one of {', '.join(DXF_UNITS)}.")
        self._require_part()
        ref, _ = self._named_plane(plane)
        source, named = full, "as the file says"
        with open(full, "rb") as file:
            raw = file.read()
        if full.lower().endswith(".dxf") and not raw.startswith(b"AutoCAD Binary DXF"):
            named, text = _dxf_unit(raw.decode("latin-1"), unit)  # latin-1 keeps every byte as it is
            if text is not None:
                named = f"{unit} (the file names none)"
                handle, source = tempfile.mkstemp(".dxf", "sw_aero_")
                with os.fdopen(handle, "wb") as file:
                    file.write(text.encode("latin-1"))
        known = self._profile_feature_names()
        try:
            self._model.ClearSelection2(True)
            if not ref.Select2(False, 0):
                raise SolidWorksError(f"Could not select the plane '{plane}'.")
            self._fm().InsertDwgOrDxfFile2(source, None)
        finally:
            self._model.ClearSelection2(True)
            if source != full:
                os.remove(source)
        new = [f for f in self._history() if f.Name in self._profile_feature_names() - known]
        if len(new) != 1:
            raise SolidWorksError(f"SolidWorks made {len(new)} sketches from {full}: does it hold lines in model space?")
        new[0].Name = name
        content = self._sketch_content(new[0])
        if not content["segments"]:
            raise SolidWorksError(f"{full} gave an empty sketch.")
        held = binding.wrap(new[0].GetSpecificFeature2(), self._mod.ISketch)
        spots = [binding.wrap(p, self._mod.ISketchPoint) for p in held.GetSketchPoints2() or ()]
        box = [[round(m_to_mm(f(getattr(p, c) for p in spots)), 3) for c in "XY"] for f in (min, max)] if spots else None
        return {"ok": True, **content, "unit": named, "points_from_mm": box and box[0], "points_to_mm": box and box[1]}

    # --- patterns ----------------------------------------------------------------------------------

    def add_curve_pattern(self, features: list, curve: str, count: int, spacing_mm: float | None = None,
                          tangent: bool = False, reverse: bool = False, name: str = "CurvePattern") -> dict:
        """Copies of features along a sketch line or curve, spread over it or a spacing apart."""
        if not 2 <= int(count) <= 1000 or spacing_mm is not None and spacing_mm <= 0:
            raise SolidWorksError("count (with the original) must be 2 or more, spacing_mm above 0.")
        seeds = [self._history_feature(f) for f in ([features] if isinstance(features, str) else features or ())]
        if not seeds:
            raise SolidWorksError("Name the features to copy.")
        volume = self._need_solid()
        before = self._start()
        for seed in seeds:
            if not seed.Select2(True, 4):
                raise SolidWorksError(f"Could not select '{seed.Name}'.")
        self._select_curve(curve, 1)
        self._model.FeatureCurvePattern(int(count), mm_to_m(spacing_mm or 1.0), 1, 0.0, bool(reverse), False,
                                        spacing_mm is None, False, False, not tangent, False, False)
        return self._shaped(before, volume, "curve pattern", name, "The copies must land in the material; the curve starts "
                            "best at the first feature.")
