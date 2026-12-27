"""Batches 6 and 7 without SolidWorks: the sums and the reading behind the shaping, sketch and drawing tools."""

import math
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("the session classes need pywin32", allow_module_level=True)

from solidworks_mcp.errors import SolidWorksError

from sw_aero_mcp.session_forms import _curve_points, _dxf_unit, _formula, _polygon, _thread, _value
from sw_aero_mcp.session_inspect import _new_name, _shift_inertia
from sw_aero_mcp.session_shapes import _changes, _factors
from sw_aero_mcp.session_sheets import _grid, _limits
from sw_aero_mcp.session_views import _table_rows


def test_polygon():
    corners = _polygon(6, 10, "flats", (5, 5))
    assert len(corners) == 6 and max(y for _, y in corners) - min(y for _, y in corners) == pytest.approx(10)
    assert _polygon(4, 10)[0] == pytest.approx([5, 0]) and _polygon(4, 10, angle_deg=90)[0] == pytest.approx([0, 5])
    for bad in ((2, 10), (6, 0), (6, 10, "sides")):
        with pytest.raises(SolidWorksError):
            _polygon(*bad)


def test_thread():
    assert _thread("M8") == (8, 1.25) and _thread(" m8 x 1 ") == (8, 1) and _thread("M2.5") == (2.5, 0.45)
    for bad in ("8", "M8x5", "M7.3", "1/4-20"):
        with pytest.raises(SolidWorksError):
            _thread(bad)


def test_formulas():
    assert _value(_formula("0.5*x^2 + 1", "x"), 4) == 9
    assert _value(_formula("20*cos(t)", "t"), math.pi) == pytest.approx(-20)
    assert _value(_formula("-exp(x) + 1e-3*x", "x"), 0) == -1  # the x of exp is not the variable
    for bad in ("x + foo", "__import__('os')", "", "y"):
        with pytest.raises(SolidWorksError):
            _formula(bad, "x")
    for bad, at in (("1/t", 0), ("sqr(t)", -1), ("(-8)^t", 0.5), ("t +", 1), ("sin(t, t)", 1)):
        with pytest.raises(SolidWorksError):
            _value(bad, at)


def test_curve_file():
    assert _curve_points("x y z\n0, 0, 0\n\n1mm;2mm;3mm\n4\t5") == [[0, 0, 0], [1, 2, 3], [4, 5, 0]]
    for bad in ("0 0 0\nend here", "1\n2"):
        with pytest.raises(SolidWorksError):
            _curve_points(bad)


HEADER = "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1015\n{}0\nENDSEC\n0\nEOF\n"


def test_dxf_unit():
    assert _dxf_unit(HEADER.format("9\n$INSUNITS\n70\n1\n"), "mm") == ("inch", None)
    for text in (HEADER.format(""), HEADER.format("9\n$INSUNITS\n70\n0\n"), "0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n"):
        named, new = _dxf_unit(text, "cm")
        assert named is None and _dxf_unit(new, "mm") == ("cm", None)
        assert new.count("$INSUNITS") == 1 and new.endswith("0\nEOF\n")


def test_names():
    assert _new_name(" Main spar ", "A name") == "Main spar"
    for bad in ("", "a/b", "D1@Boss", 'say "x"'):
        with pytest.raises(SolidWorksError):
            _new_name(bad, "A name")


def test_inertia_moves_to_the_origin():
    block = [[m / 12 * 6 if i == j else 0 for j in range(3)] for i, m in enumerate((13, 10, 5))]
    moved = _shift_inertia(block, 6, (0.5, 1, 1.5))  # a 1 x 2 x 3 block with a corner at the origin
    assert [moved[i][i] for i in range(3)] == pytest.approx([6 / 3 * 13, 6 / 3 * 10, 6 / 3 * 5])
    assert moved[0][1] == moved[1][0] == pytest.approx(6 * 0.5 * 1)


def test_factors_and_changes():
    assert _factors(2) == [2, 2, 2] and _factors([1, 2, 3]) == [1, 2, 3]
    for bad in (0, [1, 2], "a", [1, 1, -1], None):
        with pytest.raises(SolidWorksError):
            _factors(bad)
    assert _changes({"a": 1, "b": 2}, {"b": 3, "c": 1}) == {"added": ["c"], "removed": ["a"], "changed": ["b"]}
    assert _changes({"a": 1}, {"a": 1}) == {}


def test_limits():
    assert _limits("symmetric", 0.1, None) == (-0.1, 0.1) and _limits("basic", None, None) == (0, 0)
    assert _limits("bilateral", 0.1, -0.05) == _limits("bilateral", 0.1, 0.05) == (-0.05, 0.1)
    assert _limits("bilateral", -0.1, -0.2) == (-0.2, -0.1)
    for bad in (("symmetric", 0.1, 0.1), ("symmetric", None, None), ("bilateral", 0.1, None), ("bilateral", -0.2, -0.1), ("fit", 1, None)):
        with pytest.raises(SolidWorksError):
            _limits(*bad)


def test_grid():
    for count in range(1, 10):
        at = _grid(count, 420, 297)
        assert len(set(at)) == count and all(0 < x < 420 and 0 < y < 297 for x, y in at)
    assert _grid(1, 420, 297) == [(210, 148.5)]


def test_table_rows():
    assert _table_rows([["a", 1], [None]]) == [["a", "1"], ["", ""]]
    for bad in ([], None, ["ab"], [[]], [["x"] * 31]):
        with pytest.raises(SolidWorksError):
            _table_rows(bad)
