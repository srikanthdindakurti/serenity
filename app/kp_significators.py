# From kp-astrology 0.2.0, significators.py. Change it there; see tools/engine_from_package.py.
"""
Significators: the four-level house table and what each planet signifies.

Houses signified BY a planet, strongest first:
  1. those its star (nakshatra) lord occupies and owns
  2. those it occupies and owns itself
Its SUB lord then permits or denies the result: "the star lord promises, the
sub lord disposes" (gatekeeper_verdict below).

Significators OF a house, strongest first:
  A: planets in the star of an OCCUPANT of the house
  B: the OCCUPANT(s)
  C: planets in the star of the OWNER of the house
  D: the OWNER

Rahu and Ketu own no sign. They act for other planets, and take on the houses
those occupy and own; see node_agency(). Within a level they are the strongest:
"nodes are stronger than planets" (Krishnamurti, Reader III).
"""

from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple
import kp_engine as kp

NODES = ("Rahu", "Ketu")
# A planet is conjoined with a node when it is in the same sign and within one
# nakshatra pada, 3 deg 20 min: the setting of the usual KP programs.
CONJUNCTION_ORB = 3.0 + 20.0 / 60.0

# Aspects are counted from sign to sign, the planet's own sign being 1.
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


def node_agency(node_name: str, chart: kp.Chart, idx: ChartIndex) -> List[Tuple[str, str]]:
    """The planets Rahu or Ketu acts for, as (planet, reason), strongest reason
    first: 'conjunction', 'aspect', and always 'sign', the lord of its sign.

    They count TOGETHER; the first that applies does not shut out the rest. In
    Krishnamurti's Reader III Rahu is chosen because it is in Saturn's sign and
    aspected by Jupiter (pp. 368-372); elsewhere it gives the results of Mars, the
    lord of its sign, and of the planets with it (p. 200). In the first example
    Jupiter is in Libra and Rahu in Aquarius: the fifth SIGN from it, but not the
    fifth house.

    The star lord also counts, but not here: it is every planet's own first
    channel, and houses_signified_by_planet() and levels A and C hold it."""
    node = idx.planet_by_name[node_name]
    sign = int(node.longitude // 30)
    others = [p for p in chart.planets if p.name not in NODES]
    out = [(p.name, "conjunction") for p in others
           if int(p.longitude // 30) == sign
           and _ang_sep(p.longitude, node.longitude) <= CONJUNCTION_ORB]
    out += [(p.name, "aspect") for p in others
            if (sign - int(p.longitude // 30)) % 12 + 1
            in SPECIAL_ASPECTS.get(p.name, DEFAULT_ASPECTS)]
    if node.chain.sign_lord not in [name for name, _why in out]:
        out.append((node.chain.sign_lord, "sign"))
    return out


def node_represents(node_name: str, chart: kp.Chart, idx: ChartIndex) -> List[str]:
    """The names only, from node_agency()."""
    return [name for name, _why in node_agency(node_name, chart, idx)]


def _own_houses(name: str, idx: ChartIndex) -> Set[int]:
    p = idx.planet_by_name[name]
    houses = {p.house}
    houses.update(idx.houses_owned_by.get(name, []))
    return houses


def _agency_houses(node_name: str, chart: kp.Chart, idx: ChartIndex) -> Set[int]:
    """Houses a node inherits from the planet(s) it represents.

    DIRECT (shallow) substitution: the node takes on the houses that each planet
    it acts for OCCUPIES and OWNS, and nothing further. It deliberately does NOT
    also absorb that planet's star lord.

    Two reasons. First, stellar primacy: a node already has its own star
    lord, which is its Grade I channel. Pulling in the agent's star lord as
    well would give the node two competing stellar channels and dilute its
    actual nakshatra placement. Second, symmetry: with direct substitution,
    houses_signified_by_planet() and house_significators() mirror each other
    exactly, which the test suite checks. The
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
    # Level -> the names that are in it ONLY because Rahu or Ketu acts for
    # another planet. Without them this is the plain four-level table, which
    # some programs and teachers print.
    through_nodes: Dict[str, List[str]] = field(default_factory=dict)

    def ranked(self) -> List[str]:
        """Every significator once, strongest first; in each level Rahu and
        Ketu come first."""
        out: List[str] = []
        for tier in (self.A, self.B, self.C, self.D):
            for pl in sorted(tier, key=lambda n: n not in NODES):
                if pl not in out:
                    out.append(pl)
        return out


def house_significators(house: int, chart: kp.Chart, idx: ChartIndex) -> HouseSignificators:
    occ = idx.occupants[house]
    owner = idx.owner_of_house[house]
    # The levels are ranks, not a partition: a planet may qualify for several,
    # and ranked() keeps it at its strongest. So an occupant in the star of an
    # occupant (itself included) stays in A as well.
    A = [p.name for p in chart.planets if p.chain.star_lord in occ]
    B = list(occ)
    C = [p.name for p in chart.planets if p.chain.star_lord == owner]
    D = [owner]
    plain = {"A": list(A), "B": list(B), "C": list(C), "D": list(D)}
    for node_name in NODES:
        acts_for = node_represents(node_name, chart, idx)
        # The node stands in for the planet, and a planet in the NODE's star is
        # in effect in that planet's star.
        in_its_star = idx.planets_in_star_of.get(node_name, [])
        if set(acts_for) & set(occ):
            B += [node_name] if node_name not in B else []
            A += [pl for pl in in_its_star if pl not in A]
        if owner in acts_for:
            D += [node_name] if node_name not in D else []
            C += [pl for pl in in_its_star if pl not in C]
    added = {k: [n for n in level if n not in plain[k]]
             for k, level in (("A", A), ("B", B), ("C", C), ("D", D))}
    return HouseSignificators(house, A, B, C, D, {k: v for k, v in added.items() if v})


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
        return (tier, pl not in NODES, own, empty)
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
