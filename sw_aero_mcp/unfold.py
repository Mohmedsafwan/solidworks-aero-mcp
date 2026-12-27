"""Flat patterns and pipe templates by calculation: SolidWorks' own Flatten changes nothing on some installations.

Pure Python. A sheet is given as its faces on one side: planes and bends, each with its edges as chains of
points; `unfold` walks from face to face and lays them out in a plane.
"""

import math


def add(a, b): return [x + y for x, y in zip(a, b)]  # noqa: E704
def sub(a, b): return [x - y for x, y in zip(a, b)]  # noqa: E704
def mul(a, k): return [x * k for x in a]  # noqa: E704
def dot(a, b): return sum(x * y for x, y in zip(a, b))  # noqa: E704
def cross(a, b): return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]  # noqa: E704


def unit(a):
    length = math.sqrt(dot(a, a))
    return mul(a, 1.0 / length) if length else list(a)


def turned(v, axis, angle):
    """v turned about a unit axis (Rodrigues)."""
    c, s = math.cos(angle), math.sin(angle)
    return add(add(mul(v, c), mul(cross(axis, v), s)), mul(axis, dot(axis, v) * (1 - c)))


def edge_key(points) -> tuple:
    """The same for an edge whichever face it is read from."""
    ends = sorted([tuple(round(c, 3) + 0.0 for c in points[0]), tuple(round(c, 3) + 0.0 for c in points[-1])])
    middle = points[len(points) // 2] if len(points) > 2 else mul(add(points[0], points[-1]), 0.5)
    other = points[(len(points) - 1) // 2] if len(points) > 2 else middle
    return (*ends, tuple(round(c, 2) + 0.0 for c in mul(add(middle, other), 0.5)))


class Unfolding(ValueError):
    pass


def unfold(faces: list, thickness: float, k_factor: float, start: int) -> dict:
    """faces: {'kind': 'plane', 'normal', 'area', 'edges'} or {'kind': 'bend', 'centre', 'axis', 'radius', 'angle',
    'middle', 'area', 'edges'}, or 'other' (skipped); edges: {'points', 'line': bool, 'circle': [centre, radius] or
    None}. start: the plane that stays. Returns lines, bends, area; all in mm."""
    owners = {}
    for i, face in enumerate(faces):
        for e in face["edges"]:
            e["key"] = edge_key(e["points"])
            owners.setdefault(e["key"], []).append(i)
    first = faces[start]
    longest = max((e for e in first["edges"] if e["line"]), key=lambda e: math.dist(e["points"][0], e["points"][-1]), default=None)
    if longest is None:
        raise Unfolding("The face to start from has no straight edge.")
    x = unit(sub(longest["points"][-1], longest["points"][0]))
    if dot(x, [1, 0.1, 0.01]) < 0:
        x = mul(x, -1)
    frames = {start: (longest["points"][0], x, cross(first["normal"], x), [0.0, 0.0], [1.0, 0.0], [0.0, 1.0])}
    bends, seen, queue, drawn, hidden = [], set(), [start], [], set()

    def to_flat(i, p):
        o, e1, e2, q, d1, d2 = frames[i]
        r = sub(p, o)
        a, b = dot(r, e1), dot(r, e2)
        return [q[0] + a * d1[0] + b * d2[0], q[1] + a * d1[1] + b * d2[1]]

    def direction(i, v):
        _, e1, e2, _, d1, d2 = frames[i]
        a, b = dot(v, e1), dot(v, e2)
        return [a * d1[0] + b * d2[0], a * d1[1] + b * d2[1]]

    area = 0.0
    while queue:
        i = queue.pop(0)
        area += faces[i]["area"]
        for e in faces[i]["edges"]:
            if not e["line"]:
                continue
            for j in owners[e["key"]]:
                other = faces[j]
                if j == i or j in frames or j in seen:
                    continue
                if other["kind"] == "plane" and dot(other["normal"], faces[i]["normal"]) > 0.999999:
                    o, e1, e2, q, d1, d2 = frames[i]
                    frames[j] = frames[i]
                    hidden.add(e["key"])
                    queue.append(j)
                elif other["kind"] == "bend":
                    a = unit(sub(e["points"][-1], e["points"][0]))
                    if abs(dot(a, unit(other["axis"]))) < 0.99999:
                        continue
                    seen.add(j)
                    at = e["points"][0]
                    out = sub(at, other["centre"])
                    out = sub(out, mul(a, dot(out, a)))  # from the axis to the edge
                    u0, turn = unit(out), other["angle"]
                    mid = sub(other["middle"], other["centre"])
                    sign = 1 if dot(cross(u0, mid), a) > 0 else -1
                    tangent = mul(cross(a, u0), sign)
                    inner = dot(faces[i]["normal"], u0) < 0  # the axis lies on the side we look at
                    radius = other["radius"] if inner else other["radius"] - thickness
                    allowance = turn * (radius + k_factor * thickness)
                    d_a, d_o, p_a = direction(i, a), direction(i, tangent), to_flat(i, at)
                    hidden.add(e["key"])
                    spans, far = [], None
                    for f in other["edges"]:
                        along = [dot(sub(p, at), a) for p in (f["points"][0], f["points"][-1])]
                        spans += along
                        if not f["line"] or f["key"] == e["key"] or abs(along[1] - along[0]) < 1e-6:
                            continue
                        for k in owners[f["key"]]:
                            if faces[k]["kind"] == "plane" and k not in frames:
                                far = f["points"][0]
                                o_g = turned(tangent, a, sign * turn)
                                shift = dot(sub(far, at), a)
                                start2 = [p_a[n] + d_o[n] * allowance + d_a[n] * shift for n in (0, 1)]
                                frames[k] = (far, a, o_g, start2, d_a, d_o)
                                hidden.add(f["key"])
                                queue.append(k)
                    area += other["area"] * allowance / (other["radius"] * turn)
                    line = [[p_a[n] + d_o[n] * allowance / 2 + d_a[n] * s for n in (0, 1)] for s in (min(spans), max(spans))]
                    bends.append({"angle_deg": math.degrees(turn), "inside_radius_mm": radius, "up": inner,
                                  "length_mm": max(spans) - min(spans), "allowance_mm": allowance, "line": line,
                                  "ends_free": far is None})
                    for f in other["edges"]:
                        if f["key"] in hidden:
                            continue
                        flat = []
                        for p in f["points"]:
                            r = sub(p, other["centre"])
                            s = dot(sub(p, at), a)
                            r = sub(r, mul(a, dot(r, a)))
                            phi = math.atan2(dot(cross(u0, r), a) * sign, dot(u0, r))
                            if phi < -1e-6:
                                phi += 2 * math.pi
                            w = allowance * phi / turn
                            flat.append([p_a[n] + d_o[n] * w + d_a[n] * s for n in (0, 1)])
                        drawn.append({"points": straightened(flat), "circle": None})
    for i in frames:
        for e in faces[i]["edges"]:
            if e["key"] in hidden:
                continue
            circle = None
            if e.get("circle"):
                circle = [to_flat(i, e["circle"][0]), e["circle"][1]]
            drawn.append({"points": [to_flat(i, p) for p in ([e["points"][0], e["points"][-1]] if e["line"] else e["points"])],
                          "circle": circle})
    points = [p for d in drawn for p in d["points"]]
    if not points:
        raise Unfolding("Nothing to lay flat.")
    low = [min(p[n] for p in points) for n in (0, 1)]
    high = [max(p[n] for p in points) for n in (0, 1)]
    for d in drawn:
        d["points"] = [sub(p, low) for p in d["points"]]
        if d["circle"]:
            d["circle"][0] = sub(d["circle"][0], low)
    for b in bends:
        b["line"] = [sub(p, low) for p in b["line"]]
    return {"lines": drawn, "bends": bends, "area_mm2": area, "size_mm": sub(high, low), "faces": len(frames)}


def straightened(points: list) -> list:
    """Only the ends when the points lie on one line."""
    a, b = points[0], points[-1]
    d = math.dist(a, b)
    if d > 1e-9 and all(abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) / d < 1e-4 for p in points):
        return [a, b]
    return points


def loops(lines: list, near: float = 0.01) -> tuple:
    """(closed outlines, loose ends) of drawn lines; ends closer than near (mm) are joined."""
    count, places, uses, group = 0, [], [], []

    def place(p):
        for k, q in enumerate(places):
            if abs(p[0] - q[0]) <= near and abs(p[1] - q[1]) <= near:
                return k
        places.append(p)
        uses.append(0)
        group.append(len(group))
        return len(places) - 1

    def root(k):
        while group[k] != k:
            k = group[k]
        return k
    for d in lines:
        a, b = d["points"][0], d["points"][-1]
        if math.dist(a, b) < 1e-3:
            count += 1
            continue
        i, j = place(a), place(b)
        uses[i] += 1
        uses[j] += 1
        group[root(i)] = root(j)
    return count + len({root(k) for k in range(len(places))}), sum(1 for n in uses if n % 2)


def cut_length(lines: list) -> float:
    return sum(2 * math.pi * d["circle"][1] if d["circle"] and math.dist(d["points"][0], d["points"][-1]) < 1e-6 else
               sum(math.dist(p, q) for p, q in zip(d["points"], d["points"][1:])) for d in lines)


def dxf(layers: dict) -> str:
    """A DXF (R12, mm) from {layer: [{'points', 'circle'}, ...]}."""
    colours = {"CUT": 7, "BEND_UP": 3, "BEND_DOWN": 1, "MARK": 5}
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "0", "ENDSEC",
           "0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LAYER", "70", str(len(layers))]
    for name in layers:
        out += ["0", "LAYER", "2", name, "70", "0", "62", str(colours.get(name, 7)), "6", "CONTINUOUS"]
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]

    def number(v):
        return f"{v + 0.0:.6f}"
    for name, items in layers.items():
        for item in items:
            pts = item["points"]
            if item.get("circle"):
                (cx, cy), r = item["circle"]
                if math.dist(pts[0], pts[-1]) < 1e-6:
                    out += ["0", "CIRCLE", "8", name, "10", number(cx), "20", number(cy), "30", "0.0", "40", number(r)]
                    continue
                angles = [math.degrees(math.atan2(p[1] - cy, p[0] - cx)) % 360 for p in (pts[0], pts[len(pts) // 2], pts[-1])]
                if (angles[1] - angles[0]) % 360 > (angles[2] - angles[0]) % 360:
                    angles.reverse()  # a DXF arc runs counter-clockwise
                out += ["0", "ARC", "8", name, "10", number(cx), "20", number(cy), "30", "0.0", "40", number(r),
                        "50", number(angles[0]), "51", number(angles[2])]
                continue
            for p, q in zip(pts, pts[1:]):
                out += ["0", "LINE", "8", name, "10", number(p[0]), "20", number(p[1]), "30", "0.0",
                        "11", number(q[0]), "21", number(q[1]), "31", "0.0"]
    return "\n".join([*out, "0", "ENDSEC", "0", "EOF"]) + "\n"


def notch(tube_mm: float, wall_mm: float, onto_mm: float, angle_deg: float = 90.0, offset_mm: float = 0.0,
          points: int = 72) -> list:
    """The end of a round tube cut to sit on another round tube: [along the circumference, how far the end is cut
    back], for a paper pattern wrapped round the tube; 0 mm is the longest point. The inside edge of the wall is what
    touches, so the outside wraps with no gap. angle_deg between the tubes' axes."""
    r, big = tube_mm / 2, onto_mm / 2
    if not 0 < wall_mm <= r:
        raise ValueError("wall_mm must lie between 0 and half the tube's diameter.")
    if not 15 <= angle_deg <= 165:
        raise ValueError("angle_deg must lie between 15 and 165.")
    if abs(offset_mm) + r > big + 1e-9:
        raise ValueError("The tube is wider than the one it sits on: notch the smaller tube.")
    a = math.radians(angle_deg)
    ends = []
    for k in range(points + 1):
        turn = 2 * math.pi * k / points
        reach = []
        for radius in (r, r - wall_mm):  # the wall's outer and inner edge: the longer one of the two decides
            side = radius * math.sin(turn) + offset_mm
            reach.append((math.sqrt(big * big - side * side) + radius * math.cos(turn) * math.cos(a)) / math.sin(a))
        ends.append(max(reach))
    low = min(ends)
    return [[round(2 * math.pi * r * k / points, 4), round(e - low, 4)] for k, e in enumerate(ends)]


def tube_bends(points: list, radius: float) -> list:
    """The bending table of a tube along a chain of 3D points: feed length, plane rotation and bend angle for each
    bend, as a bending machine takes them (LRA)."""
    if len(points) < 3:
        raise ValueError("A bent tube has at least three points.")
    legs = [sub(b, a) for a, b in zip(points, points[1:])]
    if any(math.sqrt(dot(v, v)) < 1e-9 for v in legs):
        raise ValueError("Two points of the tube are the same.")
    turns = [math.acos(max(-1.0, min(1.0, dot(unit(a), unit(b))))) for a, b in zip(legs, legs[1:])]
    if any(math.pi - t < 1e-6 for t in turns):
        raise ValueError("The tube turns back on itself.")
    set_back = [0.0] + [radius * math.tan(t / 2) for t in turns] + [0.0]
    rows, normal = [], None
    for i, leg in enumerate(legs):
        straight = math.sqrt(dot(leg, leg)) - set_back[i] - set_back[i + 1]
        if straight < -1e-6:
            raise ValueError(f"Leg {i + 1} is {-straight:.3f} mm too short for bends of radius {radius:g} mm.")
        row = {"leg": i + 1, "feed_mm": round(straight, 3)}
        if i < len(turns):
            now = unit(cross(leg, legs[i + 1])) if turns[i] > 1e-9 else normal
            if normal is not None and now is not None:
                row["rotate_deg"] = round(math.degrees(math.atan2(dot(cross(normal, now), unit(leg)), dot(normal, now))), 3) + 0.0
            else:
                row["rotate_deg"] = 0.0
            row["bend_deg"] = round(math.degrees(turns[i]), 3)
            normal = now
        rows.append(row)
    return rows
