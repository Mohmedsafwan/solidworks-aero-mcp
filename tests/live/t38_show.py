"""Showing and passing on. Name sections: t38_show.py display light gif joint explode export import slice views picture"""
from common import *
SHOTS = os.environ.get("SHOTS") or D
def part(): run(s.new_part, quiet=True); run(s.add_box, 100, 60, 20, quiet=True); run(s.add_hole, 20, 70, 30, quiet=True)
def shot(n): return run(s.screenshot, os.path.join(SHOTS, n + ".png"), quiet=True)
def gif(p):
    d = open(p, "rb").read(); return d[:6] == b"GIF89a", d.count(b"\x21\xf9\x04\x04")
if section("display"):
    part(); r = run(s.set_display, "wireframe"); check("wireframe", r["ok"], r); shot("d_wire"); r = run(s.set_display, "shaded with edges", .6, "rooftop"); check("perspective and scene", r["ok"] and r["perspective"] == .6, r); shot("d_persp"); r = run(s.set_display, None, 0, "3 point faded"); check("back", r["ok"] and r["perspective"] == 0, r); fails("no such scene", s.set_display, None, None, "moon base"); fails("nothing", s.set_display)
if section("light"):
    part(); r = run(s.set_light, "Sun", [1, 1, 1], [255, 160, 60], .9); check("sun", r["ok"] and r["light"]["rgb"] == [255, 160, 60], r); shot("l_sun"); fails("twice", s.set_light, "Sun", [1, 0, 0]); r = run(s.list_lights); check("lights", len(r["lights"]) == 5, r); r = run(s.set_light, "Sun", delete=True); check("deleted", r["ok"] and len(r["lights"]) == 4, r); r = run(s.set_light, "Left", [-1, 0, 0], [255, 0, 0], 1); shot("l_left"); end()
if section("gif"):
    import time; part(); p = os.path.join(SHOTS, "turn.gif"); os.path.exists(p) and os.remove(p); t = time.time(); r = run(s.animate, p, frames=24, width=480, height=320); check(f"turntable in {time.time() - t:.0f} s", r["ok"] and gif(p) == (True, 24), r); fails("exists already", s.animate, p); fails("no exploded view", s.animate, os.path.join(D, "x.gif"), "explode"); check("planes back", run(s.list_features, quiet=True)["ok"]); end()
def arm():
    run(s.new_part, quiet=True); run(s.add_box, 100, 20, 10, quiet=True); run(s.add_hole, 8, 10, 10, quiet=True); a = os.path.join(D, "arm.sldprt"); run(s.save_part, a, quiet=True); end(); run(s.new_part, quiet=True); run(s.add_box, 40, 40, 10, quiet=True); run(s.add_hole, 8, 20, 20, quiet=True); b = os.path.join(D, "pin.sldprt"); run(s.save_part, b, quiet=True); end(); run(s.new_assembly, quiet=True); run(s.insert_component, b, quiet=True); run(s.insert_component, a, 10, 10, 12, quiet=True)
    return [k["name"] for k in run(s.list_components, quiet=True)["components"]]
if section("joint"):
    pin, bar = sorted(arm(), reverse=True); fp, fb = (run(s.list_faces, c, quiet=True)["faces"] for c in (pin, bar)); cyl = lambda fs: next("#" + str(f["index"]) for f in fs if f["type"] != "planar")
    run(s.add_mate, pin, cyl(fp), bar, cyl(fb), "concentric", quiet=True); run(s.add_mate, pin, "+z", bar, "-z", "coincident", quiet=True); r = run(s.add_mate, pin, "+y", bar, "+y", "angle", 0, 30); print("  ", r); d = r.get("dimension") or r.get("dimensions")
    d = d if isinstance(d, str) else next(iter(d.values())); at = run(s.list_components, quiet=True); box0 = run(s.get_assembly_bounding_box, quiet=True); tip = [k for k in s._transform_data(s._component_by_name(s._require_assembly(), bar))]; from sw_aero_mcp.session_show import carried; one = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]; end_mm = carried([100, 10, 0], one, tip)
    r = run(s.trace_path, d, list(range(30, 121, 5)), bar, end_mm); check("quarter circle", r["ok"] and near(r["length_mm"], 90 * math.pi / 2, .2) and near(r["widest_mm"], 90 * 2 ** .5, .01), r); check("back at 30", run(s.get_assembly_bounding_box, quiet=True) == box0)
    p = os.path.join(SHOTS, "joint.gif"); os.path.exists(p) and os.remove(p); r = run(s.animate, p, "joint", d, [30, 120], frames=10, back_and_forth=True, width=400, height=300); check("joint gif", r["ok"] and gif(p) == (True, 18), r); fails("no values", s.animate, os.path.join(D, "y.gif"), "joint", d); close_all()
if section("explode"):
    c = arm(); r = run(s.explode, [{"components": [c[0]], "direction": "z", "distance_mm": 80}], quiet=True); check("explode", r["ok"], r); z = run(s.show_exploded, True, quiet=True)["bounding_box_mm"]; p = os.path.join(SHOTS, "explode.gif"); os.path.exists(p) and os.remove(p); r = run(s.animate, p, "explode", frames=12, back_and_forth=True, width=480, height=320); check("explode gif", r["ok"] and gif(p) == (True, 22), r); check("as before", run(s.show_exploded, True, quiet=True)["bounding_box_mm"] == z); close_all()
if section("export"):
    part()
    for k in ("pdf", "glb", "ifc", "sat", "eprt", "wrl", "ply", "amf", "vda", "xaml", "3dxml"): r = run(s.export_3d, os.path.join(SHOTS if k == "pdf" and not os.path.exists(os.path.join(SHOTS, "o.pdf")) else D, "o." + k)); check(k, r["ok"] and r["bytes"] > 100, r)
    r = run(s.export, os.path.join(D, "o.stl"), "stl", quiet=True); fails("easm of a part", s.export_3d, os.path.join(D, "o.easm")); fails("step", s.export_3d, os.path.join(D, "o.step")); end()
if section("import"):
    part(); v = s._volume(); [run(s.export_3d, os.path.join(D, "i." + k), quiet=True) for k in ("sat", "vda", "ifc", "ply", "glb")]; run(s.export, os.path.join(D, "i.stl"), "stl", quiet=True); run(s.export, os.path.join(D, "i.3mf"), "3mf", quiet=True); end()
    for k in ("sat", "vda", "ifc", "stl", "3mf", "ply", "glb"): r = run(s.import_file, os.path.join(D, "i." + k)); check(k, r["ok"] and (k == "ifc" or near(r.get("volume_mm3", 0), v, v * .01)), r); close_all()
    r = run(s.import_file, os.path.join(D, "i.stl"), "picture"); check("picture", r["ok"] and "note" in r, r); close_all(); r = run(s.import_file, os.path.join(D, "i.stl"), "solid", "in"); check("inches", r["ok"] and near(r["bounding_box_mm"]["size_mm"][0], 2540, 1), r); close_all(); open(os.path.join(D, "i.step"), "w").close(); fails("step goes elsewhere", s.import_file, os.path.join(D, "i.step"))
if section("slice"):
    part(); r = run(s.slice_model, "front", -5, 5, 6); check("slices", r["ok"] and len(r["slices"]) == 3, r); r = run(s.slice_model, "right", 10, 40, 3, "Rib"); check("ribs", r["ok"] and len(r["slices"]) == 3, r); fails("beside it", s.slice_model, "front", 500, 10, 2, "No"); end()
if section("views"):
    part(); r = run(s.annotation_views); n = len(r["views"]); print("  ", r["views"]); r = run(s.annotation_views, "right"); check("one more", r["ok"] and len(r["views"]) == n + 1, r); r = run(s.annotation_views, None, [100, 30, 10]); print("  ", r); r = run(s.annotation_views, show=1); check("show", r["ok"], r); end()
if section("picture"):
    import struct; w, h = 64, 32; p = os.path.join(D, "logo.bmp"); body = b"".join(bytes((40, 40, 230)) if (x // 8 + y // 8) % 2 else bytes((255, 255, 255)) for y in range(h) for x in range(w)); open(p, "wb").write(b"BM" + struct.pack("<IHHI", 54 + len(body), 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0, len(body), 2835, 2835, 0, 0) + body)
    part(); r = run(s.picture_on_face, p, [10, 10, 20], 1.0); check("picture", r["ok"], r); shot("pic"); run(s.picture_on_face, p, [10, 10, 20], .2); shot("pic2"); run(s.picture_on_face, p, [10, 10, 20], 5, 45); shot("pic3"); end()
finish()
