# From kp-astrology 0.2.0, ruling.py. Change it there; see tools/engine_from_package.py.
"""
Ruling Planets of a moment.

The planets governing the moment of judgment. KP uses them to choose among the
significators of a matter: those that are also ruling planets are the ones
whose periods and transits bring it.

In order of strength:
  1. star lord of the Lagna (Ascendant)   <- the last Krishnamurti added
  2. sign lord of the Lagna
  3. star lord of the Moon
  4. sign lord of the Moon
  5. lord of the day, counted from sunrise to sunrise

Rahu or Ketu joins them when it acts for one of the five: conjoined with it,
aspected by it, or in its sign or star.

The sub lords of the Lagna and the Moon are given too, but by Krishnamurti's
usage they are not ruling planets. A retrograde ruling planet is flagged:
it gives its result after turning direct.
"""

from dataclasses import dataclass, field
from typing import Dict, List
import kp_engine as kp
import kp_significators as sig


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
    ordered: List[str] = field(default_factory=list)     # each once, strongest first, then nodes
    retrograde_flags: Dict[str, bool] = field(default_factory=dict)
    node_agents: Dict[str, List[str]] = field(default_factory=dict)  # node -> ruling planets it acts for


def compute_ruling_planets(jd: float, latitude: float, longitude_geo: float,
                           moment_label: str = "") -> RulingPlanets:
    chart = kp.compute_chart_jd(jd, latitude, longitude_geo)
    idx = sig.build_index(chart)
    asc = chart.cusps[0].chain
    moon = idx.planet_by_name["Moon"].chain
    rp = RulingPlanets(
        moment=moment_label,
        day_lord=kp.day_lord(jd, latitude, longitude_geo),
        moon_sign_lord=moon.sign_lord, moon_star_lord=moon.star_lord,
        moon_sub_lord=moon.sub_lord,
        lagna_sign_lord=asc.sign_lord, lagna_star_lord=asc.star_lord,
        lagna_sub_lord=asc.sub_lord)

    five = list(dict.fromkeys([rp.lagna_star_lord, rp.lagna_sign_lord,
                               rp.moon_star_lord, rp.moon_sign_lord, rp.day_lord]))
    for node in sig.NODES:
        if node in five:
            continue
        channels = sig.node_represents(node, chart, idx) + [idx.star_lord_of[node]]
        acts_for = [p for p in five if p in channels]
        if acts_for:
            rp.node_agents[node] = acts_for
    rp.ordered = five + list(rp.node_agents)
    rp.retrograde_flags = {name: idx.planet_by_name[name].retrograde
                           for name in rp.ordered}
    return rp
