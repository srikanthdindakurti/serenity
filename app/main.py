"""
Serenity KP — FastAPI service (v2: corrected engine + RP, Horary, Transits).

Same-origin (front end + API on one host), so no CORS needed behind nginx.

Endpoints:
  GET  /                  -> front-end app
  GET  /api/health        -> liveness
  GET  /api/events        -> supported event formulas
  POST /api/chart         -> full natal KP analysis (chart, dasha to Prana,
                             significators, ranked events w/ gatekeeper, Ruling
                             Planets at birth, transit triggers, narrative)
  POST /api/ruling        -> Ruling Planets for any moment/place
  POST /api/horary        -> KP horary (1-249) judgment for a question
  POST /api/report/kp     -> downloadable KP PDF report (chart + reading)
  POST /api/report/vedic  -> downloadable Vedic PDF report (chart + reading)
  POST /api/report/ai     -> both charts + readings in one PDF for the
                             visitor's own AI; /api/report/ai-text -> as text
  POST /api/members/unlock, GET /api/members/status -> members-only gate for
                             word-pack purchases (see MEMBERS GATE below)
"""

import hashlib
import hmac
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Optional, List
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

import kp_engine as kp
import kp_significators as sig
import kp_dasha as kd
import kp_predict as kpr
import kp_rank as kr
import kp_ruling as rul
import kp_horary as kh
import kp_transit as ktr
import kp_places as places
import kp_interpret as interp
import kp_text                              # wording shared by page, PDF and AI file
import vedic_interpret as vinterp  # Vedic (Parashari) pipeline -- additive, KP untouched
import chat_db                     # chat storage (users, sessions, conversations)
from chat_api import router as chat_router   # /api/chat/* endpoints
from chat_pay import router as pay_router    # /api/chat/pay/* word packs
from chat_invoice import router as invoice_router  # /api/chat/invoice* GST
import ratelimit                              # per-IP guard on free endpoints
import site_config                            # operator details for the pages

app = FastAPI(title="Serenity KP", version="2.0")
STATIC_DIR = Path(__file__).parent.parent / "static"

# --- Transit trigger budget -------------------------------------------------
# Every favourable window that is DISPLAYED can carry its own trigger windows.
# Both the scan cost and the payload grow with these two numbers multiplied by
# the number of events analysed, so they are here to be dialled down if a cast
# starts to feel slow. kp_transit keeps what it has scanned, and windows recur
# across events because they all come from one Vimshottari tree.
STRONG_WINDOWS_SHOWN = 8        # favourable windows listed per event, from today on
PAST_WINDOWS_SHOWN = 3          # and the last ones before today, to check against life
TRIGGER_WINDOWS_PER_EVENT = 8   # how many of those get trigger windows computed
TRIGGERS_PER_WINDOW = 20        # trigger windows returned for each of those


# From what age a matter is worth timing. The others: at any age.
MIN_AGE = {"higher_education": 15, **dict.fromkeys(
    ("marriage", "love_marriage", "childbirth", "career_service", "career_business",
     "promotion", "wealth", "property", "litigation_win"), 18)}


def _periods_to_show(strong, key, birth_dt, now):
    """(ahead, past). A life holds dozens of favourable periods for a matter,
    many with the same score, so the best eight of a whole life left out the
    next one for most people. Shown instead: those running or ahead, next first,
    and the last few before today. For a chart with none ahead (a person long
    gone), the best of the life."""
    grown = birth_dt + timedelta(days=365.25 * MIN_AGE.get(key, 0))
    fit = sorted((w for w in strong if w.end > grown), key=lambda w: w.start)
    ahead = [w for w in fit if w.end > now][:STRONG_WINDOWS_SHOWN]
    past = [w for w in fit if w.end <= now][-PAST_WINDOWS_SHOWN:]
    return (ahead, past) if ahead else (strong[:STRONG_WINDOWS_SHOWN], [])


def _transit_rows(windows) -> list:
    """Sun or Moon windows for the page. Stays that follow on without a gap in
    the same sign and star, only the sub lord changing, become one row."""
    rows = []
    for w in windows:
        last = rows[-1] if rows else None
        if (last and (w.sign_lord, w.star_lord, w.quality) ==
                (last["sign_lord"], last["star_lord"], last["quality"])
                and (w.start - last["end"]).total_seconds() < 2):
            last["end"] = w.end
            last["sub_lords"].append(w.sub_lord)
        else:
            rows.append({"start": w.start, "end": w.end, "sign_lord": w.sign_lord,
                         "star_lord": w.star_lord, "sub_lords": [w.sub_lord],
                         "quality": w.quality})
    for r in rows:
        a, b = r.pop("start"), r.pop("end")
        r["date"] = a.strftime("%Y-%m-%d")
        r["start_display"] = f"{a:%d %b %Y, %H:%M}"
        r["end_display"] = f"{b:%H:%M}" if a.date() == b.date() else f"{b:%d %b %Y, %H:%M}"
        r["hours"] = round((b - a).total_seconds() / 3600.0, 1)
    return rows


def _period(w) -> dict:
    return {"start": w.start.strftime("%Y-%m-%d"), "end": w.end.strftime("%Y-%m-%d"),
            "maha": w.maha, "bhukti": w.bhukti, "antara": w.antara, "score": w.score,
            "primary_levels": w.primary_levels, "gate_supports": w.gate_supports,
            "group_covered": w.group_covered}


def _triggers(timeline, significators, w, tz) -> dict:
    """The days of the Sun and the hours of the Moon inside one favourable
    period. Of the Moon's, the strong ones are kept first, then the earliest;
    the totals say how many there are in all."""
    sun, moon = ktr.scan(ktr.supporting_stretches(timeline, significators, w.start, w.end), tz)
    rows = _transit_rows(moon)
    keep = sorted(range(len(rows)), key=lambda i: (rows[i]["quality"] != "strong", i))
    return {"total": len(rows), "strong_total": sum(r["quality"] == "strong" for r in rows),
            "tz_label": ktr.tz_label(tz), "sun": _transit_rows(sun),
            "windows": [rows[i] for i in sorted(keep[:TRIGGERS_PER_WINDOW])]}


chat_db.init_db()                  # idempotent; creates /opt/serenity_kp/data/serenity.db

# Which ephemeris is actually live. Swiss Ephemeris falls back to the Moshier
# analytical ephemeris SILENTLY when the .se1 data files are missing, so this
# is logged at every boot rather than assumed. A WARNING here means the data
# files in ephe/ are missing or unreadable.
# Asked in a separate thread, because that is where requests are answered and
# the ephemeris path is a per-thread setting (see kp_engine.EPHE_PATH).
with ThreadPoolExecutor(1) as _pool:
    _EPHEMERIS = _pool.submit(kp.ephemeris_in_use).result()
print(f"[startup] ephemeris: {_EPHEMERIS} (path {kp.EPHE_PATH})", flush=True)
if _EPHEMERIS != "SWIEPH":
    print("[startup] WARNING: expected SWIEPH but got "
          f"{_EPHEMERIS} -- Swiss Ephemeris data files are missing or "
          "unreadable; positions are running on the lower-precision "
          "fallback. Restore the ephe/ folder and restart.", flush=True)

# --- MEMBERS GATE -------------------------------------------------------------
# Buying word packs can be limited to people who hold a members code, set as
# SERENITY_MEMBERS_CODE in /etc/serenity.env. There is no default: without that
# setting no code is accepted and nobody can buy. The code is checked
# HERE, on the server, and never sent to the browser. A correct code sets a
# signed, HttpOnly cookie that this browser keeps (about 400 days, the most
# browsers allow); the two endpoints that start a purchase refuse without it.
#
# Changing the code (and restarting) also invalidates every cookie already issued, because
# the cookie is an HMAC keyed on the code.
#
# To open purchases to everyone at launch, empty GATED_PATHS (or delete this
# block and the middleware below).
MEMBERS_CODE = os.environ.get("SERENITY_MEMBERS_CODE", "").strip()
MEMBER_COOKIE = "srn_member"
GATED_PATHS = {"/api/chat/packs", "/api/chat/pay/order"}
# Deliberately NOT gated: /api/chat/pay/verify (finishes a payment already
# started), the Razorpay webhook (server-to-server), and invoices (past buyers).
_UNLOCK_WINDOW_S = 15 * 60
_UNLOCK_MAX_TRIES = 8
_unlock_tries: dict = {}


def _member_token() -> str:
    return hmac.new(MEMBERS_CODE.encode(), b"serenity-members-v1",
                    hashlib.sha256).hexdigest()


def _is_member(request: Request) -> bool:
    tok = request.cookies.get(MEMBER_COOKIE) or ""
    return bool(MEMBERS_CODE and tok) and hmac.compare_digest(tok, _member_token())


@app.middleware("http")
async def members_gate(request: Request, call_next):
    path = request.url.path.rstrip("/") or "/"
    if path in GATED_PATHS and not _is_member(request):
        return JSONResponse({"detail": "members_only"}, status_code=403)
    return await call_next(request)


class UnlockRequest(BaseModel):
    code: str = ""


@app.get("/api/members/status")
def members_status(request: Request):
    return {"member": _is_member(request)}


@app.post("/api/members/unlock")
def members_unlock(body: UnlockRequest, request: Request):
    ip = ratelimit.client_ip(request)
    now = time.time()
    if len(_unlock_tries) > 5000:                       # bound memory
        for k in [k for k, v in _unlock_tries.items() if not v or now - v[-1] > _UNLOCK_WINDOW_S]:
            _unlock_tries.pop(k, None)
    tries = [t for t in _unlock_tries.get(ip, []) if now - t < _UNLOCK_WINDOW_S]
    if len(tries) >= _UNLOCK_MAX_TRIES:
        raise HTTPException(status_code=429,
                            detail="Too many attempts. Please try again in a few minutes.")
    tries.append(now)
    _unlock_tries[ip] = tries
    code = (body.code or "").strip()[:64]               # case-sensitive by design
    if not MEMBERS_CODE or not hmac.compare_digest(code.encode(), MEMBERS_CODE.encode()):
        raise HTTPException(status_code=401, detail="That code is not valid.")
    _unlock_tries.pop(ip, None)
    resp = JSONResponse({"member": True})
    resp.set_cookie(MEMBER_COOKIE, _member_token(), max_age=400 * 86400, path="/",
                    httponly=True, secure=True, samesite="lax")
    return resp


app.include_router(chat_router)    # registered before the static mount below
app.include_router(pay_router)
app.include_router(invoice_router)


class BirthRequest(BaseModel):
    year: int; month: int; day: int
    hour: int = 0; minute: int = 0; second: int = 0
    gender: Optional[str] = None
    place: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    tz_offset_hours: Optional[float] = None
    events: Optional[List[str]] = None
    horizon_years: float = 90.0
    interpret: bool = True
    transit_triggers: bool = True


class MomentRequest(BaseModel):
    year: int; month: int; day: int
    hour: int = 12; minute: int = 0; second: int = 0
    place: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    tz_offset_hours: Optional[float] = None


class HoraryRequest(MomentRequest):
    number: int
    event: str
    # True: the time given is UT. A question is judged at one moment, and the
    # visitor's device may keep another time zone than the place entered.
    utc: bool = False


def _chain(ch) -> dict:
    return {"longitude": round(ch.longitude, 6), "dms": kp.fmt_dms(ch.longitude),
            "sign": ch.sign, "sign_lord": ch.sign_lord, "nakshatra": ch.nakshatra,
            "pada": ch.nak_pada, "star_lord": ch.star_lord,
            "sub_lord": ch.sub_lord, "sub_sub_lord": ch.sub_sub_lord}


def _serialize_chart(chart) -> dict:
    return {"ayanamsa": round(chart.ayanamsa, 6),
            "planets": [{"name": p.name, "house": p.house,
                         "retrograde": p.retrograde, **_chain(p.chain)}
                        for p in chart.planets],
            "cusps": [{"house": c.house, **_chain(c.chain)} for c in chart.cusps]}


def _serialize_dasha(timeline, depth=2) -> list:
    def node(n):
        d = {"lord": n.lord, "level": n.level,
             "start": n.start.strftime("%Y-%m-%d"), "end": n.end.strftime("%Y-%m-%d")}
        if n.children and n.level < depth:
            d["children"] = [node(c) for c in n.children]
        return d
    return [node(m) for m in timeline if m.level == 1]


def _serialize_rp(rp: rul.RulingPlanets) -> dict:
    return {"day_lord": rp.day_lord, "moon_sign_lord": rp.moon_sign_lord,
            "moon_star_lord": rp.moon_star_lord,
            "lagna_sign_lord": rp.lagna_sign_lord, "lagna_star_lord": rp.lagna_star_lord,
            "ordered": rp.ordered,
            "node_agents": rp.node_agents,
            "retrograde": [k for k, v in rp.retrograde_flags.items()
                           if v and k not in sig.NODES]}     # they always are


def _resolve(req) -> places.ResolvedPlace:
    birth_dt = datetime(req.year, req.month, req.day, req.hour, req.minute, req.second)
    try:
        return places.resolve_place(birth_dt, req.place, req.latitude,
                                    req.longitude, req.tz_offset_hours)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/geocode")
def geocode(q: str = "", limit: int = 6):
    """Autosuggest endpoint for the place-of-birth box. Returns candidate
    places (worldwide, village-level) for a partial query."""
    try:
        return {"results": places.search_places(q, limit=limit)}
    except Exception:
        return {"results": []}


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "serenity-kp", "version": "2.0"}


@app.get("/api/events")
def events():
    return {k: {"name": f.name, "primary": f.primary, "supporting": f.supporting,
                "negating": f.negating} for k, f in kpr.EVENT_FORMULAS.items()}


@app.post("/api/ruling")
def ruling(req: MomentRequest):
    rp_place = _resolve(req)
    jd = kp.julian_day(req.year, req.month, req.day, req.hour, req.minute,
                       req.second, rp_place.tz_offset_hours)
    rp = rul.compute_ruling_planets(jd, rp_place.latitude, rp_place.longitude,
                                    f"{req.year}-{req.month:02d}-{req.day:02d} "
                                    f"{req.hour:02d}:{req.minute:02d}")
    return {"place": rp_place.name, "ruling_planets": _serialize_rp(rp)}


@app.post("/api/horary")
def horary(req: HoraryRequest):
    if req.event not in kpr.EVENT_FORMULAS:
        raise HTTPException(status_code=400, detail=f"Unknown event '{req.event}'")
    rp_place = _resolve(req)
    when = datetime(req.year, req.month, req.day, req.hour, req.minute, req.second)
    if req.utc:
        ut, when = when, when + timedelta(hours=rp_place.tz_offset_hours)
        if req.tz_offset_hours is None:      # looked up for UT; right for the local date?
            rp_place = places.resolve_from_latlon(rp_place.latitude, rp_place.longitude,
                                                  when, rp_place.name)
            when = ut + timedelta(hours=rp_place.tz_offset_hours)
    res = kh.judge_horary(req.number, when, rp_place.tz_offset_hours,
                          rp_place.latitude, rp_place.longitude, req.event)
    pm = res["promise"]
    return {
        "number": res["number"], "place": rp_place.name,
        "moment": f"{when:%d %b %Y, %H:%M}", "tz_label": ktr.tz_label(rp_place.tz_offset_hours),
        "ascendant": {"dms": res["ascendant_dms"], "sign": res["ascendant_sign"]},
        "event": res["event"], "verdict": res["verdict"],
        "promise": {"promised": pm.promised, "strength": pm.strength, "csl": pm.csl,
                    "csl_star_lord": pm.csl_star_lord, "gatekeeper": pm.gatekeeper,
                    "primary": kpr.EVENT_FORMULAS[req.event].primary,
                    "covered": pm.group_covered, "missing": pm.group_missing,
                    "retro_block": pm.retro_block, "delayed": pm.not_before is not None,
                    "note": pm.note},
        "ruling_planets": _serialize_rp(res["ruling_planets"]),
        "ruling_significators": res["ruling_significators"],
        "windows": [{"start": w.start.strftime("%Y-%m-%d"),
                     "end": w.end.strftime("%Y-%m-%d"),
                     "maha": w.maha, "bhukti": w.bhukti, "antara": w.antara,
                     "score": w.score}
                    for w in sorted(res["windows"], key=lambda w: w.start)[:6]],
    }


def _guard(req, request):
    """Per-IP limits. `request` is None only when one of our own routes calls
    another and has already counted the visit (see _both_charts)."""
    if request is None:
        return
    ip = ratelimit.client_ip(request)
    if not ratelimit.allow(ip, "cast") or (
            req.interpret and not ratelimit.allow(ip, "reading")):
        raise HTTPException(status_code=429, detail=ratelimit.RETRY_MESSAGE)


def _time_margins(chart, lat: float, lon: float) -> dict:
    """For each cusp, the first whole second earlier and later at which its sub
    lord, on which KP's verdicts rest, is another one; 3600 if none is found
    within the hour. The engine gives the last moment before the change to half
    a second; a birth time is entered in whole seconds, so look at those."""
    def first(cusp, way, before):
        n = int(before) + 1
        while n < 3600 and kp.resolve_lords(kp._houses(
                chart.jd_ut + way * n / 86400.0, lat, lon)[cusp.house - 1]
                ).sub_lord == cusp.chain.sub_lord:
            n += 1
        return min(n, 3600)
    near = kp.cusp_margins(chart.jd_ut, lat, lon)
    return {c.house: {"earlier": first(c, -1, near[c.house][0]),
                      "later": first(c, 1, near[c.house][1])} for c in chart.cusps}


@app.post("/api/chart")
def chart(req: BirthRequest, request: Request):
    _guard(req, request)
    rp_place = _resolve(req)
    birth_dt = datetime(req.year, req.month, req.day, req.hour, req.minute, req.second)
    chart = kp.compute_chart(req.year, req.month, req.day, req.hour, req.minute,
                             req.second, rp_place.tz_offset_hours,
                             rp_place.latitude, rp_place.longitude)
    idx = sig.build_index(chart)
    moon = next(p for p in chart.planets if p.name == "Moon")
    timeline, birth_lord, elapsed = kd.build_dasha_timeline(
        birth_dt, moon.longitude, max_level=5)

    allsig = sig.all_house_significators(chart, idx)
    house_sig = {h: {"A": s.A, "B": s.B, "C": s.C, "D": s.D,
                     "through_nodes": s.through_nodes,
                     "ranked": sig.strong_significators(h, chart, idx)}
                 for h, s in allsig.items()}
    nodes_act_for = {n: [{"planet": p, "by": why} for p, why in sig.node_agency(n, chart, idx)]
                     for n in sig.NODES}
    planet_sig = {name: sorted(sig.houses_signified_by_planet(name, chart, idx))
                  for name in idx.planet_by_name}

    # Ruling Planets at birth.
    rp = rul.compute_ruling_planets(chart.jd_ut, rp_place.latitude,
                                    rp_place.longitude, "birth")

    margins = _time_margins(chart, rp_place.latitude, rp_place.longitude)

    now = (datetime.now(timezone.utc).replace(tzinfo=None)
           + timedelta(hours=rp_place.tz_offset_hours))
    keys = req.events or list(kpr.EVENT_FORMULAS.keys())
    events_out = []
    for k in keys:
        if k not in kpr.EVENT_FORMULAS:
            continue
        ra = kr.analyze_event_ranked(k, chart, idx, timeline, birth_dt,
                                     horizon_years=req.horizon_years, level=3)
        ahead, past = _periods_to_show(ra.strong, k, birth_dt, now)
        # Transit triggers for every favourable window that is displayed.
        sset = set()
        if req.transit_triggers and ahead:
            for h in set(kpr.EVENT_FORMULAS[k].group):
                for pl in sig.house_significators(h, chart, idx).ranked():
                    sset.add(pl)
        strong_out = []
        for wi, w in enumerate(ahead):
            wd = _period(w)
            if sset and wi < TRIGGER_WINDOWS_PER_EVENT:
                wd["triggers"] = _triggers(timeline, sset, w, rp_place.tz_offset_hours)
            strong_out.append(wd)
        # Kept at event level for the fallback narrative and any older client:
        # the first window's triggers, exactly as before.
        triggers = (strong_out[0].get("triggers", {}).get("windows", [])
                    if strong_out else [])
        events_out.append({
            "key": k, "name": ra.event, "promise_primary": kpr.EVENT_FORMULAS[k].primary,
            "promise": {"promised": ra.promise.promised, "strength": ra.promise.strength,
                        "csl": ra.promise.csl, "csl_star_lord": ra.promise.csl_star_lord,
                        "gatekeeper": ra.promise.gatekeeper,
                        "covered": ra.promise.group_covered, "missing": ra.promise.group_missing,
                        "negation_hit": ra.promise.negation_hit, "note": ra.promise.note},
            "strong_windows": strong_out, "past_windows": [_period(w) for w in past],
            "transit_triggers": triggers,
        })

    asc = chart.cusps[0]
    # The reading is written in plain language with no clock times at all (see
    # kp_interpret.SYSTEM_PROMPT), so it keeps the original narrow trigger view
    # and never sees the per-window detail. Only the API response carries that.
    def _slim_event(e):
        c = dict(e)
        c["transit_triggers"] = [{"date": t["date"],
                                  "moon_star_lord": t["star_lord"],
                                  "quality": t["quality"]}
                                 for t in e["transit_triggers"]]
        c["strong_windows"] = [{kk: vv for kk, vv in w.items() if kk != "triggers"}
                               for w in e["strong_windows"]]
        c.pop("past_windows")
        return c

    narrative_events = [_slim_event(e) for e in events_out]
    summary = {"birth": {"date": kp_text.birth_moment(birth_dt), "place": rp_place.name,
                         "lat": rp_place.latitude, "lon": rp_place.longitude,
                         "tz_offset": rp_place.tz_offset_hours, "gender": req.gender},
               "ascendant": {"sign": asc.chain.sign, "sub_lord": asc.chain.sub_lord},
               "moon": {"sign": moon.chain.sign, "nakshatra": moon.chain.nakshatra,
                        "star_lord": moon.chain.star_lord},
               "birth_dasha_lord": birth_lord,
               # The chapter of life the reading is asked to describe.
               "running_periods": [
                   {"level": level, "lord": p.lord, "start": p.start.strftime("%Y-%m-%d"),
                    "end": p.end.strftime("%Y-%m-%d"), "signifies_houses": planet_sig[p.lord]}
                   for level, p in zip(("mahadasha", "bhukti", "antara"),
                                       kd.find_active(timeline, now, 3))],
               "ruling_planets": rp.ordered, "events": narrative_events}

    narrative = interp.interpret(summary) if req.interpret else None

    return {"birth": summary["birth"], "ayanamsa": round(chart.ayanamsa, 6),
            "chart": _serialize_chart(chart), "dasha": _serialize_dasha(timeline, depth=2),
            "house_significators": house_sig, "planet_significators": planet_sig,
            "nodes_act_for": nodes_act_for, "time_margins": margins,
            "ruling_planets": _serialize_rp(rp), "events": events_out,
            "narrative": narrative}


@app.post("/api/vedic")
def vedic(req: BirthRequest, request: Request):
    """Vedic (Parashari) reading: D1 + whole-sign houses, planetary condition,
    yogas, graded Maha/Antar-dasha prediction with transits, and a holistic
    narrative. Separate pipeline from KP; reuses only place resolution."""
    _guard(req, request)
    rp = _resolve(req)
    out = vinterp.analyze(req.year, req.month, req.day, req.hour, req.minute,
                          req.second, rp.tz_offset_hours, rp.latitude, rp.longitude,
                          place=rp.name, gender=req.gender or "", reading=req.interpret)
    return {"system": "vedic", **out["facts"], "narrative": out["narrative"]}


# --- PDF REPORTS ---------------------------------------------------------------
# The chart data is RECOMPUTED here from the birth details through the same
# route functions the page uses, so every number in the PDF is Serenity's own
# calculation and nothing the browser sends can alter it. Only the reading text
# comes from the browser (the reading the visitor generated and is looking at).
# Each download counts as one cast against the per-IP rate limit.
class ReportRequest(BirthRequest):
    reading: Optional[str] = None
    reading_source: Optional[str] = None


def _report_inputs(req: ReportRequest):
    dump = req.model_dump if hasattr(req, "model_dump") else req.dict
    fields = dump(exclude={"reading", "reading_source"})
    fields["interpret"] = False                         # never spend tokens here
    reading = (req.reading or "").strip()[:40000] or None
    source = (req.reading_source or "").strip()[:200] or None
    return BirthRequest(**fields), reading, source


def _pdf_response(pdf: bytes, kind: str, req: BirthRequest) -> Response:
    name = f"Serenity-{kind}{'' if kind.endswith('AI') else '-Report'}-{req.year:04d}-{req.month:02d}-{req.day:02d}.pdf"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"',
                             "Cache-Control": "no-store"})


def _pdf_module():
    # Imported on first use, so a problem with the PDF libraries can never stop
    # the rest of the site from starting.
    try:
        import serenity_pdf
        return serenity_pdf
    except Exception as e:
        print(f"[report] PDF module unavailable: {e}", flush=True)
        raise HTTPException(status_code=503,
                            detail="PDF reports are unavailable just now. Please try again later.")


@app.post("/api/report/kp")
def report_kp(req: ReportRequest, request: Request):
    breq, reading, source = _report_inputs(req)
    data = chart(breq, request)
    pdf = _pdf_module().build_kp_pdf(data, reading, source)
    return _pdf_response(pdf, "KP", breq)


@app.post("/api/report/vedic")
def report_vedic(req: ReportRequest, request: Request):
    breq, reading, source = _report_inputs(req)
    data = vedic(breq, request)
    pdf = _pdf_module().build_vedic_pdf(data, reading, source)
    return _pdf_response(pdf, "Vedic", breq)


# --- CHARTS FOR THE VISITOR'S OWN AI ------------------------------------------
# Both charts and any readings in one file, with instructions for the AI, so a
# visitor can keep asking in Claude, ChatGPT, Gemini or any other assistant.
# Same rule as above: figures are recomputed here, only readings are sent in.
# Nothing is stored, and no AI is called.
class AIFileRequest(BirthRequest):
    kp_reading: Optional[str] = None
    vedic_reading: Optional[str] = None


def _both_charts(req: AIFileRequest, request: Request):
    dump = req.model_dump if hasattr(req, "model_dump") else req.dict
    fields = dump(exclude={"kp_reading", "vedic_reading"})
    fields.update(interpret=False, transit_triggers=True)
    breq = BirthRequest(**fields)
    _guard(breq, request)                               # both charts, one visit
    return (breq, chart(breq, None), vedic(breq, None),
            (req.kp_reading or "").strip()[:40000],
            (req.vedic_reading or "").strip()[:40000])


@app.post("/api/report/ai")
def report_ai(req: AIFileRequest, request: Request):
    breq, k, v, kr_text, vr_text = _both_charts(req, request)
    _pdf_module()                                       # 503 if PDFs are down
    import ai_export
    return _pdf_response(ai_export.build_pdf(k, v, kr_text, vr_text),
                         "Charts-for-AI", breq)


@app.post("/api/report/ai-text")
def report_ai_text(req: AIFileRequest, request: Request):
    _breq, k, v, kr_text, vr_text = _both_charts(req, request)
    import ai_export
    return JSONResponse({"text": ai_export.build_text(k, v, kr_text, vr_text)},
                        headers={"Cache-Control": "no-store"})


# --- PAGES --------------------------------------------------------------------
# No-store on the app page, so browsers (incl. mobile) always fetch the latest.
_NO_STORE = {"Cache-Control": "no-cache, no-store, must-revalidate",
             "Pragma": "no-cache", "Expires": "0"}


@app.api_route("/", methods=["GET", "HEAD"])        # some link checkers send HEAD
def index():
    return HTMLResponse(site_config.render(STATIC_DIR / "index.html"), headers=_NO_STORE)


# Tab icons, and the picture shown when the link is shared. Listed one by one,
# so nothing else in static/ is ever served as a raw file.
_IMAGES = {"favicon.ico": "image/x-icon",
           "apple-touch-icon.png": "image/png", "og-image.jpg": "image/jpeg"}


def _add_image(name: str, kind: str):
    @app.api_route(f"/{name}", methods=["GET", "HEAD"], include_in_schema=False)
    def image():
        return FileResponse(STATIC_DIR / name, media_type=kind,
                            headers={"Cache-Control": "public, max-age=86400"})


for _name, _kind in _IMAGES.items():
    _add_image(_name, _kind)


# For search engines: what may be visited, and the list of pages.
@app.api_route("/robots.txt", methods=["GET", "HEAD"], include_in_schema=False)
def robots():
    return Response(f"User-agent: *\nDisallow: /api/\n\nSitemap: {site_config.site_url()}/sitemap.xml\n",
                    media_type="text/plain")


@app.api_route("/sitemap.xml", methods=["GET", "HEAD"], include_in_schema=False)
def sitemap():
    pages = "".join(f"  <url><loc>{site_config.site_url()}{p}</loc></url>\n"
                    for p in ("/", "/terms", "/privacy", "/refund"))
    return Response('<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                    f"{pages}</urlset>\n", media_type="application/xml")


# Legal pages at clean URLs (Razorpay activation reviews these).
@app.get("/terms")
def terms_page():
    return HTMLResponse(site_config.render(STATIC_DIR / "terms.html"))


@app.get("/privacy")
def privacy_page():
    return HTMLResponse(site_config.render(STATIC_DIR / "privacy.html"))


@app.get("/refund")
def refund_page():
    return HTMLResponse(site_config.render(STATIC_DIR / "refund.html"))
