"""
Phase 5 test suite — Vimshottari dasha timeline.
Run: python3 test_kp_dasha.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

from datetime import datetime
import kp_engine as kp
import kp_dasha as kd

PASS, FAIL = 0, 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1; print(f"  [PASS] {name}")
    else:
        FAIL += 1; print(f"  [FAIL] {name}  {detail}")

# Reference chart: India 15-Aug-1947 00:00 IST, Delhi
ch = kp.compute_chart(1947,8,15,0,0,0, 5.5, 28.6139, 77.2090)
moon = next(p for p in ch.planets if p.name=="Moon")
birth = datetime(1947,8,15,0,0,0)

timeline, start_lord, elapsed = kd.build_dasha_timeline(birth, moon.longitude, max_level=4)

print("=== Balance at birth ===")
# Moon in Pushya (lord Saturn). So the first Mahadasha must be Saturn.
check("first Maha lord = Saturn (Moon in Pushya)", start_lord == "Saturn",
      f"got {start_lord}")
check("elapsed fraction in [0,1]", 0.0 <= elapsed <= 1.0, f"{elapsed}")
check("first maha lord in timeline[0]", timeline[0].lord == "Saturn")

print("\n=== Timeline structure ===")
mahas = kd.flatten(timeline, level=1)
check("maha sequence follows Vimshottari order",
      [m.lord for m in mahas[:4]] == kd._order_from("Saturn")[:4],
      str([m.lord for m in mahas[:4]]))
# Each maha (except the partial first) length matches its allotted years
full = mahas[1]  # second maha = Mercury, full 17 yrs
yrs = (full.end - full.start).days / kd.DAYS_PER_YEAR
check("2nd maha (Mercury) ~17 years", abs(yrs - 17) < 0.05, f"{yrs:.3f}")

# Bhukti within a maha: first bhukti lord == maha lord
check("first bhukti lord == maha lord", mahas[1].children[0].lord == "Mercury")
# Sum of bhukti years == maha years
bsum = sum((b.end-b.start).days for b in mahas[1].children)/kd.DAYS_PER_YEAR
check("bhuktis sum to maha length", abs(bsum - 17) < 0.05, f"{bsum:.3f}")

print("\n=== Four levels present ===")
m = mahas[1]
check("Maha has Bhukti children", len(m.children) == 9)
check("Bhukti has Antara children", len(m.children[0].children) == 9)
check("Antara has Sukshma children", len(m.children[0].children[0].children) == 9)

print("\n=== Active dasha lookup ===")
# AstroSage states India was in Moon Maha / Jupiter Bhukti around 2019.
chain = kd.find_active(timeline, datetime(2019,8,15))
labels = [f"{c.lord}({c.label()})" for c in chain]
print("    Active 2019-08-15:", " > ".join(labels))
check("active chain has 4 levels", len(chain) == 4)
# The documented running period in 2019 was Moon maha, Jupiter bhukti.
maha_lord = chain[0].lord if chain else None
check("2019 Mahadasha = Moon (matches AstroSage)", maha_lord == "Moon",
      f"got {maha_lord}")

print("\n=== Continuity / no gaps ===")
ok = all(abs((mahas[i].end - mahas[i+1].start).total_seconds()) < 1
         for i in range(len(mahas)-1))
check("no gaps between mahadashas", ok)
# Bhukti continuity inside a maha
m = mahas[2]
okb = all(abs((m.children[i].end - m.children[i+1].start).total_seconds()) < 1
          for i in range(len(m.children)-1))
check("no gaps between bhuktis", okb)

print(f"\n==== RESULT: {PASS} passed, {FAIL} failed ====")
exit(1 if FAIL else 0)
