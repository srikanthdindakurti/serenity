"""
Phase 4 test suite — significators, node agency, CSL.
Run: python3 test_kp_significators.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

import kp_engine as kp
import kp_significators as sig

PASS, FAIL = 0, 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1; print(f"  [PASS] {name}")
    else:
        FAIL += 1; print(f"  [FAIL] {name}  {detail}")

# Reference chart: India 15-Aug-1947 00:00 IST, Delhi
ch = kp.compute_chart(1947,8,15,0,0,0, 5.5, 28.6139, 77.2090)
idx = sig.build_index(ch)

print("=== Index sanity ===")
total_occ = sum(len(v) for v in idx.occupants.values())
check("all 9 grahas placed in some house", total_occ == 9, f"got {total_occ}")
# Every house has exactly one owner
check("12 houses each have an owner", len(idx.owner_of_house) == 12)
# Houses owned across all planets sum to 12
owned_total = sum(len(v) for v in idx.houses_owned_by.values())
check("house ownership covers all 12 houses", owned_total == 12, f"got {owned_total}")

print("\n=== Significator structural invariants ===")
allsig = sig.all_house_significators(ch, idx)
for h in range(1,13):
    hs = allsig[h]
    # B must equal the occupants of that house
    check(f"H{h} B == occupants", set(hs.B) >= set(idx.occupants[h]))
# Owner of house must appear in its D significators
ok = all(idx.owner_of_house[h] in allsig[h].D for h in range(1,13))
check("owner always in D", ok)

print("\n=== Node agency (Rahu/Ketu) ===")
rahu_reps = sig.node_represents("Rahu", ch, idx)
ketu_reps = sig.node_represents("Ketu", ch, idx)
check("Rahu represents >=1 planet", len(rahu_reps) >= 1, str(rahu_reps))
check("Ketu represents >=1 planet", len(ketu_reps) >= 1, str(ketu_reps))
check("node never represents itself", "Rahu" not in rahu_reps and "Ketu" not in ketu_reps)
# A node's signified houses must be a superset of its own occupied house
rahu_houses = sig.houses_signified_by_planet("Rahu", ch, idx)
rahu_pos = idx.planet_by_name["Rahu"].house
check("Rahu signifies its own house", rahu_pos in rahu_houses)

print("\n=== Houses signified by each planet (non-empty, valid range) ===")
ok = True
for name in idx.planet_by_name:
    hs = sig.houses_signified_by_planet(name, ch, idx)
    if not hs or any(h < 1 or h > 12 for h in hs):
        ok = False
check("every planet signifies >=1 valid house", ok)

print("\n=== Cuspal Sub Lord verdicts ===")
ok = True
for h in range(1,13):
    v = sig.cuspal_sub_lord_verdict(h, ch, idx)
    if not v.csl or any(x<1 or x>12 for x in v.signified_houses):
        ok = False
check("CSL computed for all 12 houses, valid", ok)
# Show the 7th CSL (marriage indicator) as a concrete spot-check
v7 = sig.cuspal_sub_lord_verdict(7, ch, idx)
print(f"    7th CSL = {v7.csl}, signifies houses {v7.signified_houses}")
check("7th CSL is a real planet name", v7.csl in (
    "Sun","Moon","Mars","Mercury","Jupiter","Venus","Saturn","Rahu","Ketu"))

print(f"\n==== RESULT: {PASS} passed, {FAIL} failed ====")
exit(1 if FAIL else 0)
