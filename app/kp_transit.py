"""
KP Astrology Engine — Transit triggering

KP doctrine: "the dasha shows the period, the transit shows the day." Within a
favourable dasha window, the event triggers when the fast movers transit a
sensitive zone:
  - For transit, only TWO levels are read: the SIGN lord and the STAR lord of
    the transited point (the sub is not used for transit).
  - The Sun and the Moon (and the transiting Ascendant, for to-the-hour work)
    should move through the SIGN and STAR of the strong significators / Ruling
    Planets of the event.

This module scans a date range inside a window and flags the exact WINDOWS
during which the Sun and Moon are transiting stars whose lords are event
significators.

Boundary honesty
----------------
The Moon is almost always already partway through a nakshatra when a dasha
window opens, and is usually partway through another when it closes. The
segments at each end therefore have a true ingress BEFORE the scan range and/or
a true egress AFTER it. Those true boundaries are reported, with
`partial_start` / `partial_end` marking that the star window extends outside
the favourable period. Only the overlapping part of such a window actually
falls inside the dasha window.

Timezone
--------
All datetimes in and out of this module are NAIVE LOCAL times at
`tz_offset_hours`, which callers pass as the offset resolved for the birth
place. India never observed DST, so for Indian charts this is exact. For a
birth in a DST-observing region the offset resolved at the BIRTH date is reused
for future transit dates, which can be an hour out; see `tz_label()` and label
displayed times accordingly. Resolving the offset per transit date is a
`kp_places` change and is deliberately out of scope here.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional, Set, Tuple
import kp_engine as kp


def tz_label(offset_hours: float) -> str:
    """Human label for a UTC offset. 5.5 -> 'IST (UTC+05:30)'."""
    sign = "+" if offset_hours >= 0 else "-"
    mins = int(round(abs(offset_hours) * 60))
    hh, mm = divmod(mins, 60)
    utc = f"UTC{sign}{hh:02d}:{mm:02d}"
    return f"IST ({utc})" if abs(offset_hours - 5.5) < 1e-9 else utc


@dataclass
class StarSegment:
    """One complete pass of the Moon through a nakshatra.

    start/end are the TRUE ingress and egress, even when they fall outside the
    range that was scanned; partial_start / partial_end say so."""
    start: datetime
    end: datetime
    star_lord: str
    sign_lord: str
    nak_index: int
    partial_start: bool = False
    partial_end: bool = False
    hours: float = 0.0


@dataclass
class TransitHit:
    date: str                          # start date, kept for existing callers
    moon_star_lord: str
    moon_sign_lord: str
    sun_star_lord: str
    sun_sign_lord: str
    matches: List[str]                 # which significators the transit touches
    quality: str                       # 'strong' / 'moderate'
    start: Optional[datetime] = None   # exact ingress of the Moon into the star
    end: Optional[datetime] = None     # exact egress
    hours: float = 0.0                 # length of the window
    partial_start: bool = False        # true ingress precedes the dasha window
    partial_end: bool = False          # true egress follows the dasha window
    tz_offset_hours: float = 5.5       # offset the times above are expressed in

    def window(self) -> str:
        """ISO-ish single string. Unchanged from the original, for any caller
        that already depends on it."""
        if not (self.start and self.end):
            return self.date
        if self.start.date() == self.end.date():
            return (f"{self.start:%Y-%m-%d %H:%M} to {self.end:%H:%M}")
        return f"{self.start:%Y-%m-%d %H:%M} to {self.end:%Y-%m-%d %H:%M}"

    def display_parts(self) -> Tuple[str, str]:
        """(start_text, end_text) for a UI to join with an arrow. The end drops
        the date when the window closes on the same day it opened."""
        if not (self.start and self.end):
            return (self.date, "")
        s = f"{self.start:%d %b %Y, %H:%M}"
        e = (f"{self.end:%H:%M}" if self.start.date() == self.end.date()
             else f"{self.end:%d %b %Y, %H:%M}")
        return (s, e)


def _lords_at(jd: float, body: str):
    lon = kp.moon_longitude(jd) if body == "Moon" else kp.sun_longitude(jd)
    ch = kp.resolve_lords(lon)
    return ch.sign_lord, ch.star_lord


def _jd(dt: datetime, tz: float) -> float:
    return kp.julian_day(dt.year, dt.month, dt.day, dt.hour, dt.minute,
                         dt.second, tz)


def _moon_lon(dt: datetime, tz: float) -> float:
    return kp.moon_longitude(_jd(dt, tz))


def _time_moon_reaches(start_dt: datetime, target_lon: float, tz: float,
                       max_days: float = 2.0) -> datetime:
    """When the Moon next reaches a given longitude.

    The Moon never retrogrades, so the arc it has travelled since start_dt
    increases monotonically -- bisect on that rather than on longitude, which
    wraps at 360."""
    lon0 = _moon_lon(start_dt, tz)
    want = kp._norm(target_lon - lon0)
    lo, hi = start_dt, start_dt + timedelta(days=max_days)
    for _ in range(60):
        mid = lo + (hi - lo) / 2
        if kp._norm(_moon_lon(mid, tz) - lon0) < want:
            lo = mid
        else:
            hi = mid
        if (hi - lo).total_seconds() < 1.0:
            break
    return lo + (hi - lo) / 2


def _time_moon_entered(ref_dt: datetime, target_lon: float, tz: float,
                       look_back_days: float = 2.0) -> datetime:
    """The moment the Moon last crossed target_lon, at or before ref_dt.

    Used to recover the true ingress of the star the Moon is ALREADY inside at
    the start of a scan. Safe because the Moon covers at least ~23.6 deg in two
    days while a nakshatra spans only 13 deg 20', so the crossing is always
    inside the bracket and always ahead of the Moon's position two days back."""
    return _time_moon_reaches(ref_dt - timedelta(days=look_back_days),
                              target_lon, tz, max_days=look_back_days)


def moon_star_segments_detailed(from_dt: datetime, to_dt: datetime,
                                tz_offset_hours: float = 5.5
                                ) -> List[StarSegment]:
    """The Moon's journey split at its exact nakshatra ingresses.

    Covers the whole interval. Each segment carries the TRUE ingress and egress
    of that nakshatra pass, so the first and last segments report boundaries
    that may sit outside [from_dt, to_dt]; partial_start / partial_end flag
    that. Replaces sampling once a day at noon, which missed short windows
    entirely (the Moon crosses a nakshatra in about 1.01 days, so a qualifying
    window can fall between two noons) and could never say WHICH HOURS the
    transit was active -- the thing KP timing actually wants."""
    segs: List[StarSegment] = []
    t = from_dt
    prev_end: Optional[datetime] = None
    guard = 0
    while t < to_dt and guard < 2000:
        guard += 1
        lon = _moon_lon(t, tz_offset_hours)
        nak_i, nak_start, nak_end = kp.nakshatra_of(lon)
        star = kp.NAKSHATRAS[nak_i][1]
        boundary = 0.0 if nak_i == 26 else nak_end
        true_end = _time_moon_reaches(t, boundary, tz_offset_hours)
        if true_end <= t:                  # numerical safety
            true_end = t + timedelta(hours=1)

        if prev_end is None:
            # First segment: the Moon is already inside this star. Solve
            # backwards for the ingress rather than reporting the scan start.
            true_start = _time_moon_entered(t, nak_start, tz_offset_hours)
            if true_start > t:             # numerical safety
                true_start = t
        else:
            true_start = prev_end          # egress of one star IS the next ingress

        # Sign lord read at the midpoint of the part that falls INSIDE the scan
        # range, matching the previous behaviour exactly. A nakshatra can
        # straddle a sign boundary, so this is the lord in force during the
        # stretch that actually counts.
        seg_lo = max(true_start, from_dt)
        seg_hi = min(true_end, to_dt)
        if seg_hi <= seg_lo:
            seg_hi = seg_lo + timedelta(minutes=1)
        mid = seg_lo + (seg_hi - seg_lo) / 2
        sign_lord = kp.resolve_lords(_moon_lon(mid, tz_offset_hours)).sign_lord

        segs.append(StarSegment(
            start=true_start, end=true_end, star_lord=star, sign_lord=sign_lord,
            nak_index=nak_i,
            partial_start=(true_start < from_dt),
            partial_end=(true_end > to_dt),
            hours=round((true_end - true_start).total_seconds() / 3600.0, 2)))

        prev_end = true_end
        t = true_end + timedelta(seconds=1)
    return segs


def moon_star_segments(from_dt: datetime, to_dt: datetime,
                       tz_offset_hours: float = 5.5):
    """Backward-compatible view: [(start, end, star_lord, sign_lord), ...]
    clipped to [from_dt, to_dt] and tiling it, exactly as before. New code
    should call moon_star_segments_detailed()."""
    return [(max(s.start, from_dt), min(s.end, to_dt), s.star_lord, s.sign_lord)
            for s in moon_star_segments_detailed(from_dt, to_dt, tz_offset_hours)]


_PROFILE_CACHE = {}
_PROFILE_CACHE_MAX = 512


def _scan_profile(from_dt: datetime, to_dt: datetime, tz: float):
    """[(StarSegment, sun_sign_lord, sun_star_lord), ...] for a range.

    Nothing here depends on the significator set, so the same dasha window
    scanned for a different event is pure repeated work. A single chart request
    scans many windows drawn from ONE Vimshottari tree, so the same boundaries
    recur often. Cached on the exact (from, to, tz) key; the value is read-only
    for every caller in this module. The cache is dropped wholesale when it
    reaches its cap -- the simplest bounded policy, and correctness never
    depends on a hit."""
    key = (from_dt, to_dt, round(tz, 6))
    cached = _PROFILE_CACHE.get(key)
    if cached is not None:
        return cached
    prof = []
    for seg in moon_star_segments_detailed(from_dt, to_dt, tz):
        # Sun read at the midpoint of the in-window portion, as before.
        lo = max(seg.start, from_dt)
        hi = min(seg.end, to_dt)
        if hi <= lo:
            hi = lo + timedelta(minutes=1)
        mid = lo + (hi - lo) / 2
        s_sign, s_star = _lords_at(_jd(mid, tz), "Sun")
        prof.append((seg, s_sign, s_star))
    if len(_PROFILE_CACHE) >= _PROFILE_CACHE_MAX:
        _PROFILE_CACHE.clear()
    _PROFILE_CACHE[key] = prof
    return prof


def scan_transits(significators: Set[str], from_dt: datetime, to_dt: datetime,
                  tz_offset_hours: float = 5.5,
                  step_days: float = 1.0) -> List[TransitHit]:
    """Transit triggers as exact windows.

    A window qualifies when the Moon's STAR lord is an event significator --
    the key trigger in KP. Quality is 'strong' when the Moon's SIGN lord and
    the Sun's star lord are significators too.

    step_days is accepted for backward compatibility and ignored: the
    boundaries are now solved for exactly rather than sampled.
    """
    hits: List[TransitHit] = []
    sig_set = set(significators)
    for seg, s_sign, s_star in _scan_profile(from_dt, to_dt, tz_offset_hours):
        if seg.star_lord not in sig_set:
            continue
        m_star, m_sign = seg.star_lord, seg.sign_lord
        matches = []
        if m_star in sig_set: matches.append(f"Moon-star:{m_star}")
        if m_sign in sig_set: matches.append(f"Moon-sign:{m_sign}")
        if s_star in sig_set: matches.append(f"Sun-star:{s_star}")
        if s_sign in sig_set: matches.append(f"Sun-sign:{s_sign}")
        strong = (m_sign in sig_set) and (s_star in sig_set)
        hits.append(TransitHit(
            date=seg.start.strftime("%Y-%m-%d"),
            moon_star_lord=m_star, moon_sign_lord=m_sign,
            sun_star_lord=s_star, sun_sign_lord=s_sign,
            matches=matches, quality="strong" if strong else "moderate",
            start=seg.start, end=seg.end, hours=seg.hours,
            partial_start=seg.partial_start, partial_end=seg.partial_end,
            tz_offset_hours=tz_offset_hours))
    return hits


def triggers_for_window(significators: Set[str],
                        window_start: datetime, window_end: datetime,
                        tz_offset_hours: float = 5.5,
                        max_hits: int = 20
                        ) -> Tuple[List[TransitHit], int, int]:
    """(selected_hits, total_hits, strong_hits) for one dasha window.

    Selection is quality-first, so a strong trigger is never lost to an earlier
    moderate one; the selected set is then returned CHRONOLOGICALLY, because a
    list of dated windows that jumps back and forth in time reads as a bug.

    The totals are of everything found, not of what was selected, so a caller
    can say honestly how much it is not showing."""
    if (window_end - window_start).days > 400:   # keep scans bounded
        window_end = window_start + timedelta(days=400)
    hits = scan_transits(significators, window_start, window_end,
                         tz_offset_hours)
    total = len(hits)
    strong_total = sum(1 for h in hits if h.quality == "strong")
    _far = datetime.max
    hits.sort(key=lambda h: (0 if h.quality == "strong" else 1, h.start or _far))
    chosen = hits[:max_hits]
    chosen.sort(key=lambda h: (h.start or _far))
    return chosen, total, strong_total


def trigger_days_for_window(significators: Set[str],
                            window_start: datetime, window_end: datetime,
                            tz_offset_hours: float = 5.5,
                            max_hits: int = 60,
                            max_days: Optional[int] = None) -> List[TransitHit]:
    """Convenience wrapper kept for existing callers: the selected hits only.

    max_days is the old name for max_hits (it always capped hits, not days) and
    is still accepted."""
    if max_days is not None:
        max_hits = max_days
    chosen, _total, _strong = triggers_for_window(
        significators, window_start, window_end, tz_offset_hours, max_hits)
    return chosen
