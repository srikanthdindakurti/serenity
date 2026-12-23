"""
KP Astrology Engine — Prediction (corrected)

Two-stage KP logic with the sub-lord gatekeeper and the retrograde rule applied.

PROMISE (is the matter possible?):
  - Classical rule: the Cuspal Sub Lord (CSL) of the PRIMARY house is promised if
    it signifies ANY house of the event group (KSK: 7th CSL signifying 2 OR 7 OR
    11 => marriage promised). Covering more of the group = stronger.
  - Gatekeeper: the CSL's OWN sub lord modulates the matter; if it signifies the
    negating houses the promise is weakened (and, when the CSL itself barely
    touches the group, effectively denied).
  - Retrograde: INFORMATIONAL ONLY. Mainstream KP (and KSK's mature view) holds
    that retrogression does not change a planet's significations -- it sits in the
    same star and sub, so it signifies the same houses. It is surfaced as a caution
    (a minority view sees delay until the planet turns direct) but does NOT deny.
  - A matter is "denied" only when the CSL signifies NONE of the event's houses,
    or barely touches them while its sub lord obstructs and a negating house shows.

TIMING (when?):
  - The matter fructifies in the conjoined Dasha-Bhukti-Antara whose lords each
    signify the event group (star-lord promise), AND whose sub lords do not
    negate it (gatekeeper). Ranking is handled in kp_rank.py.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Set
import kp_engine as kp
import kp_significators as sig
import kp_dasha as kd


@dataclass
class EventFormula:
    name: str
    primary: int
    supporting: List[int]
    negating: List[int] = field(default_factory=list)

    @property
    def group(self) -> List[int]:
        return [self.primary] + self.supporting


# House groupings from standard KP tables (Krishnamurti Reader / AstroSage).
EVENT_FORMULAS: Dict[str, EventFormula] = {
    "marriage":        EventFormula("Marriage", 7, [2, 11], negating=[1, 6, 10]),
    "love_marriage":   EventFormula("Love marriage", 5, [7, 11], negating=[6, 10]),
    "childbirth":      EventFormula("Childbirth", 5, [2, 11], negating=[1, 4, 10]),
    "career_service":  EventFormula("Service / job", 6, [2, 10, 11], negating=[5, 8, 12]),
    "career_business": EventFormula("Own business", 7, [2, 6, 10, 11], negating=[5, 8, 12]),
    "promotion":       EventFormula("Promotion", 10, [2, 6, 11], negating=[5, 9, 12]),
    "wealth":          EventFormula("Gain of money", 11, [2, 6, 10], negating=[12, 8]),
    "higher_education":EventFormula("Higher education", 4, [9, 11], negating=[3, 8]),
    "foreign_travel":  EventFormula("Foreign travel/settlement", 12, [3, 9, 7], negating=[4]),
    "property":        EventFormula("Property / vehicle", 4, [11, 12], negating=[3, 10]),
    "good_health":     EventFormula("Good health / recovery", 1, [5, 11], negating=[6, 8, 12]),
    "litigation_win":  EventFormula("Success in litigation", 6, [11], negating=[8, 12, 5]),
    "spiritual":       EventFormula("Spiritual progress", 9, [5, 12], negating=[3]),
}


@dataclass
class PromiseResult:
    event: str
    promised: bool
    csl: str
    csl_star_lord: str
    csl_signifies: List[int]
    group_covered: List[int]
    group_missing: List[int]
    negation_hit: List[int]
    gatekeeper: str            # supports / neutral / denies (CSL's sub lord)
    retro_block: bool          # CSL star lord retrograde -> no fructification
    strength: str              # strong / partial / weak / denied
    note: str


def _csl_significations(house: int, chart: kp.Chart, idx: sig.ChartIndex) -> Set[int]:
    """Houses the CSL of a cusp signifies = its star lord's + its own (+agency)."""
    cusp = next(c for c in chart.cusps if c.house == house)
    csl = cusp.chain.sub_lord
    if csl not in idx.planet_by_name:
        return set()
    return sig.houses_signified_by_planet(csl, chart, idx)


def assess_promise(event_key: str, chart: kp.Chart, idx: sig.ChartIndex) -> PromiseResult:
    f = EVENT_FORMULAS[event_key]
    cusp = next(c for c in chart.cusps if c.house == f.primary)
    csl = cusp.chain.sub_lord
    csl_star_lord = idx.star_lord_of.get(csl, "")

    signified = _csl_significations(f.primary, chart, idx)
    group = set(f.group)
    negating = set(f.negating)
    covered = sorted(group & signified)
    missing = sorted(group - signified)
    neg_hit = sorted(negating & signified)

    # Gatekeeper: CSL's own sub lord.
    gate = sig.gatekeeper_verdict(csl, group, negating, chart, idx) \
        if csl in idx.planet_by_name else "neutral"

    # Retrograde: informational only (see module docstring). Mainstream KP holds
    # retrogression does not change significations, so it does NOT deny the matter.
    #
    # The nodes are excluded. Rahu and Ketu move retrograde permanently, so
    # flagging "star lord retrograde" whenever the CSL happens to sit in a
    # node's constellation says nothing at all about the chart -- it fired on
    # a third of all verdicts, two thirds of them for this reason alone. A
    # caution that common is noise, and noise in a caution is worse than
    # silence: it trains the reader to ignore it.
    retro_block = False
    if csl_star_lord in idx.planet_by_name and csl_star_lord not in ("Rahu", "Ketu"):
        retro_block = idx.planet_by_name[csl_star_lord].retrograde

    # PROMISE is decided by whether the CSL connects to the event group at all.
    cover_n = len(covered)
    neg_n = len(neg_hit)
    strongly_negated = neg_n >= 2 and neg_n > cover_n

    if cover_n == 0:
        # CSL connects to NONE of the event's houses -> genuinely not promised.
        promised, strength = False, "denied"
    elif gate == "denies" and cover_n == 1 and neg_n >= 1:
        # CSL barely touches the group, its own sub lord obstructs, and a negating
        # house is signified -> the matter is effectively denied.
        promised, strength = False, "denied"
    else:
        promised = True
        if not missing and gate == "supports" and not strongly_negated:
            strength = "strong"          # covers the whole group, sub lord supports
        elif gate == "denies" or strongly_negated:
            strength = "weak"            # CSL signifies it, but with real obstruction
        elif cover_n >= 2 or gate == "supports":
            strength = "partial"
        else:
            strength = "weak"

    bits = [f"CSL of H{f.primary} = {csl} (star lord {csl_star_lord})",
            f"signifies {sorted(signified)}",
            f"covers {covered} of group {sorted(group)}",
            f"gatekeeper(sub lord) {gate}"]
    if neg_hit:
        bits.append(f"negation hit {neg_hit}")
    if retro_block:
        bits.append("CSL star lord retrograde (classical caution; does not deny in mainstream KP)")
    note = "; ".join(bits)

    return PromiseResult(event=f.name, promised=promised, csl=csl,
                         csl_star_lord=csl_star_lord,
                         csl_signifies=sorted(signified), group_covered=covered,
                         group_missing=missing, negation_hit=neg_hit,
                         gatekeeper=gate, retro_block=retro_block,
                         strength=strength, note=note)


# ----------------------------------------------------------------------------
# Timing windows
# ----------------------------------------------------------------------------

@dataclass
class TimingWindow:
    start: datetime
    end: datetime
    maha: str
    bhukti: str
    antara: str
    sukshma: Optional[str]
    lords: List[str]
    group_covered: List[int]
    score: float


def _lord_signifies(lord: str, chart: kp.Chart, idx: sig.ChartIndex) -> Set[int]:
    if lord not in idx.planet_by_name:
        return set()
    return sig.houses_signified_by_planet(lord, chart, idx)


def find_timing_windows(event_key: str, chart, idx, timeline,
                        from_dt, to_dt, level=3, min_score=1.0) -> List[TimingWindow]:
    f = EVENT_FORMULAS[event_key]
    group = set(f.group)
    windows: List[TimingWindow] = []

    def walk(node, stack):
        chain = stack + [node.lord]
        if node.level == level or (not node.children and node.level >= 2):
            if node.end < from_dt or node.start > to_dt:
                return
            covered: Set[int] = set()
            for lord in chain:
                covered |= _lord_signifies(lord, chart, idx) & group
            score = len(covered) / len(group)
            if score >= min_score:
                windows.append(TimingWindow(
                    start=max(node.start, from_dt), end=min(node.end, to_dt),
                    maha=chain[0] if len(chain) > 0 else "",
                    bhukti=chain[1] if len(chain) > 1 else "",
                    antara=chain[2] if len(chain) > 2 else "",
                    sukshma=chain[3] if len(chain) > 3 else None,
                    lords=chain, group_covered=sorted(covered), score=score))
            return
        for child in node.children:
            walk(child, chain)

    for maha in timeline:
        if maha.level == 1:
            walk(maha, [])
    return windows


def merge_windows(windows: List[TimingWindow], gap_days: float = 1.0) -> List[TimingWindow]:
    if not windows:
        return []
    ordered = sorted(windows, key=lambda w: w.start)
    merged = [ordered[0]]
    for w in ordered[1:]:
        last = merged[-1]
        gap = (w.start - last.end).total_seconds() / 86400.0
        if gap <= gap_days:
            covered = sorted(set(last.group_covered) | set(w.group_covered))
            merged[-1] = TimingWindow(
                start=last.start, end=max(last.end, w.end),
                maha=last.maha if last.maha == w.maha else f"{last.maha}->{w.maha}",
                bhukti=last.bhukti, antara=last.antara, sukshma=last.sukshma,
                lords=last.lords, group_covered=covered,
                score=max(last.score, w.score))
        else:
            merged.append(w)
    return merged


@dataclass
class EventAnalysis:
    event: str
    promise: PromiseResult
    windows: List[TimingWindow]
    merged_windows: List[TimingWindow] = field(default_factory=list)


def analyze_event(event_key, chart, idx, timeline, birth_dt,
                  horizon_years=90.0, level=3) -> EventAnalysis:
    promise = assess_promise(event_key, chart, idx)
    windows: List[TimingWindow] = []
    if promise.promised:
        to_dt = birth_dt + timedelta(days=horizon_years * kd.DAYS_PER_YEAR)
        windows = find_timing_windows(event_key, chart, idx, timeline,
                                      birth_dt, to_dt, level=level, min_score=1.0)
        if not windows:
            windows = find_timing_windows(event_key, chart, idx, timeline,
                                          birth_dt, to_dt, level=level, min_score=0.66)
    return EventAnalysis(event=promise.event, promise=promise, windows=windows,
                         merged_windows=merge_windows(windows))
