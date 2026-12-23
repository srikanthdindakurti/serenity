"""Check: the Sun and Moon windows inside favourable dasha periods.

For several charts and time zones, every ten minutes of a period:

  1. the moment lies in a Sun window exactly when the lords of the Sun's sign,
     star and sub are all among the maha, bhukti, antara and sukshma lords
     running then, all four of which signify the matter;
  2. it lies in a strong Moon window exactly when that is so and the lords of the
     Moon's star and sub are among them too; in a moderate one when it is not so,
     but the lords of the Moon's sign, star and sub all are;
  3. the windows are in order, do not overlap, and stay inside the period;

and two timings printed by Krishnamurti (Reader III) come out.

Run:
  ssh root@<host> "/opt/serenity_kp/venv/bin/python3 \\
      /opt/serenity_kp/app/check_transit_windows.py"

Exits non-zero on any failure.
"""

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kp_dasha as kd
import kp_engine as kp
import kp_predict as kpr
import kp_significators as sig
import kp_transit as ktr

FAILS = []
CHECKS = 0


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)


def lords(longitude):
    c = kp.resolve_lords(longitude)
    return c.sign_lord, c.star_lord, c.sub_lord


def run_chart(label, birth, tz, lat, lon, event, start, days):
    chart = kp.compute_chart(birth.year, birth.month, birth.day, birth.hour,
                             birth.minute, 0, tz, lat, lon)
    idx = sig.build_index(chart)
    timeline, _, _ = kd.build_dasha_timeline(birth, idx.planet_by_name["Moon"].longitude,
                                             max_level=5)
    signify = {p for h in kpr.EVENT_FORMULAS[event].group
               for p in sig.house_significators(h, chart, idx).ranked()}
    end, tick = start + timedelta(days=days), timedelta(milliseconds=1)
    sun, moon = ktr.scan(ktr.supporting_stretches(timeline, signify, start, end), tz)
    for name, windows in (("Sun", sun), ("Moon", moon)):
        check(all(w.start < w.end and start - tick <= w.start and w.end <= end + tick
                  for w in windows),
              f"{label}: a {name} window is empty or leaves the period")
        check(all(a.end <= b.start for a, b in zip(windows, windows[1:])),
              f"{label}: {name} windows out of order or overlapping")
    edges = [x for w in sun + moon for x in (w.start, w.end)]
    t, i, j = start, 0, 0
    while t < end:
        while i < len(sun) and sun[i].end <= t:
            i += 1
        while j < len(moon) and moon[j].end <= t:
            j += 1
        if not any(abs(t - x) < timedelta(seconds=2) for x in edges):
            running = {p.lord for p in kd.find_active(timeline, t, 4)}
            jd = kp.julian_day(t.year, t.month, t.day, t.hour, t.minute, t.second, tz)
            s, m = lords(kp.sun_longitude(jd)), lords(kp.moon_longitude(jd))
            ok = running <= signify
            want_sun = ok and set(s) <= running
            want = ("strong" if want_sun and set(m[1:]) <= running else
                    "moderate" if ok and not want_sun and set(m) <= running else None)
            check((i < len(sun) and sun[i].start <= t) == want_sun, f"{label}: Sun at {t}")
            got = moon[j] if j < len(moon) and moon[j].start <= t else None
            check((got.quality if got else None) == want, f"{label}: Moon at {t}")
            if got:
                check((got.sign_lord, got.star_lord, got.sub_lord) == m, f"{label}: lords at {t}")
        t += timedelta(minutes=10)
    strong = sum(w.quality == "strong" for w in moon)
    print(f"  {label}: {len(sun)} Sun windows, {len(moon)} Moon windows, {strong} strong")
    return len(moon)


def run_printed():
    day = datetime(1969, 2, 27)
    sun, moon = ktr.scan([(frozenset(("Sun", "Saturn", "Rahu", "Ketu")), day,
                           day + timedelta(days=1))], 5.5)
    check([(w.sign_lord, w.star_lord, w.sub_lord) for w in sun] == [("Saturn", "Rahu", "Ketu")],
          "Reader III pp. 374-377: the Sun on 27 February 1969")
    check(any(w.star_lord == "Rahu" and w.quality == "strong" for w in moon),
          "Reader III pp. 374-377: the Moon on 27 February 1969")
    sun, _ = ktr.scan([(frozenset(("Jupiter", "Saturn", "Ketu")), datetime(1980, 3, 1),
                        datetime(1980, 4, 10))], 5.5)
    check(any(w.start.date() == datetime(1980, 3, 21).date() and
              (w.sign_lord, w.star_lord, w.sub_lord) == ("Jupiter", "Saturn", "Ketu") for w in sun),
          "Reader III p. 195: the Sun on 21 March 1980")
    print("  Krishnamurti's two printed timings")


def main():
    print(f"ephemeris in use: {kp.ephemeris_in_use()}")
    print("Transit windows, every ten minutes")
    found = 0
    for args in (
        ("UTC+05:30, all planets signify", datetime(1990, 8, 15, 10, 30), 5.5, 28.6139, 77.2090,
         "career_service", datetime(2032, 6, 13), 200),
        ("UTC-05:00, one does not", datetime(1990, 8, 15, 10, 30), -5.0, 40.71, -74.01,
         "love_marriage", datetime(2027, 6, 13), 200),
        ("UTC+13:00", datetime(1976, 2, 3, 23, 50), 13.0, -36.85, 174.76,
         "good_health", datetime(2028, 1, 1), 200),
        ("Nepal +05:45", datetime(2001, 11, 30, 4, 5), 5.75, 27.7, 85.3,
         "love_marriage", datetime(2029, 1, 1), 200),
    ):
        found += run_chart(*args)
    check(found > 50, "hardly any windows found: the check proves nothing")
    run_printed()

    print()
    if FAILS:
        print(f"FAIL \u2014 {len(FAILS)} of {CHECKS} checks failed:")
        for f in FAILS[:40]:
            print("  -", f)
        if len(FAILS) > 40:
            print(f"  ... and {len(FAILS) - 40} more")
        sys.exit(1)
    print(f"PASS \u2014 {CHECKS} checks, no failures.")


if __name__ == "__main__":
    main()
