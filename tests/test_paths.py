"""The user's own files must survive an update of the package. No SolidWorks needed."""

import importlib
import os
import sys

import pytest

from sw_aero_mcp import materials_db, paths

ALU = {"name": "My alloy", "category": "Custom", "density_kg_m3": 2700}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("SW_AERO_HOME", str(tmp_path / "own"))
    yield importlib.reload(paths)
    monkeypatch.undo()
    importlib.reload(paths)


def test_default_is_outside_the_package_and_appdata(monkeypatch):
    monkeypatch.delenv("SW_AERO_HOME", raising=False)
    where = os.path.normcase(paths.data_dir())
    package = os.path.normcase(os.path.dirname(os.path.dirname(os.path.abspath(paths.__file__))))
    assert os.path.isabs(where) and not where.startswith(package + os.sep)
    assert "appdata" not in where.lower()


def test_environment_variable_moves_it(home, tmp_path):
    assert home.data_dir() == str(tmp_path / "own")
    assert home.PROFILE_DIR.startswith(str(tmp_path)) and home.MATERIALS_FILE.startswith(str(tmp_path))


def test_a_material_is_stored_in_a_folder_that_is_new(home):
    assert materials_db.store(home.MATERIALS_FILE, ALU) == 1
    assert materials_db.load(home.MATERIALS_FILE)[0]["name"] == "My alloy"


@pytest.mark.skipif(sys.platform != "win32", reason="the session classes need pywin32")
def test_the_tools_use_it():
    from sw_aero_mcp import session_batch3, session_materials
    assert session_batch3.PROFILE_DIR == paths.PROFILE_DIR
    assert session_materials.OWN_DATABASE == paths.MATERIALS_FILE
