"""Write swell-angles.md: which swell directions have worked at each spot, from the surf log.

    python swell_angles.py            # writes swell-angles.md and prints it

Every logged session with a rating and a Data line that has swell_deg (log_session.py adds
both) goes in. For each spot it lists the sessions with their primary and secondary swell
(size, period, direction in degrees and as a compass name), and sums up the directions and
periods that went with fun, ok and not fun sessions, so a Surfline forecast can be read
against them. It only describes the log; it never changes spots.json.
"""
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "surf-log.md"
OUT = HERE / "swell-angles.md"
HEAD = re.compile(r"^(\d{4}-\d{2}-\d{2}) \w{3} · ")
RATINGS = ["fun", "ok", "not fun"]

COMPASS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
             "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def compass16(deg):
    return COMPASS16[int((deg + 11.25) // 22.5) % 16]


def sessions():
    out, cur = [], None
    for ln in LOG.read_text().splitlines():
        m = HEAD.match(ln)
        if m:
            cur = {"date": date.fromisoformat(m.group(1))}
            continue
        if cur and ln.startswith("Data:"):
            kv = dict(p.split("=", 1) for p in ln[5:].split() if "=" in p)
            if "swell_deg" in kv:
                num = lambda k: float(kv[k]) if kv.get(k) else None
                surf = [float(x) for x in kv.get("surf", "0-0").split("-", 1)]
                cur.update(spot=kv.get("spot"), rating=kv.get("rating", "?").replace("_", " "),
                           surf=sum(surf) / len(surf),
                           p=(num("swell_ft"), num("period"), num("swell_deg")),
                           s=(num("swell2_ft"), num("swell2_period"), num("swell2_deg"))
                           if kv.get("swell2_deg") else None)
                out.append(cur)
            cur = None
    return [s for s in out if s.get("spot") and s["rating"] in RATINGS]


def swell(sw):
    if not sw:
        return "none"
    h, p, d = sw
    return f"{h:.1f}ft {p:.0f}s {d:.0f}° {compass16(d)}"


def span(vals, unit="", fmt="{:.0f}"):
    lo, hi = min(vals), max(vals)
    return (fmt.format(lo) if round(lo) == round(hi) else f"{fmt.format(lo)}–{fmt.format(hi)}") + unit


def dirs(degs):
    """Range of directions, like '268–281° (W–WNW)'. Assumes they don't straddle north."""
    lo, hi = min(degs), max(degs)
    names = compass16(lo) if compass16(lo) == compass16(hi) else f"{compass16(lo)}–{compass16(hi)}"
    return f"{span(degs, '°')} ({names})"


def sum_up(group):
    """One sentence for a group of sessions that went the same way."""
    p = [s["p"] for s in group]
    out = f"primary {dirs([x[2] for x in p])} at {span([x[1] for x in p], 's')}"
    sec = [s["s"] for s in group if s["s"]]
    if sec:
        out += (f", secondary {dirs([x[2] for x in sec])} at {span([x[1] for x in sec], 's')}, "
                f"{span([x[0] for x in sec], 'ft', '{:.1f}')}")
    return out


def wants(spot):
    pref = spot.get("swell_dir_preferred")
    if not pref:
        return "any direction (no swell angle rule yet)."
    return (f"a swell from {pref[0]}–{pref[1]}° ({compass16(pref[0])} to {compass16(pref[1])}) "
            f"of at least {spot.get('swell_dir_min_ft', 2):g}ft for a ★.")


def main():
    cfg = json.loads((HERE / "spots.json").read_text())
    names = {sp["id"]: sp for sp in cfg["spots"]}
    by_spot = defaultdict(list)
    all_s = sessions()
    for s in all_s:
        by_spot[s["spot"]].append(s)
    lines = [
        "# Swell angles",
        "",
        f"What swell directions have gone with good and bad sessions, from the surf log. "
        f"Updated {date.today():%b %-d, %Y} from {len(all_s)} rated sessions. "
        "It only describes the log: nothing here changes the report's rules.",
        "",
        "Directions are where the swell comes FROM, in degrees, the way Surfline lists them: "
        "180° S · 202° SSW · 225° SW · 248° WSW · 270° W · 292° WNW · 315° NW. "
        "Primary is the biggest swell in the middle of the session, secondary the next biggest. "
        "These come from the Open-Meteo forecast for those hours, so they can differ a little "
        "from Surfline's numbers.",
    ]
    order = [sp["id"] for sp in cfg["spots"]]
    for sid in sorted(by_spot, key=lambda k: order.index(k) if k in order else 99):
        ss = sorted(by_spot[sid], key=lambda s: s["date"])
        spot = names.get(sid, {})
        lines += ["", f"## {spot.get('name', sid)}", ""]
        for r in RATINGS:
            g = [s for s in ss if s["rating"] == r]
            if g:
                n = f"{len(g)} session{'s' if len(g) > 1 else ''}"
                lines.append(f"- **{r.capitalize()}** ({n}): {sum_up(g)}.")
        lines += [f"- **The rules want:** {wants(spot)}", "",
                  "| Date | How it was | Primary | Secondary | Surf |",
                  "|---|---|---|---|---|"]
        for s in ss:
            lines.append(f"| {s['date']:%a %b %-d} | {s['rating']} | {swell(s['p'])} | "
                         f"{swell(s['s'])} | ~{s['surf']:.0f}ft |")
    if not by_spot:
        lines += ["", "No rated sessions with swell directions yet."]
    OUT.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
