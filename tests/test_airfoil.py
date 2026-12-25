import math

import pytest

from sw_aero_mcp import airfoil


def test_naca0012_symmetric_and_thickness():
    pts = airfoil.naca("0012", n=101)
    ys = [y for _, y in pts]
    assert max(ys) == pytest.approx(0.06, abs=0.0015)  # 12 % thick -> +-6 %
    assert min(ys) == pytest.approx(-max(ys), abs=1e-9)
    # well-known area of NACA 0012: ~0.0822 c^2
    assert airfoil.area(pts) == pytest.approx(0.0822, rel=0.01)


def test_order_te_le_te():
    pts = airfoil.naca("2412", n=40)
    assert pts[0][0] == pytest.approx(1.0, abs=1e-3)
    assert pts[-1][0] == pytest.approx(1.0, abs=1e-3)
    assert min(p[0] for p in pts) == pytest.approx(0.0, abs=1e-3)
    assert pts[0][1] > pts[-1][1]  # upper first, blunt TE


def test_closed_te():
    pts = airfoil.naca("0012", n=50, closed_te=True)
    assert math.dist(pts[0], pts[-1]) < 1e-6


def test_cambered_max_camber_position():
    pts = airfoil.naca("4412", n=200)
    n = len(pts) // 2
    upper, lower = pts[:n + 1][::-1], pts[n:]
    mid = [((u[0] + l[0]) / 2, (u[1] + l[1]) / 2) for u, l in zip(upper, lower)]
    x, y = max(mid, key=lambda p: p[1])
    assert y == pytest.approx(0.04, abs=0.002) and x == pytest.approx(0.4, abs=0.03)


def test_five_digit():
    pts = airfoil.naca("23012", n=80)
    assert max(y for _, y in pts) > 0.06
    with pytest.raises(ValueError):
        airfoil.naca("23112")


def test_bad_codes():
    for c in ("12", "abcd", "2400"):
        with pytest.raises(ValueError):
            airfoil.naca(c)


def test_read_dat_selig_and_lednicer(tmp_path):
    pts = airfoil.naca("2412", n=30)
    selig = tmp_path / "s.dat"
    selig.write_text("NACA 2412\n" + "\n".join(f"{x:.6f} {y:.6f}" for x, y in pts))
    got = airfoil.read_dat(str(selig))
    assert len(got) == len(pts) and got[0][0] == pytest.approx(1.0, abs=1e-3)
    n = len(pts) // 2
    upper, lower = pts[:n + 1][::-1], pts[n:]
    led = tmp_path / "l.dat"
    led.write_text("NACA 2412\n%d. %d.\n\n" % (len(upper), len(lower))
                   + "\n".join(f"{x:.6f} {y:.6f}" for x, y in upper) + "\n\n"
                   + "\n".join(f"{x:.6f} {y:.6f}" for x, y in lower))
    got2 = airfoil.read_dat(str(led))
    assert airfoil.area(got2) == pytest.approx(airfoil.area(pts), rel=1e-3)


def test_place_twist_nose_up():
    pts = airfoil.place([(0, 0), (1, 0)], chord=100, twist_deg=10)
    assert pts[0][1] > 0 > pts[1][1]  # LE up, TE down
    assert math.dist(*pts) == pytest.approx(100)


def test_max_thickness():
    assert airfoil.max_thickness(airfoil.naca("4412", n=150)) == pytest.approx(0.12, abs=0.002)
    assert airfoil.max_thickness(airfoil.naca("0009", n=150)) == pytest.approx(0.09, abs=0.002)
