"""
Serenity — Vedic Analysis, Phase 2: "understand your chart."

Deterministic interpretation built on the validated engine spine. Produces the
structured assessment a Vedic reading rests on:

  - functional_nature(lagna)  : per-lagna benefic / neutral / malefic /
    yogakaraka, from Parashara's own list (BPHS ch. 34), plus maraka / badhaka
  - compound_dignity(chart)   : five-fold (panchadha) dignity from natural +
    temporal friendship, plus exaltation / moolatrikona / own / debilitation
  - combustion(chart)         : Sun-proximity combustion (retro-aware)
  - planet_condition(chart)   : each planet's full condition (dignity, house,
    functional role, retrograde, combustion, aspects received, conjunctions)
    with a transparent, fact-based summary

No narrative prose generation here. That readable "what it means for your life"
layer is the next step and is generated FROM these computed facts (the same
discipline KP uses: the model explains, it never invents the math).

Every rule is documented inline and follows the Brihat Parashara Hora Shastra
(BPHS). Where schools differ it is marked, so it can be adjusted without
touching anything else.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
import vedic_engine as v
import kp_engine as kp

# ---------------------------------------------------------------------------
# House classifications (from the lagna)
# ---------------------------------------------------------------------------
KENDRA = {1, 4, 7, 10}
TRIKONA = {1, 5, 9}
DUSTHANA = {6, 8, 12}
UPACHAYA = {3, 6, 10, 11}
MARAKA_HOUSES = {2, 7}

CLASSICAL = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
NATURAL_BENEFICS = {"Jupiter", "Venus", "Mercury", "Moon"}
NATURAL_MALEFICS = {"Sun", "Mars", "Saturn", "Rahu", "Ketu"}

# Two of the four "natural benefics" are benefic only conditionally, and the
# condition can only be judged from an actual chart -- which is why
# natural_benefics_in() below takes one.
#
# THE MOON: benefic while waxing, malefic while waning. The threshold here is
# the plain paksha boundary: elongation from the Sun of 0-180 degrees is the
# bright half (shukla), 180-360 the dark half (krishna). A stricter reading
# found in some texts calls the Moon benefic only from Shukla Ashtami to
# Krishna Ashtami, i.e. elongation 90-270; set MOON_BENEFIC_ARC = (90.0, 270.0)
# for that. The plain reading is the more widely taught one, so it is the
# default -- but the choice is deliberate and lives in one place.
MOON_BENEFIC_ARC = (0.0, 180.0)

# MERCURY: benefic alone or in benefic company, malefic when sharing its sign
# with a natural malefic. Modelled by sign occupancy, which is how the
# classical rule is stated (association, not a degree orb).
#
# The SUN is excluded from that company, for the same reason it is excluded
# from Kemadruma: Mercury never strays more than 28 degrees from the Sun, so
# sharing its sign is a fact of Mercury's orbit rather than of company.
# Counting it made Mercury malefic in 68% of charts, which would also make
# Budha-Aditya -- classically an auspicious combination -- a malefic one.
MERCURY_MALEFIC_COMPANY = {"Mars", "Saturn", "Rahu", "Ketu"}


def moon_elongation(chart) -> float:
    """Moon's elongation from the Sun, 0-360. Below 180 = waxing."""
    sun = next(p for p in chart.planets if p.name == "Sun")
    moon = next(p for p in chart.planets if p.name == "Moon")
    return (moon.longitude - sun.longitude) % 360.0


def moon_is_benefic(chart) -> bool:
    lo, hi = MOON_BENEFIC_ARC
    return lo <= moon_elongation(chart) < hi


def natural_benefics_in(chart) -> set:
    """The natural benefics AS THIS CHART STANDS.

    Jupiter and Venus are unconditional. The Moon drops out when waning and
    Mercury when it shares a sign with a natural malefic. The Moon's state
    decides its role for the three ascendants where it owns only a kendra
    (Aries, Libra, Capricorn): see functional_nature()."""
    out = {"Jupiter", "Venus"}
    if moon_is_benefic(chart):
        out.add("Moon")
    merc = next((p for p in chart.planets if p.name == "Mercury"), None)
    if merc is not None:
        malefic_company = False
        for q in chart.planets:
            if q.name == "Mercury" or q.sign_idx != merc.sign_idx:
                continue
            if q.name in MERCURY_MALEFIC_COMPANY:
                malefic_company = True
            elif q.name == "Moon" and not moon_is_benefic(chart):
                malefic_company = True
        if not malefic_company:
            out.add("Mercury")
    return out

# Movability of each sign -> badhaka house. Movable (chara): badhaka = 11th;
# Fixed (sthira): 9th; Dual (dwiswabhava): 7th.
def _badhaka_house(lagna_idx: int) -> int:
    mode = lagna_idx % 3          # 0 movable, 1 fixed, 2 dual
    return {0: 11, 1: 9, 2: 7}[mode]


# ---------------------------------------------------------------------------
# Functional nature per lagna
# ---------------------------------------------------------------------------
# Parashara names the good and bad planets of each ascendant himself (BPHS
# ch. 34, verses 19-44). The planets he leaves out follow from his general
# rules in the same chapter: lords of trines are good; lords of the 3rd, 6th
# and 11th are bad; the lord of a quadrant is bad if he is a natural benefic
# and only NEUTRAL if he is a natural malefic (verse 14: owning a quadrant is
# not enough to make a malefic good, he must own a trine too); lords of the
# 2nd, 8th and 12th are neutral.
#
# The table is that list, complete, as printed by P.V.R. Narasimha Rao, the
# author of Jagannatha Hora ("Vedic Astrology: An Integrated Approach",
# Table 30). He reads the text his own way in three places: Mercury for Taurus
# (the text: of little good; the table: good), Venus for Libra (neutral; good,
# as lord of the lagna) and the Moon for Capricorn (bad; by his phase).
# It replaced a rule of our own that called a natural malefic good
# for owning a quadrant alone: that made Saturn a benefic for Aries and
# Scorpio, and Mars for Libra, Capricorn and Aquarius, against the text.
#
# Letters in the order of CLASSICAL: Sun Moon Mars Mercury Jupiter Venus Saturn.
# B benefic, N neutral, M malefic. "*": the Moon owns only a quadrant, so he is
# malefic while waxing (a natural benefic) and neutral while waning.
_FUNCTIONAL = (
    "B*BMBMM",    # Aries
    "BMNBMMB",    # Taurus
    "MNMNMBN",    # Gemini
    "NBBMBMN",    # Cancer
    "BNBMBMM",    # Leo
    "NMMBMBN",    # Virgo
    "M*MBMBB",    # Libra
    "NBNMBMM",    # Scorpio
    "BNBNNMM",    # Sagittarius
    "N*MBMBB",    # Capricorn
    "NMMNMBB",    # Aquarius
    "MBBMNMM",    # Pisces
)
_ROLE = {"B": "benefic", "N": "neutral", "M": "malefic"}


@dataclass
class FunctionalRole:
    planet: str
    owned_houses: List[int]      # houses (from lagna) this planet's signs rule
    tags: List[str]              # yogakaraka / benefic / neutral / malefic, then maraka / badhaka
    reason: str


def _houses_owned_from_lagna(planet: str, lagna_idx: int) -> List[int]:
    """Which houses (1..12 from the lagna) does this planet rule?"""
    houses = []
    for sign_idx, lord in enumerate(v.SIGN_LORDS):
        if lord == planet:
            houses.append(((sign_idx - lagna_idx) % 12) + 1)
    return sorted(houses)


def functional_nature(lagna_idx: int,
                     natural_benefics: Optional[set] = None) -> Dict[str, FunctionalRole]:
    """The role of each of the 7 classical planets for a given lagna.

    The first tag is the role: yogakaraka (owns a quadrant 4/7/10 AND a trine
    5/9), benefic, neutral or malefic, from _FUNCTIONAL above. Then come two
    separate tags: maraka (owns the 2nd or 7th) and badhaka (owns the badhaka
    house). Nodes are handled per dispositor in planet_condition (they own no
    sign).

    natural_benefics (from natural_benefics_in) is only needed for the Moon of
    the Aries, Libra and Capricorn ascendants; without it he counts as waxing."""
    badhaka_h = _badhaka_house(lagna_idx)
    benefics = NATURAL_BENEFICS if natural_benefics is None else natural_benefics
    out: Dict[str, FunctionalRole] = {}
    for p, letter in zip(CLASSICAL, _FUNCTIONAL[lagna_idx]):
        owned = _houses_owned_from_lagna(p, lagna_idx)
        owned_set = set(owned)
        named = "rules " + " and ".join(_ordinal(h) for h in owned)
        if owned_set & {4, 7, 10} and owned_set & {5, 9}:
            tags = ["yogakaraka"]
            reasons = [named + ": a quadrant and a trine"]
        elif letter == "*":
            waxing = "Moon" in benefics
            tags = ["malefic" if waxing else "neutral"]
            reasons = [named + (", a quadrant, while waxing" if waxing
                                else ", a quadrant, while waning")]
        else:
            tags = [_ROLE[letter]]
            reasons = [named]

        if owned_set & MARAKA_HOUSES:
            tags.append("maraka")
            reasons.append("maraka")
        if badhaka_h in owned_set:
            tags.append("badhaka")
            reasons.append(f"lord of the badhaka house ({_ordinal(badhaka_h)}, for a "
                           f"{['movable', 'fixed', 'dual'][lagna_idx % 3]} lagna)")

        out[p] = FunctionalRole(planet=p, owned_houses=owned, tags=tags,
                                reason="; ".join(reasons))
    return out


# ---------------------------------------------------------------------------
# Dignity: natural + temporal -> compound (panchadha)
# ---------------------------------------------------------------------------
# Natural relations (BPHS). Each planet's own view of the others.
_NAT_FRIEND = {
    "Sun":     {"Moon", "Mars", "Jupiter"},
    "Moon":    {"Sun", "Mercury"},
    "Mars":    {"Sun", "Moon", "Jupiter"},
    "Mercury": {"Sun", "Venus"},
    "Jupiter": {"Sun", "Moon", "Mars"},
    "Venus":   {"Mercury", "Saturn"},
    "Saturn":  {"Mercury", "Venus"},
}
_NAT_ENEMY = {
    "Sun":     {"Venus", "Saturn"},
    "Moon":    set(),
    "Mars":    {"Mercury"},
    "Mercury": {"Moon"},
    "Jupiter": {"Mercury", "Venus"},
    "Venus":   {"Sun", "Moon"},
    "Saturn":  {"Sun", "Moon", "Mars"},
}

EXALT = v.EXALTATION
OWN = v.OWN_SIGNS
# Moolatrikona spans (sign_idx, start_deg, end_deg), BPHS 3.51-54.
MOOLATRIKONA = {
    "Sun": (v.LEO, 0, 20), "Moon": (v.TAURUS, 3, 30), "Mars": (v.ARIES, 0, 12),
    "Mercury": (v.VIRGO, 15, 20), "Jupiter": (v.SAGITTARIUS, 0, 10),
    "Venus": (v.LIBRA, 0, 15), "Saturn": (v.AQUARIUS, 0, 20),
}
# The same verses give two planets their exaltation and moolatrikona in ONE
# sign, so there the degree decides: the Moon is exalted up to 3 degrees of
# Taurus and in moolatrikona after that; Mercury is exalted up to 15 degrees
# of Virgo, in moolatrikona to 20, and in its own sign for the rest.
EXALTED_UP_TO = {"Moon": 3.0, "Mercury": 15.0}


def _natural_relation(p: str, other: str) -> str:
    if other in _NAT_FRIEND.get(p, set()):
        return "friend"
    if other in _NAT_ENEMY.get(p, set()):
        return "enemy"
    return "neutral"


def _temporal_relation(chart: v.VedicChart, p: str, other: str) -> str:
    """Planets in the 2,3,4,10,11,12 from a planet are its temporal friends;
    those in 1,5,6,7,8,9 are temporal enemies (distance counted by sign)."""
    pp = next(x for x in chart.planets if x.name == p)
    oo = next(x for x in chart.planets if x.name == other)
    dist = ((oo.sign_idx - pp.sign_idx) % 12) + 1
    return "friend" if dist in {2, 3, 4, 10, 11, 12} else "enemy"


def _compound(natural: str, temporal: str) -> str:
    table = {
        ("friend", "friend"): "great friend", ("friend", "enemy"): "neutral",
        ("enemy", "friend"): "neutral", ("enemy", "enemy"): "great enemy",
        ("neutral", "friend"): "friend", ("neutral", "enemy"): "enemy",
        ("friend", "neutral"): "friend", ("enemy", "neutral"): "enemy",
        ("neutral", "neutral"): "neutral",
    }
    return table.get((natural, temporal), "neutral")


def dignity_of(chart: v.VedicChart, planet: str) -> str:
    """Full dignity tier of a planet in its sign."""
    p = next(x for x in chart.planets if x.name == planet)
    if planet in ("Rahu", "Ketu"):
        return "node"
    if (EXALT.get(planet) == p.sign_idx
            and p.degrees_in_sign <= EXALTED_UP_TO.get(planet, 30.0)):
        return "exalted"
    if EXALT.get(planet) is not None and p.sign_idx == (EXALT[planet] + 6) % 12:
        return "debilitated"
    mt = MOOLATRIKONA.get(planet)
    if mt and p.sign_idx == mt[0] and mt[1] <= p.degrees_in_sign < mt[2]:
        return "moolatrikona"
    if p.sign_idx in OWN.get(planet, []):
        return "own"
    # Otherwise: relationship to the dispositor (lord of the sign it sits in).
    dispositor = v.SIGN_LORDS[p.sign_idx]
    if dispositor == planet:
        return "own"
    if dispositor in ("Rahu", "Ketu"):
        return "neutral"
    nat = _natural_relation(planet, dispositor)
    tmp = _temporal_relation(chart, planet, dispositor)
    return _compound(nat, tmp) + "'s sign"


# ---------------------------------------------------------------------------
# Combustion (Sun-proximity), retro-aware
# ---------------------------------------------------------------------------
_COMBUST_DEG = {"Moon": 12, "Mars": 17, "Mercury": 14, "Jupiter": 11,
                "Venus": 10, "Saturn": 15}
_COMBUST_DEG_RETRO = {"Mercury": 12, "Venus": 8}   # tighter when retrograde


def combustion(chart: v.VedicChart) -> Dict[str, dict]:
    sun = next(p for p in chart.planets if p.name == "Sun")
    out = {}
    for p in chart.planets:
        if p.name in ("Sun", "Rahu", "Ketu"):
            continue
        sep = abs(((p.longitude - sun.longitude + 180) % 360) - 180)
        limit = _COMBUST_DEG[p.name]
        if p.retrograde and p.name in _COMBUST_DEG_RETRO:
            limit = _COMBUST_DEG_RETRO[p.name]
        out[p.name] = {"combust": sep <= limit, "separation": round(sep, 2),
                       "limit": limit}
    return out


# ---------------------------------------------------------------------------
# Per-planet condition
# ---------------------------------------------------------------------------

_GOOD_DIGNITY = {"exalted", "moolatrikona", "own", "great friend's sign", "friend's sign"}
_WEAK_DIGNITY = {"debilitated", "enemy's sign", "great enemy's sign"}


def _aspects_received(chart: v.VedicChart) -> Dict[str, List[str]]:
    received: Dict[str, List[str]] = {p.name: [] for p in chart.planets}
    for a in v.aspects(chart):
        for tgt in a["aspects_planets"]:
            received[tgt].append(a["planet"])
    return received


@dataclass
class PlanetCondition:
    planet: str
    sign: str
    house: int
    dignity: str
    functional_tags: List[str]
    retrograde: bool
    combust: bool
    aspects_received: List[str]
    conjunct_with: List[str]
    grade: str               # well-placed / mixed / afflicted
    summary: str


def planet_condition(chart: v.VedicChart) -> Dict[str, PlanetCondition]:
    fn = functional_nature(chart.lagna_sign_idx, natural_benefics_in(chart))
    comb = combustion(chart)
    recv = _aspects_received(chart)
    # conjunction map
    conj_map: Dict[str, List[str]] = {p.name: [] for p in chart.planets}
    for grp in v.conjunctions(chart):
        for name in grp["planets"]:
            conj_map[name] = [x for x in grp["planets"] if x != name]

    # node functional role via dispositor
    out: Dict[str, PlanetCondition] = {}
    for p in chart.planets:
        dignity = dignity_of(chart, p.name)
        if p.name in ("Rahu", "Ketu"):
            disp = v.SIGN_LORDS[p.sign_idx]
            tags = list(fn[disp].tags) if disp in fn else []
            tags = [f"as {disp} (dispositor)"] + tags
        else:
            tags = list(fn[p.name].tags)

        is_combust = comb.get(p.name, {}).get("combust", False)
        afflictions = 0
        boons = 0
        if dignity in _GOOD_DIGNITY or dignity == "node":
            boons += 1 if dignity != "node" else 0
        if dignity in _WEAK_DIGNITY:
            afflictions += 1
        if dignity == "exalted":
            boons += 1
        if dignity == "debilitated":
            afflictions += 1
        if is_combust:
            afflictions += 1
        if p.house in TRIKONA or p.house in (1, 4, 7, 10):
            boons += 1
        if p.house in DUSTHANA:
            afflictions += 1
        # aspects from functional malefics hurt; from functional benefics help
        for asp in recv[p.name]:
            atags = fn[asp].tags if asp in fn else []
            if "benefic" in atags or "yogakaraka" in atags:
                boons += 1
            if "malefic" in atags:
                afflictions += 1

        if boons - afflictions >= 2:
            grade = "well-placed"
        elif afflictions - boons >= 2:
            grade = "afflicted"
        else:
            grade = "mixed"

        # fact-based summary line (no invented meaning)
        bits = [f"{p.sign} ({_ordinal(p.house)} house)", f"dignity: {dignity}"]
        if p.name not in ("Rahu", "Ketu"):
            bits.append("functional " + "/".join(tags))
        else:
            bits.append("/".join(tags))
        if p.retrograde:
            # The nodes always move backwards, so for them it adds nothing.
            bits.append("always retrograde" if p.name in ("Rahu", "Ketu")
                        else "retrograde (adds cheshta strength)")
        if is_combust:
            bits.append(f"combust (within {comb[p.name]['separation']}deg of Sun)")
        if recv[p.name]:
            bits.append("aspected by " + ", ".join(sorted(set(recv[p.name]))))
        if conj_map[p.name]:
            bits.append("conjunct " + ", ".join(conj_map[p.name]))
        summary = "; ".join(bits)

        out[p.name] = PlanetCondition(
            planet=p.name, sign=p.sign, house=p.house, dignity=dignity,
            functional_tags=tags, retrograde=p.retrograde, combust=is_combust,
            aspects_received=sorted(set(recv[p.name])), conjunct_with=conj_map[p.name],
            grade=grade, summary=summary)
    return out


def _ordinal(n: int) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th")


# ---------------------------------------------------------------------------
# Chart-level overview
# ---------------------------------------------------------------------------

def chart_overview(chart: v.VedicChart) -> dict:
    fn = functional_nature(chart.lagna_sign_idx, natural_benefics_in(chart))
    cond = planet_condition(chart)
    lagna_lord = v.SIGN_LORDS[chart.lagna_sign_idx]
    yogakarakas = [p for p, r in fn.items() if "yogakaraka" in r.tags]
    func_benefics = [p for p, r in fn.items()
                     if ("benefic" in r.tags or "yogakaraka" in r.tags)]
    func_malefics = [p for p, r in fn.items() if "malefic" in r.tags]
    return {
        "lagna": chart.lagna_sign, "lagna_lord": lagna_lord,
        "lagna_lord_condition": cond[lagna_lord].summary,
        "yogakarakas": yogakarakas,
        "functional_benefics": func_benefics,
        "functional_malefics": func_malefics,
        "badhaka_house": _badhaka_house(chart.lagna_sign_idx),
    }


def serialize_condition(cond: Dict[str, PlanetCondition]) -> dict:
    return {name: {"sign": c.sign, "house": c.house, "dignity": c.dignity,
                   "functional": c.functional_tags, "retrograde": c.retrograde,
                   "combust": c.combust, "aspected_by": c.aspects_received,
                   "conjunct": c.conjunct_with, "grade": c.grade,
                   "summary": c.summary}
            for name, c in cond.items()}


if __name__ == "__main__":
    # --- SELF-TEST: the six canonical yogakarakas must come out exactly. ---
    expected = {v.TAURUS: "Saturn", v.CANCER: "Mars", v.LEO: "Mars",
                v.LIBRA: "Saturn", v.CAPRICORN: "Venus", v.AQUARIUS: "Venus"}
    print("Yogakaraka self-test:")
    for lag in range(12):
        fn = functional_nature(lag)
        yk = [p for p, r in fn.items() if "yogakaraka" in r.tags]
        mark = ""
        if lag in expected:
            mark = "OK" if expected[lag] in yk else f"!! expected {expected[lag]}"
        print(f"  {v.SIGN_NAMES[lag]:12} yogakaraka={yk or '-'} {mark}")

    print("\n--- Sample chart ---")
    ch = v.compute_vedic_chart(1990, 8, 15, 10, 30, 0, 5.5, 28.6139, 77.2090)
    ov = chart_overview(ch)
    print("Lagna:", ov["lagna"], "| lord:", ov["lagna_lord"])
    print("Functional benefics:", ov["functional_benefics"])
    print("Functional malefics:", ov["functional_malefics"])
    print("Yogakaraka:", ov["yogakarakas"] or "none for this lagna")
    print("\nPlanetary condition:")
    cond = planet_condition(ch)
    for name in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
        c = cond[name]
        print(f"  [{c.grade:11}] {name:8} {c.summary}")
