"""The guide's skill chapters and the calculations behind them, without SolidWorks."""

import math

import pytest

pytest.importorskip("pythoncom", reason="the session classes need pywin32")
from solidworks_mcp.errors import SolidWorksError  # noqa: E402

from sw_aero_mcp import base_tools  # noqa: E402
from sw_aero_mcp import gear_math as gm  # noqa: E402
from sw_aero_mcp.session_more import _arc_length, bent_path  # noqa: E402


@pytest.mark.parametrize("topic, heading", [
    ("sheet metal", "## Sheet metal"), ("frames", "## Frames"), ("weldments", "## Frames"), ("variants", "## Variants"),
    ("configurations", "## Variants"), ("assembly", "## Building an assembly"), ("assemblies", "## Building an assembly"),
    ("boxes", "## Boxes"), ("enclosure", "## Boxes"), ("moulded", "## Moulded"), ("molding", "## Moulded"), ("casting", "## Moulded"),
    ("machined", "## Machined"), ("gears", "## Gears"), ("springs", "## Gears"), ("pipes", "## Pipes"), ("ducts", "## Pipes"),
    ("strength", "## Strength"), ("pictures", "## Pictures"), ("files", "## Files"), ("export", "## Files"),
    ("mates", "## Mates"), ("materials", "## Materials"), ("tolerances", "## Tolerances")])
def test_a_topic_gives_its_own_chapter_and_no_other(topic, heading):
    found = base_tools.chapter(topic)
    assert found["ok"] and found["guide"].startswith(heading) and "\n## " not in found["guide"]


def test_every_chapter_is_found_by_its_heading_and_fits_one_answer():
    for heading, text in base_tools.chapters().items():
        assert base_tools.chapter(heading)["ok"], heading
        assert heading == "recipes" or len(text) < 7000, heading


def test_gear_sizes():
    size = gm.gear_sizes(2, 20)
    assert (size["pitch_diameter_mm"], size["tip_diameter_mm"], size["root_diameter_mm"]) == (40, 44, 35)
    assert size["base_diameter_mm"] == pytest.approx(37.5877, abs=1e-4)
    for bad in ((0, 20), (2, 5), (2, 20.5)):
        with pytest.raises(SolidWorksError):
            gm.gear_sizes(*bad)


def test_the_space_between_teeth_is_half_a_pitch_plus_half_the_backlash():
    m, z = 2, 31
    assert gm.half_gap(m * z / 2, m, z, 20, 0) * m * z == pytest.approx(math.pi * m / 2)
    assert gm.half_gap(m * z / 2, m, z, 20, 0.2) * m * z == pytest.approx(math.pi * m / 2 + 0.1)


@pytest.mark.parametrize("z", [6, 12, 20, 31, 80])
def test_the_flank_is_an_involute(z):
    m, gap = 1.5, gm.tooth_gap(1.5, z)
    base = gm.gear_sizes(m, z)["base_diameter_mm"] / 2
    start = gm.half_gap(base, m, z, 20, 0)
    for x, y in gap["flank"]:  # string unwound from the base circle: its length is the arc that it left
        r, angle = math.hypot(x, y), math.atan2(y, x)
        string = math.sqrt(max(0.0, r * r - base * base))
        assert string == pytest.approx(base * (angle - start + math.atan2(string, base)), abs=1e-6)
    assert math.hypot(*gap["flank"][-1]) > gm.gear_sizes(m, z)["tip_diameter_mm"] / 2


def test_gear_area_lies_between_root_and_tip_circle():
    area = gm.gear_area(2, 20)
    assert math.pi * 17.5 ** 2 < area < math.pi * 22 ** 2
    assert area == pytest.approx(math.pi * 20 ** 2, rel=0.03)  # about the pitch circle's
    assert gm.gear_area(2, 20, backlash_mm=0.1) < area


def test_too_much_backlash_is_refused():
    with pytest.raises(SolidWorksError, match="backlash"):
        gm.tooth_gap(2, 20, backlash_mm=1)


def test_a_bent_path_has_the_length_of_its_straights_and_arcs():
    chain = bent_path([[0, 0, 0], [100, 0, 0], [100, 80, 0], [100, 80, 60]], 20)
    assert [len(part) for part in chain] == [2, 3, 2, 3, 2]
    length = sum(math.dist(*p) if len(p) == 2 else _arc_length(*p) for p in chain)
    assert length == pytest.approx(240 - 4 * 20 + 2 * math.pi / 2 * 20)
    assert all(a[-1] == pytest.approx(b[0]) for a, b in zip(chain, chain[1:]))
    middle = chain[1][1]
    assert math.dist(middle, [80, 20, 0]) == pytest.approx(20)


def test_bends_that_do_not_fit_are_refused():
    with pytest.raises(SolidWorksError, match="does not fit at point 2"):
        bent_path([[0, 0, 0], [100, 0, 0], [100, 30, 0], [130, 30, 0]], 20)
    with pytest.raises(SolidWorksError, match="straight back"):
        bent_path([[0, 0, 0], [100, 0, 0], [50, 0, 0]], 5)


def test_a_point_on_a_straight_line_needs_no_bend():
    assert [[p[0], p[-1]] for p in bent_path([[0, 0, 0], [50, 0, 0], [100, 0, 0]], 10)] == [[[0, 0, 0], [100, 0, 0]]]
