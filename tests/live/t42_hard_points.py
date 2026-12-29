"""Hard points, axes and frames among others on the same line of sight, read back from SolidWorks itself.
Name sections: t42_hard_points.py points pairs axis frame refused"""
from common import *
def look(view): s._model.ShowNamedView2(f"*{view}", -1); s._model.ViewZoomtofit2()
def held(feature, kind): return s._mod.__dict__[kind](s._feature_by_name(feature).GetSpecificFeature2()._oleobj_)
def spot(feature): return [c * 1000 for c in s._mod.IMathPoint(held(feature, "IRefPoint").GetRefPoint()._oleobj_).ArrayData]
def off_axis(feature, *points):  # the farthest of the points from the axis, mm
    e = [c * 1000 for c in held(feature, "IRefAxis").GetRefAxisParams()]; d = [b - a for a, b in zip(e[:3], e[3:])]
    def gap(p): v = [b - a for a, b in zip(e[:3], p)]; return math.hypot(*(v[i - 2] * d[i - 1] - v[i - 1] * d[i - 2] for i in range(3))) / math.hypot(*d)
    return max(gap(p) for p in points)
def frame(feature): return list(s._mod.IMathTransform(s._ext().GetCoordinateSystemTransformByName(feature)._oleobj_).ArrayData)
VIEWS = ("Front", "Right", "Top", "Trimetric")
if section("points"):  # one behind the other, seen from the front
    look("Front")
    for name, p in (("Near", [100, 50, 3000]), ("Far", [100, 50, 0]), ("Between", [100, 50, 1200])):
        r = run(s.add_reference_point, p, name); check(f"point {name}", r["ok"] and math.dist(spot(name), p) < 1e-3, r["ok"] and spot(name))
    end()
if section("pairs"):  # left and right hard points cover each other from the side
    wanted = {f"{side}{i}{view[:2]}": [y * 610 + VIEWS.index(view) * 7, 200 + 90 * (i % 3), 400 * i] for view in VIEWS for i in range(3) for side, y in (("R", 1), ("L", -1))}
    for view in VIEWS:
        look(view)
        for name, p in wanted.items():
            if name.endswith(view[:2]): run(s.add_reference_point, p, name, quiet=True)
    wrong = {n: round(math.dist(spot(n), p), 3) for n, p in wanted.items() if n not in names() or math.dist(spot(n), p) > 1e-3}
    check(f"{len(wanted)} hard points", not wrong, wrong); end()
if section("axis"):  # each through the middle of a line that was there first
    run(s.add_3d_sketch, [[-1000, -600, 0], [1000, 600, 0]], False, name="Across", quiet=True); run(s.add_3d_sketch, [[-900, 500, -700], [900, -500, 700]], False, name="Slanted", quiet=True)
    for view in VIEWS:
        look(view)
        for along, d in (("X", [1, 0, 0]), ("Y", [0, 1, 0]), ("Z", [0, 0, 1])):
            name, a, b = f"{along}_{view}", [-300 * c for c in d], [300 * c for c in d]
            r = run(s.add_axis, a, b, name=name, quiet=True); check(f"axis {along}, {view} view", r["ok"] and off_axis(name, a, b) < 1e-3, r["ok"] and off_axis(name, a, b))
    end()
if section("frame"):  # its origin and both its axes covered
    run(s.add_3d_sketch, [[125, 100, -400], [125, 100, 900]], False, name="Cover", quiet=True); run(s.add_3d_sketch, [[125, 60, 900], [125, 140, 900]], False, name="Cover2", quiet=True); run(s.add_reference_point, [100, 100, 900], "Before", quiet=True)
    for view in VIEWS:
        look(view); name = f"CS_{view}"; r = run(s.add_coordinate_system, [100, 100, 0], [1, 0, 0], [0, 0, -1], name); m = r["ok"] and frame(name)
        check(f"frame, {view} view", m and math.dist([c * 1000 for c in m[9:12]], [100, 100, 0]) < 1e-3 and math.dist(m[:9], [1, 0, 0, 0, 0, -1, 0, 1, 0]) < 1e-5, m)
    k = .5 ** .5
    for name, x, y, axes in (("Turned", [1, 1, 0], [-1, 1, 0], [k, k, 0, -k, k, 0, 0, 0, 1]), ("Not square: Y counts", [1, 0, 0], [1, 1, 0], [k, -k, 0, k, k, 0, 0, 0, 1])):
        r = run(s.add_coordinate_system, [-7000, 30, 2], x, y, name); m = r["ok"] and frame(name); check(name, m and math.dist(m[:9], axes) < 1e-5, m)
    end()
if section("refused"):  # nothing may stay behind
    from sw_aero_mcp import session_more
    fails("X and Y the same way", s.add_coordinate_system, [0, 0, 0], [1, 0, 0], [-2, 0, 0]); fails("no length", s.add_axis, [1, 2, 3], [1, 2, 3])
    held_mm, session_more.PLACED_MM = session_more.PLACED_MM, -1.0  # now every place counts as wrong
    for fn, *a in ((s.add_reference_point, [1, 2, 3]), (s.add_axis, [0, 0, 0], [0, 0, 9]), (s.add_coordinate_system, [1, 2, 3])):
        r = fails(f"{fn.__name__} off its place", fn, *a); check(f"{fn.__name__} says so", "away from where it was asked for" in r["error"], r["error"])
    session_more.PLACED_MM = held_mm; end()
finish()
