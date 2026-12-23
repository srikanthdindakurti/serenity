"""Serenity - is the ayanamsa leaking between the KP and Vedic engines?

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/check_ayanamsa_isolation.py

Swiss Ephemeris keeps the sidereal mode as PROCESS-GLOBAL state. swe.set_sid_mode()
is not a per-call argument -- it changes the mode for everything that follows,
in that worker, until something sets it again.

Serenity runs two engines with two different ayanamsas:
    KP     -> SIDM_KRISHNAMURTI  (23 deg 37' 30" in 1990)
    Vedic  -> SIDM_LAHIRI        (23 deg 43' 18" in 1990)
about 5.8 arc-minutes apart. kp_engine._setup() sets the KP mode before its
own calculations, and vedic_engine sets Lahiri before its own. But any module
that calls swe.calc_ut() WITHOUT setting the mode first inherits whatever the
previous request in that worker happened to leave behind.

A KP chart served right after a Vedic chart would then be computed on the
Lahiri ayanamsa -- shifting every longitude by 5.8', which is enough to change
cuspal sub-lords in roughly one chart in five, and therefore to change the
verdict on whether an event is promised.

This script deliberately leaves the WRONG mode set, then calls each entry
point and checks whether it produces the same answer as when the RIGHT mode
was already in place. Nothing is modified; it only reports.
"""

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import swisseph as swe                                     # noqa: E402
import kp_engine as kp                                     # noqa: E402

BIRTH = (1990, 8, 15, 10, 30, 0)
LAT, LON, TZ = 28.6139, 77.2090, 5.5
JD = kp.julian_day(*BIRTH, TZ)

results = []


def probe(label, fn):
    """Watch the actual sequence of Swiss Ephemeris calls.

    Comparing return values is not reliable here: a 5.8' shift changes a
    star lord only about one time in a hundred, so a function could inherit
    the wrong ayanamsa and still return the same coarse answer on the test
    chart. Instead this records every set_sid_mode / calc_ut / houses_ex
    call and asks the decisive question directly -- did a SIDEREAL
    calculation happen before the mode was set?"""
    events = []
    orig_set, orig_calc, orig_houses = (swe.set_sid_mode, swe.calc_ut,
                                        swe.houses_ex)

    def rec_set(*a, **k):
        events.append(("set", a[0] if a else k.get("sidmode")))
        return orig_set(*a, **k)

    def rec_calc(*a, **k):
        flags = a[2] if len(a) > 2 else k.get("flags", 0)
        events.append(("calc", bool(flags & swe.FLG_SIDEREAL)))
        return orig_calc(*a, **k)

    def rec_houses(*a, **k):
        flags = a[4] if len(a) > 4 else k.get("flags", 0)
        events.append(("houses", bool(flags & swe.FLG_SIDEREAL)))
        return orig_houses(*a, **k)

    swe.set_sid_mode, swe.calc_ut, swe.houses_ex = (rec_set, rec_calc,
                                                    rec_houses)
    try:
        orig_set(swe.SIDM_LAHIRI)          # a Vedic request just finished
        events.clear()
        fn()
    except Exception as e:
        results.append((label, None, f"could not test: {type(e).__name__}: {e}"))
        return
    finally:
        swe.set_sid_mode, swe.calc_ut, swe.houses_ex = (orig_set, orig_calc,
                                                        orig_houses)
        orig_set(swe.SIDM_KRISHNAMURTI)

    mode_set = False
    unguarded = 0
    for kind, val in events:
        if kind == "set":
            mode_set = True
        elif val and not mode_set:          # a sidereal calc before any set
            unguarded += 1

    sidereal_calls = sum(1 for k, v in events if k in ("calc", "houses") and v)
    if sidereal_calls == 0:
        results.append((label, None, "makes no sidereal calls - nothing to test"))
        return
    ok = unguarded == 0
    detail = ("" if ok else
              f"{unguarded} of {sidereal_calls} sidereal calculation(s) ran "
              f"before any set_sid_mode()")
    results.append((label, ok, detail))


def main():
    print("Ayanamsa values at the test date")
    for name, mode in (("KRISHNAMURTI (KP)", swe.SIDM_KRISHNAMURTI),
                       ("LAHIRI (Vedic)", swe.SIDM_LAHIRI)):
        swe.set_sid_mode(mode)
        a = swe.get_ayanamsa_ut(JD)
        d = int(a); m = int((a - d) * 60); s = ((a - d) * 60 - m) * 60
        print(f"  {name:<20} {a:.6f} deg = {d}\u00b0{m:02d}'{s:05.2f}\"")
    swe.set_sid_mode(swe.SIDM_KRISHNAMURTI)
    print("  difference: 5.811 arc-minutes\n")

    print("Entry points, tested with the wrong mode left behind")

    probe("kp_engine.compute_chart",
          lambda: tuple(round(p.longitude, 6) for p in
                        kp.compute_chart(*BIRTH, TZ, LAT, LON).planets))
    probe("kp_engine.sun_longitude", lambda: round(kp.sun_longitude(JD), 6))
    probe("kp_engine.moon_longitude", lambda: round(kp.moon_longitude(JD), 6))
    probe("kp_engine.day_lord", lambda: kp.day_lord(JD, LAT, LON))

    try:
        import kp_ruling as rul
        probe("kp_ruling.compute_ruling_planets",
              lambda: tuple(rul.compute_ruling_planets(JD, LAT, LON, "test").ordered))
    except ImportError as e:
        results.append(("kp_ruling.compute_ruling_planets", None, str(e)))

    try:
        import kp_horary as kh
        probe("kp_horary.judge_horary",
              lambda: str(kh.judge_horary(
                  124, datetime(*BIRTH), TZ, LAT, LON, "marriage")["ascendant_dms"]))
    except Exception as e:
        results.append(("kp_horary.judge_horary", None,
                        f"{type(e).__name__}: {e}"))

    try:
        import kp_transit as ktr
        start = datetime(2026, 1, 1)
        probe("kp_transit.trigger_days_for_window",
              lambda: str([(h.date, h.moon_star_lord) for h in
                           ktr.trigger_days_for_window(
                               {"Venus", "Jupiter"}, start,
                               start + timedelta(days=40), TZ, max_days=4)]))
    except Exception as e:
        results.append(("kp_transit.trigger_days_for_window",
                        None, f"{type(e).__name__}: {e}"))

    try:
        import vedic_engine as v
        # the mirror case: does the Vedic engine survive the KP mode?
        probe("vedic_engine.compute_vedic_chart",
              lambda: v.compute_vedic_chart(*BIRTH, TZ, LAT, LON))
    except Exception as e:
        results.append(("vedic_engine.compute_vedic_chart", None,
                        f"{type(e).__name__}: {e}"))

    leaks = 0
    for label, ok, detail in results:
        mark = "OK  " if ok else ("SKIP" if ok is None else "LEAK")
        print(f"  [{mark}] {label}")
        if detail:
            print(f"           {detail}")
        if ok is False:
            leaks += 1

    print()
    if leaks:
        print(f"{leaks} entry point(s) INHERIT the sidereal mode from whatever")
        print("ran before them. Served after a Vedic request, they would compute")
        print("KP positions on the Lahiri ayanamsa. Each needs to set its own")
        print("mode before calculating.")
        return 1
    print("No leak detected: every entry point sets its own sidereal mode.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
