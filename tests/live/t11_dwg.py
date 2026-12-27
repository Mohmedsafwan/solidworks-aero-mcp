import json, os, tempfile, time
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession()); D = os.path.join(tempfile.gettempdir(), "sw_aero_test", "b3", "d" + time.strftime("%H%M%S")); os.makedirs(D)
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:600], flush=True); return r
run(s.new_part)
run(s.add_extruded_profile, [[0,0],[100,0],[100,30],[70,60],[0,60]], 10)   # 45deg chamfer corner
run(s.add_hole, 12, 30, 30)
run(s.save_part, os.path.join(D, "bracket.sldprt"))
r = run(s.new_drawing, os.path.join(D, "bracket.sldprt"))
v = run(s.list_drawing_views)
front = [x["name"] for x in v["views"] if x["type"] == 7 or "Front" in x["name"] or "Drawing View1" == x["name"]]
print("views", [(x["name"], x["type"], x["outline_mm"]) for x in v["views"]])
fv = v["views"][0]["name"]
run(s.add_auxiliary_view, 300, 120, view=fv, model_point_mm=[85, 45, 10])
run(s.add_datum, "A", view=fv, model_point_mm=[50, 0, 10])
run(s.add_gtol, "position", 0.1, 110, 170, datums=["A"], diameter=True, view=fv, model_point_mm=[36, 30, 10])
run(s.add_surface_finish, "Ra 1.6", view=fv, model_point_mm=[0, 30, 10])
run(s.add_hole_callout, 60, 165, view=fv, model_point_mm=[36, 30, 10])
run(s.add_revision_table, [{"rev": "A", "description": "First issue"}, {"rev": "B", "description": "Hole moved"}])
run(s.crop_view, fv, [0, 0, 10], [55, 60, 10])
run(s.save_drawing, os.path.join(D, "bracket.pdf"))
run(s.save_drawing, os.path.join(D, "bracket.slddrw"))
