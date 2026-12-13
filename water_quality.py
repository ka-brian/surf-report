"""Rough water quality from rainfall, kept in one module so it can be swapped for a
better forecast later.

San Francisco's combined sewers overflow into the ocean after heavy rain. Rule of thumb:
more than 1 inch of rain within 24 hours means a discharge, and the water takes about
24 hours after the rain to clear. Continued heavy rain keeps it going.

day_notes(rain, days) -> {date: note} for the days that look poor, e.g.
'1.4in rain in 24h, clears Mon 12p'.
"""
from datetime import date, datetime, timedelta

RAIN_IN_24H = 1.0   # inches in any 24 hours that counts as a discharge
CLEAR_HOURS = 24    # hours after the heavy rain before the water counts as clear
PAST_DAYS = 2       # look back this far so recent rain still counts


def fetch_rain(lat, lon, days, get_json, tz):
    """Hourly rain in inches, past PAST_DAYS through the forecast, as [(datetime, inches)]."""
    d = get_json("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "timezone": tz,
        "past_days": PAST_DAYS, "forecast_days": days,
        "precipitation_unit": "inch", "hourly": "precipitation",
    })["hourly"]
    return [(datetime.fromisoformat(t), p or 0.0) for t, p in zip(d["time"], d["precipitation"])]


def poor_spans(rain):
    """[(start, end, inches)] when the water is likely poor: from the hour a 24-hour total
    first passes RAIN_IN_24H until CLEAR_HOURS after the rain in that total stops."""
    spans = []
    for i, (t, _) in enumerate(rain):
        window = rain[max(0, i - 23):i + 1]
        total = sum(p for _, p in window)
        if total <= RAIN_IN_24H:
            continue
        last_wet = max(t2 for t2, p in window if p > 0)
        end = last_wet + timedelta(hours=1 + CLEAR_HOURS)
        if spans and t <= spans[-1][1]:
            s, _, worst = spans[-1]
            spans[-1] = (s, end, max(worst, total))
        else:
            spans.append((t, end, total))
    return spans


def day_notes(rain, days):
    """{date: note} for each day in days that overlaps a poor-water span."""
    notes = {}
    for s, e, inches in poor_spans(rain):
        for d in days:
            day0 = datetime.combine(d, datetime.min.time())
            if s < day0 + timedelta(days=1) and e > day0:
                notes[d] = f"{inches:.1f}in rain in 24h, clears {e:%a %-I%p}".replace("AM", "a").replace("PM", "p")
    return notes
