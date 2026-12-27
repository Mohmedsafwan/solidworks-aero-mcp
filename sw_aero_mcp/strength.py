"""Hand calculations for structures, vibration, heat and flow. Pure Python, no SolidWorks: N, mm, MPa (N/mm2), kg, seconds, unless a
name says otherwise. They size a part and check an order of magnitude; they are no FEA and no proof of strength."""

import math

NOTE = "Hand calculation for sizing, not FEA and not a proof of strength."


# --- cross sections -----------------------------------------------------------------------

def section(kind: dict) -> dict:
    """A, Iz (bending in the vertical plane), Iy (sideways), J, and the outer fibres of a cross section."""
    k = {str(a).lower(): b for a, b in kind.items()}
    if "od" in k or "d" in k:
        od = float(k.get("od", k.get("d")))
        inner = od - 2 * float(k["wall"]) if k.get("wall") else float(k.get("id", 0))
        if od <= 0 or not 0 <= inner < od:
            raise ValueError("A tube is {od, wall} and a round bar {d}, in mm.")
        i = math.pi * (od ** 4 - inner ** 4) / 64
        return {"A": math.pi * (od ** 2 - inner ** 2) / 4, "Iz": i, "Iy": i, "J": 2 * i, "cz": od / 2, "cy": od / 2, "round": True, "rt": od / 2,
                "shear_factor": 2.0 if inner > 0.8 * od else 4 / 3 if not inner else 1.7}
    if {"height", "width", "web", "flange"} <= set(k):
        h, b, tw, tf = (float(k[n]) for n in ("height", "width", "web", "flange"))
        if min(h, b, tw, tf) <= 0 or 2 * tf >= h or tw > b:
            raise ValueError("An I beam is {height, width, web, flange}, in mm.")
        area = 2 * b * tf + (h - 2 * tf) * tw
        return {"A": area, "Iz": (b * h ** 3 - (b - tw) * (h - 2 * tf) ** 3) / 12, "Iy": (2 * tf * b ** 3 + (h - 2 * tf) * tw ** 3) / 12,
                "J": (2 * b * tf ** 3 + (h - 2 * tf) * tw ** 3) / 3, "cz": h / 2, "cy": b / 2, "round": False, "rt": max(tw, tf), "shear_factor": area / ((h - 2 * tf) * tw)}
    if {"height", "width"} <= set(k):
        h, b, t = float(k["height"]), float(k["width"]), float(k.get("wall", 0))
        if min(h, b) <= 0 or t < 0 or 2 * t >= min(h, b):
            raise ValueError("A bar is {height, width}, a box tube {height, width, wall}, in mm.")
        if t:
            hi, bi = h - 2 * t, b - 2 * t
            am = (h - t) * (b - t)
            return {"A": h * b - hi * bi, "Iz": (b * h ** 3 - bi * hi ** 3) / 12, "Iy": (h * b ** 3 - hi * bi ** 3) / 12, "J": 4 * am ** 2 * t / (2 * (h + b - 2 * t)),
                    "cz": h / 2, "cy": b / 2, "round": False, "rt": 2 * am * t and (4 * am ** 2 * t / (2 * (h + b - 2 * t))) / (2 * am * t), "shear_factor": (h * b - hi * bi) / (2 * hi * t)}
        long, short = max(h, b), min(h, b)
        j = long * short ** 3 * (1 / 3 - 0.21 * short / long * (1 - short ** 4 / (12 * long ** 4)))
        return {"A": h * b, "Iz": b * h ** 3 / 12, "Iy": h * b ** 3 / 12, "J": j, "cz": h / 2, "cy": b / 2, "round": False,
                "rt": j * (3 + 1.8 * short / long) / (long * short ** 2), "shear_factor": 1.5}
    if {"area", "i", "c"} <= set(k):
        i = float(k["i"])
        return {"A": float(k["area"]), "Iz": i, "Iy": float(k.get("i_side", i)), "J": float(k.get("j", i)), "cz": float(k["c"]), "cy": float(k.get("c_side", k["c"])),
                "round": False, "rt": float(k["c"]), "shear_factor": 1.5}
    raise ValueError("section is {od, wall}, {d}, {height, width}, {height, width, wall}, {height, width, web, flange} or {area, i, c}, in mm.")


# --- linear equations, frames, beams ---------------------------------------------------------

def solve(rows: list, sides: list) -> list:
    """Symmetric equations given as sparse rows ({column: value}); one answer for each right-hand side. rows and sides change."""
    n = len(rows)
    own = [abs(r.get(i, 0.0)) for i, r in enumerate(rows)]
    for i in range(n):
        pivot = rows[i].get(i, 0.0)
        if pivot <= 1e-10 * own[i]:  # nothing but rounding is left: it moves freely
            raise ZeroDivisionError(i)
        for j in [j for j in rows[i] if j > i]:
            f = rows[i][j] / pivot
            if f:
                target = rows[j]
                for c, v in rows[i].items():
                    if c >= j:
                        target[c] = target.get(c, 0.0) - f * v
                for b in sides:
                    b[j] -= f * b[i]
    out = []
    for b in sides:
        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            x[i] = (b[i] - sum(v * x[c] for c, v in rows[i].items() if c > i)) / rows[i][i]
        out.append(x)
    return out


def _axes(a, b) -> tuple:
    """Length and the local axes of a member: along it, up (as far as it can) and sideways."""
    d = [q - p for p, q in zip(a, b)]
    length = math.hypot(*d)
    if length < 1e-6:
        raise ValueError("A member has no length.")
    x = [c / length for c in d]
    up = [0.0, 1.0, 0.0] if abs(x[1]) < 0.999 else [0.0, 0.0, 1.0]
    z = [x[1] * up[2] - x[2] * up[1], x[2] * up[0] - x[0] * up[2], x[0] * up[1] - x[1] * up[0]]
    s = math.hypot(*z)
    z = [c / s for c in z]
    y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]
    return length, x, y, z


def _member(length, sec, e, g) -> list:
    """The 12 x 12 stiffness of a member in its own axes."""
    k = [[0.0] * 12 for _ in range(12)]

    def put(i, j, v):
        k[i][j] = k[j][i] = v
    ea, gj = e * sec["A"] / length, g * sec["J"] / length
    for i, v in ((0, ea), (3, gj)):
        put(i, i, v), put(i + 6, i + 6, v), put(i, i + 6, -v)
    for inertia, w, r, s in ((sec["Iz"], 1, 5, 1.0), (sec["Iy"], 2, 4, -1.0)):
        a, b, c = 12 * e * inertia / length ** 3, 6 * e * inertia / length ** 2 * s, 2 * e * inertia / length
        put(w, w, a), put(w + 6, w + 6, a), put(w, w + 6, -a)
        put(w, r, b), put(w, r + 6, b), put(w + 6, r, -b), put(w + 6, r + 6, -b)
        put(r, r, 2 * c), put(r + 6, r + 6, 2 * c), put(r, r + 6, c)
    return k


def frame(nodes: list, members: list, sec: dict, e: float, g: float, density: float, supports: dict, loads: dict, pinned: bool = False,
          gravity: list | None = None, masses: dict | None = None) -> dict:
    """A space frame (or, pinned, a truss). nodes in mm; members [(i, j)]; supports {node: 'fixed'|'pinned'|[directions held]}; loads
    {node: [fx, fy, fz, mx, my, mz]} in N and N mm; gravity in g; masses {node: kg}. Displacements, reactions, member forces, first frequency."""
    dof = 3 if pinned else 6
    size = dof * len(nodes)
    rows = [{} for _ in range(size)]
    force = [0.0] * size
    mass = [0.0] * len(nodes)
    made = []
    for i, j in members:
        length, x, y, z = _axes(nodes[i], nodes[j])
        m = sec["A"] * length * density * 1e-9
        mass[i] += m / 2
        mass[j] += m / 2
        turn = (x, y, z)
        if pinned:
            ea = e * sec["A"] / length
            for a, sa in ((i, 1), (j, -1)):
                for b, sb in ((i, 1), (j, -1)):
                    for p in range(3):
                        for q in range(3):
                            v = ea * sa * sb * x[p] * x[q]
                            if v:
                                rows[3 * a + p][3 * b + q] = rows[3 * a + p].get(3 * b + q, 0.0) + v
            made.append((i, j, length, turn, None))
            continue
        k = _member(length, sec, e, g)
        at = [6 * i + n for n in range(6)] + [6 * j + n for n in range(6)]
        # global = T' k T, T made of four copies of the 3 x 3 rotation
        half = [[sum(k[r][3 * (c // 3) + n] * turn[n][c % 3] for n in range(3)) for c in range(12)] for r in range(12)]
        for r in range(12):
            for c in range(12):
                v = sum(turn[n][r % 3] * half[3 * (r // 3) + n][c] for n in range(3))
                if abs(v) > 1e-12:
                    rows[at[r]][at[c]] = rows[at[r]].get(at[c], 0.0) + v
        made.append((i, j, length, turn, k))
    for n, m in (masses or {}).items():
        mass[n] += m
    for n, f in loads.items():
        for p in range(dof):
            force[dof * n + p] += f[p] if p < len(f) else 0.0
    for n, m in enumerate(mass):
        for p in range(3):
            force[dof * n + p] += m * 9.80665 * (gravity or [0, 0, 0])[p]
    held = set()
    for n, how in supports.items():
        ways = range(dof) if how == "fixed" else range(3) if how == "pinned" else how
        held |= {dof * n + p for p in ways if p < dof}
    keep = [r for r in range(size) if r not in held]
    place = {r: i for i, r in enumerate(keep)}

    def reduced():
        return [{place[c]: v for c, v in rows[r].items() if c in place} for r in keep]
    try:
        [short] = solve(reduced(), [[force[r] for r in keep]])
    except ZeroDivisionError as err:
        n = keep[err.args[0]] // dof
        raise ValueError(f"The structure is loose near {[round(c, 1) for c in nodes[n]]} mm: add a support" + (", a diagonal, or stiff joints." if pinned else ".")) from None
    move = [0.0] * size
    for r, v in zip(keep, short):
        move[r] = v
    reactions = {n: [sum(v * move[c] for c, v in rows[dof * n + p].items()) - force[dof * n + p] for p in range(dof)] for n in supports}
    out = []
    for (i, j, length, turn, k) in made:
        if pinned:
            stretch = sum(turn[0][p] * (move[3 * j + p] - move[3 * i + p]) for p in range(3))
            out.append({"i": i, "j": j, "length": length, "axial": e * sec["A"] * stretch / length, "ends": None})
            continue
        glob = move[6 * i:6 * i + 6] + move[6 * j:6 * j + 6]
        local = [sum(turn[r % 3][n] * glob[3 * (r // 3) + n] for n in range(3)) for r in range(12)]
        ends = [sum(k[r][c] * local[c] for c in range(12)) for r in range(12)]
        out.append({"i": i, "j": j, "length": length, "axial": ends[6], "ends": ends})
    frequency = _first_frequency(reduced, [mass[r // dof] if r % dof < 3 else 0.0 for r in keep])
    return {"displacement": [move[dof * n:dof * n + 3] for n in range(len(nodes))], "reactions": reactions, "members": out, "mass_kg": sum(mass), "frequency_hz": frequency}


def _first_frequency(matrix, mass: list) -> float | None:
    """The lowest natural frequency by inverse iteration; stiffness in N/mm, mass in kg."""
    if not any(mass):
        return None
    x, last = [1.0 + 0.37 * ((7 * i) % 5) for i in range(len(mass))], None
    rows = matrix()
    n = len(rows)
    for i in range(n):  # factor once
        for j in [j for j in rows[i] if j > i]:
            f = rows[i][j] / rows[i][i]
            for c, v in rows[i].items():
                if c >= j:
                    rows[j][c] = rows[j].get(c, 0.0) - f * v
    for _ in range(200):
        b = [m * v for m, v in zip(mass, x)]
        for i in range(n):
            for j, v in rows[i].items():
                if j > i:
                    b[j] -= v / rows[i][i] * b[i]
        y = [0.0] * n
        for i in range(n - 1, -1, -1):
            y[i] = (b[i] - sum(v * y[c] for c, v in rows[i].items() if c > i)) / rows[i][i]
        top = sum(m * a * c for m, a, c in zip(mass, x, y))
        low = sum(m * c * c for m, c in zip(mass, y))
        if low <= 0:
            return None
        value = top / low  # N/mm per kg
        size = math.sqrt(low)
        x = [c / size for c in y]
        if last and abs(value - last) < 1e-9 * value:
            break
        last = value
    return math.sqrt(value * 1000) / (2 * math.pi)


def member_stress(m: dict, sec: dict, e: float, yield_mpa: float | None) -> dict:
    """The worst stress in a frame member, and how close it is to buckling as a strut with hinged ends."""
    ends = m["ends"]
    axial = m["axial"] / sec["A"]
    bend = torsion = shear = 0.0
    if ends:
        for s in (0, 6):
            mz, my = ends[s + 5], ends[s + 4]
            bend = max(bend, math.hypot(mz, my) * sec["cz"] / sec["Iz"] if sec["round"] else abs(mz) * sec["cz"] / sec["Iz"] + abs(my) * sec["cy"] / sec["Iy"])
        torsion = abs(ends[3]) * sec["rt"] / sec["J"]
        shear = math.hypot(ends[1], ends[2]) / sec["A"]
    total = math.sqrt((abs(axial) + bend) ** 2 + 3 * torsion ** 2)
    out = {"axial_n": round(m["axial"], 3), "axial_mpa": round(axial, 3), "bending_mpa": round(bend, 3), "torsion_mpa": round(torsion, 3),
           "shear_mpa": round(shear, 3), "von_mises_mpa": round(total, 3)}
    if m["axial"] < 0:
        critical = column(m["length"], sec, e, yield_mpa)["critical_n"]
        out["buckling_n"] = round(critical, 1)
        out["buckling_margin"] = round(critical / -m["axial"] - 1, 3)
    if yield_mpa:
        out["yield_margin"] = round(yield_mpa / total - 1, 3) if total > 1e-9 else None
    return out


def beam(length: float, sec: dict, e: float, density: float, supports: list, loads: list, yield_mpa: float | None = None, own_weight: bool = False,
         pieces: int = 60) -> dict:
    """A straight beam bent in one plane. supports [{at_mm, kind: fixed|pinned|guided}]; loads [{at_mm, force_n}], [{at_mm, moment_nm}] or
    [{from_mm, to_mm, n_per_mm, n_per_mm_end?}]; forces up are positive."""
    if length <= 0 or not supports:
        raise ValueError("Give a length above 0 and at least one support.")
    marks = {0.0, float(length)} | {length * i / pieces for i in range(pieces + 1)}
    for s in [*supports, *loads]:
        for key in ("at_mm", "from_mm", "to_mm"):
            if key in s:
                if not -1e-6 <= s[key] <= length + 1e-6:
                    raise ValueError(f"{key} {s[key]} is not on the beam.")
                marks.add(min(length, max(0.0, float(s[key]))))
    xs = []
    for x in sorted(marks):
        if not xs or x - xs[-1] > 1e-7 * length:
            xs.append(x)

    def node(x):
        return min(range(len(xs)), key=lambda i: abs(xs[i] - x))
    n, ei = len(xs), e * sec["Iz"]
    rows, force = [{} for _ in range(2 * n)], [0.0] * (2 * n)
    spread = [[0.0, 0.0] for _ in range(n - 1)]  # load per mm at both ends of each piece
    for q in loads:
        if "force_n" in q:
            force[2 * node(q["at_mm"])] += q["force_n"]
        elif "moment_nm" in q:
            force[2 * node(q["at_mm"]) + 1] += q["moment_nm"] * 1000
        elif "n_per_mm" in q:
            a, b = q.get("from_mm", 0.0), q.get("to_mm", length)
            w0, w1 = q["n_per_mm"], q.get("n_per_mm_end", q["n_per_mm"])
            if b <= a:
                raise ValueError("to_mm must lie after from_mm.")
            for i in range(n - 1):
                if xs[i] >= a - 1e-6 * length and xs[i + 1] <= b + 1e-6 * length:
                    for s, x in enumerate((xs[i], xs[i + 1])):
                        spread[i][s] += w0 + (w1 - w0) * (x - a) / (b - a)
        else:
            raise ValueError("A load is {at_mm, force_n}, {at_mm, moment_nm} or {from_mm, to_mm, n_per_mm}.")
    weight = sec["A"] * density * 1e-9 * 9.80665
    fixed_ends = []
    for i in range(n - 1):
        h = xs[i + 1] - xs[i]
        if own_weight:
            spread[i][0] -= weight
            spread[i][1] -= weight
        a, b, c = 12 * ei / h ** 3, 6 * ei / h ** 2, 2 * ei / h
        k = [[a, b, -a, b], [b, 2 * c, -b, c], [-a, -b, a, -b], [b, c, -b, 2 * c]]
        for r in range(4):
            for s in range(4):
                rows[2 * i + r][2 * i + s] = rows[2 * i + r].get(2 * i + s, 0.0) + k[r][s]
        w0, w1 = spread[i]
        eq = [h * (7 * w0 + 3 * w1) / 20, h * h * (3 * w0 + 2 * w1) / 60, h * (3 * w0 + 7 * w1) / 20, -h * h * (2 * w0 + 3 * w1) / 60]
        fixed_ends.append((k, eq))
        for r in range(4):
            force[2 * i + r] += eq[r]
    held = set()
    for s in supports:
        i, kind = node(s["at_mm"]), s.get("kind", "pinned")
        if kind not in ("fixed", "pinned", "guided"):
            raise ValueError("A support's kind is fixed, pinned or guided.")
        held |= {2 * i} if kind != "guided" else set()
        held |= {2 * i + 1} if kind != "pinned" else set()
    keep = [r for r in range(2 * n) if r not in held]
    place = {r: i for i, r in enumerate(keep)}

    def reduced():
        return [{place[c]: v for c, v in rows[r].items() if c in place} for r in keep]
    try:
        [short] = solve(reduced(), [[force[r] for r in keep]])
    except ZeroDivisionError:
        raise ValueError("The beam is not held: give two pinned supports or a fixed one.") from None
    move = [0.0] * (2 * n)
    for r, v in zip(keep, short):
        move[r] = v
    shear, moment = [], []
    for i in range(n - 1):
        k, eq = fixed_ends[i]
        ends = [sum(k[r][s] * move[2 * i + s] for s in range(4)) - eq[r] for r in range(4)]
        shear += [(xs[i], ends[0]), (xs[i + 1], -ends[2])]
        moment += [(xs[i], -ends[1]), (xs[i + 1], ends[3])]
    react = []
    for s in supports:
        i = node(s["at_mm"])
        both = [sum(v * move[c] for c, v in rows[2 * i + p].items()) - force[2 * i + p] for p in range(2)]
        react.append({"at_mm": s["at_mm"], "force_n": round(both[0], 4), "moment_nm": round(both[1] / 1000, 6)})
    lumps = [0.0] * (2 * n)
    for i in range(n - 1):
        m = sec["A"] * (xs[i + 1] - xs[i]) * density * 1e-9 / 2
        lumps[2 * i] += m
        lumps[2 * i + 2] += m
    peak, far = max(moment, key=lambda p: abs(p[1])), max(shear, key=lambda p: abs(p[1]))
    sag = max(range(n), key=lambda i: abs(move[2 * i]))
    stress = abs(peak[1]) * sec["cz"] / sec["Iz"]
    step = max(1, n // 12)
    out = {"mass_kg": sec["A"] * length * density * 1e-9, "reactions": react, "max_moment_nm": round(peak[1] / 1000, 5), "at_mm": round(peak[0], 3),
           "max_shear_n": round(far[1], 4), "bending_stress_mpa": round(stress, 4), "shear_stress_mpa": round(abs(far[1]) * sec["shear_factor"] / sec["A"], 4),
           "max_deflection_mm": round(move[2 * sag], 6), "deflection_at_mm": round(xs[sag], 3), "first_frequency_hz": _first_frequency(reduced, [lumps[r] for r in keep]),
           "diagram": [{"at_mm": round(xs[i], 2), "deflection_mm": round(move[2 * i], 5), "moment_nm": round(moment[min(2 * i, len(moment) - 1)][1] / 1000, 4)}
                       for i in sorted({*range(0, n, step), n - 1, sag})]}
    if yield_mpa:
        out["yield_margin"] = round(yield_mpa / stress - 1, 3) if stress > 1e-9 else None
    return out


# --- stability -------------------------------------------------------------------------------

ENDS = {"pinned": 1.0, "fixed": 0.5, "fixed-pinned": 0.699, "free": 2.0}


def column(length: float, sec: dict, e: float, yield_mpa: float | None = None, ends: str = "pinned") -> dict:
    """The load at which a strut buckles: Euler, or Johnson's parabola for a short one."""
    if ends not in ENDS:
        raise ValueError(f"ends is one of {', '.join(ENDS)} ('free': one end fixed, the other free).")
    radius = math.sqrt(min(sec["Iz"], sec["Iy"]) / sec["A"])
    slender = ENDS[ends] * length / radius
    euler = math.pi ** 2 * e / slender ** 2
    stress, rule = euler, "Euler"
    if yield_mpa and slender < math.pi * math.sqrt(2 * e / yield_mpa):
        stress, rule = yield_mpa * (1 - yield_mpa * slender ** 2 / (4 * math.pi ** 2 * e)), "Johnson"
    return {"critical_n": stress * sec["A"], "critical_mpa": stress, "slenderness": slender, "rule": rule}


_SIMPLE = ((1, .2874, .0444), (1.2, .3762, .0616), (1.4, .4530, .0770), (1.6, .5172, .0906), (1.8, .5688, .1017), (2, .6102, .1110), (3, .7134, .1335),
           (4, .7410, .1400), (5, .7476, .1417), (100, .75, .1421))
_HELD = ((1, .3078, .0138), (1.2, .3834, .0188), (1.4, .4356, .0226), (1.6, .4680, .0251), (1.8, .4872, .0267), (2, .4974, .0277), (100, .5, .0284))


def panel(a: float, b: float, t: float, e: float, nu: float, density: float, edges: str = "supported", pressure: float = 0.0, compression: float = 0.0,
          shear: float = 0.0, yield_mpa: float | None = None) -> dict:
    """A flat rectangular panel (Roark's plate table, classical plate buckling): bending under pressure, buckling, first frequency.
    compression along a, on the edges of length b."""
    if min(a, b, t) <= 0 or edges not in ("supported", "clamped"):
        raise ValueError("Give a, b and t above 0, edges 'supported' or 'clamped'.")
    long, short = max(a, b), min(a, b)
    table, ratio = _SIMPLE if edges == "supported" else _HELD, long / short
    lo = max((r for r in table if r[0] <= ratio + 1e-9), key=lambda r: r[0])
    hi = min((r for r in table if r[0] >= ratio - 1e-9), key=lambda r: r[0], default=table[-1])
    f = 0 if hi[0] == lo[0] else (ratio - lo[0]) / (hi[0] - lo[0])
    beta, alpha = lo[1] + f * (hi[1] - lo[1]), lo[2] + f * (hi[2] - lo[2])
    unit = math.pi ** 2 * e / (12 * (1 - nu ** 2))
    waves = min((m * b / a + a / (m * b)) ** 2 for m in range(1, 41))
    kc = waves if edges == "supported" else max(6.98, waves + 2.98 if a / b < 1 else 6.98)
    ks = 5.34 + 4 * (short / long) ** 2 if edges == "supported" else 8.98 + 5.6 * (short / long) ** 2
    crit_c, crit_s = kc * unit * (t / b) ** 2, ks * unit * (t / short) ** 2
    stiff, area_mass = e * t ** 3 / (12 * (1 - nu ** 2)), density * 1e-9 * t  # N mm, kg/mm2
    if edges == "supported":
        omega = math.pi ** 2 * (1 / a ** 2 + 1 / b ** 2) * math.sqrt(stiff * 1000 / area_mass)
    else:
        omega = 22.37 * math.sqrt(1 / a ** 4 + 0.605 / (a * b) ** 2 + 1 / b ** 4) * math.sqrt(stiff * 1000 / area_mass)
    bend, sag = beta * abs(pressure) * short ** 2 / t ** 2, alpha * abs(pressure) * short ** 4 / (e * t ** 3)
    out = {"first_frequency_hz": round(omega / (2 * math.pi), 3), "buckling_compression_mpa": round(crit_c, 4), "buckling_shear_mpa": round(crit_s, 4)}
    if pressure:
        out.update(bending_stress_mpa=round(bend, 4), deflection_mm=round(sag, 5))
        if yield_mpa:
            out["yield_margin"] = round(yield_mpa / bend - 1, 3)
        if sag > t / 2:
            out["large_deflection"] = "It bends by more than half its thickness: it also works as a membrane, so the real stress and deflection are lower."
    if compression or shear:
        use = abs(compression) / crit_c + (shear / crit_s) ** 2
        out["buckling_use"] = round(use, 4)  # below 1 it stays flat
        out["buckles"] = use >= 1
    if yield_mpa and max(crit_c, crit_s * math.sqrt(3)) > yield_mpa:
        out["yields_first"] = "The elastic buckling stress is above yield: the panel yields before it buckles."
    return out


# --- joints ----------------------------------------------------------------------------------

def fastener_group(points: list, force: list, at: list, diameters: list) -> list:
    """The shear on each fastener of a pattern under a force that does not pass through its middle (elastic method, areas as weights)."""
    areas = [math.pi * d * d / 4 for d in diameters]
    total = sum(areas)
    cx, cy = (sum(a * p[i] for a, p in zip(areas, points)) / total for i in (0, 1))
    moment = (at[0] - cx) * force[1] - (at[1] - cy) * force[0]
    polar = sum(a * ((p[0] - cx) ** 2 + (p[1] - cy) ** 2) for a, p in zip(areas, points))
    if polar < 1e-9 and abs(moment) > 1e-6:
        raise ValueError("One fastener cannot take a force beside it.")
    out = []
    for a, p in zip(areas, points):
        turn = moment * a / polar if polar > 1e-9 else 0.0
        fx, fy = force[0] * a / total - turn * (p[1] - cy), force[1] * a / total + turn * (p[0] - cx)
        out.append({"at": list(p), "force": [fx, fy], "shear": math.hypot(fx, fy)})
    return out


def lug(width: float, hole: float, thickness: float, edge: float, load: float, ultimate: float, yield_mpa: float, factor: float = 1.15) -> dict:
    """A lug pulled by its pin: net section, shear-out along 40 degree planes, bearing. edge: from the hole's middle to the end."""
    if not 0 < hole < width or edge <= hole / 2 or min(thickness, load, ultimate, yield_mpa) <= 0:
        raise ValueError("The hole must be smaller than the lug's width and lie inside its end; the rest above 0.")
    ways = {"net section": ultimate * (width - hole) * thickness,
            "shear-out": 0.6 * ultimate * 2 * thickness * (edge - hole / 2 * math.cos(math.radians(40))),
            "bearing": 1.5 * ultimate * min(1.0, edge / hole / 1.5) * hole * thickness}
    weak = min(ways, key=ways.get)
    bearing = load / (hole * thickness)
    return {"allowable_n": {k: round(v, 1) for k, v in ways.items()}, "weakest": weak, "ultimate_margin": round(ways[weak] / (factor * load) - 1, 3),
            "bearing_stress_mpa": round(bearing, 3), "bearing_yield_margin": round(1.5 * yield_mpa / (factor * bearing) - 1, 3), "fitting_factor": factor}


def fatigue(blocks: list, ultimate: float, metal: str = "steel", kf: float = 1.0, knockdown: float = 0.75) -> dict:
    """Life under repeated stress: Goodman for the mean, an S-N line estimated from the ultimate strength, Miner's sum.
    blocks [{max_mpa, min_mpa, cycles}] make one pass."""
    if metal not in ("steel", "aluminium"):
        raise ValueError("metal is steel or aluminium.")
    if not blocks or ultimate <= 0 or kf < 1 or not 0 < knockdown <= 1:
        raise ValueError("Give blocks of stress, the ultimate strength, kf of 1 or more and a knockdown up to 1.")
    end_life = 1e6 if metal == "steel" else 5e8
    limit = knockdown * (min(0.5 * ultimate, 700.0) if metal == "steel" else min(0.4 * ultimate, 130.0))
    top = 0.9 * ultimate
    slope = math.log10(top / limit) / math.log10(end_life / 1e3)
    damage, rows = 0.0, []
    for b in blocks:
        high, low = max(b["max_mpa"], b["min_mpa"]), min(b["max_mpa"], b["min_mpa"])
        amplitude, mean = kf * (high - low) / 2, max(0.0, (high + low) / 2)
        if kf * (high - low) / 2 + mean >= ultimate:
            raise ValueError(f"A stress of {high:g} MPa with kf {kf:g} breaks it at once.")
        even = amplitude / (1 - mean / ultimate)
        if even <= limit and metal == "steel":
            life = math.inf
        else:
            life = 1e3 * (top / even) ** (1 / slope) if even < top else 1e3 * (top / even) ** 10
        damage += b.get("cycles", 1) / life
        rows.append({"max_mpa": high, "min_mpa": low, "equal_amplitude_mpa": round(even, 3), "cycles_to_failure": None if life == math.inf else round(life)})
    return {"blocks": rows, "endurance_mpa": round(limit, 3), "damage_per_pass": damage, "passes_to_failure": None if not damage else 1 / damage,
            "safe_passes": None if not damage else 1 / damage / 4, "scatter_factor": 4}


# --- vibration, shock, pressure, heat -----------------------------------------------------------

def mount(mass: float, stiffness: float, damping: float = 0.05, forcing_hz: float | None = None, psd: float | None = None, drop_mm: float | None = None) -> dict:
    """A box on springs: frequency, sag, what passes through at a frequency, Miles' random response, a drop."""
    if min(mass, stiffness, damping) <= 0:
        raise ValueError("mass, stiffness and damping must be above 0.")
    natural = math.sqrt(stiffness * 1000 / mass) / (2 * math.pi)
    sag = mass * 9.80665 / stiffness
    out = {"natural_frequency_hz": round(natural, 4), "static_sag_mm": round(sag, 5), "amplification_at_resonance": round(math.sqrt(1 + 4 * damping ** 2) / (2 * damping), 3)}
    if forcing_hz:
        r = forcing_hz / natural
        passes = math.sqrt((1 + (2 * damping * r) ** 2) / ((1 - r * r) ** 2 + (2 * damping * r) ** 2))
        out.update(frequency_ratio=round(r, 4), transmitted=round(passes, 5), isolates=passes < 1)
    if psd:
        rms = math.sqrt(math.pi / 2 * natural * psd / (2 * damping))
        out.update(random_rms_g=round(rms, 4), random_3_sigma_g=round(3 * rms, 4), random_3_sigma_travel_mm=round(3 * rms * sag, 4))
    if drop_mm:
        peak = 1 + math.sqrt(1 + 2 * drop_mm / sag)
        out.update(drop_peak_g=round(peak, 3), drop_travel_mm=round(peak * sag, 4), impact_speed_ms=round(math.sqrt(2 * 9.80665 * drop_mm / 1000), 4))
    return out


def vessel(outer: float, wall: float, pressure: float, e: float, nu: float, yield_mpa: float, ultimate: float | None = None, shape: str = "cylinder") -> dict:
    """A tube with closed ends or a ball under inside pressure (Lame, thick walls too)."""
    ro, ri = outer / 2, outer / 2 - wall
    if not 0 < wall < ro or pressure <= 0 or shape not in ("cylinder", "sphere"):
        raise ValueError("The wall must be thinner than the radius, the pressure above 0, shape cylinder or sphere.")
    if shape == "cylinder":
        axial = pressure * ri ** 2 / (ro ** 2 - ri ** 2)
        hoop = pressure * (ro ** 2 + ri ** 2) / (ro ** 2 - ri ** 2)
        first = 2 / math.sqrt(3) * math.log(ro / ri)
    else:
        hoop = axial = pressure * (ro ** 3 + 2 * ri ** 3) / (2 * (ro ** 3 - ri ** 3))
        first = 2 * math.log(ro / ri)
    mises = math.sqrt(((hoop - axial) ** 2 + (axial + pressure) ** 2 + (hoop + pressure) ** 2) / 2)
    grow = 2 * ri / e * (hoop - nu * (axial - pressure))
    out = {"hoop_mpa": round(hoop, 4), "axial_mpa": round(axial, 4), "von_mises_mpa": round(mises, 4), "yield_margin": round(yield_mpa / mises - 1, 3),
           "first_yield_mpa": round(yield_mpa * pressure / mises, 4), "yields_through_mpa": round(yield_mpa * first, 4), "inside_diameter_grows_mm": round(grow, 6)}
    if ultimate:
        out["burst_mpa"] = round(yield_mpa * first * (2 - yield_mpa / ultimate), 4)  # Faupel
    return out


def wall_heat(layers: list, hot: float, cold: float, hot_film: float | None = None, cold_film: float | None = None) -> dict:
    """Steady heat through a wall of layers [{thickness_mm, conductivity_w_mk, name?}], with air films (W/m2K) on both sides if given."""
    steps = [("hot air film", 1 / hot_film)] if hot_film else []
    for i, q in enumerate(layers, 1):
        if q["thickness_mm"] <= 0 or q["conductivity_w_mk"] <= 0:
            raise ValueError("Every layer needs a thickness and a conductivity above 0.")
        steps.append((q.get("name") or f"layer {i}", q["thickness_mm"] / 1000 / q["conductivity_w_mk"]))
    if cold_film:
        steps.append(("cold air film", 1 / cold_film))
    if not steps:
        raise ValueError("Give at least one layer.")
    total = sum(r for _, r in steps)
    flux, t, rows = (hot - cold) / total, hot, []
    for name, r in steps:
        rows.append({"through": name, "from_c": round(t, 3), "to_c": round(t - flux * r, 3)})
        t -= flux * r
    return {"heat_w_m2": round(flux, 4), "u_value_w_m2k": round(1 / total, 5), "temperatures": rows}


def growth(length: float, change: float, alpha: float, e: float, yield_mpa: float | None = None, other_alpha: float | None = None) -> dict:
    """How much a part grows when it warms up, the stress if it may not, and against a neighbour of another material."""
    free, held = alpha * change * length, e * alpha * change
    out = {"grows_mm": round(free, 6), "stress_if_held_mpa": round(-held, 4)}
    if yield_mpa:
        out["yields_if_held"] = abs(held) > yield_mpa
    if other_alpha is not None:
        out["difference_to_the_other_mm"] = round(free - other_alpha * change * length, 6)
    return out


# --- laminates ---------------------------------------------------------------------------------

def _inverse(m: list) -> list:
    n = len(m)
    a = [list(r) + [float(i == j) for j in range(n)] for i, r in enumerate(m)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(a[r][i]))
        if abs(a[p][i]) < 1e-300:
            raise ValueError("The laminate has no stiffness.")
        a[i], a[p] = a[p], a[i]
        a[i] = [v / a[i][i] for v in a[i]]
        for r in range(n):
            if r != i and a[r][i]:
                a[r] = [x - a[r][i] * y for x, y in zip(a[r], a[i])]
    return [r[n:] for r in a]


def laminate(angles: list, thickness: float, ply: dict, loads: list) -> dict:
    """Classical laminate theory. ply: e1, e2, g12 (GPa), nu12, strengths xt, xc, yt, yc, s (MPa); loads [Nx, Ny, Nxy] in N/mm and
    [Mx, My, Mxy] in N. Tsai-Wu, Tsai-Hill and largest-stress use of every ply, at both of its faces."""
    e1, e2, g12, nu12 = ply["e1"] * 1000, ply["e2"] * 1000, ply["g12"] * 1000, ply["nu12"]
    if min(e1, e2, g12, thickness) <= 0 or not angles:
        raise ValueError("Give angles, a ply thickness and stiffnesses above 0.")
    d = 1 - nu12 ** 2 * e2 / e1
    q11, q22, q12, q66 = e1 / d, e2 / d, nu12 * e2 / d, g12
    h, height = thickness, thickness * len(angles)
    big = [[0.0] * 6 for _ in range(6)]
    turned = []
    for i, deg in enumerate(angles):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        q = [[q11 * c ** 4 + 2 * (q12 + 2 * q66) * s * s * c * c + q22 * s ** 4, (q11 + q22 - 4 * q66) * s * s * c * c + q12 * (s ** 4 + c ** 4),
              (q11 - q12 - 2 * q66) * s * c ** 3 + (q12 - q22 + 2 * q66) * s ** 3 * c], [0, q11 * s ** 4 + 2 * (q12 + 2 * q66) * s * s * c * c + q22 * c ** 4,
              (q11 - q12 - 2 * q66) * s ** 3 * c + (q12 - q22 + 2 * q66) * s * c ** 3], [0, 0, (q11 + q22 - 2 * q12 - 2 * q66) * s * s * c * c + q66 * (s ** 4 + c ** 4)]]
        q[1][0], q[2][0], q[2][1] = q[0][1], q[0][2], q[1][2]
        turned.append((q, c, s))
        z0, z1 = -height / 2 + i * h, -height / 2 + (i + 1) * h
        for r in range(3):
            for k in range(3):
                big[r][k] += q[r][k] * (z1 - z0)
                big[r][k + 3] += q[r][k] * (z1 ** 2 - z0 ** 2) / 2
                big[r + 3][k] += q[r][k] * (z1 ** 2 - z0 ** 2) / 2
                big[r + 3][k + 3] += q[r][k] * (z1 ** 3 - z0 ** 3) / 3
    soft = _inverse(big)
    n = [*map(float, loads), *[0.0] * (6 - len(loads))]
    strain = [sum(soft[r][k] * n[k] for k in range(6)) for r in range(6)]
    alone = _inverse([r[:3] for r in big[:3]])
    out = {"thickness_mm": round(height, 5), "ex_gpa": round(1 / (alone[0][0] * height) / 1000, 4), "ey_gpa": round(1 / (alone[1][1] * height) / 1000, 4),
           "gxy_gpa": round(1 / (alone[2][2] * height) / 1000, 4), "nuxy": round(-alone[0][1] / alone[0][0], 5),
           "symmetric": all(abs(big[r][k + 3]) < 1e-6 * big[0][0] * height for r in range(3) for k in range(3)),
           "balanced": abs(big[0][2]) + abs(big[1][2]) < 1e-6 * big[0][0]}
    rows, have = [], all(k in ply for k in ("xt", "xc", "yt", "yc", "s"))
    for i, (q, c, s) in enumerate(turned):
        worst = None
        for z in (-height / 2 + i * h, -height / 2 + (i + 1) * h):
            e = [strain[r] + z * strain[r + 3] for r in range(3)]
            sx, sy, sxy = (sum(q[r][k] * e[k] for k in range(3)) for r in range(3))
            s1, s2, s12 = c * c * sx + s * s * sy + 2 * s * c * sxy, s * s * sx + c * c * sy - 2 * s * c * sxy, -s * c * sx + s * c * sy + (c * c - s * s) * sxy
            row = {"ply": i + 1, "angle": angles[i], "s1_mpa": round(s1, 3), "s2_mpa": round(s2, 3), "s12_mpa": round(s12, 3)}
            if have:
                xt, xc, yt, yc, sh = (abs(ply[k]) for k in ("xt", "xc", "yt", "yc", "s"))
                largest = max(s1 / xt if s1 > 0 else -s1 / xc, s2 / yt if s2 > 0 else -s2 / yc, abs(s12) / sh)
                x, y = xt if s1 > 0 else xc, yt if s2 > 0 else yc
                hill = (s1 / x) ** 2 - s1 * s2 / x ** 2 + (s2 / y) ** 2 + (s12 / sh) ** 2
                a = s1 ** 2 / (xt * xc) + s2 ** 2 / (yt * yc) + (s12 / sh) ** 2 - s1 * s2 / math.sqrt(xt * xc * yt * yc)
                b = s1 * (1 / xt - 1 / xc) + s2 * (1 / yt - 1 / yc)
                reserve = (-b + math.sqrt(b * b + 4 * a)) / (2 * a) if a > 1e-15 else math.inf  # how many times the load
                row.update(tsai_wu_reserve=round(reserve, 4) if reserve < 1e6 else None, tsai_hill=round(hill, 5), largest_stress_use=round(largest, 5))
            if worst is None or not have or (row["tsai_wu_reserve"] or 1e9) < (worst["tsai_wu_reserve"] or 1e9):
                worst = row
        rows.append(worst)
    out["plies"] = rows
    if have and any(n):
        first = min(rows, key=lambda r: r["tsai_wu_reserve"] or 1e9)
        out.update(first_ply_to_fail=first["ply"], load_factor_to_first_failure=first["tsai_wu_reserve"])
    return out


# --- machine parts, shop figures ------------------------------------------------------------------

RELIABILITY = {90: 1.0, 95: 0.64, 96: 0.55, 97: 0.47, 98: 0.37, 99: 0.25}


def bearing(dynamic_kn: float, radial_kn: float, axial_kn: float = 0.0, rpm: float | None = None, kind: str = "ball", x: float = 1.0, y: float = 0.0,
            reliability: int = 90, static_kn: float | None = None, hours: float | None = None) -> dict:
    """Rolling bearing life to ISO 281: L10 = (C/P)^3 for balls, ^10/3 for rollers."""
    if kind not in ("ball", "roller") or reliability not in RELIABILITY:
        raise ValueError(f"kind is ball or roller, reliability one of {', '.join(map(str, RELIABILITY))}.")
    load = max(x * radial_kn + y * axial_kn, radial_kn)
    if load <= 0 or dynamic_kn <= 0:
        raise ValueError("The load rating and the load must be above 0.")
    power = 3 if kind == "ball" else 10 / 3
    life = RELIABILITY[reliability] * (dynamic_kn / load) ** power
    out = {"equivalent_load_kn": round(load, 4), "life_million_turns": round(life, 4)}
    if rpm:
        out["life_hours"] = round(life * 1e6 / (60 * rpm), 1)
        if hours:
            out["rating_needed_kn"] = round(load * (hours * 60 * rpm / 1e6 / RELIABILITY[reliability]) ** (1 / power), 3)
    if static_kn:
        out["static_safety"] = round(static_kn / load, 3)
    return out


def cam(base_radius: float, steps: list, roller: float = 0.0, points: int = 360) -> dict:
    """The outline of a disc cam: steps [{to_deg, lift_mm, motion: dwell|cycloidal|harmonic|345|uniform}] up to 360; roller: its diameter."""
    if base_radius <= 0 or roller < 0 or not steps:
        raise ValueError("Give a base radius above 0 and steps up to 360 degrees.")
    shape = {"cycloidal": (lambda u: u - math.sin(2 * math.pi * u) / (2 * math.pi), lambda u: 1 - math.cos(2 * math.pi * u)),
             "harmonic": (lambda u: (1 - math.cos(math.pi * u)) / 2, lambda u: math.pi / 2 * math.sin(math.pi * u)),
             "345": (lambda u: 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5, lambda u: 30 * u ** 2 - 60 * u ** 3 + 30 * u ** 4),
             "uniform": (lambda u: u, lambda u: 1.0), "dwell": (lambda u: 0.0, lambda u: 0.0)}
    parts, at, lift = [], 0.0, 0.0
    for s in steps:
        to, high, motion = float(s["to_deg"]), float(s.get("lift_mm", lift)), str(s.get("motion", "cycloidal" if s.get("lift_mm", lift) != lift else "dwell"))
        if to <= at or motion not in shape or motion == "dwell" and high != lift or high < 0:
            raise ValueError(f"Each step goes on from the last: to_deg above {at:g}, lift_mm 0 or more, motion {', '.join(shape)}.")
        parts.append((at, to, lift, high, motion))
        at, lift = to, high
    if abs(at - 360) > 1e-6 or abs(lift) > 1e-9:
        raise ValueError("The last step must end at 360 degrees with lift_mm 0.")

    def follow(deg):
        a, b, low, high, motion = next(p for p in parts if deg <= p[1] + 1e-9)
        u = (deg - a) / (b - a)
        f, df = shape[motion]
        return low + (high - low) * f(u), (high - low) * df(u) / math.radians(b - a)
    half, outline, steepest, pitch = roller / 2, [], 0.0, []
    for i in range(points):
        deg = 360 * i / points
        lift, slope = follow(deg)
        r, t = base_radius + half + lift, math.radians(deg)
        x, y = r * math.cos(t), r * math.sin(t)
        dx, dy = slope * math.cos(t) - r * math.sin(t), slope * math.sin(t) + r * math.cos(t)
        size = math.hypot(dx, dy)
        pitch.append((x, y))
        outline.append((x - half * dy / size, y + half * dx / size))  # inside the path of the roller's middle
        steepest = max(steepest, math.degrees(math.atan2(abs(slope), r)))
    tight = math.inf
    for i in range(points):  # how sharply the roller's path turns
        (ax, ay), (bx, by), (cx, cy) = pitch[i - 1], pitch[i], pitch[(i + 1) % points]
        cross = (bx - ax) * (cy - by) - (by - ay) * (cx - bx)
        if cross > 1e-12:
            tight = min(tight, math.dist((ax, ay), (bx, by)) * math.dist((bx, by), (cx, cy)) * math.dist((ax, ay), (cx, cy)) / (2 * cross))
    return {"outline": outline, "pressure_angle_deg": round(steepest, 3), "sharpest_radius_mm": None if tight == math.inf else round(tight - half, 3),
            "undercut": bool(half and tight < half), "highest_lift_mm": max(p[3] for p in parts)}


_STEEL = {3: .2391, 4: .2242, 5: .2092, 6: .1943, 7: .1793, 8: .1644, 9: .1495, 10: .1345, 11: .1196, 12: .1046, 13: .0897, 14: .0747, 15: .0673, 16: .0598,
          17: .0538, 18: .0478, 19: .0418, 20: .0359, 21: .0329, 22: .0299, 23: .0269, 24: .0239, 25: .0209, 26: .0179, 27: .0164, 28: .0149, 29: .0135, 30: .0120}


def gauge(number: int, metal: str = "aluminium") -> dict:
    """What a sheet gauge number means: Brown & Sharpe for aluminium, brass and copper, the US manufacturers' gauge for steel."""
    if metal == "steel":
        if number not in _STEEL:
            raise ValueError("Steel sheet gauges run from 3 to 30.")
        inch, table = _STEEL[number], "manufacturers' standard gauge (steel)"
    elif metal in ("aluminium", "brass", "copper"):
        if not 0 <= number <= 40:
            raise ValueError("Brown & Sharpe gauges run from 0 to 40.")
        inch, table = 0.005 * 92 ** ((36 - number) / 39), "Brown & Sharpe (AWG)"
    else:
        raise ValueError("metal is aluminium, brass, copper or steel.")
    return {"gauge": number, "thickness_in": round(inch, 4), "thickness_mm": round(inch * 25.4, 3), "table": table}


# material: cutting speed in m/min with carbide and with high-speed steel, chip per tooth as a part of the diameter
CUTTING = {"aluminium": (300, 90, .010), "mild steel": (120, 30, .006), "alloy steel": (90, 22, .005), "stainless steel": (80, 18, .005), "titanium": (45, 12, .005),
           "brass": (180, 60, .008), "cast iron": (100, 25, .007), "plastic": (300, 120, .012)}


def cutting(material: str, diameter: float, teeth: int = 2, tool: str = "carbide", operation: str = "milling", depth: float | None = None, width: float | None = None,
            top_rpm: float = 10000) -> dict:
    """Speeds and feeds to start with; the tool maker's own figures come first."""
    if material not in CUTTING or tool not in ("carbide", "hss") or operation not in ("milling", "drilling", "turning") or diameter <= 0 or teeth < 1:
        raise ValueError(f"material is {', '.join(CUTTING)}; tool carbide or hss; operation milling, drilling or turning.")
    fast, slow, chip = CUTTING[material]
    speed = (fast if tool == "carbide" else slow) * (0.6 if operation == "drilling" else 1.0)
    rpm = min(1000 * speed / (math.pi * diameter), top_rpm)
    if operation == "turning":
        per_turn = 0.15
    elif operation == "drilling":
        per_turn = min(0.02 * diameter, 0.4) * (1.0 if material in ("aluminium", "brass", "plastic") else 0.7)
    else:
        per_turn = min(chip * diameter, 0.2) * teeth
    out = {"rpm": round(rpm), "cutting_speed_m_min": round(rpm * math.pi * diameter / 1000, 1), "feed_mm_min": round(per_turn * rpm, 1), "feed_per_turn_mm": round(per_turn, 4)}
    if operation == "milling" and depth and width:
        out["removes_cm3_min"] = round(depth * width * per_turn * rpm / 1000, 2)
    return out


# --- flow --------------------------------------------------------------------------------------------

# density kg/m3, kinematic viscosity mm2/s, at about 20 C
FLUIDS = {"water": (998.0, 1.0), "air": (1.204, 15.1), "avgas": (715.0, 0.7), "jet fuel": (804.0, 2.0), "hydraulic oil": (860.0, 20.0), "engine oil": (880.0, 250.0)}


def duct(flow_l_min: float, diameter: float, length: float, density: float, viscosity: float, roughness: float = 0.0015, losses: float = 0.0, rise_m: float = 0.0) -> dict:
    """What it takes to push a flow through a round pipe or a duct (its hydraulic diameter): Darcy with Haaland's friction."""
    if min(flow_l_min, diameter, length, density, viscosity) <= 0 or losses < 0:
        raise ValueError("Flow, diameter, length, density and viscosity must be above 0.")
    area = math.pi * (diameter / 1000) ** 2 / 4
    speed = flow_l_min / 60000 / area
    reynolds = speed * diameter / 1000 / (viscosity * 1e-6)
    turbulent = (1.8 * math.log10((roughness / diameter / 3.7) ** 1.11 + 6.9 / reynolds)) ** -2 if reynolds > 10 else 0
    friction = 64 / reynolds if reynolds < 2300 else turbulent
    push = density * speed ** 2 / 2
    drop = (friction * length / diameter + losses) * push + density * 9.80665 * rise_m
    return {"speed_ms": round(speed, 5), "reynolds": round(reynolds, 1), "flow": "laminar" if reynolds < 2300 else "between" if reynolds < 4000 else "turbulent",
            "friction_factor": round(friction, 6), "pressure_loss_kpa": round(drop / 1000, 6), "power_w": round(drop * flow_l_min / 60000, 5)}


def panels(points: list, alpha_deg: float) -> dict:
    """Flow without friction round a section (vortex panels after Kuethe and Chow): lift, moment about the quarter chord, pressures.
    points: a closed outline of unit chord that starts and ends at the trailing edge, over the top first or not."""
    pts = [tuple(p) for p in points]
    if math.dist(pts[0], pts[-1]) > 1e-9:
        pts.append(pts[0])
    if sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:])) > 0:  # the method goes clockwise: below first
        pts.reverse()
    pts = [p for i, p in enumerate(pts) if i == 0 or math.dist(p, pts[i - 1]) > 1e-9]
    n, alpha = len(pts) - 1, math.radians(alpha_deg)
    mid = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(pts, pts[1:])]
    size = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
    way = [math.atan2(b[1] - a[1], b[0] - a[0]) for a, b in zip(pts, pts[1:])]
    cn1, cn2, ct1, ct2 = ([[0.0] * n for _ in range(n)] for _ in range(4))
    for i in range(n):
        for j in range(n):
            if i == j:
                cn1[i][j], cn2[i][j], ct1[i][j], ct2[i][j] = -1.0, 1.0, math.pi / 2, math.pi / 2
                continue
            dx, dy, tj, s = mid[i][0] - pts[j][0], mid[i][1] - pts[j][1], way[j], size[j]
            a = -dx * math.cos(tj) - dy * math.sin(tj)
            b = dx * dx + dy * dy
            c, d = math.sin(way[i] - tj), math.cos(way[i] - tj)
            e = dx * math.sin(tj) - dy * math.cos(tj)
            f = math.log(1 + s * (s + 2 * a) / b)
            g = math.atan2(e * s, b + a * s)
            p = dx * math.sin(way[i] - 2 * tj) + dy * math.cos(way[i] - 2 * tj)
            q = dx * math.cos(way[i] - 2 * tj) - dy * math.sin(way[i] - 2 * tj)
            cn2[i][j] = d + 0.5 * q * f / s - (a * c + d * e) * g / s
            cn1[i][j] = 0.5 * d * f + c * g - cn2[i][j]
            ct2[i][j] = c + 0.5 * p * f / s + (a * d - c * e) * g / s
            ct1[i][j] = 0.5 * c * f - d * g - ct2[i][j]
    m = [[cn1[i][0]] + [cn1[i][j] + cn2[i][j - 1] for j in range(1, n)] + [cn2[i][n - 1], math.sin(way[i] - alpha)] for i in range(n)]
    m.append([1.0] + [0.0] * (n - 1) + [1.0, 0.0])
    for i in range(n + 1):
        p = max(range(i, n + 1), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        top = m[i]
        for r in range(i + 1, n + 1):
            f = m[r][i] / top[i]
            if f:
                m[r] = [0.0] * (i + 1) + [x - f * y for x, y in zip(m[r][i + 1:], top[i + 1:])]
    g = [0.0] * (n + 1)
    for i in range(n, -1, -1):
        g[i] = (m[i][n + 1] - sum(m[i][k] * g[k] for k in range(i + 1, n + 1))) / m[i][i]
    pressure = []
    for i in range(n):
        v = math.cos(way[i] - alpha) + sum(((ct1[i][j] if j < n else 0.0) + (ct2[i][j - 1] if j else 0.0)) * g[j] for j in range(n + 1))
        pressure.append(1 - v * v)
    fx = sum(p * s * math.sin(w) for p, s, w in zip(pressure, size, way))
    fy = -sum(p * s * math.cos(w) for p, s, w in zip(pressure, size, way))
    low = -sum(p * s * (math.cos(w) * -(x - 0.25) - math.sin(w) * y) for p, s, w, (x, y) in zip(pressure, size, way, mid))
    # clockwise outline: the outward normal is to the left of the way along it
    return {"cl": fy * math.cos(alpha) - fx * math.sin(alpha), "cm_quarter": low, "points": [(x, y, p) for (x, y), p in zip(mid, pressure)]}
