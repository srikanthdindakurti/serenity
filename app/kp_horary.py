# From kp-astrology 0.2.1, horary.py. Change it there; see tools/engine_from_package.py.
"""
Horary (Prashna) by number, 1 to 249.

Krishnamurti's signature technique: the querent names a number from 1 to 249.
The number fixes the Ascendant; the planets are those of the exact moment and
place at which the question is judged.

The chart:
  1. the Ascendant is the BEGINNING of the number's division (engine.
     horary_ascendant_longitude gives his printed examples),
  2. the other cusps are the Placidus cusps that belong to that Ascendant at
     the latitude of the place,
  3. the planets are at their positions for the moment.

The judgment, from the sub lord of the matter's main cusp (Reader VI):
  - it must signify the matter;
  - if it is in the star of a RETROGRADE planet, the answer is no;
  - if it is itself retrograde, in the star of a direct planet, the matter comes
    after a delay: once the planet is direct again and has passed the point
    where it had turned back.
Rahu and Ketu, which always move backwards, do not count as retrograde. In a
birth chart KP does not consider retrogression at all.
"""

import math
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from fractions import Fraction
from typing import List
import swisseph as swe
import kp_engine as kp
import kp_significators as sig
import kp_dasha as kd
import kp_predict as kpr
import kp_rank as kr
import kp_ruling as rul


@dataclass
class HoraryChart:
    number: int
    chart: kp.Chart
    ascendant_longitude: float


def cusps_for_ascendant(asc_target: float, latitude: float,
                        longitude_geo: float, jd: float) -> List[float]:
    """Placidus cusps belonging to a GIVEN sidereal Ascendant at a place.

    KP horary takes the Ascendant from the querent's number, so the houses
    must be the ones that actually go with that Ascendant. Rotating the query
    moment's cusps by a constant instead keeps the house sizes of a DIFFERENT
    Ascendant: Placidus houses are unequal, and that displaces cusps by up to
    ~10 degrees, changing cuspal sub lords -- i.e. the verdict itself.

    Method: the rising degree fixes the meridian, and the meridian fixes the
    houses. A degree rises when the sidereal time is 90 degrees less than its
    oblique ascension, that is its right ascension less its ascensional
    difference at this latitude.
    """
    kp._setup()
    sidereal = kp._houses(jd, latitude, longitude_geo)
    tropical, _ascmc = swe.houses_ex(jd, latitude, longitude_geo, b'P')
    shift = tropical[0] - sidereal[0]             # the ayanamsa of the moment
    obliquity = swe.calc_ut(jd, swe.ECL_NUT)[0][0]

    lon, eps, lat = map(math.radians, (asc_target + shift, obliquity, latitude))
    right_ascension = math.atan2(math.sin(lon) * math.cos(eps), math.cos(lon))
    declination = math.asin(math.sin(lon) * math.sin(eps))
    ascensional_difference = math.asin(math.tan(lat) * math.tan(declination))
    meridian = math.degrees(right_ascension - ascensional_difference) - 90.0

    found, _ascmc = swe.houses_armc(kp._norm(meridian), latitude, obliquity, b'P')
    cusps = [kp._norm(c - shift) for c in found[:12]]
    if abs((cusps[0] - asc_target + 180.0) % 360.0 - 180.0) > 1e-6:
        raise ArithmeticError("the houses found do not belong to this Ascendant")
    # The Ascendant sits exactly ON a boundary, so the last trace of rounding
    # would decide its sub lord, and that of the opposite cusp. Set both.
    cusps[0], cusps[6] = kp._norm(asc_target), _opposite(asc_target)
    return cusps


def _opposite(lon: float) -> float:
    """The point opposite. Every division begins at a whole ninth of a degree;
    from there the opposite point is worked out exactly, because plain addition
    can fall a hair short of a boundary and into the wrong sub."""
    ninths = round(lon * 9)
    if abs(lon * 9 - ninths) < 1e-9:
        return kp._boundary(Fraction((ninths + 1620) % 3240, 9))
    return kp._norm(lon + 180.0)


def build_horary_chart(number: int, jd: float,
                       latitude: float, longitude_geo: float) -> HoraryChart:
    """Erect a KP horary chart. The Ascendant comes from the number's
    sub-division, the remaining cusps are the Placidus cusps that genuinely
    belong to that Ascendant at this latitude, and the planets are at their
    true positions for the query moment.
    """
    kp._setup()
    asc_lon = kp.horary_ascendant_longitude(number)
    cusp_lons = cusps_for_ascendant(asc_lon, latitude, longitude_geo, jd)

    chart = kp.Chart(jd_ut=jd, ayanamsa=swe.get_ayanamsa_ut(jd),
                     planets=kp._planets_at(jd, cusp_lons),
                     cusps=kp._cusps_from(cusp_lons))
    return HoraryChart(number=number, chart=chart, ascendant_longitude=asc_lon)


def judge_horary(number: int, when: datetime, tz_offset_hours: float,
                 latitude: float, longitude_geo: float,
                 event_key: str) -> dict:
    """Full horary judgment for a question mapped to an event formula. `when`
    and the periods returned are local times at tz_offset_hours."""
    jd = kp.julian_day(when.year, when.month, when.day, when.hour,
                       when.minute, when.second, tz_offset_hours)
    hc = build_horary_chart(number, jd, latitude, longitude_geo)
    idx = sig.build_index(hc.chart)

    promise = kpr.assess_promise(event_key, hc.chart, idx, horary=True)
    to_local = timedelta(hours=tz_offset_hours)
    if promise.not_before:
        promise = replace(promise, turns_direct=promise.turns_direct + to_local,
                          not_before=promise.not_before + to_local)

    # Timing: Vimshottari from the horary Moon.
    moon = idx.planet_by_name["Moon"]
    timeline, _lord, _elapsed = kd.build_dasha_timeline(when, moon.longitude,
                                                        max_level=3)
    ranked = kr.analyze_event_ranked(event_key, hc.chart, idx, timeline, when,
                                     horizon_years=12, level=3, promise=promise)

    # Ruling Planets of the moment. Those that also signify the matter are the
    # ones whose periods and transits matter most.
    rp = rul.compute_ruling_planets(jd, latitude, longitude_geo,
                                    moment_label=when.strftime("%Y-%m-%d %H:%M"))
    signify = {pl for h in kpr.formula(event_key).group
               for pl in sig.house_significators(h, hc.chart, idx).ranked()}

    return {
        "number": number,
        "ascendant_dms": kp.fmt_dms(hc.ascendant_longitude),
        "ascendant_sign": hc.chart.cusps[0].chain.sign,
        "event": promise.event,
        "promise": promise,
        "ruling_planets": rp,
        "ruling_significators": [p for p in rp.ordered if p in signify],
        "windows": kr.not_before(ranked.strong, promise.not_before),
        "verdict": verdict(promise),
    }


def verdict(p: kpr.PromiseResult) -> str:
    """The answer to a horary question in a sentence or two."""
    against = (("a house" if len(p.negation_hit) == 1 else "houses") + " against it ("
               + ", ".join(str(h) for h in p.negation_hit) + ")") if p.negation_hit else ""
    if p.retro_block:
        why = ("which is retrograde" if p.csl_star_lord != p.csl
               else "its own, while retrograde")
        return (f"No. The deciding sub lord, {p.csl}, is in the star of "
                f"{p.csl_star_lord}, {why}. In KP horary such a matter does "
                "not come about.")
    if not p.group_covered:
        return f"No. The deciding sub lord, {p.csl}, does not signify this matter."
    if not p.promised:
        return (f"No. The deciding sub lord, {p.csl}, barely signifies this matter, "
                f"also signifies {against}, and its own sub lord works against it.")
    if p.not_before:
        return (f"Yes, but after a delay. The deciding sub lord, {p.csl}, signifies "
                f"this matter but is retrograde. It turns direct on "
                f"{p.turns_direct:%d %b %Y} and passes the point where it had "
                f"turned back on {p.not_before:%d %b %Y}; KP expects the matter "
                "after that.")
    if p.strength == "weak":
        why = (f"it also signifies {against}" if against else
               "its own sub lord works against it" if p.gatekeeper == "denies"
               else f"it signifies only house {p.group_covered[0]} of the matter")
        return (f"Yes, but weakly. The deciding sub lord, {p.csl}, signifies this "
                f"matter, but {why}.")
    return f"Yes. The deciding sub lord, {p.csl}, signifies this matter."
