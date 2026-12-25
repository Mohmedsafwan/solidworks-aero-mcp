"""Live test of the merged server over stdio: solidworks-mcp's tools and ours in one session. Needs SolidWorks running."""
import asyncio, json, math, os, sys, tempfile, time
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
D = os.path.join(tempfile.gettempdir(), "sw_aero_test", "merged", time.strftime("%H%M%S")); os.makedirs(D); results = {}
def check(what, good, note=""): results[what] = bool(good); print("PASS" if good else "FAIL", what, note, flush=True)
async def main():
    async with stdio_client(StdioServerParameters(command=sys.executable, args=["-m", "sw_aero_mcp.server"])) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        async def do(tool, **args):
            res = await s.call_tool(tool, args); d = json.loads(res.content[0].text) if not res.isError else {"ok": False, "error": res.content[0].text}
            if not d.get("ok"): print("   ", tool, str(d)[:300], flush=True)
            return d
        p = lambda n: os.path.join(D, n)
        vol = lambda d: d["mass_properties"]["volume_mm3"]
        check("status", (await do("get_status"))["connected"])
        titles = lambda d: sorted(x["title"] for x in d["documents"]); before = titles(await do("list_documents"))
        await do("new_part"); d = await do("add_box", width_mm=80, height_mm=60, depth_mm=20); check("base: box", abs(vol(d) - 96000) < 0.01)
        d = await do("add_hole", diameter_mm=10, x_mm=20, y_mm=30); check("base: hole", abs(vol(d) - (96000 - math.pi * 25 * 20)) < 1)
        d = await do("add_fillet", radius_mm=3, edges="z"); check("base: fillet", d["ok"], str(d.get("mass_properties", {}).get("volume_mm3")))
        d = await do("set_dimension", dimension_name="D1@BlockExtrude", value_mm=25); check("base: dimension", d["ok"])
        d = await do("add_hole", diameter_mm=0, x_mm=1, y_mm=1); check("base: a refused call is an error, not a crash", not d["ok"])
        d = await do("set_material", name="7075-T6 (SN)"); check("ours: material on a base part", d["applied"][0]["after"]["density_kg_m3"] == 2810)
        d = await do("set_material", name="TPU", density_kg_m3=1210); check("one-off density", d["applied"][0]["after"]["density_kg_m3"] == 1210)
        d = await do("set_appearance", rgb=[40, 90, 200], faces_mm=[40, 5, 25]); check("ours: face colour on a base part", d["ok"])
        d = await do("close_part"); check("unsaved part stays open", not d["ok"] and "unsaved" in d["error"])
        check("save", (await do("save_part", path=p("plate.sldprt")))["ok"]); check("saved part closes", (await do("close_part"))["ok"])
        await do("new_part"); await do("add_disc", diameter_mm=10, thickness_mm=50); await do("save_part", path=p("pin.sldprt")); await do("close_part")
        await do("new_assembly"); await do("insert_component", path=p("plate.sldprt"), x_mm=0, y_mm=0, z_mm=0, fixed=True); await do("insert_component", path=p("pin.sldprt"), x_mm=150, y_mm=0, z_mm=0)
        faces = {c: next(f"#{f['index']}" for f in (await do("list_faces", component=c))["faces"] if (f.get("cylinder") or {}).get("radius_mm") == 5) for c in ("plate-1", "pin-1")}
        d = await do("add_mate", comp_a="plate-1", entity_a=faces["plate-1"], comp_b="pin-1", entity_b=faces["pin-1"], mate_type="concentric"); check("ours: concentric with base's face index", d["ok"])
        d = await do("add_mate", comp_a="plate-1", entity_a="-z", comp_b="pin-1", entity_b="-z", mate_type="distance", distance_mm=5); check("ours: distance", d["ok"], d.get("dimension"))
        m = await do("check_motion", dimension_name=d["dimension"], values=[0, 5, 10]); check("base: check_motion drives our mate", m["ok"])
        i = await do("check_interference"); check("base: no interference", i["ok"] and not (i.get("interferences") or i.get("pairs")), str(i)[:120])
        d2 = await do("suppress_mate", name=d["mate"]); check("base: suppress our mate", d2["ok"]); check("base: delete our mate", (await do("delete_mate", name=d["mate"]))["ok"])
        check("save assembly", (await do("save_assembly", path=p("asm.sldasm")))["ok"]); check("export", (await do("export", path=p("asm.step")))["ok"]); check("close assembly", (await do("close_part"))["ok"])
        for f in ("plate.sldprt", "pin.sldprt"): await do("open_part", path=p(f)); await do("close_part", discard_changes=True)
        await do("new_part"); d = await do("add_wing", root_airfoil="2412", root_chord_mm=100, semi_span_mm=200, tip_chord_mm=60); check("ours: wing", d["ok"])
        t = await do("thickness_analysis", min_thickness_mm=2); check("thin trailing edge found", t["ok"] and t["thinnest_mm"] < 1, str(t)[:160])
        d = await do("add_hole_on_face", diameter_mm=8, face="-z", x_mm=30, y_mm=2, z_mm=0, depth_mm=20); check("base: hole in our wing root", d["ok"])
        names = []
        for z, h in ((0, 10), (40, 5)):
            q = await do("add_plane", base="front", offset_mm=300 + z); names.append((await do("add_sketch", plane=q["plane"] if isinstance(q.get("plane"), str) else q.get("feature") or q["name"], start_mm=[-h, -h], segments=[{"line": [h, -h]}, {"line": [h, h]}, {"line": [-h, h]}, {"line": [-h, -h]}]))["sketch"])
        d = await do("loft_sections", sketches=names); check("our loft through base sketches", d["ok"] and d.get("dimensions"))
        check("screenshot", (await do("screenshot", path=p("wing.png")))["ok"]); d = await do("close_part", discard_changes=True); check("discard", d["ok"])
        check("guide", "add_hinge_mate" in (await do("modelling_guide", topic="mates"))["guide"]); left = titles(await do("list_documents")); check("no document left open", left == before, left)
asyncio.run(main()); print(D); print({k: v for k, v in results.items() if not v} or f"all {len(results)} passed")
