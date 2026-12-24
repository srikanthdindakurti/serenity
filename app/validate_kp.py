"""Serenity - validate the KP lord chain against an independent reference.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/validate_kp.py

Rebuilds the nakshatra / pada / sub / sub-sub mathematics from the textbook
definitions in EXACT rational arithmetic, sharing no code with kp_engine, and
diffs the two. Agreement is then real evidence rather than the same mistake
made twice.

Coverage: 200,000 random longitudes, every nakshatra and pada boundary, all
243 sub boundaries and all 2187 sub-sub boundaries, each probed one ulp
either side, the 249 horary starts typed as degrees, minutes and seconds,
plus table-integrity invariants and the 249-row horary table.

One rule is the engine's own: a point less than a billionth of a degree under
a boundary counts as on it, because an angle from a book (3 deg 40 min) often
becomes a float a hair too low.

Exit code 0 = everything agrees.
"""

import os
import sys
import math
import random
from fractions import Fraction as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kp_engine as kp                                    # noqa: E402

VIM = [("Ketu", 7), ("Venus", 20), ("Sun", 6), ("Moon", 10), ("Mars", 7),
       ("Rahu", 18), ("Jupiter", 16), ("Saturn", 19), ("Mercury", 17)]
NAMES = [n for n, _ in VIM]
YEARS = dict(VIM)
NAK = F(360, 27)
PADA = NAK / 4
NAK_NAMES = [n for n, _ in kp.NAKSHATRAS]
SIGN_NAMES = [s for s, _ in kp.SIGNS]
SIGN_LORDS = [l for _, l in kp.SIGNS]


def _ref_segments():
    segs = []
    for ni in range(27):
        star = NAMES[ni % 9]
        base = ni * NAK
        cursor = F(0)
        i = NAMES.index(star)
        for k in range(9):
            lord = NAMES[(i + k) % 9]
            span = NAK * F(YEARS[lord], 120)
            segs.append((base + cursor, base + cursor + span, ni, star, lord))
            cursor += span
        assert base + cursor == (ni + 1) * NAK
    return segs


SEGS = _ref_segments()


def ref_chain(lon_float):
    """Reference chain, computed in exact arithmetic from the float given."""
    lon = F(lon_float) % 360
    si = int(lon // 30)
    ni = int(lon // NAK)
    pada = int((lon - ni * NAK) // PADA) + 1
    sub = star = start = end = None
    for s, e, sni, sstar, slord in SEGS:
        if s <= lon < e:
            sub, star, start, end = slord, sstar, s, e
            assert sni == ni
            break
    j = NAMES.index(sub)
    cursor, span, subsub = start, end - start, None
    for k in range(9):
        lord = NAMES[(j + k) % 9]
        w = span * F(YEARS[lord], 120)
        if lon < cursor + w:
            subsub = lord
            break
        cursor += w
    return {"sign": SIGN_NAMES[si], "sign_lord": SIGN_LORDS[si],
            "nakshatra": NAK_NAMES[ni], "pada": pada, "star_lord": star,
            "sub_lord": sub, "sub_sub_lord": subsub or NAMES[(j + 8) % 9]}


def engine_chain(lon):
    c = kp.resolve_lords(lon)
    return {"sign": c.sign, "sign_lord": c.sign_lord, "nakshatra": c.nakshatra,
            "pada": c.nak_pada, "star_lord": c.star_lord,
            "sub_lord": c.sub_lord, "sub_sub_lord": c.sub_sub_lord}


HAIR = F(1, 10 ** 9)


def compare(values, label):
    bad = []
    for lon in values:
        g, r = engine_chain(lon), ref_chain(F(lon) + HAIR)
        if g != r:
            bad.append((lon, {k: (g[k], r[k]) for k in r if g[k] != r[k]}))
    mark = "OK  " if not bad else "FAIL"
    print(f"  [{mark}] {label:<44} {len(values):>8,} values")
    for lon, d in bad[:5]:
        print(f"           {lon!r}: {d}")
    if len(bad) > 5:
        print(f"           ... and {len(bad)-5} more")
    return len(bad)


def main():
    failures = 0
    print("Lord chain vs independent exact reference")

    random.seed(20260814)
    failures += compare([random.uniform(0, 360) for _ in range(200000)],
                        "random longitudes")

    span = 360.0 / 27.0
    edges = []
    for n in range(27):
        for q in range(4):
            e = n * span + q * (span / 4)
            edges += [e, math.nextafter(e, 400.0), math.nextafter(e, -1.0)]
    failures += compare([e % 360 for e in edges],
                        "nakshatra + pada boundaries +/- 1 ulp")

    subs = []
    for seg in kp._SUB_TABLE:
        subs += [seg.start, math.nextafter(seg.start, 400.0),
                 math.nextafter(seg.start, -1.0)]
    failures += compare([x % 360 for x in subs],
                        "243 sub boundaries +/- 1 ulp")

    ss = []
    for st in kp._SUBSUB_STARTS:
        ss += [st, math.nextafter(st, 400.0), math.nextafter(st, -1.0)]
    failures += compare([x % 360 for x in ss],
                        "2187 sub-sub boundaries +/- 1 ulp")

    failures += compare([0.0, 1e-13, 30.0, 180.0, 359.9999999999999],
                        "wrap and sign extremes")

    # Every horary division begins at a whole second of arc.
    typed = 0
    for r in kp._HORARY_249:
        sec = round(r["start"] * 3600)
        lon = sec // 3600 + sec // 60 % 60 / 60 + sec % 60 / 3600
        typed += engine_chain(lon) == ref_chain(F(sec, 3600))
    print(f"  [{'OK  ' if typed == 249 else 'FAIL'}] "
          f"{'249 starts typed as degrees, minutes, seconds':<44} {typed:>8,} right")
    failures += 249 - typed

    print("\nTable integrity")
    checks = [
        ("243 sub segments", len(kp._SUB_TABLE) == 243),
        ("2187 sub-sub boundaries", len(kp._SUBSUB_STARTS) == 2187),
        ("sub-sub boundaries sorted", kp._SUBSUB_STARTS == sorted(kp._SUBSUB_STARTS)),
        ("sub-sub boundaries unique", len(set(kp._SUBSUB_STARTS)) == 2187),
        ("249 horary rows", len(kp._HORARY_249) == 249),
    ]
    prev, tiles = 0.0, True
    for r in kp._HORARY_249:
        if abs(r["start"] - prev) > 1e-9:
            tiles = False
        prev = r["end"]
    checks.append(("horary rows tile 0-360 with no gaps",
                   tiles and abs(prev - 360.0) < 1e-9))
    checks.append(("every horary row within one sign",
                   all(int((r["start"] + 1e-9) // 30) == int((r["end"] - 1e-9) // 30)
                       for r in kp._HORARY_249)))
    for label, ok in checks:
        print(f"  [{'OK  ' if ok else 'FAIL'}] {label}")
        if not ok:
            failures += 1

    print()
    if failures:
        print(f"VALIDATION FAILED - {failures} problem(s) above.")
        return 1
    print("VALIDATION PASSED - the engine agrees with exact arithmetic")
    print("everywhere tested, including every boundary to within one ulp.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
