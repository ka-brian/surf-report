# Surf log

One entry per session, in date order. Plain text, so it's easy to read and edit by hand.

The quick way to add one is a single line, like "NOB 7-8:30am, fun, Stretch" (see SETUP.md).
log_session.py turns it into an entry: a header with date, spot, time and how it went
(fun, ok or not fun), your line word for word, then what the report and the forecast data
said for those hours. The "Data:" line is for suggest_rules.py, which compares your
sessions with the rules and writes rule-suggestions.md. Tide is from the NOAA tide model.

---

2026-12-11 Fri · North Ocean Beach · about 1pm–2:30pm · not fun
Not fun. The waves weren't really breaking. No crowd.
Report said: window 1:15p–2:15p, ~8ft, 10s W, jumbly, wind 6mph cross. Tide 5.0→3.1ft, high and dropping.
Conditions: surf about 8ft, swell 5.6ft 10s W, tide 5.0→3.1ft falling, wind 6mph cross; rules said no (chaotic).
Data: spot=nob rating=not_fun surf=7.9-7.9 swell_ft=5.6 period=10 tide=5.0-3.1 wind=6 wind_class=cross verdict=no fails=chaotic misses=on_the_big_side,tide_a_bit_high

2026-12-12 Sat · North Ocean Beach · 4pm–5:20pm · fun
Pretty fun for what it was. Didn't expect much but still got some fun waves. Short period and jumbly, but kind of clean for a while, with a good stretch where it was working well. Probably helped by the lower tide. Decent crowd.
Size: about 5–7ft, not very critical.
Gear: hooded Vissla, warm most of the time. Board not noted.
Report said: no window, too big for the short period (est 7ft at 8s, limit 5ft under 10s). Tide 1.8→0.3ft, low and dropping.
Conditions: surf about 7ft, swell 6.0ft 8s W, tide 1.8→0.3ft falling, wind 4mph cross; rules said no (chaotic).
Data: spot=nob rating=fun surf=7.3-7.3 swell_ft=6.0 period=8 tide=1.8-0.3 wind=4 wind_class=cross verdict=no fails=chaotic misses=on_the_big_side
