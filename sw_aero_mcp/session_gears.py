"""Spur gears with true involute teeth, built from sketches SolidWorks can edit."""

import math

from solidworks_mcp.errors import SolidWorksError

from .gear_math import gear_area, gear_sizes, tooth_gap


class GearTools:
    def add_spur_gear(self, module_mm: float, teeth: int, width_mm: float, bore_mm: float = 0.0,
                      pressure_angle_deg: float = 20.0, backlash_mm: float = 0.0, name: str = "Gear") -> dict:
        """A spur gear about the z axis: a blank, one tooth space cut out of it, and that repeated."""
        size, gap = gear_sizes(module_mm, teeth, pressure_angle_deg), tooth_gap(module_mm, teeth, pressure_angle_deg, backlash_mm)
        teeth = int(teeth)
        if width_mm <= 0:
            raise SolidWorksError("width_mm must be above 0.")
        if bore_mm < 0 or bore_mm > size["root_diameter_mm"] - 2 * module_mm:
            raise SolidWorksError(f"bore_mm must leave a rim of at least one module under the teeth: at most "
                                  f"{size['root_diameter_mm'] - 2 * module_mm:g} here.")
        self._require_part()
        if self._part_bodies():
            raise SolidWorksError("A gear starts a part of its own: call new_part first, and add its hub to it afterwards.")
        self.add_disc(size["tip_diameter_mm"], width_mm, name=name)
        if bore_mm:
            self.add_hole(bore_mm, 0, 0, name=f"{name}_Bore")
        upper, corner = gap["flank"], gap["root_corner"]
        lower = [[x, -y] for x, y in upper]
        foot = math.dist(corner, upper[0]) > 1e-6  # the root lies below the base circle: a radial piece of flank
        path = [{"line": lower[0]}] if foot else []
        clear = size["tip_diameter_mm"] / 2 + module_mm  # closed outside the blank: a chord would leave a sliver of the tip
        path += [{"spline": lower[1:]}, {"line": [clear, lower[-1][1]]}, {"line": [clear, upper[-1][1]]}, {"line": upper[-1]},
                 {"spline": upper[-2::-1]}]
        path += [{"line": corner}] if foot else []
        start = [corner[0], -corner[1]]
        path.append({"arc": start, "through": [gap["root_mm"], 0.0]})
        sketch = self.add_sketch("front", start, path, name=f"{name}_Gap")["sketch"]
        self.cut_sketch(sketch, reverse=True, name=f"{name}_Space")
        result = self.add_circular_pattern(teeth, 0, 0, feature_name=f"{name}_Space")
        expected = (gear_area(module_mm, teeth, pressure_angle_deg, backlash_mm) - math.pi * bore_mm ** 2 / 4) * width_mm
        volume = self._volume()
        if abs(volume - expected) > 0.005 * expected:
            raise SolidWorksError(f"The gear holds {volume:.1f} mm3 where {expected:.1f} was calculated: SolidWorks built the "
                                  "teeth wrongly.")
        out = {"ok": True, "feature": name, "features": [name, *([f"{name}_Bore"] if bore_mm else []), f"{name}_Space",
                                                         result.get("feature")],
               **{k: round(v, 4) for k, v in size.items()}, "teeth": teeth, "module_mm": module_mm,
               "expected_volume_mm3": round(expected, 2), "mass_properties": result["mass_properties"],
               "gap_at_deg": 0.0, "note": "A space between two teeth lies on +x. Centre distance of a pair: module x (z1 + z2) / 2. "
               "With this gear at the left, turn the right one by 180 / its teeth if it has an even number, else by 0."}
        fewest = math.ceil(2 / math.sin(math.radians(pressure_angle_deg)) ** 2)
        if teeth < fewest:
            out["warning"] = (f"Under {fewest} teeth the tip of a large mating gear touches the flank near the root (a cutter would "
                              "undercut it). Check the pair with check_interference over a turn, or take more teeth.")
        return out
