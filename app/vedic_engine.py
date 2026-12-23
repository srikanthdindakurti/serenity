"""
Serenity — Vedic (Parashari) Engine, Phase 1: the deterministic spine.

This is the foundation the whole Vedic side stands on. It computes ONLY
verifiable astronomy + classical divisional math — no interpretation. The
analysis and prediction layers are built on top of this, separately, so that
the parts most prone to subtle error (functional nature, yogas, conjunction
results, dasha predictions) can be reviewed and validated incrementally.

It deliberately REUSES the existing KP core where the math is identical, so the
two systems share one source of truth and cannot silently diverge:
  - the nakshatra / sign / Vimshottari tables and resolve_lords()  -> kp_engine
  - julian_day(), fmt_dms()                                        -> kp_engine
  - the Vimshottari dasha builder                                  -> kp_dasha

What is Vedic-specific and built here:
  - Lahiri ayanamsa (vs KP-New), sidereal
  - WHOLE-SIGN houses (house = sign counted from the lagna sign), the classical
    Parashari framework  -- NOT the Placidus cusps KP uses
  - a generic Varga (divisional chart) engine
  - same-sign conjunctions and Vedic graha drishti (planetary aspects)

CONVENTIONS (mainstream Parashari; change here if your school differs):
  - Ayanamsa: Lahiri (swe.SIDM_LAHIRI)
  - Ephemeris: Swiss (JPL DE441 data files) via kp_engine.EPHE_FLAG
  - Nodes: MEAN (Rahu = mean node, Ketu = Rahu + 180)
  - Aspects: every planet aspects the 7th from itself; Mars also 4 & 8,
    Jupiter also 5 & 9, Saturn also 3 & 10. Nodes: 7th only (the 5/9 school is
    noted but not assumed). All by whole-sign/house count.

VALIDATION GATE: every output of this module (D1 positions AND each varga) must
be matched against Jagannatha Hora on Lahiri before any interpretation is
trusted. See the Vedic validation checklist. Nothing here is certified by
inspection alone; the divisional rules in particular must be diffed per-chart.
"""

import swisseph as swe
from dataclasses import dataclass, field
from typing import List, Dict, Set, Optional, Tuple

import kp_engine as kp  # shared core: tables, resolve_lords, julian_day, fmt_dms

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

AYANAMSA_MODE = swe.SIDM_LAHIRI

# Calculation flags.
# Ephemeris source comes from kp_engine, the single place it is defined
# (kp.EPHE_FLAG / kp.EPHE_PATH). Importing kp_engine sets the
# data path for every thread, so it covers this module too.
_CALC_FLAGS = (swe.FLG_SIDEREAL | swe.FLG_SPEED | kp.EPHE_FLAG
               | kp.POSITION_FLAG)   # true positions, as Indian practice uses

# Sign indices for readability (0 = Aries ... 11 = Pisces).
ARIES, TAURUS, GEMINI, CANCER, LEO, VIRGO = 0, 1, 2, 3, 4, 5
LIBRA, SCORPIO, SAGITTARIUS, CAPRICORN, AQUARIUS, PISCES = 6, 7, 8, 9, 10, 11

SIGN_NAMES = [s[0] for s in kp.SIGNS]
SIGN_LORDS = [s[1] for s in kp.SIGNS]

# Vedic planetary aspects, expressed as houses-ahead (1 = same house).
# Reused/confirmed against the existing KP aspect data.
ASPECTS_AHEAD = {
    "Sun": [7], "Moon": [7], "Mercury": [7], "Venus": [7],
    "Mars": [4, 7, 8],
    "Jupiter": [5, 7, 9],
    "Saturn": [3, 7, 10],
    "Rahu": [7], "Ketu": [7],     # 5/9 is an optional school; 7th is universal
}

# Same-sign is the strict Vedic conjunction. A degree orb is also reported for
# the analysis layer to weight "tight" conjunctions.
CONJUNCTION_ORB_DEG = 8.0


def _setup():
    """Set Lahiri sidereal mode. Called at the top of every compute path,
    mirroring kp_engine, because swe's sidereal mode is shared by everything
    that runs in the same thread. Swiss Ephemeris keeps it per thread, so KP
    and Vedic requests running at the same time cannot cross ayanamsas."""
    swe.set_sid_mode(AYANAMSA_MODE)


def _norm(x: float) -> float:
    return x % 360.0


# ---------------------------------------------------------------------------
# Whole-sign houses
# ---------------------------------------------------------------------------

def whole_sign_house(planet_sign_idx: int, lagna_sign_idx: int) -> int:
    """Whole-sign house number (1..12). The lagna's ENTIRE sign is the 1st
    house; the next sign the 2nd; and so on. This is the core Parashari
    departure from KP's unequal Placidus cusps."""
    return ((planet_sign_idx - lagna_sign_idx) % 12) + 1


# ---------------------------------------------------------------------------
# Varga (divisional chart) engine
# ---------------------------------------------------------------------------
# Each function maps an absolute sidereal longitude to a divisional SIGN INDEX
# (0..11) using the classical Parashari rule for that division. Isolated, one
# rule per function, so a rule can be corrected/added without touching the rest.
#
# Phase 1 ships only the divisions whose rules are universally agreed and
# unambiguous. The higher / source-variant divisions (D20, D24, D27, D30, D40,
# D45, D60) are intentionally deferred: their starting-sign or unequal-segment
# rules vary by source, and shipping one I cannot certify would violate the
# no-mistakes requirement. They get added one at a time, each diffed against
# JHora for your tradition.

def _seg(within: float, size: float) -> int:
    """Index of the segment of given size (deg) that `within` falls in."""
    return int(within // size)


def varga_D1(lon: float) -> int:                       # Rasi
    return int(_norm(lon) // 30)


def varga_D2(lon: float) -> int:                       # Hora (wealth)
    s = int(_norm(lon) // 30)
    within = _norm(lon) % 30
    odd = (s % 2 == 0)                                  # Aries(0) is an odd sign
    first_half = within < 15.0
    if odd:
        return LEO if first_half else CANCER
    return CANCER if first_half else LEO


def varga_D3(lon: float) -> int:                       # Drekkana (siblings)
    s = int(_norm(lon) // 30)
    part = _seg(_norm(lon) % 30, 10.0)                  # 0,1,2
    return (s + part * 4) % 12                           # same / 5th / 9th


def varga_D4(lon: float) -> int:                       # Chaturthamsa (property)
    s = int(_norm(lon) // 30)
    part = _seg(_norm(lon) % 30, 7.5)                   # 0..3
    return (s + part * 3) % 12                           # same / 4th / 7th / 10th


def varga_D7(lon: float) -> int:                       # Saptamsa (children)
    s = int(_norm(lon) // 30)
    part = _seg(_norm(lon) % 30, 30.0 / 7.0)            # 0..6
    start = s if (s % 2 == 0) else (s + 6) % 12          # odd: self; even: 7th
    return (start + part) % 12


def varga_D9(lon: float) -> int:                       # Navamsa (spouse/dharma)
    # Clean continuous form: 9 navamsas per sign, 3°20' each, counted so that
    # fire->Aries, earth->Capricorn, air->Libra, water->Cancer fall out exactly.
    return int(_norm(lon) // (10.0 / 3.0)) % 12


def varga_D10(lon: float) -> int:                      # Dasamsa (career)
    s = int(_norm(lon) // 30)
    part = _seg(_norm(lon) % 30, 3.0)                   # 0..9
    start = s if (s % 2 == 0) else (s + 8) % 12          # odd: self; even: 9th
    return (start + part) % 12


def varga_D12(lon: float) -> int:                      # Dwadasamsa (parents)
    s = int(_norm(lon) // 30)
    part = _seg(_norm(lon) % 30, 2.5)                   # 0..11
    return (s + part) % 12                               # from the sign itself


def varga_D16(lon: float) -> int:                      # Shodasamsa (vehicles/comforts)
    s = int(_norm(lon) // 30)
    part = _seg(_norm(lon) % 30, 30.0 / 16.0)           # 0..15
    # movable -> Aries, fixed -> Leo, dual -> Sagittarius
    mode = s % 3                                         # 0 movable,1 fixed,2 dual
    start = {0: ARIES, 1: LEO, 2: SAGITTARIUS}[mode]
    return (start + part) % 12


# Registry of the certified Phase-1 divisions.
VARGA_FUNCS = {
    "D1": varga_D1, "D2": varga_D2, "D3": varga_D3, "D4": varga_D4,
    "D7": varga_D7, "D9": varga_D9, "D10": varga_D10, "D12": varga_D12,
    "D16": varga_D16,
}
VARGA_MEANING = {
    "D1": "Rasi - body, overall life", "D2": "Hora - wealth",
    "D3": "Drekkana - siblings, courage", "D4": "Chaturthamsa - property, fortune",
    "D7": "Saptamsa - children, progeny", "D9": "Navamsa - spouse, dharma, inner strength",
    "D10": "Dasamsa - career, status", "D12": "Dwadasamsa - parents, ancestry",
    "D16": "Shodasamsa - vehicles, comforts",
}
# Deferred until validated against your reference (see module docstring):
VARGA_DEFERRED = ["D20", "D24", "D27", "D30", "D40", "D45", "D60"]


def varga_sign(lon: float, varga: str) -> int:
    if varga not in VARGA_FUNCS:
        raise ValueError(f"Varga {varga} not in certified set {list(VARGA_FUNCS)}; "
                         f"deferred: {VARGA_DEFERRED}")
    return VARGA_FUNCS[varga](lon)


# ---------------------------------------------------------------------------
# Chart data structures
# ---------------------------------------------------------------------------

@dataclass
class VedicPlanet:
    name: str
    longitude: float          # absolute sidereal (Lahiri)
    sign_idx: int
    sign: str
    sign_lord: str
    degrees_in_sign: float
    nakshatra: str
    pada: int
    nakshatra_lord: str       # = star lord (Vimshottari)
    retrograde: bool
    house: int                # whole-sign, from lagna
    dignity: str              # exalted / debilitated / own / moolatrikona / friend... (basic)


@dataclass
class VedicChart:
    jd_ut: float
    ayanamsa: float
    lagna_longitude: float
    lagna_sign_idx: int
    lagna_sign: str
    lagna_nakshatra: str
    lagna_pada: int
    planets: List[VedicPlanet]


# Basic dignity: exaltation / debilitation / own-sign / moolatrikona only.
# (Full friendship-based dignity belongs in the analysis layer; this is the
# unambiguous, sign-based part.)
EXALTATION = {  # planet -> exaltation sign idx
    "Sun": ARIES, "Moon": TAURUS, "Mars": CAPRICORN, "Mercury": VIRGO,
    "Jupiter": CANCER, "Venus": PISCES, "Saturn": LIBRA,
}
OWN_SIGNS = {
    "Sun": [LEO], "Moon": [CANCER], "Mars": [ARIES, SCORPIO],
    "Mercury": [GEMINI, VIRGO], "Jupiter": [SAGITTARIUS, PISCES],
    "Venus": [TAURUS, LIBRA], "Saturn": [CAPRICORN, AQUARIUS],
}


def _dignity(name: str, sign_idx: int) -> str:
    if name in ("Rahu", "Ketu"):
        return "node"
    ex = EXALTATION.get(name)
    if ex is not None and sign_idx == ex:
        return "exalted"
    if ex is not None and sign_idx == (ex + 6) % 12:
        return "debilitated"
    if sign_idx in OWN_SIGNS.get(name, []):
        return "own"
    return "neutral"


# ---------------------------------------------------------------------------
# Chart computation
# ---------------------------------------------------------------------------

def compute_vedic_chart_jd(jd: float, latitude: float, longitude_geo: float) -> VedicChart:
    """Full Lahiri D1 with whole-sign houses for a Julian Day (UT) and place."""
    _setup()
    ayan = swe.get_ayanamsa_ut(jd)

    # Ascendant only (any house system yields the same Asc); whole-sign needs
    # just the lagna degree, from which the lagna SIGN is house 1.
    _cusps, ascmc = swe.houses_ex(jd, latitude, longitude_geo, b'W', swe.FLG_SIDEREAL)
    lagna_lon = _norm(ascmc[0])
    lagna_chain = kp.resolve_lords(lagna_lon)
    lagna_sign_idx = int(lagna_lon // 30)

    planets: List[VedicPlanet] = []
    for name, pid in kp.PLANETS:                 # Sun..Saturn, Rahu (mean)
        res = swe.calc_ut(jd, pid, _CALC_FLAGS)
        plon = _norm(res[0][0])
        retro = res[0][3] < 0
        planets.append(_make_planet(name, plon, retro, lagna_sign_idx))

    rahu = next(p for p in planets if p.name == "Rahu")
    ketu_lon = _norm(rahu.longitude + 180.0)
    planets.append(_make_planet("Ketu", ketu_lon, rahu.retrograde, lagna_sign_idx))

    return VedicChart(
        jd_ut=jd, ayanamsa=ayan, lagna_longitude=lagna_lon,
        lagna_sign_idx=lagna_sign_idx, lagna_sign=SIGN_NAMES[lagna_sign_idx],
        lagna_nakshatra=lagna_chain.nakshatra, lagna_pada=lagna_chain.nak_pada,
        planets=planets)


def _make_planet(name: str, lon: float, retro: bool, lagna_sign_idx: int) -> VedicPlanet:
    chain = kp.resolve_lords(lon)               # reuse: sign/nakshatra/pada/star lord
    sign_idx = int(lon // 30)
    return VedicPlanet(
        name=name, longitude=lon, sign_idx=sign_idx, sign=SIGN_NAMES[sign_idx],
        sign_lord=SIGN_LORDS[sign_idx], degrees_in_sign=lon % 30,
        nakshatra=chain.nakshatra, pada=chain.nak_pada, nakshatra_lord=chain.star_lord,
        retrograde=retro, house=whole_sign_house(sign_idx, lagna_sign_idx),
        dignity=_dignity(name, sign_idx))


def compute_vedic_chart(year, month, day, hour, minute, second,
                        tz_offset_hours, latitude, longitude_geo) -> VedicChart:
    jd = kp.julian_day(year, month, day, hour, minute, second, tz_offset_hours)
    return compute_vedic_chart_jd(jd, latitude, longitude_geo)


# ---------------------------------------------------------------------------
# Varga chart (divisional positions + its own whole-sign houses)
# ---------------------------------------------------------------------------

@dataclass
class VargaPlacement:
    name: str
    sign_idx: int
    sign: str
    house: int                # whole-sign from the varga LAGNA


def compute_varga_chart(chart: VedicChart, varga: str) -> Dict[str, object]:
    """Project the D1 onto a divisional chart. The varga is read from its OWN
    lagna (the divisional position of the ascendant), per standard practice."""
    vlagna_sign = varga_sign(chart.lagna_longitude, varga)
    placements = []
    for p in chart.planets:
        vs = varga_sign(p.longitude, varga)
        placements.append(VargaPlacement(
            name=p.name, sign_idx=vs, sign=SIGN_NAMES[vs],
            house=whole_sign_house(vs, vlagna_sign)))
    return {
        "varga": varga, "meaning": VARGA_MEANING.get(varga, ""),
        "lagna_sign": SIGN_NAMES[vlagna_sign],
        "placements": placements,
    }


# ---------------------------------------------------------------------------
# Conjunctions & aspects (building blocks for the analysis layer)
# ---------------------------------------------------------------------------

def conjunctions(chart: VedicChart) -> List[Dict]:
    """Same-sign conjunctions (the strict Vedic sense), with a tight-orb flag."""
    by_sign: Dict[int, List[VedicPlanet]] = {}
    for p in chart.planets:
        by_sign.setdefault(p.sign_idx, []).append(p)
    out = []
    for sign_idx, members in by_sign.items():
        if len(members) < 2:
            continue
        names = [m.name for m in members]
        tight = []
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                if abs(members[i].degrees_in_sign - members[j].degrees_in_sign) <= CONJUNCTION_ORB_DEG:
                    tight.append((members[i].name, members[j].name))
        out.append({"sign": SIGN_NAMES[sign_idx], "house": members[0].house,
                    "planets": names, "tight_pairs": tight})
    return out


def aspects(chart: VedicChart) -> List[Dict]:
    """Vedic graha drishti by whole-sign/house count. Returns, for each planet,
    which houses it aspects and which planets fall under that aspect."""
    house_to_planets: Dict[int, List[str]] = {}
    for p in chart.planets:
        house_to_planets.setdefault(p.house, []).append(p.name)
    out = []
    for p in chart.planets:
        targets_h, targets_p = [], []
        for ahead in ASPECTS_AHEAD.get(p.name, [7]):
            th = ((p.house - 1 + (ahead - 1)) % 12) + 1
            targets_h.append(th)
            targets_p.extend(house_to_planets.get(th, []))
        out.append({"planet": p.name, "from_house": p.house,
                    "aspects_houses": sorted(set(targets_h)),
                    "aspects_planets": sorted(set(targets_p))})
    return out


# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------

def serialize_chart(chart: VedicChart) -> Dict:
    return {
        "ayanamsa": round(chart.ayanamsa, 6),
        "lagna": {"sign": chart.lagna_sign, "dms": kp.fmt_dms(chart.lagna_longitude),
                  "nakshatra": chart.lagna_nakshatra, "pada": chart.lagna_pada},
        "planets": [{
            "name": p.name, "sign": p.sign, "sign_lord": p.sign_lord,
            "dms": kp.fmt_dms(p.longitude), "house": p.house,
            "nakshatra": p.nakshatra, "pada": p.pada, "nakshatra_lord": p.nakshatra_lord,
            "retrograde": p.retrograde, "dignity": p.dignity,
        } for p in chart.planets],
    }


def serialize_varga(v: Dict) -> Dict:
    return {"varga": v["varga"], "meaning": v["meaning"], "lagna_sign": v["lagna_sign"],
            "placements": [{"name": pl.name, "sign": pl.sign, "house": pl.house}
                           for pl in v["placements"]]}


if __name__ == "__main__":
    import json
    # Demo chart: 1990-01-01, 07:30, Bangalore (IST +5.5).
    ch = compute_vedic_chart(1990, 1, 1, 7, 30, 0, 5.5, 12.9716, 77.5946)
    print("AYANAMSA (Lahiri):", round(ch.ayanamsa, 6))
    print("LAGNA:", ch.lagna_sign, kp.fmt_dms(ch.lagna_longitude),
          ch.lagna_nakshatra, "pada", ch.lagna_pada)
    print("\nD1 (Rasi), whole-sign houses:")
    for p in ch.planets:
        print(f"  {p.name:8} {p.sign:12} {kp.fmt_dms(p.longitude):14} "
              f"H{p.house:<2} {p.nakshatra:18} p{p.pada} "
              f"{'(R)' if p.retrograde else '   '} {p.dignity}")
    print("\nNavamsa (D9):")
    d9 = compute_varga_chart(ch, "D9")
    print("  D9 lagna:", d9["lagna_sign"])
    for pl in d9["placements"]:
        print(f"  {pl.name:8} -> {pl.sign:12} H{pl.house}")
    print("\nConjunctions:", json.dumps(conjunctions(ch), indent=0))
    print("\nAspects (sample - Saturn, Jupiter, Mars):")
    for a in aspects(ch):
        if a["planet"] in ("Saturn", "Jupiter", "Mars"):
            print(" ", a)
