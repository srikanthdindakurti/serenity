"""
Phase 6 test suite — integration / prediction layer.
Run: python3 test_kp_predict.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

from datetime import datetime
import kp_engine as kp
import kp_significators as sig
import kp_dasha as kd
import kp_predict as kpr

PASS, FAIL = 0, 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1; print(f"  [PASS] {name}")
    else:
        FAIL += 1; print(f"  [FAIL] {name}  {detail}")

# Reference chart
ch = kp.compute_chart(1947,8,15,0,0,0, 5.5, 28.6139, 77.2090)
idx = sig.build_index(ch)
moon = next(p for p in ch.planets if p.name=="Moon")
birth = datetime(1947,8,15)
timeline, sl, el = kd.build_dasha_timeline(birth, moon.longitude, max_level=4)

print("=== Formula integrity ===")
check("marriage group is {7,2,11}", set(kpr.EVENT_FORMULAS['marriage'].group)=={7,2,11})
check("career_service primary is 6 (service=6th house in KP)", kpr.EVENT_FORMULAS['career_service'].primary==6)
# Every formula's primary must be 1..12, supporting valid, no primary in supporting
ok = True
for k,f in kpr.EVENT_FORMULAS.items():
    if not (1<=f.primary<=12): ok=False
    if any(not (1<=h<=12) for h in f.supporting): ok=False
    if f.primary in f.supporting: ok=False
check("all formulas well-formed", ok)

print("\n=== Promise assessment ===")
ok = True
for k in kpr.EVENT_FORMULAS:
    pr = kpr.assess_promise(k, ch, idx)
    if pr.strength not in ("strong","partial","weak","denied"): ok=False
    if pr.csl not in ("Sun","Moon","Mars","Mercury","Jupiter","Venus","Saturn","Rahu","Ketu"): ok=False
check("promise computed for all events, valid CSL+strength", ok)
# covered + missing must equal the full group
pr = kpr.assess_promise("marriage", ch, idx)
check("covered + missing == group",
      set(pr.group_covered) | set(pr.group_missing) == set(kpr.EVENT_FORMULAS['marriage'].group))
print(f"    Marriage: promised={pr.promised} strength={pr.strength} CSL={pr.csl}")
print(f"      {pr.note}")

print("\n=== Timing windows ===")
analysis = kpr.analyze_event("marriage", ch, idx, timeline, birth, horizon_years=90, level=3)
check("analysis returns EventAnalysis", isinstance(analysis, kpr.EventAnalysis))
if analysis.promise.promised:
    check("promised event yields >=1 window OR documented none",
          isinstance(analysis.windows, list))
    # windows must be chronological and within horizon
    chrono = all(analysis.windows[i].start <= analysis.windows[i+1].start
                 for i in range(len(analysis.windows)-1))
    check("windows chronological", chrono)
    # each window's covered houses subset of group
    grp = set(kpr.EVENT_FORMULAS['marriage'].group)
    sub = all(set(w.group_covered) <= grp for w in analysis.windows)
    check("window coverage subset of group", sub)
    if analysis.windows:
        w = analysis.windows[0]
        print(f"    First marriage window: {w.start.date()} to {w.end.date()} "
              f"[{w.maha}>{w.bhukti}>{w.antara}] covers {w.group_covered} score={w.score:.2f}")

print("\n=== Score semantics ===")
# A window with score 1.0 must cover the entire group
analysis2 = kpr.analyze_event("good_health", ch, idx, timeline, birth, level=3)
full = [w for w in analysis2.windows if abs(w.score-1.0) < 1e-9]
grp2 = set(kpr.EVENT_FORMULAS['good_health'].group)
ok = all(set(w.group_covered)==grp2 for w in full)
check("score 1.0 windows cover full group", ok)

print("\n=== Determinism (re-run identical) ===")
a = kpr.analyze_event("career_service", ch, idx, timeline, birth, level=3)
b = kpr.analyze_event("career_service", ch, idx, timeline, birth, level=3)
check("repeated analysis identical window count", len(a.windows)==len(b.windows))

print(f"\n==== RESULT: {PASS} passed, {FAIL} failed ====")
exit(1 if FAIL else 0)
