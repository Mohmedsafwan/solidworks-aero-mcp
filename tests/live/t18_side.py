import json
from sw_aero_mcp.session import AeroSession
s = AeroSession()
close_all = lambda: s.run_guarded(lambda: s._ensure().CloseAllDocuments(True))
close_all()
for name, pts in (("U", [[0,20],[0,0],[30,0],[30,20]]), ("U_rev", [[30,20],[30,0],[0,0],[0,20]]),
                  ("L", [[0,0],[40,0],[40,25]]), ("Z", [[0,0],[20,0],[20,15],[40,15]]), ("V", [[0,0],[20,0],[35,15]])):
    s.run_guarded(s.new_part)
    r = s.run_guarded(s.add_base_flange, pts, 1.5, 2.0, closed=False, depth_mm=20, k_factor=0.4)
    mp = r["mass_properties"]
    L = {side: s.flat_blank_length(pts, 1.5, 2.0, 0.4, side)["mid_length_mm"] * 1.5 * 20 for side in ("right", "left")}
    print(name, "SW", round(mp["volume_mm3"], 2), "right", round(L["right"], 2), "left", round(L["left"], 2),
          "expected", r["flat_blank_mm"]["expected_volume_mm3"], "bbox", mp["bounding_box_mm"]["min_mm"], mp["bounding_box_mm"]["max_mm"], flush=True)
    close_all()
