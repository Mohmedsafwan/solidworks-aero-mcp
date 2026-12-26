"""Where the files that this server makes for the user are kept: custom materials and weldment profiles.

Not next to the code, where an update or a cleared uvx cache would take them along. Not in AppData either: a
packaged app (Claude's desktop app on Windows) gets a private copy of it, and SolidWorks would not see the files.
"""

import os


def data_dir() -> str:
    """SW_AERO_HOME, or sw-aero-mcp in the user's home folder. Made by whoever writes there first."""
    chosen = os.environ.get("SW_AERO_HOME", "").strip()
    return os.path.abspath(os.path.expanduser(chosen or os.path.join("~", "sw-aero-mcp")))


PROFILE_DIR = os.path.join(data_dir(), "profiles")
MATERIALS_FILE = os.path.join(data_dir(), "materials", "sw-aero materials.sldmat")
