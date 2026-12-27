import json, os, sys
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
OUT = os.path.join(os.environ["TEMP"], "sw_aero_test"); os.makedirs(OUT, exist_ok=True)
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:450], flush=True); return r
run(s.new_part)
# L-bracket open profile, 2 mm, r 2, depth 40
r = run(s.add_base_flange, [[0, 50], [0, 0], [60, 0]], 2.0, 2.0, closed=False, depth_mm=40)
# expected volume approx: (50+60 - bends) * 2 * 40 ~ 8800
e = run(s.list_edges, min_length_mm=39)
long_edges = [x for x in e.get("edges", []) if abs(x.get("length_mm", 0) - 40) < 0.5] if e.get("ok") else []
print("40mm edges:", [(x["index"], x.get("midpoint_mm")) for x in long_edges])
top = max(long_edges, key=lambda x: x["midpoint_mm"][1]) if long_edges else None
if top: run(s.add_hem, top["index"], "closed", 6.0)
e = run(s.list_edges, min_length_mm=39)
long_edges = [x for x in e.get("edges", []) if abs(x.get("length_mm", 0) - 40) < 0.5] if e.get("ok") else []
right = max(long_edges, key=lambda x: x["midpoint_mm"][0]) if long_edges else None
run(s.flatten, True)
run(s.flatten, False)
run(s.save_part, os.path.join(OUT, "bracket2.sldprt"))
run(s.export_flat_pattern, os.path.join(OUT, "bracket2_flat.dxf"))
# tab
run(s.new_part)
run(s.add_base_flange, [[0, 0], [80, 0], [80, 50], [0, 50]], 1.5, 1.0)
