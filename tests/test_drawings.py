"""The drawing tools without SolidWorks: the numbers and names of the model items."""

import asyncio
import os
import re
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("the session classes need pywin32", allow_module_level=True)

from sw_aero_mcp import server
from sw_aero_mcp.session import ANNOTATIONS, AeroSession

TYPES = r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\swconst.tlb"
NAMES = {"dimensions": ("swInsertDimensions", "swInsertDimensionsMarkedForDrawing"), "notes": ("swInsertNotes",),
         "hole_callouts": ("swInsertholeCallout",), "gtol": ("swInsertGTols",), "surface_finish": ("swInsertSFSymbols",),
         "datums": ("swInsertDatums",), "weld_symbols": ("swInsertWelds",), "caterpillars": ("swInsertWeldBeads",),
         "end_treatments": ("swInsertWeldBeads_ET",), "cosmetic_threads": ("swInsertCThreads",)}


def test_model_items_have_the_numbers_of_solidworks_2025():
    assert ANNOTATIONS == {"dimensions": 8 + 32768, "notes": 64, "hole_callouts": 1048576, "gtol": 32,
                           "surface_finish": 128, "datums": 2, "weld_symbols": 256, "caterpillars": 2097152,
                           "end_treatments": 8388608, "cosmetic_threads": 1}


@pytest.mark.skipif(not os.path.isfile(TYPES), reason="needs SolidWorks' type library, not SolidWorks running")
def test_model_items_match_the_installed_type_library():
    import pythoncom
    lib = pythoncom.LoadTypeLib(TYPES)
    enum = next(lib.GetTypeInfo(i) for i in range(lib.GetTypeInfoCount())
                if lib.GetDocumentation(i)[0] == "swInsertAnnotation_e")
    constants = [enum.GetVarDesc(i) for i in range(enum.GetTypeAttr().cVars)]
    value = {enum.GetNames(c.memid)[0]: c.value for c in constants}
    assert ANNOTATIONS == {kind: sum(value[n] for n in names) for kind, names in NAMES.items()}


def test_every_model_item_is_described():
    tool = next(t for t in asyncio.run(server.mcp.list_tools()) if t.name == "insert_model_items")
    for text in (tool.description, AeroSession.insert_model_items.__doc__):
        assert [kind for kind in ANNOTATIONS if not re.search(rf"\b{kind}\b", text)] == []
