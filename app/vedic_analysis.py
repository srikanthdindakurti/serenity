"""
Serenity — Vedic Analysis, Phase 2: "understand your chart."

Deterministic interpretation built on the validated engine spine. Produces the
structured assessment a Vedic reading rests on:

  - functional_nature(lagna)  : per-lagna benefic / malefic / yogakaraka /
    maraka / badhaka classification (Parashari functional-nature rules)
  - compound_dignity(chart)   : five-fold (panchadha) dignity from natural +
    temporal friendship, plus exaltation / moolatrikona / own / debilitation
  - combustion(chart)         : Sun-proximity combustion (retro-aware)
  - planet_condition(chart)   : each planet's full condition (dignity, house,
    functional role, retrograde, combustion, aspects received, conjunctions)
    with a transparent, fact-based summary

No narrative prose generation here. That readable "what it means for your life"
layer is the next step and is generated FROM these computed facts (the same
discipline KP uses: the model explains, it never invents the math).

Every rule is documented inline and SOURCE-MAINSTREAM (BPHS). Where schools
differ (kendradhipati strength, exact moolatrikona spans), it is marked so it
can be adjusted without touching anything else.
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
    Mercury when it shares a sign with a natural malefic. This matters
    because functional_nature() applies kendradhipati dosha to natural
    benefics owning kendras, and the OPPOSITE rule to natural malefics -- so
    a waning Moon owning only a kendra flips from malefic to benefic."""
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

@dataclass
class FunctionalRole:
    planet: str
    owned_houses: List[int]      # houses (from lagna) this planet's signs rule
    tags: List[str]              # benefic / malefic / yogakaraka / maraka / badhaka / neutral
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
    """Classify the 7 classical planets for a given lagna using Parashari rules:
      - owns a kendra (4/7/10) AND a trikona (5/9)            -> yogakaraka
      - lagna lord, or owns a trikona (5/9)                    -> benefic
      - natural benefic owning ONLY kendras (4/7/10), no trikona -> malefic
        (kendradhipati dosha)
      - natural malefic owning a kendra, no dusthana taint     -> benefic-leaning
      - owns a dusthana (6/8/12)                               -> malefic
      - owns 3rd or 11th                                       -> mild malefic
    Plus orthogonal tags: maraka (owns 2/7), badhaka (owns the badhaka house).
    Nodes are handled per-dispositor in planet_condition (they own no sign)."""
    badhaka_h = _badhaka_house(lagna_idx)
    # Without a chart we fall back to the unconditional set, so callers that
    # only know the lagna still work; planet_condition() passes the real one.
    benefics = NATURAL_BENEFICS if natural_benefics is None else natural_benefics
    out: Dict[str, FunctionalRole] = {}
    for p in CLASSICAL:
        owned = _houses_owned_from_lagna(p, lagna_idx)
        owned_set = set(owned)
        tags: List[str] = []
        reasons: List[str] = []

        kendra_owned = owned_set & {4, 7, 10}
        trikona_owned = owned_set & {5, 9}
        is_lagna_lord = 1 in owned_set
        natural_benefic = p in benefics

        if kendra_owned and trikona_owned:
            tags.append("yogakaraka")
            reasons.append(f"owns kendra {sorted(kendra_owned)} and trikona "
                           f"{sorted(trikona_owned)} -> raja-yoga giver")
        elif is_lagna_lord or trikona_owned:
            tags.append("benefic")
            why = "lagna lord" if is_lagna_lord else f"trikona lord {sorted(trikona_owned)}"
            reasons.append(why)
        elif natural_benefic and kendra_owned and not trikona_owned:
            tags.append("malefic")
            reasons.append(f"natural benefic owning only kendra(s) {sorted(kendra_owned)} "
                           f"-> kendradhipati dosha")
        elif (p not in benefics) and kendra_owned and not (owned_set & DUSTHANA):
            tags.append("benefic")
            reasons.append(f"natural malefic owning kendra {sorted(kendra_owned)} "
                           f"-> kendradhipati benefic")
        elif owned_set & DUSTHANA:
            tags.append("malefic")
            reasons.append(f"dusthana lord {sorted(owned_set & DUSTHANA)}")
        elif owned_set & {3, 11}:
            tags.append("mild malefic")
            reasons.append(f"owns {sorted(owned_set & {3, 11})}")
        else:
            tags.append("neutral")
            reasons.append("no strong functional charge")

        if owned_set & MARAKA_HOUSES:
            tags.append("maraka")
            reasons.append(f"maraka lord {sorted(owned_set & MARAKA_HOUSES)}")
        if badhaka_h in owned_set:
            tags.append("badhaka")
            reasons.append(f"badhakesh ({badhaka_h}th, "
                           f"{['movable','fixed','dual'][lagna_idx % 3]} lagna)")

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
# Moolatrikona spans (sign_idx, start_deg, end_deg). Spans vary slightly by source.
MOOLATRIKONA = {
    "Sun": (v.LEO, 0, 20), "Moon": (v.TAURUS, 4, 30), "Mars": (v.ARIES, 0, 12),
    "Mercury": (v.VIRGO, 16, 20), "Jupiter": (v.SAGITTARIUS, 0, 10),
    "Venus": (v.LIBRA, 0, 15), "Saturn": (v.AQUARIUS, 0, 20),
}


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
    if EXALT.get(planet) == p.sign_idx:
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
            bits.append("retrograde (adds cheshta strength)")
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

    print("\n--- Your chart (Gemini lagna) ---")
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
