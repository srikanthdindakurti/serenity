"""
Place + timezone resolution for birth data.

Strategy: keep it dependency-light and offline-capable. The API accepts EITHER
- explicit latitude/longitude/tz_offset (most reliable), OR
- a place name, which we resolve via a geocoder.

For production on the VPS we use a small, well-known approach:
- geocoding via the free Open-Meteo geocoding endpoint (no key) when online
- timezone via the `timezonefinder` package (offline, from lat/long)
- historical UTC offset via `zoneinfo` (Python stdlib) for the birth datetime

This keeps secrecy intact (all server-side) and avoids paid APIs.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo


@dataclass
class ResolvedPlace:
    name: str
    latitude: float
    longitude: float
    timezone: str
    tz_offset_hours: float


def offset_hours_for(tz_name: str, dt: datetime) -> float:
    """Historical UTC offset (handles DST + historical zone changes) for the
    given naive local datetime in tz_name."""
    tz = ZoneInfo(tz_name)
    aware = dt.replace(tzinfo=tz)
    off = aware.utcoffset()
    return off.total_seconds() / 3600.0 if off else 0.0


def resolve_from_latlon(latitude: float, longitude: float,
                        birth_dt: datetime,
                        name: str = "") -> ResolvedPlace:
    """Resolve timezone + historical offset from coordinates (offline)."""
    try:
        from timezonefinder import TimezoneFinder
        tz_name = TimezoneFinder().timezone_at(lat=latitude, lng=longitude)
    except Exception:
        tz_name = None
    if not tz_name:
        # Fallback: rough offset from longitude (15 deg per hour). Last resort.
        return ResolvedPlace(name or "Unknown", latitude, longitude,
                             "UTC", round(longitude / 15.0, 2))
    return ResolvedPlace(name or tz_name, latitude, longitude, tz_name,
                         offset_hours_for(tz_name, birth_dt))


def geocode(place: str) -> Optional[tuple]:
    """Return (name, lat, lon) for a place name via Open-Meteo geocoding.
    Requires network; returns None on failure so callers can ask for lat/long."""
    import urllib.request, urllib.parse, json
    # Prefer Photon (better worldwide/village coverage) via the shared search.
    hits = search_places(place, limit=1)
    if hits:
        h = hits[0]
        return (h["label"], h["latitude"], h["longitude"])
    url = ("https://geocoding-api.open-meteo.com/v1/search?"
           + urllib.parse.urlencode({"name": place, "count": 1,
                                     "language": "en", "format": "json"}))
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            data = json.loads(r.read().decode())
        if data.get("results"):
            res = data["results"][0]
            label = ", ".join(filter(None, [res.get("name"),
                                            res.get("admin1"),
                                            res.get("country")]))
            return (label, res["latitude"], res["longitude"])
    except Exception:
        pass
    return None


def search_places(query: str, limit: int = 6) -> list:
    """Autosuggest: return a list of candidate places for a partial query.
    Primary source = Photon (komoot) — worldwide OpenStreetMap data with strong
    village-level coverage, built for search-as-you-type. Falls back to
    Open-Meteo geocoding if Photon is unavailable.
    Each item: {label, latitude, longitude, country}.
    """
    query = (query or "").strip()
    if len(query) < 2:
        return []
    items = _search_photon(query, limit)
    if not items:
        items = _search_open_meteo(query, limit)
    return items


def _search_photon(query: str, limit: int) -> list:
    import urllib.request, urllib.parse, json
    url = ("https://photon.komoot.io/api/?"
           + urllib.parse.urlencode({"q": query, "limit": limit, "lang": "en"}))
    req = urllib.request.Request(url, headers={"User-Agent": "SerenityKP/1.0"})
    out = []
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode())
        for f in data.get("features", []):
            props = f.get("properties", {})
            coords = f.get("geometry", {}).get("coordinates", [None, None])
            lon, lat = coords[0], coords[1]
            if lat is None or lon is None:
                continue
            # Build a human label: Name, district/city, state, country
            parts = [props.get("name")]
            for k in ("city", "county", "state"):
                v = props.get(k)
                if v and v not in parts:
                    parts.append(v)
            if props.get("country"):
                parts.append(props["country"])
            label = ", ".join([p for p in parts if p])
            out.append({"label": label, "latitude": lat, "longitude": lon,
                        "country": props.get("country", "")})
    except Exception:
        return []
    return out


def _search_open_meteo(query: str, limit: int) -> list:
    import urllib.request, urllib.parse, json
    url = ("https://geocoding-api.open-meteo.com/v1/search?"
           + urllib.parse.urlencode({"name": query, "count": limit,
                                     "language": "en", "format": "json"}))
    out = []
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            data = json.loads(r.read().decode())
        for res in data.get("results", []):
            label = ", ".join(filter(None, [res.get("name"), res.get("admin1"),
                                            res.get("country")]))
            out.append({"label": label, "latitude": res["latitude"],
                        "longitude": res["longitude"],
                        "country": res.get("country", "")})
    except Exception:
        return []
    return out


def resolve_place(birth_dt: datetime,
                  place: Optional[str] = None,
                  latitude: Optional[float] = None,
                  longitude: Optional[float] = None,
                  tz_offset_hours: Optional[float] = None) -> ResolvedPlace:
    """Flexible resolver. Priority:
       1) explicit lat/long (+ optional explicit offset)
       2) place name -> geocode -> timezone lookup
    """
    if latitude is not None and longitude is not None:
        if tz_offset_hours is not None:
            return ResolvedPlace(place or "Custom", latitude, longitude,
                                 "fixed", float(tz_offset_hours))
        return resolve_from_latlon(latitude, longitude, birth_dt, place or "")

    if place:
        g = geocode(place)
        if g:
            label, lat, lon = g
            return resolve_from_latlon(lat, lon, birth_dt, label)

    raise ValueError("Provide either latitude+longitude or a resolvable place name.")
