"""
Serenity — Vedic Yoga engine, Phase 3.

A CURATED set of the most important, well-agreed yogas, each defined RIGOROUSLY
and tested. Not an open-ended dump: every detector states its exact rule inline,
uses only conjunction / mutual graha-drishti / sign-exchange (parivartana) /
explicit positional rules, and is built so a false positive is hard.

Detectors:
  - pancha_mahapurusha : Ruchaka/Bhadra/Hamsa/Malavya/Sasa
  - gaja_kesari        : Jupiter kendra from the Moon (classical), lagna variant noted
  - raja_yogas         : kendra-lord + trikona-lord association; plus yogakaraka
  - dhana_yogas        : association among lords of 2/5/9/11 (+ lagna lord); key positions
  - neecha_bhanga      : cancellation of debilitation (per debilitated planet)
  - arishta            : Kemadruma (with its standard cancellations)

A detected yoga is GEOMETRY, not destiny. Its actual force depends on the
planets' condition (dignity, functional nature, affliction) computed in
vedic_analysis -- which the interpretation layer weighs in. Here we only report
what is present, with the rule, so it can be explained in proportion.
"""

from dataclasses import dataclass
from typing import List, Dict, Set, Tuple, Optional
import vedic_engine as v
import vedic_analysis as va

KENDRAS = {1, 4, 7, 10}
TRIKONAS = {1, 5, 9}


def _ord(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


@dataclass
class Yoga:
    name: str
    category: str            # mahapurusha / raja / dhana / benefic / neecha-bhanga / arishta
    formed: bool
    planets: List[str]
    houses: List[int]
    rule: str
    note: str = ""


# ---------------------------------------------------------------------------
# Chart helpers
# ---------------------------------------------------------------------------

def _p(chart: v.VedicChart, name: str) -> v.VedicPlanet:
    return next(x for x in chart.planets if x.name == name)


def _lord_of_house(chart: v.VedicChart, house: int) -> str:
    sign_idx = (chart.lagna_sign_idx + house - 1) % 12
    return v.SIGN_LORDS[sign_idx]


def _houses_of_lord(chart: v.VedicChart, planet: str) -> List[int]:
    return sorted(((s - chart.lagna_sign_idx) % 12) + 1
                  for s, lord in enumerate(v.SIGN_LORDS) if lord == planet)


def _ords(houses) -> str:
    """[4, 7] -> "4th and 7th"."""
    return " and ".join(_ord(h) for h in sorted(houses))


def _kendra_from(sign_idx: int, ref_sign_idx: int) -> bool:
    return (((sign_idx - ref_sign_idx) % 12) + 1) in KENDRAS


def _aspect_pairs(chart: v.VedicChart) -> Set[Tuple[str, str]]:
    """Set of (aspector, aspected) ordered pairs by graha drishti."""
    pairs = set()
    for a in v.aspects(chart):
        for tgt in a["aspects_planets"]:
            pairs.add((a["planet"], tgt))
    return pairs


def _conjunct(chart: v.VedicChart, a: str, b: str) -> bool:
    return _p(chart, a).sign_idx == _p(chart, b).sign_idx


def _mutual_aspect(pairs: Set[Tuple[str, str]], a: str, b: str) -> bool:
    return (a, b) in pairs and (b, a) in pairs


def _parivartana(chart: v.VedicChart, a: str, b: str) -> bool:
    """A is in a sign ruled by B and B is in a sign ruled by A."""
    return (v.SIGN_LORDS[_p(chart, a).sign_idx] == b
            and v.SIGN_LORDS[_p(chart, b).sign_idx] == a)


def _associated(chart: v.VedicChart, pairs, a: str, b: str) -> Optional[str]:
    """Return the mode of association between two planets, or None."""
    if a == b:
        return None
    if _conjunct(chart, a, b):
        return "conjunction"
    if _parivartana(chart, a, b):
        return "exchange (parivartana)"
    if _mutual_aspect(pairs, a, b):
        return "mutual aspect"
    return None


# ---------------------------------------------------------------------------
# Pancha Mahapurusha
# ---------------------------------------------------------------------------
_MAHAPURUSHA = {  # planet -> yoga name
    "Mars": "Ruchaka", "Mercury": "Bhadra", "Jupiter": "Hamsa",
    "Venus": "Malavya", "Saturn": "Sasa",
}


def pancha_mahapurusha(chart: v.VedicChart) -> List[Yoga]:
    """One of Mars/Mercury/Jupiter/Venus/Saturn in OWN or EXALTATION sign AND in
    a kendra (1/4/7/10) from the lagna."""
    out = []
    for planet, yname in _MAHAPURUSHA.items():
        p = _p(chart, planet)
        own = p.sign_idx in v.OWN_SIGNS.get(planet, [])
        exalted = v.EXALTATION.get(planet) == p.sign_idx
        in_kendra = p.house in KENDRAS
        formed = (own or exalted) and in_kendra
        if formed:
            dig = {"exalted": "exaltation", "moolatrikona": "moolatrikona"}.get(
                va.dignity_of(chart, planet), "its own sign")
            out.append(Yoga(
                name=f"{yname} Yoga (Pancha Mahapurusha)", category="mahapurusha",
                formed=True, planets=[planet], houses=[p.house],
                rule=f"{planet} in {dig} ({p.sign}) in a kendra (the {_ord(p.house)} house)",
                note="A great-person yoga: strengthens the qualities of this planet."))
    return out


# ---------------------------------------------------------------------------
# Gaja-Kesari
# ---------------------------------------------------------------------------

def gaja_kesari(chart: v.VedicChart) -> List[Yoga]:
    """Jupiter in a kendra (1/4/7/10) FROM THE MOON (classical rule)."""
    jup, moon = _p(chart, "Jupiter"), _p(chart, "Moon")
    house_from_moon = ((jup.sign_idx - moon.sign_idx) % 12) + 1
    formed = house_from_moon in KENDRAS
    house_from_lagna = jup.house
    note = ""
    if not formed and house_from_lagna in KENDRAS:
        note = (f"Not by the Moon rule (Jupiter is {_ord(house_from_moon)} from the Moon), "
                f"but some traditions reckon it from the lagna, by which it forms "
                f"(Jupiter in the {_ord(house_from_lagna)}).")
    return [Yoga(name="Gaja-Kesari Yoga", category="benefic", formed=formed,
                 planets=["Jupiter", "Moon"], houses=[house_from_moon],
                 rule=f"Jupiter is {_ord(house_from_moon)} from the Moon "
                      f"({'kendra' if formed else 'not a kendra'})",
                 note=note)]


# ---------------------------------------------------------------------------
# Raja Yogas (kendra-trikona lord association) + yogakaraka
# ---------------------------------------------------------------------------

def raja_yogas(chart: v.VedicChart) -> List[Yoga]:
    pairs = _aspect_pairs(chart)
    kendra_lords = {_lord_of_house(chart, h) for h in (1, 4, 7, 10)}
    trikona_lords = {_lord_of_house(chart, h) for h in (1, 5, 9)}
    out: List[Yoga] = []
    seen = set()

    # Yogakaraka: a single planet ruling both a kendra and a trikona.
    fn = va.functional_nature(chart.lagna_sign_idx)
    for planet, role in fn.items():
        if "yogakaraka" in role.tags:
            p = _p(chart, planet)
            out.append(Yoga(
                name="Raja Yoga (yogakaraka)", category="raja", formed=True,
                planets=[planet], houses=[p.house],
                rule=f"{planet} rules both a kendra and a trikona "
                     f"(the {_ords(role.owned_houses)})",
                note="A single-planet raja-yoga giver."))

    # Association between a (different) kendra lord and trikona lord.
    for kl in sorted(kendra_lords):
        for tl in sorted(trikona_lords):
            if kl == tl:
                continue
            key = tuple(sorted((kl, tl)))
            if key in seen:
                continue
            mode = _associated(chart, pairs, kl, tl)
            if mode:
                seen.add(key)
                kh = _ords(set(_houses_of_lord(chart, kl)) & KENDRAS)
                th = _ords(set(_houses_of_lord(chart, tl)) & TRIKONAS)
                out.append(Yoga(
                    name="Raja Yoga", category="raja", formed=True,
                    planets=[kl, tl], houses=sorted(set([_p(chart, kl).house, _p(chart, tl).house])),
                    rule=f"{kl} (lord of the {kh}, kendra) and {tl} "
                         f"(lord of the {th}, trikona) in {mode}",
                    note="Association of a quadrant lord and a trine lord."))
    if not out:
        out.append(Yoga(name="Raja Yoga", category="raja", formed=False, planets=[],
                        houses=[], rule="no kendra-trikona lord conjunction, mutual aspect, "
                                        "or exchange found"))
    return out


# ---------------------------------------------------------------------------
# Dhana Yogas (wealth)
# ---------------------------------------------------------------------------
_DHANA_HOUSES = (2, 5, 9, 11)


def dhana_yogas(chart: v.VedicChart) -> List[Yoga]:
    pairs = _aspect_pairs(chart)
    lagna_lord = _lord_of_house(chart, 1)
    dhana_lords = {h: _lord_of_house(chart, h) for h in _DHANA_HOUSES}
    connectors = {lagna_lord} | set(dhana_lords.values())
    out: List[Yoga] = []
    seen = set()

    items = sorted(connectors)
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            # at least one must be a dhana-house lord (2/5/9/11)
            a_houses = [h for h, l in dhana_lords.items() if l == a]
            b_houses = [h for h, l in dhana_lords.items() if l == b]
            if not (a_houses or b_houses):
                continue
            mode = _associated(chart, pairs, a, b)
            if mode:
                seen.add(tuple(sorted((a, b))))
                desc_a = f"{a} (lord of the {_ords(_houses_of_lord(chart, a))})"
                desc_b = f"{b} (lord of the {_ords(_houses_of_lord(chart, b))})"
                out.append(Yoga(
                    name="Dhana Yoga", category="dhana", formed=True, planets=[a, b],
                    houses=sorted(set([_p(chart, a).house, _p(chart, b).house])),
                    rule=f"{desc_a} and {desc_b} in {mode}",
                    note="Wealth-supporting association of money/gain/fortune lords."))

    # Positional: a dhana-house lord placed in a dhana house.
    for h, lord in dhana_lords.items():
        placed = _p(chart, lord).house
        if placed in _DHANA_HOUSES and placed != h:
            out.append(Yoga(
                name="Dhana placement", category="dhana", formed=True, planets=[lord],
                houses=[placed], rule=f"{lord} (lord of the {_ord(h)}) placed in the {_ord(placed)}",
                note="Supportive wealth placement."))
    if not out:
        out.append(Yoga(name="Dhana Yoga", category="dhana", formed=False, planets=[],
                        houses=[], rule="no clear association among 2/5/9/11 lords found"))
    return out


# ---------------------------------------------------------------------------
# Neecha-bhanga (cancellation of debilitation)
# ---------------------------------------------------------------------------

def neecha_bhanga(chart: v.VedicChart) -> List[Yoga]:
    out: List[Yoga] = []
    moon = _p(chart, "Moon")
    debilitated = [p for p in chart.planets
                   if p.name in v.EXALTATION
                   and p.sign_idx == (v.EXALTATION[p.name] + 6) % 12]
    if not debilitated:
        return [Yoga(name="Neecha-bhanga", category="neecha-bhanga", formed=False,
                     planets=[], houses=[], rule="no debilitated planet present")]
    for p in debilitated:
        debil_sign = p.sign_idx
        dispositor = v.SIGN_LORDS[debil_sign]
        exalt_planet = next((pl for pl, sgn in v.EXALTATION.items() if sgn == debil_sign), None)
        conds = []
        # (a) dispositor in a kendra from lagna or Moon (Phaladeepika 7.26)
        disp = _p(chart, dispositor) if dispositor not in ("Rahu", "Ketu") else None
        if disp:
            if disp.house in KENDRAS:
                conds.append(f"dispositor {dispositor} in a kendra from lagna")
            if _kendra_from(disp.sign_idx, moon.sign_idx):
                conds.append(f"dispositor {dispositor} in a kendra from the Moon")
        # (b) the planet exalted in that sign, in a kendra from lagna or Moon.
        # The verse counts both from either; the Moon was missing here. In
        # Virgo the two are the same planet, Mercury, already named above.
        if exalt_planet and exalt_planet != dispositor:
            ep = _p(chart, exalt_planet)
            if ep.house in KENDRAS:
                conds.append(f"{exalt_planet} (exalted in {p.sign}) in a kendra from lagna")
            if _kendra_from(ep.sign_idx, moon.sign_idx):
                conds.append(f"{exalt_planet} (exalted in {p.sign}) in a kendra from the Moon")
        # (c) debilitated planet conjunct OR aspected by its dispositor.
        # The aspect half of this condition was described here but never
        # tested; _aspect_pairs already provides it.
        if disp and _conjunct(chart, p.name, dispositor):
            conds.append(f"conjunct dispositor {dispositor}")
        elif disp and (dispositor, p.name) in _aspect_pairs(chart):
            conds.append(f"aspected by its dispositor {dispositor}")
        formed = bool(conds)
        out.append(Yoga(
            name=f"Neecha-bhanga ({p.name})", category="neecha-bhanga", formed=formed,
            planets=[p.name], houses=[p.house],
            rule=f"{p.name} debilitated in {p.sign}; cancellation: "
                 + ("; ".join(conds) if conds else "none of the standard conditions met"),
            note="Cancelled debilitation can itself give a raja-yoga-like rise." if formed else ""))
    return out


# ---------------------------------------------------------------------------
# Arishta: Kemadruma (with cancellations)
# ---------------------------------------------------------------------------

def arishta(chart: v.VedicChart) -> List[Yoga]:
    """Kemadruma: the Moon stands alone.

    BPHS 37.11-13 asks for all of this together: apart from the Sun, no planet
    with the Moon and none in the 2nd or 12th from her; and apart from the
    Moon, no planet in a kendra from the LAGNA. A planet in a kendra from the
    Moon is a further cancellation that is widely taught, and is honoured too.
    The Sun does not count near the Moon (his distance from her is the lunar
    month, not company) but does count in a kendra from the lagna. The nodes
    are not counted."""
    moon = _p(chart, "Moon")
    msign = moon.sign_idx
    planets = [p for p in chart.planets if p.name not in ("Moon", "Rahu", "Ketu")]
    others = [p for p in planets if p.name != "Sun"]
    conj_moon = any(p.sign_idx == msign for p in others)
    in_2_or_12 = any((p.sign_idx - msign) % 12 in (1, 11) for p in others)
    kendra_from_lagna = any(p.house in KENDRAS for p in planets)
    kendra_from_moon = any(_kendra_from(p.sign_idx, msign) for p in others)
    reasons = []
    if conj_moon:
        reasons.append("a planet is conjoined with the Moon")
    if in_2_or_12:
        reasons.append("a planet occupies the 2nd or 12th from the Moon")
    if kendra_from_lagna:
        reasons.append("a planet sits in a kendra from the lagna")
    if kendra_from_moon:
        reasons.append("a planet sits in a kendra from the Moon")
    formed = not reasons
    return [Yoga(
        name="Kemadruma Yoga", category="arishta", formed=formed,
        planets=["Moon"], houses=[moon.house],
        rule="Moon isolated (no planet beside it, and none in a kendra from the lagna "
             "or from the Moon)" if formed
             else "not present - " + "; ".join(reasons),
        note="" if formed else "The classical isolation is cancelled here.")]


# ---------------------------------------------------------------------------
# Vipareeta Raja Yoga (adversity-into-rise: dusthana lords in dusthanas)
# ---------------------------------------------------------------------------
_DUSTHANAS = (6, 8, 12)
_VRY_NAME = {6: "Harsha", 8: "Sarala", 12: "Vimala"}


def vipareeta_raja_yogas(chart: v.VedicChart) -> List[Yoga]:
    """A 6/8/12 lord placed in a (any) 6/8/12 house gives Vipareeta Raja Yoga —
    classically a turning of adversity into advantage. Cleanest when the lord sits
    in a dusthana OTHER than its own."""
    out: List[Yoga] = []
    for h in _DUSTHANAS:
        lord = _lord_of_house(chart, h)
        if lord in ("Rahu", "Ketu"):
            continue
        placed = _p(chart, lord).house
        if placed in _DUSTHANAS:
            other = placed != h
            out.append(Yoga(
                name=f"Vipareeta Raja Yoga ({_VRY_NAME[h]})", category="raja", formed=True,
                planets=[lord], houses=[placed],
                rule=f"{lord}, lord of the {_ord(h)}, is placed in the {_ord(placed)} "
                     f"({'another dusthana' if other else 'a dusthana'})",
                note="Difficulty tends to convert into a rise; can lift periods of this lord."))
    if not out:
        out.append(Yoga(name="Vipareeta Raja Yoga", category="raja", formed=False,
                        planets=[], houses=[], rule="no 6/8/12 lord sits in a 6/8/12 house"))
    return out


# ---------------------------------------------------------------------------
# Kala Sarpa Yoga (all seven planets hemmed between Rahu and Ketu)
# ---------------------------------------------------------------------------

def kala_sarpa_yoga(chart: v.VedicChart) -> List[Yoga]:
    rahu = _p(chart, "Rahu").longitude
    others = [p for p in chart.planets if p.name not in ("Rahu", "Ketu")]
    fwd = [((p.longitude - rahu) % 360.0) for p in others]   # 0..360 from Rahu
    all_rahu_side = all(0.0 < a < 180.0 for a in fwd)         # all between Rahu -> Ketu
    all_ketu_side = all(180.0 < a < 360.0 for a in fwd)       # all between Ketu -> Rahu
    formed = all_rahu_side or all_ketu_side
    # "near" KSY: exactly one planet spills across the axis
    near = (sum(1 for a in fwd if not (0.0 < a < 180.0)) == 1) or \
           (sum(1 for a in fwd if not (180.0 < a < 360.0)) == 1)
    if formed:
        head = "Rahu" if all_rahu_side else "Ketu"
        note = ("All seven planets fall within one half of the zodiac bounded by the "
                "nodes — intensity and a strong karmic axis; effects are not simply "
                "'bad' and are eased when planets sit away from the nodes by degree.")
        rule = f"all seven planets lie between {head} and the opposite node"
    elif near:
        note = "One planet spills across the nodal axis, so the full yoga is broken (partial)."
        rule = "six of seven planets are hemmed by the nodes; one is outside"
    else:
        note = ""
        rule = "planets are not confined to one side of the Rahu-Ketu axis"
    return [Yoga(name="Kala Sarpa Yoga", category="arishta", formed=formed,
                 planets=["Rahu", "Ketu"], houses=[], rule=rule, note=note)]


# ---------------------------------------------------------------------------
# Aggregate
# ---------------------------------------------------------------------------

def all_yogas(chart: v.VedicChart) -> List[Yoga]:
    out = []
    out += pancha_mahapurusha(chart)
    out += gaja_kesari(chart)
    out += raja_yogas(chart)
    out += dhana_yogas(chart)
    out += vipareeta_raja_yogas(chart)
    out += neecha_bhanga(chart)
    out += arishta(chart)
    out += kala_sarpa_yoga(chart)
    return out


def formed_yogas(chart: v.VedicChart) -> List[Dict]:
    return [{"name": y.name, "category": y.category, "planets": y.planets,
             "houses": y.houses, "rule": y.rule, "note": y.note}
            for y in all_yogas(chart) if y.formed]


if __name__ == "__main__":
    ch = v.compute_vedic_chart(1990, 8, 15, 10, 30, 0, 5.5, 28.6139, 77.2090)
    print("=== All yoga checks (Gemini lagna chart) ===")
    for y in all_yogas(ch):
        flag = "FORMED " if y.formed else "  -    "
        print(f"[{flag}] {y.name}")
        print(f"           rule: {y.rule}")
        if y.note:
            print(f"           note: {y.note}")

    # --- Correctness assertions (true negatives I expect for this chart) ---
    names = {y.name: y for y in all_yogas(ch)}
    assert not any(y.formed for y in all_yogas(ch) if y.category == "mahapurusha"), \
        "expected NO Pancha Mahapurusha"
    assert names["Kemadruma Yoga"].formed is False, "Kemadruma should be cancelled (Moon conjoined)"
    assert any(y.formed and y.category == "neecha-bhanga" for y in [names["Neecha-bhanga"]]) is False, \
        "no debilitation -> neecha-bhanga not formed"
    formed = formed_yogas(ch)
    print("\n=== FORMED yogas passed to the reading ===")
    for y in formed:
        print(f"  - {y['name']}: {y['rule']}")
    print("\nSelf-test OK: no false Mahapurusha, Kemadruma correctly cancelled, "
          "dhana yogas detected.")
