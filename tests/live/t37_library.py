"""Libraries. Name sections: t37_library.py search toolbox sweep feature profile"""
from common import *
def item(q): return run(s.search_library, q, quiet=True)["found"][0]["item"]
def bb(r): b = r["bounding_box_mm"]; return sorted(b["size_mm"])
if section("search"):
    r = run(s.search_library, "iso 4762"); check("toolbox", r["ok"] and r["count"] >= 1, r); r = run(s.search_library, "", "forming tools"); check("forming tools", r["count"] > 10); r = run(s.search_library, "ansi pipe", "profiles"); check("profiles", r["count"] >= 2, r); r = run(s.search_library, "slot", "features"); check("features", r["count"] >= 2, r); fails("no such kind", s.search_library, "", "planes"); i = item("ISO 4762"); r = run(s.library_sizes, i); check("sizes", "M6" in r["sizes"], r); r = run(s.library_sizes, i, "M6"); check("lengths", "20" in r["lengths"] and r["dimensions_mm"]["Head_dia"] == 10, r)
if section("toolbox"):
    i = next(f["item"] for f in run(s.search_library, "iso 4762", quiet=True)["found"] if f["standard"] == "ISO"); p = os.path.join(D, "m6x20.sldprt"); r = run(s.make_standard_part, i, "M6", p, 20); check("M6 x 20 socket screw", r["ok"] and near(bb(r)[2], 26, .01) and near(bb(r)[0], 10, .05), r); fails("no such size", s.make_standard_part, i, "M7", os.path.join(D, "x1.sldprt")); fails("no such length", s.make_standard_part, i, "M6", os.path.join(D, "x2.sldprt"), 21); check("nothing left", not os.path.exists(os.path.join(D, "x2.sldprt"))); close_all()
    i = item("mil hex nut 35649"); r = run(s.make_standard_part, i, "1/4-20", os.path.join(D, "nut.sldprt")); check("MIL nut", r["ok"] and r["units"] == "inch" and near(bb(r)[1], .4375 * 25.4, .3), r); close_all()
    for q, n in (("iso radial ball bearing", 1), ("skf radial ball", 1), ("as568", 1), ("iso 7089", 0), ("iso cotter", 0), ("iso spur gear", 0)):
        f = run(s.search_library, q, quiet=True)["found"]; i = f[0]["item"] if f else None
        if i is None: print("   none:", q); continue
        z = run(s.library_sizes, i, quiet=True)["sizes"]; r = run(s.library_sizes, i, z[len(z) // 2], quiet=True); L = float(r["lengths"][0]) if "lengths" in r else None; r = run(s.make_standard_part, i, z[len(z) // 2], os.path.join(D, q.replace(" ", "_") + ".sldprt"), L); check(q, r["ok"], r); print("  ", q, z[len(z) // 2], L, bb(r) if r["ok"] else ""); close_all()
if section("sweep"):  # a sample of the whole Toolbox: most of it must come out
    every = run(s.search_library, "", "toolbox", 5000, quiet=True)["found"][::113]; good, bad = 0, []
    for n, f in enumerate(every):
        z = run(s.library_sizes, f["item"], quiet=True).get("sizes") or [""]; z = z[len(z) // 2]; r = run(s.library_sizes, f["item"], z, quiet=True); L = float(r["lengths"][len(r["lengths"]) // 2]) if "lengths" in r else None
        r = run(s.make_standard_part, f["item"], z, os.path.join(D, f"any{n}.sldprt"), L, quiet=True); good += r["ok"]; r["ok"] or bad.append((f["standard"], f["title"], z, L, r["error"][:90])); close_all()
    print("  ", good, "of", len(every), *bad, sep="\n   "); check("sample of the Toolbox", good >= .8 * len(every))
if section("feature"):
    run(s.new_part, quiet=True); run(s.add_box, 100, 60, 20, quiet=True); r = run(s.insert_library_feature, "metric/slots/straight slot", [50, 30, 20], "8.1 X 16.2", [[50, 60, 20], [0, 30, 20]], [30, 40]); check("slot", r["ok"] and near(-r["volume_change_mm3"], (8.1 * 16.2 + math.pi * 4.05 ** 2) * 20, .1), r); fails("no such size", s.insert_library_feature, "metric/slots/straight slot", [50, 5, 20], "8 X 8"); fails("two offsets", s.insert_library_feature, "metric/slots/straight slot", [50, 5, 20], None, [[50, 60, 20], [0, 30, 20]], [5]); end()
    run(s.new_part, quiet=True); run(s.add_box, 100, 60, 20, quiet=True); run(s.add_hole, 10, 50, 30, quiet=True); z = run(s.library_sizes, next(f["path"] for f in run(s.search_library, "metric bore deep keyway", "features", quiet=True)["found"]))["sizes"]; r = run(s.insert_library_feature, "bore with deep pattern keyway din 6886 p1", [5, 30, 20], next(c for c in z if c.endswith("20")), [[55, 30, 20]]); check("keyway", r["ok"] and r["volume_change_mm3"] < 0, r); close_all()
if section("profile"):
    p = next(f["path"] for f in run(s.search_library, "ansi inch/pipe", "profiles", quiet=True)["found"]); z = run(s.library_sizes, p)["sizes"]; run(s.new_part, quiet=True); run(s.add_3d_sketch, [[0, 0, 0], [300, 0, 0]], spline=False, name="A", quiet=True); r = run(s.add_structural_member, "A", p); check("size asked for", not r["ok"] and "size is one of" in r["error"], r); r = run(s.add_structural_member, "A", p, size=z[0]); check(f"pipe {z[0]}", r["ok"], r); a = size(); end(); run(s.new_part, quiet=True); run(s.add_3d_sketch, [[0, 0, 0], [300, 0, 0]], spline=False, name="A", quiet=True); r = run(s.add_structural_member, "A", p, size=z[-1]); check(f"pipe {z[-1]} is bigger", r["ok"] and size()[1] != a[1], (a, size())); close_all()
finish()
