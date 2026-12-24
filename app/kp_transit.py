# From kp-astrology 0.2.1, transit.py. Change it there; see tools/engine_from_package.py.
"""
Transits: the days and hours a supporting dasha period points to.

"The dasha shows the period, the transit shows the day." The dasha gives the
joint period of lords that signify the matter. Within it Krishnamurti looks for
the Sun, and then the Moon, to pass a point of the zodiac ruled by the lords of
that same period: its SIGN lord, STAR lord and SUB lord. Two of his timings in
Reader III:

  - a transfer on 27 February 1969, in the period Sun > Saturn > Rahu > Ketu: the
    Sun was in Saturn's sign, Rahu's star, Ketu's sub (pp. 374-377);
  - retirement about 21 March 1980, in Jupiter > Saturn > Ketu: the Sun in Jupiter's
    sign, Saturn's star, Ketu's sub (p. 195).

So here, while a maha, bhukti, antara and sukshma lord that ALL signify the
matter run together:

  Sun window            the lords of the Sun's sign, star and sub are all among them
  Moon window, strong   the Sun is at such a point, and the lords of the Moon's star
                        and sub are among them too
  Moon window, moderate the Sun is not, but the lords of the Moon's sign, star and
                        sub all are

How the two are combined into strong and moderate is this package's choice.

Each window is one of the 249 divisions, whose sign, star and sub lord do not
change within it; the moments of entering and leaving are solved to a second.

All datetimes in and out are naive times at a fixed `tz_offset_hours` from UTC.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Iterable, List, Set, Tuple
from bisect import bisect_right
import kp_engine as kp

_MEAN_MOTION = {"Sun": 0.98565, "Moon": 13.17640}       # degrees a day


@dataclass(frozen=True)
class TransitWindow:
    """A stay of the Sun or the Moon at a point ruled by the period's lords."""
    start: datetime
    end: datetime
    body: str
    sign_lord: str
    star_lord: str
    sub_lord: str
    quality: str              # 'strong' or 'moderate'; a Sun window is 'strong'


def tz_label(offset_hours: float) -> str:
    """Human label for a UTC offset. 5.5 -> 'IST (UTC+05:30)'."""
    sign = "+" if offset_hours >= 0 else "-"
    mins = int(round(abs(offset_hours) * 60))
    hh, mm = divmod(mins, 60)
    utc = f"UTC{sign}{hh:02d}:{mm:02d}"
    return f"IST ({utc})" if abs(offset_hours - 5.5) < 1e-9 else utc


def _passes(body: str, jd0: float, jd1: float, wanted) -> List[Tuple[float, float, dict]]:
    """(enter, leave, division) for each wanted division the body goes through
    between two moments, cut to them. Neither the Sun nor the Moon ever turns
    back, so the arc travelled since jd0 only grows."""
    lon0 = kp.longitude_and_speed(jd0, body)[0]
    arc = kp._norm(kp.longitude_and_speed(jd1, body)[0] - lon0)
    arc += 360.0 * round((_MEAN_MOTION[body] * (jd1 - jd0) - arc) / 360.0)
    if jd1 <= jd0 or arc <= 0:
        return []

    @lru_cache(maxsize=None)          # neighbouring divisions share a boundary
    def moment(boundary: int) -> float:
        """When the body reaches the start of the division counted as `boundary`."""
        turn, n = divmod(boundary, 249)
        goal = kp._STARTS_249[n] + 360.0 * turn - lon0
        if goal <= 0:
            return jd0
        if goal >= arc:
            return jd1
        t = jd0 + (jd1 - jd0) * goal / arc
        for _ in range(8):
            lon, speed = kp.longitude_and_speed(t, body)
            step = ((lon0 + goal - lon + 180.0) % 360.0 - 180.0) / speed
            t += step
            if abs(step) < 1e-6:                       # a tenth of a second
                break
        return min(max(t, jd0), jd1)

    out = []
    i = bisect_right(kp._STARTS_249, lon0) - 1
    while kp._STARTS_249[i % 249] + 360.0 * (i // 249) - lon0 < arc:
        division = kp._HORARY_249[i % 249]
        if wanted(division):
            out.append((moment(i), moment(i + 1), division))
        i += 1
    return out


@lru_cache(maxsize=4096)
def _while_together(lords: frozenset, jd0: float, jd1: float):
    """([Sun windows], [Moon windows]) while these lords run together, each as
    (enter, leave, division, strong). Kept, because one dasha tree serves every
    matter of a chart and the same stretch comes up again and again."""
    def ruled(*keys):
        return lambda d: all(d[k] in lords for k in keys)
    sun = [(a, b, d, True) for a, b, d in
           _passes("Sun", jd0, jd1, ruled("sign_lord", "star_lord", "sub_lord"))]
    moon = []
    for enter, leave, d in _passes("Moon", jd0, jd1, ruled("star_lord", "sub_lord")):
        alone = d["sign_lord"] in lords
        t = enter
        for a, b, _d, _s in sun:
            a, b = max(a, t), min(b, leave)
            if a < b:
                if alone and t < a:
                    moon.append((t, a, d, False))
                moon.append((a, b, d, True))
                t = b
        if alone and t < leave:
            moon.append((t, leave, d, False))
    return sun, moon


def supporting_stretches(timeline, significators: Set[str], start: datetime,
                         end: datetime) -> List[Tuple[frozenset, datetime, datetime]]:
    """(lords, start, end) of each stretch of [start, end] in which the running
    maha, bhukti, antara and sukshma lords all signify the matter."""
    out = []

    def walk(period, above):
        if period.lord not in significators or period.end <= start or period.start >= end:
            return
        lords = above + [period.lord]
        if period.level == 4:
            out.append((frozenset(lords), max(period.start, start), min(period.end, end)))
        for child in period.children if period.level < 4 else []:
            walk(child, lords)
    for maha in timeline:
        walk(maha, [])
    return out


def scan(stretches: Iterable[Tuple[frozenset, datetime, datetime]],
         tz_offset_hours: float = 0.0) -> Tuple[List[TransitWindow], List[TransitWindow]]:
    """(Sun windows, Moon windows) within the stretches, in order of time."""
    to_local = timedelta(hours=tz_offset_hours)
    found: Tuple[list, list] = ([], [])
    for lords, start, end in stretches:
        jd0, jd1 = ((t - to_local - datetime(2000, 1, 1, 12)) / timedelta(days=1) + 2451545.0
                    for t in (start, end))
        for rows, windows in zip(_while_together(lords, jd0, jd1), found):
            for enter, leave, d, strong in rows:
                last = windows[-1] if windows else None
                # The same stay, cut in two where one sukshma follows another?
                if last and last[2] is d and last[3] == strong and enter - last[1] < 2e-5:
                    windows[-1] = (last[0], leave, d, strong)
                else:
                    windows.append((enter, leave, d, strong))
    sun, moon = ([TransitWindow(kp.from_jd(a) + to_local, kp.from_jd(b) + to_local, body,
                                d["sign_lord"], d["star_lord"], d["sub_lord"],
                                "strong" if strong else "moderate")
                  for a, b, d, strong in windows]
                 for body, windows in zip(("Sun", "Moon"), found))
    return sun, moon
