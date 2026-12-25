"""sw-aero: a SolidWorks MCP server for aircraft and general parts.

Its own tools (airfoils and wings, surfaces, mates, materials, configurations, drawings, sheet metal,
weldments, aero sizing) plus those of solidworks-mcp, on one session: see base_tools.py. Works on
SolidWorks' ACTIVE document. Millimetres and degrees; failures come back as {"ok": false,
"error": ...} and the part is left as it was.
"""

import sys

from mcp.server.fastmcp import FastMCP
from solidworks_mcp.errors import SolidWorksError

from . import base_tools

INSTRUCTIONS = """\
Builds, measures and verifies parts, assemblies and drawings in the user's running SolidWorks. Works on the
ACTIVE document. Millimetres and degrees. modelling_guide(topic) has the details: read 'mates', 'surfaces' or
'materials' before that kind of work, 'recipes' for holes, ribs, threads, patterns and assemblies.
(The separate `solidworks` server, where it is installed too, offers a subset of these tools.)

Conventions
- New geometry starts on the Front plane (XY) and extrudes along +Z from z = 0. add_box spans x 0..w, y 0..h;
  add_disc is centred on the origin; revolves turn about Y. Wings: span +Z, chord +X, thickness +Y.
- Faces go by direction ('+z', '-x:inner') or list_faces index ('#5'); *_on_face tools take 3D points on the
  face; the surface tools take a point [x, y, z] on the face or edge (inspect_surface lists them).
- Tools return `dimensions`: change one with set_dimension, or drive several by a global variable, set_equation.
- add_sketch is fully dimensioned: use it for shapes that may change. add_profile_sketch takes fixed points,
  several chains and centrelines: use it for surface curves and revolve profiles.

Design intent
- Plan the feature tree first and show it to the user: base sketch, main shape, shell, openings, bosses and
  details, fillets last.
- Change a shape by what makes it (set_dimension, set_equation, its sketch), never by stacking bodies and cuts on
  top. Rebuild the part when its source cannot change safely. If an operation is missing or refused, stop and
  tell the user; do not approximate it with other tools.

Small verified steps
- Every modelling call returns volume, mass and bounding box: compare with your own hand calculation and fix the
  first mismatch before adding more. Look before picking by index: list_faces, list_edges, screenshot.
- Undo a wrong step with delete_feature. {ok: false, error} means it was refused and the part is as it was.
- SolidWorks' memory grows: close documents you no longer need. close_part keeps unsaved changes unless told.

Which tool
- Wings and bodies: add_wing, add_airfoil_sketch + loft_sections, add_fuselage, add_nose_cone.
- Surfaces: curves -> add_boundary_surface / loft_sections(surface=True) -> trim_surface -> knit_surfaces ->
  fillet_surface -> thicken_surface.
- Mates: add_mate (coincident, parallel, concentric, perpendicular, tangent, distance, angle, lock), then limit,
  width, symmetric, slot, hinge, gear, rack, screw, cam... Check with component_freedom and check_interference.
- Materials: list_materials -> set_material -> get_materials; create_material for what is not in the library.
- Variants: make_variants (a design table without Excel). Data: set_custom_properties, export_bom, mass_report.
- Drawings: make_drawing for one quick sheet; new_drawing -> insert_model_items, add_section_view, add_note, ... ->
  save_drawing -> close_drawing for a real one. Edges are picked by view + a point on the edge in part mm.
- Sheet metal: add_base_flange -> add_hem; flat_blank_length (flattening does not work through this API).
- Weldments: make_weldment_profile -> add_3d_sketch -> add_structural_member -> add_end_caps -> cut_list.
- Checks: section_properties, bending_check, thickness_analysis, draft_analysis, check_printability; aero: mac,
  wetted_area, flight_performance, tail_volumes. FEA needs the Simulation add-in (simulation_status).
"""

mcp = FastMCP("sw-aero", instructions=INSTRUCTIONS)

if sys.platform == "win32":
    import pythoncom
    from solidworks_mcp.com_worker import ComWorker

    from .session import AeroSession

    _worker = ComWorker()
    _session = AeroSession()
    _COM_ERROR = pythoncom.com_error
else:  # lists its tools elsewhere, works only on Windows
    from solidworks_mcp.server import _NoSolidWorks

    _worker = None
    _session = _NoSolidWorks()
    _COM_ERROR = ()


def _failure(exc) -> dict:
    if isinstance(exc, SolidWorksError):
        return {"ok": False, "error": str(exc)}
    if isinstance(exc, _COM_ERROR):
        info = getattr(exc, "excepinfo", None)
        desc = info[2] if info and len(info) > 2 and info[2] else getattr(exc, "strerror", None)
        return {"ok": False, "error": f"SolidWorks COM error: {desc or exc}"}
    return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


async def _call(name: str, *args, **kwargs) -> dict:
    if _worker is None:
        return {"ok": False, "error": "sw-aero only works on Windows with SolidWorks running."}
    try:
        fn = getattr(_session, name)
        return await _worker.call(lambda: _session.run_guarded(fn, *args, **kwargs))
    except Exception as exc:  # noqa: BLE001 - the agent reads errors, not stack traces
        return _failure(exc)


# --- airfoils, wings, lofts ---------------------------------------------------

@mcp.tool()
async def airfoil_info(airfoil: str, chord_mm: float = 100.0, n_points: int = 60) -> dict:
    """Coordinates and data of an airfoil without drawing it: max thickness %, trailing-edge gap, section
    area at chord_mm. airfoil: NACA 4/5-digit code ('2412', '0012', '23012') or a .dat file path."""
    from . import airfoil as af
    try:
        pts = af.read_dat(airfoil) if airfoil.lower().endswith(".dat") else af.naca(airfoil, n=n_points)
        ys = [y for _, y in pts]
        import math
        return {"ok": True, "airfoil": airfoil, "points": len(pts),
                "max_thickness_pct": round(af.max_thickness(pts) * 100, 3),
                "te_gap_mm": round(math.dist(pts[0], pts[-1]) * chord_mm, 4),
                "area_mm2": round(af.area(pts) * chord_mm**2, 4),
                "coordinates": [[round(x, 6), round(y, 6)] for x, y in pts]}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
async def add_airfoil_sketch(airfoil: str, chord_mm: float, z_mm: float = 0.0, x_le_mm: float = 0.0,
                             y_le_mm: float = 0.0, twist_deg: float = 0.0, n_points: int = 60,
                             closed_te: bool = False, name: str | None = None) -> dict:
    """Sketch an airfoil section on a plane parallel to Front at z_mm (span direction +Z): chord along +X,
    leading edge at (x_le_mm, y_le_mm), twisted nose-up by twist_deg about the quarter chord. NACA code or
    .dat path; closed_te gives a sharp trailing edge. Returns the sketch name for loft_sections."""
    return await _call("add_airfoil_sketch", airfoil, chord_mm, z_mm, x_le_mm, y_le_mm, twist_deg, n_points,
                       closed_te, name)


@mcp.tool()
async def loft_sections(sketches: list[str], surface: bool = False, guide_curves: list[str] | None = None,
                        name: str = "Loft") -> dict:
    """Loft through sketches in order, each picked at its first point (airfoil sections line up trailing edge
    to trailing edge). surface=True gives an open lofted surface (a skin) instead of a solid. guide_curves:
    sketch names that steer the loft (e.g. a leading-edge curve)."""
    return await _call("loft_sections", sketches, surface, guide_curves, name)


@mcp.tool()
async def add_wing(root_airfoil: str, root_chord_mm: float, semi_span_mm: float,
                   tip_airfoil: str | None = None, tip_chord_mm: float | None = None,
                   sweep_le_deg: float = 0.0, dihedral_deg: float = 0.0, root_twist_deg: float = 0.0,
                   tip_twist_deg: float = 0.0, n_points: int = 60, surface: bool = False,
                   name: str = "Wing") -> dict:
    """A wing panel in the active part: root section on Front (z=0), tip at z=semi_span_mm, moved by the
    leading-edge sweep and dihedral, twisted nose-up (negative tip twist = washout). Returns mass
    properties, planform (one-side area, taper ratio, MAC) and expected_volume_mm3 for checking."""
    return await _call("add_wing", root_airfoil, root_chord_mm, semi_span_mm, tip_airfoil, tip_chord_mm,
                       sweep_le_deg, dihedral_deg, root_twist_deg, tip_twist_deg, n_points, surface, name)


# --- surfaces -----------------------------------------------------------------

@mcp.tool()
async def list_surface_bodies() -> dict:
    """The active part's surface (sheet) bodies: name, face count, area."""
    return await _call("list_surface_bodies")


@mcp.tool()
async def add_planar_surface(sketch: str, name: str = "PlanarSurface") -> dict:
    """Fill a closed sketch with a flat surface (e.g. root and tip caps of a lofted skin)."""
    return await _call("add_planar_surface", sketch, name)


@mcp.tool()
async def knit_surfaces(bodies: list[str] | None = None, try_solid: bool = True, tolerance_mm: float = 0.0025,
                        name: str = "Knit") -> dict:
    """Knit surface bodies (default: all) into one; with try_solid a closed set becomes a solid."""
    return await _call("knit_surfaces", bodies, try_solid, tolerance_mm, name)


@mcp.tool()
async def thicken_surface(thickness_mm: float, body: str | None = None, side: str = "outside",
                          merge: bool = True, name: str = "Thicken") -> dict:
    """Give a surface body a wall thickness: side 'outside', 'inside' or 'both' (relative to its normal).
    Default body: the newest surface body."""
    return await _call("thicken_surface", thickness_mm, body, side, merge, name)


@mcp.tool()
async def offset_surface(distance_mm: float, body: str | None = None, name: str = "OffsetSurface") -> dict:
    """Copy a surface body at a distance along its normals (negative: the other way)."""
    return await _call("offset_surface", distance_mm, body, name)


# --- configurations and properties -------------------------------------------

@mcp.tool()
async def list_configurations() -> dict:
    """Configurations of the active part or assembly, and which is active."""
    return await _call("list_configurations")


@mcp.tool()
async def add_configuration(name: str, description: str = "") -> dict:
    """Add a configuration (copy of the active one) and activate it."""
    return await _call("add_configuration", name, description)


@mcp.tool()
async def activate_configuration(name: str) -> dict:
    """Activate a configuration; returns the part's mass properties in it."""
    return await _call("activate_configuration", name)


@mcp.tool()
async def delete_configuration(name: str) -> dict:
    """Delete a configuration that is not active."""
    return await _call("delete_configuration", name)


@mcp.tool()
async def set_dimension_in_configurations(dimension: str, value: float,
                                          configurations: list[str] | str | None = None) -> dict:
    """Set a dimension ('D1@Sketch1', mm or deg) only in the given configurations ('all', a list, or the
    active one by default)."""
    return await _call("set_dimension_in_configurations", dimension, value, configurations)


@mcp.tool()
async def suppress_in_configurations(feature: str, suppress: bool = True,
                                     configurations: list[str] | str | None = None) -> dict:
    """Suppress (or unsuppress) a feature only in the given configurations."""
    return await _call("suppress_in_configurations", feature, suppress, configurations)


@mcp.tool()
async def make_variants(variants: list[dict]) -> dict:
    """Design table without Excel. Each variant: {"name", "description"?, "dimensions"?: {"D1@Sketch1": 120},
    "suppress"?: [features], "unsuppress"?: [features], "properties"?: {"PartNo": "..."}}. Creates or
    updates one configuration each and returns each one's mass, volume and bounding box."""
    return await _call("make_variants", variants)


@mcp.tool()
async def get_custom_properties(configuration: str = "") -> dict:
    """Custom properties of the active part/assembly: file-level ('') or of one configuration."""
    return await _call("get_custom_properties", configuration)


@mcp.tool()
async def set_custom_properties(properties: dict[str, str], configuration: str = "") -> dict:
    """Set text custom properties, e.g. {"PartNo": "WG-001", "Description": "Wing panel"}."""
    return await _call("set_custom_properties", properties, configuration)


@mcp.tool()
async def delete_custom_property(name: str, configuration: str = "") -> dict:
    """Delete one custom property."""
    return await _call("delete_custom_property", name, configuration)


# --- drawings and BOM ---------------------------------------------------------

@mcp.tool()
async def new_drawing(model_path: str, sheet: str = "A3", iso_view: bool = True, projection: str = "third",
                      save_path: str | None = None, model_dimensions: bool = True) -> dict:
    """Drawing of a saved .sldprt/.sldasm that stays open for the other drawing tools: front/top/right
    (projection 'third' or 'first' angle), an isometric view and the model dimensions. sheet: A4, A3, A2,
    A1, A0, A-E. model_dimensions=False leaves them out (cleaner assembly drawings)."""
    return await _call("new_drawing", model_path, sheet, iso_view, projection, save_path, model_dimensions)


@mcp.tool()
async def open_drawing(path: str) -> dict:
    """Open a .slddrw and list its views."""
    return await _call("open_drawing", path)


@mcp.tool()
async def list_drawing_views() -> dict:
    """Views of the active drawing: name, outline on the sheet (mm), scale, model."""
    return await _call("list_drawing_views")


@mcp.tool()
async def insert_model_items(types: list[str] | None = None, view: str | None = None) -> dict:
    """Insert model annotations into the drawing: dimensions, hole_callouts, notes, gtol, datums,
    surface_finish, weld_symbols, cosmetic_threads. One view by name, or all views."""
    return await _call("insert_model_items", types, view)


@mcp.tool()
async def add_note(text: str, x_mm: float, y_mm: float, height_mm: float | None = None) -> dict:
    """A note on the sheet at (x, y) mm from its lower-left corner."""
    return await _call("add_note", text, x_mm, y_mm, height_mm)


@mcp.tool()
async def add_section_view(view: str | None = None, direction: str = "horizontal", offset_mm: float = 0.0,
                           label: str = "A", x_mm: float | None = None, y_mm: float | None = None) -> dict:
    """Section view through a drawing view (default: the first) along a horizontal or vertical line offset
    from its centre (sheet mm), placed at (x, y) or beside it."""
    return await _call("add_section_view", view, direction, offset_mm, label, x_mm, y_mm)


@mcp.tool()
async def add_detail_view(center_mm: list[float], radius_mm: float, view: str | None = None, scale: float = 2.0,
                          label: str = "B", x_mm: float | None = None, y_mm: float | None = None) -> dict:
    """Detail view of a circle (centre in sheet mm, as list_drawing_views outlines) of a view, at scale x."""
    return await _call("add_detail_view", view, center_mm, radius_mm, scale, label, x_mm, y_mm)


@mcp.tool()
async def add_bom_table(view: str | None = None, bom_type: str = "parts_only", template: str | None = None,
                        x_mm: float | None = None, y_mm: float | None = None, balloons: bool = True) -> dict:
    """BOM table for an assembly drawing view (bom_type parts_only, top_level or indented), with balloons.
    Returns the table's rows."""
    return await _call("add_bom_table", view, bom_type, template, x_mm, y_mm, balloons)


@mcp.tool()
async def save_drawing(path: str) -> dict:
    """Save the active drawing as .slddrw, or export it to .pdf, .dxf or .dwg."""
    return await _call("save_drawing", path)


@mcp.tool()
async def close_drawing() -> dict:
    """Close the active drawing (unsaved changes are lost)."""
    return await _call("close_drawing")


@mcp.tool()
async def export_bom(path: str, top_level_only: bool = False, properties: list[str] | None = None) -> dict:
    """Write the active assembly's bill of materials to CSV: item, part, configuration, quantity, custom
    properties (default PartNo, Description, Material) and mass; returns totals."""
    return await _call("export_bom", path, top_level_only, properties)


# --- batch 2: sheets, more surfaces, reference geometry, analysis ------------

@mcp.tool()
async def add_profile_sketch(chains: list[dict], plane: str = "front", offset_mm: float = 0.0,
                             name: str | None = None) -> dict:
    """A fixed 2D sketch for the tools below. chains: [{"points": [[u, v], ...], "kind": "lines" | "spline" |
    "centerline", "closed": bool}] in the plane's own coordinates (Front: u = x, v = y; the result gives the
    plane frame). plane: front/top/right or a plane name, moved offset_mm along its normal."""
    return await _call("add_profile_sketch", chains, plane, offset_mm, name)


@mcp.tool()
async def add_3d_sketch(points_mm: list[list[float]], spline: bool = True, closed: bool = False,
                        name: str | None = None) -> dict:
    """A 3D sketch through model points: a spline (loft guide curve, sweep path, leading-edge line) or a
    polyline (spline=False)."""
    return await _call("add_3d_sketch", points_mm, spline, closed, name)


@mcp.tool()
async def add_base_flange(points_mm: list[list[float]], thickness_mm: float, bend_radius_mm: float,
                          closed: bool = True, depth_mm: float = 0.0, plane: str = "front",
                          k_factor: float | None = None, name: str = "BaseFlange") -> dict:
    """Start a sheet-metal part. closed=True: a flat tab of the outline. closed=False: an open polyline
    (L, U, Z, hat section) drawn as the INSIDE face, bent with bend_radius_mm and extruded depth_mm.
    Returns flat_blank_mm (developed length from the K-factor bend allowance) and its expected volume."""
    return await _call("add_base_flange", points_mm, thickness_mm, bend_radius_mm, closed, depth_mm, plane,
                       k_factor, name)


@mcp.tool()
async def add_hem(edge: str, hem_type: str = "closed", length_mm: float = 5.0, gap_mm: float = 0.0,
                  inside: bool = True, name: str = "Hem") -> dict:
    """Fold a sheet-metal edge (list_edges index, '#7') back: open, closed, teardrop, rolled or double."""
    return await _call("add_hem", edge, hem_type, length_mm, gap_mm, inside, name)


@mcp.tool()
async def flat_blank_length(points_mm: list[list[float]], thickness_mm: float, bend_radius_mm: float,
                            k_factor: float = 0.5, material_side: str = "right") -> dict:
    """Developed (flat) length of an open bent profile as add_base_flange builds it: the sheet lies to the
    'right' of the direction the points run (SolidWorks' default) or 'left'. Bend allowance angle*(R + K*T);
    mid_length_mm * T * depth is the solid volume. No SolidWorks needed."""
    from .session_more import MoreTools
    try:
        return {"ok": True, **MoreTools.flat_blank_length(points_mm, thickness_mm, bend_radius_mm, k_factor, material_side)}
    except Exception as exc:  # noqa: BLE001
        return _failure(exc)


@mcp.tool()
async def add_extruded_surface(sketch: str, depth_mm: float, both_directions: bool = False,
                               name: str = "SurfaceExtrude") -> dict:
    """Extrude an open or closed sketch into a surface."""
    return await _call("add_extruded_surface", sketch, depth_mm, both_directions, name)


@mcp.tool()
async def add_revolved_surface(points_mm: list[list[float]], angle_deg: float = 360.0, spline: bool = True,
                               name: str = "SurfaceRevolve") -> dict:
    """Revolve an open profile (Front plane: x = radius, y = along the axis) about the Y axis into a surface:
    nose cones, spinners, fairings, nacelles. Cap with add_fill_surface / add_planar_surface, then knit."""
    return await _call("add_revolved_surface", points_mm, angle_deg, spline, name)


@mcp.tool()
async def add_swept_surface(profile_sketch: str, path_sketch: str, name: str = "SurfaceSweep") -> dict:
    """Sweep a profile sketch along a path sketch (2D or 3D) into a surface."""
    return await _call("add_swept_surface", profile_sketch, path_sketch, name)


@mcp.tool()
async def add_fill_surface(body: str | None = None, name: str = "FillSurface") -> dict:
    """Patch the open boundary of a surface body (default: the newest) with a filled surface."""
    return await _call("add_fill_surface", body, name)


@mcp.tool()
async def extend_surface(distance_mm: float, body: str | None = None, linear: bool = False,
                         name: str = "SurfaceExtend") -> dict:
    """Extend all open edges of a surface body by distance_mm (same curvature, or linear)."""
    return await _call("extend_surface", distance_mm, body, linear, name)


@mcp.tool()
async def delete_face(faces: list[str], option: str = "delete", surface_body: str | None = None,
                      name: str = "DeleteFace") -> dict:
    """Delete faces (list_faces indices): 'delete' (leaves an open surface), 'patch' or 'fill'."""
    return await _call("delete_face", faces, option, surface_body, name)


@mcp.tool()
async def add_axis(point_a_mm: list[float] | None = None, point_b_mm: list[float] | None = None,
                   face: str | None = None, name: str = "Axis") -> dict:
    """A reference axis through two model points, or along a cylindrical face (list_faces index)."""
    return await _call("add_axis", point_a_mm, point_b_mm, face, name)


@mcp.tool()
async def add_reference_point(point_mm: list[float], name: str = "Point") -> dict:
    """A reference point at model coordinates (a CG target, a hard point, a fitting location)."""
    return await _call("add_reference_point", point_mm, name)


@mcp.tool()
async def add_coordinate_system(origin_mm: list[float], x_dir: list[float] = (1, 0, 0),
                                y_dir: list[float] = (0, 1, 0), name: str = "CoordSys") -> dict:
    """A coordinate system at origin_mm with X and Y along the given directions (aircraft axes, export)."""
    return await _call("add_coordinate_system", origin_mm, list(x_dir), list(y_dir), name)


@mcp.tool()
async def add_helix(diameter_mm: float, pitch_mm: float, revolutions: float, plane: str = "top",
                    offset_mm: float = 0.0, center_mm: list[float] = (0, 0), clockwise: bool = False,
                    taper_deg: float = 0.0, spiral: bool = False, start_angle_deg: float = 0.0,
                    name: str = "Helix") -> dict:
    """A helix (springs, coils, sweep path) or flat spiral, from a circle on a plane. Returns its length."""
    return await _call("add_helix", diameter_mm, pitch_mm, revolutions, plane, offset_mm, list(center_mm),
                       clockwise, taper_deg, spiral, start_angle_deg, name)


@mcp.tool()
async def section_properties(face: str | None = None, sketch: str | None = None) -> dict:
    """Area, centroid, second moments (Ixx..Iyz at the centroid, model axes), polar moment and principal
    moments of a planar face (list_faces index) or a closed sketch such as an airfoil section. mm units."""
    return await _call("section_properties", face, sketch)


@mcp.tool()
async def bending_check(sketch: str, semi_span_mm: float, load_n: float, distribution: str = "elliptical",
                        yield_mpa: float | None = None, youngs_gpa: float | None = None,
                        bending_axis: str = "x") -> dict:
    """Hand-calc cantilever check of a wing/spar with this root section (uniform along the span): root
    moment, max bending stress M*c/I, margin of safety, approximate tip deflection. load_n is one side's
    load; distribution 'uniform', 'elliptical' or 'tip'. A sizing check, not FEA."""
    return await _call("bending_check", sketch, semi_span_mm, load_n, distribution, yield_mpa, youngs_gpa,
                       bending_axis)


@mcp.tool()
async def draft_analysis(pull_direction: str = "+z", min_draft_deg: float = 1.0) -> dict:
    """Mould draft check of the solid against a pull direction: faces that are vertical, under-drafted or
    negative (undercut-facing)."""
    return await _call("draft_analysis", pull_direction, min_draft_deg)


@mcp.tool()
async def thickness_analysis(min_thickness_mm: float) -> dict:
    """Wall thickness by rays from points over every face, straight through the material: the thinnest wall,
    and each face thinner than min_thickness_mm with where. check_printability adds overhangs and islands."""
    return await _call("thickness_analysis", min_thickness_mm)


@mcp.tool()
async def simulation_status() -> dict:
    """Whether SOLIDWORKS Simulation (FEA) can be driven here, and what to switch on if not."""
    return await _call("simulation_status")

# --- batch 3: assembly ---------------------------------------------------------------------------------


@mcp.tool()
async def pattern_components(component: str, count: int, step_mm: list[float] | None = None,
                             axis: str | None = None, axis_point_mm: list[float] = [0, 0, 0],
                             angle_step_deg: float = 0.0) -> dict:
    """Copies of a component in the active assembly (count includes the original): linear with step_mm
    [dx, dy, dz] per copy, or circular about assembly axis 'x'/'y'/'z' through axis_point_mm, angle_step_deg
    apart. Copies are fixed, independent instances."""
    return await _call("pattern_components", component, count, step_mm, axis, axis_point_mm, angle_step_deg)


@mcp.tool()
async def mirror_component(component: str, plane: str = "right", opposite_hand: bool = False,
                           suffix: str = "_mirror") -> dict:
    """Mirror a component about an assembly plane (front/top/right or a plane name). opposite_hand=True
    makes a true left-hand part file '<name><suffix>.sldprt' (wings, tails, anything cambered or swept),
    with the original's material copied; False re-places the same part (symmetric parts only)."""
    return await _call("mirror_component", component, plane, opposite_hand, suffix)


@mcp.tool()
async def explode(steps: list[dict], name: str = "Exploded", replace: bool = True) -> dict:
    """Exploded view of the active assembly. steps: [{"components": ["plate-1"], "direction": "x"|"-y"|...,
    "distance_mm": 50}, ...] in assembly axes; every step is checked (only its parts move, by that vector).
    replace=True deletes the configuration's old exploded view first."""
    return await _call("explode", steps, name, replace)


@mcp.tool()
async def mass_report(mac: dict | None = None) -> dict:
    """Weight and balance of the active assembly or part: each component's mass and CG (assembly axes),
    total mass, CG, inertia about the CG. mac {"le_x_mm", "mac_mm", "axis": "x"} adds CG as % MAC."""
    return await _call("mass_report", mac)


@mcp.tool()
async def pack_and_go(folder: str, prefix: str = "", suffix: str = "") -> dict:
    """Copy the active saved assembly/part and every referenced file (plus same-named drawings) into one
    folder, renamed with prefix/suffix, with the copies referencing each other."""
    return await _call("pack_and_go", folder, prefix, suffix)


# --- batch 3: weldments --------------------------------------------------------------------------------


@mcp.tool()
async def make_weldment_profile(kind: str, size_mm: list[float], name: str | None = None) -> dict:
    """Create a weldment profile file (.sldlfp) for add_structural_member. kind/size_mm: round_tube [OD,
    wall], square_tube [side, wall], rect_tube [w, h, wall], round_bar [D], flat_bar [w, t], angle [w, h, t]."""
    return await _call("make_weldment_profile", kind, size_mm, name)


@mcp.tool()
async def add_structural_member(sketch: str, profile: str, name: str | None = None) -> dict:
    """Weldment members (tubes, angles...) along every segment of a sketch (2D or add_3d_sketch polyline),
    mitred at corners. profile: path returned by make_weldment_profile."""
    return await _call("add_structural_member", sketch, profile, name)


@mcp.tool()
async def add_end_caps(thickness_mm: float, inset_mm: float = 0.0, name: str = "EndCaps") -> dict:
    """Cap every open tube end of the weldment with a plate of this thickness."""
    return await _call("add_end_caps", thickness_mm, inset_mm, name)


@mcp.tool()
async def cut_list(path: str | None = None) -> dict:
    """Weldment cut list: groups of identical members with quantity and length; optional CSV path."""
    return await _call("cut_list", path)


# --- batch 3: drawing items ----------------------------------------------------------------------------
# Edges are picked by view + model_point_mm (a point ON the edge in part mm) or at_mm (sheet mm).


@mcp.tool()
async def add_auxiliary_view(x_mm: float, y_mm: float, view: str | None = None,
                             model_point_mm: list[float] | None = None, at_mm: list[float] | None = None,
                             label: str = "C") -> dict:
    """View square-on to an inclined straight edge (picked by view + model_point_mm), placed at (x, y) sheet mm."""
    return await _call("add_auxiliary_view", x_mm, y_mm, view, model_point_mm, at_mm, label)


@mcp.tool()
async def crop_view(view: str, corner1_mm: list[float], corner2_mm: list[float], in_model: bool = True) -> dict:
    """Crop a drawing view to a rectangle; corners are part points in mm (default) or sheet mm (in_model=False)."""
    return await _call("crop_view", view, corner1_mm, corner2_mm, in_model)


@mcp.tool()
async def add_datum(label: str, view: str | None = None, model_point_mm: list[float] | None = None,
                    at_mm: list[float] | None = None, x_mm: float | None = None, y_mm: float | None = None) -> dict:
    """Datum feature symbol (A, B, C...) on an edge; x/y (sheet mm) move the symbol."""
    return await _call("add_datum", label, view, model_point_mm, at_mm, x_mm, y_mm)


@mcp.tool()
async def add_gtol(characteristic: str, tolerance_mm: float, x_mm: float, y_mm: float,
                   datums: list[str] | None = None, diameter: bool = False, view: str | None = None,
                   model_point_mm: list[float] | None = None, at_mm: list[float] | None = None) -> dict:
    """Geometric tolerance frame at (x, y) sheet mm, with a leader to an edge if one is picked.
    characteristic: position, flatness, perpendicularity, parallelism, concentricity, circularity,
    cylindricity, straightness, angularity, profile_surface, profile_line, runout, total_runout, symmetry."""
    return await _call("add_gtol", characteristic, tolerance_mm, x_mm, y_mm, datums, diameter, view,
                       model_point_mm, at_mm)


@mcp.tool()
async def add_surface_finish(roughness: str, view: str | None = None, model_point_mm: list[float] | None = None,
                             at_mm: list[float] | None = None, machining_required: bool = True) -> dict:
    """Surface finish symbol (e.g. 'Ra 1.6') on an edge."""
    return await _call("add_surface_finish", roughness, view, model_point_mm, at_mm, machining_required)


@mcp.tool()
async def add_hole_callout(x_mm: float, y_mm: float, view: str | None = None,
                           model_point_mm: list[float] | None = None, at_mm: list[float] | None = None) -> dict:
    """Hole callout (diameter, depth/THRU) for the hole whose circular edge is picked, placed at (x, y) sheet mm."""
    return await _call("add_hole_callout", x_mm, y_mm, view, model_point_mm, at_mm)


@mcp.tool()
async def add_revision_table(revisions: list[dict], x_mm: float | None = None, y_mm: float | None = None) -> dict:
    """Revision table (top right by default) with rows [{"rev": "A", "description": "...", "date": "...",
    "approved": "..."}]; date defaults to today."""
    return await _call("add_revision_table", revisions, x_mm, y_mm)


# --- batch 3: aero analysis ----------------------------------------------------------------------------


@mcp.tool()
async def mac(root_chord_mm: float, tip_chord_mm: float, semi_span_mm: float, sweep_le_deg: float = 0.0,
              dihedral_deg: float = 0.0) -> dict:
    """Mean aerodynamic chord of a trapezoidal wing panel: length, spanwise station, LE and quarter-chord x,
    taper, wing area (both sides), aspect ratio. Pure calculation."""
    return await _call("mac", root_chord_mm, tip_chord_mm, semi_span_mm, sweep_le_deg, dihedral_deg)


@mcp.tool()
async def wetted_area() -> dict:
    """Outside surface area of the active part (all bodies) or of every part in the active assembly."""
    return await _call("wetted_area")


@mcp.tool()
async def area_distribution(axis: str = "x", stations: int = 21, start_mm: float | None = None,
                            end_mm: float | None = None) -> dict:
    """Cross-section area of the active part's solids at stations along an axis (area-rule / fuselage
    area plot), with the peak. Adds nothing to the part."""
    return await _call("area_distribution", axis, stations, start_mm, end_mm)


# --- batch 4 -------------------------------------------------------------------------------------------


@mcp.tool()
async def add_gusset(face1_point_mm: list[float], face2_point_mm: list[float], leg1_mm: float, leg2_mm: float,
                     thickness_mm: float, triangle: bool = True, location: str = "center",
                     chamfer_mm: float = 0.0, name: str = "Gusset") -> dict:
    """Weldment gusset between two planar faces of members meeting at a corner (points on each face, mm).
    location start/center/end along the joint; triangle=False gives a clipped (polygon) gusset."""
    return await _call("add_gusset", face1_point_mm, face2_point_mm, leg1_mm, leg2_mm, thickness_mm, triangle,
                       location, chamfer_mm, name)


@mcp.tool()
async def add_break(view: str, orientation: str, from_mm: float, to_mm: float, gap_mm: float = 10.0,
                    style: str = "zigzag") -> dict:
    """Broken view: hide the middle of a long view between two part coordinates (x for 'vertical' break
    lines, y for 'horizontal'). Dimensions keep their true values. style straight/zigzag/curve/small_zigzag/jagged."""
    return await _call("add_break", view, orientation, from_mm, to_mm, gap_mm, style)


@mcp.tool()
async def add_ordinate_dimensions(view: str, model_points_mm: list[list[float]], direction: str = "horizontal",
                                  at_mm: list[float] | None = None) -> dict:
    """Ordinate (baseline) dimensions: first point (on an edge/vertex, part mm) is zero, the rest are measured
    from it; points on hole edges dimension the hole centres. direction horizontal (x) or vertical (y)."""
    return await _call("add_ordinate_dimensions", view, model_points_mm, direction, at_mm)


@mcp.tool()
async def add_balloons(view: str, layout: str = "square") -> dict:
    """Auto balloons (BOM item numbers) on one assembly drawing view; layout square/circle/top/bottom/left/right."""
    return await _call("add_balloons", view, layout)


@mcp.tool()
async def fill_title_block(values: dict) -> dict:
    """Fill title block properties: description, part_number, material, finish, weight, title (stored on the
    part/assembly) and drawn_by, drawn_date, checked_by, checked_date, approved_by, approved_date, company,
    revision (stored on the drawing). Warns if the sheet has no title block."""
    return await _call("fill_title_block", values)


@mcp.tool()
async def atmosphere(altitude_m: float = 0.0, delta_t_k: float = 0.0) -> dict:
    """ISA standard atmosphere (to 20 km): temperature, pressure, density, speed of sound, viscosity."""
    return await _call("atmosphere", altitude_m, delta_t_k)


@mcp.tool()
async def flight_performance(mass_kg: float, wing_area_m2: float, speed_ms: float, altitude_m: float = 0.0,
                             cl_max: float = 1.4, cd0: float = 0.03, aspect_ratio: float | None = None,
                             oswald_e: float = 0.8, mac_m: float | None = None,
                             propulsive_eff: float = 0.7) -> dict:
    """Level-flight sizing: CL needed, stall speed, wing loading, Mach; with aspect_ratio also drag
    (CD0 + CL^2/(pi e AR)), L/D, power, best L/D and its speed; with mac_m the Reynolds number.
    Get wing area / MAC / AR from the mac tool or add_wing."""
    return await _call("flight_performance", mass_kg, wing_area_m2, speed_ms, altitude_m, cl_max, cd0,
                       aspect_ratio, oswald_e, mac_m, propulsive_eff)


@mcp.tool()
async def tail_volumes(wing_area_m2: float, mac_m: float, span_m: float, h_tail_area_m2: float,
                       h_tail_arm_m: float, v_tail_area_m2: float, v_tail_arm_m: float) -> dict:
    """Horizontal and vertical tail volume coefficients (VH, VV) checked against typical ranges."""
    return await _call("tail_volumes", wing_area_m2, mac_m, span_m, h_tail_area_m2, h_tail_arm_m,
                       v_tail_area_m2, v_tail_arm_m)


@mcp.tool()
async def add_fuselage(stations: list[dict], name: str = "Fuselage", surface: bool = False) -> dict:
    """Loft a fuselage/nacelle along +X through cross-sections: [{"x_mm", "width_mm" (along Z),
    "height_mm" (along Y), "y_mm", "z_mm" (centre), "exponent": 2 ellipse .. 4 boxy}, ...]. Add a pointed
    nose/tail with add_nose_cone matching the end section's radius."""
    return await _call("add_fuselage", stations, name, surface)


@mcp.tool()
async def add_nose_cone(shape: str, length_mm: float, radius_mm: float, x_mm: float = 0.0, y_mm: float = 0.0,
                        z_mm: float = 0.0, tail: bool = False, param: float = 0.5,
                        name: str = "NoseCone") -> dict:
    """Solid nose cone (or tail cone with tail=True) about an axis along X, tip at x_mm, base at x_mm+length.
    shape: conical, tangent_ogive, elliptical, parabolic (param K'), power (param n), von_karman, lv_haack.
    Returns expected_volume_mm3 of the cone alone."""
    return await _call("add_nose_cone", shape, length_mm, radius_mm, x_mm, y_mm, z_mm, tail, param, name)


# --- mates --------------------------------------------------------------------

@mcp.tool()
async def add_mate(comp_a: str, entity_a: str, comp_b: str, entity_b: str, mate_type: str = "coincident",
                   distance_mm: float = 0.0, angle_deg: float = 0.0, flip: bool = False,
                   alignment: str = "closest", lock_rotation: bool = False) -> dict:
    """Standard mate between any two entities. mate_type: coincident, concentric, parallel, perpendicular,
    tangent, distance (distance_mm), angle (angle_deg), lock. entity: a face '+x', '-z:inner', '#5'
    (list_faces index) or '@x,y,z' (point on it, mm, in the component's own coordinates); 'edge@x,y,z';
    'vertex@x,y,z'; 'front'/'top'/'right'; 'plane:Name'; 'axis:Name'; 'origin'. comp 'assembly' means the
    assembly's own planes, axes and origin. alignment: closest, aligned, anti_aligned. flip puts a distance
    or angle on the other side; lock_rotation is for concentric. The result is measured back; a mate that does
    not hold or contradicts others is undone. A distance or angle returns its `dimension` for set_dimension
    and check_motion."""
    return await _call("mate_entities", mate_type, comp_a, entity_a, comp_b, entity_b, distance_mm, angle_deg,
                       alignment, flip, lock_rotation)


@mcp.tool()
async def add_limit_mate(kind: str, comp_a: str, entity_a: str, comp_b: str, entity_b: str, minimum: float,
                         maximum: float, value: float | None = None, alignment: str = "closest",
                         flip: bool = False) -> dict:
    """Distance (mm) or angle (deg) mate that may move between minimum and maximum: slides, flaps, landing
    gear stops. kind: 'distance' or 'angle'; value is where it starts. Entities as in add_mate."""
    return await _call("add_limit_mate", kind, comp_a, entity_a, comp_b, entity_b, minimum, maximum, value,
                       alignment, flip)


@mcp.tool()
async def add_width_mate(width_component: str, width_faces: list[str], tab_component: str, tab_faces: list[str],
                         option: str = "centered", value: float = 0.0, flip: bool = False) -> dict:
    """Hold a tab between the two faces of a groove. width_faces: the 2 groove faces; tab_faces: the 2 tab
    faces or one cylinder. option: centered, free, dimension (value mm) or percent (value 0..100)."""
    return await _call("add_width_mate", width_component, width_faces, tab_component, tab_faces, option, value, flip)


@mcp.tool()
async def add_symmetric_mate(comp_a: str, entity_a: str, comp_b: str, entity_b: str, plane: str = "right",
                             plane_component: str = "assembly", alignment: str = "closest") -> dict:
    """Keep two entities mirrored about a plane ('front'/'top'/'right', 'plane:Name' or a flat face of
    plane_component)."""
    return await _call("add_symmetric_mate", comp_a, entity_a, comp_b, entity_b, plane, plane_component, alignment)


@mcp.tool()
async def add_profile_center_mate(comp_a: str, entity_a: str, comp_b: str, entity_b: str, offset_mm: float = 0.0,
                                  flip: bool = False, lock_rotation: bool = False,
                                  alignment: str = "closest") -> dict:
    """Centre two flat rectangular or circular faces on each other and bring them together, offset_mm apart."""
    return await _call("add_profile_center_mate", comp_a, entity_a, comp_b, entity_b, offset_mm, flip,
                       lock_rotation, alignment)


@mcp.tool()
async def add_slot_mate(slot_component: str, slot_face: str, comp_b: str, entity_b: str, option: str = "free",
                        value: float = 0.0, flip: bool = False) -> dict:
    """Pin or bolt in a straight slot. slot_face: any wall of the slot; entity_b: the pin's cylinder.
    option: free (slides), centered, distance (value mm from the end) or percent (value along the slot)."""
    return await _call("add_slot_mate", slot_component, slot_face, comp_b, entity_b, option, value, flip)


@mcp.tool()
async def add_gear_mate(comp_a: str, entity_a: str, comp_b: str, entity_b: str, ratio_a: float = 1.0,
                        ratio_b: float = 1.0, reverse: bool = False) -> dict:
    """Tie two rotations: ratio_a : ratio_b are the pitch diameters or tooth counts. Entities are the
    cylinders (bores or shafts); mate each gear on its own axis first. reverse: both turn the same way."""
    return await _call("add_gear_mate", comp_a, entity_a, comp_b, entity_b, ratio_a, ratio_b, reverse)


@mcp.tool()
async def add_rack_pinion_mate(rack: str, rack_edge: str, pinion: str, pinion_face: str,
                               pitch_diameter_mm: float | None = None, travel_per_turn_mm: float | None = None,
                               reverse: bool = False) -> dict:
    """Pinion turns, rack slides. rack_edge: a straight edge along the travel ('edge@x,y,z'); pinion_face:
    its cylinder. Give pitch_diameter_mm or travel_per_turn_mm."""
    return await _call("add_rack_pinion_mate", rack, rack_edge, pinion, pinion_face, pitch_diameter_mm,
                       travel_per_turn_mm, reverse)


@mcp.tool()
async def add_screw_mate(comp_a: str, entity_a: str, comp_b: str, entity_b: str, pitch_mm: float,
                         reverse: bool = False, alignment: str = "closest") -> dict:
    """Leadscrew or bolt: one turn moves the other part pitch_mm along the axis. Entities are the two
    cylinders; the mate makes them concentric itself."""
    return await _call("add_screw_mate", comp_a, entity_a, comp_b, entity_b, pitch_mm, reverse, alignment)


@mcp.tool()
async def add_linear_coupler_mate(comp_a: str, entity_a: str, comp_b: str, entity_b: str, ratio_a: float = 1.0,
                                  ratio_b: float = 1.0, reverse: bool = False) -> dict:
    """Tie two slides together: a moves ratio_a while b moves ratio_b. Entities are flat faces square to
    each part's travel."""
    return await _call("add_linear_coupler_mate", comp_a, entity_a, comp_b, entity_b, ratio_a, ratio_b, reverse)


@mcp.tool()
async def add_hinge_mate(comp_a: str, axis_face_a: str, stop_face_a: str, comp_b: str, axis_face_b: str,
                         stop_face_b: str, angle_face_a: str | None = None, angle_face_b: str | None = None,
                         angle_deg: float | None = None, min_deg: float | None = None,
                         max_deg: float | None = None) -> dict:
    """Hinge in one mate: axis faces (cylinders) concentric, stop faces (flats) touching, one turn left.
    angle_face_a/b (flats) with min_deg/max_deg add stops, as a limit angle mate beside the hinge (control
    surfaces, doors); angle_deg is where it starts, set_dimension on the returned `dimension` turns it."""
    return await _call("add_hinge_mate", comp_a, axis_face_a, stop_face_a, comp_b, axis_face_b, stop_face_b,
                       angle_face_a, angle_face_b, angle_deg, min_deg, max_deg)


@mcp.tool()
async def add_universal_joint_mate(comp_a: str, shaft_face_a: str, comp_b: str, shaft_face_b: str) -> dict:
    """Universal (Cardan) joint: turning one shaft turns the other, at an angle. Faces are the shaft cylinders."""
    return await _call("add_universal_joint_mate", comp_a, shaft_face_a, comp_b, shaft_face_b)


@mcp.tool()
async def add_cam_mate(cam: str, cam_face: str, follower: str, follower_entity: str,
                       alignment: str = "closest") -> dict:
    """Follower riding on a cam. cam_face: ONE face of the closed, tangent track (SolidWorks finds the
    rest); follower_entity: its flat or cylindrical face, or 'vertex@x,y,z'."""
    return await _call("add_cam_mate", cam, cam_face, follower, follower_entity, alignment)


@mcp.tool()
async def list_mates(component: str | None = None) -> dict:
    """Every mate (or one component's): name, type, components, value, limits, suppressed, error."""
    return await _call("list_mates", component)


@mcp.tool()
async def edit_mate(name: str, distance_mm: float | None = None, angle_deg: float | None = None,
                    minimum: float | None = None, maximum: float | None = None, alignment: str | None = None,
                    flip: bool | None = None, lock_rotation: bool | None = None) -> dict:
    """Change a mate in place: value, limits, alignment, side or rotation lock. What is left out stays."""
    return await _call("edit_mate", name, distance_mm, angle_deg, minimum, maximum, alignment, flip, lock_rotation)


@mcp.tool()
async def fix_component(component: str, fixed: bool = True) -> dict:
    """Fix a component where it stands, or float it (fixed=False) so that mates can move it."""
    return await _call("fix_component", component, fixed)


@mcp.tool()
async def component_freedom() -> dict:
    """Which components are fixed, fully defined or still free to move, which move between a limit mate's
    stops, and any mate in error."""
    return await _call("component_freedom")


# --- surface modelling ----------------------------------------------------------

@mcp.tool()
async def inspect_surface(body: str | None = None, samples: int = 9) -> dict:
    """Faces and edges of a surface or solid body with a point on each (use them as face/edge picks), the
    open edges, and the tightest radius of curvature (compare with a thicken or offset distance)."""
    return await _call("inspect_surface", body, samples)


@mcp.tool()
async def trim_surface(tool: str | list[str], keep_points_mm: list | None = None,
                       remove_points_mm: list | None = None, name: str = "SurfaceTrim") -> dict:
    """Trim surfaces with a plane ('front', 'Plane1'), a sketch or a surface body; a LIST of surface bodies
    trims them against each other. Name the pieces to keep OR to remove by points [x, y, z] on them."""
    return await _call("trim_surface", tool, keep_points_mm, remove_points_mm, name)


@mcp.tool()
async def untrim_surface(face_point_mm: list | None = None, edges_mm: list | None = None, boundary: str = "all",
                         extend_mm: float = 0.0, merge: bool = True, name: str = "SurfaceUntrim") -> dict:
    """Restore a surface's natural boundary or close holes in it. Give a point on the face, or points on
    edges. boundary: all, internal (holes only) or external."""
    return await _call("untrim_surface", face_point_mm, edges_mm, boundary, extend_mm, merge, name)


@mcp.tool()
async def add_boundary_surface(direction1: list[str], direction2: list[str] | None = None,
                               name: str = "Boundary") -> dict:
    """Boundary surface through sketches or curves (names, in order) in one or two directions. In two
    directions the curves must cross: fairings, cowls, wing-body blends."""
    return await _call("add_boundary_surface", direction1, direction2, name)


@mcp.tool()
async def add_ruled_surface(edges_mm: list, distance_mm: float, kind: str = "normal", direction: str | None = None,
                            angle_deg: float = 0.0, flip: bool = False, other_face: bool = False,
                            knit: bool = True, name: str = "RuledSurface") -> dict:
    """Strip off edges (points on them): lips, flanges, draft and parting surfaces. kind: tangent, normal,
    tapered (direction + angle_deg), perpendicular or sweep (direction). direction is a plane or axis name;
    other_face measures from the edge's second face."""
    return await _call("add_ruled_surface", edges_mm, distance_mm, kind, direction, angle_deg, flip, other_face,
                       knit, name)


@mcp.tool()
async def add_mid_surface(position: float = 0.5, knit: bool = True, name: str = "MidSurface") -> dict:
    """Sheet between the parallel face pairs of a thin solid (position 0..1 through the wall), for shell FEA."""
    return await _call("add_mid_surface", position, knit, name)


@mcp.tool()
async def copy_faces(faces_mm: list, offset_mm: float = 0.0, name: str = "FaceCopy") -> dict:
    """Copy faces (points on them) off a solid or surface as a new surface body, in place or offset."""
    return await _call("copy_faces", faces_mm, offset_mm, name)


@mcp.tool()
async def flatten_surface(face_mm: list, anchor_vertex_mm: list | None = None, accuracy: int = 3,
                          name: str = "SurfaceFlatten") -> dict:
    """Flat pattern of a curved face (point on it): skins, gores, fabric and composite plies. Returns the
    area change, which shows how much the material must stretch."""
    return await _call("flatten_surface", face_mm, anchor_vertex_mm, accuracy, name)


@mcp.tool()
async def cut_with_surface(tool: str, flip: bool = False, name: str = "SurfaceCut") -> dict:
    """Cut the solid with a surface body or plane that passes right through it; flip keeps the other side."""
    return await _call("cut_with_surface", tool, flip, name)


@mcp.tool()
async def thicken_cut(thickness_mm: float, body: str | None = None, side: str = "both",
                      name: str = "ThickenCut") -> dict:
    """Cut a slot shaped like a surface body, thickness_mm wide, out of the solid."""
    return await _call("thicken_cut", thickness_mm, body, side, name)


@mcp.tool()
async def replace_face(faces_mm: list, surface_body: str, name: str = "ReplaceFace") -> dict:
    """Replace faces of a solid (points on them) by a surface body; the neighbouring faces extend to it."""
    return await _call("replace_face", faces_mm, surface_body, name)


@mcp.tool()
async def fillet_surface(radius_mm: float, edges_mm: list | None = None, face1_mm: list | None = None,
                         face2_mm: list | None = None, curvature_continuous: bool = False,
                         name: str = "SurfaceFillet") -> dict:
    """Fillet edges inside a knitted surface (edges_mm), or blend two faces, also of separate bodies
    (face1_mm + face2_mm). curvature_continuous gives a C2 blend."""
    return await _call("fillet_surface", radius_mm, edges_mm, face1_mm, face2_mm, curvature_continuous, name)


@mcp.tool()
async def move_copy_body(bodies: list[str], translate_mm: list[float] | None = None,
                         rotate_deg: list[float] | None = None, about_mm: list[float] = [0, 0, 0],
                         copies: int = 0, name: str = "BodyMove") -> dict:
    """Move or turn bodies in a part: translate_mm [x, y, z] or rotate_deg [x, y, z] about the point
    about_mm. copies > 0 keeps the original and adds that many."""
    return await _call("move_copy_body", bodies, translate_mm, rotate_deg, about_mm, copies, name)


@mcp.tool()
async def delete_body(bodies: list[str], keep: bool = False, name: str = "BodyDelete") -> dict:
    """Remove solid or surface bodies, or with keep=True everything except them."""
    return await _call("delete_body", bodies, keep, name)


@mcp.tool()
async def split_faces(sketch: str, faces_mm: list, both_directions: bool = True, flip: bool = False,
                      name: str = "SplitLine") -> dict:
    """Split line: divide faces along a sketch projected on them (hinge lines, paint edges, load patches)."""
    return await _call("split_faces", sketch, faces_mm, both_directions, flip, name)


@mcp.tool()
async def project_curve(sketch: str, faces_mm: list, reverse: bool | None = None,
                        name: str = "ProjectedCurve") -> dict:
    """Project a sketch on faces as a 3D curve; both directions are tried unless reverse is given."""
    return await _call("project_curve", sketch, faces_mm, reverse, name)


@mcp.tool()
async def add_composite_curve(curves: list[str], edges_mm: list | None = None, name: str = "CompositeCurve") -> dict:
    """Join sketches, curves and edges that meet end to end into one path or guide curve."""
    return await _call("add_composite_curve", curves, edges_mm, name)


# --- materials and appearances ----------------------------------------------------

@mcp.tool()
async def list_materials(search: str = "", category: str = "", minimum: dict | None = None,
                         maximum: dict | None = None, sort_by: str | None = None, descending: bool = True,
                         limit: int = 25) -> dict:
    """Search and rank the materials SolidWorks has (and those made with create_material). minimum/maximum:
    {property: limit}, sort_by a property: density_kg_m3, youngs_gpa, poisson, shear_gpa, tensile_mpa,
    compressive_mpa, yield_mpa, expansion_per_k, conductivity_w_mk, specific_heat_j_kgk,
    specific_strength_kn_m_kg (yield/density), specific_stiffness_mn_m_kg (E/density)."""
    return await _call("list_materials", search, category, minimum, maximum, sort_by, descending, limit)


@mcp.tool()
async def material_info(name: str) -> dict:
    """All properties of one material, its database and its default appearance."""
    return await _call("material_info", name)


@mcp.tool()
async def create_material(name: str, properties: dict, category: str = "Custom", based_on: str | None = None,
                          overwrite: bool = False) -> dict:
    """Add a material (composite laminate, foam, printed plastic) to this server's own database; SolidWorks'
    databases stay as they are. properties as in list_materials, density_kg_m3 required; based_on copies
    the rest from an existing material. Use datasheet or test values; do not invent them."""
    return await _call("create_material", name, properties, category, based_on, overwrite)


@mcp.tool()
async def set_material(name: str, bodies: list[str] | None = None, components: list[str] | None = None,
                       configurations: list[str] | None = None, database: str | None = None,
                       density_kg_m3: float | None = None) -> dict:
    """Put a material on the active part, or only on some of its solid bodies; in an assembly on components
    ('bracket-2', 'bracket' or 'all'; this changes the part file, so every instance of it).
    configurations limits it to those. density_kg_m3 makes a material by this name on the spot that carries
    only its density (TPU at 1210). Returns mass and density before and after."""
    return await _call("apply_material", name, bodies, components, configurations, database, density_kg_m3)


@mcp.tool()
async def get_materials() -> dict:
    """Material, density and mass of the active part and its bodies, or of every part in the assembly, and
    which parts have none (SolidWorks then counts them as 1000 kg/m3)."""
    return await _call("get_materials")


@mcp.tool()
async def remove_material(bodies: list[str] | None = None, components: list[str] | None = None) -> dict:
    """Take the material off the active part, off some of its bodies, or off components of the assembly."""
    return await _call("remove_material", bodies, components)


@mcp.tool()
async def list_appearances(search: str = "", limit: int = 40) -> dict:
    """Search the appearances SolidWorks ships: 'carbon', 'polished aluminum', 'clear glass', 'rubber'."""
    return await _call("list_appearances", search, limit)


@mcp.tool()
async def set_appearance(appearance: str | None = None, rgb: list[int] | None = None,
                         faces_mm: list | None = None, bodies: list[str] | None = None,
                         features: list[str] | None = None, components: list[str] | None = None,
                         transparency: float | None = None) -> dict:
    """Colour (rgb 0..255), finish (a list_appearances name; rgb tints it) and transparency (0..1) on faces
    (points on them), bodies, features or components; with none of them, the whole part. Looks only: the
    mass comes from set_material."""
    return await _call("apply_appearance", appearance, rgb, faces_mm, bodies, features, components, transparency)


@mcp.tool()
async def list_applied_appearances() -> dict:
    """The appearances on the active part or assembly: finish, colour, transparency, number of entities."""
    return await _call("list_applied_appearances")


@mcp.tool()
async def remove_appearances(faces_mm: list | None = None, bodies: list[str] | None = None,
                             features: list[str] | None = None, components: list[str] | None = None) -> dict:
    """Take the colour or finish off faces, bodies, features or components; what lies under it shows again."""
    return await _call("remove_appearances", faces_mm, bodies, features, components)


# --- the document, the guide, and solidworks-mcp's tools ---------------------------

@mcp.tool()
async def close_part(discard_changes: bool = False) -> dict:
    """Close the active part or assembly. One with unsaved changes stays open unless discard_changes=True:
    save_part / save_assembly first."""
    return await _call("close_document", discard_changes)


@mcp.tool()
async def modelling_guide(topic: str = "") -> dict:
    """How to work, by chapter: 'mates', 'surfaces', 'materials', 'recipes', 'dimensions', '3d printing',
    'reverse-engineering', 'conventions', 'limits'. Without a topic: the list of chapters."""
    return base_tools.chapter(topic)


@mcp.resource("solidworks://guide", name="guide", mime_type="text/markdown",
              description="The whole modelling guide; the modelling_guide tool gives it by chapter.")
def guide() -> str:
    return base_tools.guide_text()


BASE_TOOLS = base_tools.adopt(mcp, _session, _worker)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
