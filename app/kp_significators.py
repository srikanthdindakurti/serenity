"""
KP Astrology Engine — Significators (corrected & extended)

Implements the canonical KP four-step signification model CONSISTENTLY, plus
the sub-lord gatekeeper, node agency, and significator-strength refinements.

KP four-step theory — houses signified BY a planet, in order of strength:
  Step 1: the star (nakshatra) lord of the planet -> its occupied + owned houses
  Step 2: the planet itself -> its occupied + owned houses
  Step 3: (gatekeeper) the SUB lord of the planet -> permits/denies the result
  Step 4: the star lord of the sub lord (a finer confirmation)

Significators OF a house (the dual view), strongest -> weakest:
  A: planets in the star of an OCCUPANT of the house
  B: the OCCUPANT(s)
  C: planets in the star of the OWNER of the house
  D: the OWNER

Sub-lord gatekeeper (KSK's central rule): "the star lord promises, the sub lord
disposes." A planet/dasha lord offers the houses signified by its star lord, but
its OWN sub lord decides whether that offer fructifies.

Rahu/Ketu agency (priority): conjunction -> aspect -> dispositor -> own star lord
"""

from dataclasses import dataclass, field
from typing import Dict, List, Set
import kp_engine as kp

NODES = {"Rahu", "Ketu"}
# One nakshatra pada. KP judges conjunction by this quadrant of a
# constellation rather than by the wider Vedic/Western orbs. kp_ruling
# imports this same value so a node cannot count as conjoined in one place
# and separate in another.
CONJUNCTION_ORB = 3.0 + 20.0 / 60.0
# (No ASPECT_ORB: node aspects below are judged by HOUSE distance, the KP
# way, not by a degree orb. A constant existed here but was never used.)

SPECIAL_ASPECTS = {"Mars": [4, 7, 8], "Jupiter": [5, 7, 9], "Saturn": [3, 7, 10]}
DEFAULT_ASPECTS = [7]
ALL_PLANETS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter",
               "Venus", "Saturn", "Rahu", "Ketu"]


@dataclass
class ChartIndex:
    planet_by_name: Dict[str, kp.PlanetPosition]
    occupants: Dict[int, List[str]]
    owner_of_house: Dict[int, str]
    houses_owned_by: Dict[str, List[int]]
    star_lord_of: Dict[str, str]
    sub_lord_of: Dict[str, str]
    planets_in_star_of: Dict[str, List[str]]


def build_index(chart: kp.Chart) -> ChartIndex:
    planet_by_name = {p.name: p for p in chart.planets}
    occupants: Dict[int, List[str]] = {h: [] for h in range(1, 13)}
    for p in chart.planets:
        occupants[p.house].append(p.name)
    owner_of_house = {c.house: c.chain.sign_lord for c in chart.cusps}
    houses_owned_by: Dict[str, List[int]] = {}
    for h, owner in owner_of_house.items():
        houses_owned_by.setdefault(owner, []).append(h)
    star_lord_of = {p.name: p.chain.star_lord for p in chart.planets}
    sub_lord_of = {p.name: p.chain.sub_lord for p in chart.planets}
    planets_in_star_of: Dict[str, List[str]] = {n: [] for n in ALL_PLANETS}
    for p in chart.planets:
        planets_in_star_of.setdefault(p.chain.star_lord, []).append(p.name)
    return ChartIndex(planet_by_name, occupants, owner_of_house, houses_owned_by,
                      star_lord_of, sub_lord_of, planets_in_star_of)


def _ang_sep(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def node_represents(node_name: str, chart: kp.Chart, idx: ChartIndex) -> List[str]:
    node = idx.planet_by_name[node_name]
    conj = [p.name for p in chart.planets
            if p.name != node_name and p.name not in NODES
            and _ang_sep(p.longitude, node.longitude) <= CONJUNCTION_ORB]
    if conj:
        return conj
    aspecting = []
    for p in chart.planets:
        if p.name == node_name or p.name in NODES:
            continue
        aspects = SPECIAL_ASPECTS.get(p.name, DEFAULT_ASPECTS)
        for hdist in aspects:
            target = ((p.house - 1 + (hdist - 1)) % 12) + 1
            if target == node.house:
                aspecting.append(p.name)
                break
    if aspecting:
        return aspecting
    if node.chain.sign_lord:
        return [node.chain.sign_lord]
    return [idx.star_lord_of[node_name]]


def _own_houses(name: str, idx: ChartIndex) -> Set[int]:
    p = idx.planet_by_name[name]
    houses = {p.house}
    houses.update(idx.houses_owned_by.get(name, []))
    return houses


def _agency_houses(node_name: str, chart: kp.Chart, idx: ChartIndex) -> Set[int]:
    """Houses a node inherits from the planet(s) it represents.

    DIRECT (shallow) substitution: the node takes on the representative's
    physical mantle -- the houses it OCCUPIES and OWNS -- and nothing further.
    It deliberately does NOT also absorb the representative's star lord.

    Two reasons. First, stellar primacy: a node already has its own star
    lord, which is its Grade I channel. Pulling in the agent's star lord as
    well would give the node two competing stellar channels and dilute its
    actual nakshatra placement. Second, symmetry: with direct substitution,
    houses_signified_by_planet() and house_significators() mirror each other
    exactly, which is a property validate_significators.py can test. The
    deeper reading broke that mirror for 63% of node views."""
    houses: Set[int] = set()
    for rep in node_represents(node_name, chart, idx):
        if rep in idx.planet_by_name:
            houses |= _own_houses(rep, idx)
    return houses


def houses_signified_by_planet(name: str, chart: kp.Chart, idx: ChartIndex,
                               include_sub: bool = False) -> Set[int]:
    """Full KP signification: star lord (primary) + own houses + node agency."""
    houses: Set[int] = set()
    houses |= _own_houses(name, idx)
    sl = idx.star_lord_of.get(name)
    if sl and sl in idx.planet_by_name:
        houses |= _own_houses(sl, idx)
        if sl in NODES:
            houses |= _agency_houses(sl, chart, idx)
    if name in NODES:
        houses |= _agency_houses(name, chart, idx)
    if include_sub:
        sub = idx.sub_lord_of.get(name)
        if sub and sub in idx.planet_by_name:
            houses |= _own_houses(sub, idx)
            if sub in NODES:
                houses |= _agency_houses(sub, chart, idx)
    return houses


def sub_lord_signifies(name: str, chart: kp.Chart, idx: ChartIndex) -> Set[int]:
    sub = idx.sub_lord_of.get(name)
    if not sub or sub not in idx.planet_by_name:
        return set()
    houses = _own_houses(sub, idx)
    sl = idx.star_lord_of.get(sub)
    if sl and sl in idx.planet_by_name:
        houses |= _own_houses(sl, idx)
    if sub in NODES:
        houses |= _agency_houses(sub, chart, idx)
    return houses


def gatekeeper_verdict(name: str, group: Set[int], negating: Set[int],
                       chart: kp.Chart, idx: ChartIndex) -> str:
    sub_h = sub_lord_signifies(name, chart, idx)
    helps = bool(sub_h & group)
    hurts = bool(sub_h & negating)
    if hurts and not helps:
        return "denies"
    if helps and not hurts:
        return "supports"
    return "neutral"


@dataclass
class HouseSignificators:
    house: int
    A: List[str] = field(default_factory=list)
    B: List[str] = field(default_factory=list)
    C: List[str] = field(default_factory=list)
    D: List[str] = field(default_factory=list)

    def ranked(self) -> List[str]:
        out, seen = [], set()
        for tier in (self.A, self.B, self.C, self.D):
            for pl in tier:
                if pl not in seen:
                    seen.add(pl)
                    out.append(pl)
        return out


def house_significators(house: int, chart: kp.Chart, idx: ChartIndex) -> HouseSignificators:
    occ = idx.occupants[house]
    owner = idx.owner_of_house[house]
    # Category A is "any planet in the constellation of an occupant" -- with
    # no exclusion clause in the canonical KP literature. The categories are
    # ranked tiers, not a mutually exclusive partition: a planet may qualify
    # for several, and ranked() keeps it at its strongest. Excluding planets
    # that also occupy the house demoted genuine Grade I significators to
    # Grade II, including the self-star case (a planet occupying a house
    # while in its own star, which KP treats as strong). Note category C
    # below carries no such exclusion either.
    A = [p.name for p in chart.planets if p.chain.star_lord in occ]
    B = list(occ)
    C = [p.name for p in chart.planets if p.chain.star_lord == owner]
    D = [owner]
    for node_name in NODES:
        if node_name in idx.planet_by_name:
            reps = set(node_represents(node_name, chart, idx))
            # The node itself stands in for its representative.
            if reps & set(occ) and node_name not in B:
                B.append(node_name)
            if owner in reps and node_name not in D:
                D.append(node_name)
            # And any planet tenanting that NODE's star is, in effect, in the
            # star of the representative -- the KP rule that a planet in the
            # constellation of a node gives the results of the node's agent.
            # Without this, houses_signified_by_planet() would grant those
            # houses while this table withheld them.
            for pl in idx.planets_in_star_of.get(node_name, []):
                if reps & set(occ) and pl not in A:
                    A.append(pl)
                if owner in reps and pl not in C:
                    C.append(pl)
    return HouseSignificators(house, A, B, C, D)


def all_house_significators(chart, idx) -> Dict[int, HouseSignificators]:
    return {h: house_significators(h, chart, idx) for h in range(1, 13)}


def planet_strength_flags(name: str, chart: kp.Chart, idx: ChartIndex) -> dict:
    in_own_star = idx.star_lord_of.get(name) == name
    tenants = [t for t in idx.planets_in_star_of.get(name, []) if t != name]
    return {"in_own_star": in_own_star, "empty_star": len(tenants) == 0,
            "star_tenants": tenants}


def strong_significators(house: int, chart: kp.Chart, idx: ChartIndex) -> List[str]:
    hs = house_significators(house, chart, idx)
    base = hs.ranked()
    def key(pl):
        f = planet_strength_flags(pl, chart, idx)
        tier = 0 if pl in hs.A else 1 if pl in hs.B else 2 if pl in hs.C else 3
        own = 0 if f["in_own_star"] else 1
        # An untenanted planet ("empty star") has no tenant to delegate its
        # results to, so it delivers its own occupancy and lordship directly
        # and is the stronger significator within its tier.
        empty = 0 if f["empty_star"] else 1
        return (tier, own, empty)
    return sorted(base, key=key)


# ----------------------------------------------------------------------------
# Backward-compatible CSL verdict (kept for callers/tests; uses 4-step model)
# ----------------------------------------------------------------------------

@dataclass
class CSLVerdict:
    house: int
    csl: str
    signified_houses: List[int]
    note: str


def cuspal_sub_lord_verdict(house: int, chart: kp.Chart, idx: ChartIndex) -> CSLVerdict:
    """The Cuspal Sub Lord of a cusp and the houses it signifies under the full
    four-step model (its star lord + its own + agency)."""
    cusp = next(c for c in chart.cusps if c.house == house)
    csl = cusp.chain.sub_lord
    if csl in idx.planet_by_name:
        signified = houses_signified_by_planet(csl, chart, idx)
        note = f"CSL {csl}; star lord {idx.star_lord_of.get(csl)}"
    else:
        signified = set()
        note = f"CSL {csl} not a graha"
    return CSLVerdict(house=house, csl=csl,
                      signified_houses=sorted(signified), note=note)
