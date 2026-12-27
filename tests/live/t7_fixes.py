import json
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:500], flush=True); return r
run(s.new_part); run(s.add_box, 60, 40, 20); run(s.add_shell, 3, "+z") if hasattr(s, "add_shell") else None
run(s.thickness_analysis, 4.0)
run(s.new_part); run(s.add_box, 60, 40, 5)
h = run(s.add_hole, 6, 8, 20)
run(s.add_3d_sketch, [[8, 20, 5], [30, 10, 5], [52, 20, 5]], name="Curve")
run(s.add_curve_driven_pattern, h.get("feature", "Hole"), "Curve", 4)
run(s.new_part); run(s.add_airfoil_sketch, "0012", 100, name="Sec"); run(s.section_properties, sketch="Sec")
run(s.new_part); run(s.add_wing, "0012", 100, 200, surface=True, name="Skin")
run(s.add_profile_sketch, [{"points": [[-150, -20], [-50, -20], [-50, 20], [-150, 20]], "closed": True}], plane="right", offset_mm=50, name="Cutter")
run(s.trim_surface, "Cutter", keep_point_mm=[50, 6, 20])
