"""Spur gears by calculation: sizes, tooth shape (involute) and the area of a gear, in mm and degrees."""

import math

from solidworks_mcp.errors import SolidWorksError


def involute(angle_rad: float) -> float:
    return math.tan(angle_rad) - angle_rad


def gear_sizes(module_mm: float, teeth: int, pressure_angle_deg: float = 20.0) -> dict:
    """Diameters of a full-depth gear: tip m (z + 2), root m (z - 2.5), base circle d cos(pressure angle)."""
    if module_mm <= 0 or teeth != int(teeth) or teeth < 6:
        raise SolidWorksError("module_mm must be above 0 and teeth a whole number of at least 6.")
    if not 14 <= pressure_angle_deg <= 30:
        raise SolidWorksError("pressure_angle_deg lies between 14 and 30; 20 is the standard.")
    d = module_mm * teeth
    return {"pitch_diameter_mm": d, "tip_diameter_mm": module_mm * (teeth + 2), "root_diameter_mm": module_mm * (teeth - 2.5),
            "base_diameter_mm": d * math.cos(math.radians(pressure_angle_deg))}


def half_gap(r: float, module_mm: float, teeth: int, pressure_angle_deg: float, backlash_mm: float) -> float:
    """Half the angle (rad) of the space between two teeth at radius r; below the base circle the flank is radial."""
    base = module_mm * teeth / 2 * math.cos(math.radians(pressure_angle_deg))
    at = involute(math.acos(min(1.0, base / r)))
    pitch = math.pi / (2 * teeth) + backlash_mm / (2 * module_mm * teeth)  # each gear gives half of the pair's backlash
    return pitch - involute(math.radians(pressure_angle_deg)) + at


def tooth_gap(module_mm: float, teeth: int, pressure_angle_deg: float = 20.0, backlash_mm: float = 0.0, points: int = 9) -> dict:
    """The outline of one space between teeth, centred on +x: root radius, start of the flank and points along it."""
    size = gear_sizes(module_mm, teeth, pressure_angle_deg)
    root, tip, base = (size[k] / 2 for k in ("root_diameter_mm", "tip_diameter_mm", "base_diameter_mm"))
    if not 0 <= backlash_mm < module_mm / 2:
        raise SolidWorksError("backlash_mm lies between 0 and half the module; 0.05 times the module is usual.")
    if half_gap(tip, module_mm, teeth, pressure_angle_deg, backlash_mm) >= math.pi / teeth:
        raise SolidWorksError(f"The teeth would be pointed below the tip circle: {teeth} teeth are too few at this pressure angle.")
    low, high = max(root, base), tip + 0.15 * module_mm  # a little past the tip, so the cut runs out of the blank
    # evenly spaced along the involute's roll angle, where the curve bends most near the base circle
    rolls = [math.sqrt(max(0.0, (r / base) ** 2 - 1)) for r in (low, high)]
    radii = [base * math.sqrt(1 + (rolls[0] + (rolls[1] - rolls[0]) * i / (points - 1)) ** 2) for i in range(points)]
    angles = [half_gap(r, module_mm, teeth, pressure_angle_deg, backlash_mm) for r in radii]
    flank = [[r * math.cos(a), r * math.sin(a)] for r, a in zip(radii, angles)]
    floor = angles[0]
    if floor <= 0.002:
        raise SolidWorksError("The space between the teeth closes at the root: take fewer teeth or a smaller pressure angle.")
    return {"root_mm": root, "root_corner": [root * math.cos(floor), root * math.sin(floor)], "flank": flank}


def gear_area(module_mm: float, teeth: int, pressure_angle_deg: float = 20.0, backlash_mm: float = 0.0, steps: int = 2000) -> float:
    """Area of the gear without a bore, for a hand check of its volume."""
    size = gear_sizes(module_mm, teeth, pressure_angle_deg)
    root, tip = size["root_diameter_mm"] / 2, size["tip_diameter_mm"] / 2
    low, step, gap = max(root, size["base_diameter_mm"] / 2), (tip - root) / steps, 0.0
    for i in range(steps):
        r = root + (i + 0.5) * step
        gap += 2 * half_gap(max(r, low), module_mm, teeth, pressure_angle_deg, backlash_mm) * r * step
    return math.pi * tip * tip - teeth * gap
