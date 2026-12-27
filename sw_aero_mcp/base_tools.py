"""The tools of solidworks-mcp (H. J. Baard, MIT) served by sw-aero itself, on one session.

Its tool functions are used as they are, from the pinned package: they look their session and COM
thread up when called, so pointing those at ours is all it takes. Where both had a tool for the same
job only one is offered, see REPLACED.
"""

import re
from importlib import resources

from solidworks_mcp import server as base

# solidworks-mcp tool -> why sw-aero's own is offered instead
REPLACED = {
    "add_mate": "ours also takes edges, vertices, planes, axes and the origin, adds tangent and lock, measures alike",
    "set_material": "ours also does bodies, components and configurations; density_kg_m3 works the same",
    "set_appearance": "ours also does faces, bodies, features and library finishes",
    "loft_sketches": "loft_sections does the same loft, and airfoil splines, guide curves and skins",
    "close_part": "ours works on the active document, so it keeps unsaved changes unless told otherwise",
}

# solidworks-mcp tool -> our fuller description of it
CLEARER = {
    "save_assembly": "Save the active assembly as a native SolidWorks file. path: full path; .sldasm is added when missing, folders are "
                     "made, and an existing file there is overwritten without asking. Parts stay in their own files: save "
                     "changed ones with save_part. Returns the path and the size in bytes. For STEP or STL use export, for "
                     "one folder with every file pack_and_go.",
}


def adopt(mcp, session, worker) -> list:
    """Register the base server's tools on ours; returns their names."""
    idle = base._worker
    base._session, base._worker = session, worker
    if idle is not None and idle is not worker:
        idle.shutdown()  # the COM thread the import started
    names = []
    for tool in base.mcp._tool_manager.list_tools():
        if tool.name not in REPLACED:
            mcp.add_tool(tool.fn, name=tool.name, description=CLEARER.get(tool.name, tool.description))
            names.append(tool.name)
    return names


def guide_text() -> str:
    """The base modelling guide, put right where our tools differ, and our chapters after it."""
    text = resources.files("solidworks_mcp").joinpath("guide.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    text = re.sub(r"(set_appearance\([^)]*?)component=(\"[^\"]+\"|\.\.\.)", r"\1components=[\2]", text)
    text = re.sub(r"With no current document, `close_part`.*?(?=\n- )", "`close_part` keeps a document with\n"
                  "  unsaved changes open unless `discard_changes=True`.", text, flags=re.DOTALL)
    ours = resources.files("sw_aero_mcp").joinpath("guide.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    return f"{text.rstrip()}\n\n{ours}"


def chapters() -> dict:
    """{'mates': text, ...}: the guide by chapter, keyed by its heading without the number."""
    out = {}
    for part in re.split(r"^(?=## )", guide_text(), flags=re.MULTILINE)[1:]:
        heading = re.sub(r"^\d+\.\s*", "", part.split("\n", 1)[0][3:].strip())
        out[heading.lower()] = part.strip()
    return out


# what else people call it: the word in the heading
ALSO = {"mold": "mould", "molded": "moulded", "molding": "mould", "moulding": "mould", "casting": "cast", "welding": "weldment",
        "assemblie": "assembly", "configuration": "variant", "export": "file", "import": "file", "enclosure": "boxe",
        "milling": "milled", "turning": "turned", "beam": "strength",
        "render": "picture", "screenshot": "picture", "tubing": "tube", "sheetmetal": "sheet"}


def chapter(topic: str) -> dict:
    """The chapters whose heading has every word of the topic: as a word, or else as a part of one."""
    found = chapters()
    words = [ALSO.get(w, w) for w in (w.rstrip("s") for w in re.findall(r"[a-z0-9]+", topic.lower()))]
    whole = {h: {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", h)} for h in found}
    hits = ([h for h in found if words and all(w in whole[h] for w in words)]
            or [h for h in found if words and all(w in h for w in words)])
    if not hits:
        return {"ok": not words, "topics": list(found), **({"error": f"No chapter on '{topic}'."} if words else {})}
    return {"ok": True, "guide": "\n\n".join(found[h] for h in hits)}
