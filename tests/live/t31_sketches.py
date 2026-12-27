"""Editing sketches: every tool against hand calculations. Name sections to run only those:
t31_sketches.py shape copies relations check planes"""
from common import *
pi = math.pi
def raw(pts, closed=False, plane="front", offset=0.0, name="Sk", centre=()):  # a sketch without relations
    r = sketch(pts, plane, offset, name, closed); n = len(run(s.list_sketch_relations, name, quiet=True)["relations"])
    for k in range(n): run(s.delete_sketch_relation, name, 0, quiet=True)
    return r
def segs(name="Sk"): return run(s.read_sketch, name, quiet=True)["segments"]
def length(name="Sk"): return sum(math.dist(g["start_mm"], g["end_mm"]) if g["type"] == "line" else 0 for g in segs(name))
if section("shape"):
    raw([[0, 0], [60, 0], [60, 40], [0, 40]], True)
    r = run(s.offset_sketch, "Sk", 5); check("offset outward", r["ok"] and r["closed_regions"] == 2 and near(r["length_mm"], 200 + 240), r)
    r = run(s.extrude_sketch, "Sk", 10); check("ring from an offset", near(vol(), (70 * 50 - 2400) * 10)); fails("offset too far inward refused", s.offset_sketch, "Sk", -100, ["#0"]); end()
    run(s.new_part, quiet=True); raw([[0, 0], [60, 0], [60, 40], [0, 40]], True)
    r = run(s.round_sketch, "Sk", [[60, 40, 0], [0, 40, 0]], 8); check("rounded corners", near(r["length_mm"], 200 - 4 * 8 + pi * 8)); r = run(s.round_sketch, "Sk", [0, 0, 0], chamfer_mm=6, chamfer2_mm=6); check("cut corner", near(r["length_mm"], 200 - 32 + pi * 8 - 12 + 6 * 2 ** .5), r["length_mm"])
    r = run(s.extrude_sketch, "Sk", 10); check("its volume", near(vol(), (2400 - 2 * 64 * (1 - pi / 4) - 18) * 10)); fails("no corner there", s.round_sketch, "Sk", [30, 0, 0], 2); fails("radius too large", s.round_sketch, "Sk", [60, 0, 0], 500); end()
    run(s.new_part, quiet=True); run(s.add_profile_sketch, [{"points": [[0, 0], [60, 0]]}, {"points": [[30, -20], [30, 20]]}, {"points": [[80, -20], [80, 20]]}], name="Sk", quiet=True); [run(s.delete_sketch_relation, "Sk", 0, quiet=True) for _ in run(s.list_sketch_relations, "Sk", quiet=True)["relations"]]
    r = run(s.trim_sketch, "Sk", [30, 15, 0]); check("trimmed", near(length(), 60 + 20 + 40)); r = run(s.extend_sketch, "Sk", [58, 0, 0]); check("extended", near(length(), 80 + 20 + 40), length()); r = run(s.split_sketch, "Sk", [80, 5, 0]); check("split", len(segs()) == 4 and near(length(), 140)); fails("nothing there", s.trim_sketch, "Sk", [200, 200, 0]); end()
if section("copies"):
    run(s.add_profile_sketch, [{"points": [[10, 5], [30, 5], [30, 15], [10, 15]], "closed": True}, {"points": [[0, -50], [0, 50]], "kind": "centerline"}], name="Sk", quiet=True); [run(s.delete_sketch_relation, "Sk", 0, quiet=True) for _ in run(s.list_sketch_relations, "Sk", quiet=True)["relations"]]
    r = run(s.mirror_sketch, "Sk", [0, 20, 0]); check("mirrored", r["closed_regions"] == 2 and near(min(g["start_mm"][0] for g in segs()), -30)); r = run(s.extrude_sketch, "Sk", 5); check("two pads", near(vol(), 2 * 200 * 5)); end()
    run(s.new_part, quiet=True); raw([[0, 0], [10, 0], [10, 6], [0, 6]], True); r = run(s.pattern_sketch, "Sk", 4, 15, 2, 12); check("grid of 8", r["closed_regions"] == 8, r); r = run(s.extrude_sketch, "Sk", 5); check("eight pads", near(vol(), 8 * 60 * 5)); end()
    run(s.new_part, quiet=True); raw([[20, -2], [30, -2], [30, 2], [20, 2]], True); r = run(s.pattern_sketch, "Sk", 6, circular=True); check("ring of 6", r["closed_regions"] == 6 and near(max(g["end_mm"][0] for g in segs()), math.dist([0, 0], [30, 2]), .01) is not None, r); r = run(s.extrude_sketch, "Sk", 5); check("six pads", near(vol(), 6 * 40 * 5)); end()
    run(s.new_part, quiet=True); raw([[0, 0], [10, 0], [10, 6], [0, 6]], True); r = run(s.move_in_sketch, "Sk", [20, 10, 0]); check("moved", segs()[0]["start_mm"][:2] == [20, 10], segs()[0]); r = run(s.move_in_sketch, "Sk", rotate_deg=90); check("turned", near(segs()[0]["start_mm"][0], -10) and near(segs()[0]["start_mm"][1], 20), segs()[0]); r = run(s.move_in_sketch, "Sk", scale=2, centre_mm=[-10, 20, 0]); check("scaled", near(r["length_mm"], 64)); r = run(s.move_in_sketch, "Sk", [50, 0, 0], copy=True); check("copied", r["closed_regions"] == 2); end()
if section("relations"):
    raw([[1, 1], [30, 3], [32, 20]]); r = run(s.add_sketch_relation, "Sk", "horizontal", ["#0"]); check("horizontal", near(segs()[0]["start_mm"][1], segs()[0]["end_mm"][1])); r = run(s.add_sketch_relation, "Sk", "perpendicular", ["#0", "#1"]); r = run(s.add_sketch_relation, "Sk", "equal", ["#0", "#1"]); a, b = segs(); check("square corner, equal sides", near(math.dist(a["start_mm"], a["end_mm"]), math.dist(b["start_mm"], b["end_mm"])) and near(b["start_mm"][0], b["end_mm"][0]))
    r = run(s.add_sketch_relation, "Sk", "coincident", ["#0:start", "origin"]); check("on the origin", segs()[0]["start_mm"] == [0, 0, 0], segs()[0]); r = run(s.add_sketch_dimension, "Sk", ["#0"], 25, "side"); check("dimension", r["ok"] and r["dimension"]["value"] == 25 and r["status"] == "fully defined" and near(length(), 50), r); fails("a second one refused", s.add_sketch_dimension, "Sk", ["#1"], 30)
    r = run(s.list_sketch_relations, "Sk"); k = [x["number"] for x in r["relations"] if x["relation"] == "equal"]; check("list", len(k) == 1 and [x["of"] for x in r["relations"] if x["relation"] == "equal"] in ([["#0", "#1"]], [["#1", "#0"]]), r); r = run(s.delete_sketch_relation, "Sk", k[0]); check("deleted", r["deleted"] == "equal" and r["status"] != "fully defined"); fails("unknown relation", s.add_sketch_relation, "Sk", "magic", ["#0"]); end()
    run(s.new_part, quiet=True); raw([[5, 5], [40, 5], [40, 25], [5, 25]], True); r = run(s.define_sketch, "Sk"); check("defined by SolidWorks", r["ok"] and r["status"] == "fully defined" and near(length(), 110), r.get("status")); end()
    run(s.new_part, quiet=True); raw([[5, 5], [40, 5], [40, 25], [5, 25]], True, plane="right", offset=12); g = segs(); r = run(s.add_sketch_dimension, "Sk", [[(p + q) / 2 for p, q in zip(g[0]["start_mm"], g[0]["end_mm"])]], 50); check("dimension on another plane", r["ok"] and near(math.dist(segs()[0]["start_mm"], segs()[0]["end_mm"]), 50), r); end()
if section("check"):
    raw([[0, 0], [60, 0], [60, 40], [0, 40]]); r = run(s.check_sketch, "Sk"); check("open contour found", not r["fits"] and len(r["loose_ends"]) == 2 and "open" in r["problem"], r); end()
    run(s.new_part, quiet=True); run(s.add_profile_sketch, [{"points": [[0, 0], [60, 0], [60, 40], [0, 40]]}, {"points": [[0, 40], [0, 0.05]]}], name="Sk", quiet=True); r = run(s.check_sketch, "Sk"); check("small gap found", not r["fits"] and near(r["loose_ends"][0]["gap_mm"], .05), r); end()
    run(s.new_part, quiet=True); raw([[0, 0], [60, 0], [60, 40], [0, 40]], True); r = run(s.check_sketch, "Sk"); check("good one", r["fits"] and "loose_ends" not in r); r = run(s.set_construction, "Sk", ["#0"]); check("helper line", r["segments"] == {"line": 3}); r = run(s.check_sketch, "Sk", "sweep_path"); check("open as a path", r["fits"], r); end()
if section("planes"):
    r = run(s.add_conic_sketch, [0, 50], [50, 50], [50, 0], 2 ** .5 - 1); check("conic, a quarter circle", near(r["length_mm"], pi * 25, 1e-4) and near(math.hypot(*r["shoulder_mm"]), 50, 1e-5), r); r = run(s.add_conic_sketch, [0, 50], [50, 50], [50, 0], .5, name="Par"); check("parabola", near(r["shoulder_mm"][0], 37.5) and near(r["shoulder_mm"][1], 37.5)); fails("rho out of range", s.add_conic_sketch, [0, 0], [1, 1], [2, 0], 1.2); end()
    run(s.new_part, quiet=True); raw([[0, 0], [20, 0], [20, 10], [0, 10]], True); run(s.extrude_sketch, "Sk", 5, quiet=True); r = run(s.move_sketch_to_plane, "Sk", "top", 30); check("moved to another plane", r["ok"] and near(sorted(size())[0], 5) and near(size()[1], 5), size()); end()
finish()
