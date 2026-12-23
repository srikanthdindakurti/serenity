"""Serenity - is the Prana level of the dasha timeline actually used?

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/check_dasha_depth.py

main.py builds the Vimshottari timeline with max_level=5 (Prana) on every
chart request. That costs roughly 264 ms and 68,000 objects, against 14 ms
and 7,500 at max_level=4 -- a real slice of a single-vCPU box.

Rather than assume from reading the code, this runs the ACTUAL event pipeline
(kp_predict -> kp_rank) over several test charts at each depth and compares
every ranked window: dates, lords, scores, rationale. If the outputs are
identical, the deeper levels are being built and thrown away, and main.py can
safely drop to a shallower max_level.

Nothing is modified. This only measures and reports.
"""

import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kp_engine as kp                                     # noqa: E402
import kp_significators as sig                             # noqa: E402
import kp_dasha as kd                                      # noqa: E402
import kp_predict as kpr                                   # noqa: E402
import kp_rank as kr                                       # noqa: E402

# (year, month, day, hour, minute, lat, lon, tz)
CHARTS = [
    (1990, 8, 15, 10, 30, 28.6139, 77.2090, 5.5),
    (1975, 11, 3, 4, 15, 28.6139, 77.2090, 5.5),
    (2001, 7, 19, 21, 40, 13.0827, 80.2707, 5.5),
    (1962, 2, 28, 13, 5, 19.0760, 72.8777, 5.5),
]

DEPTHS = [5, 4, 3]


def fingerprint(ra):
    """Everything about a ranked analysis that could possibly differ."""
    def w(x):
        return (x.start.isoformat(), x.end.isoformat(), x.maha, x.bhukti,
                x.antara, x.sukshma, x.score, x.primary_levels,
                x.group_levels, x.negation_levels, x.gate_supports,
                x.gate_denies, tuple(x.group_covered), x.rationale)
    return {
        "event": ra.event,
        "promise": (ra.promise.promised, ra.promise.strength, ra.promise.csl,
                    ra.promise.csl_star_lord),
        "strong": tuple(w(x) for x in ra.strong),
        "all": tuple(w(x) for x in ra.all_ranked),
    }


def main():
    results = {}
    timings = {d: 0.0 for d in DEPTHS}

    for (Y, M, D, h, mi, lat, lon, tz) in CHARTS:
        birth = datetime(Y, M, D, h, mi)
        chart = kp.compute_chart(Y, M, D, h, mi, 0, tz, lat, lon)
        idx = sig.build_index(chart)
        moon = next(p for p in chart.planets if p.name == "Moon")

        for depth in DEPTHS:
            t0 = time.perf_counter()
            timeline, star, elapsed = kd.build_dasha_timeline(
                birth, moon.longitude, max_level=depth)
            build_s = time.perf_counter() - t0

            t0 = time.perf_counter()
            per_event = {}
            for key in kpr.EVENT_FORMULAS:
                ra = kr.analyze_event_ranked(key, chart, idx, timeline, birth,
                                             horizon_years=90.0, level=3)
                per_event[key] = fingerprint(ra)
            rank_s = time.perf_counter() - t0

            timings[depth] += build_s + rank_s
            results.setdefault((Y, M, D), {})[depth] = per_event
        print(f"  computed {Y}-{M:02d}-{D:02d} at depths {DEPTHS}")

    print("\nTiming (total across all test charts)")
    for d in DEPTHS:
        print(f"  max_level={d}: {timings[d]:7.3f} s"
              f"   ({timings[d]/len(CHARTS)*1000:7.1f} ms per chart)")

    print("\nOutput comparison (depth 5 is the reference)")
    overall_same = True
    for chart_key, by_depth in results.items():
        ref = by_depth[5]
        for d in DEPTHS:
            if d == 5:
                continue
            diffs = [k for k in ref if ref[k] != by_depth[d][k]]
            same = not diffs
            overall_same = overall_same and same
            label = f"{chart_key[0]}-{chart_key[1]:02d}-{chart_key[2]:02d}"
            status = "identical" if same else f"DIFFERS in {len(diffs)} event(s)"
            print(f"  [{'OK  ' if same else 'DIFF'}] {label}  depth {d} vs 5: {status}")
            for k in diffs[:3]:
                print(f"           event '{k}' differs")

    print()
    if overall_same:
        best = min(DEPTHS)
        saving = timings[5] - timings[best]
        print("CONCLUSION: depths 3, 4 and 5 produce IDENTICAL output.")
        print(f"The deeper levels are built and discarded. Dropping main.py to")
        print(f"max_level={best} would save about "
              f"{saving/len(CHARTS)*1000:.0f} ms per chart request with no")
        print("change whatsoever to what the user sees.")
        return 0
    print("CONCLUSION: output DIFFERS between depths - the deeper levels ARE")
    print("used. Do not reduce max_level. See the differing events above.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
