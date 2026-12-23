"""Check: Moon nakshatra segments used for transit triggers.

Proves, over several independent multi-month spans and a range of timezone
offsets, that:

  1. Segments TILE the scanned range with no gap and no overlap -- the egress
     of one star is exactly the ingress of the next.
  2. Every reported boundary is a real nakshatra boundary: one second inside
     the segment the Moon is in the segment's nakshatra, and one second past
     the egress it is in the next one.
  3. Only the FIRST segment may carry partial_start and only the LAST may carry
     partial_end, and those flags agree with the reported boundaries.
  4. Every full pass lasts between 20.5 and 28.5 hours -- the physical range
     for the Moon's speed. A partial segment now reports its TRUE length, so
     this applies to every segment, which is the whole point of the change.
  5. trigger_days_for_window returns hits in chronological order.

Run:
  ssh root@<host> "/opt/serenity_kp/venv/bin/python3 \
      /opt/serenity_kp/app/check_transit_windows.py"

Exits non-zero on any failure.
"""

import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kp_engine as kp
import kp_transit as ktr

FAILS = []
CHECKS = 0

MIN_HOURS = 20.5
MAX_HOURS = 28.5
SEC = timedelta(seconds=1)


def check(cond, msg):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)


def star_at(dt, tz):
    lon = ktr._moon_lon(dt, tz)
    nak_i, _, _ = kp.nakshatra_of(lon)
    return nak_i


def run_span(label, start, end, tz):
    segs = ktr.moon_star_segments_detailed(start, end, tz)
    check(len(segs) > 0, f"{label}: no segments returned")
    if not segs:
        return

    # 1. contiguity
    for a, b in zip(segs, segs[1:]):
        check(a.end == b.start,
              f"{label}: gap/overlap between {a.end} and {b.start}")

    # coverage of the requested range
    check(segs[0].start <= start,
          f"{label}: first segment starts {segs[0].start} after range start {start}")
    check(segs[-1].end >= end,
          f"{label}: last segment ends {segs[-1].end} before range end {end}")

    for i, s in enumerate(segs):
        tag = f"{label}: seg {i} ({s.start} -> {s.end}, {s.star_lord})"

        # 2. boundaries are real nakshatra boundaries
        check(star_at(s.start + SEC, tz) == s.nak_index,
              f"{tag}: one second after ingress the Moon is not in nakshatra "
              f"{s.nak_index}")
        check(star_at(s.end - SEC, tz) == s.nak_index,
              f"{tag}: one second before egress the Moon is not in nakshatra "
              f"{s.nak_index}")
        check(star_at(s.end + SEC, tz) == (s.nak_index + 1) % 27,
              f"{tag}: one second after egress the Moon is not in the next "
              f"nakshatra")

        # star lord must match the nakshatra table
        check(s.star_lord == kp.NAKSHATRAS[s.nak_index][1],
              f"{tag}: star lord does not match the nakshatra table")

        # 3. partial flags
        check(s.partial_start == (s.start < start),
              f"{tag}: partial_start={s.partial_start} disagrees with boundary")
        check(s.partial_end == (s.end > end),
              f"{tag}: partial_end={s.partial_end} disagrees with boundary")
        if i > 0:
            check(not s.partial_start,
                  f"{tag}: only the first segment may be partial at the start")
        if i < len(segs) - 1:
            check(not s.partial_end,
                  f"{tag}: only the last segment may be partial at the end")

        # 4. physical duration, on the TRUE window
        hrs = (s.end - s.start).total_seconds() / 3600.0
        check(MIN_HOURS <= hrs <= MAX_HOURS,
              f"{tag}: duration {hrs:.2f}h outside {MIN_HOURS}-{MAX_HOURS}h")
        check(abs(s.hours - round(hrs, 2)) < 0.02,
              f"{tag}: reported hours {s.hours} != measured {hrs:.2f}")

    print(f"  {label}: {len(segs)} segments, "
          f"{segs[0].start:%Y-%m-%d %H:%M} -> {segs[-1].end:%Y-%m-%d %H:%M}, "
          f"partial start={segs[0].partial_start} end={segs[-1].partial_end}")


def run_ordering(tz):
    """trigger_days_for_window must return chronologically."""
    start = datetime(2027, 1, 15, 9, 40)
    end = start + timedelta(days=150)
    sigs = {"Venus", "Mars", "Jupiter", "Moon", "Saturn"}
    hits = ktr.trigger_days_for_window(sigs, start, end, tz, max_hits=6)
    check(len(hits) > 0, "ordering: no hits produced for a broad significator set")
    for a, b in zip(hits, hits[1:]):
        check(a.start <= b.start,
              f"ordering: hits out of sequence, {a.start} before {b.start}")
    # legacy keyword must still work
    legacy = ktr.trigger_days_for_window(sigs, start, end, tz, max_days=6)
    check(len(legacy) == len(hits), "ordering: max_days alias changed the result")
    print(f"  ordering: {len(hits)} hits, chronological, max_days alias intact")


def run_compat(tz):
    """The old 4-tuple view must still tile the scanned range, clipped."""
    start = datetime(2026, 11, 3, 21, 5)
    end = start + timedelta(days=40)
    tup = ktr.moon_star_segments(start, end, tz)
    check(tup[0][0] == start, "compat: clipped view does not start at range start")
    check(tup[-1][1] == end, "compat: clipped view does not end at range end")
    for a, b in zip(tup, tup[1:]):
        check(a[1] == b[0], f"compat: gap between {a[1]} and {b[0]}")
    check(all(len(x) == 4 for x in tup), "compat: tuple shape changed")
    print(f"  compat: {len(tup)} clipped 4-tuples, contiguous")


def main():
    print(f"ephemeris in use: {kp.ephemeris_in_use()}")
    print("Moon star segments")

    spans = [
        ("IST 2026 Q4", datetime(2026, 10, 1, 0, 0), 95, 5.5),
        ("IST mid-month start", datetime(2027, 3, 17, 14, 26), 70, 5.5),
        ("IST leap-year span", datetime(2028, 2, 20, 6, 0), 45, 5.5),
        ("UTC", datetime(2027, 6, 5, 0, 0), 60, 0.0),
        ("UTC-08:00", datetime(2027, 8, 11, 23, 59), 60, -8.0),
        ("UTC+13:00", datetime(2027, 9, 2, 3, 30), 60, 13.0),
        ("Nepal +05:45", datetime(2027, 5, 9, 12, 0), 45, 5.75),
    ]
    for label, start, days, tz in spans:
        run_span(label, start, start + timedelta(days=days), tz)

    print("Ordering and back-compatibility")
    run_ordering(5.5)
    run_compat(5.5)

    print()
    if FAILS:
        print(f"FAIL — {len(FAILS)} of {CHECKS} checks failed:")
        for f in FAILS[:40]:
            print("  -", f)
        if len(FAILS) > 40:
            print(f"  ... and {len(FAILS) - 40} more")
        sys.exit(1)
    print(f"PASS — {CHECKS} checks, no failures.")


if __name__ == "__main__":
    main()
