"""
Serenity — Vedic Prediction engine, Phase 4.

Turns the validated chart + dasha into GRADED, dated forecasts.

Model (classical Parashari):
  - A dasha lord, in its period, gives the results of WHAT IT SIGNIFIES:
    the houses it rules (from lagna), the house it occupies, the houses it
    aspects, its natural karaka, coloured by the planets it joins.
  - HOW it gives them is graded by the lord's condition (dignity, functional
    nature, affliction) -- a strong functional benefic gives its houses' good
    results; a weak functional malefic gives struggle in its areas.
  - The Antardasha (bhukti) lord activates a sub-theme within the Mahadasha;
    the COMBINATION depends on the two lords' relationship and mutual position.
  - Transits (Gochara) trigger, within the dasha window, what the dasha permits.

DISCIPLINE: every period is graded favourable / mixed / challenging with the
contributing factors shown. Never a binary verdict, never fatalistic. These are
tendencies and emphases for reflection and effort.

Built on vedic_engine (spine) + vedic_analysis (condition) and reuses the
already-validated Vimshottari builder (kp_dasha) with the LAHIRI Moon.
"""

import os
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional

import swisseph as swe
import vedic_engine as v
import vedic_analysis as va
import vedic_strength as vs
import vedic_yogas as vy
import kp_engine as kp
import kp_dasha as kd

KENDRAS = {1, 4, 7, 10}
TRIKONAS = {1, 5, 9}
DUSTHANAS = {6, 8, 12}
GROWTH = {2, 11}                       # wealth / gains

# Yoga categories that ELEVATE a period if a dasha lord participates. Restricted
# to the significant, less-common yogas; broad Dhana placements are excluded here
# because nearly every chart has several -- their wealth effect already shows via
# the 2/11 house activation in the baseline.
_ELEVATING_YOGA_CATS = {"mahapurusha", "raja", "neecha-bhanga", "benefic"}


def _elevating_participants(yoga_info: List[Dict]) -> set:
    """Planets that take part in a formed elevating yoga."""
    out = set()
    for y in yoga_info:
        if y.get("category") in _ELEVATING_YOGA_CATS:
            out.update(y.get("planets", []))
    return out


def _ord(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"

HOUSE_THEME = {
    1: "self, health, direction in life", 2: "wealth, family, speech",
    3: "courage, siblings, effort, communication", 4: "home, mother, property, peace of mind",
    5: "children, creativity, intelligence, romance", 6: "work, competition, debts, health matters",
    7: "marriage, partnership, business", 8: "upheaval, transformation, inheritance, the hidden",
    9: "fortune, dharma, father, higher learning, travel", 10: "career, status, public standing",
    11: "gains, income, friends, fulfilment of goals", 12: "expenses, foreign, retreat, spirituality, letting go",
}

# Compact labels for the full-dasha "significations" column (kept short on purpose).
HOUSE_SHORT = {
    1: "self/health", 2: "wealth/family", 3: "courage/siblings", 4: "home/mother",
    5: "children/mind", 6: "work/obstacles", 7: "marriage/partner", 8: "change/upheaval",
    9: "fortune/dharma", 10: "career/status", 11: "gains/friends", 12: "loss/foreign/spiritual",
}

def significations(houses: List[int]) -> List[dict]:
    """House numbers paired with short meanings, for the dasha table column."""
    return [{"house": h, "label": HOUSE_SHORT[h]} for h in houses]

KARAKA = {
    "Sun": "father, authority, vitality", "Moon": "mother, mind, emotional life",
    "Mars": "energy, property, siblings, drive", "Mercury": "communication, intellect, business, learning",
    "Jupiter": "wisdom, children, wealth, guidance, growth", "Venus": "relationships, comforts, arts, marriage",
    "Saturn": "career, discipline, responsibility, patience, delays", "Rahu": "ambition, the foreign and unconventional, sudden turns",
    "Ketu": "detachment, spirituality, endings, the inward",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _p(chart, name):
    return next(x for x in chart.planets if x.name == name)


def _houses_owned(chart, planet):
    return sorted(((s - chart.lagna_sign_idx) % 12) + 1
                  for s, lord in enumerate(v.SIGN_LORDS) if lord == planet)


def _houses_aspected(chart, planet) -> List[int]:
    for a in v.aspects(chart):
        if a["planet"] == planet:
            return a["aspects_houses"]
    return []


def _relationship(chart, a, b) -> str:
    # A planet's own sub-period (Venus-Venus) has no second lord to befriend.
    # Without the first test it came out as its own enemy.
    if a == b or a in ("Rahu", "Ketu") or b in ("Rahu", "Ketu"):
        return "neutral"
    return va._compound(va._natural_relation(a, b), va._temporal_relation(chart, a, b))


# ---------------------------------------------------------------------------
# What a single lord signifies (its "portfolio")
# ---------------------------------------------------------------------------

def lord_portfolio(chart, cond, planet) -> Dict:
    p = _p(chart, planet)
    owned = _houses_owned(chart, planet) if planet not in ("Rahu", "Ketu") else []
    occupied = p.house
    aspected = _houses_aspected(chart, planet)
    # Nodes act through their dispositor's portfolio + their own karaka.
    if planet in ("Rahu", "Ketu"):
        disp = v.SIGN_LORDS[p.sign_idx]
        owned = _houses_owned(chart, disp)
    activated = sorted(set(owned) | {occupied} | set(aspected))
    theme_houses = sorted(set(owned) | {occupied})
    themes = [f"{_ord(h)} ({HOUSE_THEME[h]})" for h in theme_houses]
    return {
        "planet": planet, "owned": owned, "occupied": occupied, "aspected": aspected,
        "activated_houses": activated, "theme_houses": theme_houses, "themes": themes,
        "karaka": KARAKA.get(planet, ""), "condition": cond[planet].grade,
        "dignity": cond[planet].dignity, "functional": cond[planet].functional_tags,
    }


# ---------------------------------------------------------------------------
# Grade a maha+antar period
# ---------------------------------------------------------------------------

def _lord_support(cond, planet) -> int:
    """How supportively a lord tends to deliver, from its condition + role."""
    c = cond[planet]
    tags = c.functional_tags
    score = 0
    if "yogakaraka" in tags:
        score += 2
    elif "benefic" in tags:
        score += 1
    if "malefic" in tags:
        score -= 1
    if c.grade == "well-placed":
        score += 1
    elif c.grade == "afflicted":
        score -= 1
    if c.dignity in ("exalted", "moolatrikona", "own", "great friend's sign"):
        score += 1
    if c.dignity in ("debilitated", "enemy's sign", "great enemy's sign"):
        score -= 1
    if c.combust:
        score -= 1
    return score


@dataclass
class PeriodAssessment:
    maha: str
    antar: str
    grade: str                 # favourable / mixed / challenging
    activated_houses: List[int]
    core_houses: List[int]     # houses the two lords OWN or OCCUPY (the primary themes)
    themes: List[str]
    factors: List[str]
    summary: str
    score: float = 0.0


def _bhava_strength(chart, strengths, houses: List[int]) -> int:
    """Net fortification of the given houses, via each house lord's strength tier."""
    net = 0
    for h in houses:
        lord = v.SIGN_LORDS[(chart.lagna_sign_idx + h - 1) % 12]
        st = strengths.get(lord)
        if st and st.tier == "strong":
            net += 1
        elif st and st.tier == "weak":
            net -= 1
    return net


def assess_period(chart, cond, maha: str, antar: str,
                  strengths=None, yoga_info=None) -> PeriodAssessment:
    if strengths is None:
        strengths = vs.planetary_strength(chart, cond)
    if yoga_info is None:
        yoga_info = vy.formed_yogas(chart)
    elevating = _elevating_participants(yoga_info)

    pm = lord_portfolio(chart, cond, maha)
    pa = lord_portfolio(chart, cond, antar)
    activated = sorted(set(pm["activated_houses"]) | set(pa["activated_houses"]))
    core = sorted(set(pm["owned"]) | {pm["occupied"]} | set(pa["owned"]) | {pa["occupied"]})

    factors = []
    score = 0.0

    # --- Baseline: each lord's condition + functional role (D1) ---
    sm, sa = _lord_support(cond, maha), _lord_support(cond, antar)
    score += sm + sa
    factors.append(f"{maha} (Maha) support {sm:+d} [{cond[maha].dignity}, "
                   f"{'/'.join(cond[maha].functional_tags)}, {cond[maha].grade}]")
    factors.append(f"{antar} (Antar) support {sa:+d} [{cond[antar].dignity}, "
                   f"{'/'.join(cond[antar].functional_tags)}, {cond[antar].grade}]")

    rel = _relationship(chart, maha, antar)
    if rel in ("great friend", "friend"):
        score += 1; factors.append(f"the two lords are {rel}s (harmonious) {+1:+d}")
    elif rel in ("enemy", "great enemy"):
        score -= 1; factors.append(
            f"the two lords are {rel.replace('enemy', 'enemies')} (friction) {-1:+d}")

    # mutual 6/8/12 position is classically difficult
    if maha != antar:
        a_from_m = ((_p(chart, antar).sign_idx - _p(chart, maha).sign_idx) % 12) + 1
        if a_from_m in DUSTHANAS:
            score -= 1
            factors.append(f"antar lord is {a_from_m}th from maha lord (a difficult axis) {-1:+d}")

    # nature of the houses being activated
    benefic_h = len([h for h in activated if h in (TRIKONAS | KENDRAS | GROWTH)])
    dusthana_h = len([h for h in activated if h in DUSTHANAS])
    if benefic_h - dusthana_h >= 2:
        score += 1; factors.append(f"mostly supportive houses activated ({benefic_h} vs {dusthana_h}) {+1:+d}")
    elif dusthana_h - benefic_h >= 2:
        score -= 1; factors.append(f"mostly difficult houses activated ({dusthana_h} vs {benefic_h}) {-1:+d}")

    # --- Refinements: composite strength, Navamsa, nakshatra-lord, yoga, bhava ---
    for lord, label in ((maha, "Maha"), (antar, "Antar")):
        st = strengths.get(lord)
        if st and st.tier == "strong":
            score += 0.5; factors.append(f"{lord} ({label}) is overall strong (+0.5)")
        elif st and st.tier == "weak":
            score -= 0.5; factors.append(f"{lord} ({label}) is overall weak (-0.5)")
        if st:                                  # Navamsa: "the fruit is seen in the navamsa"
            if st.vargottama or st.navamsa == "exalted":
                score += 1; factors.append(
                    f"{lord} ({label}) is {'vargottama' if st.vargottama else 'exalted in Navamsa'} (+1)")
            elif st.navamsa == "own":
                score += 0.5; factors.append(f"{lord} ({label}) holds own sign in Navamsa (+0.5)")
            elif st.navamsa == "debilitated":
                score -= 1; factors.append(f"{lord} ({label}) is debilitated in Navamsa (-1)")
        star_lord = vs.nakshatra_lord(chart, lord)   # the lord delivers through its star lord
        if star_lord in cond:
            g = cond[star_lord].grade
            if g == "well-placed":
                score += 0.5; factors.append(f"{lord}'s nakshatra lord {star_lord} is well-placed (+0.5)")
            elif g == "afflicted":
                score -= 0.5; factors.append(f"{lord}'s nakshatra lord {star_lord} is afflicted (-0.5)")

    yl = sorted({l for l in (maha, antar) if l in elevating})
    if yl:
        score += 1; factors.append(
            f"{' and '.join(yl)} take{'s' if len(yl) == 1 else ''} part in a Raja, Mahapurusha, "
            "Gaja-Kesari or Neecha-bhanga yoga (+1)")

    bh = _bhava_strength(chart, strengths, core)
    if bh >= 1:
        score += 1; factors.append("the activated houses are well-supported by their lords (+1)")
    elif bh <= -1:
        score -= 1; factors.append("the activated houses are weakly supported by their lords (-1)")

    # --- Grade (thresholds calibrated for a discriminating, chart-faithful spread) ---
    if score >= 4:
        grade = "favourable"
    elif score <= -2:
        grade = "challenging"
    else:
        grade = "mixed"

    # In house order. They used to be sorted as text ("10th" before "1st") and
    # cut to five, which dropped a house from the summary by accident.
    houses = sorted(set(pm["theme_houses"]) | set(pa["theme_houses"]))
    themes = [f"{_ord(h)} ({HOUSE_THEME[h]})" for h in houses]
    summary = (f"{maha}-{antar}: emphasis on the {', '.join(_ord(h) for h in houses)}. "
               f"{maha} brings {pm['karaka']}; {antar} brings {pa['karaka']}. "
               f"Overall tendency: {grade}.")
    return PeriodAssessment(maha=maha, antar=antar, grade=grade,
                            activated_houses=activated, core_houses=core, themes=themes,
                            factors=factors, summary=summary, score=round(score, 2))


# ---------------------------------------------------------------------------
# Upcoming period timeline
# ---------------------------------------------------------------------------

def full_dasha(chart, birth_dt: datetime, cond=None,
               when: Optional[datetime] = None) -> List[Dict]:
    """Every Mahadasha and Antardasha across the whole Vimshottari cycle from
    birth, each with its primary house significations and graded tendency.
    Pure computation -- no API cost. The `current` flag marks the running period."""
    when = when or datetime.now()
    cond = cond or va.planet_condition(chart)
    strengths = vs.planetary_strength(chart, cond)
    yoga_info = vy.formed_yogas(chart)
    moon = _p(chart, "Moon")
    timeline, _bl, _el = kd.build_dasha_timeline(birth_dt, moon.longitude, max_level=2)
    rows = []
    for maha in timeline:
        for bh in maha.children:
            a = assess_period(chart, cond, maha.lord, bh.lord, strengths, yoga_info)
            rows.append({
                "maha": maha.lord, "antar": bh.lord,
                "start": bh.start.strftime("%Y-%m-%d"),
                "end": bh.end.strftime("%Y-%m-%d"),
                "grade": a.grade,
                "houses": a.core_houses,
                "significations": significations(a.core_houses),
                "current": bh.start <= when < bh.end,
            })
    return rows


def upcoming_periods(chart, birth_dt: datetime, n: int = 8,
                     when: Optional[datetime] = None) -> List[Tuple[str, str, datetime, datetime]]:
    when = when or datetime.now()
    moon = _p(chart, "Moon")
    timeline, _bl, _el = kd.build_dasha_timeline(birth_dt, moon.longitude, max_level=2)
    pairs = []
    for maha in timeline:
        for bh in maha.children:
            if bh.end >= when:
                pairs.append((maha.lord, bh.lord, bh.start, bh.end))
    pairs.sort(key=lambda x: x[2])
    return pairs[:n]


# ---------------------------------------------------------------------------
# Gochara (transits)
# ---------------------------------------------------------------------------

def _transit_signs(when: datetime) -> Dict[str, int]:
    """Signs of the planets at `when`, in universal time."""
    jd = kp.julian_day(when.year, when.month, when.day, when.hour, when.minute, when.second, 0.0)
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    flags = swe.FLG_SIDEREAL | swe.FLG_SPEED | swe.FLG_SWIEPH | swe.FLG_TRUEPOS
    out = {}
    for name, pid in kp.PLANETS:
        res = swe.calc_ut(jd, pid, flags)
        out[name] = int((res[0][0] % 360) // 30)
    out["Ketu"] = (out["Rahu"] + 6) % 12
    return out


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def transit_context(chart, when: Optional[datetime] = None,
                    ut: Optional[datetime] = None) -> Dict:
    """`when` is the date to print (the birthplace's clock), `ut` the same
    moment in universal time, for the sky."""
    ut = ut or when or utc_now()
    when = when or ut
    ts = _transit_signs(ut)
    moon_sign = _p(chart, "Moon").sign_idx
    lagna = chart.lagna_sign_idx

    def from_moon(sign): return ((sign - moon_sign) % 12) + 1
    def from_lagna(sign): return ((sign - lagna) % 12) + 1

    sat_m = from_moon(ts["Saturn"])
    jup_m = from_moon(ts["Jupiter"])

    sade_sati = sat_m in (12, 1, 2)
    phase = {12: "first (rising)", 1: "peak", 2: "setting"}.get(sat_m) if sade_sati else None
    ashtama = sat_m == 8
    kantaka = sat_m in (4, 7, 10)         # the kendras from the Moon

    # double transit: houses (from lagna) occupied or aspected by BOTH Jupiter & Saturn
    def occ_asp(sign, asp_offsets):
        h = from_lagna(sign)
        s = {h}
        for off in asp_offsets:
            s.add(((h - 1 + off - 1) % 12) + 1)
        return s
    jup_h = occ_asp(ts["Jupiter"], [5, 7, 9])
    sat_h = occ_asp(ts["Saturn"], [3, 7, 10])
    double = sorted(jup_h & sat_h)

    return {
        "date": when.strftime("%Y-%m-%d"),
        "saturn_sign": v.SIGN_NAMES[ts["Saturn"]], "saturn_from_moon": sat_m,
        "jupiter_sign": v.SIGN_NAMES[ts["Jupiter"]], "jupiter_from_moon": jup_m,
        "sade_sati": sade_sati, "sade_sati_phase": phase,
        "ashtama_shani": ashtama, "kantaka_shani": kantaka,
        "double_transit_houses": double,
        "double_transit_themes": [f"{_ord(h)} ({HOUSE_THEME[h]})" for h in double],
    }


# ---------------------------------------------------------------------------
# Assemble
# ---------------------------------------------------------------------------

def predict(chart, birth_dt: datetime, when: Optional[datetime] = None,
            ut: Optional[datetime] = None) -> Dict:
    """`when`: now, by the birthplace's clock (the dasha dates are in it).
    `ut`: the same moment in universal time, for the transits."""
    when = when or datetime.now()
    cond = va.planet_condition(chart)
    strengths = vs.planetary_strength(chart, cond)
    yoga_info = vy.formed_yogas(chart)
    pairs = upcoming_periods(chart, birth_dt, n=8, when=when)
    current = pairs[0] if pairs else None
    cur_assess = assess_period(chart, cond, current[0], current[1],
                               strengths, yoga_info) if current else None

    timeline = []
    for (mh, an, st, en) in pairs:
        a = assess_period(chart, cond, mh, an, strengths, yoga_info)
        timeline.append({"maha": mh, "antar": an,
                         "start": st.strftime("%Y-%m-%d"), "end": en.strftime("%Y-%m-%d"),
                         "grade": a.grade, "themes": a.themes})

    return {
        "current_period": None if not cur_assess else {
            "maha": cur_assess.maha, "antar": cur_assess.antar,
            "ends": current[3].strftime("%Y-%m-%d"), "grade": cur_assess.grade,
            "activated_houses": cur_assess.activated_houses, "themes": cur_assess.themes,
            "factors": cur_assess.factors, "summary": cur_assess.summary},
        "timeline": timeline,
        "full_dasha": full_dasha(chart, birth_dt, cond=cond, when=when),
        "transits": transit_context(chart, when, ut),
        "strength": vs.serialize_strength(strengths),
    }


if __name__ == "__main__":
    import json
    ch = v.compute_vedic_chart(1990, 8, 15, 10, 30, 0, 5.5, 28.6139, 77.2090)
    birth_dt = datetime(1990, 8, 15, 10, 30, 0)
    out = predict(ch, birth_dt)

    cp = out["current_period"]
    print("CURRENT PERIOD:", cp["maha"], ">", cp["antar"], "ends", cp["ends"],
          "->", cp["grade"].upper())
    print("  activates houses:", cp["activated_houses"])
    print("  factors:")
    for fct in cp["factors"]:
        print("   -", fct)
    print("  summary:", cp["summary"])

    print("\nUPCOMING PERIODS:")
    for t in out["timeline"]:
        print(f"  {t['start']} -> {t['end']}  {t['maha']:8}>{t['antar']:8} [{t['grade']}]")

    tr = out["transits"]
    print("\nTRANSITS (", tr["date"], "):")
    print(f"  Saturn in {tr['saturn_sign']} ({_ord(tr['saturn_from_moon'])} from Moon)"
          f"  Sade Sati: {tr['sade_sati']} {tr['sade_sati_phase'] or ''}"
          f"  Ashtama: {tr['ashtama_shani']}")
    print(f"  Jupiter in {tr['jupiter_sign']} ({_ord(tr['jupiter_from_moon'])} from Moon)")
    print(f"  Double-transit active houses: {tr['double_transit_houses']}")

    # sanity: the current period must be the table row that contains today
    today = datetime.now().strftime("%Y-%m-%d")
    row = next(r for r in out["full_dasha"] if r["start"] <= today < r["end"])
    assert (cp["maha"], cp["antar"], cp["ends"]) == (row["maha"], row["antar"], row["end"]), \
        "current period mismatch"
    print(f"\nSelf-test OK: current period {cp['maha']}>{cp['antar']} ending {cp['ends']}, "
          "grading + transits computed.")

    # --- full dasha table checks ---
    fd = out["full_dasha"]
    from collections import Counter
    dist = Counter(r["grade"] for r in fd)
    cur_rows = [r for r in fd if r["current"]]
    mahas = []
    for r in fd:
        if not mahas or mahas[-1] != r["maha"]:
            mahas.append(r["maha"])
    print(f"\nFULL DASHA: {len(fd)} maha-antar periods across the cycle")
    print(f"  Mahadasha sequence: {' -> '.join(mahas)}")
    print(f"  Grade distribution: {dict(dist)}")
    print(f"  Current period flagged: {[(r['maha'],r['antar']) for r in cur_rows]}")
    sample = fd[0]
    print(f"  Sample row [{sample['maha']}>{sample['antar']}] significations: "
          + ", ".join(f"{s['house']} {s['label']}" for s in sample['significations']))
    assert len(cur_rows) == 1 and cur_rows[0]["maha"] == cp["maha"] \
        and cur_rows[0]["antar"] == cp["antar"], "exactly one current period expected"
    assert len(dist) >= 2, "grading should discriminate (not all one grade)"
    print("  Full-dasha self-test OK: exactly one current row, multiple grades present.")
