"""GD&T rules and tolerance calculations (no SolidWorks)."""
import ast
import inspect

import pytest
from solidworks_mcp.errors import SolidWorksError

from sw_aero_mcp import gdt_math as g
from sw_aero_mcp import server


def test_symbols_are_those_of_solidworks():
    """Seven of these were wrong once, and the frames had no symbol: the names of lang/english/gtol.sym."""
    assert {v[0] for v in g.CHARACTERISTICS.values()} == {
        "STRAIGHT", "FLAT", "CIRC", "CYL", "SPROF", "LPROF", "ANGULAR", "PERP", "PARA", "POSI", "SYMMETRY", "CONC", "SRUN", "TRUN"}


@pytest.mark.parametrize("args", [
    ("position", 0.2, ["A", "B(M)", "C"], True, "mmc", 20), ("flatness", 0.05), ("profile_surface", 0.3, ["A-B"]),
    ("perpendicularity", 0, ["A"], True, "mmc"), ("total_runout", 0.02, ["A-B"]), ("position", 0.5, None, True)])
@pytest.mark.parametrize("unit", [1.0, 25.4])
def test_frames_survive_both_formats(args, unit):
    spec = g.frame_spec(*args)
    assert g.same_frame(g.read_xml(g.frame_xml(spec, unit), unit), spec, unit)
    symbol, condition, value, datums = g.symbol_frame(spec, unit)
    back = g.read_symbols((symbol, condition, "", "", "", ""), (value, "", *datums), spec["diameter"],
                          g.value_text(spec["projected_mm"], unit) if spec["projected_mm"] else None, unit)
    assert g.same_frame(back, spec, unit)


def test_frame_words():
    assert g.frame_words(g.frame_spec("position", 0.2, ["a", "B(m)"], True, "mmc", 20)) == "position dia 0.2 (M) (P) 20 | A | B(M)"
    assert g.value_text(0.05) == "0.05" and g.value_text(0.05, 25.4) == "0.00197"


@pytest.mark.parametrize("args, why", [
    (("flatness", 0.1, ["A"]), "takes no datum"), (("parallelism", 0.1), "needs a datum"), (("runout", 0.1), "needs a datum"),
    (("position", 0, ["A"]), "above 0"), (("flatness", 0.1, None, True), "round"), (("runout", 0.1, ["A"], False, "mmc"), "takes no mmc"),
    (("position", 0.1, ["A", "A"]), "twice"), (("position", 0.1, ["I"]), "datum reference"), (("runout", 0.1, ["A(M)"]), "take no"),
    (("position", 0.1, ["A", "B", "C", "D"]), "three"), (("flatness", 0.1, None, False, "", 10), "projected"),
    (("squareness", 0.1, ["A"]), "one of"), (("position", 0.1, ["A"], True, "tangent_plane"), "flat face")])
def test_frames_the_standards_do_not_allow(args, why):
    with pytest.raises(SolidWorksError, match=why):
        g.frame_spec(*args)


def test_free_state_only_on_drawings():
    spec = g.frame_spec("flatness", 0.3, modifier="free_state")
    assert g.symbol_frame(spec)[2] == "0.3<MOD-FREES>"
    with pytest.raises(SolidWorksError, match="drawing"):
        g.frame_xml(spec)


def test_findings():
    good = {"name": "G1", "frames": [g.frame_spec("position", 0.2, ["A"], True)], "attached": True}
    datum = {"name": "D1", "label": "A"}
    assert g.gdt_findings([good], [datum], [], 2) == []
    assert "not on any" in g.gdt_findings([good], [], [], 2)[0]["problem"]
    assert "basic" in g.gdt_findings([good], [datum], [], 0)[0]["problem"]
    assert "twice" in g.gdt_findings([good], [datum, {"name": "D2", "label": "A"}], [], 2)[0]["problem"]
    assert "No frame" in g.gdt_findings([], [datum], [], 0)[0]["problem"]
    targets = [{"name": f"T{i}", "label": f"A{i}"} for i in (1, 2, 3)]
    assert g.gdt_findings([good], [], targets, 2) == [] and "3 points" in g.gdt_findings([good], [], targets[:2], 2)[0]["problem"]
    assert "nothing" in g.gdt_findings([{**good, "attached": False}], [datum], [], 2)[0]["problem"]
    odd = {"name": "G2", "frames": [{**good["frames"][0], "characteristic": "none"}]}
    assert "symbol" in g.gdt_findings([odd], [], [], 0)[0]["problem"]


@pytest.mark.parametrize("size, code, low, high", [  # printed ISO 286 tables
    (25, "H7", 0, 21), (25, "g6", -20, -7), (25, "k6", 2, 15), (25, "p6", 22, 35), (25, "f7", -41, -20), (10, "js6", -4.5, 4.5),
    (50, "K7", -18, 7), (50, "N7", -33, -8), (50, "P7", -42, -17), (50, "M7", -25, 0), (8, "H11", 0, 90), (8, "c11", -170, -80),
    (100, "S7", -93, -58), (300, "M6", -41, -9), (20, "J7", -9, 12), (20, "j6", -4, 9), (3, "K6", -6, 0), (30, "u6", 48, 61),
    (6, "F7", 10, 22), (6, "m6", 4, 12), (120, "e8", -126, -72), (500, "h9", -155, 0)])
def test_iso_286(size, code, low, high):
    assert g.zone(size, code) == (low, high)


def test_iso_fit():
    r = g.iso_fit(25, "H7", "g6")
    assert (r["fit"], r["min_clearance_mm"], r["max_clearance_mm"], r["hole"]["max_mm"]) == ("clearance", 0.007, 0.041, 25.021)
    r = g.iso_fit(25, "H7", "p6")
    assert (r["fit"], r["max_interference_mm"]) == ("interference", 0.035)
    assert g.iso_fit(25, "H7", "k6")["fit"] == "transition" and "shaft" not in g.iso_fit(25)
    for bad in ((25, "g6"), (25, "H7", "H7"), (600,), (25, "Q7"), (25, None, None), (10, None, "t6"), (25, "H20")):
        with pytest.raises(SolidWorksError):
            g.iso_fit(*bad)


def test_iso_2768():
    r = g.general_tolerance(50, "mK")
    assert (r["linear_plus_minus_mm"], r["perpendicularity_mm"], r["flatness_mm"], r["runout_mm"]) == (0.3, 0.4, 0.2, 0.2)
    assert r["angle_plus_minus_deg"] == 0.5 and g.general_tolerance(51)["angle_plus_minus_deg"] == 0.3333
    assert g.general_tolerance(30, "f")["linear_plus_minus_mm"] == 0.1
    assert g.general_tolerance(3000, "f")["linear_plus_minus_mm"] is None
    for bad in ((0.2, "m"), (50, "x"), (50, "K")):
        with pytest.raises(SolidWorksError):
            g.general_tolerance(*bad)


def test_general_note():
    assert g.general_note("mK") == "GENERAL TOLERANCES ISO 2768-mK"
    assert g.general_note(None, 0.1, 0.5, 0.3, ["A", "B"]).split("\n")[1:] == [
        "LINEAR SIZES ±0.1", "ANGULAR SIZES ±0.5°", "<IGTOL-SPROF> 0.3 | A | B"]
    for bad in ((), ("m", 0.1), (None, 0.1, None, None, ["A"]), (None, -1)):
        with pytest.raises(SolidWorksError):
            g.general_note(*bad)


def test_stack():
    links = [{"name": "housing", "size_mm": 50, "plus": 0.1}, {"name": "bearing", "size_mm": -12, "plus": 0, "minus": 0.12, "times": 2},
             {"name": "spacer", "size_mm": -25.5, "plus": 0.05}]
    r = g.tolerance_stack(links, 0.2, 1)
    assert r["nominal_gap_mm"] == 0.5 and r["worst_case_mm"] == [0.35, 0.89] and r["middle_mm"] == 0.62
    assert r["statistical_plus_minus_mm"] == round((0.1**2 + 2 * 0.06**2 + 0.05**2) ** 0.5, 5) and r["worst_case_holds"]
    assert abs(sum(x["share_percent"] for x in r["links"]) - 100) < 0.2
    r = g.tolerance_stack(links, 0.4, 1)
    assert not r["worst_case_holds"] and r["statistical_holds"] and 0 < r["expected_rejects_percent"] < 0.1
    for bad in ([], [{"size_mm": 1}], [{"size_mm": 1, "plus": 0.1, "min": 1}], [{"size_mm": 1, "plus": 0.1, "times": 0}]):
        with pytest.raises(SolidWorksError):
            g.tolerance_stack(bad)


def test_position():
    assert g.position_tolerance(6, 6.6)["position_dia_mm_each_part"] == 0.6
    r = g.position_tolerance(6, 6.6, joint="fixed", hole_share=0.6)
    assert (r["clearance_hole_dia_mm"], r["fixed_hole_dia_mm"]) == (0.36, 0.24)
    assert g.position_tolerance(6, tolerance_mm=0.2, joint="fixed")["hole_min_mm"] == 6.4
    r = g.check_position(0.15, 0.1, 0.2, "mmc", "hole", 6.7, 6.6, 6.8)
    assert r["accepted"] is False and r["bonus_mm"] == 0.1 and r["virtual_condition_mm"] == 6.4
    assert g.check_position(0.1, 0.1, 0.2, "mmc", "hole", 6.7, 6.6, 6.8)["accepted"]
    assert not g.check_position(0, 0, 0.2, "", "hole", 7, 6.6, 6.8)["accepted"]
    assert g.check_position(0, 0, 0.2, "mmc", "pin", 5.9, 5.8, 6)["virtual_condition_mm"] == 6.2
    for bad in ((6, 5.9), (6,), (6, 7, 0.1), (6, 7, None, "loose")):
        with pytest.raises(SolidWorksError):
            g.position_tolerance(*bad)


def test_calculations_get_their_arguments_in_order():
    checked = 0
    for fn in ast.parse(inspect.getsource(server)).body:
        for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_calculate"):
            assert [a.id for a in call.args[1:]] == list(inspect.signature(getattr(g, call.args[0].attr)).parameters), fn.name
            checked += 1
    assert checked == 5
