"""Live test of every mate type. Needs SolidWorks running; files go to %TEMP%/sw_aero_test/mates."""
import math, os, sys, tempfile, time
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession()); D = os.path.join(tempfile.gettempdir(), "sw_aero_test", "mates", time.strftime("%H%M%S")); os.makedirs(D)
results = {}
def run(fn, *a, quiet=False, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    if not quiet or not r.get("ok"): print("   ", fn.__name__, str(r)[:420], flush=True)
    return r
def check(what, good, note=""):
    results[what] = bool(good); print("PASS" if good else "FAIL", what, note, flush=True)
def part(name, *steps):
    run(s.new_part, quiet=True)
    for fn, *a in steps: run(fn, *a, quiet=True)
    p = os.path.join(D, name + ".sldprt"); run(s.save_part, p, quiet=True); run(s.close_part, quiet=True); return p
def pos(name): return next(c for c in run(s.list_components, quiet=True)["components"] if c["name"] == name)["position_mm"]
def rot(name): return next(c for c in run(s.list_components, quiet=True)["components"] if c["name"] == name)["rotation_deg"]
def asm(*parts):
    run(s.new_assembly, quiet=True)
    for p, *at in parts: run(s.insert_component, p, *at, quiet=True)
def done(): run(s.close_part, quiet=True)
def faces(comp, kind):
    r = run(s.list_faces, component=comp, quiet=True)
    return [f"#{f['index']}" for f in r["faces"] if kind in str(f).lower()]

plate = part("plate", (s.add_box, 100, 60, 10), (s.add_hole, 10, 30, 30))
block = part("block", (s.add_box, 20, 20, 20))
pin = part("pin", (s.add_cylinder, 10, 40))
want = set(sys.argv[1:])
def section(name): 
    go = not want or name in want
    if go: print("==", name)
    return go

if section("standard"):
    asm((plate,), (block, 40, 20, 30), (pin, 150, 0, 0))
    print(faces("plate-1", "cyl"), faces("pin-1", "cyl"))
    hole, shaft = faces("plate-1", "cyl")[0], faces("pin-1", "cyl")[0]
    r = run(s.mate_entities, "coincident", "plate", "+z", "block", "-z"); check("coincident faces", r["ok"] and abs(pos("block-1")[2] - 10) < 1e-3)
    r = run(s.mate_entities, "parallel", "plate", "+x", "block", "+x"); check("parallel", r["ok"])
    r = run(s.mate_entities, "distance", "assembly", "right", "block", "-x", distance_mm=25); check("distance to assembly plane", r["ok"] and abs(abs(pos("block-1")[0]) - 25) < 1e-3, pos("block-1"))
    r = run(s.edit_mate, r.get("mate", "?"), distance_mm=35); check("edit_mate distance", r["ok"] and abs(abs(pos("block-1")[0]) - 35) < 1e-3, pos("block-1"))
    r = run(s.mate_entities, "coincident", "assembly", "top", "block", "top"); check("plane to plane", r["ok"])
    r = run(s.component_freedom); check("block fully defined", r.get("components", {}).get("block-1") == "fully defined")
    r = run(s.mate_entities, "distance", "plate", "+z", "block", "-z", distance_mm=7); check("contradiction refused and undone", not r["ok"] and abs(pos("block-1")[2] - 10) < 1e-3)
    r = run(s.mate_entities, "concentric", "plate", hole, "pin", shaft, lock_rotation=True); check("concentric, rotation locked", r["ok"])
    r = run(s.mate_entities, "coincident", "plate", "+z", "pin", "origin"); check("origin to face", r["ok"])
    r = run(s.component_freedom); check("locked pin fully defined", r.get("components", {}).get("pin-1") == "fully defined")
    r = run(s.list_mates); check("list_mates", r["ok"] and r["count"] >= 6 and not r["in_error"])
    done()
if section("tangent"):
    asm((plate,), (pin, 30, 30, 40)); shaft = faces("pin-1", "cyl")[0]
    r = run(s.mate_entities, "tangent", "plate", "+z", "pin", shaft); check("tangent", r["ok"])
    r = run(s.mate_entities, "parallel", "plate", "edge@0,30,10", "pin", shaft); check("edge parallel to axis", r["ok"])
    r = run(s.mate_entities, "tangent", "plate", "+z", "pin", "+y"); check("tangent of two planes refused", not r["ok"])
    done()
if section("lock"):
    asm((plate,), (block, 40, 20, 30)); r = run(s.mate_entities, "lock", "plate", "+z", "block", "-z")
    f = run(s.component_freedom); check("lock", r["ok"] and f["components"]["block-1"] == "fully defined" and abs(pos("block-1")[2] - 30) < 1e-3); done()
if section("limit"):
    asm((plate,), (block, 40, 20, 30)); r = run(s.add_limit_mate, "distance", "plate", "+z", "block", "-z", 5, 25, value=12)
    check("limit distance", r["ok"] and abs(pos("block-1")[2] - 22) < 1e-3, pos("block-1"))
    run(s.list_mates); done()
    asm((plate,), (block, 40, 20, 30)); run(s.mate_entities, "coincident", "plate", "edge@50,0,10", "block", "edge@10,0,0")
    r = run(s.add_limit_mate, "angle", "plate", "+z", "block", "+z", 0, 90, value=30); check("limit angle", r["ok"]); done()
if section("width"):
    asm((plate,), (block, 63, 20, 30)); r = run(s.add_width_mate, "plate", ["-x", "+x"], "block", ["-x", "+x"])
    check("width centred", r["ok"] and abs(pos("block-1")[0] - 40) < 1e-3, pos("block-1"))
    run(s.add_width_mate, "plate", ["-y", "+y"], "block", ["-y", "+y"], "percent", 25); print(pos("block-1")); done()
if section("symmetric"):
    asm((plate,), (block, 40, 20, 30), (block, -90, 20, 30))
    r = run(s.add_symmetric_mate, "block-1", "+x", "block-2", "-x", "right"); p, q = pos("block-1"), pos("block-2")
    check("symmetric", r["ok"] and abs((p[0] + 20) + q[0]) < 1e-3, (p, q)); done()
if section("profile_center"):
    asm((plate,), (pin, 70, 30, 60)); r = run(s.add_profile_center_mate, "plate", "+z", "pin", "-y", lock_rotation=True); p = pos("pin-1")
    check("profile centre", r["ok"] and abs(p[0] - 50) < 1e-2 and abs(p[1] - 30) < 1e-2, p); done()

two = part("two_holes", (s.add_box, 120, 60, 10), (s.add_hole, 10, 30, 30), (s.add_hole, 10, 90, 30))
slotted = part("slotted", (s.add_box, 100, 60, 10), (s.cut_slot, 50, 10, 50, 30))
cam = part("cam", (s.add_extruded_slot, [-15, 0], [15, 0], 30, 10))
def turn(name):  # degrees the part's own X axis has turned about the assembly Z
    d = s.run_guarded(lambda: s._transform_data(s._component_by_name(s._require_assembly(), name)))
    return math.degrees(math.atan2(d[1], d[0]))
def shafts():  # two pins standing in the two holes, pin-1 driven by an angle mate
    asm((two,), (pin, 200, 0, 0), (pin, 250, 0, 0)); h, c = faces("two_holes-1", "cyl"), faces("pin-1", "cyl")[0]
    for i, n in enumerate(("pin-1", "pin-2")):
        run(s.mate_entities, "concentric", "two_holes", h[i], n, c, quiet=True)
        run(s.mate_entities, "coincident", "two_holes", "+z", n, "origin", quiet=True)
    return run(s.mate_entities, "angle", "assembly", "right", "pin-1", "right", angle_deg=20, quiet=True)["dimension"], h, c
def step(a, b): return ((b - a + 180) % 360) - 180
if section("gear"):
    dim, h, c = shafts(); r = run(s.add_gear_mate, "pin-1", c, "pin-2", c, 40, 20); a, b = turn("pin-1"), turn("pin-2")
    run(s.set_dimension, dim, 50, quiet=True); da, db = step(a, turn("pin-1")), step(b, turn("pin-2"))
    check("gear 40:20 turns b twice as far", r["ok"] and abs(abs(da) - 30) < .01 and abs(abs(db) - 60) < .01, (da, db)); done()
if section("rack"):
    dim, h, c = shafts(); run(s.insert_component, block, 20, 50, 40, quiet=True)
    run(s.mate_entities, "coincident", "assembly", "front", "block", "front", quiet=True); run(s.mate_entities, "distance", "assembly", "top", "block", "top", distance_mm=50, quiet=True)
    r = run(s.add_rack_pinion_mate, "block", "edge@10,0,0", "pin-1", c, pitch_diameter_mm=36); x = pos("block-1")[0]
    run(s.set_dimension, dim, 50, quiet=True); dx = pos("block-1")[0] - x
    check("rack travels pi*36*30/360", r["ok"] and abs(abs(dx) - math.pi * 36 / 12) < .01, dx); done()
if section("screw"):
    asm((two,), (pin, 200, 0, 0)); h, c = faces("two_holes-1", "cyl"), faces("pin-1", "cyl")[0]
    r = run(s.add_screw_mate, "two_holes", h[0], "pin-1", c, 4.0); d = run(s.mate_entities, "angle", "assembly", "right", "pin-1", "right", angle_deg=20)
    z = pos("pin-1")[2]; run(s.set_dimension, d.get("dimension", "?"), 110, quiet=True); dz = pos("pin-1")[2] - z
    check("screw advances a quarter pitch per 90 deg", r["ok"] and abs(abs(dz) - 1) < .01, dz); done()
if section("coupler"):
    asm((two,), (block, 0, 0, 30), (block, 60, 0, 30))
    for n in ("block-1", "block-2"):
        run(s.mate_entities, "coincident", "assembly", "top", n, "top", quiet=True); run(s.mate_entities, "distance", "assembly", "front", n, "front", distance_mm=30, quiet=True)
    r = run(s.add_linear_coupler_mate, "block-1", "+x", "block-2", "+x", 1, 2); d = run(s.mate_entities, "distance", "assembly", "right", "block-1", "right", distance_mm=5)
    p, q = pos("block-1")[0], pos("block-2")[0]; run(s.set_dimension, d.get("dimension", "?"), 15, quiet=True); a, b = pos("block-1")[0] - p, pos("block-2")[0] - q
    check("linear coupler 1:2", r["ok"] and abs(abs(a) - 10) < .01 and abs(abs(b) - 20) < .01, (a, b)); done()
if section("hinge"):
    asm((two,), (pin, 200, 0, 0)); h, c = faces("two_holes-1", "cyl"), faces("pin-1", "cyl")[0]
    r = run(s.add_hinge_mate, "two_holes", h[0], "+z", "pin-1", c, "-y"); p = pos("pin-1"); f = run(s.component_freedom, quiet=True)
    check("hinge", r["ok"] and abs(p[0] - 30) < 1e-3 and abs(p[2] - 10) < 1e-3 and "pin-1" in f["free"], p); done()
    asm((two,), (block, 200, 0, 0)); done()
if section("ujoint"):
    asm((pin, 0, 0, 0), (pin, 0, 60, 0)); c = faces("pin-1", "cyl")[0]; r = run(s.add_universal_joint_mate, "pin-1", c, "pin-2", c); check("universal joint", r["ok"]); done()
if section("slot"):
    asm((slotted,), (pin, 200, 0, 0)); fs = run(s.list_faces, component="slotted-1", quiet=True)["faces"]; c = faces("pin-1", "cyl")[0]
    r = run(s.add_slot_mate, "slotted", faces("slotted-1", "cyl")[0], "pin-1", c, "centered"); p = pos("pin-1"); check("slot centred", r["ok"] and abs(p[0] - 50) < 1e-2 and abs(p[1] - 30) < 1e-2, p); done()
if section("cam"):
    run(s.new_assembly, quiet=True); run(s.insert_component, cam, quiet=True); check("float a component", run(s.fix_component, "cam", False)["ok"]); run(s.insert_component, pin, 0, 80, 0, quiet=True); c = faces("pin-1", "cyl")[0]
    run(s.mate_entities, "coincident", "assembly", "front", "cam-1", "front", quiet=True); run(s.mate_entities, "coincident", "assembly", "origin", "cam-1", "origin", quiet=True)
    d = run(s.mate_entities, "angle", "assembly", "right", "cam-1", "right", angle_deg=1, quiet=True)
    run(s.mate_entities, "coincident", "assembly", "front", "pin-1", "top", quiet=True); run(s.mate_entities, "coincident", "assembly", "right", "pin-1", "right", quiet=True)
    r = run(s.add_cam_mate, "cam", "+y", "pin-1", c); low = pos("pin-1")[1]
    for a in range(10, 91, 10): run(s.set_dimension, d["dimension"], a, quiet=True)
    high = pos("pin-1")[1]; check("cam lifts its follower from about 20 to 35", r["ok"] and abs(low - 20) < .05 and abs(high - 35) < .01, (low, high)); done()
lug = part("lug", (s.add_box, 60, 20, 8), (s.add_hole, 10, 10, 10))
if section("options"):
    asm((two,), (lug, 200, 0, 0)); h, c = faces("two_holes-1", "cyl"), faces("lug-1", "cyl")[0]
    r = run(s.add_hinge_mate, "two_holes", h[0], "+z", "lug-1", c, "-z", "+y", "+y", 30, 0, 90); a = turn("lug-1"); p = pos("lug-1")
    check("hinge with limits starts at 30 deg", r["ok"] and abs(abs(a) - 30) < .01 and abs(p[2] - 10) < 1e-3, (a, p))
    f = run(s.component_freedom); check("limits reported", f.get("moves_within_limits", {}).get(r.get("limit_mate"), {}).get("maximum") == 90)
    q = run(s.set_dimension, r["dimension"], 60); check("hinge turns to 60 deg", abs(abs(turn("lug-1")) - 60) < .01, turn("lug-1"))
    q = run(s.mate_entities, "angle", "two_holes", "+y", "lug-1", "+y", angle_deg=120); check("hinge stops short of 120 deg", not q["ok"] and abs(abs(turn("lug-1")) - 60) < .01)
    q = run(s.edit_mate, r["limit_mate"], angle_deg=45); check("edit_mate angle", q["ok"] and abs(abs(turn("lug-1")) - 45) < .01 and (q["mate"]["minimum"], q["mate"]["maximum"]) == (0, 90), q.get("mate"))
    q = run(s.edit_mate, r["limit_mate"], angle_deg=120); check("edit past the limit refused", not q["ok"] and abs(abs(turn("lug-1")) - 45) < .01)
    q = run(s.add_hinge_mate, "two_holes", h[1], "+z", "lug-1", c, "-z", "+y", "+y", 30, 0, 90); check("impossible second hinge undone", not q["ok"] and run(s.list_mates)["count"] == 2); done()
    for option, value in (("distance", 5), ("percent", 25)):
        asm((slotted,), (pin, 200, 0, 0)); c = faces("pin-1", "cyl")[0]; r = run(s.add_slot_mate, "slotted", faces("slotted-1", "cyl")[0], "pin-1", c, option, value); p = pos("pin-1")
        check(f"slot {option} {value}", r["ok"] and 25 - 1e-3 <= p[0] <= 75 + 1e-3 and abs(p[1] - 30) < 1e-2 and abs(p[0] - 50) > 1, p); done()
    for option, value in (("dimension", 5), ("percent", 25)):
        asm((plate,), (block, 40, 30, 30)); r = run(s.add_width_mate, "plate", ["-y", "+y"], "block", ["-y", "+y"], option, value); p = pos("block-1")
        check(f"width {option} {value}", r["ok"] and min(abs(p[1] - w) for w in ((5, 35) if option == "dimension" else (10, 30, 5, 35))) < 1e-2, p); done()
    asm((plate,), (block, 40, 20, 30)); r = run(s.add_limit_mate, "distance", "plate", "+z", "block", "-z", 5, 25, value=12)
    r = run(s.edit_mate, r["mate"], minimum=2, maximum=40, distance_mm=35); check("edit_mate limits", r["ok"] and (r["mate"]["minimum"], r["mate"]["maximum"]) == (2, 40) and abs(pos("block-1")[2] - 45) < 1e-3, pos("block-1")); done()
    asm((plate,), (block, 40, 20, 30)); r = run(s.mate_entities, "coincident", "plate", "vertex@100,60,10", "block", "vertex@0,0,0"); p = pos("block-1")
    check("vertex on vertex", r["ok"] and max(abs(a - b) for a, b in zip(p, (100, 60, 10))) < 1e-3, p); done()
    asm((plate,), (pin, 150, 0, 0)); r = run(s.mate_entities, "concentric", "plate", faces("plate-1", "cyl")[0], "pin", faces("pin-1", "cyl")[0]); n = r["mate"]
    r = run(s.edit_mate, n, lock_rotation=True); check("edit_mate lock_rotation", r["ok"]); done()
    run(s.open_part, block, quiet=True); ax = run(s.add_axis, [0, 0, 0], [20, 0, 0], name="Spin"); block_ax = os.path.join(D, "block_axis.sldprt"); run(s.save_part, block_ax, quiet=True); done()
    asm((plate,), (block_ax, 40, 20, 30)); r = run(s.mate_entities, "coincident", "plate", "edge@50,60,10", "block_axis", "axis:Spin"); p = pos("block_axis-1")
    check("named axis on an edge", r["ok"] and abs(p[1] - 60) < 1e-3 and abs(p[2] - 10) < 1e-3, p); done()
print({k: v for k, v in results.items() if not v} or f"all {len(results)} passed")
