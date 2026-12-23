"""
Serenity - per-IP rate limiting for the free (unauthenticated) endpoints.

Protects /api/vedic and /api/chart: casting is cheap but not free (CPU), and
readings spend real money (AI model tokens), so an unauthenticated visitor gets
a generous cast allowance and a strict reading allowance per rolling hour.

Design:
- In-memory sliding windows (deque of timestamps) per IP per bucket. Resets on
  service restart, which is fine: this guards against scripted abuse, not
  accounting.
- IP comes from X-Real-IP / X-Forwarded-For (nginx) with a fallback to the
  socket peer. If everything looks like localhost (nginx not passing headers),
  limits are multiplied so a proxy misconfiguration degrades gracefully
  instead of throttling the whole site as one visitor.
- Memory-bounded: idle IPs are pruned.
"""

import time
import threading
from collections import deque

# Rolling-hour allowances per IP. Reading = interpret:true (spends tokens).
WINDOW_SECONDS = 3600
CAST_LIMIT = 30
READING_LIMIT = 6
LOCALHOST_MULTIPLIER = 20      # if all traffic appears as one local IP
MAX_TRACKED_IPS = 5000

_lock = threading.Lock()
_hits = {}      # (ip, bucket) -> deque[timestamps]
_last_prune = 0.0


def client_ip(request) -> str:
    """Best-effort real client IP behind nginx."""
    try:
        xr = request.headers.get("x-real-ip")
        if xr:
            return xr.strip()
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
        return request.client.host if request.client else "?"
    except Exception:
        return "?"


def _limit_for(bucket: str, ip: str) -> int:
    base = READING_LIMIT if bucket == "reading" else CAST_LIMIT
    if ip in ("127.0.0.1", "localhost", "::1", "?"):
        return base * LOCALHOST_MULTIPLIER
    return base


def _prune(now: float):
    """Drop idle IPs so memory stays bounded."""
    global _last_prune
    if now - _last_prune < 300 and len(_hits) < MAX_TRACKED_IPS:
        return
    _last_prune = now
    cutoff = now - WINDOW_SECONDS
    for key in list(_hits.keys()):
        dq = _hits[key]
        while dq and dq[0] < cutoff:
            dq.popleft()
        if not dq:
            del _hits[key]


def allow(ip: str, bucket: str) -> bool:
    """Record a hit and say whether it is within the allowance.
    bucket: 'cast' or 'reading'."""
    now = time.time()
    cutoff = now - WINDOW_SECONDS
    with _lock:
        _prune(now)
        dq = _hits.setdefault((ip, bucket), deque())
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= _limit_for(bucket, ip):
            return False
        dq.append(now)
        return True


RETRY_MESSAGE = ("You've reached the hourly limit for this. "
                 "Please try again a little later.")
