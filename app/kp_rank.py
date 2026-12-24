# From kp-astrology 0.2.1, ranking.py. Change it there; see tools/engine_from_package.py.
"""
Ranking of the timing periods.

Re-scores timing windows with the proper per-level KP test AND the sub-lord
gatekeeper:

  - Each judging level (Maha, Bhukti, Antara) must independently signify the
    event group via its STAR LORD (the promise).
  - At least one level should signify the PRIMARY house specifically.
  - Each level's OWN SUB LORD must not negate the matter (the gatekeeper). A
    level whose sub lord signifies the negating houses is penalized; if all
    levels are vetoed, the window is rejected.
  - Negating-house signification by the star-lord layer is also penalized.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import List, Optional, Set
import kp_engine as kp
import kp_significators as sig
import kp_dasha as kd
import kp_predict as kpr


def _signified(lord: str, chart, idx) -> Set[int]:
    if lord not in idx.planet_by_name:
        return set()
    return sig.houses_signified_by_planet(lord, chart, idx)


@dataclass
class RankedWindow:
    start: datetime
    end: datetime
    maha: str
    bhukti: str
    antara: str
    sukshma: str
    score: float
    primary_levels: int
    group_levels: int
    negation_levels: int
    gate_supports: int
    gate_denies: int
    group_covered: List[int]
    rationale: str


def rank_windows(event_key, chart, idx, windows) -> List[RankedWindow]:
    f = kpr.formula(event_key)
    primary = f.primary
    group = set(f.group)
    negating = set(f.negating)

    ranked: List[RankedWindow] = []
    for w in windows:
        levels = [l for l in [w.maha, w.bhukti, w.antara] if l]
        sig_sets = [_signified(l, chart, idx) for l in levels]
        gates = [sig.gatekeeper_verdict(l, group, negating, chart, idx) for l in levels]

        primary_levels = sum(1 for s in sig_sets if primary in s)
        group_levels = sum(1 for s in sig_sets if s & group)
        negation_levels = sum(1 for s in sig_sets if s & negating)
        gate_supports = sum(1 for g in gates if g == "supports")
        gate_denies = sum(1 for g in gates if g == "denies")
        covered = sorted(set().union(*sig_sets) & group) if sig_sets else []
        n = len(sig_sets) if sig_sets else 1

        group_term = group_levels / n
        primary_term = primary_levels / n
        completeness = len(covered) / len(group)
        gate_term = (gate_supports - gate_denies) / n          # -1..+1
        negation_penalty = 0.15 * (negation_levels / n)

        score = (0.32 * group_term + 0.28 * primary_term +
                 0.20 * completeness + 0.20 * ((gate_term + 1) / 2) -
                 negation_penalty)
        score = max(0.0, min(1.0, score))

        rationale = (f"M={w.maha},B={w.bhukti},A={w.antara}; "
                     f"primary {primary_levels}/{n}; group {group_levels}/{n}; "
                     f"gate +{gate_supports}/-{gate_denies}; neg {negation_levels}/{n}; "
                     f"covers {covered}")
        ranked.append(RankedWindow(
            start=w.start, end=w.end, maha=w.maha, bhukti=w.bhukti, antara=w.antara,
            sukshma=w.sukshma or "", score=round(score, 3),
            primary_levels=primary_levels, group_levels=group_levels,
            negation_levels=negation_levels, gate_supports=gate_supports,
            gate_denies=gate_denies, group_covered=covered, rationale=rationale))

    ranked.sort(key=lambda r: (-r.score, r.start))
    return ranked


def strong_windows(event_key, chart, idx, windows,
                   min_score=0.72, require_all_levels_group=True) -> List[RankedWindow]:
    """The few windows an astrologer would flag:
       - all judging levels signify the group (star-lord promise),
       - >=1 level signifies the primary house,
       - the window is not vetoed by the gatekeeper at every level,
       - composite score >= min_score."""
    ranked = rank_windows(event_key, chart, idx, windows)
    out = []
    for r in ranked:
        n = 3 if r.antara else 2
        if require_all_levels_group and r.group_levels < n:
            continue
        if r.primary_levels < 1:
            continue
        if r.gate_denies >= n:          # every level vetoed by its sub lord
            continue
        if r.score < min_score:
            continue
        out.append(r)
    return out


@dataclass
class RankedEventAnalysis:
    event: str
    promise: kpr.PromiseResult
    strong: List[RankedWindow]
    all_ranked: List[RankedWindow]


def not_before(windows: List[RankedWindow], moment: Optional[datetime]) -> List[RankedWindow]:
    """Only what is left of the windows after a moment (all of them if None)."""
    if moment is None:
        return list(windows)
    return [replace(w, start=max(w.start, moment)) for w in windows if w.end > moment]


def analyze_event_ranked(event_key, chart, idx, timeline, birth_dt,
                         horizon_years=90.0, level=3, min_score=0.72,
                         promise: Optional[kpr.PromiseResult] = None) -> RankedEventAnalysis:
    base = kpr.analyze_event(event_key, chart, idx, timeline, birth_dt,
                             horizon_years=horizon_years, level=level, promise=promise)
    all_ranked = rank_windows(event_key, chart, idx, base.windows)
    strong = strong_windows(event_key, chart, idx, base.windows, min_score=min_score)
    return RankedEventAnalysis(event=base.event, promise=base.promise,
                               strong=strong, all_ranked=all_ranked)
