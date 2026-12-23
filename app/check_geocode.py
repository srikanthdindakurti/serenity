"""Serenity - which geocoder is Serenity actually using, and does it agree
with the rest of the world?

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/check_geocode.py

kp_places.py tries Photon (OpenStreetMap) first and falls back to Open-Meteo
(GeoNames). OSM place nodes are positioned by individual contributors and
vary; GeoNames is the database most other software -- astrological and
otherwise -- is built on. This queries both for the same towns and prints
them side by side, with the distance between them, so the choice can be made
on evidence rather than assumption.

Longitude error matters about three times more than latitude for a chart:
one arc-minute of longitude moves the Ascendant roughly 60 arc-seconds,
latitude only 19.
"""

import math
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import kp_places as places                                 # noqa: E402

TOWNS = [
    "Mysuru, Karnataka, India",
    "Bengaluru, Karnataka, India",
    "Ongole, Andhra Pradesh, India",
    "Nandyal, Andhra Pradesh, India",
    "Tenali, Andhra Pradesh, India",
    "London, United Kingdom",
]

# Optional published coordinates to compare against: {town: (lat, lon)}.
REFERENCE = {}


def km(a, b):
    if not a or not b:
        return float("nan")
    dlat = (a[0] - b[0]) * 111.0
    dlon = (a[1] - b[1]) * 111.0 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dlat, dlon)


def first(items):
    if not items:
        return None
    return (items[0]["latitude"], items[0]["longitude"], items[0]["label"])


def main():
    print(f"{'town':<34}{'source':<12}{'latitude':>11}{'longitude':>12}"
          f"{'vs other':>10}")
    print("-" * 80)
    for t in TOWNS:
        try:
            ph = first(places._search_photon(t, 1))
        except Exception as e:
            ph = None
            print(f"  photon error: {e}")
        try:
            om = first(places._search_open_meteo(t, 1))
        except Exception as e:
            om = None
            print(f"  open-meteo error: {e}")

        d = km(ph[:2] if ph else None, om[:2] if om else None)
        name = t.split(",")[0]
        if ph:
            print(f"{name:<34}{'Photon/OSM':<12}{ph[0]:>11.4f}{ph[1]:>12.4f}"
                  f"{d:>9.1f}km")
        else:
            print(f"{name:<34}{'Photon/OSM':<12}{'--':>11}{'--':>12}")
        if om:
            print(f"{'':<34}{'GeoNames':<12}{om[0]:>11.4f}{om[1]:>12.4f}")
        else:
            print(f"{'':<34}{'GeoNames':<12}{'--':>11}{'--':>12}")
        if t in REFERENCE:
            r = REFERENCE[t]
            print(f"{'':<34}{'published':<12}{r[0]:>11.4f}{r[1]:>12.4f}"
                  f"   (Photon off by {km(ph[:2] if ph else None, r):.1f}km, "
                  f"GeoNames off by {km(om[:2] if om else None, r):.1f}km)")
        print()

    print("What Serenity currently returns (Photon first, GeoNames as fallback):")
    for t in TOWNS[:3]:
        g = places.geocode(t)
        if g:
            print(f"  {t.split(',')[0]:<22} {g[1]:.4f}, {g[2]:.4f}   [{g[0]}]")
        else:
            print(f"  {t.split(',')[0]:<22} could not resolve")
    return 0


if __name__ == "__main__":
    sys.exit(main())
