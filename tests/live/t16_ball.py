import json, os, glob, tempfile
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession())
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:300], flush=True); return r
asm = sorted(glob.glob(os.path.join(tempfile.gettempdir(), "sw_aero_test", "b3", "*", "asm.sldasm")))[-1]
run(s.new_drawing, asm)
from sw_aero_mcp.session import binding
model, dwg = s.run_guarded(s._drawing)
s.run_guarded(lambda: binding.wrap(dwg.InsertBomTable4 if False else model, s._mod.IModelDoc2))
for v in ("Drawing View4", "Drawing View2"): run(s.add_balloons, v)
