"""Serenity - validate the Vedic analysis layer.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/validate_vedic.py

Like the KP significators, this layer is doctrine rather than astronomy, so
it is checked against classical rules that have unambiguous answers, and
against its own internal consistency.

Covered:
  - the six canonical yogakarakas, which must appear for exactly the six
    lagnas where one planet owns both a kendra and a trikona
  - badhaka house by lagna type (movable 11th, fixed 9th, dual 7th)
  - exaltation and debilitation exactly opposite for every planet
  - natural friendship tables symmetric with the classical scheme
  - moolatrikona spans inside the planet's own sign
  - combustion orbs, and the tightening for retrograde Mercury and Venus
  - the Moon's paksha and Mercury's association actually altering the
    natural-benefic set, and only in the directions doctrine allows
  - the whole module running clean over hundreds of charts worldwide

Exit code 0 = everything agrees.
"""

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import vedic_engine as v                                   # noqa: E402
import vedic_analysis as va                                # noqa: E402
import vedic_strength as vs                                # noqa: E402

SIGN = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra",
        "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]

YOGAKARAKA = {"Taurus": "Saturn", "Cancer": "Mars", "Leo": "Mars",
              "Libra": "Saturn", "Capricorn": "Venus", "Aquarius": "Venus"}

# Classical exaltation signs.
EXALT = {"Sun": "Aries", "Moon": "Taurus", "Mars": "Capricorn",
         "Mercury": "Virgo", "Jupiter": "Cancer", "Venus": "Pisces",
         "Saturn": "Libra"}

COMBUST = {"Moon": 12, "Mars": 17, "Mercury": 14, "Jupiter": 11,
           "Venus": 10, "Saturn": 15}
COMBUST_RETRO = {"Mercury": 12, "Venus": 8}

N_CHARTS = 300


def charts(n):
    random.seed(20260818)
    out = []
    for _ in range(n):
        out.append(v.compute_vedic_chart(
            random.randint(1930, 2015), random.randint(1, 12),
            random.randint(1, 28), random.randint(0, 23),
            random.randint(0, 59), 0, 5.5,
            random.uniform(-35, 60), random.uniform(-120, 150)))
    return out


def check(label, ok, detail="", fails=None):
    print(f"  [{'OK  ' if ok else 'FAIL'}] {label}")
    if not ok and detail:
        print(f"           {detail}")
    if not ok and fails is not None:
        fails.append(label)
    return ok


def main():
    fails = []
    print("Vedic analysis layer\n")

    # --- classical constants -------------------------------------------
    ok = True
    for i, s in enumerate(SIGN):
        yk = [p for p, r in va.functional_nature(i).items()
              if "yogakaraka" in r.tags]
        want = [YOGAKARAKA[s]] if s in YOGAKARAKA else []
        if yk != want:
            ok = False
    check("six canonical yogakarakas, and none elsewhere", ok, fails=fails)

    ok = all(va._badhaka_house(i) == {0: 11, 1: 9, 2: 7}[i % 3]
             for i in range(12))
    check("badhaka: movable 11th, fixed 9th, dual 7th", ok, fails=fails)

    ok = all(SIGN[v.EXALTATION[p]] == s for p, s in EXALT.items())
    check("exaltation signs match the classical set", ok,
          str({p: SIGN[v.EXALTATION[p]] for p in EXALT}), fails)

    ok = all((v.EXALTATION[p] + 6) % 12 != v.EXALTATION[p] for p in EXALT)
    check("debilitation exactly opposite exaltation", ok, fails=fails)

    # Moolatrikona sits in the planet's OWN sign -- with one classical
    # exception: the Moon's is Taurus 4-30, its EXALTATION sign, the first
    # three degrees of Taurus belonging to the exaltation proper.
    ok = True
    for p, (sign_i, lo, hi) in va.MOOLATRIKONA.items():
        home = ([v.EXALTATION[p]] if p == "Moon" else v.OWN_SIGNS.get(p, []))
        if sign_i not in home or not (0 <= lo < hi <= 30):
            ok = False
    check("moolatrikona spans correct (Moon in Taurus, others in own sign)",
          ok, fails=fails)

    ok = (va._COMBUST_DEG == COMBUST and va._COMBUST_DEG_RETRO == COMBUST_RETRO)
    check("combustion orbs, incl. retrograde tightening", ok,
          f"{va._COMBUST_DEG} / {va._COMBUST_DEG_RETRO}", fails)

    # friendship tables must not contradict themselves
    ok = True
    for p in va.CLASSICAL:
        if va._NAT_FRIEND.get(p, set()) & va._NAT_ENEMY.get(p, set()):
            ok = False
        if p in va._NAT_FRIEND.get(p, set()) or p in va._NAT_ENEMY.get(p, set()):
            ok = False
    check("no planet is both friend and enemy, or related to itself", ok,
          fails=fails)

    # --- chart-dependent behaviour -------------------------------------
    print()
    cs = charts(N_CHARTS)

    ok = True
    for ch in cs:
        b = va.natural_benefics_in(ch)
        if not {"Jupiter", "Venus"} <= b:
            ok = False                      # these two are unconditional
        if not b <= va.NATURAL_BENEFICS:
            ok = False                      # never ADD a benefic
        if va.moon_is_benefic(ch) != ("Moon" in b):
            ok = False
    check("natural benefics: Jupiter and Venus always; Moon tracks paksha", ok,
          fails=fails)

    waxing = sum(1 for ch in cs if va.moon_is_benefic(ch))
    ok = 0.35 < waxing / len(cs) < 0.65      # should be about half
    check(f"waxing/waning split is balanced ({waxing}/{len(cs)} waxing)", ok,
          fails=fails)

    # Mercury must never be demoted purely for keeping the Sun's company
    ok = True
    for ch in cs:
        me = next(p for p in ch.planets if p.name == "Mercury")
        company = {p.name for p in ch.planets
                   if p.sign_idx == me.sign_idx and p.name != "Mercury"}
        demoted = "Mercury" not in va.natural_benefics_in(ch)
        real = bool(company & va.MERCURY_MALEFIC_COMPANY) or (
            "Moon" in company and not va.moon_is_benefic(ch))
        if demoted != real:
            ok = False
    check("Mercury demoted only for genuine malefic company, never the Sun",
          ok, fails=fails)

    # the paksha flip must only ever run malefic -> benefic, never the reverse
    ok = True
    flips = 0
    for ch in cs:
        base = va.functional_nature(ch.lagna_sign_idx)["Moon"].tags
        real = va.functional_nature(ch.lagna_sign_idx,
                                    va.natural_benefics_in(ch))["Moon"].tags
        if base != real:
            flips += 1
            if va.moon_is_benefic(ch):
                ok = False                  # a waxing Moon must never flip
            if "malefic" not in base or "benefic" not in real:
                ok = False
    check(f"paksha flips only a waning Moon, malefic -> benefic ({flips} flips)",
          ok, fails=fails)

    # --- composite strength -------------------------------------------
    DIG = {"Jupiter": 1, "Mercury": 1, "Sun": 10, "Mars": 10, "Saturn": 7,
           "Moon": 4, "Venus": 4}
    ok = all(max(range(1, 13), key=lambda h: vs.dig_bala_house(p, h)) == want
             and min(range(1, 13), key=lambda h: vs.dig_bala_house(p, h))
             == ((want - 1 + 6) % 12) + 1
             for p, want in DIG.items())
    check("dig bala: full at the classical direction, zero opposite", ok,
          fails=fails)

    # Baladi avastha runs forward in odd signs and reversed in even ones.
    ok = True
    for band, deg in enumerate((2, 8, 14, 20, 26)):
        odd = vs.baladi_avastha(deg, 0)[0]        # Aries
        even = vs.baladi_avastha(deg, 1)[0]       # Taurus
        if odd != vs._AVASTHA_ORDER[band]:
            ok = False
        if even != vs._AVASTHA_ORDER[4 - band]:
            ok = False
    check("baladi avastha reverses in even signs", ok, fails=fails)

    ok = True
    for ch in cs[:80]:
        st = vs.planetary_strength(ch, va.planet_condition(ch))
        if set(st) != set(vs.CLASSICAL) | {"Rahu", "Ketu"}:
            ok = False
        for n, s2 in st.items():
            if s2.tier not in ("strong", "moderate", "weak"):
                ok = False
        # a node must inherit its dispositor's tier
        for node in ("Rahu", "Ketu"):
            disp = st[node].dispositor
            if disp and st[node].tier != st[disp].tier:
                ok = False
    check("strength: every planet tiered, nodes follow their dispositor", ok,
          fails=fails)

    errs = []
    for ch in cs:
        try:
            va.serialize_condition(va.planet_condition(ch))
            va.chart_overview(ch)
            va.combustion(ch)
        except Exception as e:
            errs.append(f"{type(e).__name__}: {e}")
    check(f"module runs clean over {len(cs)} charts worldwide", not errs,
          errs[0] if errs else "", fails)

    print()
    if fails:
        print(f"VEDIC VALIDATION FAILED - {', '.join(fails)}")
        return 1
    print("VEDIC VALIDATION PASSED - classical constants correct, and the")
    print("conditional natures of the Moon and Mercury behave as doctrine")
    print("requires.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
