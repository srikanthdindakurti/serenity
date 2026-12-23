"""Serenity - validate the Vimshottari dasha timeline.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/validate_dasha.py

Checks the timeline against the textbook definition, computed independently
in exact rational arithmetic:

  balance at birth  = (1 - fraction of birth nakshatra traversed) x lord's years
  maha sequence     = Vimshottari order starting at the Moon's star lord
  sub-period length = parent_length x (sub lord's years / 120)
  sub-period order  = starts at the parent lord, then Vimshottari order

plus the structural properties that must hold however it is computed:
periods contiguous with no gaps or overlaps, children exactly filling their
parent, the partial first mahadasha containing birth, and find_active
agreeing with the tree it is searching.

Exit code 0 = everything agrees.
"""

import os
import sys
import random
from datetime import datetime, timedelta
from fractions import Fraction as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kp_engine as kp                                     # noqa: E402
import kp_dasha as kd                                      # noqa: E402

VIM = [("Ketu", 7), ("Venus", 20), ("Sun", 6), ("Moon", 10), ("Mars", 7),
       ("Rahu", 18), ("Jupiter", 16), ("Saturn", 19), ("Mercury", 17)]
NAMES = [n for n, _ in VIM]
YEARS = dict(VIM)
NAK = F(360, 27)
DAY = F(36525, 100)          # 365.25 days per dasha year, exactly

TOL_SEC = 1.0                # allowed drift when comparing dates, in seconds


def ref_balance(moon_lon):
    """Star lord and remaining years of the first mahadasha, exactly."""
    lon = F(moon_lon) % 360
    ni = int(lon // NAK)
    star = NAMES[ni % 9]
    elapsed = (lon - ni * NAK) / NAK
    return star, (1 - elapsed) * YEARS[star]


def order_from(lord):
    i = NAMES.index(lord)
    return NAMES[i:] + NAMES[:i]


def seconds(a, b):
    return abs((a - b).total_seconds())


def check(label, ok, detail="", failures=None):
    print(f"  [{'OK  ' if ok else 'FAIL'}] {label}")
    if not ok and detail:
        print(f"           {detail}")
    if not ok and failures is not None:
        failures.append(label)
    return ok


def main():
    fails = []
    random.seed(20260815)

    print("Balance at birth vs exact arithmetic")
    worst_bal = 0.0
    worst_lord = True
    probes = [n * float(NAK) for n in range(27)]
    probes += [n * float(NAK) + 1e-9 for n in range(27)]
    probes += [random.uniform(0, 360) for _ in range(20000)]
    for lon in probes:
        lon %= 360.0
        star, elapsed, rem = kd._moon_balance(lon)
        rstar, rrem = ref_balance(lon)
        if star != rstar:
            worst_lord = False
        worst_bal = max(worst_bal, abs(rem - float(rrem)))
    check(f"star lord matches on all {len(probes):,} probes", worst_lord,
          failures=fails)
    check(f"balance years match (max diff {worst_bal:.2e} yr "
          f"= {worst_bal*365.25*86400:.3f} s)", worst_bal < 1e-9, failures=fails)

    print("\nTimeline structure")
    birth = datetime(1990, 8, 15, 10, 30)
    moon = 49.027
    timeline, star, elapsed = kd.build_dasha_timeline(birth, moon, max_level=4)

    check("first mahadasha lord is the Moon's star lord",
          timeline[0].lord == star, failures=fails)
    check("maha sequence follows Vimshottari order",
          [m.lord for m in timeline[:9]] == order_from(star)[:9],
          f"got {[m.lord for m in timeline[:9]]}", fails)

    rstar, rrem = ref_balance(moon)
    want_end = birth + timedelta(days=float(rrem * DAY))
    check(f"first maha ends at the exact balance ({float(rrem):.6f} yr)",
          seconds(timeline[0].end, want_end) < TOL_SEC,
          f"engine {timeline[0].end}, exact {want_end}", fails)

    ok = all(seconds(timeline[i].end, timeline[i + 1].start) < 1e-6
             for i in range(len(timeline) - 1))
    check("mahadashas are contiguous (no gaps or overlaps)", ok, failures=fails)

    ok = True
    for m in timeline[1:10]:
        want = timedelta(days=float(F(YEARS[m.lord]) * DAY))
        if seconds(m.start + want, m.end) > TOL_SEC:
            ok = False
    check("full mahadasha lengths equal lord's years x 365.25 days", ok,
          failures=fails)

    print("\nSub-period proportions and coverage")
    ok_prop = ok_order = ok_fill = True
    for m in timeline[1:6]:                     # full mahas only
        span = (m.end - m.start).total_seconds()
        if [c.lord for c in m.children] != order_from(m.lord):
            ok_order = False
        tot = 0.0
        for c in m.children:
            cs = (c.end - c.start).total_seconds()
            tot += cs
            if abs(cs / span - YEARS[c.lord] / 120) > 1e-9:
                ok_prop = False
            gs = (c.end - c.start).total_seconds()
            if c.children:
                if [g.lord for g in c.children] != order_from(c.lord):
                    ok_order = False
                if abs(sum((g.end - g.start).total_seconds()
                           for g in c.children) - gs) > 1.0:
                    ok_fill = False
        if abs(tot - span) > 1.0:
            ok_fill = False
    check("sub-period length = parent x (years/120)", ok_prop, failures=fails)
    check("sub-period order starts at the parent lord", ok_order, failures=fails)
    check("children exactly fill their parent", ok_fill, failures=fails)

    print("\nPartial first mahadasha")
    kids = timeline[0].children
    check("first maha has sub-periods", bool(kids), failures=fails)
    if kids:
        containing = [c for c in kids if c.start <= birth < c.end]
        check("exactly one sub-period contains the moment of birth",
              len(containing) == 1, f"found {len(containing)}", fails)
        check("sub-periods run to the end of the mahadasha",
              seconds(kids[-1].end, timeline[0].end) < TOL_SEC,
              f"last child ends {kids[-1].end}, maha ends {timeline[0].end}",
              fails)
        ok = all(seconds(kids[i].end, kids[i + 1].start) < 1e-6
                 for i in range(len(kids) - 1))
        check("first maha's sub-periods are contiguous", ok, failures=fails)

    print("\nfind_active agrees with the tree")
    ok = True
    for _ in range(400):
        when = birth + timedelta(days=random.uniform(0, 120 * 365.25) * 0.95)
        chain = kd.find_active(timeline, when, depth=4)
        if not chain:
            ok = False
            break
        for node in chain:
            if not (node.start <= when < node.end):
                ok = False
        for a, b in zip(chain, chain[1:]):
            if b not in a.children:
                ok = False
    check("active chain is nested and contains the queried moment", ok,
          failures=fails)

    print("\nCoverage across many births")
    ok_span = ok_start = True
    for _ in range(60):
        y = random.randint(1930, 2010)
        b = datetime(y, random.randint(1, 12), random.randint(1, 28),
                     random.randint(0, 23), random.randint(0, 59))
        ml = random.uniform(0, 360)
        tl, st, el = kd.build_dasha_timeline(b, ml, max_level=2)
        if tl[0].start != b:
            ok_start = False
        if (tl[-1].end - b).days < 120 * 365:
            ok_span = False
        rs, rr = ref_balance(ml)
        if tl[0].lord != rs:
            ok_start = False
        if seconds(tl[0].end, b + timedelta(days=float(rr * DAY))) > TOL_SEC:
            ok_start = False
    check("60 random births: timeline starts at birth with the right lord",
          ok_start, failures=fails)
    check("60 random births: timeline spans at least 120 years", ok_span,
          failures=fails)

    print()
    if fails:
        print(f"DASHA VALIDATION FAILED - {len(fails)} check(s): "
              f"{'; '.join(fails)}")
        return 1
    print("DASHA VALIDATION PASSED - balance, sequence, proportions,")
    print("contiguity and the partial first mahadasha all agree with")
    print("exact arithmetic.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
