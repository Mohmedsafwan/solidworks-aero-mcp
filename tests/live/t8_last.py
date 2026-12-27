import json
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:500], flush=True); return r
run(s.new_part); run(s.add_airfoil_sketch, "0012", 100, name="Sec"); run(s.section_properties, sketch="Sec")
run(s.new_part); run(s.add_wing, "0012", 100, 200, surface=True, name="Skin")
run(s.add_profile_sketch, [{"points": [[-150, -20], [-50, -20], [-50, 20], [-150, 20]], "closed": True}], plane="right", offset_mm=50, name="Cutter")
run(s.trim_surface, "Cutter", keep_point_mm=[50, 6, 20])
