import json, os
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:420], flush=True); return r
# surfaces
run(s.new_part)
run(s.add_revolved_surface, [[0, 0], [20, 15], [30, 40], [32, 80]], 360, name="Nose")   # nose cone
run(s.extend_surface, 10.0)
run(s.add_fill_surface)
run(s.knit_surfaces)
run(s.new_part)
p = run(s.add_profile_sketch, [{"points": [[0, 0], [20, 10], [40, 0]], "kind": "spline"}], name="Prof")
run(s.add_extruded_surface, "Prof", 50.0)
path = run(s.add_3d_sketch, [[0, 0, 0], [0, 30, 60], [0, 80, 100]], name="Path")
run(s.new_part)
run(s.add_profile_sketch, [{"points": [[-10, 0], [0, 8], [10, 0]], "kind": "spline"}], plane="top", name="Prof2")
run(s.add_3d_sketch, [[0, 0, 0], [0, 40, 10], [0, 100, 0]], name="Path2")
run(s.add_swept_surface, "Prof2", "Path2")
run(s.new_part)
run(s.add_wing, "0012", 100, 200, surface=True, name="Skin")
run(s.add_profile_sketch, [{"points": [[-10, -20], [120, -20], [120, 20], [-10, 20]], "closed": True}], plane="right", offset_mm=0, name="Cutter")
run(s.trim_surface, "Cutter")
# reference geometry
run(s.new_part)
run(s.add_box, 60, 40, 20)
run(s.add_axis, [0, 0, 0], [60, 40, 20], name="Diag")
run(s.add_reference_point, [30, 20, 25], name="CG_target")
run(s.add_coordinate_system, [10, 10, 20], [1, 0, 0], [0, 1, 0], name="AircraftFrame")
run(s.add_helix, 20, 5, 4, plane="top", offset_mm=20, center_mm=[30, -20], name="Spring")
run(s.add_hole, 6, [10, 10]) if hasattr(s, "add_hole") else None
run(s.add_3d_sketch, [[5, 35, 20], [30, 25, 20], [55, 35, 20]], name="Curve")
run(s.list_features)
run(s.add_curve_driven_pattern, "Hole", "Curve", 4)
# analysis
run(s.draft_analysis, "+z", 1.0)
run(s.thickness_analysis, 25.0)
run(s.new_part)
run(s.add_airfoil_sketch, "0012", 100, name="Sec")
sp = run(s.section_properties, sketch="Sec")
run(s.bending_check, "Sec", 500, 200, "elliptical", yield_mpa=250, youngs_gpa=70)
run(s.add_box, 40, 10, 5)
run(s.list_faces)
run(s.section_properties, face="#0")
run(s.simulation_status)
