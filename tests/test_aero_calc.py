import math
import pytest
from sw_aero_mcp import aero_calc as a


def test_isa_sea_level_and_11km():
    s = a.isa(0)
    assert s["density_kg_m3"] == pytest.approx(1.225, abs=1e-3)
    assert s["speed_of_sound_ms"] == pytest.approx(340.29, abs=0.05)
    t = a.isa(11000)
    assert t["temperature_k"] == pytest.approx(216.65, abs=0.01)
    assert t["pressure_pa"] == pytest.approx(22632, rel=1e-3)


def test_flight_performance_hand_calc():
    r = a.flight_performance(10, 1.0, 20, 0, cl_max=1.2, cd0=0.03, aspect_ratio=8, oswald_e=0.8, mac_m=0.35)
    q = 0.5 * 1.225 * 400
    cl = 10 * 9.80665 / q
    assert r["cl_required"] == pytest.approx(cl, abs=1e-3)
    cd = 0.03 + cl ** 2 / (math.pi * 0.8 * 8)
    assert r["drag_n"] == pytest.approx(q * cd, rel=1e-3)
    assert r["stall_speed_ms"] == pytest.approx(math.sqrt(2 * 98.0665 / (1.225 * 1.2)), rel=1e-3)
    assert r["reynolds_mac"] == pytest.approx(20 * 0.35 / 1.46e-5, rel=0.02)


def test_tail_volumes():
    r = a.tail_volumes(1.0, 0.3, 3.0, 0.2, 0.9, 0.1, 0.9)
    assert r["vh"] == pytest.approx(0.6)
    assert r["vv"] == pytest.approx(0.03)
    assert r["vh_check"] == "typical"


@pytest.mark.parametrize("shape", a.NOSE_SHAPES)
def test_nose_shapes_end_at_base(shape):
    p = a.nose_profile(shape, 100, 20, 25)
    assert p[0][1] == pytest.approx(0, abs=1e-6)
    assert p[-1] == (100, 20)
    assert all(0 <= r <= 20 + 1e-9 for _, r in p)


def test_superellipse_extents():
    pts = a.superellipse(80, 100, 2, 32)
    assert max(u for u, _ in pts) == pytest.approx(40)
    assert max(v for _, v in pts) == pytest.approx(50)
    assert pts[0] == pytest.approx((0, 50), abs=1e-9)
