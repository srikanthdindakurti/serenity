"""Serenity - prove which ephemeris the engines are ACTUALLY using.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/check_ephemeris.py

Why this exists: if the .se1 data files are missing or the path is wrong,
Swiss Ephemeris does NOT raise an error. It silently falls back to the
Moshier ephemeris and returns plausible-looking positions. The only way to
know which engine ran is to read the flag it returns -- which is exactly
what this script does.

Run it after switching the engines to FLG_SWIEPH, and again any time the
server is rebuilt or restored from backup.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import swisseph as swe

EPHE_PATH = os.environ.get("SE_EPHE_PATH") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ephe")

BODIES = [(0, "Sun"), (1, "Moon"), (2, "Mercury"), (3, "Venus"), (4, "Mars"),
          (5, "Jupiter"), (6, "Saturn"), (10, "Mean Node"), (11, "True Node")]

# Sample birth: 15-08-1990 10:30 IST, New Delhi
JD = swe.julday(1990, 8, 15, 10.5 - 5.5, swe.GREG_CAL)


def engine_of(retflag):
    if retflag & swe.FLG_JPLEPH:
        return "JPLEPH"
    if retflag & swe.FLG_SWIEPH:
        return "SWIEPH"
    if retflag & swe.FLG_MOSEPH:
        return "MOSEPH"
    return "unknown"


def main():
    print(f"ephemeris path : {EPHE_PATH}")
    if os.path.isdir(EPHE_PATH):
        files = sorted(f for f in os.listdir(EPHE_PATH) if f.endswith(".se1"))
        print(f"data files     : {', '.join(files) if files else 'NONE FOUND'}")
    else:
        print("data files     : DIRECTORY DOES NOT EXIST")

    swe.set_ephe_path(EPHE_PATH)
    print()
    print(f"{'Body':<12}{'sidereal lon':>14}   engine")
    print("-" * 42)

    engines = set()
    for pid, name in BODIES:
        swe.set_sid_mode(swe.SIDM_LAHIRI)      # process-global: set every time
        xx, retflag = swe.calc_ut(
            JD, pid, swe.FLG_SIDEREAL | swe.FLG_SPEED | swe.FLG_SWIEPH)
        eng = engine_of(retflag)
        engines.add(eng)
        print(f"{name:<12}{xx[0]:>14.6f}   {eng}")

    print("-" * 42)

    # Catch any module still asking for the Moshier ephemeris. The startup
    # check only proves what kp_engine does; this proves it for the whole app.
    here = os.path.dirname(os.path.abspath(__file__))
    stragglers = []
    # These tools legitimately mention the flag name in their own code.
    tools = {"check_ephemeris.py", "patch_ephemeris.py", os.path.basename(__file__)}
    for fn in sorted(f for f in os.listdir(here) if f.endswith(".py")):
        if fn in tools:
            continue
        try:
            body = open(os.path.join(here, fn), encoding="utf-8").read()
        except Exception:
            continue
        for i, line in enumerate(body.splitlines(), 1):
            if "FLG_MOSEPH" not in line:
                continue
            if line.lstrip().startswith("#"):
                continue
            # A flag is REQUESTED with '|' (flags = ... | FLG_MOSEPH) and
            # merely TESTED with '&' (if retflag & FLG_MOSEPH). Only the
            # former means a module is still asking for the fallback.
            if "&" in line and "|" not in line:
                continue
            stragglers.append(f"{fn}:{i}: {line.strip()}")
    if stragglers:
        print("MODULES STILL REQUESTING THE MOSHIER EPHEMERIS:")
        for line in stragglers:
            print(f"  {line}")
        print()
    else:
        print("No module requests FLG_MOSEPH any more.")
        print()

    if engines == {"SWIEPH"} and not stragglers:
        print("PASS - every body computed from the Swiss ephemeris data files,")
        print("       and no module asks for the Moshier fallback.")
        return 0
    if stragglers and engines == {"SWIEPH"}:
        print("PARTIAL - this process uses SWIEPH, but the files listed above")
        print("          still request MOSEPH and need switching.")
        return 3
    if "MOSEPH" in engines:
        print("FAIL - fell back to the Moshier ephemeris (MOSEPH).")
        print("       The .se1 files are missing, unreadable, or the path is")
        print("       wrong. Run install_ephemeris.sh, then re-run this check.")
        return 1
    print(f"WARNING - unexpected engine(s) in use: {sorted(engines)}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
