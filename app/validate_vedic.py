"""Serenity - check the Vedic side against separately written references.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/validate_vedic.py

Everything on the left of a comparison is the engine. Everything on the right
is written out again here from the texts, in a different form, and never
imports a table from the engine. Where a value can be exact it is computed in
exact fractions.

  1. Positions and names           three births from an outside package; signs,
                                   stars and divisional charts in exact
                                   fractions, boundaries included
  2. Rule tables                   exaltation, moolatrikona, friendship,
                                   combustion, Parashara's list of good and bad
                                   planets, both readings of the Ashtakavarga
  3. Whole charts                  dignity, aspects, houses, combustion, roles,
                                   every yoga, Ashtakavarga, strength
  4. Dasha and transits            in exact fractions, and by the right clock
  5. The words                     the period score adds up to the reasons
                                   shown, no house is lost, no "1th"

Sections 1 to 3 use made-up skies as well as real ones: planets placed at
random meet far more combinations than real charts do.

What this cannot check: whether the weights in the strength score and in the
period grades are the right ones. They are judgement, not classical values.

Exit code 0 = everything agrees.

Texts: BPHS = Brihat Parashara Hora Shastra (R. Santhanam's translation);
PVR = P.V.R. Narasimha Rao, "Vedic Astrology: An Integrated Approach".
"""

import os
import random
import re
import sys
from datetime import datetime, timedelta
from fractions import Fraction as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import vedic_ashtakavarga as av                            # noqa: E402
import vedic_analysis as va                                # noqa: E402
import vedic_engine as v                                   # noqa: E402
import vedic_interpret as vi                               # noqa: E402
import vedic_predict as vp                                 # noqa: E402
import vedic_strength as vs                                # noqa: E402
import vedic_yogas as vy                                   # noqa: E402

N_REAL, N_MADE_UP = 300, 3000

P7 = "Sun Moon Mars Mercury Jupiter Venus Saturn".split()
P9 = P7 + ["Rahu", "Ketu"]
SIGN = ("Aries Taurus Gemini Cancer Leo Virgo Libra Scorpio Sagittarius "
        "Capricorn Aquarius Pisces").split()
LORD = ("Mars Venus Mercury Moon Sun Mercury Venus Mars Jupiter Saturn Saturn "
        "Jupiter").split()
MOVABLE, FIXED, DUAL = SIGN[0::3], SIGN[1::3], SIGN[2::3]

fails = []


def check(label, ok, detail=""):
    print(f"  [{'OK  ' if ok else 'FAIL'}] {label}")
    if not ok:
        fails.append(label)
        if detail:
            print(f"           {detail}")


def first(bad):
    return str(bad[0]) if bad else ""


# ---------------------------------------------------------------------------
# 1. Names and divisional charts
# ---------------------------------------------------------------------------
NAKSHATRA_LORDS = "Ketu Venus Sun Moon Mars Rahu Jupiter Saturn Mercury".split()
YEARS = dict(Ketu=7, Venus=20, Sun=6, Moon=10, Mars=7, Rahu=18, Jupiter=16,
             Saturn=19, Mercury=17)


def ref_varga(x: F, n: int) -> str:
    """The divisional sign of the exact longitude x, in the words of BPHS 6."""
    sign, inside = divmod(x, 30)
    part = inside * n // 30                       # 0 .. n-1
    odd = sign % 2 == 0                           # Aries is the first sign
    name = SIGN[sign]

    def count(from_house):                        # from the nth sign from this one
        return SIGN[(sign + from_house - 1 + part) % 12]

    if n == 1:
        return name
    if n == 2:                                    # odd: Sun then Moon; even: Moon then Sun
        return ["Leo", "Cancer"][part if odd else 1 - part]
    if n == 3:                                    # the sign, the 5th, the 9th
        return SIGN[(sign + (0, 4, 8)[part]) % 12]
    if n == 4:                                    # the sign, the 4th, the 7th, the 10th
        return SIGN[(sign + (0, 3, 6, 9)[part]) % 12]
    if n == 7:                                    # odd: from itself; even: from the 7th
        return count(1 if odd else 7)
    if n == 9:                                    # movable: itself; fixed: 9th; dual: 5th
        return count(1 if name in MOVABLE else 9 if name in FIXED else 5)
    if n == 10:                                   # odd: from itself; even: from the 9th
        return count(1 if odd else 9)
    if n == 12:                                   # from itself
        return count(1)
    if n == 16:                                   # movable Aries, fixed Leo, dual Sagittarius
        at = "Aries" if name in MOVABLE else "Leo" if name in FIXED else "Sagittarius"
        return SIGN[(SIGN.index(at) + part) % 12]
    raise ValueError(n)


# Three made-up births as PyJHora 5.0.8 gives them (Lahiri, mean node, true
# positions): the ayanamsa, then the lagna and Sun .. Ketu.
OUTSIDE = [
    ((1990, 8, 15, 10, 30, 0, 5.5, 28.6139, 77.209), 23.72606,
     [178.70855, 118.40059, 48.93012, 27.49004, 145.44974, 95.6143, 97.85365, 266.14493, 282.75353, 102.75353]),
    ((1932, 2, 29, 23, 58, 30, -5.0, -33.45, -70.6667), 22.90963,
     [246.53795, 317.5075, 245.89703, 311.12667, 320.44543, 111.91751, 357.91512, 277.72231, 334.18683, 154.18683]),
    ((2024, 11, 5, 4, 7, 45, 10.0, -37.8136, 144.9631), 24.20415,
     [174.26039, 198.62034, 234.71848, 95.99609, 218.49531, 55.97906, 237.41691, 318.59114, 340.32449, 160.32449]),
]


def section_names():
    print("1. Positions; names and divisional charts in exact fractions")
    bad = []
    for birth, ayanamsa, places in OUTSIDE:
        ch = v.compute_vedic_chart(*birth)
        got = [ch.lagna_longitude] + [next(p.longitude for p in ch.planets if p.name == n) for n in P9]
        if abs(ch.ayanamsa - ayanamsa) > 1e-5 or any(abs(a - b) > 1e-5 for a, b in zip(got, places)):
            bad.append((birth, ch.ayanamsa, got))
    check("three births as an outside package gives them, to 0.04 arc seconds", not bad, first(bad))
    rnd = random.Random(1)
    # (exact place, the float the engine is given)
    places = [(F(x), x) for x in (rnd.uniform(0, 360) for _ in range(20000))]
    on = {F(30 * s) + F(30 * k, n) for n in (1, 2, 3, 4, 7, 9, 10, 12, 16)
          for s in range(12) for k in range(n)}
    places += [(b, float(b)) for b in sorted(on)]                  # exactly on
    places += [((b - F(1, 10**6)) % 360, float((b - F(1, 10**6)) % 360)) for b in on]
    for n in (1, 2, 3, 4, 7, 9, 10, 12, 16):
        bad = [(x, v.SIGN_NAMES[v.varga_sign(x, f"D{n}")], ref_varga(q, n))
               for q, x in places if v.SIGN_NAMES[v.varga_sign(x, f"D{n}")] != ref_varga(q, n)]
        check(f"D{n}: {len(places)} places, {len(on)} of them exactly on a boundary",
              not bad, first(bad))
    bad = []
    for q, x in places:
        p = v._make_planet("Sun", x, False, 0)
        nak, rest = divmod(q, F(40, 3))
        pada = rest // F(10, 3) + 1
        if (p.sign, p.sign_lord, p.nakshatra_lord, p.pada) != (
                SIGN[q // 30], LORD[q // 30], NAKSHATRA_LORDS[nak % 9], pada):
            bad.append((x, p.sign, p.nakshatra, p.pada))
        # one pada is one navamsa: Aries for the first pada of Ashwini, and on
        if v.SIGN_NAMES[v.varga_D9(x)] != SIGN[(nak * 4 + pada - 1) % 12]:
            bad.append((x, "navamsa does not follow the pada"))
        if not 0 <= p.degrees_in_sign < 30:
            bad.append((x, p.degrees_in_sign))
    check("sign, sign lord, star lord and pada; every navamsa follows its pada", not bad, first(bad))


# ---------------------------------------------------------------------------
# 2. Rule tables
# ---------------------------------------------------------------------------
# Whole-zodiac dignity, BPHS 3.49-54: (planet, from, to, dignity).
DIGNITY = [
    ("Sun", 0, 30, "exalted"), ("Sun", 180, 210, "debilitated"),
    ("Sun", 120, 140, "moolatrikona"), ("Sun", 140, 150, "own"),
    ("Moon", 30, 33, "exalted"), ("Moon", 33, 60, "moolatrikona"),
    ("Moon", 210, 240, "debilitated"), ("Moon", 90, 120, "own"),
    ("Mars", 270, 300, "exalted"), ("Mars", 90, 120, "debilitated"),
    ("Mars", 0, 12, "moolatrikona"), ("Mars", 12, 30, "own"), ("Mars", 210, 240, "own"),
    ("Mercury", 150, 165, "exalted"), ("Mercury", 165, 170, "moolatrikona"),
    ("Mercury", 170, 180, "own"), ("Mercury", 60, 90, "own"),
    ("Mercury", 330, 360, "debilitated"),
    ("Jupiter", 90, 120, "exalted"), ("Jupiter", 270, 300, "debilitated"),
    ("Jupiter", 240, 250, "moolatrikona"), ("Jupiter", 250, 270, "own"),
    ("Jupiter", 330, 360, "own"),
    ("Venus", 330, 360, "exalted"), ("Venus", 150, 180, "debilitated"),
    ("Venus", 180, 195, "moolatrikona"), ("Venus", 195, 210, "own"), ("Venus", 30, 60, "own"),
    ("Saturn", 180, 210, "exalted"), ("Saturn", 0, 30, "debilitated"),
    ("Saturn", 300, 320, "moolatrikona"), ("Saturn", 320, 330, "own"),
    ("Saturn", 270, 300, "own"),
]
# Natural friendship, one row per planet looking at P7: f friend, n neutral, e enemy.
FRIENDS = {"Sun": "-ffnfee", "Moon": "f-nfnnn", "Mars": "ff-efnn", "Mercury": "fen-nfn",
           "Jupiter": "fffe-en", "Venus": "eenfn-f", "Saturn": "eeefnf-"}
# Degrees from the Sun; Mercury and Venus are given less room when retrograde.
COMBUST = {"Moon": (12, 12), "Mars": (17, 17), "Mercury": (14, 12), "Jupiter": (11, 11),
           "Venus": (10, 8), "Saturn": (15, 15)}
ASPECT = {p: {7} for p in P9} | {"Mars": {4, 7, 8}, "Jupiter": {5, 7, 9}, "Saturn": {3, 7, 10}}

# BPHS 34.19-44, only the planets the text itself calls good or bad. Three are
# left out because PVR's table, which the engine follows, reads them his own
# way: Mercury for Taurus, Venus for Libra and the Moon for Capricorn.
NAMED = {
    "Aries": ("Jupiter Sun", "Saturn Mercury Venus"),
    "Taurus": ("Saturn Sun", "Jupiter Venus Moon"),
    "Gemini": ("Venus", "Mars Jupiter Sun"),
    "Cancer": ("Mars Jupiter Moon", "Venus Mercury"),
    "Leo": ("Mars Jupiter Sun", "Mercury Venus Saturn"),
    "Virgo": ("Mercury Venus", "Mars Jupiter Moon"),
    "Libra": ("Saturn Mercury", "Jupiter Sun Mars"),
    "Scorpio": ("Jupiter Moon", "Venus Mercury Saturn"),
    "Sagittarius": ("Mars Sun", "Venus"),
    "Capricorn": ("Venus Mercury", "Mars Jupiter"),
    "Aquarius": ("Venus Saturn", "Jupiter Moon Mars"),
    "Pisces": ("Mars Moon", "Saturn Venus Sun Mercury"),
}
# ... and those it calls neutral, middling, or makers of a yoga only with another.
SO_SO = {("Virgo", "Sun"), ("Scorpio", "Mars"), ("Scorpio", "Sun"), ("Sagittarius", "Jupiter"),
         ("Sagittarius", "Mercury"), ("Capricorn", "Sun"), ("Aquarius", "Mercury"),
         ("Gemini", "Saturn")}
YOGAKARAKA = {"Taurus": "Saturn", "Cancer": "Mars", "Leo": "Mars", "Libra": "Saturn",
              "Capricorn": "Venus", "Aquarius": "Venus"}

# Ashtakavarga: for each planet, eight rows (from the Sun .. Saturn, then the
# lagna) of twelve marks, house 1 to 12. This is the reading of BPHS 66 that
# Jagannatha Hora uses, copied from PyJHora, an outside source.
BPHS66 = {
    "Sun": "110100111110 001001000110 110100111110 001011001111 000011001010 000001100001 110100111110 001101000111",
    "Moon": "001001110110 101001101110 011011000110 101110110110 110100110110 001110101110 001011000010 001001000110",
    "Mars": "001011000110 001001000010 110100110110 001011000010 000001000111 000001010011 100100111110 101001000110",
    "Mercury": "000011001011 010101010110 110100111110 101011001111 000001010011 111110011010 110100111110 110101010110",
    "Jupiter": "111100111110 010010101010 110100110110 110111001110 111100110110 010011001110 001011000001 110111101110",
    "Venus": "000000010011 111110011011 001101001011 001011001010 000010011110 111110011110 001110011110 111110011010",
    "Saturn": "110100110110 001001000010 001011000111 000001011111 000011000011 000001000011 001011000010 101101000110",
}
# The other reading (Varahamihira; B.V. Raman; K.N. Rao and M.S. Mehta), which
# Serenity uses, changes four of the 56 rows.
VARAHAMIHIRA = {("Moon", "Moon"): "101001100110", ("Moon", "Mars"): "011011001110",
                ("Moon", "Jupiter"): "100100110111", ("Venus", "Mars"): "001011001011"}


def ref_table(planet, row):
    ref = (P7 + ["Asc"])[row]
    return VARAHAMIHIRA.get((planet, ref), BPHS66[planet].split()[row])


def section_tables():
    print("\n2. Rule tables against the texts")
    by_rule = {}
    for li, lagna in enumerate(SIGN):
        for p in P7:
            own = {(s - li) % 12 + 1 for s in range(12) if LORD[s] == p}
            gentle = p in ("Jupiter", "Venus", "Mercury", "Moon")
            good = bool(own & {1, 5, 9})
            bad = bool(own & {3, 6, 11}) or (gentle and bool(own & {4, 7, 10}))
            by_rule[lagna, p] = ("yogakaraka" if YOGAKARAKA.get(lagna) == p else
                                 "neutral" if good == bad else "benefic" if good else "malefic")
    bad = []
    for li, lagna in enumerate(SIGN):
        for waxing in (True, False):
            role = va.functional_nature(li, {"Jupiter", "Venus"} | ({"Moon"} if waxing else set()))
            for p in P7:
                got = role[p].tags[0]
                good, evil = (x.split() for x in NAMED[lagna])
                if YOGAKARAKA.get(lagna) == p:
                    want = "yogakaraka"
                elif p in good:
                    want = "benefic"
                elif p in evil:
                    want = "malefic"
                elif (lagna, p) in SO_SO:
                    want = "neutral"
                else:                                 # left to the general rules
                    want = by_rule[lagna, p]
                    if p == "Moon" and lagna in ("Aries", "Libra", "Capricorn") and not waxing:
                        want = "neutral"              # 34.2-7, 14: a natural malefic then
                if got != want:
                    bad.append((lagna, p, "waxing" if waxing else "waning", got, want))
    check("good and bad planets of all twelve ascendants: BPHS ch. 34", not bad, first(bad))
    bad = [(SIGN[i], p) for i in range(12) for p, r in va.functional_nature(i).items()
           if ("yogakaraka" in r.tags) != (YOGAKARAKA.get(SIGN[i]) == p)]
    check("the six yogakarakas, and none elsewhere", not bad, first(bad))
    bad = [SIGN[i] for i in range(12) for p, r in va.functional_nature(i).items()
           if ("maraka" in r.tags) != (p in (LORD[(i + 1) % 12], LORD[(i + 6) % 12]))
           or ("badhaka" in r.tags) != (p == LORD[(i + {0: 10, 1: 8, 2: 6}[i % 3]) % 12])]
    check("maraka lords (2nd, 7th) and badhaka lords (11th, 9th, 7th by kind of sign)",
          not bad, first(bad))
    bad = [(p, q) for p in P7 for q, k in zip(P7, FRIENDS[p]) if k != "-"
           and va._natural_relation(p, q)[0] != k]
    check("natural friends, neutrals and enemies", not bad, first(bad))
    bad = [(p, r) for p in P7 for i, r in enumerate(P7 + ["Asc"])
           if av.BENEFIC_PLACES[p][r] != [h + 1 for h, m in enumerate(ref_table(p, i)) if m == "1"]]
    check("Ashtakavarga: all 56 rows, four of them by the reading we state", not bad, first(bad))
    totals = {p: BPHS66[p].count("1") for p in P7}
    check("Ashtakavarga: both readings give 48 49 39 54 56 52 39, in all 337",
          list(totals.values()) == [48, 49, 39, 54, 56, 52, 39] and
          all(sum(len(r) for r in av.BENEFIC_PLACES[p].values()) == totals[p] for p in P7),
          str(totals))


# ---------------------------------------------------------------------------
# 3. Whole charts
# ---------------------------------------------------------------------------
def real_charts(n):
    rnd = random.Random(20260818)
    return [v.compute_vedic_chart(rnd.randint(1930, 2015), rnd.randint(1, 12), rnd.randint(1, 28),
                                  rnd.randint(0, 23), rnd.randint(0, 59), 0, 5.5,
                                  rnd.uniform(-35, 60), rnd.uniform(-120, 150)) for _ in range(n)]


def made_up_charts(n):
    rnd, out = random.Random(7), []
    for _ in range(n):
        lagna = rnd.uniform(0, 360)
        li = int(lagna // 30)
        lon = {p: rnd.uniform(0, 360) for p in P7 + ["Rahu"]}
        lon["Ketu"] = (lon["Rahu"] + 180) % 360
        ps = [v._make_planet(p, lon[p], p in ("Rahu", "Ketu") or
                             (p not in ("Sun", "Moon") and rnd.random() < .3), li) for p in P9]
        out.append(v.VedicChart(0.0, 24.0, lagna, li, SIGN[li], "", 1, ps))
    return out


class Ref:
    """A chart read again from its longitudes, with nothing from the engine."""

    def __init__(self, ch):
        self.lon = {p.name: p.longitude for p in ch.planets}
        self.retro = {p.name: p.retrograde for p in ch.planets}
        self.sign = {p: int(x // 30) for p, x in self.lon.items()}
        self.asc = int(ch.lagna_longitude // 30)
        self.house = {p: (s - self.asc) % 12 + 1 for p, s in self.sign.items()}
        self.waxing = (self.lon["Moon"] - self.lon["Sun"]) % 360 < 180

    def lord(self, h):
        return LORD[(self.asc + h - 1) % 12]

    def houses_of(self, p):
        return {h for h in range(1, 13) if self.lord(h) == p}

    def distance(self, a, b):
        """Which house b is in, counted from a's sign as the 1st."""
        return (self.sign[b] - self.sign[a]) % 12 + 1

    def aspects(self, a, b):
        return self.distance(a, b) in ASPECT[a]

    def tie(self, a, b):
        if a == b:
            return None
        if self.sign[a] == self.sign[b]:
            return "conjunction"
        if LORD[self.sign[a]] == b and LORD[self.sign[b]] == a:
            return "exchange (parivartana)"
        if self.aspects(a, b) and self.aspects(b, a):
            return "mutual aspect"
        return None

    def dignity(self, p):
        x = self.lon[p]
        for q, lo, hi, name in DIGNITY:
            if q == p and lo <= x < hi:
                return name
        host = LORD[self.sign[p]]
        near = self.distance(p, host) in (2, 3, 4, 10, 11, 12)
        word = {("f", 1): "great friend", ("f", 0): "neutral", ("n", 1): "friend",
                ("n", 0): "enemy", ("e", 1): "neutral", ("e", 0): "great enemy"}
        return word[FRIENDS[p][P7.index(host)], int(near)] + "'s sign"

    def combust(self, p):
        gap = abs(self.lon[p] - self.lon["Sun"])
        return min(gap, 360 - gap) <= COMBUST[p][self.retro[p]]

    def role(self, p):
        return va.functional_nature(self.asc, {"Jupiter", "Venus"} | (
            {"Moon"} if self.waxing else set()))[p].tags[0]          # table checked above

    # ---- yogas, from their definitions ------------------------------------
    def yogas(self):
        k, t, out = {1, 4, 7, 10}, {1, 5, 9}, set()
        for name, p, signs in (("Ruchaka", "Mars", "Aries Scorpio Capricorn"),
                               ("Bhadra", "Mercury", "Gemini Virgo"),
                               ("Hamsa", "Jupiter", "Sagittarius Pisces Cancer"),
                               ("Malavya", "Venus", "Taurus Libra Pisces"),
                               ("Sasa", "Saturn", "Capricorn Aquarius Libra")):
            if SIGN[self.sign[p]] in signs.split() and self.house[p] in k:
                out.add((f"{name} Yoga (Pancha Mahapurusha)", (p,)))
        if self.distance("Moon", "Jupiter") in k:
            out.add(("Gaja-Kesari Yoga", ("Jupiter", "Moon")))
        if SIGN[self.asc] in YOGAKARAKA:
            out.add(("Raja Yoga (yogakaraka)", (YOGAKARAKA[SIGN[self.asc]],)))
        for i, a in enumerate(P7):
            for b in P7[i + 1:]:
                if not self.tie(a, b):
                    continue
                ha, hb = self.houses_of(a), self.houses_of(b)
                if (ha & k and hb & t) or (hb & k and ha & t):
                    out.add(("Raja Yoga", tuple(sorted((a, b)))))
                money = {2, 5, 9, 11}
                if (ha | hb) & money and ha & (money | {1}) and hb & (money | {1}):
                    out.add(("Dhana Yoga", tuple(sorted((a, b)))))
        for h in (2, 5, 9, 11):
            if self.house[self.lord(h)] in {2, 5, 9, 11} - {h}:
                out.add((f"Dhana placement {h}", (self.lord(h),)))
        for h, name in ((6, "Harsha"), (8, "Sarala"), (12, "Vimala")):
            if self.house[self.lord(h)] in (6, 8, 12):
                out.add((f"Vipareeta Raja Yoga ({name})", (self.lord(h),)))
        # Phaladeepika 7.26: the lord of the sign of debility, or the planet
        # exalted there, in a kendra from the lagna or the Moon; and the
        # debilitated planet joined or aspected by the lord of its sign.
        exalted_in = {"Aries": "Sun", "Taurus": "Moon", "Capricorn": "Mars", "Virgo": "Mercury",
                      "Cancer": "Jupiter", "Pisces": "Venus", "Libra": "Saturn"}
        for p in P7:
            if self.dignity(p) != "debilitated":
                continue
            host = LORD[self.sign[p]]
            helpers = {host, exalted_in.get(SIGN[self.sign[p]])} - {None}
            if any(self.house[q] in k or self.distance("Moon", q) in k for q in helpers) \
                    or self.sign[host] == self.sign[p] or self.aspects(host, p):
                out.add((f"Neecha-bhanga ({p})", (p,)))
        # BPHS 37.11-13, and no planet in a kendra from the Moon either.
        five = "Mars Mercury Jupiter Venus Saturn".split()
        if not any(self.distance("Moon", p) in (1, 2, 12, 4, 7, 10) for p in five) \
                and not any(self.house[p] in k for p in five + ["Sun"]):
            out.add(("Kemadruma Yoga", ("Moon",)))
        arc = sorted((self.lon[p] - self.lon["Rahu"]) % 360 for p in P7)
        if arc[-1] < 180 or arc[0] > 180:
            out.add(("Kala Sarpa Yoga", ("Rahu", "Ketu")))
        return out

    def bindus(self, p):
        at = [self.sign[q] for q in P7] + [self.asc]
        row = [0] * 12
        for i, s in enumerate(at):
            for h, mark in enumerate(ref_table(p, i)):
                row[(s + h) % 12] += mark == "1"
        return row

    def strength(self, p):
        d1 = {"exalted": 3, "moolatrikona": 2.5, "own": 2, "great friend's sign": 1.5,
              "friend's sign": 1, "neutral's sign": 0, "enemy's sign": -1,
              "great enemy's sign": -1.5, "debilitated": -2}[self.dignity(p)]
        q = F(self.lon[p])
        nav = ref_varga(q, 9)
        up = next(s for s in SIGN if (p, s) in {("Sun", "Aries"), ("Moon", "Taurus"),
                  ("Mars", "Capricorn"), ("Mercury", "Virgo"), ("Jupiter", "Cancer"),
                  ("Venus", "Pisces"), ("Saturn", "Libra")})
        d9 = 2 if nav == up else -1.5 if nav == SIGN[(SIGN.index(up) + 6) % 12] else \
            1.5 if LORD[SIGN.index(nav)] == p else 0
        same = 2 if nav == SIGN[self.sign[p]] else 0
        best = {"Jupiter": 1, "Mercury": 1, "Sun": 10, "Mars": 10, "Saturn": 7, "Moon": 4, "Venus": 4}
        away = abs(self.house[p] - best[p])
        dig = round(1.5 - min(away, 12 - away) * 0.5, 2)
        band = int(self.lon[p] % 30 // 6)
        age = (0, .5, 1, -.5, -1)[band if self.sign[p] % 2 == 0 else 4 - band]
        drik = 0.0
        for a in P7:
            if a != p and self.aspects(a, p):
                drik += {"benefic": .5, "yogakaraka": .5, "malefic": -.5, "neutral": 0}[self.role(a)]
        return round(d1 + d9 + same + dig + age + (1 if self.retro[p] else 0)
                     - (2 if p != "Sun" and self.combust(p) else 0)
                     + max(-1.5, min(1.5, drik)), 2)


    # ---- the two grades, from the rules stated in the engine --------------
    def tags(self, p):
        """The role that counts for p; a node acts for the lord of its sign."""
        return self.role(p if p in P7 else LORD[self.sign[p]])

    def condition(self, p):
        d = self.dignity(p) if p in P7 else ""
        net = {"exalted": 2, "moolatrikona": 1, "own": 1, "great friend's sign": 1, "friend's sign": 1,
               "debilitated": -2, "enemy's sign": -1, "great enemy's sign": -1}.get(d, 0)
        net -= p in COMBUST and self.combust(p)
        net += (self.house[p] in (1, 4, 5, 7, 9, 10)) - (self.house[p] in (6, 8, 12))
        for a in P7:
            if a != p and self.aspects(a, p):
                net += {"benefic": 1, "yogakaraka": 1, "malefic": -1, "neutral": 0}[self.role(a)]
        return "well-placed" if net >= 2 else "afflicted" if net <= -2 else "mixed"

    def support(self, p):
        d = self.dignity(p) if p in P7 else ""
        return ({"yogakaraka": 2, "benefic": 1, "neutral": 0, "malefic": -1}[self.tags(p)]
                + {"well-placed": 1, "mixed": 0, "afflicted": -1}[self.condition(p)]
                + (d in ("exalted", "moolatrikona", "own", "great friend's sign"))
                - (d in ("debilitated", "enemy's sign", "great enemy's sign"))
                - (p in COMBUST and self.combust(p)))

    def tier(self, p):
        s = self.strength(p if p in P7 else LORD[self.sign[p]])
        return "strong" if s >= 3 else "weak" if s <= -1 else "moderate"

    def period(self, maha, antar):
        """Score of a maha and antar pair, and the houses the two own or sit in."""
        score = self.support(maha) + self.support(antar)
        if maha != antar:
            if maha in P7 and antar in P7:
                k = FRIENDS[maha][P7.index(antar)]
                near = self.distance(maha, antar) in (2, 3, 4, 10, 11, 12)
                score += {("f", True): 1, ("n", True): 1, ("n", False): -1, ("e", False): -1}.get((k, near), 0)
            score -= self.distance(maha, antar) in (6, 8, 12)
        core, touched = set(), set()
        for p in (maha, antar):
            core |= self.houses_of(p if p in P7 else LORD[self.sign[p]]) | {self.house[p]}
            touched |= {(self.house[p] + a - 2) % 12 + 1 for a in ASPECT[p]}
        touched |= core
        hard = len(touched & {6, 8, 12})
        soft = len(touched) - hard - (3 in touched)
        score += (soft - hard >= 2) - (hard - soft >= 2)
        raising = {p for n, ps in self.yogas() for p in ps
                   if not n.startswith(("Dhana", "Kemadruma", "Kala"))}
        for p in (maha, antar):
            score += {"strong": .5, "weak": -.5, "moderate": 0}[self.tier(p)]
            if p in P7:
                nav = ref_varga(F(self.lon[p]), 9)
                up = next(SIGN[int(lo // 30)] for q, lo, _, d in DIGNITY if (q, d) == (p, "exalted"))
                if nav in (up, SIGN[self.sign[p]]):
                    score += 1
                elif nav == SIGN[(SIGN.index(up) + 6) % 12]:
                    score -= 1
                elif LORD[SIGN.index(nav)] == p:
                    score += .5
            star = NAKSHATRA_LORDS[int(F(self.lon[p]) / F(40, 3)) % 9]
            score += {"well-placed": .5, "afflicted": -.5, "mixed": 0}[self.condition(star)]
        score += bool({maha, antar} & raising)
        net = sum({"strong": 1, "weak": -1, "moderate": 0}[self.tier(self.lord(h))] for h in core)
        return score + (net >= 1) - (net <= -1), sorted(core)


def section_charts(charts):
    print(f"\n3. Whole charts ({len(charts)})")
    bad = {k: [] for k in ("house", "aspect", "dignity", "combust", "role", "yoga", "tie",
                           "bav", "strength", "condition", "period")}
    for i, ch in enumerate(charts):
        r = Ref(ch)
        cond = va.planet_condition(ch)
        if any(p.house != r.house[p.name] or p.sign != SIGN[r.sign[p.name]] for p in ch.planets):
            bad["house"].append(r.lon)
        asp = {a["planet"]: set(a["aspects_planets"]) for a in v.aspects(ch)}
        for p in P9:
            want = {q for q in P9 if q != p and r.aspects(p, q)}
            if asp[p] != want or set(cond[p].aspects_received) != {
                    q for q in P9 if q != p and r.aspects(q, p)} or set(cond[p].conjunct_with) != {
                    q for q in P9 if q != p and r.sign[q] == r.sign[p]}:
                bad["aspect"].append((p, asp[p], want))
        for p in P7:
            if cond[p].dignity != r.dignity(p):
                bad["dignity"].append((p, r.lon[p], cond[p].dignity, r.dignity(p)))
            if p != "Sun" and cond[p].combust != r.combust(p):
                bad["combust"].append((p, r.lon[p], r.lon["Sun"], r.retro[p]))
            if cond[p].functional_tags[0] != r.role(p):
                bad["role"].append((p, SIGN[r.asc], cond[p].functional_tags))
        got, words = set(), []
        for y in vy.formed_yogas(ch):
            name = y["name"]
            if name == "Dhana placement":
                name += " " + re.search(r"lord of the (\d+)", y["rule"]).group(1)
            two = name in ("Raja Yoga", "Dhana Yoga")
            got.add((name, tuple(sorted(y["planets"]) if two else y["planets"])))
            if two and not y["rule"].endswith("in " + r.tie(*y["planets"])):
                bad["tie"].append(y["rule"])
        if got != r.yogas():
            bad["yoga"].append((got ^ r.yogas(), r.lon, SIGN[r.asc]))
        a = av.compute(ch)
        rows = {p: r.bindus(p) for p in P7}
        if a.bav_by_sign != rows or a.sav_by_sign != [sum(x) for x in zip(*rows.values())] \
                or sum(a.sav_by_sign) != 337 or a.sav_by_house[0] != a.sav_by_sign[r.asc]:
            bad["bav"].append(r.lon)
        st = vs.planetary_strength(ch, cond)
        for p in P7:
            s = r.strength(p)
            tier = "strong" if s >= 3 else "weak" if s <= -1 else "moderate"
            if abs(st[p].score - s) > .011 or (abs(st[p].score - s) < .001 and st[p].tier != tier):
                bad["strength"].append((p, st[p].score, s, st[p].breakdown))
        for node in ("Rahu", "Ketu"):
            if st[node].tier != st[LORD[r.sign[node]]].tier:
                bad["strength"].append((node, st[node].tier))
        for p in P9:
            if cond[p].grade != r.condition(p):
                bad["condition"].append((p, cond[p].grade, r.condition(p)))
        if i % 10 == 0:                                       # all 81 pairs, every 10th chart
            yo = vy.formed_yogas(ch)
            for m in P9:
                for a in P9:
                    got = vp.assess_period(ch, cond, m, a, st, yo)
                    want, core = r.period(m, a)
                    if abs(got.score - want) > .001 or got.core_houses != core:
                        bad["period"].append((m, a, got.score, want, got.factors))
    for key, label in (("house", "signs and whole-sign houses"),
                       ("aspect", "aspects given and received, conjunctions"),
                       ("dignity", "dignity of every planet, by degree and by the lord of its sign"),
                       ("combust", "combustion"), ("role", "the Moon's role follows his phase"),
                       ("yoga", "every yoga: formed when its definition is met, and only then"),
                       ("tie", "each Raja and Dhana yoga names the right kind of link"),
                       ("bav", "Ashtakavarga of every planet, the totals and the houses"),
                       ("strength", "strength score, each part worked out again"),
                       ("condition", "condition of each planet: well-placed, mixed or afflicted"),
                       ("period", "score of every maha and antar pair, worked out again")):
        check(label, not bad[key], first(bad[key]))


# ---------------------------------------------------------------------------
# 4. Dasha and transits
# ---------------------------------------------------------------------------
def ref_chain(moon_lon, born, when, depth=4):
    """The running lords at `when`, straight from the Moon, in exact fractions."""
    day = F(86400)
    star = F(moon_lon) / F(40, 3)
    i, gone = int(star), star - int(star)
    elapsed = F(int((when - born) / timedelta(microseconds=1)), 10**6) / day / F(1461, 4)
    first_lord = i % 9
    at = elapsed + gone * YEARS[NAKSHATRA_LORDS[first_lord]]     # years since the cycle began
    chain, length = [], F(120)
    at %= 120
    j = first_lord
    for _ in range(depth):
        while True:
            span = length * YEARS[NAKSHATRA_LORDS[j % 9]] / 120
            if at < span:
                break
            at -= span
            j += 1
        chain.append((NAKSHATRA_LORDS[j % 9], min(at, span - at) * F(1461, 4) * 86400))
        length = span
    return chain


def section_time():
    print("\n4. Dasha and transits")
    rnd, bad, near = random.Random(3), [], 0
    for _ in range(300):
        born = datetime(rnd.randint(1930, 2010), rnd.randint(1, 12), rnd.randint(1, 28),
                        rnd.randint(0, 23), rnd.randint(0, 59))
        ch = v.compute_vedic_chart(born.year, born.month, born.day, born.hour, born.minute, 0, 5.5,
                                   rnd.uniform(8, 34), rnd.uniform(69, 92))
        moon = next(p for p in ch.planets if p.name == "Moon").longitude
        for _ in range(5):
            when = born + timedelta(days=rnd.uniform(1, 30000))
            want = ref_chain(moon, born, when)
            if min(s for _, s in want) < 2:                      # within 2 s of a change
                near += 1
                continue
            got = [x["lord"] for x in vi.current_dasha(ch, born, when)]
            if got != [x for x, _ in want]:
                bad.append((born, when, got, want))
    check(f"running period, four levels, at 1500 moments ({near} too close to call)", not bad, first(bad))

    # The clock: an hour after a sub-period changes in India, universal time is
    # still 4 1/2 hours before it. The page must already show the new one.
    ch = v.compute_vedic_chart(1984, 3, 2, 6, 40, 0, 5.5, 13.08, 80.27)
    born, moon = datetime(1984, 3, 2, 6, 40), None
    moon = next(p for p in ch.planets if p.name == "Moon").longitude
    t, _, _ = vi.kd.build_dasha_timeline(born, moon, max_level=4)
    ends = [s.end for m in t for b in m.children for a in b.children for s in a.children
            if s.end > datetime(2026, 1, 1)][:40]
    real, bad = vp.utc_now, []
    try:
        for end in ends:
            now = end + timedelta(hours=1)
            vp.utc_now = lambda now=now: now - timedelta(hours=5.5)
            f = vi.analyze(1984, 3, 2, 6, 40, 0, 5.5, 13.08, 80.27, reading=False)["facts"]
            if [x["lord"] for x in f["current_dasha"]] != [x for x, _ in ref_chain(moon, born, now)] \
                    or f["predictions"]["transits"]["date"] != now.strftime("%Y-%m-%d"):
                bad.append((end, f["current_dasha"]))
    finally:
        vp.utc_now = real
    check("\"now\" is taken by the birthplace's clock", not bad, first(bad))

    bad = []
    for ch in real_charts(60):
        r = Ref(ch)
        ut = datetime(2026, 1, 1) + timedelta(days=rnd.uniform(0, 11000))
        sky = v.compute_vedic_chart(ut.year, ut.month, ut.day, ut.hour, ut.minute, ut.second, 0, 0, 0)
        sat, jup = (int(next(p for p in sky.planets if p.name == n).longitude // 30)
                    for n in ("Saturn", "Jupiter"))
        tr = vp.transit_context(ch, ut, ut)
        sm, jm = ((x - r.sign["Moon"]) % 12 + 1 for x in (sat, jup))
        both = [h for h in range(1, 13)
                if ((r.asc + h - 1 - sat) % 12 + 1) in (1, 3, 7, 10)
                and ((r.asc + h - 1 - jup) % 12 + 1) in (1, 5, 7, 9)]
        want = (SIGN[sat], sm, SIGN[jup], jm, sm in (12, 1, 2), sm == 8, both)
        got = (tr["saturn_sign"], tr["saturn_from_moon"], tr["jupiter_sign"], tr["jupiter_from_moon"],
               tr["sade_sati"], tr["ashtama_shani"], tr["double_transit_houses"])
        points = {t["planet"]: (t["sign"], t["house"], t["bindus"])
                  for t in av.transit_overlay(av.compute(ch), ut)}
        want2 = {n: (SIGN[s], (s - r.asc) % 12 + 1, r.bindus(n)[s])
                 for n, s in (("Saturn", sat), ("Jupiter", jup))}
        if got != want or points != want2:
            bad.append((ut, got, want, points, want2))
    check("Saturn and Jupiter in transit: from the Moon, Sade Sati, double transit, points",
          not bad, first(bad))


# ---------------------------------------------------------------------------
# 5. The words
# ---------------------------------------------------------------------------
def section_words(charts):
    print("\n5. What the visitor reads")
    wrong = re.compile(r"\b(\d*[02-9])?[123]th\b|enemys|None")
    text, total, house = [], [], []
    for ch in charts:
        cond = va.planet_condition(ch)
        st, yo = vs.planetary_strength(ch, cond), vy.formed_yogas(ch)
        lines = [y["rule"] + " " + y["note"] for y in yo] + [c.summary for c in cond.values()]
        text += [x for x in lines if "[" in x]
        for maha, antar in (("Sun", "Moon"), ("Venus", "Saturn"), ("Rahu", "Jupiter"),
                            ("Mars", "Ketu"), ("Mercury", "Mercury")):
            a = vp.assess_period(ch, cond, maha, antar, st, yo)
            lines += [a.summary] + a.factors
            if maha == antar and any("the two lords" in f for f in a.factors):
                text.append(f"{maha}-{antar}: {a.factors}")
            shown = [float(m.group(1)) for m in
                     (re.search(r"\(?([+-]\d+(?:\.\d+)?)\)?(?: \[.*\])?$", f) for f in a.factors)]
            if abs(sum(shown) - a.score) > .001 or a.grade != (
                    "favourable" if a.score >= 4 else "challenging" if a.score <= -2 else "mixed"):
                total.append((a.factors, a.score, a.grade))
            named = [int(x) for x in re.findall(r"(\d+)(?:st|nd|rd|th)", a.summary)]
            if named != a.core_houses or len(a.themes) != len(a.core_houses):
                house.append((a.summary, a.core_houses))
        text += [x for x in lines if wrong.search(x)]
    check("no \"1th\", no code brackets, no planet at odds with itself", not text, first(text))
    check("the reasons shown for a period add up to its grade", not total, first(total))
    check("the period summary names every house, in order", not house, first(house))


def main():
    print("Vedic side against separately written references\n")
    section_names()
    section_tables()
    real, made_up = real_charts(N_REAL), made_up_charts(N_MADE_UP)
    section_charts(real + made_up)
    section_time()
    section_words(real + made_up[:1500])

    print()
    if fails:
        print(f"VEDIC VALIDATION FAILED - {'; '.join(fails)}")
        return 1
    print("VEDIC VALIDATION PASSED - the calculations are exact and the rules are")
    print("those of the texts named above.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
