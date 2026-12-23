"""
KP Engine Test Suite — Phase 1 + 2 regression gate.
Run with: python3 test_kp_engine.py
Every test must pass before building Phase 3+ on top of this foundation.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))


import kp_engine as kp

PASS, FAIL = 0, 0

def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}")


print("=== 1. Sub-lord (249) table integrity ===")
tbl = kp._SUB_TABLE
check("243 raw sub segments", len(tbl) == 243)
check("table starts at 0", abs(tbl[0].start) < 1e-9)
check("table ends at 360", abs(tbl[-1].end - 360.0) < 1e-9)
gaps = [i for i in range(len(tbl)-1) if abs(tbl[i].end - tbl[i+1].start) > 1e-9]
check("no gaps between segments", len(gaps) == 0)
# Each nakshatra's 9 subs sum to exactly 13.3333 deg
nak0 = tbl[8].end - tbl[0].start
check("nakshatra span = 13.3333deg", abs(nak0 - kp.NAKSHATRA_SPAN) < 1e-9)
# Vimshottari proportion: Ketu sub in Ashwini = 7/120*13.3333 = 0.7778 deg
ketu_sub = tbl[0].end - tbl[0].start
check("Ketu sub span correct", abs(ketu_sub - (7/120)*kp.NAKSHATRA_SPAN) < 1e-9)


print("\n=== 2. Lord-chain anchor points ===")
c = kp.resolve_lords(0.0001)
check("0 Aries -> Aries/Ashwini/Ketu/Ketu",
      c.sign=="Aries" and c.nakshatra=="Ashwini"
      and c.star_lord=="Ketu" and c.sub_lord=="Ketu")
c = kp.resolve_lords(0.8)
check("0.8 Aries -> sub Venus (after Ketu sub)", c.sub_lord=="Venus")
c = kp.resolve_lords(27.0)
check("27 Aries -> Krittika/Sun", c.nakshatra=="Krittika" and c.star_lord=="Sun")
c = kp.resolve_lords(120.0)  # 0 Leo
check("0 Leo -> Leo/Magha/Ketu", c.sign=="Leo" and c.nakshatra=="Magha" and c.star_lord=="Ketu")
c = kp.resolve_lords(359.99)
check("end of Pisces -> Revati/Mercury", c.nakshatra=="Revati" and c.star_lord=="Mercury")
# Sub-sub: first sub-sub of any sub equals that sub's lord
c = kp.resolve_lords(0.0001)
check("first sub-sub = sub lord", c.sub_sub_lord=="Ketu")


print("\n=== 3. Reference chart parity (India 15-Aug-1947 00:00 IST Delhi) ===")
ch = kp.compute_chart(1947,8,15,0,0,0, 5.5, 28.6139, 77.2090)
asc = ch.cusps[0]
moon = next(p for p in ch.planets if p.name=="Moon")
mars = next(p for p in ch.planets if p.name=="Mars")
jup  = next(p for p in ch.planets if p.name=="Jupiter")

check("KP ayanamsa ~23.03 for 1947", 22.9 < ch.ayanamsa < 23.2)
check("Ascendant in Taurus", asc.chain.sign=="Taurus")
check("Moon in Cancer/Pushya", moon.chain.sign=="Cancer" and moon.chain.nakshatra=="Pushya")
check("Moon star lord Saturn", moon.chain.star_lord=="Saturn")
check("Mars in house 2", mars.house==2)
check("Jupiter in house 6", jup.house==6)
# Cusp structure
cl = [c.longitude for c in ch.cusps]
opp_ok = all(abs(((cl[i+6]-cl[i]) % 360) - 180.0) < 1e-6 for i in range(6))
check("Placidus cusps exactly opposite", opp_ok)


print("\n=== 4. Determinism / no-crash on edge inputs ===")
ok = True
try:
    for lon in [0.0, 13.3333, 29.999, 180.0, 359.9999]:
        kp.resolve_lords(lon)
    kp.compute_chart(2000,1,1,12,0,0, 0.0, 0.0, 0.0)        # equator/prime meridian
    kp.compute_chart(1980,6,15,5,30,0, 5.5, 12.9716, 77.5946)  # Bangalore
except Exception as e:
    ok = False
    print("   exception:", e)
check("edge inputs do not crash", ok)


print(f"\n==== RESULT: {PASS} passed, {FAIL} failed ====")
exit(1 if FAIL else 0)
