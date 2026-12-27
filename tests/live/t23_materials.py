"""Live test of the batch 5 material and appearance tools. Needs SolidWorks running."""
import os, sys, tempfile, time
from sw_aero_mcp import materials_db as db
from sw_aero_mcp import session_materials as sm
from sw_aero_mcp.session import AeroSession
from own import guard
D = os.path.join(tempfile.gettempdir(), "sw_aero_test", "mat", time.strftime("%H%M%S")); os.makedirs(D)
sm.OWN_DATABASE = os.path.join(D, "db", "test materials.sldmat")  # leave the real database alone
s = guard(AeroSession()); results = {}
def run(fn, *a, quiet=False, **k):
    try: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    if not quiet or not r.get("ok"): print("   ", fn.__name__, str(r)[:420], flush=True)
    return r
def check(what, good, note=""): results[what] = bool(good); print("PASS" if good else "FAIL", what, note, flush=True)
folders = lambda: s._sw.GetUserPreferenceStringValue(28)
run(s.new_part, quiet=True); old = folders(); print(s._database_paths())
r = run(s.list_materials, "alloy", category="Aluminium", sort_by="specific_strength_kn_m_kg", limit=3); check("list, sorted", r["ok"] and r["count"] > 20)
r = run(s.list_materials, minimum={"yield_mpa": 400}, maximum={"density_kg_m3": 3000}, limit=3); check("list, filtered", r["ok"] and r["count"] > 0)
r = run(s.material_info, "7075-T6 (SN)"); check("info", r["ok"] and 480 < r.get("yield_mpa", 0) < 530)
r = run(s.material_info, "7075 T6"); check("unknown name suggests close ones", not r["ok"] and "7075" in r["error"].split("Close")[1])
run(s.add_box, 100, 50, 10, quiet=True)
r = run(s.apply_material, "6061-T6 (SS)"); check("apply to part", r["ok"] and abs(r["applied"][0]["after"]["mass_kg"] - 0.05e-3 * 2700) < 1e-6)
r = run(s.create_material, "CF/epoxy quasi-iso", {"density_kg_m3": 1550, "youngs_gpa": 55, "poisson": 0.3, "tensile_mpa": 600, "yield_mpa": 600}, "Composites"); check("create", r["ok"])
r = run(s.create_material, "bad", {"density_kg_m3": 1500, "poisson": 0.6}); check("impossible material refused", not r["ok"])
r = run(s.apply_material, "CF/epoxy quasi-iso"); check("apply own material", r["ok"] and abs(r["applied"][0]["after"]["density_kg_m3"] - 1550) < 1e-3)
check("material folders put back", folders() == old)
r = run(s.create_material, "6061 printed", {"density_kg_m3": 2650}, based_on="6061-T6 (SS)"); check("based on", r["ok"] and r["youngs_gpa"] > 60)
run(s.add_configuration, "Steel", quiet=True); run(s.activate_configuration, "Steel", quiet=True)
r = run(s.apply_material, "AISI 304", configurations=["Steel"]); g = run(s.get_materials); check("per configuration", r["ok"] and g["parts"][0]["material"] == "AISI 304")
run(s.activate_configuration, "Default", quiet=True); g = run(s.get_materials); check("other configuration keeps its own", g["parts"][0]["material"] == "CF/epoxy quasi-iso")
r = run(s.remove_material); check("remove", r["ok"] and abs(r["removed_from"][0]["density_kg_m3"] - 1000) < 1e-6); run(s.close_part, quiet=True)
# bodies
run(s.new_part, quiet=True); run(s.add_box, 20, 20, 20, quiet=True); run(s.move_copy_body, [s._all_bodies()[0].Name], translate_mm=[50, 0, 0], copies=1, quiet=True); names = [b.Name for b in s._all_bodies()]
run(s.apply_material, "6061-T6 (SS)", quiet=True); r = run(s.apply_material, "AISI 304", bodies=[names[0]]); g = run(s.get_materials)
check("per body", r["ok"] and abs(r["applied"][0]["after"]["mass_kg"] - 8e-6 * (2700 + 8000)) < 1e-6 and len(g["parts"][0].get("body_materials", {})) == 1)
def looks(): return [(a["appearance"], tuple(a["rgb"]), a["transparency"]) for a in s.list_applied_appearances()["applied"]]
def near(rgb, t=0.0): return any(max(abs(a - b) for a, b in zip(rgb, c)) <= 1 and abs(tr - t) < 0.01 for _, c, tr in looks())
r = run(s.apply_material, "CF/epoxy quasi-iso", bodies=[names[0]]); check("own material on a body", r["ok"] and abs(r["applied"][0]["after"]["mass_kg"] - 8e-6 * (2700 + 1550)) < 1e-6)
r = run(s.remove_material, bodies=[names[0]]); check("remove from a body", r["ok"] and abs(r["removed_from"][0]["mass_kg"] - 16e-6 * 2700) < 1e-6)
run(s.apply_material, "AISI 304", bodies=[names[0]], quiet=True)
r = run(s.apply_material, "AISI 304", bodies=["nope"]); check("unknown body refused", not r["ok"])
r = run(s.apply_appearance, rgb=[200, 30, 30], faces_mm=[10, 10, 20]); check("face colour", r["ok"] and near([200, 30, 30]))
r = run(s.apply_appearance, "polished aluminum", bodies=[names[1]]); check("body finish", r["ok"] and any("polished" in l[0] for l in looks()))
r = run(s.apply_appearance, "red high gloss plastic", rgb=[10, 160, 60], bodies=[names[1]]); check("tinted finish", r["ok"] and any("gloss" in n and c == (10, 160, 60) for n, c, _ in looks()))
r = run(s.list_appearances, "carbon"); check("list appearances", r["ok"] and r["count"] > 0)
r = run(s.apply_appearance, rgb=[60, 120, 200], transparency=0.5); check("whole part", r["ok"] and near([60, 120, 200], 0.5)); run(s.screenshot, os.path.join(D, "bodies.png"))
r = run(s.apply_appearance, transparency=0.0); check("transparency alone keeps the colour", r["ok"] and near([60, 120, 200], 0.0))
f = s.list_features()["features"][-1]["name"]; r = run(s.apply_appearance, rgb=[250, 200, 0], features=[f]); check("feature colour", r["ok"] and near([250, 200, 0]))
r = run(s.apply_appearance, rgb=[300, 0, 0]); check("colour out of range refused", not r["ok"])
r = run(s.apply_appearance, "unobtainium"); check("unknown appearance refused", not r["ok"])
r = run(s.remove_appearances, faces_mm=[10, 10, 20], bodies=[names[1]]); check("clear a face and a body", r["ok"] and not near([200, 30, 30]) and not any("gloss" in l[0] for l in looks()))
p = os.path.join(D, "two.sldprt"); run(s.save_part, p, quiet=True); run(s.close_part, quiet=True)
run(s.new_part, quiet=True); run(s.add_box, 10, 10, 10, quiet=True); q = os.path.join(D, "one.sldprt"); run(s.save_part, q, quiet=True); run(s.close_part, quiet=True)
run(s.new_assembly, quiet=True); run(s.insert_component, p, quiet=True); run(s.insert_component, q, 0, 50, 0, quiet=True); run(s.insert_component, q, 0, 70, 0, quiet=True)
r = run(s.apply_material, "Ti-6Al-4V Solution treated and aged (SS)", components=["one"]); g = run(s.get_materials); check("component material", r["ok"] and len(g["parts"]) == 2 and not g["without_material"])
check("body materials seen from the assembly", any(e.get("body_materials") for e in g["parts"]))
r = run(s.apply_appearance, rgb=[250, 180, 0], components=["one-1"]); check("component colour", r["ok"] and near([250, 180, 0])); r = run(s.apply_appearance, "carbon fiber eproxy 2d", components=["one-2"]); check("component finish", r["ok"]); run(s.screenshot, os.path.join(D, "asm.png")); run(s.close_part, quiet=True)
print(D); print({k: v for k, v in results.items() if not v} or f"all {len(results)} passed")
