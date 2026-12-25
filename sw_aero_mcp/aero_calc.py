"""Aircraft sizing calculations (SI units inside, no SolidWorks needed)."""

import math

G0 = 9.80665
R_AIR = 287.05287
GAMMA = 1.4


def isa(altitude_m: float, delta_t_k: float = 0.0) -> dict:
    """International Standard Atmosphere up to 20 km: T, p, rho, speed of sound, viscosity."""
    h = float(altitude_m)
    if not -500 <= h <= 20000:
        raise ValueError("altitude_m must be between -500 and 20000 m.")
    if h <= 11000:
        t_std = 288.15 - 0.0065 * h
        p = 101325.0 * (t_std / 288.15) ** (G0 / (0.0065 * R_AIR))
    else:
        t_std = 216.65
        p = 22632.06 * math.exp(-G0 * (h - 11000) / (R_AIR * t_std))
    t = t_std + delta_t_k
    rho = p / (R_AIR * t)
    mu = 1.458e-6 * t ** 1.5 / (t + 110.4)  # Sutherland
    return {"altitude_m": h, "temperature_k": round(t, 3), "temperature_c": round(t - 273.15, 3),
            "pressure_pa": round(p, 2), "density_kg_m3": round(rho, 6), "speed_of_sound_ms": round(math.sqrt(GAMMA * R_AIR * t), 3),
            "dynamic_viscosity_pa_s": mu, "kinematic_viscosity_m2_s": mu / rho}


def flight_performance(mass_kg: float, wing_area_m2: float, speed_ms: float, altitude_m: float = 0.0,
                       cl_max: float = 1.4, cd0: float = 0.03, aspect_ratio: float | None = None,
                       oswald_e: float = 0.8, mac_m: float | None = None, propulsive_eff: float = 0.7) -> dict:
    """Level-flight sizing at one speed: CL needed, drag polar CD0 + CL^2/(pi e AR), L/D, drag, power,
    stall speed, wing loading, Reynolds and Mach numbers."""
    if mass_kg <= 0 or wing_area_m2 <= 0 or speed_ms <= 0:
        raise ValueError("mass, wing area and speed must be positive.")
    atm = isa(altitude_m)
    rho = atm["density_kg_m3"]
    weight = mass_kg * G0
    q = 0.5 * rho * speed_ms ** 2
    cl = weight / (q * wing_area_m2)
    out = {"atmosphere": {k: atm[k] for k in ("density_kg_m3", "temperature_c", "speed_of_sound_ms")},
           "weight_n": round(weight, 3), "dynamic_pressure_pa": round(q, 3), "cl_required": round(cl, 4),
           "wing_loading_n_m2": round(weight / wing_area_m2, 3),
           "wing_loading_kg_m2": round(mass_kg / wing_area_m2, 3),
           "stall_speed_ms": round(math.sqrt(2 * weight / (rho * wing_area_m2 * cl_max)), 3),
           "mach": round(speed_ms / atm["speed_of_sound_ms"], 4)}
    out["stall_margin"] = round(speed_ms / out["stall_speed_ms"], 3)
    if cl > cl_max:
        out["warning"] = f"CL {cl:.2f} exceeds cl_max {cl_max}: below stall speed."
    if aspect_ratio:
        k = 1 / (math.pi * oswald_e * aspect_ratio)
        cd = cd0 + k * cl ** 2
        drag = q * wing_area_m2 * cd
        out.update({"cd": round(cd, 5), "induced_cd": round(k * cl ** 2, 5), "l_over_d": round(cl / cd, 3),
                    "drag_n": round(drag, 3), "power_required_w": round(drag * speed_ms, 2),
                    "shaft_power_w": round(drag * speed_ms / propulsive_eff, 2),
                    "best_l_over_d": round(0.5 / math.sqrt(cd0 * k), 3),
                    "speed_best_l_over_d_ms": round(math.sqrt(2 * weight / (rho * wing_area_m2 * math.sqrt(cd0 / k))), 3)})
    if mac_m:
        out["reynolds_mac"] = round(speed_ms * mac_m / atm["kinematic_viscosity_m2_s"])
    return out


def tail_volumes(wing_area_m2: float, mac_m: float, span_m: float, h_tail_area_m2: float, h_tail_arm_m: float,
                 v_tail_area_m2: float, v_tail_arm_m: float) -> dict:
    """Horizontal VH = Sh*lh/(S*c) and vertical VV = Sv*lv/(S*b) tail volume coefficients, against
    typical ranges (VH 0.35-0.8, VV 0.02-0.09)."""
    vh = h_tail_area_m2 * h_tail_arm_m / (wing_area_m2 * mac_m)
    vv = v_tail_area_m2 * v_tail_arm_m / (wing_area_m2 * span_m)

    def judge(v, lo, hi):
        return "low" if v < lo else "high" if v > hi else "typical"
    return {"vh": round(vh, 4), "vv": round(vv, 4), "vh_check": judge(vh, 0.35, 0.8), "vv_check": judge(vv, 0.02, 0.09),
            "typical": {"vh": "0.35-0.8 (gliders ~0.5, trainers 0.6-0.7)", "vv": "0.02-0.09 (light aircraft ~0.04)"}}


def reynolds(speed_ms: float, length_m: float, altitude_m: float = 0.0) -> dict:
    atm = isa(altitude_m)
    return {"reynolds": round(speed_ms * length_m / atm["kinematic_viscosity_m2_s"]),
            "mach": round(speed_ms / atm["speed_of_sound_ms"], 4)}


# --- body-of-revolution shapes (radius at x, 0 <= x <= L, tip at x = 0) ---------------------------------

NOSE_SHAPES = ("conical", "tangent_ogive", "elliptical", "parabolic", "power", "von_karman", "lv_haack")


def nose_radius(shape: str, x: float, length: float, radius: float, param: float = 0.5) -> float:
    L, R = length, radius
    x = min(max(x, 0.0), L)
    if shape == "conical":
        return R * x / L
    if shape == "tangent_ogive":
        rho = (R * R + L * L) / (2 * R)
        return math.sqrt(max(rho * rho - (L - x) ** 2, 0.0)) + R - rho
    if shape == "elliptical":
        return R * math.sqrt(max(1 - ((L - x) / L) ** 2, 0.0))
    if shape == "parabolic":  # param K' in 0..1
        k = param
        return R * (2 * (x / L) - k * (x / L) ** 2) / (2 - k)
    if shape == "power":  # param n, 0.5 = parabola-like
        return R * (x / L) ** param
    if shape in ("von_karman", "lv_haack"):
        c = 0.0 if shape == "von_karman" else 1.0 / 3.0
        th = math.acos(1 - 2 * x / L)
        return R / math.sqrt(math.pi) * math.sqrt(max(th - math.sin(2 * th) / 2 + c * math.sin(th) ** 3, 0.0))
    raise ValueError(f"shape must be one of {', '.join(NOSE_SHAPES)}.")


def nose_profile(shape: str, length: float, radius: float, n: int = 25, param: float = 0.5) -> list:
    """[(x, r)] from tip (0, 0) to base (L, R), clustered near the tip."""
    pts = []
    for i in range(n):
        t = i / (n - 1)
        x = length * (1 - math.cos(t * math.pi / 2))  # dense at the tip
        pts.append((x, nose_radius(shape, x, length, radius, param)))
    pts[-1] = (length, radius)
    return pts


def superellipse(width: float, height: float, exponent: float = 2.0, n: int = 32) -> list:
    """Closed section points (u, v) about its centre, starting at the top: exponent 2 = ellipse,
    higher = boxier (4 ~ rounded rectangle)."""
    pts = []
    a, b, e = width / 2, height / 2, exponent
    for i in range(n):
        t = 2 * math.pi * i / n + math.pi / 2
        c, s = math.cos(t), math.sin(t)
        pts.append((a * math.copysign(abs(c) ** (2 / e), c), b * math.copysign(abs(s) ** (2 / e), s)))
    return pts
