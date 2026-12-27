import json, os
from sw_aero_mcp.session import AeroSession
from sw_aero_mcp.paths import PROFILE_DIR
from own import guard
s = guard(AeroSession())
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:700], flush=True); return r
run(s.new_part)
run(s.add_3d_sketch, [[0,0,0],[300,0,0],[300,200,0],[0,200,0],[0,0,0]], spline=False, name="Frame")
run(s.add_structural_member, "Frame", os.path.join(PROFILE_DIR, "square_tube_20x2.sldlfp"))
run(s.add_3d_sketch, [[0,0,0],[0,0,150]], spline=False, name="Post")
run(s.add_structural_member, "Post", os.path.join(PROFILE_DIR, "round_tube_16x1.5.sldlfp"))
run(s.add_end_caps, 2)
run(s.cut_list)
run(s.get_mass_properties)
