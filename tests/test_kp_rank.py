"""
Phase 6.5 test suite — window ranking / accuracy refinement.
Run: python3 test_kp_rank.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

from datetime import datetime
import kp_engine as kp
import kp_significators as sig
import kp_dasha as kd
import kp_predict as kpr
import kp_rank as kr

PASS, FAIL = 0, 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1; print(f"  [PASS] {name}")
    else:
        FAIL += 1; print(f"  [FAIL] {name}  {detail}")

ch = kp.compute_chart(1947,8,15,0,0,0, 5.5, 28.6139, 77.2090)
idx = sig.build_index(ch)
moon = next(p for p in ch.planets if p.name=="Moon")
birth = datetime(1947,8,15)
timeline,_,_ = kd.build_dasha_timeline(birth, moon.longitude, max_level=4)

print("=== Ranking reduces candidate count ===")
base = kpr.analyze_event("marriage", ch, idx, timeline, birth, horizon_years=80, level=3)
ranked = kr.analyze_event_ranked("marriage", ch, idx, timeline, birth, horizon_years=80, level=3)
print(f"    raw windows: {len(base.windows)}  ->  strong windows: {len(ranked.strong)}")
check("strong windows fewer than raw", len(ranked.strong) <= len(base.windows))
check("strong windows is a strict filter", len(ranked.strong) < len(base.windows))

print("\n=== Score bounds and ordering ===")
ok = all(0.0 <= r.score <= 1.0 for r in ranked.all_ranked)
check("all scores in [0,1]", ok)
sorted_ok = all(ranked.all_ranked[i].score >= ranked.all_ranked[i+1].score
                for i in range(len(ranked.all_ranked)-1))
check("all_ranked sorted strongest first", sorted_ok)

print("\n=== Strong windows meet the KP bar ===")
ok = True
for r in ranked.strong:
    n = 3 if r.antara else 2
    if r.group_levels < n: ok=False         # every level signifies the group
    if r.primary_levels < 1: ok=False        # at least one signifies primary
    if r.score < 0.75: ok=False
check("every strong window: all levels signify group, >=1 primary, score>=0.75", ok)

print("\n=== Denied events produce no strong windows ===")
ranked_all = [kr.analyze_event_ranked(k, ch, idx, timeline, birth, level=3)
              for k in kpr.EVENT_FORMULAS]
denied = [r for r in ranked_all if not r.promise.promised]
check("no denied event has strong windows (at least one is denied)",
      denied and all(len(r.strong) == 0 for r in denied))

print("\n=== A strong window outscores a weak one ===")
if ranked.all_ranked:
    top = ranked.all_ranked[0]
    bottom = ranked.all_ranked[-1]
    check("top score >= bottom score", top.score >= bottom.score)
    # top should signify primary at >=1 level
    check("top window signifies primary house", top.primary_levels >= 1,
          f"primary_levels={top.primary_levels}")

print("\n=== Determinism ===")
a = kr.analyze_event_ranked("marriage", ch, idx, timeline, birth, level=3)
b = kr.analyze_event_ranked("marriage", ch, idx, timeline, birth, level=3)
check("repeated ranking identical", len(a.strong)==len(b.strong) and
      [w.score for w in a.strong]==[w.score for w in b.strong])

print("\n--- Sample strong marriage windows (India 1947 chart) ---")
for r in ranked.strong[:6]:
    print(f"    {r.start.date()} -> {r.end.date()}  "
          f"{r.maha}>{r.bhukti}>{r.antara}  score={r.score}  "
          f"primaryLvls={r.primary_levels} covers={r.group_covered}")

print(f"\n==== RESULT: {PASS} passed, {FAIL} failed ====")
exit(1 if FAIL else 0)
