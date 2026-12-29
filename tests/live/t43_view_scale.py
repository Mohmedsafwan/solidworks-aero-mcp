"""What is drawn inside a view that is not 1:1, and the model items of a welded part. Where things ended up is read
back from SolidWorks itself, in sheet mm. Name sections: t43_view_scale.py section detail turned window weld items"""
from common import *
from solidworks_mcp import binding
HOLE = [300, 160, 40]  # its centre on the front of the plate, part mm
WELD_SYMBOL, WELD_BEAD, KINDS = 8, 17, {"datums": 2, "gtol": 5, "surface_finish": 7, "notes": 6}  # swAnnotationType_e
def mm(values): return [c * 1000 for c in values]
def close(a, b, tol=0.02): return len(a) == len(b) and all(abs(p - q) <= tol for p, q in zip(a, b))
def plate():  # 400 x 240 x 40 with a hole of 60
    run(s.new_part, quiet=True); box(400, 240, 40); run(s.add_hole, 60, HOLE[0], HOLE[1], quiet=True)
    p = os.path.join(D, "plate.sldprt"); run(s.save_part, p, quiet=True); return p
def drawing(p, scale, angle=None):
    run(s.new_drawing, p, model_dimensions=False, quiet=True); f = run(s.list_drawing_views, quiet=True)["views"][0]["name"]
    r = run(s.adjust_view, f, x_mm=130, y_mm=140, scale=scale, angle_deg=angle, quiet=True); check(f"view at {scale[0]}:{scale[1]}", r["ok"] and r["view"]["scale"] == scale, r["view"]["scale"]); return f
def view(name): return s._view(s._drawing()[1], name)
def outline(name): return mm(view(name).GetOutline())
def cut(name):  # where the two arrows of the last cutting line stand on the sheet, 2 mm inside its ends
    lines = view(name).GetSectionLines(); a = mm(binding.wrap(lines[-1] if isinstance(lines, tuple) else lines, s._mod.IDrSection).GetArrowInfo()); return a[3:5], a[9:11]
def circle(name): i = mm(view(name).GetDetailCircleInfo2()); return i[2:4], math.dist(i[2:4], i[5:7])  # centre, radius
def pdf(n): p = os.path.join(D, n); run(s.save_drawing, p, quiet=True); print("    pdf at", p)
def circles():  # (x, y, radius) of every circle on the sheet, from an export: SolidWorks does not give a window's outline
    p = os.path.join(D, "circles.dxf"); run(s.save_drawing, p, quiet=True); lines = [x.strip() for x in open(p, errors="ignore")]; out, kind = [], None
    for code, value in zip(lines[::2], lines[1::2]):
        if code == "0": kind = value; kind == "CIRCLE" and out.append({})
        elif kind == "CIRCLE" and code in ("10", "20", "40"): out[-1].setdefault(code, float(value))
    return [[c["10"], c["20"], c["40"]] for c in out]
def added(kind, number, **k):
    """Inserted by the tool, and how many symbols of that sort the views have more of."""
    count = lambda: sum(int(binding.wrap(a, s._mod.IAnnotation).GetType()) == number for v in s._views(s._drawing()[1]) for a in v.GetAnnotations() or ())
    before = count(); r = run(s.insert_model_items, [kind], **k); return r.get("inserted"), count() - before

SCALES = ([1, 5], [1, 10], [1, 2])
if section("section", False):
    p = plate()
    for scale in SCALES:
        f = drawing(p, scale); x0, y0, x1, y1 = outline(f); hx, hy = s._sheet_xy(f, HOLE)
        r = run(s.add_section_view, f, "horizontal", hy - (y0 + y1) / 2, "A", 130, 40); a, b = cut(f) if r["ok"] else ([], [])
        check("cutting line through the hole", close(a, [x0 - 3, hy]) and close(b, [x1 + 3, hy]), (a, b, hy))
        name = r["view"]["name"]; o = outline(name); check("section as long as the plate", near(o[2] - o[0], x1 - x0), o)
        pdf(f"section{scale[1]}.pdf"); run(s.close_drawing, quiet=True)
        f = drawing(p, scale); r = run(s.add_section_view, f, "vertical", hx - (x0 + x1) / 2, "A", 300, 140); a, b = cut(f) if r["ok"] else ([], [])
        check("upright cutting line", near(a[0], hx) and near(b[0], hx) and close(sorted((a[1], b[1])), [y0 - 3, y1 + 3]), (a, b, hx)); run(s.close_drawing, quiet=True)
    close_all()
if section("detail", False):
    p = plate()
    for scale in SCALES:
        f = drawing(p, scale); c = list(s._sheet_xy(f, HOLE)); r = run(s.add_detail_view, f, c, 8, 1.0, "B", 330, 60); got = circle(f) if r["ok"] else ([], 0)
        check("detail circle round the hole", close(got[0], c) and near(got[1], 8), (got, c)); pdf(f"detail{scale[1]}.pdf"); run(s.close_drawing, quiet=True)
    close_all()
if section("turned", False):  # the view's sketch turns with it
    f = drawing(plate(), [1, 5], 30); x0, y0, x1, y1 = outline(f); hx, hy = s._sheet_xy(f, HOLE)
    r = run(s.add_section_view, f, "horizontal", hy - (y0 + y1) / 2, "A", 130, 40); a, b = cut(f) if r["ok"] else ([], [])
    check("level line across a turned view", close(a, [x0 - 3, hy]) and close(b, [x1 + 3, hy]), (a, b, hy))
    r = run(s.add_detail_view, f, [hx, hy], 8, 1.0, "B", 330, 60); got = circle(f) if r["ok"] else ([], 0); check("circle in a turned view", close(got[0], [hx, hy]) and near(got[1], 8), (got, hx, hy)); pdf("turned.pdf"); close_all()
if section("window", False):  # a small one, close round the hole, one round another: nothing may snap; centre and radius in part mm
    p = plate()
    for scale in SCALES:
        f = drawing(p, scale)
        for at, radius in (([60, 60, 40], 10), (HOLE, 32), ([180, 120, 40], 20), ([180, 120, 40], 30)):
            r = run(s.add_broken_out_section, f, at, radius, 20); want = [*s._sheet_xy(f, at), radius / scale[1]]; got = circles()
            check(f"window of {radius} at 1:{scale[1]}", r["ok"] and any(close(c, want) for c in got), (want, got))
        pdf(f"window{scale[1]}.pdf"); run(s.close_drawing, quiet=True)
    close_all()
if section("weld", False):
    run(s.new_part, quiet=True); run(s.add_box, 100, 60, 5, quiet=True); run(s.add_plane, "front", offset_mm=5, name="T5", quiet=True); run(s.add_extruded_profile_on_plane, [[20, 25], [80, 25], [80, 30], [20, 30]], "T5", 40, merge=False, quiet=True)
    r = run(s.add_weld_bead, [50, 25, 20], [50, 10, 5], 3); check("weld bead", r["ok"] and r["length_mm"] == 60); p = os.path.join(D, "welded.sldprt"); run(s.save_part, p, quiet=True)
    f = drawing(p, [1, 2]); n = len(run(s.list_drawing_views, quiet=True)["views"])
    got = added("weld_symbols", WELD_SYMBOL); check("weld symbols", got[0] and got[0] == got[1], (got, n))
    got = added("caterpillars", WELD_BEAD); check("caterpillars", got[0] and got[0] == got[1], (got, n))
    got = added("end_treatments", WELD_BEAD); check("end treatments", got[0] and got[0] == got[1], (got, n)); pdf("weld.pdf"); run(s.close_drawing, quiet=True)
    f = drawing(p, [1, 2]); got = added("weld_symbols", WELD_SYMBOL, view=f); check("weld symbol in one view", got == (1, 1), got); fails("unknown type refused", s.insert_model_items, ["welds"]); close_all()
if section("items", False):
    run(s.new_part, quiet=True); box(100, 60, 20); run(s.add_hole, 6.8, 30, 30, quiet=True); top = lambda: (s._model.ClearSelection2(True), s._ext().SelectByID2("", "FACE", 0.08, 0.03, 0.02, False, 0, None, 0))
    top(); s._model.InsertDatumTag2(); top(); binding.wrap(s._model.InsertGtol(), s._mod.IGtol).SetFrameValues2(1, "0.1", "", "", "", ""); top(); s._ext().InsertSurfaceFinishSymbol3(1, 0, .08, .03, .02, 0, 0, "", "", "", "", "Ra 1.6", "", ""); s._model.ClearSelection2(True); s._model.InsertNote("Deburr")
    p = os.path.join(D, "items.sldprt"); run(s.save_part, p, quiet=True); drawing(p, [1, 2])
    for kind, number in KINDS.items(): got = added(kind, number); check(kind, got[0] and got[0] == got[1], got)
    pdf("items.pdf"); close_all()
finish()
