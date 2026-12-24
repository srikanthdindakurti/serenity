"""
Serenity — Vedic Strength (additive, Phase 5 of the Vedic refinements).

A COMPOSITE planetary-strength model used to sharpen period grading. It combines
the classical strength factors that can be computed cleanly on a whole-sign
chart:

  - Sthana (positional) via D1 dignity (exalted / moolatrikona / own / friend ...)
  - Varga via the NAVAMSA: dignity in D9 and vargottama (Parashara's "the fruit is
    seen in the navamsa")
  - Dig Bala (directional) by house, whole-sign-consistent
  - Avastha (baladi: infant/youth/adult/old/dead by degree-in-sign)
  - Cheshta (motional): retrograde planets are treated as strong (Parashari view)
  - Drik (aspectual): net of functional-benefic vs functional-malefic aspects
  - Combustion penalty

HONEST SCOPE: this is a composite strength TIER, not the full six-fold Virupa
Shadbala. It deliberately omits the intricate Kala-Bala sub-components (Ayana via
declination, Tribhaga, year/month/day/hour lords, Yuddha) and a full Saptavargaja
total -- those are minor or source-variant contributors, are the most error-prone
to compute, and sit awkwardly on whole-sign houses. The factors here are the ones
that move a period grade reliably, each computed correctly.

Nothing in this module mutates existing behaviour; it only provides new inputs
that vedic_predict folds into the grade as additional weighted terms.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Tuple
import vedic_engine as v
import vedic_analysis as va

CLASSICAL = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]

# Bhava karakas (primary natural significator of each house), BPHS.
BHAVA_KARAKA = {1: "Sun", 2: "Jupiter", 3: "Mars", 4: "Moon", 5: "Jupiter",
                6: "Mars", 7: "Venus", 8: "Saturn", 9: "Jupiter", 10: "Mercury",
                11: "Jupiter", 12: "Saturn"}

# House of full directional strength (Dig Bala) per planet.
DIG_STRONG_HOUSE = {"Jupiter": 1, "Mercury": 1, "Sun": 10, "Mars": 10,
                    "Saturn": 7, "Moon": 4, "Venus": 4}


def _p(chart, name):
    return next(x for x in chart.planets if x.name == name)


# ---------------------------------------------------------------------------
# Components
# ---------------------------------------------------------------------------

def dig_bala_house(planet: str, house: int) -> float:
    """Whole-sign Dig Bala, 0..60. Full at the planet's strong kendra, zero at the
    opposite house, linear by house-distance between them."""
    strong = DIG_STRONG_HOUSE.get(planet)
    if strong is None:
        return 30.0                       # nodes: neutral
    weak = ((strong - 1 + 6) % 12) + 1
    dist = abs(house - weak)
    dist = min(dist, 12 - dist)           # 0..6 (0 at weak house, 6 at strong)
    return (dist / 6.0) * 60.0


_AVASTHA_ORDER = ["Infant", "Youth", "Adult", "Old", "Dead"]
# In the order of BPHS 45.4: an adult planet gives its full result, a youth
# half, an infant a quarter, an old one a negligible part and a dead one none.
_AVASTHA_FACTOR = {"Infant": 0.0, "Youth": 0.5, "Adult": 1.0,
                   "Old": -0.5, "Dead": -1.0}


def baladi_avastha(deg_in_sign: float, sign_idx: int) -> Tuple[str, float]:
    """Infant/Youth/Adult/Old/Dead by degree in sign -> (name, factor).

    The five states run in 6-degree bands, but the ORDER DEPENDS ON THE SIGN:
    forward in odd (male) signs -- Aries, Gemini, Leo, Libra, Sagittarius,
    Aquarius -- and REVERSED in even (female) signs, so that a planet at 2
    degrees of Taurus is Dead rather than Infant. This reversal was missing,
    which inverted the avastha for every placement in an even sign, i.e. about
    half of them.

    sign_idx is 0-based, so odd signs are the EVEN indices.
    """
    band = min(int(deg_in_sign // 6), 4)
    order = _AVASTHA_ORDER if sign_idx % 2 == 0 else list(reversed(_AVASTHA_ORDER))
    name = order[band]
    return name, _AVASTHA_FACTOR[name]


def _d9_sign_map(chart) -> Dict[str, int]:
    d9 = v.compute_varga_chart(chart, "D9")
    return {pl.name: pl.sign_idx for pl in d9["placements"]}


def navamsa_dignity(chart, planet: str, d9map: Dict[str, int]) -> Tuple[str, bool]:
    """(dignity in D9, vargottama?). Vargottama = same sign in D1 and D9."""
    if planet in ("Rahu", "Ketu"):
        return "node", False
    p = _p(chart, planet)
    d9_sign = d9map[planet]
    vargottama = (p.sign_idx == d9_sign)
    ex = v.EXALTATION.get(planet)
    if ex is not None and d9_sign == ex:
        dig = "exalted"
    elif ex is not None and d9_sign == (ex + 6) % 12:
        dig = "debilitated"
    elif d9_sign in v.OWN_SIGNS.get(planet, []):
        dig = "own"
    else:
        dig = "neutral"
    return dig, vargottama


def nakshatra_lord(chart, planet: str) -> str:
    return _p(chart, planet).nakshatra_lord


# ---------------------------------------------------------------------------
# Composite strength per planet
# ---------------------------------------------------------------------------

_DIG_DIGNITY = {"exalted": 3.0, "moolatrikona": 2.5, "own": 2.0,
                "great friend's sign": 1.5, "friend's sign": 1.0, "neutral": 0.0,
                "enemy's sign": -1.0, "great enemy's sign": -1.5, "debilitated": -2.0}


@dataclass
class PlanetStrength:
    planet: str
    score: float
    tier: str                 # strong / moderate / weak
    breakdown: Dict[str, float]
    navamsa: str = "neutral"  # dignity in D9
    vargottama: bool = False
    dispositor: str = ""      # for nodes


def planetary_strength(chart, cond) -> Dict[str, PlanetStrength]:
    """Composite strength tier per planet. `cond` = vedic_analysis.planet_condition."""
    d9map = _d9_sign_map(chart)
    # Pass the chart-derived benefics so a waning Moon and a Mercury in
    # malefic company are classified as they actually are -- otherwise the
    # drik component below grades aspects against the unconditional table.
    fn = va.functional_nature(chart.lagna_sign_idx, va.natural_benefics_in(chart))
    out: Dict[str, PlanetStrength] = {}

    for planet in CLASSICAL:
        p = _p(chart, planet)
        c = cond[planet]
        bd: Dict[str, float] = {}

        # Sthana via D1 dignity
        bd["dignity"] = _DIG_DIGNITY.get(c.dignity, 0.0)

        # Navamsa dignity + vargottama
        d9dig, vgo = navamsa_dignity(chart, planet, d9map)
        nav = {"exalted": 2.0, "own": 1.5, "debilitated": -1.5}.get(d9dig, 0.0)
        if vgo:
            nav += 2.0
        bd["navamsa"] = nav

        # Dig bala (scaled to about +-1.5)
        bd["dig_bala"] = round((dig_bala_house(planet, p.house) - 30.0) / 30.0 * 1.5, 2)

        # Avastha
        _av_name, av_factor = baladi_avastha(p.degrees_in_sign, p.sign_idx)
        bd["avastha"] = av_factor

        # Cheshta: retrograde -> strong (Parashari). Sun/Moon never retrograde.
        bd["cheshta"] = 1.0 if p.retrograde else 0.0

        # Combustion penalty
        bd["combust"] = -2.0 if c.combust else 0.0

        # Drik: aspects from functional benefics (+) / malefics (-)
        drik = 0.0
        for asp in c.aspects_received:
            tags = fn[asp].tags if asp in fn else []
            if "benefic" in tags or "yogakaraka" in tags:
                drik += 0.5
            if "malefic" in tags:
                drik -= 0.5
        bd["drik"] = max(-1.5, min(1.5, drik))

        score = round(sum(bd.values()), 2)
        tier = "strong" if score >= 3.0 else ("weak" if score <= -1.0 else "moderate")
        out[planet] = PlanetStrength(planet=planet, score=score, tier=tier, breakdown=bd,
                                     navamsa=d9dig, vargottama=vgo)

    # Nodes take their dispositor's tier (they have no classical Shadbala).
    for node in ("Rahu", "Ketu"):
        disp = v.SIGN_LORDS[_p(chart, node).sign_idx]
        base = out.get(disp)
        out[node] = PlanetStrength(
            planet=node, score=(base.score if base else 0.0),
            tier=(base.tier if base else "moderate"),
            breakdown={"via_dispositor": base.score if base else 0.0}, dispositor=disp)
    return out


def strength_tier(strengths: Dict[str, PlanetStrength], planet: str) -> str:
    s = strengths.get(planet)
    return s.tier if s else "moderate"


def serialize_strength(strengths: Dict[str, PlanetStrength]) -> Dict[str, dict]:
    return {n: {"score": s.score, "tier": s.tier, "breakdown": s.breakdown,
                "navamsa": s.navamsa, "vargottama": s.vargottama,
                **({"dispositor": s.dispositor} if s.dispositor else {})}
            for n, s in strengths.items()}


if __name__ == "__main__":
    ch = v.compute_vedic_chart(1990, 8, 15, 10, 30, 0, 5.5, 28.6139, 77.2090)
    cond = va.planet_condition(ch)
    st = planetary_strength(ch, cond)
    print("Composite planetary strength (your chart):")
    print(f"{'planet':8} {'score':>6}  {'tier':9} breakdown")
    for n in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
        s = st[n]
        bd = ", ".join(f"{k}={val:+.1f}" for k, val in s.breakdown.items() if val)
        extra = f" (via {s.dispositor})" if s.dispositor else ""
        print(f"{n:8} {s.score:>6.2f}  {s.tier:9} {bd}{extra}")
    tiers = [st[n].tier for n in CLASSICAL]
    assert len(set(tiers)) >= 2, "strength should discriminate across planets"
    print("\nSelf-test OK: strength discriminates (not all one tier).")
