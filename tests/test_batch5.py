"""Batch 5 without SolidWorks: selectors, the material database, and every tool's wiring."""

import ast
import asyncio
import inspect
import os
import re
import sys
from importlib import resources

import pytest

from sw_aero_mcp import base_tools, server
from sw_aero_mcp import materials_db as db

win = pytest.mark.skipif(sys.platform != "win32", reason="the session classes need pywin32")
ALU = {"name": "Al <test>", "category": "Metals & more", "density_kg_m3": 2700, "youngs_gpa": 69, "poisson": 0.33,
       "yield_mpa": 275, "tensile_mpa": 310, "expansion_per_k": 2.4e-5, "appearance": r"\metal\aluminum\polished.p2m"}
FOAM = {"name": "Foam", "category": "Cores", "density_kg_m3": 60, "youngs_gpa": 0.07, "yield_mpa": 1.0}


def test_database_round_trip():
    back = {m["name"]: m for m in db.parse(db.to_xml([ALU, FOAM]).encode())}
    for source in (ALU, FOAM):
        for key, value in source.items():
            assert back[source["name"]][key] == (pytest.approx(value, rel=1e-5) if isinstance(value, float | int) else value)
    assert back["Al <test>"]["specific_strength_kn_m_kg"] == pytest.approx(275e3 / 2700, abs=1e-3)


def test_reads_utf16_with_other_prefix():
    text = ('<?xml version="1.0" encoding="UTF-16"?><a:materials xmlns:a="x"><classification name="Steel">'
            '<material name="S1"><physicalproperties><DENS displayname="d" value="7850"/><EX value="bad"/>'
            '</physicalproperties></material></classification></a:materials>')
    assert db.parse(text.encode("utf-16"), "f") == [{"name": "S1", "category": "Steel", "database": "f", "density_kg_m3": 7850}]


def test_search_filters_and_ranks():
    mats = db.parse(db.to_xml([ALU, FOAM]).encode())
    assert [m["name"] for m in db.search(mats, sort_by="density_kg_m3")] == ["Al <test>", "Foam"]
    assert [m["name"] for m in db.search(mats, maximum={"density_kg_m3": 100})] == ["Foam"]
    assert db.search(mats, "foam metals") == []
    with pytest.raises(ValueError, match="Unknown property"):
        db.search(mats, sort_by="shininess")


@pytest.mark.parametrize("props", [{}, {"youngs_gpa": 5}, {"density_kg_m3": -1}, {"density_kg_m3": 1, "poisson": 0.5},
                                   {"density_kg_m3": 1, "colour": 2},
                                   {"density_kg_m3": 1, "yield_mpa": 9, "tensile_mpa": 8}])
def test_impossible_materials(props):
    with pytest.raises(ValueError):
        db.check(props)


def test_store_adds_and_replaces(tmp_path):
    path = str(tmp_path / "db" / "own.sldmat")
    assert db.store(path, ALU) == 1 and db.store(path, FOAM) == 2
    with pytest.raises(ValueError, match="exists already"):
        db.store(path, {**FOAM, "density_kg_m3": 80})
    assert db.store(path, {**FOAM, "density_kg_m3": 80}, overwrite=True) == 2
    assert {m["name"]: m["density_kg_m3"] for m in db.load(path)} == {"Al <test>": 2700, "Foam": 80}
    assert os.listdir(tmp_path / "db") == ["own.sldmat"]


@win
@pytest.mark.parametrize("text, wanted", [
    ("+x", ("face", "+x")), ("-z:inner", ("face", "-z:inner")), ("#5", ("face", "#5")), ("@1,2,3", ("face", "@1,2,3")),
    ("edge@1, 2.5,-3", ("edge", [1, 2.5, -3])), ("VERTEX@0,0,0", ("vertex", [0, 0, 0])), ("Top", ("standard_plane", 1)),
    ("plane:My Plane", ("plane", "My Plane")), ("axis:A1", ("axis", "A1")), ("origin", ("origin", None))])
def test_mate_selectors(text, wanted):
    from sw_aero_mcp.session_mates import parse_entity
    assert parse_entity(text) == wanted


@win
@pytest.mark.parametrize("text", ["", "edge@1,2", "vertex@a,b,c", "plane:"])
def test_bad_mate_selectors(text):
    from sw_aero_mcp.session_mates import SolidWorksError, parse_entity
    with pytest.raises(SolidWorksError):
        parse_entity(text)


@win
def test_points():
    from sw_aero_mcp.session_surfaces import SolidWorksError, _points
    assert _points([1, 2, 3], "p") == [[1, 2, 3]] == _points([[1, 2, 3]], "p")
    assert len(_points([[1, 2, 3], [4, 5, 6], [7, 8, 9]], "p")) == 3
    for bad in ([], [[1, 2]], [1, 2]):
        with pytest.raises(SolidWorksError):
            _points(bad, "p")


def tool_names():
    return [t.name for t in asyncio.run(server.mcp.list_tools())]


def test_base_tools_are_served_once_each():
    from solidworks_mcp import server as base
    names, theirs = tool_names(), {t.name for t in asyncio.run(base.mcp.list_tools())}
    assert len(names) == len(set(names))
    assert set(base_tools.REPLACED) <= theirs  # a renamed tool upstream would be served twice
    assert theirs - set(base_tools.REPLACED) == set(server.BASE_TOOLS) <= set(names)
    assert theirs - set(names) == {"loft_sketches"}  # done by loft_sections
    assert base._session is server._session and base._worker is server._worker


# tools whose description must explain every setting: a client sees nothing else of them
EXPLAINED = """activate_configuration add_bom_table add_break add_cam_mate add_composite_curve add_configuration
    add_coordinate_system add_datum add_detail_view add_end_caps add_extruded_surface add_gtol add_gusset add_helix add_hem
    add_hole_callout add_note add_ordinate_dimensions add_profile_center_mate add_reference_point add_ruled_surface
    add_section_view add_surface_finish add_swept_surface add_symmetric_mate add_universal_joint_mate add_wing atmosphere
    copy_faces crop_view delete_configuration delete_custom_property delete_face draft_analysis extend_surface
    flatten_surface insert_model_items material_info open_drawing remove_material replace_face save_assembly
    set_custom_properties split_faces""".split()


def test_descriptions_explain_every_setting():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    missing = {n: [p for p in tools[n].inputSchema.get("properties", {}) if not re.search(rf"\b{p}\b", tools[n].description)]
               for n in EXPLAINED}
    assert {n: p for n, p in missing.items() if p} == {}


def test_guide_names_only_tools_that_exist():
    names = set(tool_names())
    ours = (resources.files("sw_aero_mcp") / "guide.md").read_text(encoding="utf-8")
    called = {w for w in re.findall(r"`([a-z0-9]+(?:_[a-z0-9]+)+)(?=[`(])", ours + server.INSTRUCTIONS)}
    called -= {"failing_features", "length_mm", "min_radius_mm", "polar_mm4"}  # what tools give back
    assert len(called) > 150 and called <= names, called - names
    assert set(re.findall(r"\b((?:add|list|set|save|new|make|close|component|loft|trim|knit|check)_[a-z_]+)", server.INSTRUCTIONS)) - names <= {"add_box"}


def test_guide_chapters():
    for topic in ("mates", "surfaces", "materials", "shaping", "drawings", "tolerances", "changing", "recipes", "dimensions", "3d printing",
                  "reverse-engineering", "conventions", "limits"):
        assert base_tools.chapter(topic)["ok"], topic
    assert base_tools.chapter("")["topics"] and not base_tools.chapter("cooking")["ok"]
    text = base_tools.guide_text()
    assert "discard_changes" in text and 'components=["Frame-1"]' in text


@win
def test_every_tool_passes_its_arguments_in_the_method_order():
    """A tool hands its arguments on by position, so one swapped name would go unnoticed."""
    from sw_aero_mcp.session import AeroSession
    checked = 0
    for fn in ast.parse(inspect.getsource(server)).body:
        if not isinstance(fn, ast.AsyncFunctionDef) or fn.name == "_call":
            continue
        for call in (n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_call"):
            method = getattr(AeroSession.__new__(AeroSession), call.args[0].value)
            params = list(inspect.signature(method).parameters)
            passed = [getattr(a, "id", None) for a in call.args[1:]]
            assert None in passed or passed == params[:len(passed)], fn.name
            assert ast.get_docstring(fn), fn.name
            checked += 1
    assert checked > 225
