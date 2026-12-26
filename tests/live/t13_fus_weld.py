import json, math, os
from sw_aero_mcp.paths import PROFILE_DIR
from sw_aero_mcp.session import AeroSession
s = AeroSession()
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:520], flush=True); return r
run(s.new_part)
for sh in ("tangent_ogive", "von_karman"):
    r = run(s.add_nose_cone, sh, 120, 30, x_mm=0 if sh == "tangent_ogive" else 0, z_mm=0 if sh == "tangent_ogive" else 200, name=sh)
run(s.add_nose_cone, "conical", 90, 30, x_mm=400, tail=True, name="TailCone")
print("cone hand", math.pi * 30**2 * 90 / 3)
run(s.new_part)
st = [{"x_mm": 120, "width_mm": 60, "height_mm": 60}, {"x_mm": 300, "width_mm": 80, "height_mm": 100, "exponent": 3},
      {"x_mm": 600, "width_mm": 40, "height_mm": 50, "y_mm": 20}]
run(s.add_fuselage, st)
run(s.add_nose_cone, "elliptical", 120, 30, x_mm=0, name="Nose")
run(s.get_mass_properties)
# weldment: T frame
run(s.new_part)
run(s.add_3d_sketch, [[0,0,0],[400,0,0]], spline=False, name="Base")
run(s.add_structural_member, "Base", os.path.join(PROFILE_DIR, "square_tube_20x2.sldlfp"), name="BaseTube")
run(s.add_3d_sketch, [[200,0,0],[200,300,0]], spline=False, name="Upright")
run(s.add_structural_member, "Upright", os.path.join(PROFILE_DIR, "square_tube_20x2.sldlfp"), name="UpTube")
run(s.trim_members, [[200, 150, 10]], [[200, 0, 10]])
run(s.add_gusset, [[230, 10, 0]], [[210, 40, 0]], 40, 40, 3) if False else None
run(s.add_gusset, [230, 10, 0], [210, 40, 0], 40, 40, 3)
run(s.add_weld_bead, [[210, 40, 0]], [[230, 10, 0]], 3)
run(s.cut_list)
