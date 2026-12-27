"""The hand calculations against textbook answers. No SolidWorks needed."""

import math

import pytest

from sw_aero_mcp import airfoil, strength as st

TUBE = st.section({"od": 25.4, "wall": 0.889})
BAR = st.section({"height": 20, "width": 10})
E, G, RHO = 200000.0, 77000.0, 7850.0


def test_sections():
    assert BAR["Iz"] == pytest.approx(10 * 20 ** 3 / 12) and BAR["A"] == 200
    assert st.section({"d": 10})["Iz"] == pytest.approx(math.pi * 10 ** 4 / 64)
    assert st.section({"height": 20, "width": 10})["J"] == pytest.approx(0.229 * 20 * 10 ** 3, rel=.002)
    box = st.section({"height": 40, "width": 20, "wall": 2})
    assert box["A"] == 40 * 20 - 36 * 16 and box["Iz"] == pytest.approx((20 * 40 ** 3 - 16 * 36 ** 3) / 12)
    i = st.section({"height": 100, "width": 50, "web": 5, "flange": 8})
    assert i["A"] == 2 * 50 * 8 + 84 * 5
    for bad in ({}, {"od": 10, "wall": 6}, {"height": 10}):
        with pytest.raises(ValueError):
            st.section(bad)


def test_beam_formulas():
    length, p, ei = 1000.0, -500.0, E * BAR["Iz"]
    tip = st.beam(length, BAR, E, RHO, [{"at_mm": 0, "kind": "fixed"}], [{"at_mm": 1000, "force_n": p}], 250)
    assert tip["max_deflection_mm"] == pytest.approx(p * length ** 3 / (3 * ei), rel=1e-5)
    assert abs(tip["max_moment_nm"]) == pytest.approx(500) and tip["reactions"][0]["force_n"] == pytest.approx(500)
    assert tip["bending_stress_mpa"] == pytest.approx(500e3 * 10 / BAR["Iz"], rel=1e-5) and tip["yield_margin"] == pytest.approx(250 / 750 - 1, abs=.001)
    mid = st.beam(length, BAR, E, RHO, [{"at_mm": 0}, {"at_mm": 1000}], [{"n_per_mm": -2}])
    assert mid["max_deflection_mm"] == pytest.approx(-5 * 2 * length ** 4 / (384 * ei), rel=1e-5) and mid["max_moment_nm"] == pytest.approx(250, rel=1e-6)
    assert mid["first_frequency_hz"] == pytest.approx(math.pi / 2 * math.sqrt(ei * 1000 / (BAR["A"] * RHO * 1e-9) / length ** 4), rel=.002)
    ramp = st.beam(length, BAR, E, RHO, [{"at_mm": 0, "kind": "fixed"}], [{"n_per_mm": -2, "n_per_mm_end": 0}])
    assert ramp["max_deflection_mm"] == pytest.approx(-2 * length ** 4 / (30 * ei), rel=1e-4)
    three = st.beam(length, BAR, E, RHO, [{"at_mm": 0}, {"at_mm": 500}, {"at_mm": 1000}], [{"n_per_mm": -1}])
    assert [r["force_n"] for r in three["reactions"]] == pytest.approx([187.5, 625, 187.5], rel=1e-5)
    turn = st.beam(length, BAR, E, RHO, [{"at_mm": 0, "kind": "fixed"}], [{"at_mm": 1000, "moment_nm": 100}])
    assert turn["max_deflection_mm"] == pytest.approx(100e3 * length ** 2 / (2 * ei), rel=1e-5)
    with pytest.raises(ValueError, match="not held"):
        st.beam(length, BAR, E, RHO, [{"at_mm": 0}], [{"at_mm": 1000, "force_n": 1}])


def test_frame_is_a_beam_and_a_truss():
    out = st.frame([[0, 0, 0], [500, 0, 0]], [(0, 1)], TUBE, E, G, RHO, {0: "fixed"}, {1: [0, -100, 0, 5000, 0, 0]})
    assert out["displacement"][1][1] == pytest.approx(-100 * 500 ** 3 / (3 * E * TUBE["Iz"]), rel=1e-9)
    assert out["reactions"][0][:6] == pytest.approx([0, 100, 0, -5000, 0, 50000], abs=1e-6)
    stress = st.member_stress(out["members"][0], TUBE, E, 400)
    assert stress["bending_mpa"] == pytest.approx(50000 * 12.7 / TUBE["Iz"], rel=1e-4) and stress["torsion_mpa"] == pytest.approx(5000 * 12.7 / TUBE["J"], rel=1e-3)
    a, b = 1000 / math.sqrt(2), 1000 / math.sqrt(2)
    truss = st.frame([[-a, 0, 0], [a, 0, 0], [0, -b, 0]], [(0, 2), (1, 2)], TUBE, E, G, RHO, {0: "pinned", 1: "pinned", 2: [2]}, {2: [0, -1000, 0]}, pinned=True)
    assert [m["axial"] for m in truss["members"]] == pytest.approx([1000 / math.sqrt(2)] * 2)
    push = st.frame([[-a, 0, 0], [a, 0, 0], [0, -b, 0]], [(0, 2), (1, 2)], TUBE, E, G, RHO, {0: "pinned", 1: "pinned", 2: [2]}, {2: [0, 1000, 0]}, pinned=True)
    assert "buckling_margin" in st.member_stress(push["members"][0], TUBE, E, 400)
    tilted = st.frame([[0, 0, 0], [300, 400, 0]], [(0, 1)], TUBE, E, G, RHO, {0: "fixed"}, {1: [0, 0, -100]})
    assert tilted["displacement"][1][2] == pytest.approx(-100 * 500 ** 3 / (3 * E * TUBE["Iz"]), rel=1e-9)
    with pytest.raises(ValueError, match="loose"):
        st.frame([[0, 0, 0], [500, 0, 0]], [(0, 1)], TUBE, E, G, RHO, {0: "pinned"}, {1: [0, -100, 0]}, pinned=True)
    many = [[100 * i, 0, 0] for i in range(11)]
    assert st.frame(many, [(i, i + 1) for i in range(10)], TUBE, E, G, RHO, {0: "fixed"}, {})["frequency_hz"] == pytest.approx(
        1.8751 ** 2 / (2 * math.pi) * math.sqrt(E * TUBE["Iz"] * 1000 / (TUBE["A"] * RHO * 1e-9) / 1000 ** 4), rel=.01)


def test_column_and_panel():
    long = st.column(2000, BAR, E, 250)
    assert long["rule"] == "Euler" and long["critical_n"] == pytest.approx(math.pi ** 2 * E * BAR["Iy"] / 2000 ** 2)
    short = st.column(100, BAR, E, 250)
    assert short["rule"] == "Johnson" and 200 < short["critical_mpa"] < 250
    assert st.column(2000, BAR, E, 250, "free")["critical_n"] == pytest.approx(long["critical_n"] / 4)
    p = st.panel(200, 200, 1, 70000, .33, 2780, pressure=.01, compression=5)
    unit = math.pi ** 2 * 70000 / (12 * (1 - .33 ** 2)) * (1 / 200) ** 2
    assert p["buckling_compression_mpa"] == pytest.approx(4 * unit, rel=1e-4) and p["buckling_shear_mpa"] == pytest.approx(9.34 * unit, rel=1e-4)
    assert p["bending_stress_mpa"] == pytest.approx(.2874 * .01 * 200 ** 2, rel=1e-6) and p["deflection_mm"] == pytest.approx(.0444 * .01 * 200 ** 4 / 70000, rel=1e-4)
    d = 70e9 * .001 ** 3 / (12 * (1 - .33 ** 2))
    assert p["first_frequency_hz"] == pytest.approx(math.pi / 2 * 2 / .2 ** 2 * math.sqrt(d / 2.78), rel=1e-4)
    held = st.panel(200, 200, 1, 70000, .33, 2780, "clamped")
    assert held["first_frequency_hz"] / p["first_frequency_hz"] == pytest.approx(35.99 / 19.74, rel=.005)


def test_joints():
    square = [[-50, -50], [50, -50], [50, 50], [-50, 50]]
    straight = st.fastener_group(square, [0, -4000], [0, 0], [6] * 4)
    assert [round(f["shear"]) for f in straight] == [1000] * 4
    beside = st.fastener_group(square, [0, -4000], [200, 0], [6] * 4)
    turn = 4000 * 200 / (4 * math.hypot(50, 50))
    assert max(f["shear"] for f in beside) == pytest.approx(math.hypot(turn / math.sqrt(2), 1000 + turn / math.sqrt(2)))
    assert sum(f["force"][1] for f in beside) == pytest.approx(-4000) and sum(f["force"][0] for f in beside) == pytest.approx(0, abs=1e-9)
    l = st.lug(40, 12, 6, 22, 10000, 450, 380)
    assert l["allowable_n"]["net section"] == 450 * 28 * 6 and l["weakest"] == "bearing"
    with pytest.raises(ValueError):
        st.lug(10, 12, 6, 22, 100, 450, 380)


def test_fatigue():
    calm = st.fatigue([{"max_mpa": 50, "min_mpa": -50, "cycles": 1e6}], 1000)
    assert calm["passes_to_failure"] is None
    at_top = st.fatigue([{"max_mpa": 899.999, "min_mpa": -899.999, "cycles": 1}], 1000)
    assert at_top["blocks"][0]["cycles_to_failure"] == pytest.approx(1000, rel=.01)
    mean = st.fatigue([{"max_mpa": 400, "min_mpa": 0, "cycles": 1000}], 500, "aluminium")
    assert mean["blocks"][0]["equal_amplitude_mpa"] == pytest.approx(200 / (1 - .4), rel=1e-5)
    two = st.fatigue([{"max_mpa": 400, "min_mpa": 0, "cycles": 500}, {"max_mpa": 400, "min_mpa": 0, "cycles": 500}], 500, "aluminium")
    assert two["damage_per_pass"] == pytest.approx(mean["damage_per_pass"])


def test_mount_vessel_heat():
    m = st.mount(2, 50, .05, forcing_hz=100, psd=.04, drop_mm=0.0001)
    f = math.sqrt(50000 / 2) / (2 * math.pi)
    assert m["natural_frequency_hz"] == pytest.approx(f, rel=1e-4) and m["isolates"] and m["drop_peak_g"] == pytest.approx(2, abs=.01)
    assert m["random_rms_g"] == pytest.approx(math.sqrt(math.pi / 2 * f * 10 * .04), rel=1e-4)
    thin = st.vessel(200, 1, 1, 70000, .33, 300)
    assert thin["hoop_mpa"] == pytest.approx(99.5, rel=.001) and thin["axial_mpa"] == pytest.approx(thin["hoop_mpa"] / 2, rel=.02)
    ball = st.vessel(200, 1, 1, 70000, .33, 300, shape="sphere")
    assert ball["hoop_mpa"] == pytest.approx(49.5, rel=.01)
    w = st.wall_heat([{"thickness_mm": 10, "conductivity_w_mk": .04}, {"thickness_mm": 1, "conductivity_w_mk": 16}], 1000, 20, cold_film=20)
    assert w["heat_w_m2"] == pytest.approx(980 / (.25 + .001 / 16 + .05), rel=1e-5) and w["temperatures"][-1]["to_c"] == pytest.approx(20)
    g = st.growth(1000, 100, 23.6e-6, 72000, 300, 11.7e-6)
    assert g["grows_mm"] == pytest.approx(2.36) and g["stress_if_held_mpa"] == pytest.approx(-169.92) and g["difference_to_the_other_mm"] == pytest.approx(1.19)


PLY = {"e1": 181, "e2": 10.3, "g12": 7.17, "nu12": .28, "xt": 1500, "xc": 1500, "yt": 40, "yc": 246, "s": 68}  # T300/5208


def test_laminate():
    one = st.laminate([0], .125, PLY, [100, 0, 0])
    assert one["ex_gpa"] == pytest.approx(181, rel=1e-5) and one["plies"][0]["s1_mpa"] == pytest.approx(800) and one["load_factor_to_first_failure"] == pytest.approx(1500 / 800, rel=1e-4)
    side = st.laminate([90], .125, PLY, [1, 0, 0])
    assert side["ex_gpa"] == pytest.approx(10.3, rel=1e-5) and side["plies"][0]["s2_mpa"] == pytest.approx(8)
    quasi = st.laminate([0, 45, -45, 90, 90, -45, 45, 0], .125, PLY, [100, 0, 0])
    assert quasi["ex_gpa"] == pytest.approx(69.7, rel=.005) and quasi["gxy_gpa"] == pytest.approx(26.9, rel=.005) and quasi["nuxy"] == pytest.approx(.30, abs=.01)
    assert quasi["symmetric"] and quasi["balanced"] and not st.laminate([0, 90], .125, PLY, [1, 0, 0])["symmetric"]
    bend = st.laminate([0] * 8, .125, PLY, [0, 0, 0, 100, 0, 0])
    assert abs(bend["plies"][0]["s1_mpa"]) == pytest.approx(600, rel=1e-4)


def test_machine_parts():
    b = st.bearing(25.5, 2.55, rpm=1000, hours=16666.667)
    assert b["life_million_turns"] == pytest.approx(1000) and b["life_hours"] == pytest.approx(16666.7) and b["rating_needed_kn"] == pytest.approx(25.5, rel=1e-4)
    round_ = st.cam(20, [{"to_deg": 360}], 10)
    assert all(math.hypot(*p) == pytest.approx(20) for p in round_["outline"]) and round_["pressure_angle_deg"] == 0
    c = st.cam(30, [{"to_deg": 120, "lift_mm": 10}, {"to_deg": 180}, {"to_deg": 300, "lift_mm": 0, "motion": "harmonic"}, {"to_deg": 360}], 12)
    assert math.hypot(*c["outline"][150]) == pytest.approx(40, abs=1e-6) and 10 < c["pressure_angle_deg"] < 20 and not c["undercut"]
    with pytest.raises(ValueError):
        st.cam(30, [{"to_deg": 180, "lift_mm": 10}])
    assert st.gauge(20)["thickness_in"] == .0320 and st.gauge(16, "steel")["thickness_in"] == .0598 and st.gauge(0)["thickness_in"] == .3249
    cut = st.cutting("aluminium", 10, 2, top_rpm=20000)
    assert cut["rpm"] == 9549 and cut["feed_mm_min"] == pytest.approx(1909.9, rel=.001)


def test_flow():
    slow = st.duct(1, 10, 1000, 860, 20)
    speed = 1 / 60000 / (math.pi * .01 ** 2 / 4)
    assert slow["flow"] == "laminar" and slow["pressure_loss_kpa"] == pytest.approx(32 * .860 * 20e-3 * speed * 1 / .01 ** 2 / 1000, rel=1e-4)
    fast = st.duct(100, 20, 10000, 998, 1)
    f = .02
    for _ in range(50):  # Colebrook
        f = (-2 * math.log10(.0015 / 20 / 3.7 + 2.51 / (fast["reynolds"] * math.sqrt(f)))) ** -2
    assert fast["flow"] == "turbulent" and fast["friction_factor"] == pytest.approx(f, rel=.02)
    still = st.panels(airfoil.naca("0012", 60, True), 0)
    lift = st.panels(airfoil.naca("0012", 60, True), 5)
    assert abs(still["cl"]) < 1e-6 and lift["cl"] == pytest.approx(.60, abs=.02) and abs(lift["cm_quarter"]) < .02
    bent = st.panels(airfoil.naca("2412", 60, True), 0)
    assert bent["cl"] == pytest.approx(.256, abs=.01) and bent["cm_quarter"] == pytest.approx(-.053, abs=.006)
    circle = [((1 + math.cos(2 * math.pi * i / 80)) / 2, math.sin(2 * math.pi * i / 80) / 2) for i in range(81)]
    assert min(p[2] for p in st.panels(circle, 0)["points"]) == pytest.approx(-3, abs=.1)
