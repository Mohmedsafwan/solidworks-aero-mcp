"""Exploded views made twice, and drawing dimensions on parts that do not stand at the assembly's origin.
Name sections: t44_exploded_views.py again empty picture dims exploded"""
from common import *
from solidworks_mcp import binding
BLOCK = [150, 50, 0]  # where the block of 20 stands in the assembly, mm
def rig():
    p, q = os.path.join(D, "plate.sldprt"), os.path.join(D, "block.sldprt")
    if not os.path.exists(p):
        for f, size_mm in ((p, (120, 40, 10)), (q, (20, 20, 20))): run(s.new_part, quiet=True); box(*size_mm); run(s.save_part, f, quiet=True); run(s.close_part, quiet=True)
    run(s.new_assembly, quiet=True); run(s.insert_component, p, quiet=True); run(s.insert_component, q, *BLOCK, quiet=True)
    f = os.path.join(D, f"rig{len(os.listdir(D))}.sldasm"); run(s.save_assembly, f, quiet=True); return f
def step(axis, mm): return [{"components": ["block-1"], "direction": axis, "distance_mm": mm}]
def config(): return binding.wrap(s._model.GetActiveConfiguration(), s._mod.IConfiguration)
def views(): return list(s._require_assembly().GetExplodedViewNames2(config().Name) or ())
def corner(): return [round(c * 1000, 3) for c in binding.wrap(s._component_by_name(s._require_assembly(), "block-1").Transform2, s._mod.IMathTransform).ArrayData[9:12]]
def moved(axis, mm): return [c + mm * (i == axis) for i, c in enumerate(BLOCK)]
def empty_first():  # what the old explode left behind when it ran twice: an exploded view without steps in front
    asm = s._require_assembly(); run(s.explode, step("z", 40), quiet=True); run(s.explode, step("y", 25), replace=False, quiet=True); names_ = views()
    asm.ShowExploded2(True, names_[0]); s._clear_explode_steps(config()); asm.ShowExploded2(False, names_[0]); return names_
if section("again", False):
    rig(); a = run(s.explode, step("z", 40)); check("first", a["ok"] and views() == [a["view"]] and corner() == moved(2, 40), (corner(), views()))
    b = run(s.explode, step("y", 25)); check("again: the same view, filled anew", b["ok"] and b["view"] == a["view"] and views() == [a["view"]] and corner() == moved(1, 25), (corner(), views()))
    run(s.show_exploded, False, quiet=True); check("together again", corner() == BLOCK, corner()); r = run(s.show_exploded); check("and shown", r["ok"] and corner() == moved(1, 25), corner())
    c = run(s.explode, step("-x", 30), replace=False); check("a second one beside it", c["ok"] and len(views()) == 2 and c["view"] != a["view"] and corner() == moved(0, -30), (corner(), views()))
    for what, bad in (("no steps", []), ("no such axis", step("w", 5)), ("no such part", [{"components": ["nothing-1"], "direction": "z", "distance_mm": 5}])):
        had = views(); r = run(s.explode, bad); check(f"{what}: refused, nothing changed", not r["ok"] and views() == had and corner() == moved(0, -30), (r.get("error"), views()))
    d = run(s.explode, step("z", 15)); check("replace leaves one", d["ok"] and views() == [a["view"]] and corner() == moved(2, 15), (corner(), views())); end()
if section("empty", False):
    rig(); had = empty_first(); check("one empty, one filled", len(had) == 2 and corner() == BLOCK, had); r = run(s.show_exploded); check("the filled one is shown", r["ok"] and corner() == moved(1, 25), corner())
    run(s.show_exploded, False, quiet=True); check("together again", corner() == BLOCK, corner()); r = run(s.explode, step("z", 60)); check("explode clears up", r["ok"] and len(views()) == 1 and corner() == moved(2, 60), (corner(), views())); end()
if section("picture", False):
    rig(); empty_first(); p = os.path.join(D, "explode.gif"); r = run(s.animate, p, "explode", frames=6, width=320, height=200); check("made", r["ok"] and os.path.getsize(p) > 1000, r)
    seen = []; s._animate_explode(6, lambda: seen.append(corner()[1])); check("the block moves in the picture", near(seen[0], 50) and near(seen[-1], 75) and seen == sorted(set(seen)), seen)
    check("left as it was", corner() == BLOCK, corner()); end()
if section("dims", False):
    f = rig(); run(s.new_drawing, f, model_dimensions=False, quiet=True); v = run(s.list_drawing_views, quiet=True)["views"][0]["name"]
    r = run(s.add_drawing_dimension, v, [160, 50, 20]); check("edge of the block", r["ok"] and near(r["value_mm"], 20), r)
    r = run(s.add_drawing_dimension, v, [[0, 20, 10], [150, 60, 20]], "horizontal"); check("plate to block", r["ok"] and near(r["value_mm"], 150), r)
    r = run(s.add_drawing_dimension, v, [[60, 40, 10], [160, 50, 20]], "vertical"); check("gap between them", r["ok"] and near(r["value_mm"], 10), r)
    fails("the block's own coordinates", s.add_drawing_dimension, v, [10, 20, 20]); run(s.close_drawing, quiet=True); end()
if section("exploded", False):
    f = rig(); run(s.explode, step("y", 25), quiet=True); run(s.save_assembly, f, quiet=True); run(s.new_drawing, f, model_dimensions=False, quiet=True); v = run(s.list_drawing_views, quiet=True)["views"][0]["name"]
    def shown(on): w = s._view(s._drawing()[1], v); w.ShowExploded(on); s._model.ForceRebuild3(False); return bool(s._view(s._drawing()[1], v).IsExploded())
    model = binding.wrap(s._view(s._drawing()[1], v).ReferencedDocument, s._mod.IModelDoc2); asm = binding.wrap(model, s._mod.IAssemblyDoc); name = list(asm.GetExplodedViewNames2(binding.wrap(model.GetActiveConfiguration(), s._mod.IConfiguration).Name))[0]
    check("view exploded, assembly too", shown(True) and bool(model.IsExploded()))
    r = run(s.add_drawing_dimension, v, [[60, 40, 10], [160, 75, 20]], "vertical"); check("gap when exploded", r["ok"] and near(r["value_mm"], 35), r)
    asm.ShowExploded2(False, name); r = run(s.add_drawing_dimension, v, [[60, 40, 10], [160, 75, 20]], "vertical"); check("assembly not exploded: says what to do", not r["ok"] and "explode it in its own window" in r["error"], r.get("error"))
    check("view together again", not shown(False)); r = run(s.add_drawing_dimension, v, [[60, 40, 10], [160, 50, 20]], "vertical"); check("gap when together", r["ok"] and near(r["value_mm"], 10), r)
    run(s.close_drawing, quiet=True); end()
finish()
