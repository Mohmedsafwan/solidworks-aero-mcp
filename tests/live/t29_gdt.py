"""Live test of the GD&T tools (batch 8), on drawings and on the part. Needs SolidWorks running."""
from common import *  # noqa: F403
import re
def plate(name="plate", keep=False):
    """100 x 60 x 20 with four holes of 8 and a bore of 25; saved, its path."""
    run(s.new_part, quiet=True); box(100, 60, 20)
    for d, x, y in ((8, 10, 10), (8, 90, 10), (8, 90, 50), (8, 10, 50), (25, 50, 30)): run(s.add_hole, d, x, y, quiet=True)
    p = os.path.join(D, name + ".sldprt"); run(s.save_part, p, quiet=True); return p
def drawing(p): run(s.new_drawing, p, model_dimensions=False, quiet=True); return [v["name"] for v in run(s.list_drawing_views, quiet=True)["views"]]
def items(kind=None): return [i for i in run(s.list_gdt, quiet=True)["items"] if kind in (None, i["kind"])]
def refused(what, fn, *a, **k): n = len(items()); fails(what, fn, *a, **k); check(what + ": nothing left behind", len(items()) == n)
def pdf(n): p = os.path.join(D, n); r = run(s.save_drawing, p, quiet=True); print("    pdf at", p, r.get("ok"))
def picture(n): p = os.path.join(D, n); r = run(s.screenshot, p, quiet=True); print("    picture at", p, r.get("ok"))

if section("symbols", False):
    f = drawing(plate("sym"))[0]
    from sw_aero_mcp.gdt_math import CHARACTERISTICS
    for i, name in enumerate(CHARACTERISTICS):
        need = [] if CHARACTERISTICS[name][1] == "form" else ["A"]
        r = run(s.add_gtol, name, 0.05 + i / 100, 200 + 60 * (i % 3), 40 + 12 * (i // 3), need, quiet=True)
        check(name, r["ok"] and r["frames"][0]["characteristic"] == name, r.get("reads"))
    pdf("symbols.pdf"); close_all()
if section("drawing", False):
    f, *others = drawing(plate("dwg")); print("   ", f, others)
    r = run(s.add_datum, "A", f, [50, 0, 20], x_mm=100, y_mm=30); check("datum", r["ok"] and r["datum"] == "A")
    r = run(s.add_datum, "a", f, [0, 30, 20]); check("same letter warns", r["ok"] and "warning" in r); r = run(s.undo); check("undo of a datum refused, not of what came before", not r["ok"] and "add_datum" in r["error"]); r = run(s.delete_gdt, items("datum")[1]["name"]); check("delete a datum", r["ok"] and len(items("datum")) == 1)
    r = run(s.add_datum, "B", f, [0, 30, 20]); check("second datum", r["ok"])
    refused("datum letter I refused", s.add_datum, "I", f, [0, 30, 20])
    r = run(s.add_gtol, "perpendicularity", 0.1, 30, 200, ["A"], view=f, model_point_mm=[0, 45, 20]); check("frame with a leader", r["ok"] and r["frames"][0]["datums"] == ["A"], r.get("reads"))
    d = run(s.add_drawing_dimension, f, [[14, 10, 20]], quiet=True); print("   ", d); dim = d.get("dimension")
    r = run(s.add_gtol, "position", 0.2, datums=["A", "B(M)"], diameter=True, dimension=dim, modifier="mmc", projected_mm=12, second={"tolerance_mm": 0.1, "datums": ["A"]}, text_above="4X"); pos = r.get("name")
    check("composite position under a dimension", r["ok"] and len(r["frames"]) == 2 and r["frames"][0] == {"characteristic": "position", "tolerance_mm": 0.2, "diameter": True, "modifier": "mmc", "datums": ["A", "B(M)"], "projected_mm": 12.0} and r.get("text_above") == "4X", r.get("reads"))
    r = run(s.add_gtol, "profile_surface", 0.3, 180, 200, ["A", "B"], view=f, model_point_mm=[70, 60, 20], all_around=True); check("profile all around", r["ok"], r.get("reads"))
    r = run(s.add_gtol, "flatness", 0.4, 250, 200, modifier="free_state", view=f, model_point_mm=[100, 40, 20]); check("free state", r["ok"] and r["frames"][0]["modifier"] == "free_state", r.get("reads"))
    r = run(s.add_gtol, "profile_line", 0.3, 250, 180, ["A-B"], view=f, model_point_mm=[100, 20, 20], between=["X", "Y"], text_below="SEE NOTE 2"); check("between two points, common datum", r["ok"] and r["frames"][0]["datums"] == ["A-B"] and r.get("text_below") == "SEE NOTE 2", r.get("reads"))
    refused("flatness with a datum refused", s.add_gtol, "flatness", 0.1, 50, 50, ["A"]); refused("off the sheet refused", s.add_gtol, "flatness", 0.1, 900, 50)
    refused("no edge there refused", s.add_gtol, "flatness", 0.1, 50, 50, view=f, model_point_mm=[30, 30, 20]); refused("wider second line refused", s.add_gtol, "position", 0.1, 50, 50, ["A"], second={"tolerance_mm": 0.2}); refused("unknown dimension refused", s.add_gtol, "position", 0.1, datums=["A"], dimension="RD9@Nope")
    r = run(s.edit_gtol, pos, tolerance_mm=0.25, datums=["A", "B"], projected_mm=0); check("edit a frame", r["ok"] and r["frames"][0]["tolerance_mm"] == 0.25 and r["frames"][0]["datums"] == ["A", "B"] and r["frames"][0]["projected_mm"] is None and r["frames"][1]["tolerance_mm"] == 0.1, r.get("reads"))
    r = run(s.edit_gtol, pos, tolerance_mm=0.12, frame=2, text_above=""); check("edit the second line", r["ok"] and r["frames"][1]["tolerance_mm"] == 0.12 and "text_above" not in r, r.get("reads")); refused("edit to nonsense refused", s.edit_gtol, pos, characteristic="flatness"); refused("third line refused", s.edit_gtol, pos, tolerance_mm=1, frame=3)
    r = run(s.check_gdt); check("check finds the missing basic dimensions", r["ok"] and any("basic" in x["problem"] for x in r["findings"]) and not r["clean"])
    b = run(s.add_drawing_dimension, f, [[14, 10, 20], [86, 10, 20]], "horizontal", quiet=True)["dimension"]; run(s.set_tolerance, b, "basic", quiet=True); r = run(s.check_gdt); check("check is clean", r["ok"] and r["clean"] and r["basic_dimensions"] == 1, r.get("findings"))
    n = len(items()); run(s.add_gtol, "flatness", 0.1, 330, 40, quiet=True); r = run(s.undo); check("undo of a frame", r["ok"] and len(items()) == n); r = run(s.add_gtol, "flatness", 0.1, 330, 40); n = r["name"]; r = run(s.check_gdt); check("frame without a leader is found", r["ok"] and [x["where"] for x in r["findings"]] == [n]); run(s.delete_gdt, n, quiet=True)
    r = run(s.add_general_tolerance_note, 20, 20, None, 0.1, 0.5, 0.3, ["A", "B"]); check("general tolerance note", r["ok"]); r = run(s.add_general_tolerance_note, 150, 20, "mK"); check("ISO 2768 note", r["ok"] and "2768-mK" in r["text"]); refused("no such class refused", s.add_general_tolerance_note, 50, 50, "q")
    pdf("dwg.pdf"); r = run(s.delete_gdt, "all"); check("delete all", r["ok"] and r["left"] == 0 and not items()); fails("nothing left to delete refused", s.delete_gdt, "all"); close_all()
if section("targets", False):
    vs = drawing(plate("target")); f = vs[0]
    for lab, pt, at, sh, sz, mv in (("A1", [30, 45, 20], (60, 210), "point", None, ""), ("A2", [70, 45, 20], (170, 210), "circle", [6], ""), ("A3", [50, 8, 20], (150, 60), "rectangle", [10, 5], "horizontal")):
        r = run(s.add_datum_target, lab, f, pt, *at, sh, sz, mv); check(f"datum target {lab}", r["ok"] and r["label"] == lab)
    refused("same target again refused", s.add_datum_target, "A1", f, [30, 45, 20], 60, 180); refused("circle without size refused", s.add_datum_target, "A4", f, [30, 45, 20], 60, 180, "circle"); refused("beside the part refused", s.add_datum_target, "A4", f, [130, 45, 20], 60, 180)
    run(s.add_gtol, "perpendicularity", 0.1, 250, 200, ["A"], quiet=True); r = run(s.check_gdt); check("targets make the datum", r["ok"] and not any("not on any" in x["problem"] for x in r["findings"])); check("listed", [i["label"] for i in items("datum_target")] == ["A1", "A2", "A3"], items("datum_target")); pdf("targets.pdf"); r = run(s.delete_gdt, items("datum_target")[0]["name"]); check("delete a target", r["ok"] and len(items("datum_target")) == 2); close_all()
if section("part", False):
    p = plate("mbd"); r = run(s.add_part_gtol, "flatness", 0.05, [30, 45, 20]); check("in an inch part", r["ok"] and "note" in r and r["frames"][0]["tolerance_mm"] == 0.05, r.get("reads")); run(s.save_part, p, quiet=True); drawing(p); refused("inch frames into a mm drawing refused", s.insert_part_tolerances); run(s.close_drawing, quiet=True); run(s.open_part, p, quiet=True)
    r = run(s.set_units, "mmgs"); check("units take the frames along", r["ok"] and r.get("frames_converted") == 1 and items()[0]["frames"][0]["tolerance_mm"] == 0.05, items()[0]["reads"]); r = run(s.delete_gdt, "all"); check("delete it", r["ok"])
    refused("frame before its datum refused", s.add_part_gtol, "perpendicularity", 0.1, [0, 30, 10], ["A"])
    r = run(s.add_part_datum, "A", [50, 0, 10]); check("datum on a face", r["ok"] and r["datum"] == "A"); r = run(s.add_part_datum, "B", [0, 30, 10]); check("second datum", r["ok"]); r = run(s.add_part_datum, "C", [30, 45, 20]); check("third datum", r["ok"]); refused("same datum refused", s.add_part_datum, "A", [100, 30, 10]); refused("no face there refused", s.add_part_datum, "D", [150, 30, 10])
    refused("mmc before the size refused", s.add_part_gtol, "position", 0.2, [14, 10, 10], ["C", "A", "B"], True, "mmc")
    r = run(s.add_part_dimension, [14, 10, 10], 0.1); check("size of four holes", r["ok"] and r.get("times") == 4 and r["value_mm"] == 8 and r["plus_minus"] == 0.1, r); r = run(s.add_part_dimension, [62.5, 30, 10], fit="H7"); check("fit on a bore", r["ok"] and r["fit"] == "H7" and (r["plus"], r["minus"]) == (0.021, 0) and r["value_mm"] == 25, r)
    r = run(s.add_part_gtol, "position", 0.2, [14, 10, 10], ["C", "A", "B"], True, "mmc"); pos = r.get("name"); check("position of the holes", r["ok"] and r["frames"][0]["modifier"] == "mmc", r.get("reads")); r = run(s.add_part_gtol, "position", 0.1, [62.5, 30, 10], ["C", "A", "B"], True, projected_mm=15); check("projected zone on the bore", r["ok"] and r["frames"][0]["projected_mm"] == 15, r.get("reads"))
    r = run(s.add_part_gtol, "flatness", 0.05, [30, 45, 20]); check("flatness", r["ok"], r.get("reads")); r = run(s.add_part_gtol, "perpendicularity", 0.1, [50, 0, 10], ["C"]); check("perpendicularity", r["ok"], r.get("reads"))
    r = run(s.add_part_dimension, [100, 30, 10], 0.2, 0.1, to_face_mm=[0, 30, 10]); check("distance between faces", r["ok"] and r["value_mm"] == 100 and r["plus"] == 0.2 and r["minus"] == -0.1, r); refused("size of a flat face refused", s.add_part_dimension, [50, 60, 10], 0.1); refused("free state refused", s.add_part_gtol, "flatness", 0.1, [50, 60, 10], modifier="free_state")
    r = run(s.edit_gtol, pos, tolerance_mm=0.3, modifier=""); check("edit a frame of the part", r["ok"] and r["frames"][0]["tolerance_mm"] == 0.3 and r["frames"][0]["modifier"] == "", r.get("reads")); refused("edit to a missing datum refused", s.edit_gtol, pos, datums=["Z"]); check("still as it was", next(i for i in items() if i["name"] == pos)["frames"][0]["datums"] == ["C", "A", "B"])
    r = run(s.list_gdt); check("list", r["ok"] and r["datums"] == ["A", "B", "C"] and r["count"] == 10, r.get("count")); r = run(s.check_gdt); check("check", r["ok"] and not any(x["level"] == "error" for x in r["findings"]) and r["faces"] == 11, r); picture("part.png")
    run(s.save_part, p, quiet=True); vs = drawing(p); r = run(s.insert_part_tolerances); check("into the drawing", r["ok"] and r["added"] >= 8, r); got = items(); check("frames came along", sum(i["kind"] == "frame" for i in got) >= 3, [i.get("reads") or i.get("label") for i in got]); fr = next((i["name"] for i in got if i["kind"] == "frame"), "none"); refused("changing it in the drawing refused", s.edit_gtol, fr, tolerance_mm=1); refused("a second time refused", s.insert_part_tolerances); pdf("mbd.pdf"); r = run(s.edit_gtol, fr, place_mm=[60, 230]); check("moving it on the sheet", r["ok"] and r["at_mm"] == [60, 230]); run(s.close_drawing, quiet=True)
    run(s.open_part, p, quiet=True); n = len(items()); r = run(s.delete_gdt, pos); check("delete one on the part", r["ok"] and len(items()) == n - 1); r = run(s.delete_gdt, "all"); check("delete all on the part", r["ok"] and not items()); close_all()
if section("both", False):
    p = plate("both"); run(s.set_units, "mmgs", quiet=True); run(s.add_part_datum, "A", [50, 0, 10], quiet=True); run(s.add_part_gtol, "flatness", 0.05, [30, 45, 20], quiet=True); run(s.save_part, p, quiet=True); run(s.new_drawing, p, quiet=True)
    n = run(s.list_drawing_dimensions, quiet=True)["count"]; r = run(s.insert_part_tolerances); check("design dimensions stay", r["ok"] and n > 3 and run(s.list_drawing_dimensions, quiet=True)["count"] == n and len(items()) == 2, n); r = run(s.check_gdt); check("check in the drawing", r["ok"] and not any("nothing" in x["problem"] for x in r["findings"])); r = run(s.delete_gdt, "all"); check("delete what came from the part", r["ok"] and not items()); close_all()
if section("scheme", False):
    plate("auto"); faces = [[30, 45, 20], [50, 0, 10], [0, 30, 10]]; r = run(s.auto_tolerance_part, faces, size_mm=0.15, position_mm=0.25); check("geometric scheme", r["ok"] and r["datums"] == ["A", "B", "C"] and r["frames"] and r["faces_with_tolerance"] == r["faces"], r); got = items(); check("sizes at 0.15", all(i["plus_minus"] == 0.15 for i in got if i["kind"] == "dimension" and "plus_minus" in i)); check("positions at 0.25", all(abs(i["frames"][0]["tolerance_mm"] - 0.25) < 1e-3 for i in got if i["kind"] == "frame" and i["frames"][0]["characteristic"] == "position"), [i.get("reads") for i in got if i["kind"] == "frame"]); picture("auto.png")
    fails("a second scheme refused", s.auto_tolerance_part, faces); r = run(s.auto_tolerance_part, faces, "plus_minus", replace=True); check("plus-minus scheme", r["ok"] and r["sizes"], r); fails("no face there refused", s.auto_tolerance_part, [[300, 0, 0]], replace=True); check("the scheme is still there", len(items()) > 0); close_all()
    run(s.new_part, quiet=True); run(s.set_units, "mmgs", quiet=True); sketch([[0, 0], [20, 0], [20, 30], [12, 30], [12, 70], [0, 70]], name="Prof"); run(s.revolve_sketch, "Prof", "y", quiet=True); r = run(s.auto_tolerance_part, [[20, 15, 0], [15, 0, 0]], shape="turned"); check("turned scheme", r["ok"] and r["frames"], r); picture("turned.png"); close_all()
finish()
