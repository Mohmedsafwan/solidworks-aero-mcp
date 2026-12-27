import json
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:700], flush=True); return r
print("mac", s.mac(300, 150, 1000, 20, 5))
run(s.new_part); w = run(s.add_wing, "0012", 100, 200)
run(s.area_distribution, "z", 5)
run(s.wetted_area)
run(s.mass_report, mac={"le_x_mm": 0, "mac_mm": 100})
run(s.new_part); run(s.add_cylinder, 20, 100)
run(s.area_distribution, "y", 4)
run(s.wetted_area)
