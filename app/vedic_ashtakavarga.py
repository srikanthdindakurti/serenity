"""
Serenity — Ashtakavarga (additive, Phase 6 of the Vedic refinements).

The points-based strength system of Parashari jyotish. Each of the seven
classical planets collects "bindus" (benefic points) in the signs, counted from
eight reference points (the seven planets + the Ascendant), using fixed
classical rule-tables.

  - Bhinnashtakavarga (BAV): one planet's points in each of the 12 signs.
    Each planet's BAV sums to a FIXED total -- Sun 48, Moon 49, Mars 39,
    Mercury 54, Jupiter 56, Venus 52, Saturn 39.
  - Sarvashtakavarga (SAV): the seven BAVs added together, per sign. The grand
    total is always 337, i.e. about 28 points per house on average.

A house with many points tends to flourish and gives good results when planets
transit it; a house with few points asks for more effort. This is also the
classical backbone of transit (gochara) timing.

The module is purely additive: it computes and explains; it does NOT change the
chart, the dignities, the yogas, or the dasha grades. The self-test asserts the
fixed per-planet totals and the 337 grand total, so a wrong rule-table cannot
ship silently.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional
import swisseph as swe
import vedic_engine as v
import kp_engine as kp

CLASSICAL = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
REFS = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Asc"]

# Fixed BAV totals (a correctness checksum for each planet's rule-table).
_BAV_TOTAL = {"Sun": 48, "Moon": 49, "Mars": 39, "Mercury": 54,
              "Jupiter": 56, "Venus": 52, "Saturn": 39}

# ---------------------------------------------------------------------------
# The benefic-place tables.
# BENEFIC_PLACES[planet][reference] = houses (counted FROM the reference, its
# own sign = house 1) that receive a bindu in that planet's Ashtakavarga.
#
# Two readings of these tables are in print. They agree in 52 of the 56 rows
# and in every total, and differ in four rows:
#
#                         here                    the other reading
#   Moon  from Moon       1 3 6 7 10 11           1 3 6 7 9 10 11
#   Moon  from Mars       2 3 5 6 9 10 11         2 3 5 6 10 11
#   Moon  from Jupiter    1 4 7 8 10 11 12        1 2 4 7 8 10 11
#   Venus from Mars       3 5 6 9 11 12           3 4 6 9 11 12
#
# The one here is Varahamihira's. It is also the one printed by B.V. Raman and
# in M.S. Mehta and K.N. Rao's Ashtakavarga book. The other is taken from the
# verses of BPHS ch. 66 and is Jagannatha Hora's default, so a house total can
# differ from Jagannatha Hora by a point or two.
# ---------------------------------------------------------------------------
BENEFIC_PLACES: Dict[str, Dict[str, List[int]]] = {
    "Sun": {
        "Sun":     [1, 2, 4, 7, 8, 9, 10, 11],
        "Moon":    [3, 6, 10, 11],
        "Mars":    [1, 2, 4, 7, 8, 9, 10, 11],
        "Mercury": [3, 5, 6, 9, 10, 11, 12],
        "Jupiter": [5, 6, 9, 11],
        "Venus":   [6, 7, 12],
        "Saturn":  [1, 2, 4, 7, 8, 9, 10, 11],
        "Asc":     [3, 4, 6, 10, 11, 12],
    },
    "Moon": {
        "Sun":     [3, 6, 7, 8, 10, 11],
        "Moon":    [1, 3, 6, 7, 10, 11],
        "Mars":    [2, 3, 5, 6, 9, 10, 11],
        "Mercury": [1, 3, 4, 5, 7, 8, 10, 11],
        "Jupiter": [1, 4, 7, 8, 10, 11, 12],
        "Venus":   [3, 4, 5, 7, 9, 10, 11],
        "Saturn":  [3, 5, 6, 11],
        "Asc":     [3, 6, 10, 11],
    },
    "Mars": {
        "Sun":     [3, 5, 6, 10, 11],
        "Moon":    [3, 6, 11],
        "Mars":    [1, 2, 4, 7, 8, 10, 11],
        "Mercury": [3, 5, 6, 11],
        "Jupiter": [6, 10, 11, 12],
        "Venus":   [6, 8, 11, 12],
        "Saturn":  [1, 4, 7, 8, 9, 10, 11],
        "Asc":     [1, 3, 6, 10, 11],
    },
    "Mercury": {
        "Sun":     [5, 6, 9, 11, 12],
        "Moon":    [2, 4, 6, 8, 10, 11],
        "Mars":    [1, 2, 4, 7, 8, 9, 10, 11],
        "Mercury": [1, 3, 5, 6, 9, 10, 11, 12],
        "Jupiter": [6, 8, 11, 12],
        "Venus":   [1, 2, 3, 4, 5, 8, 9, 11],
        "Saturn":  [1, 2, 4, 7, 8, 9, 10, 11],
        "Asc":     [1, 2, 4, 6, 8, 10, 11],
    },
    "Jupiter": {
        "Sun":     [1, 2, 3, 4, 7, 8, 9, 10, 11],
        "Moon":    [2, 5, 7, 9, 11],
        "Mars":    [1, 2, 4, 7, 8, 10, 11],
        "Mercury": [1, 2, 4, 5, 6, 9, 10, 11],
        "Jupiter": [1, 2, 3, 4, 7, 8, 10, 11],
        "Venus":   [2, 5, 6, 9, 10, 11],
        "Saturn":  [3, 5, 6, 12],
        "Asc":     [1, 2, 4, 5, 6, 7, 9, 10, 11],
    },
    "Venus": {
        "Sun":     [8, 11, 12],
        "Moon":    [1, 2, 3, 4, 5, 8, 9, 11, 12],
        "Mars":    [3, 5, 6, 9, 11, 12],
        "Mercury": [3, 5, 6, 9, 11],
        "Jupiter": [5, 8, 9, 10, 11],
        "Venus":   [1, 2, 3, 4, 5, 8, 9, 10, 11],
        "Saturn":  [3, 4, 5, 8, 9, 10, 11],
        "Asc":     [1, 2, 3, 4, 5, 8, 9, 11],
    },
    "Saturn": {
        "Sun":     [1, 2, 4, 7, 8, 10, 11],
        "Moon":    [3, 6, 11],
        "Mars":    [3, 5, 6, 10, 11, 12],
        "Mercury": [6, 8, 9, 10, 11, 12],
        "Jupiter": [5, 6, 11, 12],
        "Venus":   [6, 11, 12],
        "Saturn":  [3, 5, 6, 11],
        "Asc":     [1, 3, 4, 6, 10, 11],
    },
}

# Short life-area label per house, for plain-language output.
HOUSE_AREA = {
    1: "self, vitality & direction", 2: "wealth, family & speech",
    3: "courage, effort & siblings", 4: "home, mother & inner peace",
    5: "children, learning & creativity", 6: "health, work & obstacles",
    7: "marriage & partnerships", 8: "change, longevity & shared resources",
    9: "fortune, dharma & father", 10: "career & public standing",
    11: "gains, income & networks", 12: "expense, loss & liberation",
}


@dataclass
class Ashtakavarga:
    bav_by_sign: Dict[str, List[int]]      # planet -> 12 ints (index = sign 0..11)
    sav_by_sign: List[int]                 # 12 ints (index = sign 0..11)
    bav_by_house: Dict[str, List[int]]     # planet -> 12 ints (index 0 = 1st house)
    sav_by_house: List[int]                # 12 ints (index 0 = 1st house)
    lagna_sign_idx: int


def _sign_idx(chart, name: str) -> int:
    if name == "Asc":
        return chart.lagna_sign_idx
    return next(p for p in chart.planets if p.name == name).sign_idx


def compute(chart) -> Ashtakavarga:
    bav_sign: Dict[str, List[int]] = {p: [0] * 12 for p in CLASSICAL}
    ref_sign = {r: _sign_idx(chart, r) for r in REFS}

    for planet in CLASSICAL:
        table = BENEFIC_PLACES[planet]
        row = bav_sign[planet]
        for ref in REFS:
            base = ref_sign[ref]
            for house in table[ref]:
                target = (base + house - 1) % 12
                row[target] += 1

    sav_sign = [sum(bav_sign[p][s] for p in CLASSICAL) for s in range(12)]

    lag = chart.lagna_sign_idx
    # house n (1..12) corresponds to sign (lag + n - 1) % 12
    bav_house = {p: [bav_sign[p][(lag + h) % 12] for h in range(12)] for p in CLASSICAL}
    sav_house = [sav_sign[(lag + h) % 12] for h in range(12)]

    return Ashtakavarga(bav_by_sign=bav_sign, sav_by_sign=sav_sign,
                        bav_by_house=bav_house, sav_by_house=sav_house,
                        lagna_sign_idx=lag)


def _tier(sav: int) -> str:
    if sav >= 30:
        return "strong"
    if sav <= 25:
        return "weak"
    return "average"


def interpret(av: Ashtakavarga) -> Dict:
    """Plain-language summary: per-house tier + the strongest / weakest areas."""
    houses = []
    for h in range(1, 13):
        sav = av.sav_by_house[h - 1]
        houses.append({"house": h, "sign": v.SIGN_NAMES[(av.lagna_sign_idx + h - 1) % 12],
                       "sav": sav, "tier": _tier(sav), "area": HOUSE_AREA[h]})

    ranked = sorted(houses, key=lambda x: x["sav"], reverse=True)
    strongest = [h for h in ranked if h["tier"] == "strong"][:3] or ranked[:2]
    weakest = [h for h in reversed(ranked) if h["tier"] == "weak"][:3] or ranked[-2:]

    def phrase(items):
        return [f"the {_ord(h['house'])} house ({h['area']}, {h['sav']} pts)" for h in items]

    takeaway = (
        "Strongest areas — " + "; ".join(phrase(strongest)) + ". "
        "These tend to support you and do well when planets pass through them. "
        "Areas asking for more effort — " + "; ".join(phrase(weakest)) + ". "
        "Fewer points here means these themes need conscious work; they are not "
        "doomed, just less self-propelled."
    )
    return {"houses": houses, "strongest": strongest, "weakest": weakest,
            "takeaway": takeaway, "average": round(sum(av.sav_by_house) / 12, 1)}


def _ord(n: int) -> str:
    return f"{n}{ {1:'st',2:'nd',3:'rd'}.get(n if n < 20 else n % 10, 'th') }"


# ---------------------------------------------------------------------------
# Transit overlay -- the actionable "what does this mean now" layer.
# A planet moving through a sign where it holds many of its OWN bindus gives
# good results there; few bindus = a testing passage. Featured for the slow
# movers (Saturn, Jupiter), which define multi-year and yearly phases.
# ---------------------------------------------------------------------------
_PACE = {"Saturn": "about 2.5 years in a sign", "Jupiter": "about 1 year in a sign"}


def _transit_signs(when: datetime) -> Dict[str, int]:
    """Signs of the planets at `when`, in universal time."""
    jd = kp.julian_day(when.year, when.month, when.day, when.hour, when.minute, when.second, 0.0)
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    flags = swe.FLG_SIDEREAL | swe.FLG_SPEED | swe.FLG_SWIEPH | swe.FLG_TRUEPOS
    out = {}
    for name, pid in kp.PLANETS:
        res = swe.calc_ut(jd, pid, flags)
        out[name] = int((res[0][0] % 360) // 30)
    return out


def transit_overlay(av: Ashtakavarga, when: Optional[datetime] = None) -> List[Dict]:
    when = when or datetime.now(timezone.utc).replace(tzinfo=None)
    ts = _transit_signs(when)
    lag = av.lagna_sign_idx
    out = []
    for planet in ("Jupiter", "Saturn"):
        sign = ts[planet]
        bindus = av.bav_by_sign[planet][sign]
        house = ((sign - lag) % 12) + 1
        if bindus >= 5:
            verdict, tone = "well-supported", "favourable"
        elif bindus >= 4:
            verdict, tone = "generally supported", "favourable"
        elif bindus >= 2:
            verdict, tone = "workable", "mixed"
        else:
            verdict, tone = "testing", "difficult"
        out.append({"planet": planet, "sign": v.SIGN_NAMES[sign],
                    "house": house, "area": HOUSE_AREA[house],
                    "bindus": bindus, "max": 8, "verdict": verdict, "tone": tone,
                    "pace": _PACE[planet]})
    return out


def transit_takeaway(overlay: List[Dict]) -> str:
    bits = []
    for t in overlay:
        bits.append(f"{t['planet']} is moving through {t['sign']} (your {_ord(t['house'])} "
                    f"house of {t['area']}), where it holds {t['bindus']} of 8 points — "
                    f"a {t['verdict']} passage ({t['pace']})")
    return ". ".join(bits) + "." if bits else ""


def serialize(av: Ashtakavarga, when: Optional[datetime] = None) -> Dict:
    summary = interpret(av)
    overlay = transit_overlay(av, when)
    return {
        "sav_by_house": av.sav_by_house,
        "bav_by_house": av.bav_by_house,
        "bav_totals": {p: sum(av.bav_by_house[p]) for p in CLASSICAL},
        "grand_total": sum(av.sav_by_house),
        "summary": summary,
        "transit": overlay,
        "transit_takeaway": transit_takeaway(overlay),
    }


if __name__ == "__main__":
    ch = v.compute_vedic_chart(1990, 8, 15, 10, 30, 0, 5.5, 28.6139, 77.2090)
    av = compute(ch)

    # --- Correctness checksums: a wrong rule-table fails here ---
    for p in CLASSICAL:
        tot = sum(av.bav_by_sign[p])
        assert tot == _BAV_TOTAL[p], f"{p} BAV total {tot} != {_BAV_TOTAL[p]}"
    grand = sum(av.sav_by_sign)
    assert grand == 337, f"SAV grand total {grand} != 337"
    print("Checksums OK: per-planet BAV totals correct, SAV grand total = 337.")

    print("\nSAV by house (sample chart):")
    s = serialize(av)
    for h in s["summary"]["houses"]:
        bar = "#" * (h["sav"] // 2)
        print(f"  {h['house']:>2} {h['sign']:11} {h['sav']:>3} [{h['tier']:7}] {bar}")
    print(f"\n  average per house: {s['summary']['average']}")
    print("\nBAV totals:", s["bav_totals"])
    print("\nTAKEAWAY:\n  " + s["summary"]["takeaway"])
