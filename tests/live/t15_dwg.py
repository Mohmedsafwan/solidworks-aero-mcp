import json, os, glob, tempfile, time
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession()); D = os.path.join(tempfile.gettempdir(), "sw_aero_test", "b4", time.strftime("%H%M%S")); os.makedirs(D)
def run(fn, *a, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:500], flush=True); return r
run(s.new_part); run(s.add_box, 400, 30, 10)
for x in (20, 60, 340, 380): run(s.add_hole, 6, x, 15)
run(s.save_part, os.path.join(D, "spar.sldprt"))
run(s.new_drawing, os.path.join(D, "spar.sldprt"))
run(s.add_ordinate_dimensions, "Drawing View1", [[0, 15, 10], [17, 15, 10], [57, 15, 10], [337, 15, 10], [377, 15, 10]], "horizontal")
run(s.add_break, "Drawing View1", "vertical", 100, 300, 10)
run(s.fill_title_block, {"description": "Wing spar", "part_number": "SP-001", "material": "6061-T6", "drawn_by": "SP", "company": "Test Aero"})
run(s.save_drawing, os.path.join(D, "spar.pdf"))
asm = sorted(glob.glob(os.path.join(tempfile.gettempdir(), "sw_aero_test", "b3", "*", "asm.sldasm")))[-1]
run(s.new_drawing, asm)
run(s.add_bom_table)
run(s.add_balloons, "Drawing View1")
run(s.add_balloons, "Drawing View2")
run(s.save_drawing, os.path.join(D, "asm.pdf"))
