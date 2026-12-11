"""Render the surf report as a PDF: one page per day, one chart panel per spot.

Builds HTML with inline SVG (no dependencies), then converts it to PDF with a
small Swift helper (html2pdf.swift) that uses the system WebKit.
"""
import html
import math
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from surf_report import WIND_SOURCE, wind_check, windows

HERE = Path(__file__).resolve().parent


def build_helper():
    """Compile html2pdf.swift (system WebKit) once; rebuild if the source changes."""
    src, exe = HERE / "html2pdf.swift", HERE / "bin" / "html2pdf"
    if not exe.exists() or exe.stat().st_mtime < src.stat().st_mtime:
        exe.parent.mkdir(exist_ok=True)
        subprocess.run(["swiftc", "-O", str(src), "-o", str(exe)], check=True, capture_output=True, timeout=300)
    return exe


W, LEFT, RIGHT = 740, 70, 732
ROWS = {  # name: (top, height)
    "axis": (0, 16),
    "tide": (18, 66),
    "surf": (92, 44),
    "swell": (140, 36),
    "wind": (180, 34),
    "wx": (218, 30),
}
H = 252
COL = {
    "good": "rgba(22,163,74,.30)", "ok": "rgba(22,163,74,.13)", "night": "rgba(15,23,42,.07)",
    "tide": "#2563eb", "tidefill": "rgba(37,99,235,.12)", "limit": "#dc2626",
    "surf": "#0ea5e9", "big": "#ef4444", "small": "#cbd5e1", "chaotic": "#f59e0b",
    "offshore": "#16a34a", "cross": "#d97706", "onshore": "#dc2626", "blown": "#dc2626",
    "grid": "#e5e7eb", "text": "#0f172a", "muted": "#64748b",
}


def esc(s):
    return html.escape(str(s))


def fmt_hr(dt):
    h = dt.hour % 12 or 12
    return f"{h}{'a' if dt.hour < 12 else 'p'}"


def fmt_time(dt):
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d}{'a' if dt.hour < 12 else 'p'}"


def compass(deg):
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) // 45) % 8]


def compass16(deg):
    pts = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return pts[int((deg + 11.25) // 22.5) % 16]


def wx_icon(code, cloud, night):
    if code is None:
        return ""
    if code >= 95:
        return "⛈️"
    if code >= 80:
        return "🌦️"
    if code >= 71:
        return "🌨️"
    if code >= 51:
        return "🌧️"
    if code in (45, 48):
        return "🌫️"
    if cloud is not None and cloud >= 80 or code == 3:
        return "☁️"
    if code == 2 or (cloud or 0) >= 40:
        return "⛅" if not night else "☁️"
    return "🌙" if night else ("🌤️" if code == 1 else "☀️")


def panel_svg(spot, hours, data):
    day = hours[0]["time"].date()
    sr, ss = data["sun"][day.isoformat()]
    t0 = (sr - timedelta(hours=1)).replace(minute=0, second=0)
    t1 = (ss + timedelta(hours=2)).replace(minute=0, second=0)
    span = (t1 - t0).total_seconds()
    hw = (RIGHT - LEFT) * 3600 / span  # px per hour

    def x(t):
        return LEFT + (t - t0).total_seconds() / span * (RIGHT - LEFT)

    steps = [h for h in hours if t0 <= h["time"] < t1]
    hrs = [h for h in steps if h["time"].minute == 0]
    sw_ = hw * (steps[1]["time"] - steps[0]["time"]).total_seconds() / 3600 if len(steps) > 1 else hw
    o = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg" '
         f'font-family="-apple-system,Helvetica,Arial,sans-serif">']
    top, bot = ROWS["tide"][0], ROWS["wx"][0] + ROWS["wx"][1]

    # night + window shading
    o.append(f'<rect x="{LEFT}" y="{top}" width="{x(sr) - LEFT:.1f}" height="{bot - top}" fill="{COL["night"]}"/>')
    o.append(f'<rect x="{x(ss):.1f}" y="{top}" width="{RIGHT - x(ss):.1f}" height="{bot - top}" fill="{COL["night"]}"/>')
    # window shading: merge consecutive 15-min steps of the same status into one rect
    step = timedelta(hours=sw_ / hw)
    for w in windows([h for h in steps if h["daylight"]]):
        run = [w[0]]
        for h in w[1:] + [None]:
            if h is not None and h["status"] == run[0]["status"]:
                run.append(h)
                continue
            x0, x1 = x(run[0]["time"]), x(run[-1]["time"] + step)
            o.append(f'<rect x="{x0:.1f}" y="{top}" width="{x1 - x0:.1f}" height="{bot - top}" '
                     f'fill="{COL[run[0]["status"]]}"/>')
            if h is not None:
                run = [h]

    # hour grid + axis labels
    t = t0
    while t <= t1:
        xx = x(t)
        o.append(f'<line x1="{xx:.1f}" y1="{top}" x2="{xx:.1f}" y2="{bot}" stroke="{COL["grid"]}" stroke-width=".6"/>')
        if t < t1:
            o.append(f'<text x="{xx + hw / 2:.1f}" y="12" font-size="9.5" text-anchor="middle" '
                     f'fill="{COL["muted"]}">{fmt_hr(t)}</text>')
        t += timedelta(hours=1)
    for name, label in (("tide", "Tide ft"), ("surf", "Surf est ft"), ("swell", "Swells"),
                        ("wind", "Wind mph"), ("wx", "Weather")):
        y0, hh = ROWS[name]
        o.append(f'<text x="4" y="{y0 + hh / 2 + 3.5:.1f}" font-size="10" font-weight="600" '
                 f'fill="{COL["muted"]}">{label}</text>')
        o.append(f'<line x1="{LEFT}" y1="{y0 + hh + 2}" x2="{RIGHT}" y2="{y0 + hh + 2}" '
                 f'stroke="{COL["grid"]}" stroke-width=".6"/>')

    # tide curve
    y0, th = ROWS["tide"]
    fn = data["tide_fn"]
    pts = []
    t = t0
    while t <= t1:
        pts.append((t, fn(t)))
        t += timedelta(minutes=10)
    lo = min(-0.5, min(v for _, v in pts) - 0.3)
    hi = max(7.0, max(v for _, v in pts) + 0.5)

    def ty(v):
        return y0 + th - (v - lo) / (hi - lo) * th

    line = " ".join(f"{x(t):.1f},{ty(v):.1f}" for t, v in pts)
    o.append(f'<polygon points="{x(t0):.1f},{y0 + th} {line} {x(pts[-1][0]):.1f},{y0 + th}" fill="{COL["tidefill"]}"/>')
    o.append(f'<polyline points="{line}" fill="none" stroke="{COL["tide"]}" stroke-width="1.8"/>')
    for ft in range(math.ceil(lo), int(hi) + 1, 2):
        o.append(f'<text x="{LEFT - 4}" y="{ty(ft) + 3:.1f}" font-size="8" text-anchor="end" '
                 f'fill="{COL["muted"]}">{ft}</text>')
    for key, word, dy in (("max_ft", "max", -3), ("min_ft", "min", 9)):
        lim = spot["tide"].get(key)
        if lim is None:
            continue
        o.append(f'<line x1="{LEFT}" y1="{ty(lim):.1f}" x2="{RIGHT}" y2="{ty(lim):.1f}" stroke="{COL["limit"]}" '
                 f'stroke-width="1" stroke-dasharray="4 3"/>')
        o.append(f'<text x="{LEFT + 3}" y="{ty(lim) + dy:.1f}" font-size="8.5" '
                 f'fill="{COL["limit"]}">{word} {lim:g}ft</text>')
    # highs / lows
    for i in range(1, len(pts) - 1):
        (tp, vp), (tc, vc), (tn, vn) = pts[i - 1], pts[i], pts[i + 1]
        kind = "H" if vc > vp and vc >= vn else "L" if vc < vp and vc <= vn else None
        if not kind:
            continue
        # refine to the minute
        best = max if kind == "H" else min
        tc, vc = best(((tp + timedelta(minutes=m), fn(tp + timedelta(minutes=m))) for m in range(0, 21)),
                      key=lambda p: p[1])
        yy = max(ty(vc) + (-6 if kind == "H" else 13), y0 + 9)
        lx = min(max(x(tc), LEFT + 45), RIGHT - 45)  # keep label inside the plot
        o.append(f'<circle cx="{x(tc):.1f}" cy="{ty(vc):.1f}" r="2.5" fill="{COL["tide"]}"/>')
        o.append(f'<text x="{lx:.1f}" y="{yy:.1f}" font-size="9" text-anchor="middle" font-weight="600" '
                 f'fill="{COL["tide"]}" stroke="#fff" stroke-width="2.5" paint-order="stroke">'
                 f'{kind} {vc:.1f}ft {fmt_time(tc)}</text>')

    # surf bars
    y0, sh = ROWS["surf"]
    smax = max(spot["size"]["max_ft"] + 2, max(h["surf"] for h in hrs) * 1.15)
    for h in hrs:
        bh = h["surf"] / smax * (sh - 11)
        sz = spot["size"]
        per = spot.get("period")
        chaotic = per and h["swell_p"] < per["short_below_s"] and h["surf"] > per["short_max_ft"] * 1.1
        c = (COL["big"] if h["surf"] > sz["max_ft"] else COL["small"] if h["surf"] < sz["min_ft"]
             else COL["chaotic"] if chaotic else COL["surf"])
        bx = x(h["time"]) + hw * 0.2
        o.append(f'<rect x="{bx:.1f}" y="{y0 + sh - bh:.1f}" width="{hw * 0.6:.1f}" height="{bh:.1f}" rx="1.5" fill="{c}"/>')
        o.append(f'<text x="{x(h["time"]) + hw / 2:.1f}" y="{y0 + sh - bh - 2:.1f}" font-size="8.5" '
                 f'text-anchor="middle" fill="{COL["text"]}">{h["surf"]:.0f}</text>')
    my = y0 + sh - spot["size"]["max_ft"] / smax * (sh - 11)
    o.append(f'<line x1="{LEFT}" y1="{my:.1f}" x2="{RIGHT}" y2="{my:.1f}" stroke="{COL["limit"]}" '
             f'stroke-width=".8" stroke-dasharray="3 3"/>')

    # swell components (every 2 hours): primary, secondary, wind waves
    y0, _ = ROWS["swell"]
    for h in hrs[::2]:
        cx = x(h["time"]) + hw
        sws = sorted(h["swells"], key=lambda sw: -sw["h"])
        lines = [(f'{sw["h"]:.0f}′ {sw["p"]:.0f}s {compass16(sw["dir"])}', COL["text"] if k == 0 else "#475569")
                 for k, sw in enumerate(sws[:2])]
        ww = h["wind_wave"]
        if ww.get("height"):
            lines.append((f'chop {ww["height"]:.0f}′ {ww["period"]:.0f}s', "#94a3b8"))
        for k, (txt, col) in enumerate(lines):
            o.append(f'<text x="{cx:.1f}" y="{y0 + 10 + k * 11}" font-size="8.5" text-anchor="middle" '
                     f'fill="{col}">{txt}</text>')

    # wind: arrow colour = direction class, number = speed (red when too strong)
    y0, wh_ = ROWS["wind"]
    for h in hrs:
        wclass, verdict = wind_check(spot, h["wind"], h["wind_dir"])
        c = COL[wclass]
        cx, cy = x(h["time"]) + hw / 2, y0 + 10
        rot = h["wind_dir"] % 360  # arrow points where the wind comes FROM (Surfline style)
        o.append(f'<g transform="translate({cx:.1f},{cy:.1f}) rotate({rot:.0f})">'
                 f'<path d="M0,-8 L4.5,2 L1.2,0.5 L1.2,7 L-1.2,7 L-1.2,0.5 L-4.5,2 Z" fill="{c}"/></g>')
        g = f"g{h['gust']:.0f}" if h["gust"] and h["gust"] - h["wind"] >= 5 else ""
        st = (f'fill="{COL["blown"]}" font-weight="700"' if verdict == "bad"
              else f'fill="{COL["text"]}"')
        o.append(f'<text x="{cx:.1f}" y="{y0 + 30}" font-size="8.5" text-anchor="middle" {st}>'
                 f'{h["wind"]:.0f}{g}</text>')

    # weather
    y0, _ = ROWS["wx"]
    for h in hrs:
        cx = x(h["time"]) + hw / 2
        night = not (sr <= h["time"] + timedelta(minutes=30) <= ss)
        o.append(f'<text x="{cx:.1f}" y="{y0 + 12}" font-size="11" text-anchor="middle">'
                 f'{wx_icon(h["wcode"], h["cloud"], night)}</text>')
        rain = f' <tspan fill="#2563eb">{h["rain"]:.0f}%</tspan>' if (h["rain"] or 0) >= 20 else ""
        o.append(f'<text x="{cx:.1f}" y="{y0 + 25}" font-size="8.5" text-anchor="middle" '
                 f'fill="{COL["text"]}">{h["temp"]:.0f}°{rain}</text>')

    o.append("</svg>")
    return "".join(o), (sr, ss)


CSS = """
* { box-sizing: border-box; }
body { font-family: -apple-system, Helvetica, Arial, sans-serif; color: #0f172a; margin: 0; background: #fff; }
.page { width: 816px; height: 1056px; padding: 26px 38px; overflow: hidden; }
h1 { font-size: 20px; margin: 0 0 2px; }
.sub { color: #64748b; font-size: 11px; margin-bottom: 8px; }
.summary { border: 1px solid #e2e8f0; border-radius: 8px; padding: 6px 10px; margin-bottom: 8px; font-size: 11.5px; }
.summary div { margin: 2px 0; }
.yes { color: #15803d; font-weight: 700; }
.no { color: #94a3b8; font-weight: 700; }
.panels { text-align: center; }
.panel { text-align: left; display: inline-block; width: 740px; margin-bottom: 6px; break-inside: avoid; }
.ph { display: flex; justify-content: space-between; align-items: baseline; border-top: 2px solid #0f172a; padding-top: 3px; }
.ph b { font-size: 14px; }
.ph b { white-space: nowrap; margin-right: 10px; }
.ph span { font-size: 10px; color: #475569; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.obs { color: #475569; font-size: 10.5px; border-top: 1px solid #e2e8f0; margin-top: 4px; padding-top: 3px; }
.verdict { font-size: 10.5px; margin: 1px 0 2px; }
.legend { font-size: 9.5px; color: #64748b; margin-top: 2px; }
.sw { display: inline-block; width: 10px; height: 10px; border-radius: 2px; vertical-align: -1px; margin: 0 3px 0 8px; }
"""


# Phone-friendly overrides for the web page: pages flow instead of fixed Letter size,
# charts scale to the screen width (scroll sideways below 600px so labels stay legible).
WEB_CSS = """
.page { width: auto; height: auto; max-width: 816px; margin: 0 auto; padding: 16px 12px 28px; overflow: visible; }
.page + .page { border-top: 6px solid #f1f5f9; }
h1 { font-size: 22px; }
.sub { font-size: 12px; }
.summary { font-size: 15px; line-height: 1.4; padding: 8px 12px; }
.obs { font-size: 13px; }
.panel { display: block; width: 100%; margin-bottom: 14px; }
.chart { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.chart svg { display: block; width: 100%; min-width: 600px; height: auto; }
.ph { flex-wrap: wrap; }
.ph b { font-size: 16px; }
.ph span { font-size: 12px; white-space: normal; }
.legend { font-size: 12px; line-height: 1.6; }
"""

# Shrink each page's charts until the page's content fits (needed with 4+ spots).
FIT_JS = """<script>
for (const pg of document.querySelectorAll('.page')) {
  const p = pg.querySelector('.panels'); let z = 1;
  pg.style.overflow = 'visible'; pg.style.height = 'auto';
  while (pg.scrollHeight > 1056 && z > 0.5) { z -= 0.02; p.style.zoom = z; }
  pg.style.height = ''; pg.style.overflow = '';
}
</script>"""


def build_html(pdf_days, today, tide_srcs, obs_lines=(), web=False):
    pages = []
    for d in sorted(pdf_days):
        entries = pdf_days[d]
        label = "Today" if d == today else d.strftime("%A")
        summ = "".join(
            f'<div><span class="{"yes" if ok else "no"}">{"✓" if ok else "—"}</span> '
            f'<b>{esc(spot["name"])}</b>: {esc(text)}</div>' for spot, _, ok, text, _ in entries)
        if d == today and obs_lines:
            summ += ('<div class="obs"><b>Wind measured now:</b> '
                     + " · ".join(esc(o) for o in obs_lines) + "</div>")
        panels = []
        for spot, hours, ok, text, data in entries:
            svg, (sr, ss) = panel_svg(spot, hours, data)
            panels.append(
                f'<div class="panel"><div class="ph"><b>{esc(spot["name"])}</b>'
                f'<span>{esc(spot.get("notes", ""))} · ☀ {fmt_time(sr)}–{fmt_time(ss)}</span></div>'
                f'<div class="chart">{svg}</div></div>')
        pages.append(
            f'<div class="page"><h1>Surf · {label}, {d:%b %-d}</h1>'
            f'<div class="sub">Generated {datetime.now():%a %b %-d, %-I:%M%p}. '
            f'Tides: {esc(", ".join(tide_srcs))}. Swell/weather: Open-Meteo; {WIND_SOURCE}.</div>'
            f'<div class="summary">{summ}</div><div class="panels">{"".join(panels)}</div>'
            f'<div class="legend">'
            f'<span class="sw" style="background:{COL["good"]}"></span>window, all preferences met'
            f'<span class="sw" style="background:{COL["ok"]}"></span>window, workable / marginal'
            f'<span class="sw" style="background:{COL["night"]}"></span>dark'
            f'<span class="sw" style="background:{COL["big"]}"></span>too big'
            f'<span class="sw" style="background:{COL["small"]}"></span>too small'
            f'<span class="sw" style="background:{COL["chaotic"]}"></span>too big for the period'
            f' · Wind arrows point where the wind comes from (like Surfline): green = offshore, amber = cross-shore, red = onshore; bold red speed = too strong for that direction.'
            f' Surf heights are rough estimates.</div></div>')

    if web:
        head = ('<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>Surf · {today:%a %b %-d}</title>')
        return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{head}'
                f'<style>{CSS}{WEB_CSS}</style></head><body>{"".join(pages)}</body></html>')
    return f'<!DOCTYPE html><html><head><meta charset="utf-8"><style>{CSS}</style></head><body>{"".join(pages)}{FIT_JS}</body></html>'


def render_pdf(pdf_days, today, out_path, tide_srcs, obs_lines=()):
    doc = build_html(pdf_days, today, tide_srcs, obs_lines)
    out_path = Path(out_path)
    html_path = out_path.with_suffix(".html")
    html_path.write_text(doc)

    exe = build_helper()
    r = subprocess.run([str(exe), str(html_path), str(out_path)], capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        raise RuntimeError(f"html2pdf failed ({r.returncode}): {r.stderr.strip()}; HTML at {html_path}")
    html_path.unlink()
    return out_path


def render_site(pdf_days, today, tide_srcs, obs_lines, message, site_dir):
    """Write the web version: index.html (latest), YYYY-MM-DD.html (archive), summary.txt (text message)."""
    site = Path(site_dir)
    site.mkdir(parents=True, exist_ok=True)
    doc = build_html(pdf_days, today, tide_srcs, obs_lines, web=True)
    (site / "index.html").write_text(doc)
    (site / f"{today}.html").write_text(doc)
    (site / "summary.txt").write_text(message + "\n")
    return site
