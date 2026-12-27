import json, sys
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
def run(fn, *a, **k):
    try:
        r = s.run_guarded(fn, *a, **k)
    except Exception as e:
        r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    r = {k: v for k, v in r.items() if k != "coordinates"}
    print(fn.__name__, json.dumps(r, default=str)[:900]); return r
run(s.new_part)
w = run(s.add_wing, "2412", 200, 500, tip_airfoil="0012", tip_chord_mm=100, sweep_le_deg=10, tip_twist_deg=-3)
if w.get("ok"):
    print("volume", w["mass_properties"]["volume_mm3"], "expected", w["expected_volume_mm3"])
