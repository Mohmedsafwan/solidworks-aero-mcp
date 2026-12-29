"""Sheet metal, tubes and moulds against hand calculations. Name sections to run only those:
t32_fabrication.py flange miter form flat loft weld tube mould undercut"""
from common import *
from solidworks_mcp import binding
pi = math.pi
def tab(w=100, h=60, t=1.5, r=1.0, **k): run(s.add_base_flange, [[0, 0], [w, 0], [w, h], [0, h]], t, r, quiet=True, **k); return w * h * t
def bend(t, r, deg=90): return math.radians(deg) / 2 * ((r + t) ** 2 - r * r)
def dxf(path):
    rows = [x.strip() for x in open(path)]; rows = rows[rows.index("ENTITIES") + 1:]; out = []
    for c, v in zip(rows[::2], rows[1::2]):
        if c == "0": out.append([v, {}])
        elif out: out[-1][1][c] = v if c == "8" else float(v)
    return out
if section("flange"):
    v = tab(); r = run(s.add_edge_flange, [50, 60, 0], 20); check("flange", rx(100 * (19 * 1.5 + bend(1.5, 1) - 2.5 * 1.5), r), r.get("volume_change_mm3")); check("height from the picked side", size() == [100, 60, 21.5]); r = run(s.flat_pattern); k = r["k_factor"]; want_ = 60 - 2.5 + pi / 2 * (1 + k * 1.5) + 19; check("its flat length", near(r["blank_mm"][1], want_, 1e-4) and r["blank_mm"][0] == 100, (r["blank_mm"], want_)); check("bend row", len(r["bends"]) == 1 and r["bends"][0]["angle_deg"] == 90 and r["bends"][0]["inside_radius_mm"] == 1, r["bends"]); end()
    run(s.new_part, quiet=True); tab(); r = run(s.add_edge_flange, [[0, 30, 0], [100, 30, 0]], [15, 25]); check("two lengths", r["ok"] and r["flanges"] == 2 and size()[2] == 26.5, size()); r = run(s.add_edge_flange, [50, 0, -1.5], 10, 90, "inside", 20); check("short flange, other way", r["ok"] and size()[2] == 36.5, size()); r = run(s.flat_pattern); check("three bends", sorted(b["way"] for b in r["bends"]) == ["down", "up", "up"] or sorted(b["way"] for b in r["bends"]) == ["down", "down", "up"], [b["way"] for b in r["bends"]]); check("nothing lost", "warning" not in r, r.get("warning")); end()
    run(s.new_part, quiet=True); tab(); r = run(s.add_edge_flange, [50, 60, 0], 20, 45); check("45 degrees", r["ok"], size()); r = run(s.flat_pattern); check("its bend", near(r["bends"][0]["angle_deg"], 45)); fails("no flange on a missing edge", s.add_edge_flange, [50, 200, 0], 20); fails("no angle of 180", s.add_edge_flange, [50, 0, 0], 20, 180); end()
    run(s.new_part, quiet=True); box(); fails("not sheet metal", s.add_edge_flange, [50, 0, 0], 20); end()
if section("miter"):
    tab(); r = run(s.add_miter_flange, [50, 0, 0], 15); check("one edge", r["ok"] and near(size()[2], 16.5), size()); end()
    run(s.new_part, quiet=True); tab(); r = run(s.add_miter_flange, [[50, 0, 0], [100, 30, 0]], 15); check("round a corner", r["ok"] and near(size()[2], 16.5), size()); r = run(s.flat_pattern); check("flat of it", len(r["bends"]) == 2 and "warning" not in r, r.get("warning")); end()
if section("form"):
    v = tab(200, 150, 1, 1); r = run(s.add_forming_tool, "louver", [100, 75, 0]); check("louver", r["ok"] and size()[2] == 7, (size(), r.get("volume_change_mm3"))); r = run(s.add_forming_tool, "dimple", [40, 40, -1]); check("dimple the other way", r["ok"] and size()[2] > 7, size()); fails("unknown tool", s.add_forming_tool, "rocket", [50, 50, 0]); fails("off the sheet", s.add_forming_tool, "louver", [500, 50, 0]); end()
    def centre():  # of the round edges, mm
        out = set()
        for b in s._part_bodies():
            for e in b.GetEdges():  # the edge must live as long as its curve
                c = binding.wrap(binding.wrap(e, s._mod.IEdge).GetCurve(), s._mod.ICurve)
                if c.IsCircle(): out.add(tuple(round(v * 1000, 3) for v in c.CircleParams[:3]))
        return out
    run(s.new_part, quiet=True); run(s.add_base_flange, [[750, 30], [0, 30], [0, 0], [2400, 0], [2700, 400]], 1, 1, closed=False, depth_mm=3000, quiet=True)
    for view, p in (("Trimetric", [369.123, 0, 700.456]), ("Bottom", [371.5, 0.04, 1500.25]), ("Front", [1800.77, 0, 2222.2])):  # two under the lip; one a little off the sheet
        s._model.ShowNamedView2(f"*{view}", -1); had = centre(); r = run(s.add_forming_tool, "dimple", p); off = [math.dist((c[0], c[2]), (p[0], p[2])) for c in centre() - had]; check(f"on its place, {view} view", r["ok"] and off and max(off) < 2e-3, off)
    p = [2550, 200, 900.9]; had = centre(); r = run(s.add_forming_tool, "dimple", p, 30); n = [.8, -.6, 0]; off = [math.dist(c, p) ** 2 - sum((a - b) * k for a, b, k in zip(c, p, n)) ** 2 for c in centre() - had]; check("on a slanted wall", r["ok"] and off and max(off) < 1e-4, off)
    from sw_aero_mcp import session_more; session_more.PLACED_MM = -1.0; r = fails("off its place", s.add_forming_tool, "dimple", [1500, 0, 1500]); check("and it says so", "forming tool" in r["error"] and "away from" in r["error"], r["error"]); session_more.PLACED_MM = 1e-3; end()
    run(s.new_part, quiet=True); tab(); r = run(s.add_cross_break, [50, 30, 0]); check("cross break", r["ok"]); r = run(s.break_sheet_corners, [[0, 0, -.75], [100, 60, -.75]], 8); check("rounded corners", rx(-2 * 64 * (1 - pi / 4) * 1.5, r), r.get("volume_change_mm3")); r = run(s.break_sheet_corners, [100, 0, -.75], 5, True); check("cut corner", rx(-12.5 * 1.5, r)); end()
    run(s.new_part, quiet=True); tab(); run(s.add_edge_flange, [50, 60, 0], 20, quiet=True); c = 1 - 2 ** -.5; r = run(s.add_sheet_gusset, [50, 58.5 - c, c], 50, 6, 6); check("gusset", r["ok"] and r["volume_change_mm3"] > 0, r.get("volume_change_mm3")); end()
if section("flat"):
    pts = [[0, 40], [0, 0], [60, 0], [60, 40]]; run(s.add_base_flange, pts, 1.5, 1.5, closed=False, depth_mm=80, k_factor=.44, quiet=True); f = run(s.flat_blank_length, pts, 1.5, 1.5, .44, quiet=True); run(s.add_hole_on_face, 5, "-y", 30, -1.5, 20, quiet=True); p = os.path.join(D, "u.dxf"); r = run(s.flat_pattern, p); check("channel", near(max(r["blank_mm"]), f["flat_length_mm"], 1e-5) and near(min(r["blank_mm"]), 80, 1e-6), (r["blank_mm"], f["flat_length_mm"]))
    area = f["flat_length_mm"] * 80 - pi * 6.25; check("area and cut length", near(r["area_mm2"], area, 1e-5) and near(r["cut_length_mm"], 2 * (f["flat_length_mm"] + 80) + 5 * pi, 1e-5) and r["outlines"] == 2, (r["area_mm2"], area, r["cut_length_mm"], r["outlines"]))
    d = dxf(p); check("DXF", sum(1 for k, e in d if k == "CIRCLE" and near(e["40"], 2.5)) == 1 and sum(1 for k, e in d if e.get("8", "").startswith("BEND")) == 2, len(d)); fails("file there already", s.flat_pattern, p); end()
    run(s.new_part, quiet=True); r = run(s.import_dxf, p, name="Back"); check("SolidWorks reads it", r["ok"] and near(r["length_mm"], 2 * (f["flat_length_mm"] + 80) + 5 * pi + 160, 1e-4), r); end()
    run(s.new_part, quiet=True); run(s.add_base_flange, pts, 1.5, 1.5, closed=False, depth_mm=80, quiet=True); step = os.path.join(D, "u.step"); run(s.export, step, quiet=True); end(); r = run(s.open_part, step); r = run(s.flat_pattern, k_factor=.44); check("imported sheet", r["ok"] and near(max(r["blank_mm"]), f["flat_length_mm"], 1e-4), r); end()
    run(s.new_part, quiet=True); box(); r = run(s.flat_pattern); check("a block is no sheet", not r["ok"] or "warning" in r or not r["bends"], r); end()
if section("loft"):
    sketch([[0, 0], [24, 24], [77, 24], [101, 0]], name="L1", closed=False); sketch([[-31, 0], [47, 60], [58, 60], [129, 0]], offset=50, name="L2", closed=False); r = run(s.add_lofted_bend, "L1", "L2", 1.0); check("lofted bend", r["ok"] and near(vol(), 8852.7, .01), vol()); end()
if section("weld"):
    sq = run(s.make_weldment_profile, "round_tube", [25, 2], quiet=True); run(s.add_3d_sketch, [[0, 0, 0], [300, 0, 0]], spline=False, name="A", quiet=True); run(s.add_structural_member, "A", sq["profile"], name="Main", quiet=True); run(s.add_3d_sketch, [[150, 0, 0], [150, 200, 0]], spline=False, name="B", quiet=True); r = run(s.add_structural_member, "B", sq["profile"], name="Branch"); b = {x["name"]: x for x in run(s.list_bodies, quiet=True)["bodies"]}; branch = max(b, key=lambda n: b[n]["bounding_box_mm"]["size_mm"][1]); main = next(n for n in b if n != branch); before = vol(); check("tubes overlap", len(b) == 2, list(b))
    r = run(s.trim_members, [branch], [main]); x = run(s.tube_notch, 25, 2, 25); check("fish mouth", r["ok"] and r["volume_change_mm3"] < 0, r.get("volume_change_mm3")); low = min(b_["bounding_box_mm"]["min_mm"][1] for b_ in run(s.list_bodies, quiet=True)["bodies"] if b_["bounding_box_mm"]["size_mm"][1] > 100); check("deepest point as calculated", near(low, 0, .05), (low, x["notch_depth_mm"])); end()
    run(s.new_part, quiet=True); run(s.add_box, 100, 60, 5, quiet=True); run(s.add_plane, "front", offset_mm=5, name="Top5", quiet=True); r = run(s.add_extruded_profile_on_plane, [[20, 25], [80, 25], [80, 30], [20, 30]], "Top5", 40, merge=False, quiet=True); n = len(run(s.list_bodies, quiet=True)["bodies"]); r = run(s.add_weld_bead, [50, 25, 20], [50, 10, 5], 3); check("weld bead", n == 2 and r["ok"] and near(r["length_mm"], 60) and near(r["throat_mm"], 3 / 2 ** .5), (n, r)); fails("no weld on faces apart", s.add_weld_bead, [50, 0, 2], [50, 30, 20], 3); end()
if section("tube"):
    r = run(s.tube_notch, 20, 1, 20.0001, path=os.path.join(D, "notch.dxf")); check("equal tubes", near(r["notch_depth_mm"], 10 - math.sqrt(100 - 81), .001), r["notch_depth_mm"]); r = run(s.tube_notch, 20, 1, 40); check("onto a larger tube", near(r["notch_depth_mm"], math.sqrt(400 - 0) - math.sqrt(400 - 81), .001), r["notch_depth_mm"]); fails("onto a smaller one refused", s.tube_notch, 40, 1, 20)
    run(s.add_3d_sketch, [[0, 0, 0], [200, 0, 0], [200, 150, 0], [200, 150, 100]], spline=False, name="P", quiet=True); r = run(s.tube_bend_table, 12, 30, "P", path=os.path.join(D, "t.csv")); check("bending table", [x["feed_mm"] for x in r["rows"]] == [170, 90, 70] and [x.get("bend_deg") for x in r["rows"]] == [90, 90, None] and abs(r["rows"][1]["rotate_deg"]) == 90, r["rows"]); check("cut length", near(r["cut_length_mm"], 330 + 30 * pi)); fails("legs too short", s.tube_bend_table, 12, 120, "P"); end()
if section("mould"):
    run(s.add_extruded_profile, [[0, 0], [80, 0], [80, 60], [0, 60]], 30, draft_deg=5, quiet=True); run(s.add_shell, 2.0, "-z", quiet=True); run(s.add_hole, 10, 40, 30, quiet=True); v = vol(); r = run(s.check_undercuts); check("opens", r["ok"] and r["opens"], r); r = run(s.split_mould, 0); check("mould halves", r["ok"] and r["adds_up"] and near(r["bodies"]["Mould_Part"], v) and near(r["block_mm3"], 120 * 100 * 70), r); 
    if r["ok"]: run(s.screenshot, os.path.join(D, "mould.png"), quiet=True)
    end()
    run(s.new_part, quiet=True); run(s.add_extruded_profile, [[0, 0], [80, 0], [80, 60], [0, 60]], 30, draft_deg=5, quiet=True); v = vol(); r = run(s.split_mould, 0, margin_mm=15); check("solid part", r["ok"] and near(r["bodies"]["Mould_Cavity"], 110 * 90 * 45 - v), r); end()
if section("undercut"):
    box(); run(s.add_hole_on_face, 8, "-x", 0, 30, 10, quiet=True); r = run(s.check_undercuts); check("cross hole is trapped", r["ok"] and not r["opens"] and len(r["undercuts"]) == 1, r); r = run(s.check_undercuts, "+x"); check("free the other way", r["opens"], r["undercuts"]); end()
finish()
