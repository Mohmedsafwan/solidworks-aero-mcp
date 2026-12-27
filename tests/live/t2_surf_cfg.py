import json, os
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
OUT = os.path.join(os.environ["TEMP"], "sw_aero_test"); os.makedirs(OUT, exist_ok=True)
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps({k: v for k, v in r.items() if k != "coordinates"}, default=str)[:700]); return r
# surfaces
run(s.new_part)
w = run(s.add_wing, "0012", 150, 300, tip_chord_mm=100, surface=True, name="Skin")
run(s.list_surface_bodies)
run(s.add_planar_surface, "Skin_root", name="RootCap")
run(s.add_planar_surface, "Skin_tip", name="TipCap")
k = run(s.knit_surfaces, try_solid=True)
# skin thicken on fresh part
run(s.new_part)
run(s.add_wing, "2412", 150, 300, surface=True, name="Skin")
run(s.offset_surface, 2.0)
run(s.thicken_surface, 0.5, body="Skin", side="outside", merge=False)
run(s.delete_feature, "Thicken") if False else None
run(s.thicken_surface, 0.1, body="OffsetSurface", side="inside", merge=False)
# closed TE section
run(s.new_part)
a = run(s.add_airfoil_sketch, "0012", 100, closed_te=True, name="SharpTE")
b = run(s.add_airfoil_sketch, "0012", 80, z_mm=100, closed_te=True, name="SharpTE2")
run(s.loft_sections, ["SharpTE", "SharpTE2"])
# configurations + props on solid wing
run(s.new_part)
run(s.add_wing, "2412", 200, 500, tip_chord_mm=100, name="Wing")
run(s.list_configurations)
run(s.make_variants, [{"name": "Default"}, {"name": "LongSpan", "description": "600 mm", "dimensions": {"D1@Plane1": 600}, "properties": {"PartNo": "WG-600"}}])
run(s.set_custom_properties, {"PartNo": "WG-500", "Description": "Wing panel"})
run(s.get_custom_properties)
run(s.get_custom_properties, "LongSpan")
run(s.save_part, os.path.join(OUT, "wing.sldprt"))
