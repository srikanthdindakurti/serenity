"""
KP Astrology Engine — Phase 1 + 2
Krishnamurti Paddhati: KP-New ayanamsa, sidereal zodiac, Placidus houses.

Provides:
  - Astronomical foundation (planets + cusps) via Swiss Ephemeris (JPL DE441
    data files; see EPHE_PATH below)
  - The 249 sub-lord division table (Vimshottari-proportioned)
  - resolve_lords(longitude) -> full Sign / Star / Sub / Sub-Sub lord chain

This is the deterministic core. No interpretation here — only verifiable math.
"""

import os
import pathlib
import math
import swisseph as swe
from bisect import bisect_right
from fractions import Fraction
from dataclasses import dataclass, field
from typing import List, Tuple, Optional

# ----------------------------------------------------------------------------
# 0. Ephemeris source
# ----------------------------------------------------------------------------
# The .se1 data files (installed by install_ephemeris.sh) carry Astrodienst's
# compressed JPL DE441 ephemeris -- sub-milliarcsecond accuracy, versus the
# ~1 arcsecond of the Moshier analytical fallback we used before. JHora and
# most desktop Jyotish software use these same files, so validating against
# them now compares method against method rather than ephemeris against
# ephemeris.
#
# IMPORTANT: Swiss Ephemeris does NOT raise an error when the data files are
# missing. It silently falls back to Moshier and returns plausible positions.
# ephemeris_in_use() below reads the flag actually returned, which is the only
# reliable way to know; main.py logs it at startup and check_ephemeris.py
# reports it on demand.
#
# set_ephe_path applies to the CALLING THREAD only (Swiss Ephemeris keeps its
# state per thread), and the web server answers requests in other threads than
# the one importing this module. The library reads SE_EPHE_PATH from the
# environment in every thread that has not set a path, so exporting it covers
# them all; without this, requests silently ran on the Moshier fallback.
EPHE_PATH = os.environ.get("SE_EPHE_PATH") or str(
    pathlib.Path(__file__).resolve().parent.parent / "ephe")
os.environ["SE_EPHE_PATH"] = EPHE_PATH
swe.set_ephe_path(EPHE_PATH)

# Every Swiss Ephemeris call in the project takes its source flag from here.
EPHE_FLAG = swe.FLG_SWIEPH

# ---- position convention -----------------------------------------------
# FLG_TRUEPOS asks for TRUE (geometric) positions: where a body actually is,
# without the light-time and aberration corrections that give its APPARENT
# position -- where it is seen from Earth. The two differ by up to about 20
# arc-seconds for the distant planets, and by almost nothing for the Moon.
#
# Swiss Ephemeris defaults to apparent. Indian practice computes
# geometrically: verified against Jagannatha Hora 8.0 (itself built on Swiss
# Ephemeris) for a test birth, where TRUE positions reproduce all
# nine bodies to within 0.06 arc-seconds, leaving only a constant 0.83"
# ayanamsa difference; apparent positions were out by up to 23.7" with the
# scatter pattern characteristic of aberration. AstroSage also sits closer to
# true than to apparent. Set to 0 to revert to apparent positions.
#
# NOTE this flag is deliberately NOT applied to swe.rise_trans in day_lord():
# sunrise is an observed event, so the APPARENT position of the Sun is the
# correct basis for it.
POSITION_FLAG = swe.FLG_TRUEPOS

# ----------------------------------------------------------------------------
# 1. Constants
# ----------------------------------------------------------------------------

# Vimshottari dasha order and years. This ordering drives BOTH the dasha
# timeline AND the sub-division of every nakshatra. 120 years total.
VIMSHOTTARI_ORDER = [
    ("Ketu",    7),
    ("Venus",  20),
    ("Sun",     6),
    ("Moon",   10),
    ("Mars",    7),
    ("Rahu",   18),
    ("Jupiter",16),
    ("Saturn", 19),
    ("Mercury",17),
]
VIMSHOTTARI_TOTAL = 120  # sum of years

# The 27 nakshatras in zodiacal order, each with its ruling (star) lord.
# Star lords cycle through the Vimshottari order: Ketu, Venus, Sun, Moon, ...
NAKSHATRAS = [
    ("Ashwini",        "Ketu"),
    ("Bharani",        "Venus"),
    ("Krittika",       "Sun"),
    ("Rohini",         "Moon"),
    ("Mrigashira",     "Mars"),
    ("Ardra",          "Rahu"),
    ("Punarvasu",      "Jupiter"),
    ("Pushya",         "Saturn"),
    ("Ashlesha",       "Mercury"),
    ("Magha",          "Ketu"),
    ("Purva Phalguni", "Venus"),
    ("Uttara Phalguni","Sun"),
    ("Hasta",          "Moon"),
    ("Chitra",         "Mars"),
    ("Swati",          "Rahu"),
    ("Vishakha",       "Jupiter"),
    ("Anuradha",       "Saturn"),
    ("Jyeshtha",       "Mercury"),
    ("Mula",           "Ketu"),
    ("Purva Ashadha",  "Venus"),
    ("Uttara Ashadha", "Sun"),
    ("Shravana",       "Moon"),
    ("Dhanishta",      "Mars"),
    ("Shatabhisha",    "Rahu"),
    ("Purva Bhadrapada","Jupiter"),
    ("Uttara Bhadrapada","Saturn"),
    ("Revati",         "Mercury"),
]

# 12 signs and their lords (KP/Vedic sign lordship — Rahu/Ketu are NOT sign lords).
SIGNS = [
    ("Aries",       "Mars"),
    ("Taurus",      "Venus"),
    ("Gemini",      "Mercury"),
    ("Cancer",      "Moon"),
    ("Leo",         "Sun"),
    ("Virgo",       "Mercury"),
    ("Libra",       "Venus"),
    ("Scorpio",     "Mars"),
    ("Sagittarius", "Jupiter"),
    ("Capricorn",   "Saturn"),
    ("Aquarius",    "Saturn"),
    ("Pisces",      "Jupiter"),
]

NAKSHATRA_SPAN = 360.0 / 27.0  # 13.3333... degrees = 13°20'


def _boundary(frac: Fraction) -> float:
    """Smallest float >= the exact boundary.

    float(Fraction) rounds to NEAREST, which for a boundary like 11/3 lands
    just BELOW the true value -- and then a longitude sitting in that last
    ulp is assigned to the next segment, one lord too early. Rounding up
    instead makes the float table decide exactly as exact arithmetic would
    for every possible float input."""
    f = float(frac)
    if Fraction(f) < frac:
        f = math.nextafter(f, math.inf)
    return f

# Swiss Ephemeris planet ids. Rahu = MEAN_NODE; Ketu = Rahu + 180.
PLANETS = [
    ("Sun",     swe.SUN),
    ("Moon",    swe.MOON),
    ("Mars",    swe.MARS),
    ("Mercury", swe.MERCURY),
    ("Jupiter", swe.JUPITER),
    ("Venus",   swe.VENUS),
    ("Saturn",  swe.SATURN),
    ("Rahu",    swe.MEAN_NODE),
    # Ketu handled separately as Rahu + 180
]


# ----------------------------------------------------------------------------
# 2. Build the 249 sub-lord division table
# ----------------------------------------------------------------------------

@dataclass
class SubDivision:
    """One of the 249 sub-lord segments of the zodiac."""
    start: float          # absolute zodiac longitude, degrees [0,360)
    end: float
    nakshatra: str
    nak_index: int        # 0-26. Carried from build time: deriving it later
                          # from start // NAKSHATRA_SPAN is NOT safe, because
                          # 360.0/27.0 rounds UP, so e.g. 40.0 // 13.333...4
                          # yields 2 rather than 3 and the pada comes out wrong.
    star_lord: str
    sub_lord: str


def build_sub_table() -> List[SubDivision]:
    """
    Each nakshatra (13°20') is divided into 9 SUB segments. The size of each
    sub is proportional to that planet's Vimshottari years (years/120 * span).
    The sub sequence STARTS with the star lord itself, then proceeds in
    Vimshottari order. This produces 27 * 9 = 243 segments... but adjacent
    same-lord boundaries are NOT merged, so the canonical count cited is 249
    when counting distinct (sign-crossing) pieces. We keep all 243 raw subs;
    sign-crossing is handled at resolution time.
    """
    order_names = [p[0] for p in VIMSHOTTARI_ORDER]
    order_years = {p[0]: p[1] for p in VIMSHOTTARI_ORDER}

    # Built in EXACT rational arithmetic, then converted to float once per
    # boundary. Accumulating floats instead lets rounding error creep along
    # the 243 additions, which puts nakshatra boundaries a few ulps off and
    # silently misplaces longitudes that land on them.
    exact_nak = Fraction(360, 27)
    table: List[SubDivision] = []
    for n_index, (nak_name, star_lord) in enumerate(NAKSHATRAS):
        base = n_index * exact_nak
        start_pos = order_names.index(star_lord)
        cursor = Fraction(0)
        for k in range(9):
            sub_lord = order_names[(start_pos + k) % 9]
            sub_span = exact_nak * Fraction(order_years[sub_lord],
                                            VIMSHOTTARI_TOTAL)
            table.append(SubDivision(
                start=_boundary(base + cursor),
                end=_boundary(base + cursor + sub_span),
                nakshatra=nak_name,
                nak_index=n_index,
                star_lord=star_lord,
                sub_lord=sub_lord,
            ))
            cursor += sub_span
        assert base + cursor == (n_index + 1) * exact_nak
    return table


_SUB_TABLE = build_sub_table()

# --- exact lookup tables -----------------------------------------------------
# Pada boundaries: 108 correctly-rounded floats. Computing them on the fly as
# nak_start + k * (NAKSHATRA_SPAN / 4) is unsafe, because 360.0/27.0 rounds UP
# and a longitude sitting exactly on a pada boundary then falls one pada short.
_PADA_STARTS = [[_boundary(Fraction(360, 27) * n + Fraction(360, 108) * q)
                 for q in range(4)] for n in range(27)]

# Sub-sub segments: 2187 boundaries, again exact then rounded once. Gives an
# O(log n) bisect lookup in place of the previous nested linear scans.
def _build_subsub():
    order_names = [p[0] for p in VIMSHOTTARI_ORDER]
    order_years = {p[0]: p[1] for p in VIMSHOTTARI_ORDER}
    exact_nak = Fraction(360, 27)
    starts, meta = [], []
    for n_index, (nak_name, star_lord) in enumerate(NAKSHATRAS):
        base = n_index * exact_nak
        sub_pos = order_names.index(star_lord)
        cursor = Fraction(0)
        for k in range(9):
            sub_lord = order_names[(sub_pos + k) % 9]
            sub_span = exact_nak * Fraction(order_years[sub_lord],
                                            VIMSHOTTARI_TOTAL)
            ss_pos = order_names.index(sub_lord)
            ss_cursor = Fraction(0)
            for j in range(9):
                ssl = order_names[(ss_pos + j) % 9]
                ss_span = sub_span * Fraction(order_years[ssl],
                                              VIMSHOTTARI_TOTAL)
                starts.append(_boundary(base + cursor + ss_cursor))
                meta.append((n_index, nak_name, star_lord, sub_lord, ssl))
                ss_cursor += ss_span
            assert ss_cursor == sub_span
            cursor += sub_span
        assert base + cursor == (n_index + 1) * exact_nak
    return starts, meta


_SUBSUB_STARTS, _SUBSUB_META = _build_subsub()


# ----------------------------------------------------------------------------
# 3. Lord-chain resolution
# ----------------------------------------------------------------------------

@dataclass
class LordChain:
    longitude: float
    sign: str
    sign_lord: str
    nakshatra: str
    nak_pada: int          # 1-4
    star_lord: str
    sub_lord: str
    sub_sub_lord: str

    def short(self) -> str:
        return (f"{self.sign} | {self.nakshatra} (p{self.nak_pada}) | "
                f"SL:{self.sign_lord} StarL:{self.star_lord} "
                f"Sub:{self.sub_lord} SubSub:{self.sub_sub_lord}")


def _norm(lon: float) -> float:
    return lon % 360.0


def _sub_sub_lord(longitude: float, parent: SubDivision) -> str:
    """Divide a SUB segment again by Vimshottari proportion, starting at the
    sub lord, to get the sub-sub lord at this longitude."""
    order_names = [p[0] for p in VIMSHOTTARI_ORDER]
    order_years = {p[0]: p[1] for p in VIMSHOTTARI_ORDER}
    span = parent.end - parent.start
    start_pos = order_names.index(parent.sub_lord)
    cursor = parent.start
    for k in range(9):
        ssl = order_names[(start_pos + k) % 9]
        ss_span = (order_years[ssl] / VIMSHOTTARI_TOTAL) * span
        if longitude < cursor + ss_span + 1e-9:
            return ssl
        cursor += ss_span
    return order_names[(start_pos + 8) % 9]  # fallback last


def nakshatra_of(longitude: float) -> Tuple[int, float, float]:
    """(index 0-26, start, end) of the nakshatra containing this longitude,
    read from the same exact tables resolve_lords uses.

    Any module needing the nakshatra -- the dasha balance above all -- must
    come through here rather than computing int(lon // NAKSHATRA_SPAN) for
    itself: 360.0/27.0 rounds UP, so that division returns the previous
    nakshatra for longitudes sitting on a boundary, and the chart and the
    dasha would then disagree about which star lord rules the birth."""
    lon = _norm(longitude)
    i = bisect_right(_SUBSUB_STARTS, lon) - 1
    if i < 0:
        i = 0
    nak_index = _SUBSUB_META[i][0]
    start = _PADA_STARTS[nak_index][0]
    end = _PADA_STARTS[nak_index + 1][0] if nak_index < 26 else 360.0
    return nak_index, start, end


def resolve_lords(longitude: float) -> LordChain:
    """The heart of the whole system: map any zodiac longitude to its full
    Sign / Star / Sub / Sub-Sub lord chain."""
    lon = _norm(longitude)

    # Sign + sign lord
    sign_idx = int(lon // 30)
    if sign_idx > 11:
        sign_idx = 11
    sign_name, sign_lord = SIGNS[sign_idx]

    # Sub + sub-sub in one bisect over pre-computed exact boundaries. Every
    # field comes from the SAME segment, so a longitude sitting exactly on a
    # boundary can never be described inconsistently by two code paths.
    i = bisect_right(_SUBSUB_STARTS, lon) - 1
    if i < 0:                      # lon below the first boundary (only 0.0)
        i = 0
    nak_index, nak_name, star_lord, sub_lord, ssl = _SUBSUB_META[i]

    pada_starts = _PADA_STARTS[nak_index]
    pada = 4
    for q in range(3, -1, -1):
        if lon >= pada_starts[q]:
            pada = q + 1
            break

    return LordChain(
        longitude=lon, sign=sign_name, sign_lord=sign_lord,
        nakshatra=nak_name, nak_pada=pada, star_lord=star_lord,
        sub_lord=sub_lord, sub_sub_lord=ssl,
    )


# ----------------------------------------------------------------------------
# 4. Chart computation
# ----------------------------------------------------------------------------

@dataclass
class PlanetPosition:
    name: str
    longitude: float
    retrograde: bool
    house: int
    chain: LordChain


@dataclass
class CuspPosition:
    house: int
    longitude: float
    chain: LordChain


@dataclass
class Chart:
    jd_ut: float
    ayanamsa: float
    planets: List[PlanetPosition]
    cusps: List[CuspPosition]


def _setup():
    swe.set_sid_mode(swe.SIDM_KRISHNAMURTI)


def _which_house(lon: float, cusp_lons: List[float]) -> int:
    """Return house number (1-12) containing longitude, using cusp boundaries.
    Houses run from cusp[i] up to cusp[i+1] (wrapping)."""
    lon = _norm(lon)
    for i in range(12):
        a = cusp_lons[i]
        b = cusp_lons[(i + 1) % 12]
        if a < b:
            if a <= lon < b:
                return i + 1
        else:  # wrap across 0
            if lon >= a or lon < b:
                return i + 1
    return 1


def julian_day(year, month, day, hour, minute, second, tz_offset_hours) -> float:
    """Local civil time -> Julian Day (UT)."""
    ut_hour = hour + minute / 60.0 + second / 3600.0 - tz_offset_hours
    return swe.julday(year, month, day, ut_hour)


def compute_chart_jd(jd: float, latitude: float, longitude_geo: float) -> Chart:
    """Build a fully-resolved KP chart for a given Julian Day (UT) and place.
    This is the shared core used by natal, horary, and transit computations."""
    _setup()
    flags = swe.FLG_SIDEREAL | swe.FLG_SPEED | EPHE_FLAG | POSITION_FLAG
    ayan = swe.get_ayanamsa_ut(jd)

    cusps_raw, ascmc = swe.houses_ex(jd, latitude, longitude_geo, b'P',
                                     swe.FLG_SIDEREAL)
    cusp_lons = [_norm(c) for c in cusps_raw[:12]]

    cusps: List[CuspPosition] = []
    for i in range(12):
        cusps.append(CuspPosition(house=i + 1, longitude=cusp_lons[i],
                                  chain=resolve_lords(cusp_lons[i])))

    planets: List[PlanetPosition] = []
    for name, pid in PLANETS:
        res = swe.calc_ut(jd, pid, flags)
        plon = _norm(res[0][0])
        speed = res[0][3]
        retro = speed < 0
        planets.append(PlanetPosition(
            name=name, longitude=plon, retrograde=retro,
            house=_which_house(plon, cusp_lons),
            chain=resolve_lords(plon)))

    rahu = next(p for p in planets if p.name == "Rahu")
    ketu_lon = _norm(rahu.longitude + 180.0)
    planets.append(PlanetPosition(
        name="Ketu", longitude=ketu_lon, retrograde=rahu.retrograde,
        house=_which_house(ketu_lon, cusp_lons),
        chain=resolve_lords(ketu_lon)))

    return Chart(jd_ut=jd, ayanamsa=ayan, planets=planets, cusps=cusps)


def compute_chart(year, month, day, hour, minute, second,
                  tz_offset_hours, latitude, longitude_geo) -> Chart:
    """tz_offset_hours: local offset from UTC (e.g. India = +5.5).
    Returns a fully-resolved KP natal chart."""
    jd = julian_day(year, month, day, hour, minute, second, tz_offset_hours)
    return compute_chart_jd(jd, latitude, longitude_geo)


def sun_longitude(jd: float) -> float:
    """Sidereal (KP) longitude of the Sun at a Julian Day."""
    _setup()
    res = swe.calc_ut(jd, swe.SUN,
                      swe.FLG_SIDEREAL | EPHE_FLAG | POSITION_FLAG)
    return _norm(res[0][0])


def moon_longitude(jd: float) -> float:
    """Sidereal (KP) longitude of the Moon at a Julian Day."""
    _setup()
    res = swe.calc_ut(jd, swe.MOON,
                      swe.FLG_SIDEREAL | EPHE_FLAG | POSITION_FLAG)
    return _norm(res[0][0])


WEEKDAY_LORD = ["Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Sun"]
# swe.day_of_week: Monday=0 ... Sunday=6


def day_lord(jd: float, latitude: float, longitude_geo: float) -> str:
    """KP day lord. The Vedic/KP day runs from local SUNRISE to the next, so
    before sunrise the previous weekday's lord still rules.

    Finds the last sunrise at or before the moment and takes the weekday that
    sunrise falls on AT THE PLACE. The weekday is read in local mean time
    (longitude / 360 of a day from UT): sunrise is then always in the morning,
    so the answer needs no time zone and cannot slip over midnight."""
    _setup()
    sunrise = None
    t = jd - 1.5                       # the sunrise before last, or the last
    for _ in range(4):
        found, times = swe.rise_trans(t, swe.SUN,
                                      swe.CALC_RISE | swe.BIT_DISC_CENTER,
                                      (longitude_geo, latitude, 0.0),
                                      0.0, 0.0, EPHE_FLAG)
        if found != 0 or times[0] > jd:
            break
        sunrise = times[0]
        t = sunrise + 0.1
    # Near the poles the Sun may not rise for weeks: use the civil weekday.
    moment = jd if sunrise is None else sunrise
    return WEEKDAY_LORD[swe.day_of_week(moment + longitude_geo / 360.0)]


# ----------------------------------------------------------------------------
# KP Horary 1-249 table
# ----------------------------------------------------------------------------
# The querent picks a number 1..249. Each number maps to one sub-division of the
# zodiac (the 249 arise because sub boundaries split across sign boundaries).
# The number fixes the Ascendant degree; planets are placed for the query moment.

def build_horary_249() -> List[dict]:
    """Return the canonical 249-row KP horary table in zodiacal order. Each row
    is one sub segment, split at sign boundaries so every row lies in one sign.
    Numbered 1..249."""
    rows: List[dict] = []
    for seg in _SUB_TABLE:               # 243 contiguous nakshatra-subs
        start, end = seg.start, seg.end
        # split this sub at any 30-degree sign boundary it crosses
        edges = [start]
        b = (int(start // 30) + 1) * 30
        while b < end - 1e-9:
            edges.append(b)
            b += 30
        edges.append(end)
        for i in range(len(edges) - 1):
            s, e = edges[i], edges[i + 1]
            mid = (s + e) / 2.0
            sign_idx = int(mid // 30)
            rows.append({
                "start": s, "end": e,
                "sign": SIGNS[sign_idx][0],
                "sign_lord": SIGNS[sign_idx][1],
                "nakshatra": seg.nakshatra,
                "star_lord": seg.star_lord,
                "sub_lord": seg.sub_lord,
            })
    for i, r in enumerate(rows):
        r["number"] = i + 1
    return rows


_HORARY_249 = build_horary_249()


def horary_ascendant_longitude(number: int) -> float:
    """Map a horary number 1..249 to the Ascendant longitude (mid-point of the
    corresponding sub-division)."""
    if not (1 <= number <= len(_HORARY_249)):
        raise ValueError(f"Horary number must be 1..{len(_HORARY_249)}")
    r = _HORARY_249[number - 1]
    return (r["start"] + r["end"]) / 2.0


def ephemeris_in_use() -> str:
    """Which ephemeris the engine is ACTUALLY using, read from the flag Swiss
    Ephemeris returns -- not the flag we asked for. Returns 'SWIEPH' when the
    JPL data files are being read, 'MOSEPH' when it has silently fallen back
    to the analytical ephemeris (i.e. the .se1 files are missing or the path
    is wrong)."""
    _setup()
    _xx, retflag = swe.calc_ut(swe.julday(2000, 1, 1, 12.0), swe.SUN,
                               swe.FLG_SIDEREAL | EPHE_FLAG)
    if retflag & swe.FLG_JPLEPH:
        return "JPLEPH"
    if retflag & swe.FLG_SWIEPH:
        return "SWIEPH"
    if retflag & swe.FLG_MOSEPH:
        return "MOSEPH"
    return "unknown"


def fmt_dms(lon: float) -> str:
    """Longitude within its sign as deg-min-sec."""
    within = lon % 30
    d = int(within)
    m_full = (within - d) * 60
    m = int(m_full)
    s = (m_full - m) * 60
    return f"{d:02d}\u00b0{m:02d}'{s:04.1f}\""
