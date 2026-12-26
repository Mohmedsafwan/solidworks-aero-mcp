import pytest

pytest.importorskip("pythoncom", reason="the session classes need pywin32")

from sw_aero_mcp.session_batch3 import mac_geometry  # noqa: E402


def test_mac_rectangular_wing():
    r = mac_geometry(200, 200, 1000)
    assert r["mac_mm"] == pytest.approx(200)
    assert r["mac_spanwise_station_mm"] == pytest.approx(500)
    assert r["aspect_ratio"] == pytest.approx(10)  # 2000 mm span / 200 mm chord


def test_mac_tapered_swept():
    r = mac_geometry(300, 150, 1000, sweep_le_deg=20)
    assert r["mac_mm"] == pytest.approx(233.3333, abs=1e-3)
    assert r["mac_spanwise_station_mm"] == pytest.approx(444.4444, abs=1e-3)
    assert r["wing_area_both_sides_mm2"] == pytest.approx(450000)


def test_mac_rejects_bad_input():
    with pytest.raises(Exception):
        mac_geometry(0, 100, 500)


def test_flat_blank_volume_matches_solidworks():
    # SolidWorks volumes measured live (T 1.5, R 2, depth 20, K 0.4)
    from sw_aero_mcp.session_more import MoreTools
    for pts, sw in (([[0, 20], [0, 0], [30, 0], [30, 20]], 2119.19), ([[30, 20], [30, 0], [0, 0], [0, 20]], 1939.19),
                    ([[0, 0], [40, 0], [40, 25]], 1959.60), ([[0, 0], [20, 0], [35, 15]], 1251.49)):
        assert abs(MoreTools.flat_blank_length(pts, 1.5, 2.0, 0.4)["mid_length_mm"] * 30 - sw) < 0.05
