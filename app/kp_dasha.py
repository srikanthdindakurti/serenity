# From kp-astrology 0.2.1, dasha.py. Change it there; see tools/engine_from_package.py.
"""
Vimshottari dasha: Maha > Bhukti > Antara > Sukshma > Prana.

Computed from the Moon's exact sidereal longitude at birth. Uses the standard
KP convention of 365.25 days per dasha-year and proportional balance at birth
(the fraction of the birth nakshatra the Moon has yet to traverse).

The same Vimshottari order that builds the 249 sub-table (kp_engine.py) drives the
dasha sequence here, so the two are guaranteed consistent.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional
import kp_engine as kp

DAYS_PER_YEAR = 365.25
ORDER = [name for name, _ in kp.VIMSHOTTARI_ORDER]
YEARS = {name: yrs for name, yrs in kp.VIMSHOTTARI_ORDER}
TOTAL = kp.VIMSHOTTARI_TOTAL  # 120


@dataclass
class DashaPeriod:
    lord: str
    level: int                 # 1=Maha, 2=Bhukti, 3=Antara, 4=Sukshma
    start: datetime
    end: datetime
    children: List["DashaPeriod"] = field(default_factory=list)

    def label(self) -> str:
        names = {1: "Maha", 2: "Bhukti", 3: "Antara", 4: "Sukshma", 5: "Prana"}
        return names.get(self.level, f"L{self.level}")


def _order_from(lord: str) -> List[str]:
    """Vimshottari order starting at a given lord."""
    i = ORDER.index(lord)
    return ORDER[i:] + ORDER[:i]


def _add_years(dt: datetime, years: float) -> datetime:
    return dt + timedelta(days=years * DAYS_PER_YEAR)


def _moon_balance(moon_longitude: float):
    """Return (starting_lord, elapsed_fraction, remaining_years_of_first_maha).
    elapsed_fraction = portion of the birth nakshatra already traversed.

    The nakshatra comes from engine.nakshatra_of(), NOT from a local
    int(lon // NAKSHATRA_SPAN): that division rounds the wrong way on a
    boundary, and the timeline would then start from a different lord than
    the chart shows for the Moon. One source of truth keeps them identical."""
    nak_idx, nak_start, nak_end = kp.nakshatra_of(moon_longitude)
    star_lord = kp.NAKSHATRAS[nak_idx][1]
    into = (moon_longitude - nak_start + 180.0) % 360.0 - 180.0
    elapsed_fraction = into / (nak_end - nak_start)
    # On a boundary `into` can be a hair outside: clamp to [0, 1].
    if elapsed_fraction < 0.0:
        elapsed_fraction = 0.0
    elif elapsed_fraction > 1.0:
        elapsed_fraction = 1.0
    remaining_years = YEARS[star_lord] * (1.0 - elapsed_fraction)
    return star_lord, elapsed_fraction, remaining_years


def _subperiods(parent_lord: str, parent_years: float,
                parent_start: datetime, level: int,
                max_level: int) -> List[DashaPeriod]:
    """Recursively divide a period into its sub-periods. A sub-period's length
    is parent_years * (subYears/120). Sub-period order starts at the parent
    lord and follows the Vimshottari sequence."""
    periods: List[DashaPeriod] = []
    cursor = parent_start
    for sub_lord in _order_from(parent_lord):
        sub_years = parent_years * (YEARS[sub_lord] / TOTAL)
        sub_end = _add_years(cursor, sub_years)
        node = DashaPeriod(lord=sub_lord, level=level, start=cursor, end=sub_end)
        if level < max_level:
            node.children = _subperiods(sub_lord, sub_years, cursor,
                                        level + 1, max_level)
        periods.append(node)
        cursor = sub_end
    return periods


def build_dasha_timeline(birth_dt: datetime, moon_longitude: float,
                         max_level: int = 4,
                         span_years: float = 120.0) -> List[DashaPeriod]:
    """
    Build the full Vimshottari timeline starting at birth.

    birth_dt: timezone-naive local datetime of birth (the engine works in the
              local civil frame; dasha dates come out in that same frame).
    max_level: 1=Maha only, 2=+Bhukti, 3=+Antara, 4=+Sukshma.
    span_years: how many years forward to generate (default a full 120-yr cycle).
    """
    star_lord, elapsed, remaining_first = _moon_balance(moon_longitude)

    timeline: List[DashaPeriod] = []
    cursor = birth_dt
    generated = 0.0

    # First maha is partial (only the remaining balance), subsequent are full.
    seq = _order_from(star_lord)
    first = True
    i = 0
    while generated < span_years:
        lord = seq[i % len(seq)]
        full_years = YEARS[lord]
        if first:
            maha_years = remaining_first
            # The first maha's sub-periods must be computed on the FULL maha and
            # then truncated to the part after birth — so timing stays correct.
            full_start = _add_years(cursor, -(full_years - remaining_first))
            maha = DashaPeriod(lord=lord, level=1, start=cursor,
                               end=_add_years(cursor, maha_years))
            if max_level >= 2:
                all_subs = _subperiods(lord, full_years, full_start, 2, max_level)
                # keep only sub-periods that end after birth; clip the first
                maha.children = [s for s in all_subs if s.end > birth_dt]
            first = False
        else:
            maha = DashaPeriod(lord=lord, level=1, start=cursor,
                               end=_add_years(cursor, full_years))
            if max_level >= 2:
                maha.children = _subperiods(lord, full_years, cursor, 2, max_level)
            maha_years = full_years

        timeline.append(maha)
        cursor = maha.end
        generated += maha_years
        i += 1

    return timeline, star_lord, elapsed


def find_active(timeline: List[DashaPeriod], when: datetime,
                depth: int = 4) -> List[DashaPeriod]:
    """Return the chain [Maha, Bhukti, Antara, Sukshma] active at a given time."""
    chain = []
    nodes = timeline
    for _ in range(depth):
        match = next((p for p in nodes if p.start <= when < p.end), None)
        if not match:
            break
        chain.append(match)
        nodes = match.children
        if not nodes:
            break
    return chain


def flatten(timeline: List[DashaPeriod], level: int = 1) -> List[DashaPeriod]:
    """Flat list of all periods at a given level."""
    out = []
    def walk(nodes):
        for n in nodes:
            if n.level == level:
                out.append(n)
            if n.children:
                walk(n.children)
    walk(timeline)
    return out
