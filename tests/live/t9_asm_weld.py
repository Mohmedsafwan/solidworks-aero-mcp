import json, os, tempfile
from sw_aero_mcp.session import AeroSession
from sw_aero_mcp.paths import PROFILE_DIR
from own import guard
s = guard(AeroSession()); D = os.path.join(tempfile.gettempdir(), "sw_aero_test", "b3"); os.makedirs(D, exist_ok=True)
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:600], flush=True); return r
# parts
import time; D = os.path.join(D, time.strftime("%H%M%S")); os.makedirs(D)
run(s.new_part); run(s.add_box, 100, 20, 10); run(s.set_material, "6061 Alloy"); run(s.save_part, os.path.join(D, "plate.sldprt"))
run(s.new_part); run(s.add_cylinder, 5, 40); run(s.save_part, os.path.join(D, "pin.sldprt"))
run(s.new_assembly); run(s.insert_component, os.path.join(D, "plate.sldprt"))
run(s.insert_component, os.path.join(D, "pin.sldprt"), 20, 10, 10)
run(s.pattern_components, "pin", 3, step_mm=[30, 0, 0])
run(s.pattern_components, "pin-1", 4, axis="y", axis_point_mm=[50, 0, 5], angle_step_deg=90)
run(s.mirror_component, "pin-1", "right")
run(s.mass_report, mac={"le_x_mm": 0, "mac_mm": 100})
run(s.save_assembly, os.path.join(D, "asm.sldasm"))
run(s.pack_and_go, os.path.join(D, "pack"), prefix="P_")
run(s.explode, [{"components": ["plate-1"], "direction": "-y", "distance_mm": 40}])
# weldment
for k, sz in (("square_tube", [20, 2]), ("round_tube", [16, 1.5]), ("angle", [25, 25, 3])):
    run(s.make_weldment_profile, k, sz)
run(s.new_part)
run(s.add_3d_sketch, [[0,0,0],[300,0,0],[300,200,0],[0,200,0],[0,0,0]], spline=False, name="Frame")
prof = os.path.join(PROFILE_DIR, "square_tube_20x2.sldlfp")
run(s.add_structural_member, "Frame", prof)
run(s.add_end_caps, 2)
run(s.cut_list, os.path.join(D, "cutlist.csv"))
run(s.get_mass_properties)
