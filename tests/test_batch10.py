"""The pure maths of batch 10. No SolidWorks needed."""

import math
import sqlite3
import struct

import pytest

pytest.importorskip("pythoncom", reason="the session classes need pywin32")

from sw_aero_mcp import gif, unfold as flat  # noqa: E402
from sw_aero_mcp import toolbox as tb  # noqa: E402
from sw_aero_mcp.session import AeroSession  # noqa: E402
from sw_aero_mcp.session_automation import next_number, outside  # noqa: E402
from sw_aero_mcp.session_checks import axis_offset, judge, rough_cost, standard_drill  # noqa: E402
from sw_aero_mcp.session_paper import limits_of  # noqa: E402
from sw_aero_mcp.session_show import carried, path_facts  # noqa: E402
from sw_aero_mcp.session_sketches import _conic_points, _gaps  # noqa: E402
from sw_aero_mcp.session_solids import fill_points, outline, stepped_profile  # noqa: E402


def test_no_two_modules_define_the_same_helper():
    """A mixin that defines a method of another one silently replaces it."""
    meant = {"run_guarded", "set_units", "list_features", "open_part", "get_mass_properties", "_loft_pick_point"}
    seen = {}
    for c in AeroSession.__mro__:
        for n in vars(c):
            if not n.startswith("__"):
                seen.setdefault(n, []).append(c.__name__)
    assert {n: c for n, c in seen.items() if len(c) > 1 and n not in meant and callable(getattr(AeroSession, n))} == {}


# --- sketches, solids ---------------------------------------------------------------------

def test_conic():
    circle = _conic_points([0, 50], [50, 50], [50, 0], math.sqrt(2) - 1)
    assert all(math.hypot(*p) == pytest.approx(50) for p in circle)
    parabola = _conic_points([0, 0], [1, 2], [2, 0], .5)
    assert all(y == pytest.approx(2 * x - x * x) for x, y in parabola)
    with pytest.raises(Exception, match="rho"):
        _conic_points([0, 0], [1, 1], [2, 0], 1)


def test_gaps():
    ends = [(0, [0, 0, 0]), (0, [10, 0, 0]), (1, [10, 0, 0]), (1, [10, 5, 0]), (2, [10, 5.2, 0]), (2, [0, 90, 0])]
    out = _gaps(ends)
    assert [e["segment"] for e in out] == ["#0", "#1", "#2", "#2"]
    assert out[1]["gap_mm"] == pytest.approx(.2) and out[1]["to"] == "#2" and "gap_mm" not in out[0]


def test_fill_and_outline():
    for layout in ("staggered", "square", "rings"):
        pts = fill_points([100, 60], 10, layout)
        near = min(math.dist(p, q) for i, p in enumerate(pts) for q in pts[:i])
        assert near == pytest.approx(10, rel=.05) and [0.0, 0.0] in [[round(c, 9) + 0.0 for c in p] for p in pts]
        assert max(p[0] for p in pts) >= 50 and max(p[1] for p in pts) >= 30
    hexagon = outline("hexagon", 20)
    assert len(hexagon) == 6 and max(p[1] for p in hexagon) - min(p[1] for p in hexagon) == pytest.approx(40 / math.sqrt(3))
    assert outline("round", 5) == [] and max(p[0] for p in outline("square", 8)) == pytest.approx(4)


def test_stepped_hole():
    pts, volume = stepped_profile([[14, 6], [8, 20], [8, 24, 0]])
    assert volume == pytest.approx(math.pi * (49 * 6 + 16 * 14 + 16 * 4 / 3)) and pts[0] == [0, 0] and pts[-1] == [0, 24]
    for bad in ([[10, 5], [6, 5]], [[0, 5]], [[10]]):
        with pytest.raises((ValueError, IndexError)):
            stepped_profile(bad)


# --- sheet metal, tubes ----------------------------------------------------------------------

def _edge(a, b):
    return {"points": [a, b], "line": True, "circle": None}


def test_unfold_an_angle():
    r, t, k, w = 3.0, 2.0, .5, 40.0  # a base 50 x 40 in z = 0, bent up at x = 50 round an inside radius of 3
    top = [[0, 0, 0], [50, 0, 0], [50, w, 0], [0, w, 0]]
    base = {"kind": "plane", "normal": [0, 0, 1], "area": 50 * w, "edges": [_edge(top[i], top[(i + 1) % 4]) for i in range(4)]}
    foot, head = [[53, 0, 3], [53, w, 3]], [[53, 0, 23], [53, w, 23]]
    wall = {"kind": "plane", "normal": [-1, 0, 0], "area": 20 * w, "edges": [_edge(*foot), _edge(foot[1], head[1]), _edge(*head), _edge(foot[0], head[0])]}

    def arc(y):
        return {"points": [[50 + r * math.sin(a), y, r - r * math.cos(a)] for a in (0, math.pi / 4, math.pi / 2)], "line": False, "circle": None}
    bend = {"kind": "bend", "centre": [50, 0, r], "axis": [0, 1, 0], "radius": r, "angle": math.pi / 2,
            "middle": [50 + r * math.sin(math.pi / 4), 0, r - r * math.cos(math.pi / 4)], "area": r * math.pi / 2 * w,
            "edges": [_edge(top[1], top[2]), _edge(*foot), arc(0), arc(w)]}
    out = flat.unfold([base, wall, bend], t, k, 0)
    allowance = math.pi / 2 * (r + k * t)
    assert sorted(out["size_mm"]) == pytest.approx([40, 70 + allowance]) and out["faces"] == 2
    assert out["bends"][0]["angle_deg"] == pytest.approx(90) and out["bends"][0]["up"] and out["bends"][0]["inside_radius_mm"] == r
    assert out["area_mm2"] == pytest.approx((70 + allowance) * w)
    assert flat.loops(out["lines"]) == (1, 0) and flat.cut_length(out["lines"]) == pytest.approx(2 * (70 + allowance + w))


def test_dxf():
    circle = {"points": [[5, 0], [5, 0]], "circle": [[0, 0], 5]}
    arc = {"points": [[5, 0], [5 / math.sqrt(2), -5 / math.sqrt(2)], [0, -5]], "circle": [[0, 0], 5]}  # clockwise
    text = flat.dxf({"CUT": [{"points": [[0, 0], [10, 0], [10, 5]], "circle": None}, circle, arc]})
    lines = text.split("\n")
    assert lines.count("LINE") == 2 and lines.count("CIRCLE") == 1 and lines.count("ARC") == 1 and lines[-2] == "EOF"
    at = lines.index("ARC")
    assert float(lines[lines.index("50", at) + 1]) == 270 and float(lines[lines.index("51", at) + 1]) == 0


def test_notch():
    square = flat.notch(20, 1, 60)
    depth = max(p[1] for p in square)
    assert depth == pytest.approx(30 - math.sqrt(900 - 81), abs=1e-3) or depth == pytest.approx(math.sqrt(900 - 0) - math.sqrt(900 - 100), abs=.3)
    assert square[-1][0] == pytest.approx(math.pi * 20, abs=1e-3) and min(p[1] for p in square) == 0
    assert max(p[1] for p in flat.notch(20, 1, 60, 45)) > depth
    with pytest.raises(ValueError):
        flat.notch(20, 1, 10)


def test_tube_bends():
    rows = flat.tube_bends([[0, 0, 0], [100, 0, 0], [100, 100, 0], [100, 100, 100]], 20)
    assert [r["feed_mm"] for r in rows] == [80, 60, 80] and [r.get("bend_deg") for r in rows] == [90, 90, None]
    assert rows[0]["rotate_deg"] == 0 and abs(rows[1]["rotate_deg"]) == 90
    with pytest.raises(ValueError, match="too short"):
        flat.tube_bends([[0, 0, 0], [10, 0, 0], [10, 100, 0]], 20)


# --- drawings, checks, automation ----------------------------------------------------------------

def test_limits_and_judging():
    assert limits_of(10, None, .2, -.1, .5) == (9.9, 10.2) and limits_of(10, None, None, None, .5) == (9.5, 10.5)
    assert limits_of(10, .1, None, None, .5) == (9.9, 10.1) and limits_of(10, None, None, None, None) == (None, None)
    assert judge("10,05", "9.9", "10.1") == "yes" and judge("10.2", "9.9", "10.1") == "no" and judge("", "9", "11") == "" and judge("5", "", "") == ""
    assert outside({"mass_kg": 5, "x": 1}, {"mass_kg": [None, 4], "x": [1, None]}) == [{"what": "mass_kg", "is": 5, "least": None, "most": 4}]


def test_drill_axis_cost():
    assert [standard_drill(d) for d in (4.83, 13.3, 27.2, .01)] == [4.8, 13.5, 27, .1]
    assert axis_offset([0, 0, 0], [0, 0, 1], [3, 4, 7]) == (5, 7)
    one = rough_cost("milling", 100, 300, 2.7, 10, 60, 20, 400, 2, 30, 1)
    assert one["material"] == 8.1 and one["machine"] == 10 + 10 + 60 and one["each"] == 88.1
    many = rough_cost("milling", 100, 300, 2.7, 10, 60, 20, 400, 2, 30, 100)
    assert many["each"] < one["each"] and many["batch"] == pytest.approx(100 * many["each"], abs=1)


def test_numbers():
    assert next_number(["BRK-0041.sldprt", "brk-0007", "OTHER-0099"], "BRK-", 4) == "BRK-0042" and next_number([], "A", 3) == "A001"


# --- pictures and movement ------------------------------------------------------------------------

def test_path_and_transform():
    facts = path_facts([[0, 0, 0], [3, 4, 0], [3, 4, 12]])
    assert facts["length_mm"] == 17 and facts["widest_mm"] == 13 and facts["box_mm"] == [[0, 0, 0], [3, 4, 12]]
    still = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
    turned = [0, 1, 0, -1, 0, 0, 0, 0, 1, .1, 0, 0, 1, 0, 0, 0]  # 90 degrees about z, then 100 mm along x
    assert carried([10, 0, 0], still, turned) == pytest.approx([100, 10, 0])
    assert carried(carried([10, 5, 2], still, turned), turned, still) == pytest.approx([10, 5, 2])


def _bmp(width, height, colour):
    stride = (width * 24 + 31) // 32 * 4
    rows = b"".join(b"".join(bytes(colour(x, y)) for x in range(width)).ljust(stride, b"\0") for y in range(height))
    return b"BM" + struct.pack("<IHHI", 54 + len(rows), 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, width, height, 1, 24, 0, len(rows), 0, 0, 0, 0) + rows


def _unpack(data, bits=8):
    """GIF's own decompression, written from its description."""
    clear, stop, out = 1 << bits, (1 << bits) + 1, []
    table, size, hold, held, last = {}, bits + 1, 0, 0, None
    for byte in data:
        hold |= byte << held
        held += 8
        while held >= size:
            code = hold & (1 << size) - 1
            hold >>= size
            held -= size
            if code == stop:
                return out
            if code == clear:
                table, size, last = {i: [i] for i in range(clear)} | {clear: [], stop: []}, bits + 1, None
                continue
            entry = table[code] if code in table else last + last[:1]
            out += entry
            if last is not None and len(table) < 4096:
                table[len(table)] = last + entry[:1]
                if len(table) == 1 << size and size < 12:
                    size += 1
            last = entry
    raise AssertionError("no end")


def test_gif():
    pixels = bytes((x * y * 7 + x // 3) % 251 for y in range(120) for x in range(160))
    assert bytes(_unpack(gif.lzw(pixels))) == pixels
    a, b = _bmp(5, 3, lambda x, y: (0, 0, 248)), _bmp(5, 3, lambda x, y: (248, 0, 0) if x else (0, 248, 0))
    width, height, rows = gif.read_bmp(b)
    assert (width, height) == (5, 3) and rows[0][0] == 31 << 5 and rows[0][1] == 31
    out = gif.animated_gif([a, b], .2)
    assert out[:6] == b"GIF89a" and out[-1:] == b"\x3b" and out.count(b"\x21\xf9\x04") == 2 and b"NETSCAPE" in out
    with pytest.raises(ValueError):
        gif.animated_gif([a, _bmp(4, 3, lambda x, y: (0, 0, 0))])
    colours, index = gif.palette([[list(range(0, 32768, 11))]])
    assert len(colours) == 256 and all(0 <= i < 256 for i in index.values())


# --- the Toolbox reader, with a small made-up table -----------------------------------------------------

def test_toolbox_rules():
    assert tb.template("{[size] x <Grid10>}", {"Size": "M6"}, {10: 20}) == "M6 x 20"
    assert tb.template("{$IF$<Grid60>=Full:9|1=1:<Grid60>$ENDIF$}", {}, {60: "Full"}) == "9"
    assert tb.template("{$IF$<Grid60>=Full:9|1=1:<Grid60>$ENDIF$}", {}, {60: "12"}) == "12"
    assert tb.relation("[Size=Controller@Size][Length = <Grid10>]", {"size": "M6"}, {10: 20}) == [("Size", "M6"), ("Length", "20")]
    assert tb.same("10", 10.0) and tb.same("M6", "m6") and not tb.same("M6", "M8")
    assert tb.number("1-1/2") == 1.5 and tb.number("1/4") == .25 and tb.number("Full") is None


@pytest.fixture
def box(tmp_path):
    folder = tmp_path / "lang" / "english"
    folder.mkdir(parents=True)
    db = sqlite3.connect(folder / "swbrowser.sldedb")
    db.executescript("""
        create table Standards (Name, DefaultUnits, TableNamePrefix, Installed);
        insert into Standards values ('Made Up', 'MM', 'MU_', 1);
        create table MU_TYPE_BOLTS (key TEXT, name, title, filename, configurationtable, datatable, enabled, datatableunits);
        insert into MU_TYPE_BOLTS values (1, 'hex', 'Hex bolt', 'mu\\bolts\\hex.sldprt', '+HEX_CFG', '+HEX', 1, 'MM');
        create table MU_HEX (size, head, enabled);
        insert into MU_HEX values ('M6', 10, 1), ('M8', 13, 1), ('M99', 1, 0);
        create table MU_HEX_LEN (size, length, enabled);
        insert into MU_HEX_LEN values ('M6', 30, 1), ('M6', 20, 1), ('M8', 40, 1);
        create table MU_HEX_CFG (grid_item_number, grid_item_name, controller, valuelist, relationfield, altdatasource, orderby, dimension,
                                 onfeatures, offfeatures, nounitconversion, enabled);
        insert into MU_HEX_CFG values (0, 'Size', 1, '{[size]}', '', '', '', '', '', '', 0, 1),
            (10, 'Length', 0, '{[length]}', '[size=Controller@size]', '+HEX_LEN', 'length', 'L@Shank', '', '', 0, 1),
            (20, '', 0, '{[head]}', '', '', '', 'S@Head', 'Chamfer', '', 0, 1), (999, '', 0, '{HEX <Grid0>x<Grid10>}', '', '', '', '', '', '', 0, 1);
    """)
    db.commit()
    db.close()
    return tb.Toolbox(str(tmp_path))


def test_toolbox(box):
    [item] = box.items("hex bolt")
    assert item["title"] == "Hex bolt" and not item["inch"] and box.items("washer") == []
    assert box.sizes(item["item"]) == ["M6", "M8"]
    r = box.resolve(item["item"], "m6", 20)
    assert {d[0]: d[1] for d in r["dimensions"]} == {"L@Shank": 20, "S@Head": 10} and r["on"] == ["Chamfer"] and r["name"] == "HEX m6x20"
    for bad, words in ((("M7", 20), "No size"), (("M6", 25), "No length"), (("M6",), "Give length")):
        with pytest.raises(tb.ToolboxError, match=words):
            box.resolve(item["item"], *bad)
    with pytest.raises(tb.ToolboxError):
        box.resolve("MU_TYPE_BOLTS:9", "M6")
