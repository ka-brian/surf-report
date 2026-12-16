#!/usr/bin/env python3
"""Daily surf window report.

Pulls swell (Open-Meteo Marine), wind + sunrise/sunset (Open-Meteo), and tide
(computed offline from NOAA harmonic constants in stations/), scores each daylight
hour per spot against spots.json, prints/saves a summary, renders a PDF\n(render.py), and sends a macOS notification.

Usage: python3 surf_report.py [--days 2] [--no-notify] [--detail] [--no-pdf] [--open]
"""
import argparse
import json
import math
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
TZ = "America/Los_Angeles"


# ---------------------------------------------------------------- fetching
def get_json(url, params, timeout=25, tries=5):
    full = url + "?" + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": "surf-report/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            last = e
            if i < tries - 1:
                time.sleep((5, 15, 30, 60)[min(i, 3)])  # ride out Wi-Fi reconnecting after wake
    raise RuntimeError(f"fetch failed: {url} ({last})")


def fetch_marine(lat, lon, days, past_days=0):
    d = get_json("https://marine-api.open-meteo.com/v1/marine", {
        "latitude": lat, "longitude": lon, "timezone": TZ, "forecast_days": days,
        "past_days": past_days,
        "length_unit": "imperial",
        "hourly": ",".join([
            "swell_wave_height", "swell_wave_period", "swell_wave_peak_period", "swell_wave_direction",
            "secondary_swell_wave_height", "secondary_swell_wave_period",
            "secondary_swell_wave_direction", "sea_level_height_msl",
            "wind_wave_height", "wind_wave_period", "wind_wave_direction",
            "sea_surface_temperature",
        ]),
    })
    return d["hourly"]


def fetch_wind(lat, lon, days, past_days=0):
    d = get_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "timezone": TZ, "forecast_days": days,
        "past_days": past_days,
        "wind_speed_unit": "mph", "temperature_unit": "fahrenheit",
        "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m,"
                  "temperature_2m,cloud_cover,precipitation_probability,weather_code",
        "daily": "sunrise,sunset",
    })
    h = d["hourly"]
    try:
        h = _pick_wind_models(h, lat, lon, days, past_days)
    except Exception as e:  # noqa: BLE001  (keep Open-Meteo's default model)
        print(f"wind model blend unavailable, using default: {e}")
    return h, d["daily"]


# Same-day wind: HRRR-led (best short-range). Later days: average of three models,
# which scored better a day ahead against the Fort Point sensor and SF/HMB buoys.
TODAY_MODEL = "gfs_seamless"
BLEND_MODELS = ("gfs_seamless", "ecmwf_ifs025", "ncep_nbm_conus")
WIND_SOURCE = "wind: HRRR today, HRRR+ECMWF+NBM average after"


def _pick_wind_models(h, lat, lon, days, past_days=0):
    d = get_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "timezone": TZ, "forecast_days": days,
        "past_days": past_days,
        "wind_speed_unit": "mph", "models": ",".join(BLEND_MODELS),
        "hourly": "wind_speed_10m,wind_direction_10m,wind_gusts_10m",
    })["hourly"]
    idx = {t: i for i, t in enumerate(d["time"])}
    today = date.today().isoformat()
    out = {k: list(v) for k, v in h.items()}
    for j, t in enumerate(h["time"]):
        i = idx.get(t)
        if i is None:
            continue
        models = (TODAY_MODEL,) if t[:10] == today else BLEND_MODELS
        vals = [(d[f"wind_speed_10m_{m}"][i], d[f"wind_direction_10m_{m}"][i], d[f"wind_gusts_10m_{m}"][i])
                for m in models]
        vals = [v for v in vals if v[0] is not None and v[1] is not None]
        if not vals:
            continue
        out["wind_speed_10m"][j] = sum(v[0] for v in vals) / len(vals)
        u = sum(v[0] * math.sin(math.radians(v[1])) for v in vals)
        w = sum(v[0] * math.cos(math.radians(v[1])) for v in vals)
        out["wind_direction_10m"][j] = math.degrees(math.atan2(u, w)) % 360
        gusts = [v[2] for v in vals if v[2] is not None]
        if gusts:
            out["wind_gusts_10m"][j] = sum(gusts) / len(gusts)
    return out


def fetch_obs(station):
    """Latest NDBC wind reading -> (local datetime, mph, dir, gust mph or None), or None."""
    full = f"https://www.ndbc.noaa.gov/data/realtime2/{station}.txt"
    req = urllib.request.Request(full, headers={"User-Agent": "surf-report/0.1"})
    with urllib.request.urlopen(req, timeout=25) as r:
        rows = r.read().decode().splitlines()[2:]
    for ln in rows:
        f = ln.split()
        if len(f) > 7 and f[5] != "MM" and f[6] != "MM":
            t = datetime(*map(int, f[:5]), tzinfo=timezone.utc).astimezone(ZoneInfo(TZ)).replace(tzinfo=None)
            gust = float(f[7]) * 2.23694 if f[7] != "MM" else None
            return t, float(f[6]) * 2.23694, float(f[5]), gust
    return None


def make_tide_fn(spot):
    """Return f(naive local datetime) -> tide ft MLLW for this spot.
    Computed offline from NOAA harmonic constants; tide_time_offset_min shifts
    the reference station's curve (negative = tide happens earlier at the spot)."""
    from zoneinfo import ZoneInfo
    from tides import Station
    st, la = Station(spot["tide_station"]), ZoneInfo(TZ)
    off = timedelta(minutes=spot.get("tide_time_offset_min", 0))
    return lambda dt: st.height((dt - off).replace(tzinfo=la))


# ---------------------------------------------------------------- scoring
def in_arc(deg, arc):
    lo, hi = arc
    return lo <= deg <= hi if lo <= hi else (deg >= lo or deg <= hi)


def period_factor(p):
    # rough: longer period -> bigger breaking face relative to deep-water height
    return max(0.7, min(1.6, 0.4 + 0.07 * p))


def est_surf(h1, p1, h2, p2, exposure):
    parts = []
    for h, p in ((h1, p1), (h2, p2)):
        if h and p:
            parts.append((h * period_factor(p)) ** 2)
    return math.sqrt(sum(parts)) * exposure if parts else 0.0


def ang_diff(a, b):
    return abs((a - b + 180) % 360 - 180)


def wind_class(spot, wind_dir):
    """offshore / cross / onshore, by angle from the spot's offshore direction."""
    d = abs((wind_dir - spot["wind"]["offshore_from"] + 180) % 360 - 180)
    return "offshore" if d <= 45 else "cross" if d <= 135 else "onshore"


BUFFER = 0.10  # within 10% past a limit = "marginal" (workable, never ★) instead of a fail
STEP_MIN = 15  # scoring resolution
MIN_WINDOW_MIN = 45  # ignore windows shorter than this


def check_max(val, lim):
    return "pass" if val <= lim else "marginal" if val <= lim * (1 + BUFFER) else "fail"


def check_min(val, lim):
    return "pass" if val >= lim else "marginal" if val >= lim * (1 - BUFFER) else "fail"


def wind_check(spot, speed, wind_dir):
    """-> (class, 'good'|'ok'|'marginal'|'bad')"""
    w, c = spot["wind"], wind_class(spot, wind_dir)
    if speed < 5:
        return c, "good"
    if c == "offshore":
        good, lim = w["offshore_good_mph"], w["offshore_max_mph"]
    else:
        lim = w["cross_max_mph"] if c == "cross" else w["onshore_max_mph"]
        good = lim * 0.6
    if speed <= good:
        return c, "good"
    return c, {"pass": "ok", "marginal": "marginal", "fail": "bad"}[check_max(speed, lim)]


def short_limit(per, tide):
    """Biggest short-period surf that still works; a low tide raises it (low_tide_ft)."""
    if per.get("low_tide_ft") is not None and tide < per["low_tide_ft"]:
        return per["low_tide_max_ft"]
    return per["short_max_ft"]


def score_hour(spot, h):
    """Return (status, fails, misses). status in {'good','ok','no'}."""
    fails, misses = [], []
    t, sz = spot["tide"], spot["size"]

    r = check_max(h["tide"], t["max_ft"])
    if r == "fail":
        fails.append("tide")
    elif r == "marginal":
        misses.append("tide marginal")
    elif t.get("good_below_ft") is not None and h["tide"] > t["good_below_ft"]:
        misses.append("tide a bit high")
    if t.get("min_ft") is not None:
        r = check_min(h["tide"], t["min_ft"])
        if r == "fail":
            fails.append("tide low")
        elif r == "marginal":
            misses.append("tide marginal")
        elif t.get("good_above_ft") is not None and h["tide"] < t["good_above_ft"]:
            misses.append("tide a bit low")
    if t.get("prefer") == "falling" and not h["falling"]:
        misses.append("rising tide")
    elif t.get("prefer") == "rising" and h["falling"]:
        misses.append("falling tide")

    # size max is a hard limit (safety): no marginal buffer
    big = "pass" if h["surf"] <= sz["max_ft"] else "fail"
    for r, tag in ((check_min(h["surf"], sz["min_ft"]), "small"), (big, "big")):
        if r == "fail":
            fails.append(tag)
        elif r == "marginal":
            misses.append(f"{tag} (marginal)")
    if sz.get("good_max_ft") and sz["good_max_ft"] < h["surf"] <= sz["max_ft"]:
        misses.append("on the big side")

    per = spot.get("period")
    if per and h["swell_p"] and h["swell_p"] < per["short_below_s"]:
        r = check_max(h["surf"], short_limit(per, h["tide"]))
        if r == "fail":
            fails.append("chaotic")
        elif r == "marginal":
            misses.append("short period, chaotic (marginal)")
        else:
            misses.append("short period")

    wclass, wverdict = wind_check(spot, h["wind"], h["wind_dir"])
    h["wind_class"] = wclass
    if wverdict == "bad":
        fails.append("wind")
    elif wverdict == "marginal":
        misses.append(f"{wclass} wind marginal")
    elif wverdict == "ok":
        misses.append(f"{wclass} wind")
    w, g = spot["wind"], h.get("gust") or 0
    if g >= w.get("gust_soft_mph", 99) or g - h["wind"] >= w.get("gust_spread_mph", 99):
        misses.append("gusty")

    pref = spot.get("swell_dir_preferred")
    if pref and not any(in_arc(sw["dir"], pref) and sw["h"] >= spot.get("swell_dir_min_ft", 2)
                        for sw in h["swells"]):
        misses.append("no swell from the preferred direction")

    mx = spot.get("mixed_swell")
    sws = sorted(h["swells"], key=lambda sw: -sw["h"])
    if mx and len(sws) >= 2:
        a, b = sws[0], sws[1]
        if (b["h"] >= mx["min_ft"] and b["h"] >= a["h"] * mx["min_ratio"]
                and ang_diff(a["dir"], b["dir"]) > mx["min_angle"]):
            misses.append("mixed swell")

    jb = spot.get("jumble")
    if jb and h["swell_p"] and h["swell_p"] >= jb["short_below_s"]:
        # short-period energy riding on a longer main swell, whatever its direction
        short = [sw["h"] for sw in h["swells"][1:] if sw["p"] < jb["short_below_s"]]
        ww = h.get("wind_wave") or {}
        if ww.get("height") and ww.get("period") and ww["period"] < jb["short_below_s"]:
            short.append(ww["height"])
        sh = max(short, default=0)
        if sh >= jb["min_ft"] and sh >= h["swell_h"] * jb["min_ratio"]:
            if sh >= h["swell_h"] * jb["max_ratio"]:
                fails.append("jumbly")
            else:
                misses.append("jumbly")

    # the buffer forgives one borderline condition, not several at once
    if sum("marginal" in m for m in misses) >= 2:
        fails.append("several marginal")
    if fails:
        return "no", fails, misses
    return ("good" if not misses else "ok"), fails, misses


def build_hours(spot, days, past_days=0):
    """Records every STEP_MIN minutes for the forecast range. Daylight ones get a status.
    past_days > 0 also covers earlier days (the surf log uses this to look up a session)."""
    m = fetch_marine(*spot["marine_point"], days, past_days)
    wh, daily = fetch_wind(*spot["wind_point"], days, past_days)

    tide_src = "NOAA harmonic constants (computed locally)"
    try:
        tide_fn = make_tide_fn(spot)
        tide_fn(datetime.now())
    except Exception:  # noqa: BLE001
        tide_src = "Open-Meteo model (station file missing; tides may be off ~1ft)"
        off = spot["msl_above_mllw_ft"]
        om = {datetime.fromisoformat(t): v + off
              for t, v in zip(m["time"], m["sea_level_height_msl"]) if v is not None}

        def tide_fn(dt):
            a = dt.replace(minute=0, second=0, microsecond=0)
            b = a + timedelta(hours=1)
            va, vb = om.get(a), om.get(b, om.get(a))
            return va + (vb - va) * dt.minute / 60

    wx = {t: i for i, t in enumerate(wh["time"])}
    sun = {sr[:10]: (datetime.fromisoformat(sr), datetime.fromisoformat(ss))
           for sr, ss in zip(daily["sunrise"], daily["sunset"])}

    # hourly source values, interpolated to STEP_MIN steps
    mi = {datetime.fromisoformat(t): i for i, t in enumerate(m["time"])
          if m["swell_wave_height"][i] is not None}
    wi = {datetime.fromisoformat(t): j for j, t in enumerate(wh["time"])}

    def lerp(a, b, f):
        return a + (b - a) * f if a is not None and b is not None else a

    def alerp(a, b, f):  # angles, shortest way round
        if a is None or b is None:
            return a
        return (a + ((b - a + 180) % 360 - 180) * f) % 360

    hours = []
    for hr in sorted(set(mi) & set(wi)):
        nxt = hr + timedelta(hours=1)
        i, j = mi[hr], wi[hr]
        i2, j2 = mi.get(nxt, i), wi.get(nxt, j)
        sr, ss = sun[hr.date().isoformat()]
        for k in range(0, 60, STEP_MIN):
            f, t = k / 60, hr + timedelta(minutes=k)
            sw = {key: lerp(m[key][i], m[key][i2], f) for key in (
                "swell_wave_height", "swell_wave_period",
                "secondary_swell_wave_height", "secondary_swell_wave_period")}
            # Rules and labels use the main swell's PEAK period, the number Surfline and the
            # buoys show; Open-Meteo's swell_wave_period is a mean that runs ~3s shorter
            # (2026-12-13 8am: 8s here vs 11-12s at the SF buoy; 2026-12-16: 10s vs Surfline 13s).
            # The surf estimate keeps the mean period, since every exposure was calibrated on it.
            pk = m.get("swell_wave_peak_period")
            peak = lerp(pk[i], pk[i2], f) if pk else None
            main_p = peak or sw["swell_wave_period"]
            swells = []
            for pre in ("", "secondary_"):
                sh, sp_ = (lerp(m[f"{pre}swell_wave_{k}"][i], m[f"{pre}swell_wave_{k}"][i2], f)
                           for k in ("height", "period"))
                sd = alerp(m[f"{pre}swell_wave_direction"][i], m[f"{pre}swell_wave_direction"][i2], f)
                if sh and sp_ and sd is not None:
                    swells.append({"h": sh, "p": main_p if pre == "" else sp_, "dir": sd})
            ww = {k: lerp(m[f"wind_wave_{k}"][i], m[f"wind_wave_{k}"][i2], f) for k in ("height", "period")}
            ww["dir"] = alerp(m["wind_wave_direction"][i], m["wind_wave_direction"][i2], f)
            tide = tide_fn(t)
            h = {
                "swells": swells, "wind_wave": ww,
                "time": t, "tide": tide, "falling": tide_fn(t + timedelta(minutes=15)) < tide,
                "surf": est_surf(sw["swell_wave_height"], sw["swell_wave_period"],
                                 sw["secondary_swell_wave_height"], sw["secondary_swell_wave_period"],
                                 spot["size"]["exposure"]),
                "swell_h": sw["swell_wave_height"], "swell_p": main_p,
                "swell_dir": alerp(m["swell_wave_direction"][i], m["swell_wave_direction"][i2], f) or 0,
                "wind": lerp(wh["wind_speed_10m"][j], wh["wind_speed_10m"][j2], f),
                "wind_dir": alerp(wh["wind_direction_10m"][j], wh["wind_direction_10m"][j2], f),
                "gust": lerp(wh["wind_gusts_10m"][j], wh["wind_gusts_10m"][j2], f),
                "water_f": (m["sea_surface_temperature"][i] * 9 / 5 + 32
                            if m.get("sea_surface_temperature") and m["sea_surface_temperature"][i] is not None else None),
                "temp": wh["temperature_2m"][j], "cloud": wh["cloud_cover"][j],
                "rain": wh["precipitation_probability"][j], "wcode": wh["weather_code"][j],
                # surfable: first light (~45 min before sunrise) until sunset
                "daylight": sr - timedelta(minutes=45) <= t < ss,
            }
            h["status"], h["fails"], h["misses"] = score_hour(spot, h) if h["daylight"] else ("dark", [], [])
            hours.append(h)
    return {"hours": hours, "tide_src": tide_src, "sun": sun, "tide_fn": tide_fn}


# ---------------------------------------------------------------- summarizing
def fmt_hr(dt):
    h = dt.hour % 12 or 12
    mm = f":{dt.minute:02d}" if dt.minute else ""
    return f"{h}{mm}{'a' if dt.hour < 12 else 'p'}"


def windows(hours):
    out, cur = [], []
    for h in hours:
        if h["status"] != "no":
            cur.append(h)
        elif cur:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [w for w in out if len(w) * STEP_MIN >= MIN_WINDOW_MIN]


def rng(vals):
    lo, hi = round(min(vals)), round(max(vals))
    return f"{lo}" if lo == hi else f"{lo}-{hi}"


def compass(deg):
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) // 45) % 8]


def window_facts(w):
    """Numbers for one window, shared by the page text and the group text."""
    end = w[-1]["time"] + timedelta(minutes=STEP_MIN)
    tides = [h["tide"] for h in w]
    return {
        "span": f"{fmt_hr(w[0]['time'])}–{fmt_hr(end)}",
        "star": sum(h["status"] == "good" for h in w) >= len(w) / 2,
        "size": rng([h["surf"] for h in w]),
        "tide": f"{tides[0]:.1f}→{tides[-1]:.1f}",
        "jumbly": sum("jumbly" in h["misses"] for h in w) >= len(w) / 2,
        "h0": w[0],
    }


def describe_day(spot, hours):
    wins = windows(hours)
    if wins:
        parts = []
        for w in wins:
            f = window_facts(w)
            h0 = f["h0"]
            parts.append(
                f"{f['span']}{' ★' if f['star'] else ''} "
                f"(~{f['size']}ft, {h0['swell_p']:.0f}s {compass(h0['swell_dir'])}{', jumbly' if f['jumbly'] else ''}, "
                f"tide {f['tide']}ft, wind {h0['wind']:.0f}mph {h0['wind_class']})")
        return True, "; ".join(parts)

    # no window: explain the main blocker
    if all("tide low" in h["fails"] for h in hours):
        hi = max(hours, key=lambda h: h["tide"])
        return False, (f"tide never gets above {spot['tide']['min_ft']}ft in daylight "
                       f"(highest {hi['tide']:.1f}ft at {fmt_hr(hi['time'])})")
    if all("tide" in h["fails"] for h in hours):
        lo = min(hours, key=lambda h: h["tide"])
        return False, (f"tide never drops below {spot['tide']['max_ft']}ft in daylight "
                       f"(lowest {lo['tide']:.1f}ft at {fmt_hr(lo['time'])})")
    sizes = [h["surf"] for h in hours]
    if all("big" in h["fails"] for h in hours):
        return False, f"too big (est {rng(sizes)}ft)"
    if all("small" in h["fails"] for h in hours):
        return False, f"too small (est {max(sizes):.1f}ft max)"
    if all("chaotic" in h["fails"] or "big" in h["fails"] for h in hours) and any("chaotic" in h["fails"] for h in hours):
        per = spot["period"]
        return False, (f"too big for the short period (est {rng(sizes)}ft at "
                       f"{min(h['swell_p'] for h in hours):.0f}-{max(h['swell_p'] for h in hours):.0f}s, "
                       f"limit {per['short_max_ft']}ft under {per['short_below_s']}s"
                       + (f", {per['low_tide_max_ft']}ft below a {per['low_tide_ft']}ft tide" if per.get("low_tide_ft") is not None else "")
                       + ")")
    if all("wind" in h["fails"] for h in hours):
        return False, f"blown out all day ({min(h['wind'] for h in hours):.0f}+ mph)"
    return False, blocker_timeline(hours)


BLOCKER_ORDER = ["tide", "tide low", "chaotic", "big", "small", "wind", "jumbly", "several marginal"]


def blocker_timeline(hours):
    """e.g. 'tide too high (5.9-4.6ft) until 8:45a, then too windy (14-21mph onshore/cross)'"""
    def main(h):
        return next((b for b in BLOCKER_ORDER if b in h["fails"]), "ok")

    segs = []
    for h in hours:
        b = main(h)
        if segs and segs[-1][0] == b:
            segs[-1][1].append(h)
        else:
            segs.append((b, [h]))
    # fold very short segments (<45 min) into their neighbour to keep it readable
    merged = []
    for b, hs in segs:
        if merged and len(hs) * STEP_MIN < 45:
            merged[-1][1].extend(hs)
        else:
            merged.append((b, list(hs)))

    def describe(b, hs):
        if b == "tide":
            return f"tide too high ({max(h['tide'] for h in hs):.1f}-{min(h['tide'] for h in hs):.1f}ft)"
        if b == "tide low":
            return f"tide too low ({rng([h['tide'] for h in hs])}ft)"
        if b == "wind":
            classes = "/".join(sorted({h["wind_class"] for h in hs}))
            return f"too windy ({rng([h['wind'] for h in hs])}mph {classes})"
        if b == "chaotic":
            return f"too big for the short period (~{rng([h['surf'] for h in hs])}ft, {rng([h['swell_p'] for h in hs])}s)"
        if b == "big":
            return f"too big (~{rng([h['surf'] for h in hs])}ft)"
        if b == "small":
            return f"too small (~{max(h['surf'] for h in hs):.1f}ft)"
        if b == "jumbly":
            return "too jumbly (short-period swell as big as the main swell)"
        if b == "several marginal":
            return "several conditions borderline"
        return "workable, but too briefly"

    parts = []
    for k, (b, hs) in enumerate(merged):
        txt = describe(b, hs)
        if len(merged) > 1:
            if k == 0:
                txt += f" until {fmt_hr(hs[-1]['time'] + timedelta(minutes=STEP_MIN))}"
            else:
                txt = "then " + txt
        parts.append(txt)
    return ", ".join(parts)


# ---------------------------------------------------------------- crowds
def _nth_weekday(y, m, wd, n):  # n-th weekday (Mon=0) of a month; n=-1 for the last
    if n > 0:
        d = date(y, m, 1)
        return d + timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
    d = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - wd) % 7)


def holidays(y):
    """US federal holidays (observed dates) plus the day after Thanksgiving."""
    def observed(d):
        return d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d
    thanks = _nth_weekday(y, 11, 3, 4)
    days = {
        observed(date(y, 1, 1)): "New Year's Day",
        _nth_weekday(y, 1, 0, 3): "MLK Day",
        _nth_weekday(y, 2, 0, 3): "Presidents' Day",
        _nth_weekday(y, 5, 0, -1): "Memorial Day",
        observed(date(y, 6, 19)): "Juneteenth",
        observed(date(y, 7, 4)): "Independence Day",
        _nth_weekday(y, 9, 0, 1): "Labor Day",
        _nth_weekday(y, 10, 0, 2): "Columbus Day",
        observed(date(y, 11, 11)): "Veterans Day",
        thanks: "Thanksgiving",
        thanks + timedelta(days=1): "day after Thanksgiving",
        observed(date(y, 12, 25)): "Christmas",
    }
    nxt = observed(date(y + 1, 1, 1))  # Jan 1 on a Saturday is observed on Dec 31
    if nxt.year == y:
        days[nxt] = "New Year's Day"
    return days


CROWD = ("low", "medium", "high")


CROWD_SIZE_FT = (3, 6)  # surf in this range draws the most people; bigger thins them out


def crowd_level(d, good_in_area, spots_in_area, surf_ft=None, magnet=False):
    """One point for a weekend or holiday, one for being the only spot in its area with a
    window (two for a crowd_magnet spot, which everyone heads to when it's the only one
    working), one for fun-size surf (3-6ft). Surf over 6ft takes a point off."""
    pts = int(d.weekday() >= 5 or d in holidays(d.year))
    if good_in_area == 1 and spots_in_area > 1:
        pts += 2 if magnet else 1
    if surf_ft is not None:
        lo, hi = CROWD_SIZE_FT
        if surf_ft > hi:
            pts -= 1
        elif surf_ft >= lo:
            pts += 1
    return CROWD[max(0, min(pts, len(CROWD) - 1))]


def window_surf(hours):
    """Average estimated surf over a day's windows, or None if it has none."""
    hs = [h for w in windows([h for h in hours if h["daylight"]]) for h in w]
    return sum(h["surf"] for h in hs) / len(hs) if hs else None


def add_crowds(cfg, per_day, pdf_days):
    """Append ' · crowd <level>' to each day's windows (text + page). Never removes a window."""
    area = {sp["name"]: sp.get("area", sp["id"]) for sp in cfg["spots"]}
    magnet = {sp["name"]: sp.get("crowd_magnet", False) for sp in cfg["spots"]}
    size = {}
    for a in area.values():
        size[a] = size.get(a, 0) + 1
    for d, entries in per_day.items():
        good = {}
        for name, ok, _ in entries:
            if ok:
                good[area[name]] = good.get(area[name], 0) + 1
        surf = {sp["name"]: window_surf(hs) for sp, hs, ok, *_ in pdf_days.get(d, []) if ok}
        tags = {name: crowd_level(d, good[area[name]], size[area[name]], surf.get(name), magnet[name])
                for name, ok, _ in entries if ok}
        per_day[d] = [(n, ok, f"{t} · crowd {tags[n]}" if ok else t) for n, ok, t in entries]
        if d in pdf_days:
            pdf_days[d] = [(sp, hs, ok, f"{t} · crowd {tags[sp['name']]}" if ok else t, data)
                           for sp, hs, ok, t, data in pdf_days[d]]


def text_windows(hours):
    """Group-text form of a day's windows, one per line: '3:45p–5p · ~2ft · tide 3.0→1.6 · wind 8 onshore'.
    The swell is left out because the area line above it already gives it."""
    out = []
    for w in windows(hours):
        f = window_facts(w)
        h0 = f["h0"]
        out.append(
            f"{f['span']}{' ★' if f['star'] else ''} · ~{f['size']}ft · tide {f['tide']} · "
            f"wind {h0['wind']:.0f} {h0['wind_class']}{' · jumbly' if f['jumbly'] else ''}")
    return out


def swell_line(hours):
    """The main swells at mid-day, e.g. '6ft 8s WNW + 1ft 15s S'."""
    from render import compass16
    hs = [h for h in hours if h["daylight"]] or hours
    h = hs[len(hs) // 2]
    sws = sorted(h["swells"], key=lambda sw: -sw["h"])
    out = [f"{sw['h']:.0f}ft {sw['p']:.0f}s {compass16(sw['dir'])}" for sw in sws if round(sw["h"]) >= 1]
    return " + ".join(out[:2]) or "flat"


def window_score(w):
    """Hours in a window, with ★ hours counting double. Used to rank spots and pick a best bet."""
    return sum(2 if h["status"] == "good" else 1 for h in w) * STEP_MIN / 60


def best_window(hours):
    """(score of the whole day, best single window or None) from a day's hours."""
    wins = windows([h for h in hours if h["daylight"]])
    if not wins:
        return 0, None
    return sum(window_score(w) for w in wins), max(wins, key=window_score)


SESSION_H = 3  # a window longer than this doesn't make a better session


def rank_value(spot, hours, crowd=None):
    """How good a trip this spot is today, in hours of workable surf (★ hours count double).
    Only the best SESSION_H hours of the best window count. Every hour of round-trip driving
    (drive_min in spots.json, one way) takes an hour off, rank_bonus adds the spot's own
    edge, and a high crowd takes half an hour off. Spots with no window rank below 0."""
    _, w = best_window(hours)
    if not w:
        return -99 - spot.get("drive_min", 0) / 60
    best = sorted(w, key=lambda h: h["status"] != "good")[:SESSION_H * 60 // STEP_MIN]
    value = window_score(best)  # the best SESSION_H hours of the window
    value -= 2 * spot.get("drive_min", 0) / 60
    value += spot.get("rank_bonus", 0)
    if crowd == "high":
        value -= 0.5
    return value


WATER_SEP = " · ⚠ "


def water_notes(cfg, days, n_days):
    """{day: {spot name: note}} for spots with water_quality set, from the rain rule in
    water_quality.py. Never removes a window; a failed fetch just skips the check."""
    import water_quality
    out = {}
    for sp in cfg["spots"]:
        if not sp.get("water_quality"):
            continue
        try:
            rain = water_quality.fetch_rain(*sp["wind_point"], n_days, get_json, TZ)
        except Exception as e:  # noqa: BLE001
            print(f"rain for water quality unavailable at {sp['name']}: {e}")
            continue
        for d, note in water_quality.day_notes(rain, days).items():
            out.setdefault(d, {})[sp["name"]] = note
    return out


def add_water(pdf_days, water):
    """Append the water note to each affected spot's verdict on the page."""
    for d, notes in water.items():
        if d in pdf_days:
            pdf_days[d] = [(sp, hs, ok, f"{t}{WATER_SEP}water poor ({notes[sp['name']]})" if sp["name"] in notes else t, data)
                           for sp, hs, ok, t, data in pdf_days[d]]


def gear_pick(spot, hours):
    """(board, wetsuit) for a spot's day from gear.py, or (None, wetsuit) with no window."""
    import gear
    wins = windows([h for h in hours if h["daylight"]])
    temps = [h["water_f"] for h in hours if h["daylight"] and h.get("water_f") is not None]
    suit = gear.wetsuit(sum(temps) / len(temps) if temps else None)
    if not wins:
        return None, suit
    hs = [h for w in wins for h in w]
    clean = (sum(h["status"] == "good" or h.get("wind_class") == "offshore" for h in hs) >= len(hs) / 2
             and sum("jumbly" in h["misses"] for h in hs) < len(hs) / 2)
    return gear.board(sum(h["surf"] for h in hs) / len(hs), clean, spot.get("point", False)), suit


def water_temp(hours):
    temps = [h["water_f"] for h in hours if h["daylight"] and h.get("water_f") is not None]
    return round(sum(temps) / len(temps)) if temps else None


def high_tide_spans(spot, hours):
    """For a busy spot (busy.high_tide_ft), the parts of its windows at or above that tide:
    fewer people surf it then, and a mid-length makes it fun. Returns span strings."""
    thr = (spot.get("busy") or {}).get("high_tide_ft")
    if thr is None:
        return []
    hs = [dict(h, status=h["status"] if h["tide"] >= thr else "no") for h in hours if h["daylight"]]
    return [window_facts(w)["span"] for w in windows(hs)]


def wind_word(hs):
    """'offshore', 'cross 11mph' or 'offshore→cross' for a run of hours (several spots' hours
    may overlap). One word when two thirds of the time agree. The speed shows from 10mph up,
    where it starts to matter."""
    by_time = {}
    for h in hs:
        by_time.setdefault(h["time"], []).append(h["wind_class"])
    slots = [max(set(c), key=c.count) for _, c in sorted(by_time.items())]
    common = max(set(slots), key=slots.count)
    if slots.count(common) >= len(slots) * 2 / 3:
        word = common
    else:
        word = slots[0] if slots[0] == slots[-1] else f"{slots[0]}→{slots[-1]}"
    mph = sum(h["wind"] for h in hs) / len(hs)
    return f"{word} {mph:.0f}mph" if mph >= 10 else word


def conditions(hs):
    """'~5ft · offshore' (+ ' · jumbly') for a set of window hours."""
    out = f"~{rng([h['surf'] for h in hs])}ft · {wind_word(hs)}"
    if sum("jumbly" in h["misses"] for h in hs) >= len(hs) / 2:
        out += " · jumbly"
    return out


def span_of(hs):
    end = max(h["time"] for h in hs) + timedelta(minutes=STEP_MIN)
    star = " ★" if sum(h["status"] == "good" for h in hs) >= len(hs) / 2 else ""
    return f"{fmt_hr(min(h['time'] for h in hs))}–{fmt_hr(end)}{star}"


def cluster_windows(spot_wins, min_overlap=0.5, max_size_gap_ft=2):
    """Group windows from different spots that mostly overlap, so spots sharing a time slot
    share one line. spot_wins: [(name, window)] -> [[(name, window), ...]], earliest first.
    Two windows join when they overlap by at least min_overlap of the shorter one and their
    average surf is within max_size_gap_ft (so a 2ft Fort Point doesn't share a line with
    7ft Ocean Beach)."""
    def bounds(w):
        return w[0]["time"], w[-1]["time"] + timedelta(minutes=STEP_MIN)

    def avg(w):
        return sum(h["surf"] for h in w) / len(w)

    clusters = []  # [start, end, members]
    for name, w in sorted(spot_wins, key=lambda nw: (bounds(nw[1])[0], -len(nw[1]))):
        a, b = bounds(w)
        for c in clusters:
            ov = (min(b, c[1]) - max(a, c[0])).total_seconds()
            size_ok = abs(avg(w) - avg([h for _, cw in c[2] for h in cw])) <= max_size_gap_ft
            if size_ok and ov >= min_overlap * min((b - a).total_seconds(), (c[1] - c[0]).total_seconds()):
                c[0], c[1] = min(a, c[0]), max(b, c[1])
                c[2].append((name, w))
                break
        else:
            clusters.append([a, b, [(name, w)]])
    return [c[2] for c in sorted(clusters, key=lambda c: c[0])]


def join_or(names):
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


def pick_best(cfg, entries, wet=None):
    """(entry, best window) for the best bet, or (None, None). Spots in backup_areas (Santa
    Cruz, a long drive) only count when nothing else has a window; spots with a water
    warning only win when nothing else works."""
    wet = wet or {}
    backup = set(cfg.get("backup_areas", []))
    working = [e for e in entries if e[2]]
    near = [e for e in working if e[0].get("area") not in backup]
    pool = near or working
    if not pool:
        return None, None
    top = max(pool, key=lambda e: (e[0]["name"] not in wet, text_rank(e)))
    return top, best_window(top[1])[1]


def text_rank(e):
    """Sort key for the text: rank_value, then the share of clean hours (★ or offshore, not
    jumbly) in the windows, so a clean spot wins a tie."""
    hs = [h for w in windows([h for h in e[1] if h["daylight"]]) for h in w]
    clean = sum((h["status"] == "good" or h.get("wind_class") == "offshore") and "jumbly" not in h["misses"]
                for h in hs) / len(hs) if hs else 0
    return rank_value(e[0], e[1], crowd_of(e[3])), clean


def crowd_of(text):
    return text.split(WATER_SEP)[0].partition(" · crowd ")[2] or None


def text_message(cfg, pdf_days, per_day, today, url="", water=None):
    """Group-text version, kept short:

    🏄 Surf · Tue Dec 15                         <- the phone Shortcut checks this date
    Best bet: Kelly's 11:15a–5p · ~6ft · cross 11mph · jumbly

    🌉 SF · 4ft 11s WNW + 3ft 8s WNW · 61°F, 4/3 Matuse · 6'3 Cole
    • 6:45a–8:30a: Kelly's or VFW · ~5ft · offshore
    • 11:15a–5p: Kelly's, COB (quiet) or VFW · ~6-7ft · cross 11mph · jumbly
    Bolinas 6:45a–5p · ~2-3ft · offshore · groveler
    Skip: Fort Point

    🌲 Santa Cruz: Lane 6:30a–3:45p · ~4-5ft · offshore · 5'11 fish

    Tomorrow: Kelly's or VFW 4:15p–5p · ~5ft · cross

    In the main area, windows from different spots that share a time slot go on one line
    (cluster_windows), spots best first (rank_value); a spot whose windows cover less of the
    slot than most shows its own times. one_line spots (Bolinas) and backup_areas (Santa
    Cruz, best spot only) get one line each. Crowd only shows as '(quiet)' on a spot that is
    quieter than the others in its slot. water is {day: {spot name: note}} from
    water_quality."""
    water = water or {}
    short = {sp["name"]: sp.get("short", sp["name"]) for sp in cfg["spots"]}
    labels = cfg.get("areas", {})
    backup = set(cfg.get("backup_areas", []))
    todays = pdf_days.get(today, [])
    wet_today = water.get(today, {})

    def daylight(hs):
        return [h for h in hs if h["daylight"]]

    lines = [f"🏄 Surf · {today:%a %b %-d}"]
    top, top_w = pick_best(cfg, todays, wet_today)
    if top:
        wet = " ⚠ water" if top[0]["name"] in wet_today else ""
        lines.append(f"Best bet: {short[top[0]['name']]} {span_of(top_w)} · {conditions(top_w)}{wet}")
    else:
        lines.append("Best bet: nothing workable today")

    groups = {}  # area -> entries, in spots.json order
    for e in todays:
        groups.setdefault(e[0].get("area") or e[0]["name"], []).append(e)

    for area, entries in groups.items():
        entries = sorted(entries, key=text_rank, reverse=True)
        working = [e for e in entries if e[2]]
        label = labels.get(area, area)

        if area in backup:  # one line: the best spot there, if any
            if not working:
                continue
            e = working[0]
            w = best_window(e[1])[1]
            line = f"{label}: {short[e[0]['name']]} {span_of(w)} · {conditions(w)} · {gear_pick(e[0], e[1])[0]}"
            if top is e:  # going there today: the details that matter on the day
                suit = gear_pick(e[0], e[1])[1]
                quiet = high_tide_spans(e[0], e[1]) if crowd_of(e[3]) != "low" else []
                line += (f" · {suit}" if suit else "") + (f" · quieter {', '.join(quiet)} (high tide)" if quiet else "")
            lines += ["", line]
            continue

        main = [e for e in working if not e[0].get("one_line")]
        head = [label, swell_line(entries[0][1])]
        wt = water_temp(entries[0][1])
        if wt is not None:
            head.append(f"{wt}°F, {gear_pick(entries[0][0], entries[0][1])[1]}")
        if main:
            head.append(gear_pick(main[0][0], main[0][1])[0])
        lines += ["", " · ".join(head)]

        wq = [e[0]["name"] for e in entries if e[0]["name"] in wet_today]
        if wq:
            lines.append(f"⚠ Water poor at {', '.join(short[n] for n in wq)} ({wet_today[wq[0]]})")

        order = {e[0]["name"]: i for i, e in enumerate(main)}
        crowd = {e[0]["name"]: crowd_of(e[3]) for e in main}
        hours = {e[0]["name"]: daylight(e[1]) for e in main}
        spot_wins = [(e[0]["name"], w) for e in main for w in windows(hours[e[0]["name"]])]
        for members in cluster_windows(spot_wins):
            hs = [h for _, w in members for h in w]
            slot = len({h["time"] for h in hs})
            names = []
            for name in sorted({n for n, _ in members}, key=order.get):
                mine = [w for n, w in members if n == name]
                extra = []
                if sum(len(w) for w in mine) < 0.8 * slot:  # only part of the slot: give its times
                    extra += [span_of(w).replace(" ★", "") for w in mine]
                levels = [CROWD.index(crowd[n]) for n, _ in members if crowd.get(n) in CROWD]
                if crowd.get(name) == "low" and levels and max(levels) > 0:
                    extra.append("quiet")
                names.append(short[name] + (f" ({', '.join(extra)})" if extra else ""))
            lines.append(f"• {span_of(hs)}: {join_or(names)} · {conditions(hs)}")

        for e in working:
            if e[0].get("one_line"):
                w = best_window(e[1])[1]
                lines.append(f"{short[e[0]['name']]} {span_of(w)} · {conditions(w)} · {gear_pick(e[0], e[1])[0]}")

        skip = [short[e[0]["name"]] for e in entries if not e[2] and not e[0].get("text_only_if_window")]
        if not working:
            lines.append("Nothing workable")
        if skip:
            lines.append(f"Skip: {', '.join(skip)}")

    shown = {e[0]["name"] for e in todays}
    failed = [name for name, ok, text in per_day.get(today, []) if name not in shown]
    if failed:
        lines += ["", f"No forecast: {', '.join(failed)}"]

    tmrw = today + timedelta(days=1)
    if tmrw in pdf_days:
        wet = water.get(tmrw, {})
        e, w = pick_best(cfg, pdf_days[tmrw], wet)
        if e:
            a, b = w[0]["time"], w[-1]["time"]
            others = []  # same area, a window over much the same slot
            for o in sorted(pdf_days[tmrw], key=text_rank, reverse=True):
                if o is e or not o[2] or o[0].get("area") != e[0].get("area") or o[0].get("one_line"):
                    continue
                for ow in windows(daylight(o[1])):
                    ov = len([h for h in ow if a <= h["time"] <= b])
                    if ov >= 0.5 * max(len(ow), len(w)):
                        others.append(short[o[0]["name"]])
                        break
            names = join_or([short[e[0]["name"]]] + others)
            lines += ["", f"Tomorrow: {names} {span_of(w)} · {conditions(w)}{' ⚠ water' if e[0]['name'] in wet else ''}"]
        else:
            lines += ["", "Tomorrow: nothing workable"]
    if url:
        lines += ["", f"Charts: {url}"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--detail", action="store_true", help="print hour-by-hour table")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--open", action="store_true", help="open the PDF when done")
    ap.add_argument("--site", metavar="DIR", help="also write the web page + summary.txt here")
    ap.add_argument("--site-url", default="", help="public URL of the web page, put in summary.txt")
    args = ap.parse_args()

    cfg = json.loads((HERE / "spots.json").read_text())
    today = date.today()
    per_day = {}   # day -> list of (spot name, has_window, text)
    tide_srcs, detail = set(), []

    pdf_days = {}  # day -> list of (spot, day_hours, verdict_ok, verdict_text, data)
    for spot in cfg["spots"]:
        try:
            data = build_hours(spot, args.days)
        except Exception as e:  # noqa: BLE001
            for d in range(args.days):
                per_day.setdefault(today + timedelta(days=d), []).append(
                    (spot["name"], False, f"forecast unavailable ({e})"))
            continue
        tide_srcs.add(data["tide_src"])
        by_day = {}
        for h in data["hours"]:
            by_day.setdefault(h["time"].date(), []).append(h)
        for d, all_hs in sorted(by_day.items()):
            hs = [h for h in all_hs if h["daylight"]]
            if not hs:
                continue
            ok, text = describe_day(spot, hs)
            per_day.setdefault(d, []).append((spot["name"], ok, text))
            pdf_days.setdefault(d, []).append((spot, all_hs, ok, text, data))
            if args.detail:
                detail.append(f"\n{spot['name']} {d:%a %b %-d}")
                for h in hs:
                    if h["time"].minute:
                        continue
                    detail.append(
                        f"  {fmt_hr(h['time']):>4} {h['status']:<4} surf~{h['surf']:.1f} "
                        f"swell {h['swell_h']:.1f}ft@{h['swell_p']:.0f}s {h['swell_dir']:.0f}° "
                        f"tide {h['tide']:.1f}{'↓' if h['falling'] else '↑'} "
                        f"wind {h['wind']:.0f}mph {h['wind_dir']:.0f}° {wind_class(spot, h['wind_dir'])} "
                        f"{','.join(h['fails'] + h['misses'])}")

    add_crowds(cfg, per_day, pdf_days)
    water = water_notes(cfg, sorted(pdf_days), args.days)
    add_water(pdf_days, water)

    # measured wind right now. Only sensors at the spot get a forecast comparison;
    # buoys are miles offshore, so they're shown as open-ocean context.
    obs_lines, seen = [], {}
    for spot, all_hs, *_ in pdf_days.get(today, []):
        ob_cfg = spot.get("wind_obs")
        if ob_cfg:
            seen.setdefault(ob_cfg["station"], (ob_cfg, []))[1].append((spot, all_hs))
    for st, (ob_cfg, spots_) in seen.items():
        try:
            ob = fetch_obs(st)
        except Exception:  # noqa: BLE001
            ob = None
        if not ob or datetime.now() - ob[0] > timedelta(hours=3):
            obs_lines.append(f"{ob_cfg['label']}: not reporting")
            continue
        t, mph, wd, gust = ob
        g = f" (gusts {gust:.0f})" if gust and gust - mph >= 5 else ""
        line = f"{ob_cfg['label']}: {mph:.0f}mph {compass(wd)}{g} at {fmt_hr(t)}"
        if ob_cfg.get("at_spot"):
            spot, all_hs = spots_[0]
            near = min(all_hs, key=lambda h: abs(h["time"] - t))
            line += (f" = {wind_class(spot, wd)} (forecast said {near['wind']:.0f}mph "
                     f"{compass(near['wind_dir'])})")
        else:
            line += f" (open ocean, for {' & '.join(sp['name'] for sp, _ in spots_)})"
        obs_lines.append(line)

    lines = []
    for d in sorted(per_day):
        label = "Today" if d == today else d.strftime("%a")
        lines.append(f"{label} {d:%b %-d}")
        for name, ok, text in per_day[d]:
            lines.append(f"  {'✅' if ok else '—'} {name}: {text}")
        if d == today and obs_lines:
            lines.append("  Wind measured now:")
            lines.extend(f"    {o}" for o in obs_lines)
        lines.append("")
    lines.append(f"Tide source: {', '.join(sorted(tide_srcs)) or 'n/a'}. ★ = all preferences met. "
                 "Sizes are rough estimates; calibrate exposure in spots.json against Surfline.")
    report = "\n".join(lines + detail)
    print(report)

    out = HERE / "reports"
    out.mkdir(exist_ok=True)
    (out / f"{today}.txt").write_text(report + "\n")

    pdf = None
    if not args.no_pdf:
        from render import render_pdf
        try:
            pdf = render_pdf(pdf_days, today, out / f"{today}.pdf", sorted(tide_srcs), obs_lines)
            print(f"\nPDF: {pdf}")
        except Exception as e:  # noqa: BLE001
            print(f"\nPDF render failed: {e}")
    if args.site:
        from render import render_site
        msg = text_message(cfg, pdf_days, per_day, today, args.site_url, water)
        render_site(pdf_days, today, sorted(tide_srcs), obs_lines, msg, args.site)
        print(f"\nSite: {args.site}\n--- text message ---\n{msg}")

    if pdf and args.open:
        subprocess.run(["open", str(pdf)], check=False)

    if not args.no_notify:
        todays = per_day.get(today, [])
        short = " · ".join(
            f"{n.split()[0]} "
            f"{t.split(' (')[0].split(';')[0] if ok else '✗'}" for n, ok, t in todays)
        subprocess.run(["osascript", "-e",
                        'on run argv\ndisplay notification (item 1 of argv) with title "Surf today" '
                        'subtitle (item 2 of argv)\nend run', short,
                        f"PDF in ~/surf-report/reports" if pdf else ""],
                       check=False)


if __name__ == "__main__":
    main()
