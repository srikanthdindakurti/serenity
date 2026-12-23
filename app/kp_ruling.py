"""
KP Astrology Engine — Ruling Planets (RP)

The Ruling Planets are the planetary factors governing the moment of judgment.
KP uses them to confirm and sharpen timing: an event is trusted when the running
dasha-lord significators and the Ruling Planets agree.

The classical set (in order of strength) plus the later additions:
  1. Day lord (weekday ruler, counted from sunrise)
  2. Moon star (nakshatra) lord      <- often weighted most heavily
  3. Moon sign lord
  4. Lagna (Ascendant) star lord
  5. Lagna sign lord
  + Lagna sub lord and Moon sub lord (added later by KSK as fine deciders)

Rahu/Ketu: if a node tenants the sign/star of an RP, or aspects/conjoins the
Lagna or Moon, it joins the RP set as an agent. A retrograde RP is flagged
(senior practitioners often discard a retrograde RP or read it as delay).
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional
import kp_engine as kp
from kp_significators import CONJUNCTION_ORB   # one pada, 3 deg 20 min


@dataclass
class RulingPlanets:
    moment: str
    day_lord: str
    moon_sign_lord: str
    moon_star_lord: str
    moon_sub_lord: str
    lagna_sign_lord: str
    lagna_star_lord: str
    lagna_sub_lord: str
    ordered: List[str] = field(default_factory=list)     # de-duplicated, strongest first
    retrograde_flags: dict = field(default_factory=dict)
    node_agents: List[str] = field(default_factory=list)


def compute_ruling_planets(jd: float, latitude: float, longitude_geo: float,
                           moment_label: str = "") -> RulingPlanets:
    chart = kp.compute_chart_jd(jd, latitude, longitude_geo)
    asc = chart.cusps[0].chain
    moon = next(p for p in chart.planets if p.name == "Moon")
    dl = kp.day_lord(jd, latitude, longitude_geo)

    rp = RulingPlanets(
        moment=moment_label,
        day_lord=dl,
        moon_sign_lord=moon.chain.sign_lord,
        moon_star_lord=moon.chain.star_lord,
        moon_sub_lord=moon.chain.sub_lord,
        lagna_sign_lord=asc.sign_lord,
        lagna_star_lord=asc.star_lord,
        lagna_sub_lord=asc.sub_lord,
    )

    # Strength order per KP convention.
    order = [rp.day_lord, rp.moon_star_lord, rp.moon_sign_lord,
             rp.lagna_star_lord, rp.lagna_sign_lord,
             rp.lagna_sub_lord, rp.moon_sub_lord]
    seen, ordered = set(), []
    for p in order:
        if p and p not in seen:
            seen.add(p)
            ordered.append(p)

    # Node agents: a node joins if it conjoins/aspects Lagna or Moon, or tenants
    # the sign/star of any RP.
    asc_lon = chart.cusps[0].longitude
    for node in ("Rahu", "Ketu"):
        np_ = next(p for p in chart.planets if p.name == node)
        joins = False
        # Conjunction with Moon or Lagna, judged on the SAME orb the
        # significator tables use (one pada). A 5-degree orb here would let a
        # node qualify as a Ruling Planet at 4 deg 15 min while being treated
        # as unconjoined in the significator table -- an internal
        # contradiction in exactly the place timing is decided.
        if min(abs((np_.longitude - moon.longitude) % 360),
               360 - abs((np_.longitude - moon.longitude) % 360)) <= CONJUNCTION_ORB:
            joins = True
        if min(abs((np_.longitude - asc_lon) % 360),
               360 - abs((np_.longitude - asc_lon) % 360)) <= CONJUNCTION_ORB:
            joins = True
        # tenants the sign or star of an RP
        if np_.chain.sign_lord in ordered or np_.chain.star_lord in ordered:
            joins = True
        if joins and node not in ordered:
            ordered.append(node)
            rp.node_agents.append(node)

    rp.ordered = ordered
    rp.retrograde_flags = {p.name: p.retrograde for p in chart.planets
                           if p.name in ordered}
    return rp


def rp_agreement(rp: RulingPlanets, significators: List[str]) -> dict:
    """How strongly the Ruling Planets agree with a set of event significators.
    Returns overlap and a 0..1 agreement score (weighted by RP strength rank)."""
    overlap = [p for p in rp.ordered if p in set(significators)]
    # weight: earlier RPs (stronger) count more
    weight = 0.0
    total = 0.0
    for i, p in enumerate(rp.ordered):
        w = 1.0 / (i + 1)
        total += w
        if p in set(significators):
            weight += w
    score = (weight / total) if total else 0.0
    return {"overlap": overlap, "score": round(score, 3),
            "agree": len(overlap) >= 2}
