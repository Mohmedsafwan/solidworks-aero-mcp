import json, os
from sw_aero_mcp.session import AeroSession
from sw_aero_mcp.paths import PROFILE_DIR
from own import guard
s = guard(AeroSession()); P = os.path.join(PROFILE_DIR, "square_tube_20x2.sldlfp")
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:450], flush=True); return r
run(s.new_part)
run(s.add_3d_sketch, [[0,0,0],[400,0,0]], spline=False, name="Base"); run(s.add_structural_member, "Base", P)
run(s.add_3d_sketch, [[200,10,0],[200,300,0]], spline=False, name="Up"); run(s.add_structural_member, "Up", P)
v0 = s.run_guarded(s.get_mass_properties)["mass_properties"]["volume_mm3"]
r = run(s.add_gusset, [230, 10, 0], [210, 40, 0], 40, 40, 3)
if r.get("ok"): print("gusset volume", r["mass_properties"]["volume_mm3"] - v0, "triangle hand ~", 0.5*40*40*3)
