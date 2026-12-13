"""Add a surf session to sessions.json, with a snapshot of what the report said.

    python log_session.py --date 2026-12-13 --spot nob --start 07:30 --end 09:00 \\
        --rating 4 --notes "clean, a bit crowded"

rating: 1 (bad) to 5 (great). --spot takes a spot id or name from spots.json.
The snapshot comes from that day's published report data (YYYY-MM-DD.json next to the
page), or from --data (a local file or URL). If none exists, the entry is saved without one.
"""
import argparse
import json
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
LOG = HERE / "sessions.json"
SITE = "https://ka-brian.github.io/surf-report/"


def load_data(date, src=None):
    src = src or f"{SITE}{date}.json"
    if src.startswith("http"):
        with urllib.request.urlopen(src, timeout=20) as r:
            return json.load(r)
    return json.loads(Path(src).read_text())


def snapshot(data, date, spot_id, start, end):
    """What the report said for this spot over the session's hours."""
    spot = data["days"].get(date, {}).get(spot_id)
    if not spot:
        return None
    hours = [h for h in spot["hours"] if start[:2] <= h["time"][:2] <= (end or start)[:2]] or spot["hours"][:1]
    h0 = hours[0]
    sw = sorted(h0["swells"], key=lambda s: -s["h"])
    statuses = [h["status"] for h in hours]
    crowd = spot["verdict"].partition(" · crowd ")[2] or None
    return {
        "report_made": data.get("generated"),
        "verdict": spot["verdict"],
        "hours": [h["time"] for h in hours],
        "statuses": statuses,
        "window": any(s in ("ok", "good") for s in statuses),
        "star": statuses.count("good") >= len(statuses) / 2,
        "jumbly": any("jumbly" in h["misses"] or "jumbly" in h["fails"] for h in hours),
        "surf_ft": [min(h["surf"] for h in hours), max(h["surf"] for h in hours)],
        "swell": sw[0] if sw else None,
        "secondary_swell": sw[1] if len(sw) > 1 else None,
        "wind_mph": round(sum(h["wind"] for h in hours) / len(hours)),
        "wind_class": h0["wind_class"],
        "tide_ft": [hours[0]["tide"], hours[-1]["tide"]],
        "crowd": crowd,
        "fails": sorted({f for h in hours for f in h["fails"]}),
        "misses": sorted({m for h in hours for m in h["misses"]}),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--spot", required=True)
    ap.add_argument("--start", required=True, help="HH:MM")
    ap.add_argument("--end", help="HH:MM")
    ap.add_argument("--rating", type=int, required=True, choices=range(1, 6))
    ap.add_argument("--notes", default="")
    ap.add_argument("--data", help="report data file or URL (default: the published one)")
    a = ap.parse_args()

    spots = json.loads((HERE / "spots.json").read_text())["spots"]
    spot = next((s for s in spots if a.spot.lower() in (s["id"], s["name"].lower())), None)
    if not spot:
        raise SystemExit(f"unknown spot {a.spot!r}; use one of {[s['id'] for s in spots]}")
    entry = {"date": a.date, "spot": spot["id"], "start": a.start, "end": a.end,
             "rating": a.rating, "notes": a.notes}
    try:
        snap = snapshot(load_data(a.date, a.data), a.date, spot["id"], a.start, a.end)
        entry["report"] = snap or {"missing": "no data for that spot and day"}
    except Exception as e:  # noqa: BLE001
        entry["report"] = {"missing": f"report data unavailable ({e})"}
    log = json.loads(LOG.read_text()) if LOG.exists() else []
    log.append(entry)
    LOG.write_text(json.dumps(log, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(entry, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
