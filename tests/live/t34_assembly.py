"""More assembly tools. Name sections: t34_assembly.py part pattern cut aspart show find belt explode"""
from common import *
pi = math.pi
def rig(save=True):
    p, q, a = (os.path.join(D, f"{n}.sld{e}") for n, e in (("plate", "prt"), ("pin", "prt"), ("rig", "asm")))
    if not os.path.exists(p):
        run(s.new_part, quiet=True); run(s.add_box, 120, 40, 10, quiet=True); run(s.add_hole, 8, 15, 20, quiet=True); run(s.add_linear_pattern, 4, 30, "+x", "Hole", quiet=True); run(s.set_custom_properties, {"PartNo": "PL-1"}, quiet=True); run(s.save_part, p, quiet=True)
        run(s.new_part, quiet=True); run(s.add_disc, 8, 25, quiet=True); run(s.save_part, q, quiet=True)
    run(s.new_assembly, quiet=True); run(s.insert_component, p, quiet=True); run(s.insert_component, q, 15, 20, 0, quiet=True); f = os.path.join(D, f"rig{len(os.listdir(D))}.sldasm"); run(s.save_assembly, f, quiet=True); return f
def comps(): return [c["name"] for c in run(s.list_components, quiet=True)["components"]]
if section("part"):
    rig(); r = run(s.new_part_in_assembly, os.path.join(D, "cap.sldprt"), [[0, 0], [120, 0], [120, 40], [0, 40]], 5, "front", 10); check("part in place", r["ok"] and r["saved"] and near(r["bounding_box_mm"]["min_mm"][2], 10) and near(r["bounding_box_mm"]["size_mm"][2], 5), r); r = run(s.new_part_in_assembly, os.path.join(D, "empty.sldprt")); check("empty part", r["ok"] and len(comps()) == 4, r); fails("name taken", s.new_part_in_assembly, os.path.join(D, "cap.sldprt")); end()
if section("pattern"):
    rig(); pat = "LinearPattern" ; r = run(s.pattern_with_feature, "pin-1", "plate-1", pat)
    if not r["ok"]: pat = r["error"].split("patterns: ")[-1].split(",")[0].rstrip("."); r = run(s.pattern_with_feature, "pin-1", "plate-1", pat)
    check("three more pins", r["ok"] and len(r["added"]) == 3 and len(comps()) == 5, (pat, r)); fails("not a pattern", s.pattern_with_feature, "pin-1", "plate-1", "Nothing"); end()
if section("aspart"):
    rig(); want = 48000 - 4 * pi * 160 + pi * 16 * 25
    print("  ", run(s.set_component_transform, "pin-1", 60, 25, 10, quiet=True)["ok"])
    for k in ("everything", "outside_faces"):
        r = run(s.save_assembly_as_part, os.path.join(D, f"one_{k}.sldprt"), k); check(k, r["ok"] and (near(r["volume_mm3"], want) if k == "everything" else r["surface_bodies"] > 0), r)
    fails("no such choice", s.save_assembly_as_part, os.path.join(D, "x.sldprt"), "some"); end()
if section("show"):
    rig(); r = run(s.isolate_components, ["pin-1"], "OnlyPin"); check("isolate", r["ok"] and r["display_state"] == "OnlyPin", r); r = run(s.isolate_components); check("back", r["ok"]); r = run(s.set_envelope, "pin-1"); check("envelope", r["ok"], r); r = run(s.set_envelope, "pin-1", False); check("no envelope", r["ok"], r); r = run(s.make_speedpak); check("speedpak", r["ok"], r); a = rig(); close_all(); run(s.open_assembly, a, quiet=True); r = run(s.set_lightweight); check("lightweight", r["ok"] and r["lightweight"] == 2, r); r = run(s.set_lightweight, False); check("resolved", r["lightweight"] == 0, r); end()
if section("find"):
    rig(); r = run(s.find_components, "pin"); check("by name", r["count"] == 1); r = run(s.find_components, None, "PartNo", "PL"); check("by property", [c["component"] for c in r["components"]] == ["plate-1"], r); r = run(s.find_components, smaller_than_mm=30); check("by size", [c["component"] for c in r["components"]] == ["pin-1"], r); r = run(s.find_components, inside_mm=[[0, 0, -1], [30, 40, 30]]); check("inside a box", [c["component"] for c in r["components"]] == ["pin-1"], r); r = run(s.assembly_report); check("report", r["parts"] == 2 and r["different_parts"] == 2 and r["levels"] == 1 and not r["missing_files"], r); end()
if section("belt"):
    big, small = os.path.join(D, "big.sldprt"), os.path.join(D, "small.sldprt")
    for f, d in ((big, 60), (small, 30)): run(s.new_part, quiet=True); run(s.add_disc, d, 10, quiet=True); run(s.save_part, f, quiet=True)
    run(s.new_assembly, quiet=True); run(s.insert_component, big, quiet=True); run(s.insert_component, small, 150, 0, 0, quiet=True); run(s.save_assembly, os.path.join(D, "drive.sldasm"), quiet=True); a = math.asin(15 / 150); w = 2 * math.sqrt(150 ** 2 - 15 ** 2) + 30 * (pi + 2 * a) + 15 * (pi - 2 * a); r = run(s.add_belt, [{"component": "big-1", "diameter_mm": 60}, {"component": "small-1", "diameter_mm": 30}]); check("belt length", r["ok"] and near(r["length_mm"], w, 1e-4), (r, w)); end()
if section("explode"):
    rig(); run(s.explode, [{"components": ["pin-1"], "direction": "z", "distance_mm": 50}], quiet=True); r = run(s.add_explode_lines); check("explode lines", r["ok"] and len(r["lines"]) == 1 and near(r["lines"][0]["to_mm"][2] - r["lines"][0]["from_mm"][2], 50), r); end()
if section("cut"):
    rig(); r = run(s.cut_assembly, "front", 0, [[105 - 3, 33, 5]]); check("hole through", r["ok"] and near(r["volume_change_mm3"], -pi * 6.25 * 10), r); r = run(s.cut_assembly, "front", 0, None, [[0, 0], [10, 0], [10, 10], [0, 10]], 4, True); r2 = r if r["ok"] else run(s.cut_assembly, "front", 0, None, [[0, 0], [10, 0], [10, 10], [0, 10]], 4, False); check("pocket", r2["ok"] and near(r2["volume_change_mm3"], -400), r2); r = run(s.cut_assembly, "front", 0, [[15, 20, 4]], into_parts=True); v = run(s.get_assembly_bounding_box, quiet=True); check("into the parts", r["ok"] and r["volume_change_mm3"] < -300, r); fails("beside it", s.cut_assembly, "front", 0, [[300, 300, 5]]); end()
finish()
