import json
import os

from sw_aero_mcp.session import AeroSession
from own import guard

s = guard(AeroSession())
OUT = os.path.join(os.environ["TEMP"], "sw_aero_test")
os.makedirs(OUT, exist_ok=True)


def run(fn, *a, **k):
    try:
        r = s.run_guarded(fn, *a, **k)
    except Exception as e:  # noqa: BLE001
        r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(fn.__name__, json.dumps(r, default=str)[:600], flush=True)
    return r


# parts
run(s.new_part)
run(s.add_wing, "2412", 200, 500, tip_chord_mm=100, sweep_le_deg=5, name="Wing")
run(s.set_custom_properties, {"PartNo": "WG-500", "Description": "Wing panel"})
run(s.save_part, os.path.join(OUT, "wing_panel.sldprt"))
run(s.new_part)
run(s.add_cylinder, 12, 480, name="Spar")
run(s.set_custom_properties, {"PartNo": "SP-12", "Description": "Carbon spar"})
run(s.save_part, os.path.join(OUT, "spar.sldprt"))
# assembly
run(s.new_assembly)
run(s.insert_component, os.path.join(OUT, "wing_panel.sldprt"))
run(s.insert_component, os.path.join(OUT, "spar.sldprt"), 50, 0, 0)
run(s.insert_component, os.path.join(OUT, "spar.sldprt"), 120, 0, 0)
run(s.save_assembly, os.path.join(OUT, "wing_asm.sldasm"))
run(s.export_bom, os.path.join(OUT, "wing_bom.csv"))
# part drawing
run(s.new_drawing, os.path.join(OUT, "wing_panel.sldprt"), sheet="A3")
v = run(s.list_drawing_views)
run(s.insert_model_items, ["dimensions", "notes"])
first = v["views"][0]["name"]
run(s.add_section_view, first, "horizontal", 0.0, "A")
o = v["views"][0]["outline_mm"]
run(s.add_detail_view, first, [o[0] + 10, (o[1] + o[3]) / 2], 8, 4.0, "B")
run(s.add_note, "NACA 2412, 5 deg LE sweep. Material: CFRP.", 20, 20, 3.5)
run(s.save_drawing, os.path.join(OUT, "wing_panel.slddrw"))
run(s.save_drawing, os.path.join(OUT, "wing_panel.pdf"))
run(s.save_drawing, os.path.join(OUT, "wing_panel.dxf"))
run(s.close_drawing)
# assembly drawing with BOM
run(s.new_drawing, os.path.join(OUT, "wing_asm.sldasm"), sheet="A3")
run(s.add_bom_table)
run(s.save_drawing, os.path.join(OUT, "wing_asm.pdf"))
run(s.close_drawing)
