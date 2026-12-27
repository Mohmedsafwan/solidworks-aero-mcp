"""undo after the tools of batch 10: a sketch edit goes back in one step, and what SolidWorks keeps no step for is said."""
from common import *
RECT = [[5, 5], [40, 5], [40, 25], [5, 25]]
def state(): return repr(s._state()), [round(c, 4) for g in run(s.read_sketch, "Sk", quiet=True)["segments"] for c in g.get("start_mm", ())]
for name, args in (("offset_sketch", ("Sk", 5)), ("round_sketch", ("Sk", [40, 25, 0], 4)), ("split_sketch", ("Sk", [20, 5, 0])), ("pattern_sketch", ("Sk", 3, 50))):
    if section(name):
        run(s.add_box, 10, 10, 10, quiet=True); sketch(RECT); a = state(); r = run(getattr(s, name), *args); b = state(); u = run(s.undo); check(f"{name} taken back", r["ok"] and a != b and u["ok"] and state() == a, u); end()
for name, args in (("add_conic_sketch", ([0, 50], [50, 50], [50, 0])), ("override_mass", (2.5,)), ("set_display", ("wireframe",)), ("add_live_section", ("front",))):
    if section(name):
        run(s.add_box, 10, 10, 10, quiet=True); r = run(getattr(s, name), *args); before = names(); u = run(s.undo); check(f"{name}: says it cannot", r["ok"] and not u["ok"] and "no undo step" in u["error"] and names() == before, u); end()
finish()
