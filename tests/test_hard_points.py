"""Reference points, axes and frames without SolidWorks: the sums, and a stand-in that picks as SolidWorks does.

A pick at a place goes through the screen there, so it finds the first thing drawn on the line of sight."""

import math
import sys

import pytest

if sys.platform != "win32":
    pytest.skip("the session classes need pywin32", allow_module_level=True)

from solidworks_mcp.errors import SolidWorksError

from sw_aero_mcp.session import AeroSession
from sw_aero_mcp.session_more import frame_axes, off_line


def test_off_line():
    assert off_line([0, 0, 0, 0, 0, 5], [[3, 4, 7], [0, 1, -90]]) == pytest.approx(5)
    assert off_line([10, 0, 0, 30000, 0, 0], [[-500, 0, 0], [30500, 0, 0]]) == 0
    assert off_line([1, 1, 1, 1, 1, 1], [[1, 1, 1]]) == math.inf


def test_frame_axes():
    assert frame_axes([2, 0, 0], [0, 0, -3]) == [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    k = math.sqrt(.5)  # not square: Y counts, X only gives the side
    assert frame_axes([1, 0, 0], [1, 1, 0]) == [pytest.approx([k, -k, 0]), pytest.approx([k, k, 0]), pytest.approx([0, 0, 1])]
    for bad in ([5, 0, 0], [-1, 0, 0], [0, 0, 0]):
        with pytest.raises(SolidWorksError, match="two different directions"):
            frame_axes([1, 0, 0], bad)


# --- the stand-in, looked at from the front: z is the line of sight ----------------------------

class Thing:
    def __init__(self, **facts):
        self.__dict__.update(facts)


class Drawn:
    """A sketch point (one end) or line (two ends), in metres."""

    def __init__(self, sw, *ends):
        self.sw, self.ends = sw, [list(e) for e in ends]
        self.X, self.Y, self.Z = self.ends[0]

    def Select4(self, append, mark):
        self.sw.picked = (self.sw.picked if append else []) + [self]
        return True

    def GetLength(self):
        return math.dist(*self.ends)

    def seen_at(self, x, y):
        (ax, ay, _), (bx, by, _) = self.ends[0], self.ends[-1]
        size = (bx - ax) ** 2 + (by - ay) ** 2
        t = min(1, max(0, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / size)) if size else 0
        return math.dist([ax + t * (bx - ax), ay + t * (by - ay)], [x, y]) < 1e-6


class Screen:
    """The model, its sketch manager, feature manager and extension in one."""

    def __init__(self):
        self.features, self.picked, self.open, self.shift, self.AddToDB = [], [], None, 0.0, False
        self.SketchManager = self.FeatureManager = self.Extension = self

    def _add(self, held):
        self.features.append(Thing(Name=f"F{len(self.features)}", GetSpecificFeature2=lambda: held))

    def ClearSelection2(self, _):
        self.picked = []

    def SketchAddConstraints(self, _):
        pass

    def Insert3DSketch(self, _):
        if self.open is None:
            self.open = []
            return
        drawn, self.open = self.open, None
        points = [d for d in drawn if len(d.ends) == 1] + [Drawn(self, e) for d in drawn if len(d.ends) == 2 for e in d.ends]
        lines = [d for d in drawn if len(d.ends) == 2]
        self._add(Thing(points=points, lines=lines, GetSketchPoints2=lambda: points, GetSketchSegments=lambda: lines))

    def CreatePoint(self, *p):
        self.open.append(Drawn(self, p))
        return self.open[-1]

    def CreateLine(self, *p):
        self.open.append(Drawn(self, p[:3], p[3:]))
        return self.open[-1]

    def SelectByID2(self, name, kind, x, y, z, append, mark, callout, option):
        for f in self.features:
            for d in getattr(f.GetSpecificFeature2(), "points" if kind == "EXTSKETCHPOINT" else "lines", ()):
                if d.seen_at(x, y):
                    return d.Select4(append, mark)
        return False

    def InsertReferencePoint(self, *_):
        at = [c * 1.0 for c in self.picked[0].ends[0]]
        at[0] += self.shift
        self._add(Thing(GetRefPoint=lambda: Thing(ArrayData=at)))

    def InsertAxis2(self, _):
        a, b = self.picked[0].ends
        line = [a[0] + self.shift, *a[1:], b[0] + self.shift, *b[1:]]
        self._add(Thing(GetRefAxisParams=lambda: line))
        return True

    def InsertCoordinateSystem(self, *_):
        corner, x, y = self.picked
        axes = frame_axes(*([q - p for p, q in zip(*line.ends)] for line in (x, y)))
        self._add(Thing(ArrayData=[*axes[0], *axes[1], *axes[2], *corner.ends[0], 1, 0, 0, 0]))

    def GetCoordinateSystemTransformByName(self, name):
        return next(f for f in self.features if f.Name == name).GetSpecificFeature2()


class Interfaces:
    def __getattr__(self, name):
        return lambda obj: obj


@pytest.fixture
def s(monkeypatch):
    session, sw = AeroSession(), Screen()
    session._model, session._mod, session.sw = sw, Interfaces(), sw
    for name, stand_in in (("_require_model", lambda: sw), ("_require_part", lambda: None), ("_iter_features", lambda: sw.features),
                           ("_profile_feature_names", lambda: {f.Name for f in sw.features}), ("_mark", lambda mark: mark),
                           ("_history_feature", lambda name: next(f for f in sw.features if f.Name == name))):
        monkeypatch.setattr(session, name, stand_in, raising=False)
    return session


def test_forming_tool_goes_to_the_point_not_the_pixel(s, monkeypatch, tmp_path):
    sw, tool = s.sw, tmp_path / "bead.sldftp"
    tool.write_text("")

    def press(*_):
        at = [sw.at[0] + sw.shift, *sw.at[1:]]
        back = Thing(ArrayData=[1, 0, 0, 0, 1, 0, 0, 0, 1, *at, 1, 0, 0, 0])
        sketch = Thing(ModelToSketchTransform=Thing(Inverse=lambda: back))
        sub = Thing(GetTypeName2=lambda: "ProfileFeature", GetSpecificFeature2=lambda: sketch)
        sw.faces += 5
        sw.features.append(Thing(Name=f"Tool{sw.faces}", GetFirstSubFeature=lambda: sub))

    def seen(name, kind, x, y, z, *_):  # the screen: 5 mm a pixel
        sw.at = [round(c / 5e-3) * 5e-3 for c in (x, y, z)]
        return True

    face = Thing(Normal=(0, 0, 1), GetSurface=lambda: Thing(IsPlane=lambda: True), GetClosestPointOn=lambda x, y, z: (x, y, 0.0, 0, 0),
                 GetBody=lambda: Thing(GetFaceCount=lambda: sw.faces),
                 Select4=lambda append, data: setattr(sw, "at", [data.X, data.Y, data.Z]) or True)
    sw.faces, sw.at, sw.InsertFormToolFeature, sw.SelectByID2 = 6, None, press, seen
    for name, stand_in in (("_need_sheet_metal", lambda: {}), ("_near", lambda *_: face), ("_volume", lambda: 0.0),
                           ("_part_bodies", lambda: [Thing(GetFaceCount=lambda: sw.faces)]), ("_mark", lambda mark: Thing(Mark=mark)),
                           ("_made", lambda before, what, name: {"ok": True, "feature": name})):
        monkeypatch.setattr(s, name, stand_in)
    assert s.add_forming_tool(str(tool), [369.123, 700.456, 0.04])["feature"] == "bead"
    assert sw.at == pytest.approx([.369123, .700456, 0])
    sw.shift = 2e-6
    with pytest.raises(SolidWorksError, match="forming tool 0.002 mm away"):
        s.add_forming_tool(str(tool), [369.123, 700.456, 0.0])


def made(s, name):
    return next(f for f in s.sw.features if f.Name == name).GetSpecificFeature2()


def test_points_on_one_line_of_sight(s):
    for name, z in (("Near", 3000), ("Far", 0), ("Between", 1200)):
        assert s.add_reference_point([100, 50, z], name)["feature"] == name
        assert [1000 * c for c in made(s, name).GetRefPoint().ArrayData] == pytest.approx([100, 50, z])


def test_axis_through_the_middle_of_another_line(s):
    s.add_3d_sketch([[-1000, -600, 0], [1000, 600, 0]], False, name="Across")
    s.add_axis([0, 0, -300], [0, 0, 300], name="Hinge")
    assert [1000 * c for c in made(s, "Hinge").GetRefAxisParams()] == pytest.approx([0, 0, -300, 0, 0, 300])


def test_frame_behind_others(s):
    s.add_reference_point([100, 100, 900], "Before")
    s.add_3d_sketch([[125, 60, 900], [125, 140, 900]], False, name="Cover")
    s.add_coordinate_system([100, 100, 0], [1, 0, 0], [0, 1, 0], "Frame")
    assert made(s, "Frame").ArrayData[:12] == pytest.approx([1, 0, 0, 0, 1, 0, 0, 0, 1, .1, .1, 0])


def test_a_wrong_place_is_refused(s):
    s.sw.shift = 2e-6  # 0.002 mm
    with pytest.raises(SolidWorksError, match="reference point 0.002 mm away"):
        s.add_reference_point([1, 2, 3])
    with pytest.raises(SolidWorksError, match="axis 0.002 mm away"):
        s.add_axis([0, 0, 0], [0, 0, 10])
