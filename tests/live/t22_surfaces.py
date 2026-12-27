"""Live test of the batch 5 surface, body and curve tools. Needs SolidWorks running."""
import math, sys
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession()); results = {}
def run(fn, *a, quiet=False, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    if not quiet or not r.get("ok"): print("   ", fn.__name__, str(r)[:380], flush=True)
    return r
def check(what, good, note=""): results[what] = bool(good); print("PASS" if good else "FAIL", what, note, flush=True)
def near(a, b, tol=0.01): return a is not None and abs(a - b) <= tol * max(1, abs(b))
want = set(sys.argv[1:])
def section(name):
    go = not want or name in want
    if go: print("==", name); run(s.new_part, quiet=True)
    return go
def sheet(pts=((0, 0), (100, 0)), depth=50, name="Sheet", plane="front", offset=0.0, spline=False):  # an extruded surface along the plane's normal
    run(s.add_profile_sketch, [{"points": [list(p) for p in pts], "kind": "spline" if spline else "lines"}], plane=plane, offset_mm=offset, name=name + "Sk", quiet=True)
    return run(s.add_extruded_surface, name + "Sk", depth, name=name, quiet=True)
def end(): run(s.close_part, quiet=True)
def names(): return [b["name"] for b in run(s.list_surface_bodies, quiet=True)["surface_bodies"]]
def vol(): return run(s.get_mass_properties, quiet=True)["mass_properties"]["volume_mm3"]

if section("trim"):
    sheet(); r = run(s.trim_surface, "right", keep_points_mm=[[50, 0, 25]]); check("trim that misses refused", not r["ok"])
    run(s.add_plane, "right", 30) if hasattr(s, "add_plane") else None
    planes = [f.Name for f in s._iter_features() if f.GetTypeName2() == "RefPlane"]; print(planes)
    r = run(s.trim_surface, planes[-1], keep_points_mm=[[80, 0, 25]]); check("trim with plane", r["ok"] and near(r.get("area_after_mm2"), 3500), r.get("area_after_mm2"))
    run(s.add_profile_sketch, [{"points": [[60, -10], [80, -10], [80, -30], [60, -30]], "closed": True}], plane="top", name="Window", quiet=True)
    r = run(s.trim_surface, "Window", remove_points_mm=[[70, 0, 20]]); check("trim window with sketch", r["ok"] and near(r.get("area_after_mm2"), 3100), r.get("area_after_mm2"))
    r = run(s.untrim_surface, [40, 0, 5], boundary="internal"); check("untrim hole", r["ok"] and near(r.get("area_after_mm2"), 3500), r.get("area_after_mm2")); end()
if section("skin"):  # note: add_wing makes a plane of its own, so use the name add_plane returns
    run(s.add_wing, "0012", 100, 200, surface=True, name="Skin", quiet=True); full = s._sheet_area(); mid = run(s.add_plane, "front", 120, quiet=True)["plane"]
    y = list(s._sheet_bodies()[0].GetFaces()[0].GetClosestPointOn(.03, .006, .06))
    for label, z, part in (("lower", 60, .6), ("upper", 160, .4)):
        r = run(s.trim_surface, mid, keep_points_mm=[[y[0] * 1000, y[1] * 1000, z]]); check(f"trim a wing skin, keep {label} part", r["ok"] and near(r.get("area_after_mm2"), full * part, 1e-3), r.get("area_after_mm2"))
        run(s.delete_feature, r.get("feature", "?"), quiet=True)
    e = run(s.inspect_surface); r = run(s.trim_surface, mid, remove_points_mm=[[0, 0, 160]]); check("trim a wing skin, picked on its leading edge", r["ok"] and near(r.get("area_after_mm2"), full * .6, 1e-3)); end()
    run(s.new_part, quiet=True); run(s.add_revolved_surface, [[20, 0], [20, 80]], 360, spline=False, name="Tube", quiet=True); p = run(s.add_plane, "top", 30, quiet=True)["plane"]
    r = run(s.trim_surface, p, keep_points_mm=[[0, 60, 20]]); check("trim a closed tube", r["ok"] and near(r.get("area_after_mm2"), 2 * math.pi * 20 * 50, 1e-3), r.get("area_after_mm2")); end()
if section("mutual"):
    sheet(name="A"); sheet(((50, -30), (50, 30)), 50, "B"); print(names())
    n = names(); r = run(s.trim_surface, n, keep_points_mm=[[20, 0, 25], [50, 20, 25]]); check("mutual trim", r["ok"] and near(r.get("area_after_mm2"), 4000), r.get("area_after_mm2"))
    e = run(s.inspect_surface); r = run(s.fillet_surface, 5, edges_mm=[[50, 0, 25]]); a = sum(b["area_mm2"] for b in run(s.list_surface_bodies, quiet=True)["surface_bodies"])
    check("fillet knitted edge", r["ok"] and near(a, 4000 - 500 + math.pi * 2.5 * 50, 1e-3), a); end()
if section("facefillet"):
    sheet(name="A"); sheet(((100, 0), (100, 60)), 50, "B"); r = run(s.fillet_surface, 8, face1_mm=[50, 0, 25], face2_mm=[100, 30, 25]); check("face fillet", r["ok"]); end()
if section("boundary"):
    for z in (0, 40, 80): run(s.add_profile_sketch, [{"points": [[0, 0], [25, 10 + z / 8], [50, 0]], "kind": "spline"}], offset_mm=z, name=f"C{z}", quiet=True)
    r = run(s.add_boundary_surface, ["C0", "C40", "C80"]); check("boundary, one direction", r["ok"] and r.get("area_added_mm2", 0) > 4000, r.get("area_added_mm2")); end()
    run(s.new_part, quiet=True)
    for z in (0, 40, 80): run(s.add_profile_sketch, [{"points": [[0, 0], [25, 10 + z / 8], [50, 0]], "kind": "spline"}], offset_mm=z, name=f"C{z}", quiet=True)
    s._model.ShowNamedView2("*Front", -1); r = run(s.loft_sections, ["C0", "C40", "C80"], True); check("skin through curves behind each other", r["ok"] and abs(r["surface_bodies"][0]["area_mm2"] - 4848) < 5, r.get("surface_bodies")); end()
    run(s.new_part, quiet=True); run(s.add_profile_sketch, [{"points": [[0, 0], [50, 0]]}], name="U0", quiet=True); run(s.add_profile_sketch, [{"points": [[0, 0], [50, 0]]}], offset_mm=80, name="U1", quiet=True)
    for x, n in ((0, "V0"), (50, "V1")): run(s.add_3d_sketch, [[x, 0, 0], [x, 15, 40], [x, 0, 80]], name=n, quiet=True)
    r = run(s.add_boundary_surface, ["U0", "U1"], ["V0", "V1"]); check("boundary, two directions", r["ok"] and r.get("area_added_mm2", 0) > 4000, r.get("area_added_mm2")); end()
if section("ruled"):
    run(s.add_box, 60, 40, 20, quiet=True)
    r = run(s.add_ruled_surface, [[30, 0, 20]], 15, "normal"); check("ruled normal", r["ok"] and near(r.get("area_added_mm2"), 900), r.get("area_added_mm2"))
    r = run(s.add_ruled_surface, [[30, 40, 20]], 15, "tangent"); check("ruled tangent", r["ok"] and near(r.get("area_added_mm2"), 900), r.get("area_added_mm2"))
    r = run(s.add_ruled_surface, [[0, 20, 20]], 15, "tapered", direction="front", angle_deg=30); check("ruled tapered", r["ok"] and near(r.get("area_added_mm2"), 600), r.get("area_added_mm2"))
    r = run(s.add_ruled_surface, [[60, 20, 20]], 15, "perpendicular", direction="front"); check("ruled perpendicular", r["ok"] and near(r.get("area_added_mm2"), 600), r.get("area_added_mm2")); end()
if section("mid"):
    run(s.add_box, 60, 40, 3, quiet=True); r = run(s.add_mid_surface); e = run(s.inspect_surface); check("mid-surface", r["ok"] and near(r.get("area_added_mm2"), 2400) and near(e["faces"][0]["point_mm"][2], 1.5) and [60.0, 20.0, 1.5] in [x["point_mm"] for x in e["edges"]], e.get("edges")); end()
if section("copy"):
    run(s.add_box, 60, 40, 20, quiet=True); r = run(s.copy_faces, [[30, 20, 20], [60, 20, 10]]); check("copy faces in place", r["ok"] and near(r.get("area_added_mm2"), 3200), r.get("area_added_mm2"))
    r = run(s.copy_faces, [30, 20, 20], 5); check("copy face offset", r["ok"] and near(r.get("area_added_mm2"), 2400)); end()
if section("cut"):
    run(s.add_box, 60, 40, 20, quiet=True); sheet(((-5, 10), (65, 10)), 40, "Knife", offset=-10); k = names()[0]
    r = run(s.thicken_cut, 2, k); check("thickened cut", r["ok"] and near(r.get("volume_removed_mm3"), 2400), r.get("volume_removed_mm3")); run(s.delete_feature, r.get("feature", "?"), quiet=True)
    a = run(s.cut_with_surface, k); run(s.delete_feature, a.get("feature", "?"), quiet=True); b = run(s.cut_with_surface, k, flip=True)
    check("cut with surface, both sides", {round(a.get("volume_removed_mm3", 0)), round(b.get("volume_removed_mm3", 0))} == {12000, 36000}, (a.get("volume_removed_mm3"), b.get("volume_removed_mm3"))); end()
if section("replace"):
    run(s.add_box, 60, 40, 20, quiet=True); sheet(((-20, 45), (30, 55), (80, 45)), 60, "Roof", offset=-20, spline=True); r = run(s.replace_face, [[30, 40, 10]], names()[0]); check("replace face", r["ok"] and r.get("volume_change_mm3", 0) > 60 * 20 * 5, r.get("volume_change_mm3")); end()
if section("bodies"):
    sheet(); n = names(); r = run(s.move_copy_body, n, translate_mm=[0, 30, 0], copies=2); check("copy bodies", r["ok"] and len(r.get("bodies", [])) == 3)
    r = run(s.delete_body, [names()[-1]]); check("delete body", r["ok"] and len(r["bodies"]) == 2)
    r = run(s.delete_body, [names()[0]], keep=True); check("keep body", r["ok"] and len(r["bodies"]) == 1); end()
    for ax, rotd in (("x", [30, 0, 0]), ("y", [0, 30, 0]), ("z", [0, 0, 30])):
        run(s.new_part, quiet=True); run(s.add_box, 60, 40, 20, quiet=True); body = s._all_bodies()[0].Name
        r = run(s.move_copy_body, [body], rotate_deg=rotd, quiet=True); com = r.get("mass_properties", {}).get("center_of_mass_mm"); c, sn = math.cos(math.radians(30)), math.sin(math.radians(30)); x, y, z = 30, 20, 10
        exp = {"x": (x, y * c - z * sn, y * sn + z * c), "y": (x * c + z * sn, y, -x * sn + z * c), "z": (x * c - y * sn, x * sn + y * c, z)}[ax]
        check(f"rotate about {ax}", r["ok"] and com and max(abs(p - q) for p, q in zip(com, exp)) < 1e-3, (com, exp)); end()
if section("curves"):
    run(s.add_box, 60, 40, 20, quiet=True); run(s.add_profile_sketch, [{"points": [[-10, 20], [70, 20]]}], offset_mm=40, name="Line", quiet=True)
    r = run(s.split_faces, "Line", [[30, 10, 20]]); check("split line", r["ok"] and r.get("faces_after", 0) == r.get("faces_before", 0) + 1)
    run(s.add_profile_sketch, [{"points": [[5, 5], [30, 15], [55, 5]], "kind": "spline"}], offset_mm=40, name="Wave", quiet=True)
    r = run(s.project_curve, "Wave", [[30, 10, 20]]); check("projected curve", r["ok"] and (r.get("length_mm") or 0) > 50, r.get("length_mm"))
    run(s.add_profile_sketch, [{"points": [[0, 60], [30, 60]]}], name="L1", quiet=True); run(s.add_profile_sketch, [{"points": [[30, 60], [30, 90]]}], name="L2", quiet=True)
    r = run(s.add_composite_curve, ["L1", "L2"]); check("composite curve", r["ok"] and near(r.get("length_mm"), 60), r.get("length_mm")); end()
if section("flatten"):
    import math as _m
    sheet([(50 * _m.cos(_m.radians(a)), 50 * _m.sin(_m.radians(a))) for a in range(0, 91, 10)], 60, "Arc", spline=True)
    e = run(s.inspect_surface); check("inspect radius", near(e.get("min_radius_mm"), 50, .02), e.get("min_radius_mm")); p = e["faces"][0]["point_mm"]
    r = run(s.flatten_surface, p); check("flatten a quarter cylinder", r["ok"] and abs(r.get("area_change_pct", 9)) < .2, r.get("area_change_pct")); end()
print({k: v for k, v in results.items() if not v} or f"all {len(results)} passed")
