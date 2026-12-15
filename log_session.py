"""Add a surf session to surf-log.md from one short line, with that day's conditions.

    python log_session.py "VFW 7-8:30am, fun, Stretch"
    python log_session.py "pleasure point yesterday 4pm 2/5 mushy, cole, vissla hood"
    python log_session.py --fill      # look up conditions for entries that don't have them yet

The line needs a spot and a time. Everything else is optional:
  date    today if you leave it out; also "yesterday", "sat", "12/12", "dec 12", "2026-12-12"
  time    "7am", "7-8:30am", "4pm-5:20pm", "noon", "dawn". One time means a 90 minute session.
  rating  fun / ok / not fun words ("fun", "firing", "meh", "mushy", "not fun", "blown out"...)
          or a number out of 5 ("4/5")
  board   stretch, cole, step up, mid, fish, groveler (or 6'2, 6'3, 6'8, 6'9)
  wetsuit matuse or 4/3, vissla, plus "hood"
  crowd   "empty", "decent crowd", "packed"...
The whole line is kept word for word under "You said", so nothing you type is lost.

Conditions come from the same forecast data and rules as the daily report, looked up for
the hours you surfed (Open-Meteo keeps about 3 months of past data). suggest_rules.py then
compares how each session went with what the rules said.
"""
import argparse
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import surf_report as sr

HERE = Path(__file__).resolve().parent
LOG = HERE / "surf-log.md"
DEFAULT_MIN = 90       # session length when only a start time is given
PAST_LIMIT_DAYS = 90   # Open-Meteo keeps about this much past data

# extra names people use for each spot; the spot's id, name and short name always work
ALIASES = {
    "nob": ["vfw", "north ob", "north ocean beach", "n ob", "ocean beach", "ob", "beach chalet"],
    "kellys": ["kellys", "kelly's", "kelly", "kellys cove", "kelly's cove"],
    "cob": ["central ob", "central ocean beach", "central", "c ob"],
    "fp": ["fort point", "the fort"],
    "deadmans": ["dead mans", "dead man's", "deadmans", "dead man"],
    "waddell": ["waddell", "waddell creek"],
    "bolinas": ["bolinas", "patch"],
    "pleasure": ["pleasure point", "pleasure", "the point", "pp"],
    "lane": ["steamer lane", "steamers", "the lane", "lane"],
}
BOARDS = [  # (name in the log, words that mean it); first match wins
    ("6'8 step-up", ["step up", "step-up", "stepup", "6'8", "6.8"]),
    ("6'3 Cole", ["cole", "batmobile", "6'3", "6.3"]),
    ("6'2 Stretch", ["stretch", "6'2", "6.2"]),
    ("mid-length", ["mid-length", "midlength", "mid length", "mid", "6'9", "6.9"]),
    ("fish", ["fish", "quad"]),
    ("groveler", ["groveler", "groveller", "grovel"]),
]
WETSUITS = [("4/3 Matuse", ["matuse", "mateus", "4/3", "4.3"]), ("Vissla", ["vissla", "visla"])]
RATINGS = [  # checked in this order, so "not fun" wins over "fun"
    ("not fun", ["not fun", "no fun", "wasn't fun", "wasnt fun", "not good", "bad", "junk", "flat",
                 "mushy", "mush", "closed out", "closing out", "closeouts", "blown out", "sucked",
                 "terrible", "awful", "not breaking", "weren't breaking", "werent breaking"]),
    ("ok", ["ok", "okay", "meh", "fine", "decent waves", "alright", "so-so", "so so", "fun-ish",
            "not bad", "not great", "kind of fun", "sort of fun", "pretty ok"]),
    ("fun", ["fun", "good", "great", "epic", "firing", "pumping", "amazing", "so good", "pretty fun",
             "really fun"]),
]
CURRENTS = [  # only kept in the log, to see what goes with strong current; never used by the rules
    ("strong", ["strong current", "lot of current", "lots of current", "current was strong",
                "current was very strong", "current was super strong", "big current", "heavy current",
                "ripping current", "strong sweep", "sweep", "ripping"]),
    ("some", ["some current", "a bit of current", "little current", "current"]),
    ("none", ["no current", "no sweep"]),
]
CROWDS = [
    ("high", ["packed", "crowded", "zoo", "busy", "decent crowd", "big crowd"]),
    ("low", ["empty", "no crowd", "nobody", "alone", "uncrowded"]),
    ("medium", ["some people", "a few people", "medium crowd", "small crowd"]),
]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def has(text, word):
    return re.search(r"(?<![\w'])" + re.escape(word) + r"(?![\w'])", text) is not None


def first(text, table):
    for name, words in table:
        if any(has(text, w) for w in words):
            return name
    return None


def find_spot(cfg, text):
    best = None
    for sp in cfg["spots"]:
        names = {sp["id"], sp["name"].lower(), (sp.get("short") or "").lower()}
        names |= set(ALIASES.get(sp["id"], []))
        for n in filter(None, names):
            if has(text, n) and (best is None or len(n) > len(best[1])):
                best = (sp, n)
    return best[0] if best else None


DAY_WORDS = [["monday"], ["tuesday", "tues"], ["wednesday"], ["thursday", "thurs"], ["friday"],
             ["saturday"], ["sunday"]]  # full names only: "sat in the lineup" isn't a date


def find_date(text, today):
    """Return (date, text with the date words taken out)."""
    if has(text, "yesterday"):
        return today - timedelta(days=1), text.replace("yesterday", " ")
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    if m:
        return date(*map(int, m.groups())), text.replace(m.group(0), " ")
    m = re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", text)
    if m:
        mo, d = map(int, m.groups())
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return _past(date(today.year, mo, d), today), text.replace(m.group(0), " ")
    m = re.search(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.? (\d{1,2})\b", text)
    if m:
        return (_past(date(today.year, MONTHS.index(m.group(1)) + 1, int(m.group(2))), today),
                text.replace(m.group(0), " "))
    for i, words in enumerate(DAY_WORDS):
        for w in words:
            if has(text, w):
                return today - timedelta(days=(today.weekday() - i) % 7), text.replace(w, " ")
    return today, text


def _past(d, today):  # "12/28" typed on Jan 2 means last year
    return d if d <= today else d.replace(year=d.year - 1)


TIME = r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\b|p\b)?"


def _hm(h, mm, ap):
    h, mm = int(h), int(mm or 0)
    if ap:
        h = h % 12 + (12 if ap.startswith("p") else 0)
    return h, mm


def _guess(h):  # no am/pm anywhere: people surf 5-11 in the morning, 12-4 in the afternoon
    return h if h >= 5 else h + 12


def _after(hm, start):  # read an end time without am/pm as the first one after the start
    for h in (hm[0], hm[0] + 12):
        if (h, hm[1]) > start and h < 24:
            return h, hm[1]
    return hm


def find_time(text):
    """Return (start (h, m), end (h, m) or None), or None. 'dawn' is handled by the caller."""
    m = re.search(r"(?<![\d.'])" + TIME + r"\s*(?:-|–|—|to|until|till)\s*" + TIME + r"(?![\d/'.])", text)
    if m:
        h1, m1, a1, h2, m2, a2 = m.groups()
        if int(h1) <= 12 and int(h2) <= 12:
            if a1:
                s = _hm(h1, m1, a1)
                return s, _after(_hm(h2, m2, a2), s) if not a2 else _hm(h2, m2, a2)
            if a2:
                e = _hm(h2, m2, a2)
                s = _hm(h1, m1, a2)
                return (s if s < e else _hm(h1, m1, "am")), e
            s = _hm(h1, m1, None)
            s = (_guess(s[0]), s[1])
            return s, _after(_hm(h2, m2, None), s)
    if has(text, "noon"):
        return (12, 0), None
    m = re.search(r"(?<![\d/.'])(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\b|p\b)", text)
    if m and int(m.group(1)) <= 12:
        return _hm(*m.groups()), None
    m = re.search(r"(?<![\d/.'])(\d{1,2}):(\d{2})(?![\d/])", text)
    if m and int(m.group(1)) <= 23:
        h = int(m.group(1))
        return (_guess(h) if h <= 12 else h, int(m.group(2))), None
    m = re.search(r"\b(?:at|around|from) (\d{1,2})\b(?![\d/'.])", text)
    if m and int(m.group(1)) <= 12:
        return (_guess(int(m.group(1))), 0), None
    return None


def longest(text, table):
    """The name whose matching phrase is longest, so "not fun" beats "fun"."""
    hits = [(len(w), name) for name, words in table for w in words if has(text, w)]
    return max(hits)[1] if hits else None


def find_rating(text):
    m = re.search(r"(?<![\d/])([1-5])\s*(?:/|out of)\s*5\b", text)
    if m:
        n = int(m.group(1))
        return ("fun" if n >= 4 else "ok" if n == 3 else "not fun"), n, text.replace(m.group(0), " ")
    return longest(text, RATINGS), None, text


def parse(line, cfg, today):
    text = " " + line.lower().replace("’", "'") + " "
    spot = find_spot(cfg, text)
    if not spot:
        names = ", ".join(sp.get("short") or sp["name"] for sp in cfg["spots"])
        raise SystemExit(f"Couldn't tell which spot that was. Start the line with one of: {names}.")
    rating, stars, rest = find_rating(text)
    # board and wetsuit sizes (6'2, 6.3, 4/3) aren't dates or times
    rest = re.sub(r"\b\d[.']\d\b|\b4/3\b", " ", rest)
    day, rest = find_date(rest, today)
    t = find_time(rest)
    dawn = has(text, "dawn") or has(text, "sunrise") or has(text, "first light")
    if not t and not dawn:
        raise SystemExit('Couldn\'t find a time. Add one like "7am" or "4-5:30pm".')
    wetsuit = first(text, WETSUITS)
    if wetsuit and (has(text, "hood") or has(text, "hooded")):
        wetsuit += " + hood"
    return {
        "spot": spot, "day": day, "time": t, "dawn": dawn and not t,
        "rating": rating, "stars": stars, "board": first(text, BOARDS),
        "wetsuit": wetsuit, "crowd": longest(text, CROWDS), "current": longest(text, CURRENTS),
        "said": line.strip(),
    }


def fmt_t(dt):
    h = dt.hour % 12 or 12
    return f"{h}{dt.strftime(':%M') if dt.minute else ''}{'am' if dt.hour < 12 else 'pm'}"


# ------------------------------------------------------------------ conditions
def session_hours(spot, day, start, end, today):
    """The report's scored 15-minute steps for that session, plus that day's daylight steps."""
    back = (today - day).days
    if back > PAST_LIMIT_DAYS:
        return None, None, None, None
    data = sr.build_hours(spot, days=1, past_days=max(back, 0))
    all_day = [h for h in data["hours"] if h["time"].date() == day]
    if start is None:  # dawn: first light
        start = next((h["time"] for h in all_day if h["daylight"]), None)
        end = start + timedelta(minutes=DEFAULT_MIN) if start else None
    hs = [h for h in all_day if start <= h["time"] < end and h["daylight"]]
    return hs, [h for h in all_day if h["daylight"]], start, data["tide_fn"]


def water_temp(spot, day, start, end, back):
    """Average sea surface temperature over the session in °F, or None."""
    try:
        m = sr.get_json("https://marine-api.open-meteo.com/v1/marine", {
            "latitude": spot["marine_point"][0], "longitude": spot["marine_point"][1],
            "timezone": sr.TZ, "forecast_days": 1, "past_days": max(back, 0),
            "hourly": "sea_surface_temperature"}, tries=2)["hourly"]
    except Exception:  # noqa: BLE001  (water temp is nice to have)
        return None
    vals = [v for t, v in zip(m["time"], m.get("sea_surface_temperature", []))
            if v is not None and start.replace(minute=0) <= datetime.fromisoformat(t) < end]
    return sum(vals) / len(vals) * 9 / 5 + 32 if vals else None


COMPASS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
             "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def compass16(deg):
    """16-point name, as Surfline shows it (WNW, SSW...)."""
    return COMPASS16[int((deg + 11.25) // 22.5) % 16]


def conditions(spot, hs, tides, hours=None, water_f=None):
    """tides: (at the start, at the end) of the session; hours: its length."""
    surf = [h["surf"] for h in hs]
    statuses = Counter(h["status"] for h in hs)
    verdict = "no" if statuses["no"] * 2 > len(hs) else ("good" if statuses["good"] * 2 >= len(hs) else "ok")
    fails = Counter(f for h in hs for f in h["fails"])
    misses = Counter(m for h in hs for m in h["misses"])
    wind = sum(h["wind"] for h in hs) / len(hs)
    wclass = Counter(sr.wind_class(spot, h["wind_dir"]) for h in hs).most_common(1)[0][0]
    h0 = hs[len(hs) // 2]
    keep = lambda c: [k for k, n in c.most_common() if n * 3 >= len(hs)]  # in at least a third of it
    sw2 = h0["swells"][1] if len(h0.get("swells", [])) > 1 else None
    hours = hours or len(hs) * sr.STEP_MIN / 60
    return {
        "swell2": (sw2["h"], sw2["p"], sr.compass(sw2["dir"]), sw2["dir"] % 360) if sw2 else None,
        "swell_deg": h0["swell_dir"] % 360,
        "gust": max((h.get("gust") or 0) for h in hs), "water_f": water_f,
        "tide_rate": abs(tides[1] - tides[0]) / hours,
        "surf": (min(surf), max(surf)), "swell_ft": h0["swell_h"], "period": h0["swell_p"],
        "swell_dir": sr.compass(h0["swell_dir"]), "tide": tuple(tides),
        "falling": tides[1] < tides[0], "wind": wind, "wind_class": wclass,
        "verdict": verdict, "fails": keep(fails), "misses": keep(misses),
    }


def cond_sentence(c):
    lo, hi = c["surf"]
    size = f"{lo:.0f}ft" if round(lo) == round(hi) else f"{lo:.0f}–{hi:.0f}ft"
    rules = {"good": "rules said good", "ok": "rules said workable", "no": "rules said no"}[c["verdict"]]
    why = c["fails"] if c["verdict"] == "no" else c["misses"]
    sw2 = (f" + {c['swell2'][0]:.1f}ft {c['swell2'][1]:.0f}s from {c['swell2'][3]:.0f}° "
           f"{compass16(c['swell2'][3])}" if c.get("swell2") else "")
    water = f", water {c['water_f']:.0f}°F" if c.get("water_f") else ""
    return (f"surf about {size}, swell {c['swell_ft']:.1f}ft {c['period']:.0f}s "
            f"from {c['swell_deg']:.0f}° {compass16(c['swell_deg'])}{sw2}, "
            f"tide {c['tide'][0]:.1f}→{c['tide'][1]:.1f}ft {'falling' if c['falling'] else 'rising'} "
            f"({c['tide_rate']:.1f}ft an hour), "
            f"wind {c['wind']:.0f}mph {c['wind_class']} gusting {c['gust']:.0f}{water}; {rules}"
            + (f" ({', '.join(why)})" if why else "") + ".")


def data_line(spot_id, rating, c, current=None):
    lst = lambda xs: ",".join(x.replace(" ", "_") for x in xs)
    sw2 = c.get("swell2")
    return (f"Data: spot={spot_id} rating={(rating or '?').replace(' ', '_')} "
            f"surf={c['surf'][0]:.1f}-{c['surf'][1]:.1f} swell_ft={c['swell_ft']:.1f} "
            f"period={c['period']:.0f} swell_dir={c['swell_dir']} swell_deg={c['swell_deg']:.0f} "
            + (f"swell2_ft={sw2[0]:.1f} swell2_period={sw2[1]:.0f} swell2_dir={sw2[2]} "
               f"swell2_deg={sw2[3]:.0f} " if sw2 else "")
            + f"tide={c['tide'][0]:.1f}-{c['tide'][1]:.1f} tide_rate={c['tide_rate']:.1f} "
            f"wind={c['wind']:.0f} gust={c['gust']:.0f} wind_class={c['wind_class']} "
            + (f"water_f={c['water_f']:.0f} " if c.get("water_f") else "")
            + (f"current={current} " if current else "")
            + f"verdict={c['verdict']} fails={lst(c['fails'])} misses={lst(c['misses'])}")


# ------------------------------------------------------------------ writing
def add_entry(line, cfg, today):
    p = parse(line, cfg, today)
    spot, day = p["spot"], p["day"]
    if p["time"]:
        (sh, sm), e = p["time"]
        start = datetime.combine(day, datetime.min.time()).replace(hour=sh, minute=sm)
        end = (start.replace(hour=e[0], minute=e[1]) if e else start + timedelta(minutes=DEFAULT_MIN))
        if end <= start:
            end = start + timedelta(minutes=DEFAULT_MIN)
    else:
        start = end = None
    try:
        hs, day_hs, start, tide_fn = session_hours(spot, day, start, end, today)
    except Exception as ex:  # noqa: BLE001  (log it anyway; --fill can retry later)
        print(f"Conditions lookup failed, logging without them: {ex}", file=sys.stderr)
        hs = day_hs = None
    if start is None:
        raise SystemExit("Couldn't work out when first light was that day. Add a time like 7am.")
    if end is None or p["dawn"]:
        end = start + timedelta(minutes=DEFAULT_MIN)
    span = f"{'about ' if not (p['time'] and p['time'][1]) else ''}{fmt_t(start)}–{fmt_t(end)}"
    head = f"{day:%Y-%m-%d %a} · {spot['name']} · {span}" + (f" · {p['rating']}" if p["rating"] else "")
    out = [head, f"You said: {p['said']}"]
    gear = [x for x in (p["board"], p["wetsuit"]) if x]
    if gear:
        out.append(f"Gear: {', '.join(gear)}.")
    if p["crowd"]:
        out.append(f"Crowd: {p['crowd']}.")
    if p["current"]:
        out.append(f"Current: {p['current']}.")
    if hs:
        ok, text = sr.describe_day(spot, day_hs)
        out.append(f"Report said: {'window ' if ok else 'no window, '}{text}.")
        hours = (end - start).total_seconds() / 3600
        water = water_temp(spot, day, start, end, (today - day).days)
        c = conditions(spot, hs, (tide_fn(start), tide_fn(end)), hours, water)
        out.append(f"Conditions: {cond_sentence(c)}")
        out.append(data_line(spot["id"], p["rating"], c, p["current"]))
    elif hs is None:
        out.append("Conditions: not looked up yet.")
    else:
        out.append("Conditions: no daylight in that time.")
    entry = "\n".join(out)
    # keep the log in date order: the entry goes before the first later one
    lines, blocks = entries(LOG.read_text().rstrip("\n"))
    later = [s for s, b in blocks if HEAD.match(b[0]).group(1) > day.isoformat()]
    if later:
        lines[later[0]:later[0]] = [entry, ""]
    else:
        lines += ["", entry]
    LOG.write_text("\n".join(lines) + "\n")
    return entry


HEAD = re.compile(r"^(\d{4}-\d{2}-\d{2}) \w{3} · ([^·]+?) · (?:about )?([^·]+?)(?: · (.+))?$")


def entries(text):
    """Split the log into (start line index, lines) blocks, one per entry."""
    lines = text.split("\n")
    starts = [i for i, ln in enumerate(lines) if HEAD.match(ln)]
    return lines, [(s, lines[s:e]) for s, e in zip(starts, starts[1:] + [len(lines)])]


def parse_span(span, day):
    m = re.match(TIME + r"\s*[–-]\s*" + TIME + r"\s*$", span.strip().lower())
    if not m:
        return None
    h1, m1, a1, h2, m2, a2 = m.groups()
    s, e = _hm(h1, m1, a1 or a2), _hm(h2, m2, a2 or a1)
    if s > e and not a1:
        s = _hm(h1, m1, "am")
    mk = lambda hm: datetime.combine(day, datetime.min.time()).replace(hour=hm[0], minute=hm[1])
    return mk(s), mk(e)


def fill(cfg, today):
    """Add conditions to entries that don't have a Data line yet, and redo ones written
    before the log kept both swells' directions in degrees."""
    text = LOG.read_text()
    lines, blocks = entries(text)
    by_name = {sp["name"].lower(): sp for sp in cfg["spots"]}
    added = []
    for s, block in reversed(blocks):  # bottom up, so earlier line numbers stay put
        if any(ln.startswith("Data:") and "swell_deg=" in ln for ln in block):
            continue
        day_s, name, span, rating = HEAD.match(block[0]).groups()
        spot = by_name.get(name.strip().lower())
        day = date.fromisoformat(day_s)
        se = parse_span(span, day)
        if not spot or not se or (today - day).days > PAST_LIMIT_DAYS:
            continue
        try:
            hs, _, _, tide_fn = session_hours(spot, day, *se, today)
        except Exception as ex:  # noqa: BLE001
            print(f"{block[0]}: lookup failed ({ex})", file=sys.stderr)
            continue
        if not hs:
            continue
        hours = (se[1] - se[0]).total_seconds() / 3600
        water = water_temp(spot, day, *se, (today - day).days)
        c = conditions(spot, hs, (tide_fn(se[0]), tide_fn(se[1])), hours, water)
        cur = next((ln.split(":", 1)[1].strip(" .").lower() for ln in block if ln.startswith("Current:")), None)
        if cur and cur not in ("strong", "some", "none"):
            cur = longest(" " + cur + " current ", CURRENTS) if "strong" not in cur else "strong"
        new = [f"Conditions: {cond_sentence(c)}", data_line(spot["id"], rating, c, cur)]
        end = s + len(block)
        while end > s and lines[end - 1].strip() == "":
            end -= 1
        stale = [i for i in range(s, end) if lines[i].startswith(("Conditions:", "Data:"))]
        for i in reversed(stale):
            del lines[i]
            end -= 1
        lines[end:end] = new
        added.append(block[0])
    if added:
        LOG.write_text("\n".join(lines))
    return added


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("session", nargs="?", help='one line, like "VFW 7-8:30am, fun, Stretch"')
    ap.add_argument("--fill", action="store_true", help="look up conditions for entries missing them")
    args = ap.parse_args()
    import json
    cfg = json.loads((HERE / "spots.json").read_text())
    today = date.today()
    if args.session:
        print(add_entry(args.session, cfg, today))
    if args.fill:
        for h in fill(cfg, today):
            print(f"Added conditions: {h}")
    if not args.session and not args.fill:
        ap.print_help()


if __name__ == "__main__":
    main()
