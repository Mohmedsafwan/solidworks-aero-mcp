"""Sizing by hand calculation, next to the model: frames and beams, buckling, joints, fatigue, vibration, pressure, heat, laminates,
bearings, cams, flow. The formulas are in strength.py; here they meet the material library, sketches and the model's own shape."""

import math

from solidworks_mcp import binding
from solidworks_mcp.errors import SolidWorksError
from solidworks_mcp.units import m_to_mm, mm_to_m

from . import airfoil as foil
from . import strength as st
from .session_forms import _doubles
from .session_surfaces import _point

INTERSECT = 15901  # SWBODYINTERSECT
MOST_MEMBERS = 250


def _calc(function, *args, **kw):
    try:
        return function(*args, **kw)
    except KeyError as e:
        raise SolidWorksError(f"{e} is missing.") from e
    except (ValueError, TypeError) as e:
        raise SolidWorksError(str(e)) from e


def _answer(result: dict, **more) -> dict:
    return {"ok": True, **more, **result, "note": st.NOTE}


class StrengthTools:
    def _stuff(self, material, *need) -> dict:
        """A material of the library by name, or the numbers themselves."""
        out = dict(material) if isinstance(material, dict) else dict(self.material_info(str(material)))
        out.setdefault("poisson", 0.33)
        lacks = [k for k in need if not out.get(k)]
        if lacks:
            raise SolidWorksError(f"The material has no {', '.join(lacks)}: give it as numbers, such as {{{', '.join(repr(k) + ': ...' for k in need)}}}.")
        return out

    # --- frames, beams, struts, panels -----------------------------------------------------

    def frame_analysis(self, sketch: str, section: dict, material, supports: list, loads: list | None = None, joints: str = "stiff",
                       gravity_g: list | None = None, masses: list | None = None) -> dict:
        self._require_part()
        if joints not in ("stiff", "hinged"):
            raise SolidWorksError("joints is stiff or hinged.")
        sec, m = _calc(st.section, section), self._stuff(material, "youngs_gpa", "density_kg_m3")
        nodes, members = self._sketch_net(sketch)
        if len(members) > MOST_MEMBERS:
            raise SolidWorksError(f"{len(members)} members; at most {MOST_MEMBERS}.")

        def at(point, what):
            p = _point(point, what)
            i = min(range(len(nodes)), key=lambda k: math.dist(nodes[k], p))
            if math.dist(nodes[i], p) > 1.0:
                raise SolidWorksError(f"{what} {p} is at no node; the nearest is {[round(c, 2) for c in nodes[i]]}.")
            return i
        held, force, heavy = {}, {}, {}
        for s in supports:
            held[at(s["at_mm"], "support")] = s.get("kind", "fixed" if joints == "stiff" else "pinned")
        for q in loads or ():
            f = force.setdefault(at(q["at_mm"], "load"), [0.0] * 6)
            for i, v in enumerate([*q.get("force_n", [0, 0, 0]), *(1000 * c for c in q.get("moment_nm", [0, 0, 0]))]):
                f[i] += v
        for w in masses or ():
            heavy[at(w["at_mm"], "mass")] = w["kg"]
        if not held or not (force or gravity_g):
            raise SolidWorksError("Give supports, and loads or gravity_g.")
        e, y = m["youngs_gpa"] * 1000, m.get("yield_mpa")
        g = e / (2 * (1 + m["poisson"]))
        r = _calc(st.frame, nodes, members, sec, e, g, m["density_kg_m3"], held, force, joints == "hinged", gravity_g, heavy)
        rows = [{"member": k + 1, "from_mm": [round(c, 2) for c in nodes[q["i"]]], "to_mm": [round(c, 2) for c in nodes[q["j"]]], "length_mm": round(q["length"], 2),
                 **st.member_stress(q, sec, e, y)} for k, q in enumerate(r["members"])]
        far = max(range(len(nodes)), key=lambda i: math.hypot(*r["displacement"][i]))
        margins = [(q[k], k, q["member"]) for q in rows for k in ("yield_margin", "buckling_margin") if q.get(k) is not None]
        low = min(margins, default=None)
        return _answer({"nodes": len(nodes), "mass_kg": round(r["mass_kg"], 4), "first_frequency_hz": round(r["frequency_hz"], 3) if r["frequency_hz"] else None,
                        "largest_movement_mm": round(math.hypot(*r["displacement"][far]), 4), "at_mm": [round(c, 2) for c in nodes[far]],
                        "lowest_margin": {"margin": low[0], "of": low[1].split("_")[0], "member": low[2]} if low else None,
                        "highest_stress_mpa": max(q["von_mises_mpa"] for q in rows),
                        "reactions": [{"at_mm": [round(c, 2) for c in nodes[n]], "force_n": [round(v, 3) for v in f[:3]], "moment_nm": [round(v / 1000, 4) for v in f[3:]]}
                                      for n, f in r["reactions"].items()], "members": rows})

    def _sketch_net(self, sketch: str) -> tuple:
        """The nodes (mm) and the members of a sketch's straight lines; lines meet where their ends are."""
        feat = self._feature_by_name(sketch)
        if feat is None or feat.GetTypeName2() not in ("ProfileFeature", "3DProfileFeature"):
            raise SolidWorksError(f"No sketch '{sketch}' in the part.")
        sk = binding.wrap(feat.GetSpecificFeature2(), self._mod.ISketch)
        flat = None if sk.Is3D() else binding.wrap(binding.wrap(sk.ModelToSketchTransform, self._mod.IMathTransform).Inverse(), self._mod.IMathTransform)
        nodes, members, odd = [], [], 0

        def place(p):
            p = binding.wrap(p, self._mod.ISketchPoint)
            at = [m_to_mm(c) for c in (p.X, p.Y, p.Z)] if flat is None else list(self._to_model_mm(flat, p.X, p.Y, p.Z))
            for i, q in enumerate(nodes):
                if math.dist(at, q) < 1e-3:
                    return i
            nodes.append(at)
            return len(nodes) - 1
        for raw in sk.GetSketchSegments() or ():
            seg = binding.wrap(raw, self._mod.ISketchSegment)
            if seg.ConstructionGeometry:
                continue
            if seg.GetType() != 0:
                odd += 1
                continue
            line = binding.wrap(raw, self._mod.ISketchLine)
            members.append((place(line.GetStartPoint2()), place(line.GetEndPoint2())))
        if not members:
            raise SolidWorksError(f"'{sketch}' has no straight lines.")
        if odd:
            raise SolidWorksError(f"'{sketch}' has {odd} curved segment(s): a frame is made of straight members.")
        return nodes, members

    def beam_check(self, length_mm: float, section: dict, material, supports: list, loads: list, own_weight: bool = False) -> dict:
        m = self._stuff(material, "youngs_gpa", "density_kg_m3")
        return _answer(_calc(st.beam, length_mm, _calc(st.section, section), m["youngs_gpa"] * 1000, m["density_kg_m3"], supports, loads, m.get("yield_mpa"), own_weight))

    def column_check(self, length_mm: float, section: dict, material, load_n: float | None = None, ends: str = "pinned") -> dict:
        m, sec = self._stuff(material, "youngs_gpa"), _calc(st.section, section)
        r = _calc(st.column, length_mm, sec, m["youngs_gpa"] * 1000, m.get("yield_mpa"), ends)
        out = {k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()}
        if load_n:
            out["margin"] = round(r["critical_n"] / abs(load_n) - 1, 3)
        return _answer(out)

    def panel_check(self, a_mm: float, b_mm: float, thickness_mm: float, material, edges: str = "supported", pressure_kpa: float = 0.0,
                    compression_mpa: float = 0.0, shear_mpa: float = 0.0) -> dict:
        m = self._stuff(material, "youngs_gpa", "density_kg_m3")
        return _answer(_calc(st.panel, a_mm, b_mm, thickness_mm, m["youngs_gpa"] * 1000, m["poisson"], m["density_kg_m3"], edges, pressure_kpa / 1000, compression_mpa,
                             shear_mpa, m.get("yield_mpa")))

    # --- joints, life -------------------------------------------------------------------------

    def fastener_check(self, points_mm: list, force_n: list, at_mm: list, diameter_mm, shear_strength_mpa: float, sheet_mm: float, sheet_ultimate_mpa: float,
                       edge_mm: float | None = None, planes: int = 1) -> dict:
        points = [[float(c) for c in p[:2]] for p in points_mm]
        sizes = [float(d) for d in diameter_mm] if isinstance(diameter_mm, (list, tuple)) else [float(diameter_mm)] * len(points)
        if not points or len(sizes) != len(points) or min([*sizes, shear_strength_mpa, sheet_mm, sheet_ultimate_mpa, planes]) <= 0:
            raise SolidWorksError("Give points, one diameter or one for each, strengths and a sheet thickness above 0.")
        rows = []
        for f, d in zip(_calc(st.fastener_group, points, force_n, at_mm, sizes), sizes):
            edge = edge_mm if edge_mm is not None else 2 * d
            can = {"shear": planes * math.pi * d * d / 4 * shear_strength_mpa, "bearing": 1.5 * sheet_ultimate_mpa * min(1.0, edge / d / 1.5) * d * sheet_mm,
                   "tear-out": 0.6 * sheet_ultimate_mpa * 2 * sheet_mm * (edge - d / 2)}
            weak = min(can, key=can.get)
            rows.append({"at_mm": f["at"], "load_n": round(f["shear"], 2), "weakest": weak, "margin": round(can[weak] / f["shear"] - 1, 3) if f["shear"] > 1e-9 else None})
        worst = min((r for r in rows if r["margin"] is not None), key=lambda r: r["margin"], default=None)
        return _answer({"fasteners": rows, "worst": worst})

    def lug_check(self, width_mm: float, hole_mm: float, thickness_mm: float, edge_mm: float, load_n: float, material, pin_shear_mpa: float | None = None,
                  fitting_factor: float = 1.15) -> dict:
        m = self._stuff(material, "tensile_mpa", "yield_mpa")
        r = _calc(st.lug, width_mm, hole_mm, thickness_mm, edge_mm, load_n, m["tensile_mpa"], m["yield_mpa"], fitting_factor)
        if pin_shear_mpa:
            r["pin_margin_double_shear"] = round(2 * math.pi * hole_mm ** 2 / 4 * pin_shear_mpa / (fitting_factor * load_n) - 1, 3)
        return _answer(r)

    def fatigue_life(self, blocks: list, material, metal: str = "aluminium", stress_concentration: float = 1.0, knockdown: float = 0.75) -> dict:
        m = self._stuff(material, "tensile_mpa")
        r = _calc(st.fatigue, blocks, m["tensile_mpa"], metal, stress_concentration, knockdown)
        r = {**r, "passes_to_failure": r["passes_to_failure"] and round(r["passes_to_failure"], 1), "safe_passes": r["safe_passes"] and round(r["safe_passes"], 1)}
        return {**_answer(r), "note": st.NOTE + " The S-N line is estimated from the ultimate strength: tested data come first."}

    # --- vibration, pressure, heat ---------------------------------------------------------------

    def mount_check(self, mass_kg: float, stiffness_n_mm: float, damping: float = 0.05, forcing_hz: float | None = None, psd_g2_hz: float | None = None,
                    drop_mm: float | None = None) -> dict:
        return _answer(_calc(st.mount, mass_kg, stiffness_n_mm, damping, forcing_hz, psd_g2_hz, drop_mm))

    def pressure_check(self, outer_mm: float, wall_mm: float, pressure_mpa: float, material, shape: str = "cylinder") -> dict:
        m = self._stuff(material, "youngs_gpa", "yield_mpa")
        return _answer(_calc(st.vessel, outer_mm, wall_mm, pressure_mpa, m["youngs_gpa"] * 1000, m["poisson"], m["yield_mpa"], m.get("tensile_mpa"), shape))

    def wall_heat(self, layers: list, hot_c: float, cold_c: float, hot_film_w_m2k: float | None = None, cold_film_w_m2k: float | None = None) -> dict:
        full = []
        for q in layers:
            q = dict(q)
            if "conductivity_w_mk" not in q and "material" in q:
                q["conductivity_w_mk"] = self._stuff(q["material"], "conductivity_w_mk")["conductivity_w_mk"]
                q.setdefault("name", q["material"])
            full.append(q)
        return _answer(_calc(st.wall_heat, full, hot_c, cold_c, hot_film_w_m2k, cold_film_w_m2k))

    def thermal_growth(self, length_mm: float, warmer_by_c: float, material, against=None) -> dict:
        m = self._stuff(material, "youngs_gpa", "expansion_per_k")
        other = self._stuff(against, "expansion_per_k")["expansion_per_k"] if against is not None else None
        return _answer(_calc(st.growth, length_mm, warmer_by_c, m["expansion_per_k"], m["youngs_gpa"] * 1000, m.get("yield_mpa"), other))

    def laminate_check(self, angles: list, ply_mm: float, ply: dict, loads: list) -> dict:
        return _answer(_calc(st.laminate, angles, ply_mm, {str(k).lower(): v for k, v in ply.items()}, loads))

    # --- machine parts, shop, flow ------------------------------------------------------------------

    def bearing_life(self, dynamic_kn: float, radial_kn: float, axial_kn: float = 0.0, rpm: float | None = None, kind: str = "ball", x: float = 1.0, y: float = 0.0,
                     reliability: int = 90, static_kn: float | None = None, hours: float | None = None) -> dict:
        return _answer(_calc(st.bearing, dynamic_kn, radial_kn, axial_kn, rpm, kind, x, y, reliability, static_kn, hours))

    def add_cam(self, base_radius_mm: float, steps: list, thickness_mm: float, bore_mm: float = 0.0, roller_mm: float = 0.0, name: str = "Cam") -> dict:
        self._require_part()
        r = _calc(st.cam, base_radius_mm, steps, roller_mm, 72)
        if r["undercut"]:
            raise SolidWorksError(f"The roller does not fit into the path: its sharpest radius is {r['sharpest_radius_mm'] + roller_mm / 2:g} mm. Take a larger base circle, a smaller "
                                  "roller or a slower lift.")
        if thickness_mm <= 0 or not 0 <= bore_mm / 2 < base_radius_mm:
            raise SolidWorksError("The thickness must be above 0 and the bore smaller than the base circle.")
        points = [[round(c, 6) for c in p] for p in r["outline"]]
        self.add_profile_sketch([{"type": "spline", "points": points, "closed": True}], "front", 0.0, f"{name}Outline")
        made = self.extrude_sketch(f"{name}Outline", thickness_mm)
        self.rename_feature(made["feature"], name)
        if bore_mm:
            self.add_hole(bore_mm, 0.0, 0.0)
        return {**made, "feature": name, "volume_mm3": round(self._volume(), 3), **{k: r[k] for k in ("pressure_angle_deg", "sharpest_radius_mm", "highest_lift_mm")},
                **({"advice": "A pressure angle above 30 degrees pushes the follower sideways: take a larger base circle or a longer rise."} if r["pressure_angle_deg"] > 30 else {})}

    def sheet_gauge(self, gauge: int, metal: str = "aluminium") -> dict:
        return {"ok": True, **_calc(st.gauge, gauge, metal)}

    def cutting_data(self, material: str, diameter_mm: float, teeth: int = 2, tool: str = "carbide", operation: str = "milling", depth_mm: float | None = None,
                     width_mm: float | None = None, top_rpm: float = 10000) -> dict:
        return {"ok": True, **_calc(st.cutting, material, diameter_mm, teeth, tool, operation, depth_mm, width_mm, top_rpm),
                "note": "Figures to start with; the tool maker's own come first."}

    def duct_flow(self, flow_l_min: float, diameter_mm: float, length_mm: float, fluid: str = "water", density_kg_m3: float | None = None,
                  viscosity_mm2_s: float | None = None, roughness_mm: float = 0.0015, loss_factors: float = 0.0, rise_m: float = 0.0) -> dict:
        if fluid not in st.FLUIDS and (density_kg_m3 is None or viscosity_mm2_s is None):
            raise SolidWorksError(f"fluid is {', '.join(st.FLUIDS)}; or give density_kg_m3 and viscosity_mm2_s.")
        rho, nu = st.FLUIDS.get(fluid, (None, None))
        return _answer(_calc(st.duct, flow_l_min, diameter_mm, length_mm, density_kg_m3 or rho, viscosity_mm2_s or nu, roughness_mm, loss_factors, rise_m), fluid=fluid)

    def airfoil_pressure(self, airfoil: str, alpha_deg: list, mach: float = 0.0, points: int = 0) -> dict:
        if not 0 <= mach < 0.7:
            raise SolidWorksError("mach is 0 to 0.7: this flow has no shocks.")
        try:
            shape = foil.normalise(foil.read_dat(airfoil)) if airfoil.lower().endswith((".dat", ".txt")) else foil.naca(airfoil, 60, True)
        except (ValueError, OSError) as e:
            raise SolidWorksError(str(e)) from e
        faster, rows = 1 / math.sqrt(1 - mach ** 2), []
        for a in alpha_deg if isinstance(alpha_deg, (list, tuple)) else [alpha_deg]:
            if not -20 <= a <= 20:
                raise SolidWorksError("alpha_deg is -20 to 20.")
            r = _calc(st.panels, shape, a)
            low = min(r["points"], key=lambda p: p[2])
            row = {"alpha_deg": a, "cl": round(r["cl"] * faster, 4), "cm_quarter_chord": round(r["cm_quarter"] * faster, 4), "lowest_cp": round(low[2] * faster, 3), "at_x": round(low[0], 4)}
            if points:
                step = max(1, len(r["points"]) // points)
                row["pressure"] = [{"x": round(x, 4), "y": round(y, 4), "cp": round(p * faster, 4)} for x, y, p in r["points"][::step]]
            rows.append(row)
        return {"ok": True, "airfoil": airfoil, "results": rows, "note": "Flow without friction: no drag and no stall, the lift slightly high."}

    # --- floating ------------------------------------------------------------------------------------

    def buoyancy(self, mass_kg: float | None = None, waterline_mm: float | None = None, up: str = "y", water_kg_m3: float = 1000.0) -> dict:
        self._require_part()
        bodies = self._all_bodies("solid")
        if not bodies:
            raise SolidWorksError("The part has no solid body.")
        if (mass_kg is None) == (waterline_mm is None) or up not in ("x", "y", "z") or water_kg_m3 <= 0:
            raise SolidWorksError("Give mass_kg to find the waterline, or waterline_mm; up is x, y or z.")
        axis, box = "xyz".index(up), self._bounding_box()
        low, high = box["min_mm"], box["max_mm"]
        whole = self._under_water(bodies, axis, high[axis] + 1, low, high)[0]

        def carries(level):
            return self._under_water(bodies, axis, level, low, high)
        if mass_kg is not None:
            wanted = mass_kg / water_kg_m3 * 1e9
            if not 0 < wanted < whole:
                return {"ok": True, "floats": False, "carries_at_most_kg": round(whole * water_kg_m3 * 1e-9, 4), "note": "It sinks: all of it under water carries less."}
            a, b = low[axis], high[axis]
            for _ in range(40):
                waterline_mm = (a + b) / 2
                volume, _ = carries(waterline_mm)
                a, b = (waterline_mm, b) if volume < wanted else (a, waterline_mm)
                if b - a < 0.005 or abs(volume - wanted) < 1e-6 * wanted:
                    break
        volume, centre = carries(waterline_mm)
        return {"ok": True, "floats": True, "waterline_mm": round(waterline_mm, 3), "draft_mm": round(waterline_mm - low[axis], 3), "displaces_mm3": round(volume, 1),
                "carries_kg": round(volume * water_kg_m3 * 1e-9, 5), "center_of_buoyancy_mm": centre, "all_under_water_kg": round(whole * water_kg_m3 * 1e-9, 5),
                "reserve_percent": round((whole / volume - 1) * 100, 2) if volume else None,
                "note": "Water does not enter it: model the outside shape as a solid, without its hollow. Level trim; compare the centre with the centre of gravity."}

    def _under_water(self, bodies, axis: int, level: float, low: list, high: list) -> tuple:
        """Volume (mm3) and centre (mm) of what lies below the level."""
        if level <= low[axis]:
            return 0.0, None
        size = [h - q + 20 for q, h in zip(low, high)]
        size[axis] = level - low[axis] + 10
        base = [(q + h) / 2 for q, h in zip(low, high)]
        base[axis] = low[axis] - 10
        way = [float(i == axis) for i in range(3)]
        wide = mm_to_m(max(size[i] for i in range(3) if i != axis))
        modeler = binding.wrap(self._ensure().GetModeler(), self._mod.IModeler)
        total, moment = 0.0, [0.0] * 3
        for body in bodies:
            block = binding.wrap(modeler.CreateBodyFromBox3(_doubles([*(mm_to_m(c) for c in base), *way, wide, wide, mm_to_m(size[axis])])), self._mod.IBody2)
            res = binding.wrap(body.Copy(), self._mod.IBody2).Operations2(INTERSECT, block)
            pieces, code = res if isinstance(res, tuple) else (res, 0)
            if code in (5, 1067):
                continue
            for p in pieces or ():
                v = binding.wrap(p, self._mod.IBody2).GetMassProperties(1.0)
                total += v[3] * 1e9
                moment = [m + v[3] * 1e9 * m_to_mm(c) for m, c in zip(moment, v[:3])]
        return total, [round(m / total, 3) for m in moment] if total else None
