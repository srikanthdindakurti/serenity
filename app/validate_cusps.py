"""Serenity - validate the Placidus house cusps from first principles.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/validate_cusps.py

Why this exists: Jagannatha Hora is a Vedic program and offers no Placidus
option anywhere in its preferences, so the cusps -- the single most important
quantity in KP, since the cuspal sub lord decides whether a matter is
promised -- cannot be checked against it. This checks them against the
mathematics instead.

The Placidus semi-arc construction, implemented here with no reference to
Swiss Ephemeris's own house code:

  A point's diurnal semi-arc is 90 + AD and its nocturnal semi-arc 90 - AD,
  where AD = asin(tan(latitude) * tan(declination)) is the ascensional
  difference. The Ascendant lies one whole diurnal semi-arc past the MC.
  Placidus divides that arc in thirds: cusp 11 at one third, cusp 12 at two
  thirds. Cusps 2 and 3 divide the nocturnal semi-arc the same way. Because
  the semi-arc depends on the declination of the very cusp being solved for,
  each is found by iteration.

One subtlety worth recording, because it cost an hour to find: swisseph's
get_ayanamsa_ut() is measured from the MEAN equinox, while houses_ex() with
FLG_SIDEREAL works on the TRUE ecliptic of date. Subtracting the former
leaves exactly the nutation in longitude -- about 11 arc-seconds at the test
date -- and looks convincingly like a house-computation error. The correct
value is get_ayanamsa_ex_ut(), used below.
"""

import math as m
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import swisseph as swe                                     # noqa: E402
import kp_engine as kp                                     # noqa: E402

R, D = m.radians, m.degrees

# (label, year, month, day, decimal hour UT, latitude, longitude)
CASES = [
    ("New Delhi",      1990, 8, 15, 5.000, 28.6139, 77.2090),
    ("Delhi",          1975, 11, 3, 22.750, 28.6139, 77.2090),
    ("Chennai",        2001, 7, 19, 16.167, 13.0827, 80.2707),
    ("Mumbai",         1962, 2, 28,  7.583, 19.0760, 72.8777),
    ("London",         2001, 7, 19, 21.667, 51.5074, -0.1278),
    ("Sydney",         1962, 2, 28,  3.083, -33.8688, 151.2093),
    ("near equator",   2010, 6, 21, 12.000,  8.5000, 77.0000),
    ("Moscow",         1988, 6, 21,  0.500, 55.7558, 37.6173),
    ("Reykjavik 64N",  1995, 12, 15, 7.000, 64.1466, -21.9426),
]

TOL_ARCSEC = 0.01


def _ecl_from_ra(ra, eps):
    """Ecliptic longitude of the ecliptic point at this right ascension."""
    return D(m.atan2(m.sin(R(ra)) / m.cos(R(eps)), m.cos(R(ra)))) % 360


def _dec_of_lam(lam, eps):
    return D(m.asin(m.sin(R(eps)) * m.sin(R(lam))))


def placidus(ramc, lat, eps, iters=300):
    """The twelve tropical Placidus cusps, in house order 1..12."""
    mc = D(m.atan2(m.tan(R(ramc)), m.cos(R(eps)))) % 360
    if abs((mc - ramc + 180) % 360 - 180) > 90:
        mc = (mc + 180) % 360
    asc = D(m.atan2(m.cos(R(ramc)),
                    -(m.sin(R(ramc)) * m.cos(R(eps))
                      + m.tan(R(lat)) * m.sin(R(eps))))) % 360

    def solve(start, frac, nocturnal):
        ra = (ramc + start) % 360
        for _ in range(iters):
            lam = _ecl_from_ra(ra, eps)
            dec = _dec_of_lam(lam, eps)
            t = max(-1.0, min(1.0, m.tan(R(lat)) * m.tan(R(dec))))
            ad = D(m.asin(t))
            nxt = ((ramc + 180.0 - frac * (90.0 - ad)) if nocturnal
                   else (ramc + frac * (90.0 + ad))) % 360
            if abs((nxt - ra + 180) % 360 - 180) < 1e-13:
                ra = nxt
                break
            ra = nxt
        return _ecl_from_ra(ra, eps)

    c11 = solve(30, 1 / 3.0, False)
    c12 = solve(60, 2 / 3.0, False)
    c2 = solve(120, 2 / 3.0, True)
    c3 = solve(150, 1 / 3.0, True)
    return [asc, c2, c3, (mc + 180) % 360, (c11 + 180) % 360,
            (c12 + 180) % 360, (asc + 180) % 360, (c2 + 180) % 360,
            (c3 + 180) % 360, mc, c11, c12]


def main():
    print("Placidus cusps: independent semi-arc construction vs the engine\n")
    print(f"  {'chart':<16}{'latitude':>10}   max cusp difference")
    print("  " + "-" * 52)
    worst = 0.0
    failures = 0
    for label, Y, M, Dy, h, lat, lon in CASES:
        jd = swe.julday(Y, M, Dy, h)
        kp._setup()                       # KP ayanamsa, as the engine sets it
        cusps, ascmc = swe.houses_ex(jd, lat, lon, b'P', swe.FLG_SIDEREAL)
        ayan = swe.get_ayanamsa_ex_ut(jd, kp.EPHE_FLAG)[1]
        eps = swe.calc_ut(jd, swe.ECL_NUT, 0)[0][0]
        mine = placidus(ascmc[2], lat, eps)
        diffs = [abs(((a - ayan) - b + 180) % 360 - 180) * 3600
                 for a, b in zip(mine, cusps[:12])]
        d = max(diffs)
        worst = max(worst, d)
        ok = d <= TOL_ARCSEC
        if not ok:
            failures += 1
        print(f"  [{'OK  ' if ok else 'FAIL'}] {label:<10}{lat:>10.4f}   "
              f"{d:.6f} arcsec")

    print("\n  Structural invariants")
    struct_ok = True
    for label, Y, M, Dy, h, lat, lon in CASES:
        jd = swe.julday(Y, M, Dy, h)
        kp._setup()
        cusps, _ = swe.houses_ex(jd, lat, lon, b'P', swe.FLG_SIDEREAL)
        c = [kp._norm(x) for x in cusps[:12]]
        spans = [kp._norm(c[(i + 1) % 12] - c[i]) for i in range(12)]
        if abs(sum(spans) - 360.0) > 1e-6 or any(s <= 0 for s in spans):
            struct_ok = False
        if max(abs(kp._norm(c[(i + 6) % 12] - c[i]) - 180.0)
               for i in range(6)) > 1e-9:
            struct_ok = False
    print(f"  [{'OK  ' if struct_ok else 'FAIL'}] spans sum to 360, all "
          f"positive, opposite cusps exactly 180 apart")
    if not struct_ok:
        failures += 1

    print()
    if failures:
        print(f"CUSP VALIDATION FAILED - {failures} problem(s) above.")
        return 1
    print(f"CUSP VALIDATION PASSED - the engine's Placidus cusps match an")
    print(f"independent construction to within {worst:.6f} arcsec, at")
    print(f"latitudes from the equator to 64 degrees north.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
