"""Offline tide prediction from NOAA harmonic constants (stations/*.json).

h(t) = MSL + sum_i f_i * A_i * cos(V_i(t) + u_i(t) - kappa'_i)

V uses Schureman's astronomical arguments; f/u are Schureman nodal factors.
Pure standard library. Accuracy is typically within a few minutes / ~0.1 ft of
NOAA's published predictions for harmonic stations.
"""
import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

D, R = math.radians, math.degrees
STATIONS = Path(__file__).resolve().parent / "stations"

# Coefficients on (T, s, h, p, N, p1) + constant degrees, nodal type.
BASE = {
    "SA":   (0, 0, 1, 0, 0, 0, 0, "1"),
    "SSA":  (0, 0, 2, 0, 0, 0, 0, "1"),
    "MM":   (0, 1, 0, -1, 0, 0, 0, "Mm"),
    "MF":   (0, 2, 0, 0, 0, 0, 0, "Mf"),
    "2Q1":  (1, -4, 1, 2, 0, 0, 90, "O1"),
    "Q1":   (1, -3, 1, 1, 0, 0, 90, "O1"),
    "RHO":  (1, -3, 3, -1, 0, 0, 90, "O1"),
    "O1":   (1, -2, 1, 0, 0, 0, 90, "O1"),
    "M1":   (1, -1, 1, 1, 0, 0, -90, "M1"),
    "P1":   (1, 0, -1, 0, 0, 0, 90, "1"),
    "S1":   (1, 0, 0, 0, 0, 0, 0, "1"),
    "K1":   (1, 0, 1, 0, 0, 0, -90, "K1"),
    "J1":   (1, 1, 1, -1, 0, 0, -90, "J1"),
    "OO1":  (1, 2, 1, 0, 0, 0, -90, "OO1"),
    "2N2":  (2, -4, 2, 2, 0, 0, 0, "M2"),
    "MU2":  (2, -4, 4, 0, 0, 0, 0, "M2"),
    "N2":   (2, -3, 2, 1, 0, 0, 0, "M2"),
    "NU2":  (2, -3, 4, -1, 0, 0, 0, "M2"),
    "M2":   (2, -2, 2, 0, 0, 0, 0, "M2"),
    "LAM2": (2, -1, 0, 1, 0, 0, 180, "M2"),
    "L2":   (2, -1, 2, -1, 0, 0, 180, "L2"),
    "T2":   (2, 0, -1, 0, 0, 1, 0, "1"),
    "S2":   (2, 0, 0, 0, 0, 0, 0, "1"),
    "R2":   (2, 0, 1, 0, 0, -1, 180, "1"),
    "K2":   (2, 0, 2, 0, 0, 0, 0, "K2"),
    "M3":   (3, -3, 3, 0, 0, 0, 180, "M3"),
}
COMPOUND = {
    "MSF": {"S2": 1, "M2": -1}, "2SM2": {"S2": 2, "M2": -1},
    "MK3": {"M2": 1, "K1": 1}, "2MK3": {"M2": 2, "K1": -1},
    "M4": {"M2": 2}, "MN4": {"M2": 1, "N2": 1}, "MS4": {"M2": 1, "S2": 1},
    "M6": {"M2": 3}, "M8": {"M2": 4}, "S4": {"S2": 2}, "S6": {"S2": 3},
}
RATES = (15.0, 0.5490165, 0.0410686, 0.0046418, -0.0022064, 0.0000020)  # deg/hr


def astro(t):
    """Mean longitudes (deg) at UTC datetime t."""
    jd = (t - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400
    c = jd / 36525
    s = 218.3164477 + 481267.88123421 * c
    h = 280.46646 + 36000.76983 * c
    p = 83.3532465 + 4069.0137287 * c
    n = 125.04452 - 1934.136261 * c
    p1 = 282.93735 + 1.71946 * c
    ut = t.hour + t.minute / 60 + t.second / 3600
    T = 180 + 15 * ut
    return T, s, h, p, n, p1


def nodal(n, p):
    """Schureman node quantities -> dict of (f, u_deg) per nodal type."""
    w, i, N = D(23.4522944), D(5.1453964), D(n)
    I = math.acos(math.cos(i) * math.cos(w) - math.sin(i) * math.sin(w) * math.cos(N))
    e1 = math.atan(math.cos(0.5 * (w - i)) / math.cos(0.5 * (w + i)) * math.tan(0.5 * N)) - 0.5 * N
    e2 = math.atan(math.sin(0.5 * (w - i)) / math.sin(0.5 * (w + i)) * math.tan(0.5 * N)) - 0.5 * N
    xi, nu = -(e1 + e2), e1 - e2
    nup = math.atan2(math.sin(2 * I) * math.sin(nu), math.sin(2 * I) * math.cos(nu) + 0.3347)
    nupp = 0.5 * math.atan2(math.sin(I) ** 2 * math.sin(2 * nu), math.sin(I) ** 2 * math.cos(2 * nu) + 0.0727)
    sI, cI2 = math.sin(I), math.cos(I / 2)
    fM2 = cI2 ** 4 / 0.9154
    fO1 = sI * cI2 ** 2 / 0.3800
    P = D(p) - xi
    tan2 = math.tan(I / 2) ** 2
    invRa = math.sqrt(1 - 12 * tan2 * math.cos(2 * P) + 36 * tan2 ** 2)
    Rl = math.atan2(math.sin(2 * P), 1 / (6 * tan2) - math.cos(2 * P))
    return {
        "1": (1.0, 0.0),
        "Mm": ((2 / 3 - sI ** 2) / 0.5021, 0.0),
        "Mf": (sI ** 2 / 0.1578, R(-2 * xi)),
        "O1": (fO1, R(2 * xi - nu)),
        "M1": (fO1, R(xi - nu)),  # approximation; M1 is tiny
        "J1": (math.sin(2 * I) / 0.7214, R(-nu)),
        "OO1": (sI * math.sin(I / 2) ** 2 / 0.0164, R(-2 * xi - nu)),
        "K1": (math.sqrt(0.8965 * math.sin(2 * I) ** 2 + 0.6001 * math.sin(2 * I) * math.cos(nu) + 0.1006), R(-nup)),
        "M2": (fM2, R(2 * xi - 2 * nu)),
        "K2": (math.sqrt(19.0444 * sI ** 4 + 2.7702 * sI ** 2 * math.cos(2 * nu) + 0.0981), R(-2 * nupp)),
        "L2": (fM2 * invRa, R(2 * xi - 2 * nu - Rl)),
        "M3": (cI2 ** 6 / 0.8758, R(3 * xi - 3 * nu)),
    }


def _arg(name, ast, nod):
    """(V+u in degrees, f) for a constituent."""
    if name in BASE:
        *k, const, typ = BASE[name]
        v = sum(a * b for a, b in zip(k, ast)) + const
        f, u = nod[typ]
        return v + u, f
    vu, f = 0.0, 1.0
    for part, m in COMPOUND[name].items():
        pv, pf = _arg(part, ast, nod)
        vu += m * pv
        f *= pf ** abs(m)
    return vu, f


def speed(name):
    if name in BASE:
        return sum(a * b for a, b in zip(BASE[name][:6], RATES))
    return sum(m * speed(p) for p, m in COMPOUND[name].items())


class Station:
    def __init__(self, station_id):
        d = json.loads((STATIONS / f"{station_id}.json").read_text())
        self.name = d["name"]
        self.z0 = d["msl_above_mllw_ft"]
        self.cons = [c for c in d["constituents"] if c["name"].upper() in BASE or c["name"].upper() in COMPOUND]

    def height(self, t):
        """Tide height (ft above MLLW) at aware datetime t."""
        t = t.astimezone(timezone.utc)
        ast = astro(t)
        nod = nodal(ast[4], ast[3])
        h = self.z0
        for c in self.cons:
            vu, f = _arg(c["name"].upper(), ast, nod)
            h += f * c["amplitude"] * math.cos(D(vu - c["phase_GMT"]))
        return h

    def hilo(self, start, end, step_min=6):
        """List of (datetime, height, 'H'|'L') between aware datetimes."""
        out, t = [], start
        prev2 = prev1 = None
        while t <= end:
            h = self.height(t)
            if prev2 is not None:
                if prev1[1] > prev2[1] and prev1[1] >= h:
                    out.append((prev1[0], prev1[1], "H"))
                elif prev1[1] < prev2[1] and prev1[1] <= h:
                    out.append((prev1[0], prev1[1], "L"))
            prev2, prev1 = prev1, (t, h)
            t += timedelta(minutes=step_min)
        return out


def check_speeds(station_id):
    """Sanity check: our derived speeds vs NOAA's listed speeds."""
    d = json.loads((STATIONS / f"{station_id}.json").read_text())
    return [(c["name"], round(speed(c["name"].upper()) - c["speed"], 5))
            for c in d["constituents"] if abs(speed(c["name"].upper()) - c["speed"]) > 1e-4]
