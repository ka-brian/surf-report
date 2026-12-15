"""Suggest changes to spots.json from the surf log.

    python suggest_rules.py            # writes rule-suggestions.md and prints it

For every logged session that has a rating and a Data line (log_session.py adds both), it
compares how the session went with what the rules said for those hours:
  - fun or ok, but the rules said no: the limit that said no may be too strict
  - not fun, but the rules said workable or good: a limit may be too loose
A change is "suggested" once at least MIN_SESSIONS sessions point the same way and no
session points the other way. With one session it's listed under "worth watching".
Nothing is changed automatically: edit spots.json (or ask Claude) if a suggestion looks right.
"""
import json
import math
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "surf-log.md"
OUT = HERE / "rule-suggestions.md"
MIN_SESSIONS = 2
HEAD = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\w{3}) · ")

up = lambda x: math.ceil(x * 2) / 2      # round to the next half foot
down = lambda x: math.floor(x * 2) / 2


def sessions():
    out, cur = [], None
    for ln in LOG.read_text().splitlines():
        m = HEAD.match(ln)
        if m:
            cur = {"date": date.fromisoformat(m.group(1))}
            continue
        if cur and ln.startswith("Data:"):
            kv = dict(p.split("=", 1) for p in ln[5:].split() if "=" in p)
            rng = lambda v: tuple(float(x) for x in v.split("-", 1)) if v else (0, 0)
            cur.update(
                spot=kv.get("spot"), rating=kv.get("rating", "?").replace("_", " "),
                surf=rng(kv.get("surf")), tide=rng(kv.get("tide")),
                period=float(kv.get("period") or 0), wind=float(kv.get("wind") or 0),
                wind_class=kv.get("wind_class", ""), verdict=kv.get("verdict"),
                fails=[f.replace("_", " ") for f in kv.get("fails", "").split(",") if f],
                misses=[f.replace("_", " ") for f in kv.get("misses", "").split(",") if f],
            )
            out.append(cur)
            cur = None
    return [s for s in out if s.get("spot") and s["rating"] in ("fun", "ok", "not fun")]


def get(spot, path):
    v = spot
    for k in path.split("."):
        v = v.get(k) if isinstance(v, dict) else None
    return v


WIND_KEY = {"offshore": "wind.offshore_max_mph", "cross": "wind.cross_max_mph",
            "onshore": "wind.onshore_max_mph"}


def loosen(s):
    """Rules said no to a session you liked: (rule, value that would have allowed it, what)."""
    out = []
    for f in s["fails"]:
        if f == "chaotic":
            out.append(("period.short_max_ft", up(s["surf"][1]), "allow bigger short-period surf"))
        elif f == "big":
            out.append(("size.max_ft", up(s["surf"][1]), "raise the size limit (only if it felt safe)"))
        elif f == "small":
            out.append(("size.min_ft", down(s["surf"][0]), "allow smaller surf"))
        elif f == "tide":
            out.append(("tide.max_ft", up(max(s["tide"])), "allow a higher tide"))
        elif f == "tide low":
            out.append(("tide.min_ft", down(min(s["tide"])), "allow a lower tide"))
        elif f == "wind" and s["wind_class"] in WIND_KEY:
            out.append((WIND_KEY[s["wind_class"]], math.ceil(s["wind"]) + 1,
                        f"allow more {s['wind_class']} wind"))
        elif f == "jumbly":
            out.append(("jumble.max_ratio", None, "be less strict about jumbly swell"))
    return out


def tighten(s, spot):
    """Rules said workable to a session you didn't like: limits that could have caught it."""
    out, ms = [], s["misses"]
    lo_tide = min(s["tide"])
    gb = get(spot, "tide.good_below_ft")
    if "tide a bit high" in ms or "tide marginal" in ms or (gb is not None and lo_tide > gb):
        out.append(("tide.max_ft", down(lo_tide), "lower the high tide limit"))
    if "short period" in ms:
        out.append(("period.short_max_ft", down(s["surf"][0] - 0.01), "allow less short-period surf"))
    if any(m.startswith("small") for m in ms):
        out.append(("size.min_ft", up(s["surf"][1] + 0.01), "raise the minimum size"))
    if "on the big side" in ms:
        out.append(("size.max_ft", down(s["surf"][0] - 0.01), "lower the size limit"))
    if "jumbly" in ms:
        out.append(("jumble.max_ratio", None, "be stricter about jumbly swell"))
    if any(m.endswith("wind") or m.endswith("wind marginal") for m in ms) and s["wind_class"] in WIND_KEY:
        out.append((WIND_KEY[s["wind_class"]], max(math.floor(s["wind"]) - 1, 0),
                    f"allow less {s['wind_class']} wind"))
    if "rising tide" in ms or "falling tide" in ms:
        out.append(("tide.prefer", None, "make the preferred tide direction a firmer rule"))
    return out


def fmt_d(d):
    return f"{d:%b} {d.day}"


def fmt_v(v):
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def build(cfg):
    spots = {sp["id"]: sp for sp in cfg["spots"]}
    rows = sessions()
    lines = ["# Rule suggestions from the surf log", "",
             f"Updated {date.today():%b %-d, %Y} from {len(rows)} logged "
             f"session{'s' if len(rows) != 1 else ''} with a rating and conditions. "
             f"A change is suggested once {MIN_SESSIONS} sessions agree and none disagree. "
             "Nothing changes on its own: edit spots.json, or ask Claude to.", ""]
    if not rows:
        lines.append("No rated sessions with conditions yet.")
    by_spot = defaultdict(list)
    for s in rows:
        by_spot[s["spot"]].append(s)
    for sid, ss in by_spot.items():
        spot = spots.get(sid)
        if not spot:
            continue
        right = sum((s["rating"] == "not fun") == (s["verdict"] == "no") for s in ss)
        lines += [f"## {spot['name']}", "",
                  f"The rules matched how it went on {right} of {len(ss)} session{'s' if len(ss) != 1 else ''}.", ""]
        ideas = defaultdict(lambda: {"what": "", "vals": [], "dates": [], "dir": ""})
        for s in ss:
            liked = s["rating"] in ("fun", "ok")
            if liked and s["verdict"] == "no":
                found, d = loosen(s), "loosen"
            elif not liked and s["verdict"] in ("ok", "good"):
                found, d = tighten(s, spot), "tighten"
            else:
                continue
            for key, val, what in found:
                i = ideas[(key, d)]
                i["what"], i["dir"] = what, d
                i["vals"].append(val)
                i["dates"].append(s)
        sug, watch = [], []
        for (key, d), i in ideas.items():
            cur = get(spot, key)
            vals = [v for v in i["vals"] if v is not None]
            new = (max(vals) if d == "loosen" else min(vals)) if vals else None
            if new is not None and cur is not None:
                if (d == "loosen" and new <= cur) or (d == "tighten" and new >= cur):
                    continue  # spots.json already covers these sessions
            against = [s for s in ss if s not in i["dates"] and conflicts(key, d, new, s)]
            when = ", ".join(f"{fmt_d(s['date'])} ({s['rating']}, {evidence(key, s)})" for s in i["dates"])
            change = (f"`{key}` {fmt_v(cur)} → {fmt_v(new)}" if new is not None else f"`{key}`")
            line = f"- {i['what'][0].upper()}{i['what'][1:]}: {change}. Sessions: {when}."
            if against:
                line += " Against it: " + ", ".join(
                    f"{fmt_d(s['date'])} ({s['rating']}, {evidence(key, s)})" for s in against) + "."
                hint = differs(i["dates"], against)
                if hint:
                    line += f" {hint}"
            (sug if len(i["dates"]) >= MIN_SESSIONS and not against else watch).append(line)
        if sug:
            lines += ["Suggested:", *sug, ""]
        if watch:
            lines += ["Worth watching (one session so far, or sessions disagree):", *watch, ""]
        if not sug and not watch:
            lines += ["Nothing to change yet.", ""]
    return "\n".join(lines).rstrip() + "\n"


def evidence(key, s):
    if key.startswith("tide"):
        return f"tide {s['tide'][0]:g}→{s['tide'][1]:g}ft"
    if key.startswith("wind"):
        return f"wind {s['wind']:g}mph {s['wind_class']}"
    if key.startswith("period"):
        return f"{s['surf'][1]:g}ft at {s['period']:g}s"
    if key.startswith("size"):
        return f"{s['surf'][0]:g}–{s['surf'][1]:g}ft"
    return "jumbly" if key.startswith("jumble") else s["verdict"]


def differs(these, those):
    """When sessions disagree, name the condition that set them apart most clearly."""
    avg = lambda ss, f: sum(f(s) for s in ss) / len(ss)
    checks = [("tide", lambda s: sum(s["tide"]) / 2, 1.5, "ft"), ("wind", lambda s: s["wind"], 5, "mph"),
              ("period", lambda s: s["period"], 2, "s"), ("size", lambda s: sum(s["surf"]) / 2, 1.5, "ft")]
    best = None
    for name, f, step, unit in checks:
        a, b = avg(these, f), avg(those, f)
        spread = max(abs(f(s) - a) for s in these)  # only if these sessions agree with each other
        if abs(a - b) >= step and spread < abs(a - b) / 2 and (not best or abs(a - b) / step > best[0]):
            word = "lower" if a < b else "higher"
            if name == "size":
                word = "smaller" if a < b else "bigger"
            best = (abs(a - b) / step, f"The ones listed first had {word} {name} "
                    f"(about {a:.1f}{unit} against {b:.1f}{unit}), so {name} may be what mattered.")
    return best[1] if best else ""


def conflicts(key, d, new, s):
    """Would this change wrongly flip another logged session?"""
    if new is None:
        return False
    liked = s["rating"] in ("fun", "ok")
    val = {"period.short_max_ft": s["surf"][1] if s["period"] else None, "size.max_ft": s["surf"][1],
           "size.min_ft": s["surf"][0], "tide.max_ft": max(s["tide"]), "tide.min_ft": min(s["tide"])}.get(key)
    if key.startswith("wind."):
        val = s["wind"] if WIND_KEY.get(s["wind_class"]) == key else None
    if key == "period.short_max_ft" and "chaotic" not in s["fails"] and "short period" not in s["misses"]:
        val = None  # the period rule didn't apply that day
    if val is None:
        return False
    is_min = key.endswith("min_ft")
    if d == "loosen":   # newly allowed: was this a session you didn't like?
        allowed = val >= new if is_min else val <= new
        return allowed and not liked and s["verdict"] == "no"
    blocked = val < new if is_min else val > new  # newly blocked: was it one you liked?
    return blocked and liked


def main():
    cfg = json.loads((HERE / "spots.json").read_text())
    text = build(cfg)
    OUT.write_text(text)
    print(text)


if __name__ == "__main__":
    main()
