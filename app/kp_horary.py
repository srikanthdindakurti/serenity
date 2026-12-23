"""
KP Astrology Engine — Horary (Prashna), the 1-249 number method

Krishnamurti's signature technique: the querent names a number 1..249. That
number fixes the Ascendant (it selects one of the 249 sub-divisions of the
zodiac); planets are placed for the exact moment and place the question is asked.
The matter is then judged exactly like a natal chart — promise via the relevant
Cuspal Sub Lord, timing via dasha + Ruling Planets.

The horary chart is built by:
  1. mapping the number -> Ascendant longitude (mid-point of its sub-division),
  2. erecting Placidus cusps from that Ascendant (KP "cuspal" horary uses the
     Ascendant as cusp 1 and derives the rest from the local sidereal time of
     the moment so house sizes are realistic),
  3. placing the planets at their positions for the query moment.

This module reuses the same significator/promise machinery as the natal engine.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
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
                        longitude_geo: float, jd: float,
                        max_iter: int = 60):
    """Placidus cusps belonging to a GIVEN sidereal Ascendant at a place.

    KP horary takes the Ascendant from the querent's number, so the houses
    must be the ones that actually go with that Ascendant. Rotating the query
    moment's cusps by a constant instead keeps the house sizes of a DIFFERENT
    Ascendant: Placidus houses are unequal, and that displaces cusps by up to
    ~10 degrees, changing cuspal sub lords -- i.e. the verdict itself.

    Method: the Ascendant advances monotonically through a full 360 degrees
    in one sidereal day, so we bisect on TIME for the moment whose Ascendant
    equals the target, then read that moment's cusps. Deliberately uses
    swe.houses_ex -- the same call every other chart in the engine uses -- so
    the result is consistent with the rest of the system by construction
    (swe.houses_armc follows a slightly different internal convention and
    does not reproduce houses_ex exactly).
    """
    kp._setup()

    def asc_at(j: float) -> float:
        c, _ascmc = swe.houses_ex(j, latitude, longitude_geo, b'P',
                                  swe.FLG_SIDEREAL)
        return kp._norm(c[0])

    def cusps_at(j: float):
        c, _ascmc = swe.houses_ex(j, latitude, longitude_geo, b'P',
                                  swe.FLG_SIDEREAL)
        return [kp._norm(x) for x in c[:12]]

    t0 = jd
    a0 = asc_at(t0)
    want = kp._norm(asc_target - a0)          # 0 .. 360, measured from t0
    if want == 0.0:
        return cusps_at(t0)

    lo, hi = t0, t0 + 1.00274                 # one sidereal day
    for _ in range(max_iter):
        mid = (lo + hi) / 2.0
        if kp._norm(asc_at(mid) - a0) < want:
            lo = mid
        else:
            hi = mid
        if (hi - lo) * 86400.0 < 1e-6:        # a microsecond of time
            break
    return cusps_at((lo + hi) / 2.0)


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

    cusps = [kp.CuspPosition(house=i + 1, longitude=cusp_lons[i],
                             chain=kp.resolve_lords(cusp_lons[i]))
             for i in range(12)]

    flags = (swe.FLG_SIDEREAL | swe.FLG_SPEED | kp.EPHE_FLAG
             | kp.POSITION_FLAG)   # route through kp_engine's constants
    planets = []
    for name, pid in kp.PLANETS:
        res = swe.calc_ut(jd, pid, flags)
        plon = kp._norm(res[0][0])
        planets.append(kp.PlanetPosition(
            name=name, longitude=plon, retrograde=res[0][3] < 0,
            house=kp._which_house(plon, cusp_lons),
            chain=kp.resolve_lords(plon)))
    rahu = next(p for p in planets if p.name == "Rahu")
    ketu_lon = kp._norm(rahu.longitude + 180.0)
    planets.append(kp.PlanetPosition(
        name="Ketu", longitude=ketu_lon, retrograde=rahu.retrograde,
        house=kp._which_house(ketu_lon, cusp_lons),
        chain=kp.resolve_lords(ketu_lon)))

    chart = kp.Chart(jd_ut=jd, ayanamsa=swe.get_ayanamsa_ut(jd),
                     planets=planets, cusps=cusps)
    return HoraryChart(number=number, chart=chart, ascendant_longitude=asc_lon)


def judge_horary(number: int, when: datetime, tz_offset_hours: float,
                 latitude: float, longitude_geo: float,
                 event_key: str) -> dict:
    """Full horary judgment for a question mapped to an event formula."""
    jd = kp.julian_day(when.year, when.month, when.day, when.hour,
                       when.minute, when.second, tz_offset_hours)
    hc = build_horary_chart(number, jd, latitude, longitude_geo)
    idx = sig.build_index(hc.chart)

    # Promise from the relevant Cuspal Sub Lord.
    promise = kpr.assess_promise(event_key, hc.chart, idx)

    # Dasha from the horary Moon (KP horary uses Vimshottari from Moon too).
    moon = next(p for p in hc.chart.planets if p.name == "Moon")
    timeline, birth_lord, _ = kd.build_dasha_timeline(when, moon.longitude,
                                                      max_level=4)

    # Ruling Planets at the query moment — the decisive horary confirmation.
    rp = rul.compute_ruling_planets(jd, latitude, longitude_geo,
                                    moment_label=when.strftime("%Y-%m-%d %H:%M"))

    # Significators of the event group, for RP agreement.
    f = kpr.EVENT_FORMULAS[event_key]
    group_sigs = set()
    for h in f.group:
        for pl in sig.house_significators(h, hc.chart, idx).ranked():
            group_sigs.add(pl)
    agreement = rul.rp_agreement(rp, list(group_sigs))

    ranked = kr.analyze_event_ranked(event_key, hc.chart, idx, timeline, when,
                                     horizon_years=12, level=3)

    return {
        "number": number,
        "ascendant_dms": kp.fmt_dms(hc.ascendant_longitude),
        "ascendant_sign": hc.chart.cusps[0].chain.sign,
        "event": promise.event,
        "promise": promise,
        "ruling_planets": rp,
        "rp_agreement": agreement,
        "windows": ranked.strong,
        "verdict": _verdict(promise, agreement),
    }


def _verdict(promise: kpr.PromiseResult, agreement: dict) -> str:
    if not promise.promised:
        return "No — the cuspal sub lord does not promise this matter."
    if agreement["agree"] and promise.strength in ("strong", "partial"):
        return ("Yes — promised by the cuspal sub lord and confirmed by the "
                "Ruling Planets.")
    if promise.strength == "strong":
        return "Yes — strongly promised; Ruling-Planet confirmation is partial."
    return "Likely yes, but with delay/conditions — promise present, confirmation mixed."
