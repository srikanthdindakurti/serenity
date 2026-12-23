"""
Comprehensive test suite — corrected engine + new KP subsystems.
Run: python3 test_kp_full.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

from datetime import datetime
import kp_engine as kp
import kp_significators as sig
import kp_dasha as kd
import kp_predict as kpr
import kp_rank as kr
import kp_ruling as rul
import kp_horary as kh
import kp_transit as ktr

PASS = FAIL = 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond: PASS += 1; print(f"  [PASS] {name}")
    else: FAIL += 1; print(f"  [FAIL] {name}  {detail}")

# Reference natal chart: India 15-Aug-1947 00:00 IST, Delhi
ch = kp.compute_chart(1947,8,15,0,0,0, 5.5, 28.6139, 77.2090)
idx = sig.build_index(ch)
moon = next(p for p in ch.planets if p.name=="Moon")
birth = datetime(1947,8,15)
timeline,bl,_ = kd.build_dasha_timeline(birth, moon.longitude, max_level=5)

print("=== A. Engine regression (must still hold) ===")
check("ayanamsa ~23.03", 22.9 < ch.ayanamsa < 23.2)
check("ascendant Taurus", ch.cusps[0].chain.sign=="Taurus")
check("Moon Pushya / Saturn", moon.chain.nakshatra=="Pushya" and moon.chain.star_lord=="Saturn")
check("Placidus opposite cusps", all(abs(((ch.cusps[i+6].longitude-ch.cusps[i].longitude)%360)-180)<1e-6 for i in range(6)))

print("\n=== B. Four-step signification is now consistent ===")
# houses_signified_by_planet must include the star lord's houses.
# Build a direct check: pick a planet, compute expected = own ∪ starlord-own.
for name in ["Sun","Mars","Saturn","Jupiter"]:
    p = idx.planet_by_name[name]
    sl = idx.star_lord_of[name]
    expected = sig._own_houses(name, idx) | sig._own_houses(sl, idx)
    got = sig.houses_signified_by_planet(name, ch, idx)
    check(f"{name}: signification includes star-lord houses", expected <= got,
          f"expected⊆got? exp={sorted(expected)} got={sorted(got)}")

print("\n=== C. Dasha now reaches Prana (level 5) ===")
m = next(x for x in timeline if x.level==1 and x.children)
b = m.children[0]; a = b.children[0]; s = a.children[0]
check("Maha>Bhukti>Antara>Sukshma>Prana present", len(s.children)==9 and s.children[0].level==5)
check("Prana label correct", s.children[0].label()=="Prana")

print("\n=== D. Promise uses classical 'any of group' + gatekeeper ===")
pm = kpr.assess_promise("marriage", ch, idx)
check("marriage promise computed", pm.csl in sig.ALL_PLANETS)
check("gatekeeper verdict valid", pm.gatekeeper in ("supports","neutral","denies"))
check("strength valid", pm.strength in ("strong","partial","weak","denied"))
print(f"    Marriage: {pm.strength}; CSL {pm.csl} (star {pm.csl_star_lord}); "
      f"gate={pm.gatekeeper}; covers {pm.group_covered}")
# 'any of group' means: if CSL signifies even one group house and not blocked, promised.
covered_any = len(pm.group_covered) >= 1
check("promise consistent with 'any group house' rule",
      pm.promised == (covered_any and pm.gatekeeper!="denies"
                      and not (len(pm.negation_hit)>=2 and len(pm.negation_hit)>len(pm.group_covered))))

print("\n=== E. Gatekeeper actually filters (sub lord denial possible) ===")
# Verify gatekeeper_verdict returns 'denies' for at least some planet/event combos
denies_found = False
for ev in kpr.EVENT_FORMULAS:
    f = kpr.EVENT_FORMULAS[ev]
    for pl in sig.ALL_PLANETS:
        v = sig.gatekeeper_verdict(pl, set(f.group), set(f.negating), ch, idx)
        if v=="denies": denies_found=True; break
    if denies_found: break
check("gatekeeper can deny (sub-lord veto works)", denies_found)

print("\n=== F. Ranking with gatekeeper still narrows ===")
ra = kr.analyze_event_ranked("marriage", ch, idx, timeline, birth, horizon_years=80, level=3)
base = kpr.analyze_event("marriage", ch, idx, timeline, birth, horizon_years=80, level=3)
print(f"    raw windows {len(base.windows)} -> strong {len(ra.strong)}")
check("strong windows narrower than raw", len(ra.strong) < len(base.windows) or len(base.windows)==0)
for r in ra.strong[:3]:
    check(f"strong window {r.start.date()} not fully gate-denied", r.gate_denies < (3 if r.antara else 2))

print("\n=== G. Ruling Planets ===")
jd = kp.julian_day(2009,1,18,18,0,0,5.5)
rp = rul.compute_ruling_planets(jd, 28.6139, 77.2090, "2009-01-18 18:00")
check("RP day lord = Sun (Sunday)", rp.day_lord=="Sun")
# The KP day runs from sunrise to sunrise. Wednesday 23 Dec 2026 = Mercury.
for tz, la, lo, h, want in ((5.5, 28.6139, 77.2090, 0, "Mars"), (5.5, 28.6139, 77.2090, 6, "Mars"),
                            (5.5, 28.6139, 77.2090, 8, "Mercury"), (5.5, 28.6139, 77.2090, 23, "Mercury"),
                            (-5, 40.71, -74.01, 6, "Mars"), (-5, 40.71, -74.01, 22, "Mercury")):
    got = kp.day_lord(kp.julian_day(2026, 12, 23, h, 10, 0, tz), la, lo)
    check(f"day lord at {h:02d}:10, UTC{tz:+g}", got == want, got)
check("RP ordered non-empty", len(rp.ordered) >= 4)
check("RP has lagna + moon lords", rp.moon_star_lord in sig.ALL_PLANETS and rp.lagna_sign_lord in sig.ALL_PLANETS)
print(f"    RP order: {rp.ordered}")
check("RP strongest is the lagna star lord", rp.ordered[0] == rp.lagna_star_lord)

print("\n=== H. Horary 1-249 ===")
check("249 table complete", len(kp._HORARY_249)==249)
hc = kh.build_horary_chart(60, jd, 28.6139, 77.2090)
check("horary asc matches number sub-division",
      abs(hc.chart.cusps[0].longitude - kp.horary_ascendant_longitude(60)) < 1e-6)
check("horary opposite cusps", all(abs(((hc.chart.cusps[i+6].longitude-hc.chart.cusps[i].longitude)%360)-180)<1e-6 for i in range(6)))
res = kh.judge_horary(108, datetime(2026,6,3,10,30), 5.5, 12.9716, 77.5946, "marriage")
check("horary judgment returns verdict", isinstance(res["verdict"], str) and len(res["verdict"])>0)
check("horary has ruling planets", len(res["ruling_planets"].ordered) >= 4)
print(f"    Horary #108 marriage verdict: {res['verdict']}")

print("\n=== I. Transit triggering ===")
# significators of marriage group
sigset = set()
for h in kpr.EVENT_FORMULAS["marriage"].group:
    for pl in sig.house_significators(h, ch, idx).ranked():
        sigset.add(pl)
stretches = ktr.supporting_stretches(timeline, sigset, datetime(2025,1,1), datetime(2026,1,1))
sun, hits = ktr.scan(stretches, 5.5)
check("transit scan returns hits", len(hits) > 0)
check("every Moon window's star and sub lords signify the matter",
      all({h.star_lord, h.sub_lord} <= sigset for h in hits))
check("windows are in order and do not overlap", all(x.end <= y.start for x, y in zip(hits, hits[1:])))
if hits:
    print(f"    e.g. {hits[0].start}: Moon in {hits[0].star_lord}'s star, {hits[0].sub_lord}'s sub ({hits[0].quality})")

print("\n=== J. Determinism ===")
a = kr.analyze_event_ranked("wealth", ch, idx, timeline, birth, level=3)
b = kr.analyze_event_ranked("wealth", ch, idx, timeline, birth, level=3)
check("repeat identical", [w.score for w in a.strong]==[w.score for w in b.strong])

# Second validation chart (different birth) for robustness
print("\n=== K. Second chart sanity (Bangalore 1985-07-20 14:30) ===")
ch2 = kp.compute_chart(1985,7,20,14,30,0, 5.5, 12.9716, 77.5946)
idx2 = sig.build_index(ch2)
check("chart2 12 cusps", len(ch2.cusps)==12)
check("chart2 all houses owned", sum(len(v) for v in idx2.houses_owned_by.values())==12)
check("chart2 9 planets placed", sum(len(v) for v in idx2.occupants.values())==9)
m2 = next(p for p in ch2.planets if p.name=="Moon")
tl2,_,_ = kd.build_dasha_timeline(datetime(1985,7,20,14,30), m2.longitude, max_level=4)
check("chart2 dasha continuous", all(abs((kd.flatten(tl2,1)[i].end-kd.flatten(tl2,1)[i+1].start).total_seconds())<1 for i in range(len(kd.flatten(tl2,1))-1)))

print(f"\n==== RESULT: {PASS} passed, {FAIL} failed ====")
exit(1 if FAIL else 0)
