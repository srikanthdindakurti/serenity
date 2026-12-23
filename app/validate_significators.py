"""Serenity - validate the KP significator model.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/validate_significators.py

The significator layer is doctrine, not astronomy, so no ephemeris comparison
can test it. What CAN be tested is that it is internally coherent, and the
model gives one very strong handle for that.

The four-step model and the four-fold classification are two views of the
SAME relationship, read from opposite ends:

  forward   houses_signified_by_planet(P)  -> which houses P signifies
  backward  house_significators(H)         -> which planets signify H

so for every planet P and house H:  H in forward(P)  <=>  P in backward(H).

If the two ever disagree, one of them is wrong -- and the consequences are
real: the forward view decides promise and timing, while the backward view
drives the displayed table and the transit trigger set. A planet could decide
a verdict on a house it is not listed under.

This also checks the tier structure, and for whom Rahu and Ketu act.

Exit code 0 = everything agrees.
"""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kp_engine as kp                                     # noqa: E402
import kp_significators as sig                             # noqa: E402

NODES = {"Rahu", "Ketu"}
N_CHARTS = 400


def charts(n):
    random.seed(20260817)
    out = []
    for _ in range(n):
        out.append(kp.compute_chart(
            random.randint(1930, 2015), random.randint(1, 12),
            random.randint(1, 28), random.randint(0, 23),
            random.randint(0, 59), 0, 5.5,
            random.uniform(-35, 60), random.uniform(-120, 150)))
    return out


def main():
    failures = []
    cs = charts(N_CHARTS)
    print(f"Significator model, {N_CHARTS} charts across 1930-2015 worldwide\n")

    # 1. the duality, for every planet including the nodes
    checked = viol = 0
    examples = []
    for ch in cs:
        idx = sig.build_index(ch)
        back = {h: set(sig.house_significators(h, ch, idx).ranked())
                for h in range(1, 13)}
        for p in ch.planets:
            fwd = sig.houses_signified_by_planet(p.name, ch, idx)
            bwd = {h for h in range(1, 13) if p.name in back[h]}
            checked += 1
            if fwd != bwd:
                viol += 1
                if len(examples) < 4:
                    examples.append((p.name, idx.star_lord_of[p.name],
                                     sorted(fwd), sorted(bwd)))
    ok = viol == 0
    print(f"  [{'OK  ' if ok else 'FAIL'}] forward/backward duality "
          f"({checked:,} planet-house relationships)")
    for n, sl, f, b in examples:
        print(f"           {n} (star lord {sl}): signifies {f}, listed under {b}")
    if not ok:
        failures.append("duality")

    # 2. tier structure
    tier_ok = rank_ok = True
    for ch in cs[:120]:
        idx = sig.build_index(ch)
        for h in range(1, 13):
            hs = sig.house_significators(h, ch, idx)
            r = hs.ranked()
            if len(r) != len(set(r)):
                rank_ok = False
            if set(r) != set(hs.A) | set(hs.B) | set(hs.C) | set(hs.D):
                rank_ok = False
            # occupants must appear in B, the owner in D
            if set(idx.occupants[h]) - set(hs.B):
                tier_ok = False
            if idx.owner_of_house[h] not in hs.D:
                tier_ok = False
            # a planet in the star of an occupant must be in A
            for p in ch.planets:
                if p.chain.star_lord in idx.occupants[h] and p.name not in hs.A:
                    tier_ok = False
    print(f"  [{'OK  ' if tier_ok else 'FAIL'}] tier membership: occupants in B, "
          f"owner in D, star-of-occupant in A")
    print(f"  [{'OK  ' if rank_ok else 'FAIL'}] ranked() deduplicated and equal "
          f"to A u B u C u D")
    if not tier_ok:
        failures.append("tiers")
    if not rank_ok:
        failures.append("ranked")

    # 3. node agency is DIRECT: a node inherits only what its representative
    #    occupies and owns, never the representative's star lord
    agency_ok = True
    for ch in cs[:120]:
        idx = sig.build_index(ch)
        for node in NODES:
            if node not in idx.planet_by_name:
                continue
            reps = sig.node_represents(node, ch, idx)
            expect = set()
            for r in reps:
                if r in idx.planet_by_name:
                    expect |= sig._own_houses(r, idx)
            if sig._agency_houses(node, ch, idx) != expect:
                agency_ok = False
            if not reps:
                agency_ok = False
    print(f"  [{'OK  ' if agency_ok else 'FAIL'}] node agency is direct "
          f"(representative's occupancy and lordship only)")
    if not agency_ok:
        failures.append("agency")

    # 4. whom a node acts for: the lord of its sign always, the planets aspecting
    #    it from sign to sign, and those in its sign within one pada
    ahead = {"Mars": (3, 6, 7), "Jupiter": (4, 6, 8), "Saturn": (2, 6, 9)}
    who_ok = abs(sig.CONJUNCTION_ORB - (3 + 20 / 60)) < 1e-12
    for ch in cs[:120]:
        idx = sig.build_index(ch)
        for node in NODES:
            n = idx.planet_by_name[node]
            at = int(n.longitude // 30)
            expect = {n.chain.sign_lord}
            for p in ch.planets:
                if p.name not in NODES:
                    sign = int(p.longitude // 30)
                    if ((sign == at and abs(p.longitude - n.longitude) <= sig.CONJUNCTION_ORB)
                            or (at - sign) % 12 in ahead.get(p.name, (6,))):
                        expect.add(p.name)
            if set(sig.node_represents(node, ch, idx)) != expect:
                who_ok = False
    print(f"  [{'OK  ' if who_ok else 'FAIL'}] nodes act for their sign lord, the planets "
          "aspecting them and those joined to them")
    if not who_ok:
        failures.append("acts for")

    # 5. strength ordering honours tier, then own-star, then empty-star
    order_ok = True
    for ch in cs[:120]:
        idx = sig.build_index(ch)
        for h in range(1, 13):
            hs = sig.house_significators(h, ch, idx)
            strong = sig.strong_significators(h, ch, idx)
            if set(strong) != set(hs.ranked()):
                order_ok = False
            tiers = [0 if p in hs.A else 1 if p in hs.B else
                     2 if p in hs.C else 3 for p in strong]
            if tiers != sorted(tiers):
                order_ok = False
    print(f"  [{'OK  ' if order_ok else 'FAIL'}] strong_significators keeps tier "
          f"order and the same membership")
    if not order_ok:
        failures.append("strength")

    print()
    if failures:
        print(f"SIGNIFICATOR VALIDATION FAILED - {', '.join(failures)}")
        return 1
    print("SIGNIFICATOR VALIDATION PASSED - the four-step model and the")
    print("four-fold table agree in both directions for every planet,")
    print("including the nodes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
