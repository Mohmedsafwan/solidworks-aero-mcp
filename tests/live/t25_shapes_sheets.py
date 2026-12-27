"""Live test of the batch 6 shape, feature-tree, component and drawing tools. Needs SolidWorks running."""
from common import *  # noqa: F403
def square(half, x=50, y=30): return [[x - half, y - half], [x + half, y - half], [x + half, y + half], [x - half, y + half]]
WEDGE = 20 * 20 / 2 * math.tan(math.radians(5))  # cross-section a 5 degree draft takes from a 20 mm high wall

if section("draft"):
    box(); r = run(s.add_draft, [[50, 60, 10]], 5, neutral_face_mm=[50, 30, 0], name="D1"); check("draft from a face", r["ok"] and rx(-WEDGE * 100, r), r.get("volume_change_mm3"))
    r = run(s.add_draft, [[0, 30, 10], [100, 30, 10]], 5, neutral_face_mm=[50, 20, 0], flip=True, name="D2"); check("draft two faces outwards", r["ok"] and r["volume_change_mm3"] > 0, r.get("volume_change_mm3"))
    r = run(s.set_dimension, [d for d in run(s.list_dimensions, quiet=True)["dimensions"] if d["feature"] == "D1"][0]["name"], 3, quiet=True); check("draft angle editable", r["ok"]); end()
    run(s.new_part, quiet=True); box(); r = run(s.add_draft, [[50, 60, 10]], 5, neutral_plane="front"); check("draft from a plane narrows along its normal", r["ok"] and rx(-WEDGE * 100, r), r.get("volume_change_mm3"))
    fails("draft a face parallel to the neutral one refused", s.add_draft, [[50, 30, 20]], 5, neutral_face_mm=[50, 30, 0])
    fails("draft without neutral refused", s.add_draft, [[50, 60, 10]], 5); end()
if section("dome"):
    run(s.add_disc, 40, 20, quiet=True); r = run(s.add_dome, [0, 0, 20], 5); check("dome", r["ok"] and rx(math.pi * 5 * (3 * 400 + 25) / 6, r)); end()
    run(s.new_part, quiet=True); run(s.add_disc, 40, 20, quiet=True); r = run(s.add_dome, [0, 0, 20], 5, concave=True); check("hollow dome", r["ok"] and rx(-math.pi * 5 * (3 * 400 + 25) / 6, r)); end()
    run(s.new_part, quiet=True); run(s.add_disc, 40, 20, quiet=True); r = run(s.add_dome, [0, 0, 20], 5, elliptical=True); check("elliptical dome", r["ok"] and rx(2 / 3 * math.pi * 400 * 5, r)); end()
if section("scale"):
    v = box(10, 10, 10); r = run(s.scale_body, 2, about="origin"); check("scale", r["ok"] and near(vol(), 8 * v) and r["mass_properties"]["bounding_box_mm"]["max_mm"] == [20, 20, 20])
    r = run(s.scale_body, [1, 1.5, 1]); check("scale per axis", r["ok"] and near(vol(), 12 * v)); fails("scale by 0 refused", s.scale_body, 0); end()
if section("wrap"):
    run(s.add_disc, 60, 80, quiet=True); c = [[-10, -50], [10, -50], [10, -30], [-10, -30]]
    for i, (kind, sign) in enumerate((("emboss", 1), ("deboss", -1))):
        sketch(c, "top", 60, f"W{i}"); r = run(s.wrap_sketch, f"W{i}", [[0, 30, 40]], 1, kind, name=kind); a = 20 / 30  # the 20 mm run along the arc
        check(kind, r["ok"] and near(r["volume_change_mm3"], a * 20 * ((31 ** 2 - 30 ** 2) if sign > 0 else (29 ** 2 - 30 ** 2)) / 2, .02), r.get("volume_change_mm3")); run(s.delete_feature, kind, quiet=True)
    sketch(c, "top", 60, "W3"); r = run(s.wrap_sketch, "W3", [[0, 30, 40]], kind="scribe"); check("scribe", r["ok"] and r["faces_after"] > r["faces_before"])
    sketch([[100, -50], [120, -50], [120, -30], [100, -30]], "top", 60, "W4"); fails("wrap beside the face refused", s.wrap_sketch, "W4", [[0, 30, 40]]); end()
if section("sweepcut"):
    v = box(); run(s.add_profile_sketch, [{"points": [[-10, 30], [110, 30]]}], plane="front", offset_mm=20, name="Path", quiet=True)
    r = run(s.add_sweep_cut, "Path", diameter_mm=6); check("round groove", r["ok"] and rx(-math.pi * 9 / 2 * 100, r), r.get("volume_change_mm3"))
    run(s.add_3d_sketch, [[-10, 12, 10], [50, 12, 10], [50, 70, 10]], spline=False, name="P3", quiet=True)
    r = run(s.add_sweep_cut, "P3", diameter_mm=4); check("sweep cut along a 3D sketch with a corner", r["ok"] and near(r["volume_change_mm3"], -math.pi * 4 * 98, .01), r.get("volume_change_mm3"))
    run(s.add_profile_sketch, [{"points": [[-10, 45], [110, 45]]}], plane="front", offset_mm=20, name="Path2", quiet=True); q = [[-18, 43], [-18, 47], [-22, 47], [-22, 43]]; sketch(q, "right", -10, "Prof2")
    r = run(s.add_sweep_cut, "Path2", profile_sketch="Prof2"); check("sweep cut with a profile sketch", r["ok"] and rx(-4 * 2 * 100, r), r.get("volume_change_mm3"))
    run(s.add_profile_sketch, [{"points": [[-10, 200], [110, 200]]}], plane="front", offset_mm=20, name="Off", quiet=True); fails("sweep cut beside the part refused", s.add_sweep_cut, "Off", diameter_mm=6); end()
if section("loftcut"):
    box(); sketch(square(10), "front", 0, "A"); sketch(square(20), "front", 20, "B"); r = run(s.add_loft_cut, ["A", "B"]); check("loft cut", r["ok"] and rx(-20 / 3 * (400 + 1600 + 800), r), r.get("volume_change_mm3"))
    sketch(square(5, 300), "front", 0, "C"); sketch(square(5, 300), "front", 20, "E"); fails("loft cut beside the part refused", s.add_loft_cut, ["C", "E"]); fails("loft cut of one sketch refused", s.add_loft_cut, ["A"]); end()
if section("points"):
    box(); h = run(s.add_hole, 6, 10, 10, name="H", quiet=True); p = [[30, 40, 20], [55, 15, 20], [90, 50, 20]]; r = run(s.add_point_pattern, ["H"], points_mm=p); check("point pattern", r["ok"] and rx(-3 * math.pi * 9 * 20, r) and r["copies"] == 3, r.get("volume_change_mm3"))
    at = sorted(f["cylinder"]["point_mm"][:2] for f in run(s.list_faces, quiet=True)["faces"] if f.get("cylinder")); check("copies at the points", at == [[10, 10], [30, 40], [55, 15], [90, 50]], at)
    r = run(s.list_features, quiet=True); check("pattern sketch fully defined", not r["under_defined_sketches"], r["under_defined_sketches"])
    fails("points off the face refused", s.add_point_pattern, ["H"], points_mm=[[30, 20, 20], [30, 20, 10]]); fails("pattern into the air refused", s.add_point_pattern, ["H"], sketch="Nope"); end()
if section("undo"):
    box(); run(s.add_hole, 10, 20, 20, name="H1", quiet=True); run(s.add_fillet, 2, "z", quiet=True); v = vol(); dim = [d for d in run(s.list_dimensions, quiet=True)["dimensions"] if near(d["value"], 100)][0]["name"]
    run(s.set_dimension, dim, 120, quiet=True); r = run(s.undo); check("undo a dimension", r["ok"] and near(vol(), v) and near(s._dimension(dim).SystemValue, .1), r)
    r = run(s.undo, 2); check("undo two features", r["ok"] and near(vol(), 120000) and "H1" in r.get("removed", []), r); print("   left", names())
    r = run(s.undo, 20); check("undo to the start", r["ok"], names()); r = run(s.undo); check("nothing to undo refused", not r["ok"]); end()
    run(s.new_part, quiet=True); box(); run(s.set_appearance, [255, 40, 40]); r = run(s.undo); check("undo after a change without undo step stops first", not r["ok"] and "BlockExtrude" in names(), r); r = run(s.undo); check("the second call goes on", r["ok"] and "BlockExtrude" in r.get("removed", []), r); end()
if section("tree"):
    box(); [run(s.add_hole, 6, x, 20, name=n, quiet=True) for x, n in ((20, "H1"), (50, "H2"), (80, "H3"))]; v = vol(); one = math.pi * 9 * 20
    r = run(s.roll_back, "H2"); check("roll back before", r["ok"] and near(vol(), v + 2 * one) and "H3" in r["rolled_back"] and "H1" in r["active"])
    r = run(s.roll_back, "H2", after=True); check("roll back after", r["ok"] and near(vol(), v + one) and "H2" in r["active"]); r = run(s.roll_back); check("roll to the end", r["ok"] and near(vol(), v) and not r["rolled_back"])
    r = run(s.rename_feature, "H1", "Bolt hole"); check("rename", r["ok"] and "Bolt hole" in names()); r = run(s.rename_feature, "Sketch2", "Hole sketch"); check("dimensions follow the name", r["ok"] and r["dimensions"] and all(d.endswith("@Hole sketch") for d in r["dimensions"]) and run(s.set_dimension, r["dimensions"][0], 21, quiet=True)["ok"] and run(s.set_dimension, r["dimensions"][0], 20, quiet=True)["ok"]); r = run(s.rename_feature, "H2", "bolt HOLE"); check("double name refused", not r["ok"]); r = run(s.rename_feature, "H2", "a@b"); check("bad name refused", not r["ok"])
    r = run(s.group_features, ["Bolt hole", "H2"], "Holes"); f = {e["name"]: e.get("folder") for e in run(s.list_features, quiet=True)["features"]}; check("folder", r["ok"] and f["H2"] == "Holes" and f["H3"] is None, f)
    r = run(s.group_features, ["BlockExtrude", "H3"], "Split"); check("scattered features refused", not r["ok"]); n = names(); check("no half folder left", "Split" not in n and "H3" in n and "BlockExtrude" in n, n)
    r = run(s.delete_feature, "H2"); check("delete from a folder", r["ok"] and near(vol(), v + one)); end()
if section("sectionview"):
    box(60, 40, 20); run(s.add_hole, 10, 30, 20, quiet=True); run(s.cut_sketch, sketch(square(8, 30, 20), "front", 5, "Cav")["sketch"], 10, quiet=True); a, b = os.path.join(D, "a.png"), os.path.join(D, "b.png")
    r = run(s.section_screenshot, a, "front", 10); check("section picture", r["ok"] and r["cut_through_mm"][2] == 10, r); r = run(s.section_screenshot, os.path.join(D, "c.png"), "right", 30, view="iso"); check("section in iso view", r["ok"])
    run(s.screenshot, b, "front", quiet=True); check("the section is taken away again", open(a, 'rb').read() != open(b, 'rb').read()); r = run(s.section_screenshot, b, "front", 500); check("section outside the part refused", not r["ok"]); end()
if section("savebody"):
    v = box(); run(s.add_extruded_profile, [[200, 0], [220, 0], [220, 20], [200, 20]], 10, merge=False, quiet=True); p = os.path.join(D, "two.sldprt"); bodies = [b["name"] for b in sorted(run(s.list_bodies, quiet=True)["bodies"], key=lambda b: -b["volume_mm3"])]
    q = os.path.join(D, "one.sldprt"); r = run(s.save_body, bodies[1], q); check("unsaved part refused", not r["ok"]); run(s.save_part, p, quiet=True); r = run(s.save_body, bodies[1], q); check("save body", r["ok"] and near(r["volume_mm3"], 4000) and os.path.isfile(q)); check("the part stays in front", s._sw.ActiveDoc is not None and near(vol(), v + 4000))
    r = run(s.save_body, bodies[1], q); check("overwrite refused", not r["ok"]); run(s.close_part, quiet=True); r = run(s.open_part, q, quiet=True); check("body file opens", r["ok"] and near(vol(), 4000)); close_all()
if section("components", False):
    run(s.new_part, quiet=True); box(20, 20, 20); p = os.path.join(D, "cube.sldprt"); run(s.save_part, p, quiet=True); end(); run(s.new_assembly, quiet=True); [run(s.insert_component, p, x, 0, 0, quiet=True) for x in (0, 50, 100)]
    r = run(s.show_components, ["cube-2"], visible=False); check("hide", r["ok"] and r["hidden"] == ["cube-2"]); r = run(s.show_components, ["cube-3"], only=True); check("show only", r["ok"] and sorted(r["hidden"]) == ["cube-1", "cube-2"]); r = run(s.show_components, ["cube-1", "cube-2"]); check("show", r["ok"] and not r["hidden"])
    m = run(s.get_mass_properties, quiet=True)["mass_properties"]["volume_mm3"]; r = run(s.suppress_components, ["cube-2"]); m2 = run(s.get_mass_properties, quiet=True)["mass_properties"]["volume_mm3"]; check("suppress", r["ok"] and r["suppressed"] == ["cube-2"] and near(m2, m * 2 / 3), (m, m2))
    r = run(s.show_components, ["cube-2"]); check("showing a suppressed one refused", not r["ok"]); r = run(s.suppress_components, ["cube-2"], False); check("bring back", r["ok"] and not r["suppressed"]); r = run(s.suppress_components, ["cube-9"]); check("unknown component refused", not r["ok"])
    run(s.insert_component, p, 0, 50, 0, quiet=True); r = run(s.undo); check("undo in an assembly", r["ok"] and r.get("removed") == ["cube-4"], r); close_all()
if section("drawing", False):
    run(s.new_part, quiet=True); box(100, 60, 10); [run(s.add_hole, dia, x, y, quiet=True) for dia, x, y in ((8, 20, 30), (8, 80, 30), (12, 50, 45))]; p = os.path.join(D, "plate.sldprt"); run(s.save_part, p, quiet=True); r = run(s.new_drawing, p, model_dimensions=False); front = s._views(s._drawing()[1])[0].GetName2()
    r = run(s.add_center_marks, front); check("center marks", r["ok"] and r["added"] + r["already_marked"] == 3, r); r = run(s.add_center_marks); check("no double marks", r["ok"] and r["added"] == 0 and r["already_marked"] == 3, r)
    r = run(s.add_drawing_dimension, front, [[20, 30, 10], [80, 30, 10]]); d = r.get("dimension"); check("hole distance", r["ok"] and near(r["value_mm"], 60) and r["picked"] == ["circle", "circle"], r)
    r = run(s.add_drawing_dimension, front, [[0, 0, 10], [50, 45, 10]], "vertical"); check("vertical from a corner", r["ok"] and near(r["value_mm"], 45), r); r = run(s.add_drawing_dimension, front, [[0, 0, 10], [50, 45, 10]], "horizontal"); check("horizontal", r["ok"] and near(r["value_mm"], 50), r)
    r = run(s.add_drawing_dimension, front, [50, 0, 10]); check("edge length", r["ok"] and near(r["value_mm"], 100), r); r = run(s.add_drawing_dimension, front, [[50, 45, 10]], "diameter"); dia = r.get("dimension"); check("diameter", r["ok"] and near(r["value_mm"], 12), r); r = run(s.add_drawing_dimension, front, [[50, 51, 10]], "radius"); check("radius", r["ok"] and near(r["value_mm"], 6), r)
    r = run(s.add_drawing_dimension, front, [[0, 30, 10], [100, 30, 10]]); check("edge to edge", r["ok"] and near(r["value_mm"], 100), r); r = run(s.add_drawing_dimension, front, [[33, 33, 10]]); check("nothing there refused", not r["ok"], r.get("error"))
    r = run(s.undo); check("undo in a drawing", r["ok"] and front in r.get("changed", []), r)
    r = run(s.set_tolerance, d, "bilateral", .2, -.1); check("tolerance in a drawing", r["ok"] and r["plus"] == .2 and r["minus"] == -.1, r); r = run(s.set_tolerance, dia, "fit", hole_fit="H7"); check("fit", r["ok"], r); r = run(s.set_tolerance, d, "symmetric", .05); check("symmetric", r["ok"], r); r = run(s.set_tolerance, "RD99@x", "basic"); check("unknown dimension refused", not r["ok"], r.get("error"))
    r = run(s.add_hole_table, front, x_mm=250, y_mm=280); rows = {x[0]: x[1:3] for x in r.get("rows", [])}; check("hole table", r["ok"] and r["holes"] == 3 and r["origin_mm"][:2] == [0, 0] and [rows.get(k) for k in ("A1", "A2", "B1")] == [["20", "30"], ["80", "30"], ["50", "45"]], rows)
    r = run(s.add_hole_table, front, holes_mm=[[20, 30, 10]], origin_mm=[100, 0, 10], x_mm=250, y_mm=200, style="numbers"); check("hole table of one hole, own origin", r["ok"] and r["holes"] == 1 and r["rows"][1][1] == "-80", r.get("rows")); r = run(s.add_hole_table, front, origin_mm=[40, 0, 10]); check("origin off a corner refused", not r["ok"], r.get("error"))
    r = run(s.add_sheet, "Details", ["iso", "back"], scale=[2, 1]); check("new sheet", r["ok"] and r["created"] and r["sheets"] == ["Sheet1", "Details"] and r["sheet"] == "Details" and len(r["views"]) == 2 and all(v["scale"] == [2, 1] for v in r["views"]), r)
    r = run(s.add_center_marks); check("marks on the new sheet", r["ok"] and r["added"] + r["already_marked"] == 3, r)
    r = run(s.add_sheet, "Small", ["front", "top", "iso"], scale=[1, 5]); check("sheet scale kept", r["ok"] and all(v["scale"] == [1, 5] for v in r["views"]), r); r = run(s.add_sheet, "Fit", ["front", "top", "right", "iso"], sheet="A4"); check("views fitted", r["ok"] and all(v["outline_mm"][0] >= 0 and v["outline_mm"][2] <= r["sheet_size_mm"][0] for v in r["views"]), r)
    r = run(s.add_sheet, "Sheet1"); check("back to the first sheet", r["ok"] and not r["created"] and len(r["views"]) == 4); r = run(s.add_sheet, "Bad", ["sideways"]); check("bad view refused, no sheet left", not r["ok"] and len(run(s.list_drawing_views, quiet=True)["sheets"]) == 4)
    pdf = os.path.join(D, "plate.pdf"); r = run(s.save_drawing, pdf); check("pdf", r["ok"]); print("   pdf at", pdf); close_all()
    run(s.new_part, quiet=True); run(s.add_extruded_profile, [[0, 0], [40, 0], [40, 40], [0, 40]], 10, quiet=True); p = os.path.join(D, "tol.sldprt"); dim = [d for d in run(s.list_dimensions, quiet=True)["dimensions"] if near(d["value"], 10)][0]["name"]
    r = run(s.set_tolerance, dim, "limit", .1, -.05); check("tolerance in a part", r["ok"], r); r = run(s.set_tolerance, dim, "none"); check("tolerance off", r["ok"] and s._dimension(dim).Tolerance is not None, r); r = run(s.set_tolerance, dim, "bilateral", -.1, .1); check("upside-down tolerance refused", not r["ok"], r.get("error")); end()
print("files in", D); finish()
