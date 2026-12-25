"""Airfoil coordinates: NACA 4- and 5-digit sections and Selig/Lednicer .dat files.

Pure maths, no SolidWorks: unit-tested on its own. Every function returns
points on a unit chord (x 0..1, leading edge at the origin) ordered the way a
loft wants them: trailing edge upper -> leading edge -> trailing edge lower.
"""

import math
import os

# NACA 5-digit standard (non-reflexed) mean lines, keyed by the first three digits
# with design lift coefficient 0.3: (position of max camber p, m, k1).
_FIVE_DIGIT = {
    "210": (0.05, 0.0580, 361.400),
    "220": (0.10, 0.1260, 51.640),
    "230": (0.15, 0.2025, 15.957),
    "240": (0.20, 0.2900, 6.643),
    "250": (0.25, 0.3910, 3.230),
}


def _thickness(x: float, t: float, closed_te: bool) -> float:
    a4 = -0.1036 if closed_te else -0.1015
    return 5 * t * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 + a4 * x**4)


def _camber_4(x: float, m: float, p: float) -> tuple[float, float]:
    if m == 0 or p == 0:
        return 0.0, 0.0
    if x < p:
        return m / p**2 * (2 * p * x - x**2), 2 * m / p**2 * (p - x)
    return m / (1 - p) ** 2 * ((1 - 2 * p) + 2 * p * x - x**2), 2 * m / (1 - p) ** 2 * (p - x)


def _camber_5(x: float, m: float, k1: float) -> tuple[float, float]:
    if x < m:
        return k1 / 6 * (x**3 - 3 * m * x**2 + m**2 * (3 - m) * x), k1 / 6 * (3 * x**2 - 6 * m * x + m**2 * (3 - m))
    return k1 * m**3 / 6 * (1 - x), -k1 * m**3 / 6


def naca(code: str, n: int = 60, closed_te: bool = False) -> list[tuple[float, float]]:
    """A NACA 4-digit ('2412', '0012') or standard 5-digit ('23012') section on
    a unit chord, with n points per surface on cosine spacing (dense at the
    leading and trailing edges). closed_te uses the modified thickness
    coefficient so the trailing edge closes to a point."""
    code = str(code).strip().upper().removeprefix("NACA").strip()
    if not code.isdigit() or len(code) not in (4, 5):
        raise ValueError(f"Unsupported NACA code {code!r}: use 4 digits (2412) or 5 digits (23012).")
    if n < 10:
        raise ValueError("Use at least 10 points per surface.")
    t = int(code[-2:]) / 100
    if t <= 0:
        raise ValueError("Thickness (last two digits) must be above 0.")
    if len(code) == 4:
        m, p = int(code[0]) / 100, int(code[1]) / 10
        camber = lambda x: _camber_4(x, m, p)  # noqa: E731
    else:
        key = "2" + code[1:3] if code[0] != "0" else None
        if code[2] != "0" or key not in _FIVE_DIGIT:
            raise ValueError(f"Unsupported 5-digit code {code!r}: standard (non-reflexed) 210xx-250xx only.")
        _, mm, k1 = _FIVE_DIGIT[key]
        scale = (int(code[0]) * 0.15) / 0.3  # first digit * 3/20 = design CL; table is for CL 0.3
        camber = lambda x: tuple(v * scale for v in _camber_5(x, mm, k1))  # noqa: E731

    xs = [(1 - math.cos(math.pi * i / (n - 1))) / 2 for i in range(n)]  # 0 .. 1
    upper, lower = [], []
    for x in xs:
        yt = _thickness(x, t, closed_te)
        yc, dyc = camber(x)
        th = math.atan(dyc)
        upper.append((x - yt * math.sin(th), yc + yt * math.cos(th)))
        lower.append((x + yt * math.sin(th), yc - yt * math.cos(th)))
    # TE upper -> LE -> TE lower, the leading edge point once
    return list(reversed(upper)) + lower[1:]


def read_dat(path: str) -> list[tuple[float, float]]:
    """Read a Selig (TE upper -> LE -> TE lower) or Lednicer (upper LE->TE,
    then lower LE->TE, after a line of point counts) airfoil file and return it
    in Selig order, normalised to a unit chord with the leading edge at 0."""
    if not os.path.isfile(path):
        raise ValueError(f"No airfoil file at {path!r}.")
    rows = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            parts = line.replace(",", " ").split()
            try:
                vals = [float(v) for v in parts]
            except ValueError:
                continue  # the name line
            if len(vals) == 2:
                rows.append((vals[0], vals[1]))
    if len(rows) < 6:
        raise ValueError(f"{path!r} holds fewer than 6 coordinate pairs.")
    first = rows[0]
    if first[0] > 1.5 and first[1] > 1.5:  # Lednicer: counts line
        nu, nl = int(first[0]), int(first[1])
        upper, lower = rows[1:1 + nu], rows[1 + nu:1 + nu + nl]
        pts = list(reversed(upper)) + (lower[1:] if lower and lower[0] == upper[0] else lower)
    else:
        pts = rows
    return normalise(pts)


def normalise(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Scale and shift so the leading edge (min x) is at 0 and the chord is 1;
    drop consecutive duplicates."""
    xmin = min(p[0] for p in pts)
    xmax = max(p[0] for p in pts)
    le_y = min(pts, key=lambda p: p[0])[1]
    c = xmax - xmin
    if c <= 0:
        raise ValueError("Airfoil has zero chord.")
    out = []
    for x, y in pts:
        q = ((x - xmin) / c, (y - le_y) / c)
        if not out or math.dist(out[-1], q) > 1e-9:
            out.append(q)
    return out


def place(pts, chord: float, twist_deg: float = 0.0, x0: float = 0.0, y0: float = 0.0,
          pivot: float = 0.25) -> list[tuple[float, float]]:
    """Scale a unit-chord section to `chord`, twist it nose-up by twist_deg about
    the point at `pivot` x chord, then move its leading edge to (x0, y0)."""
    a = math.radians(-twist_deg)  # nose up: LE up, TE down (flow along +x)
    ca, sa = math.cos(a), math.sin(a)
    px = pivot * chord
    out = []
    for x, y in pts:
        x, y = x * chord - px, y * chord
        out.append((x0 + px + x * ca - y * sa, y0 + x * sa + y * ca))
    return out


def area(pts) -> float:
    """Enclosed area (shoelace), for checking against SolidWorks."""
    s = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def max_thickness(pts) -> float:
    """Largest upper-minus-lower distance at the same x (fraction of chord)."""
    le = min(range(len(pts)), key=lambda i: pts[i][0])
    upper = sorted(pts[:le + 1])
    lower = sorted(pts[le:])

    def interp(curve, x):
        for (x1, y1), (x2, y2) in zip(curve, curve[1:]):
            if x1 <= x <= x2:
                return y1 if x2 == x1 else y1 + (y2 - y1) * (x - x1) / (x2 - x1)
        return None

    best = 0.0
    for x, yu in upper:
        yl = interp(lower, x)
        if yl is not None:
            best = max(best, yu - yl)
    return best
