"""What the live tests t25 to t29 share. Needs SolidWorks running.

A method that a tool of ours stands for is called through that tool, with its arguments as JSON, so the tests
also cover the tool's own signature.
"""
import ast, asyncio, inspect, json, math, os, sys, tempfile  # noqa: E401,F401
from sw_aero_mcp import server
from sw_aero_mcp.session import AeroSession
from own import guard
s = guard(AeroSession()); results = {}
class Inline:  # the server's worker thread, but in this one: the tests read SolidWorks' objects themselves
    async def call(self, fn): return fn()
server._session, server._worker = s, Inline()
TOOLS = {c.args[0].value: f.name for f in ast.parse(inspect.getsource(server)).body if isinstance(f, ast.AsyncFunctionDef)
         for c in ast.walk(f) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_call"}
used = set()
ROOT = os.path.join(tempfile.gettempdir(), "sw_aero_test"); os.makedirs(ROOT, exist_ok=True)
D = tempfile.mkdtemp(prefix="t_", dir=ROOT)
want = set(sys.argv[1:])
def run(fn, *a, quiet=False, **k):
    tool = TOOLS.get(fn.__name__)
    try:
        if tool:
            used.add(tool); args = json.loads(json.dumps(inspect.signature(fn).bind(*a, **k).arguments))
            r = asyncio.run(server.mcp._tool_manager.call_tool(tool, args))
        else: r = s.run_guarded(fn, *a, **k)
    except Exception as e: r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    if not quiet or not r.get("ok"): print("   ", fn.__name__, str(r)[:380], flush=True)
    return r
def check(what, good, note=""): results[what] = bool(good); print("PASS" if good else "FAIL", what, note, flush=True)
def near(a, b, tol=0.001): return a is not None and abs(a - b) <= tol * max(1, abs(b))
def section(name, part=True):
    go = not want or name in want
    if go: print("==", name); part and run(s.new_part, quiet=True)
    return go
def end(): run(s.close_part, quiet=True)
def box(w=100, h=60, d=20): run(s.add_box, w, h, d, quiet=True); return w * h * d
def vol(): return run(s.get_mass_properties, quiet=True)["mass_properties"]["volume_mm3"]
def size(): return run(s.get_bounding_box, quiet=True)["bounding_box_mm"]["size_mm"]
def names(): return [f["name"] for f in run(s.list_features, quiet=True)["features"]]
def fails(what, fn, *a, **k):
    part = s._model is not None and s._model.GetType() == 1; before = names() if part else None; r = run(fn, *a, **k); after = names() if part else None
    check(what, not r["ok"] and before == after and not r["error"].startswith(("SolidWorks COM", "TypeError", "KeyError", "AttributeError", "IndexError", "ToolError")), "" if before == after else f"left {set(after) ^ set(before)}"); return r
def sketch(points, plane="front", offset=0.0, name="Sk", closed=True, **k): return run(s.add_profile_sketch, [{"points": points, "closed": closed, **k}], plane=plane, offset_mm=offset, name=name, quiet=True)
def rx(expected, r, tol=0.001): return r.get("ok") and near(r.get("volume_change_mm3"), expected, tol)
def titles(): return {d["title"] for d in run(s.list_documents, quiet=True)["documents"]}
close_all = s.close_own  # what the test opened, without saving, and nothing else
def finish():
    close_all()
    bad = [k for k, v in results.items() if not v]; print(f"\n{len(results) - len(bad)} of {len(results)} passed" + (f"; FAILED: {bad}" if bad else ""))
    if os.environ.get("SW_AERO_USED"): open(os.environ["SW_AERO_USED"], "a").write("\n".join(sorted(used)) + "\n")
