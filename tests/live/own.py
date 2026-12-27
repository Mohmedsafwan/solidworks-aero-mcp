"""The live tests share SolidWorks with the person at the screen, who may open or bring up a file at any moment.
After guard(session) the session works on, and close_own() closes, only documents the test opened itself;
that happens at the end of every test, also of one that crashed.

When somebody works in SolidWorks, start a second one and set SW_AERO_PID to its process id: the tests then use that one."""
import atexit
import os
import tempfile
import pythoncom
import win32com.client
from solidworks_mcp import binding
TEMP = tempfile.gettempdir().lower()
OPENS = ("new_", "open_", "make_drawing", "list_documents", "get_status", "convert_files", "simulation_status", "<lambda>")


def this_one(pid):
    """Attach to the SolidWorks with this process id instead of the first that runs."""
    def get(_):
        table, ctx = pythoncom.GetRunningObjectTable(), pythoncom.CreateBindCtx(0)
        for m in table:
            if m.GetDisplayName(ctx, None) == f"SolidWorks_PID_{pid}":
                return win32com.client.Dispatch(table.GetObject(m).QueryInterface(pythoncom.IID_IDispatch))
        raise RuntimeError(f"no SolidWorks with process id {pid}")
    win32com.client.GetActiveObject = get


if os.environ.get("SW_AERO_PID"):
    this_one(os.environ["SW_AERO_PID"])


def guard(s):
    mine, state, real = set(), {"front": None, "theirs": None}, s.run_guarded  # documents as (title, type)

    def key(doc):  # a drawing may have the title of its part
        return doc.GetTitle(), int(doc.GetType())

    def docs():
        return {key(d): d for d in s._open_documents()}

    def ours(doc):
        path = doc.GetPathName().lower()
        return key(doc) in mine and (not path or path.startswith(TEMP))

    def bring(doc):
        s._sw.ActivateDoc3(doc.GetPathName() or doc.GetTitle(), False, 0, 0)

    def run_guarded(fn, *args, **kwargs):
        s._ensure()
        before, active = docs(), binding.wrap(s._sw.ActiveDoc, s._mod.IModelDoc2)
        if active is not None and not ours(active):
            state["theirs"] = key(active)
            if state["front"] in before:
                bring(before[state["front"]])
            elif not getattr(fn, "__name__", "").startswith(OPENS):
                raise RuntimeError(f"'{active.GetTitle()}' is in front and not the test's: {getattr(fn, '__name__', fn)} not called")
        try:
            return real(fn, *args, **kwargs)
        finally:
            now = key(s._model) if s._model is not None else None
            for k, doc in docs().items():
                if k not in before and (k == now or doc.GetPathName().lower().startswith(TEMP)):
                    mine.add(k)
            state["front"] = now if now in mine else state["front"]

    def close_own():
        if s._sw is None:
            return
        s._model = None
        for kind in (3, 2, 1):  # drawings, then assemblies, then the parts they hold
            for k in [k for k in docs() if k[1] == kind]:
                doc = docs().get(k)  # read again: closing one can take others with it, such as a forming tool's part
                if doc is not None and ours(doc):
                    s._sw.CloseDoc(doc.GetPathName() or doc.GetTitle())
        state["front"], left = None, docs()
        if state["theirs"] in left:
            bring(left[state["theirs"]])

    s.run_guarded, s.close_own = run_guarded, close_own
    atexit.register(close_own)
    return s
