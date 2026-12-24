"""
Serenity - both charts in one file, for the visitor's own AI assistant.

After the free questions on the site, people keep asking in Claude, ChatGPT,
Gemini or any other assistant. This builds what they take with them:

    build_text(kp, vedic, kp_reading, vedic_reading) -> plain text ("Copy as text")
    build_pdf(...same...)                            -> the same content as a PDF

Design notes
------------
* One list of blocks (_blocks) feeds both outputs, so the PDF and the copied
  text always say the same thing.
* Assistants read a PDF by extracting its text, and tables come out of that
  scrambled. So every fact here is a full line that makes sense on its own
  ("Sun: 28... Cancer, house 10, ..."), never a table cell. The two reports
  made for people to read (serenity_pdf.py) keep their tables.
* KP and Vedic figures are listed in separate sections, each naming its own
  ayanamsa and house system, and are never merged.
* The text is kept compact: free plans of some assistants read only a limited
  amount. Moon trigger windows are therefore listed only for periods that are
  running or start within TRIGGER_HORIZON_DAYS.
* Nothing is stored and no AI is called here.
"""

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Tuple

import kp_text

ORDER = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
TRIGGER_HORIZON_DAYS = 730

# What the visitor sends first. index.html shows the same sentence.
STARTER = ("This is my birth chart file from Serenity. Please read all of it, follow the "
           "instructions in section 1, and then ask me what I would like to know.")

INSTRUCTIONS = [
    "The person sharing this file wants to talk about their own birth chart with you. Act as "
    "a thoughtful, plain-speaking astrologer who answers from this file.",
    "Every figure below was calculated by Serenity (serenitycorpus.com) with the Swiss "
    "Ephemeris. Use only these figures. Do not recalculate, correct or add any planet "
    "position, house, period, date, score or yoga, even if you believe you can. If "
    "something is not in this file, say so plainly.",
    "The file holds two separate systems for the same birth: Vedic (Parashari) in section 3 "
    "and KP (Krishnamurti Paddhati) in section 4. They use different ayanamsas and house "
    "systems, so the same planet can sit in different houses, and period dates can differ by "
    "some weeks. That is expected. It is not an error, so do not mix the two sets of figures.",
    "Use the Vedic section mainly for who the person is: temperament, strengths, life areas and "
    "the broad seasons of life. Use the KP section mainly for whether and when a specific "
    "matter is supported. Where both point the same way, say so.",
    "For timing, first check today's date, then use the dated periods in this file. Describe "
    "them as seasons of support, not as fixed events, and never invent an exact date.",
    "Write in simple everyday words and lead with what a thing means for the person's life. "
    "If you use an astrology term, explain it. Keep answers short unless asked for depth.",
    "Be kind and never fatalistic: charts show tendencies, not fate. Do not predict death, "
    "serious illness, accidents or harm. Do not give medical, legal or financial directives. "
    "If the person seems to be in real distress, set the astrology aside and encourage them "
    "to talk to someone they trust or a professional.",
    "This file is about one person. For anyone else's chart, a separate file is needed.",
    "Astrology is offered here for entertainment and educational purposes only.",
]

Block = Tuple[str, str]          # (kind, text); kind: h1 | h2 | p | li | read_h | read


def _s(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def _join(items, empty: str = "none") -> str:
    out = ", ".join(_s(i) for i in (items or []))
    return out or empty


def _birth_blocks(kp: Dict[str, Any], today: date) -> List[Block]:
    b = kp.get("birth") or {}
    tz = b.get("tz_offset")
    out = [("h1", "2. Birth details"),
           ("li", f"Born: {_s(b.get('date'))} (local time, 24-hour clock)")]
    if _s(b.get("place")):
        out.append(("li", f"Place: {_s(b.get('place'))}"))
    if b.get("lat") is not None and b.get("lon") is not None:
        out.append(("li", f"Coordinates: {float(b['lat']):.4f}, {float(b['lon']):.4f}"))
    if tz is not None:
        out.append(("li", f"Time zone: UTC{float(tz):+g}"))
    if _s(b.get("gender")):
        out.append(("li", f"Gender: {_s(b.get('gender'))}"))
    out.append(("li", f"This file was prepared on {today.day} {today:%B %Y}. All dates below are "
                      "written year-month-day."))
    return out


# ---------------------------------------------------------------------------
# Vedic
# ---------------------------------------------------------------------------
def _vedic_blocks(d: Dict[str, Any]) -> List[Block]:
    lag, ov = d.get("lagna") or {}, d.get("overview") or {}
    P, pr = d.get("planets") or {}, d.get("predictions") or {}
    strength = pr.get("strength") or {}
    out: List[Block] = [
        ("h1", "3. Vedic chart (Parashari)"),
        ("p", f"Lahiri ayanamsa {float(d.get('ayanamsa', 0)):.4f} degrees. Houses are whole sign, "
              "counted from the lagna (ascendant)."),
        ("h2", "Lagna and planet roles"),
        ("li", f"Lagna: {_s(lag.get('dms'))} {_s(lag.get('sign'))}, {_s(lag.get('nakshatra'))} "
               f"nakshatra, pada {_s(lag.get('pada'))}"),
        ("li", f"Lagna lord: {_s(ov.get('lagna_lord'))}, placed in {_s(ov.get('lagna_lord_condition'))}"),
        ("li", f"Functional benefics: {_join(ov.get('functional_benefics'))}"),
        ("li", f"Functional malefics: {_join(ov.get('functional_malefics'))}"),
        ("li", f"Yogakaraka: {_join(ov.get('yogakarakas'))}"),
        ("li", f"Badhaka house: {_s(ov.get('badhaka_house'))}"),
        ("h2", "Planets"),
    ]
    for n in ORDER:
        c = P.get(n)
        if not c:
            continue
        bits = [f"{_s(c.get('dms'))} {_s(c.get('sign'))}", f"house {_s(c.get('house'))}",
                f"{_s(c.get('nakshatra'))} nakshatra pada {_s(c.get('pada'))} "
                f"(star lord {_s(c.get('nakshatra_lord'))})"]
        if c.get("retrograde"):
            bits.append("retrograde")
        if c.get("combust"):
            bits.append("combust")
        bits.append(f"dignity {_s(c.get('dignity'))}")
        bits.append(f"role {_join(c.get('functional'))}")
        bits.append(f"condition {_s(c.get('grade'))}")
        st = strength.get(n) or {}
        if st:
            bits.append(f"strength {_s(st.get('tier'))} (score {_s(st.get('score'))})"
                        + (", vargottama" if st.get("vargottama") else ""))
        if c.get("conjunct"):
            bits.append(f"together with {_join(c.get('conjunct'))}")
        if c.get("aspected_by"):
            bits.append(f"aspected by {_join(c.get('aspected_by'))}")
        out.append(("li", f"{n}: " + "; ".join(bits)))

    nv = d.get("navamsa_D9") or {}
    if nv:
        out += [("h2", "Navamsa (D9)"),
                ("li", f"D9 lagna: {_s(nv.get('lagna_sign'))}"),
                ("li", "D9 placements: " + "; ".join(
                    f"{n} in {_s(p.get('sign'))} (house {_s(p.get('house'))})"
                    for n in ORDER for p in [(nv.get("placements") or {}).get(n)] if p))]

    av = d.get("ashtakavarga") or {}
    summ = av.get("summary") or {}
    if summ:
        out += [("h2", "Ashtakavarga (support of each life area, in points)"),
                ("p", f"Total {_s(av.get('grand_total'))}; the average house has "
                      f"{_s(summ.get('average'))} points. The table is Varahamihira's, as printed by "
                      "B.V. Raman; Jagannatha Hora uses another reading for the Moon and Venus.")]
        for h in summ.get("houses") or []:
            out.append(("li", f"House {_s(h.get('house'))} ({_s(h.get('sign'))}), {_s(h.get('area'))}: "
                              f"{_s(h.get('sav'))} points, {_s(h.get('tier'))}"))
        bav = av.get("bav_by_house") or {}
        for n in ORDER[:7]:
            if bav.get(n):
                out.append(("li", f"{n}'s own points, house 1 to 12: {_join(bav[n])}"))

    out.append(("h2", "Yogas found in this chart"))
    for y in d.get("yogas") or []:
        note = _s(y.get("note")).rstrip(".")
        out.append(("li", f"{_s(y.get('name'))}: {_s(y.get('rule')).rstrip('.')}."
                          + (f" {note}." if note else "")))
    if not d.get("yogas"):
        out.append(("li", "None of the classical yogas checked are formed."))

    cp = pr.get("current_period")
    if cp:
        out += [("h2", "Period running when this file was prepared"),
                ("li", f"{_s(cp.get('maha'))} mahadasha, {_s(cp.get('antar'))} antardasha, until "
                       f"{_s(cp.get('ends'))}. Tendency: {_s(cp.get('grade'))}. Houses brought "
                       f"forward: {_join(cp.get('activated_houses'))}")]
        if cp.get("factors"):
            out.append(("li", "How that was judged: " + "; ".join(_s(f) for f in cp["factors"])))
    tr = pr.get("transits") or {}
    if tr:
        out.append(("h2", f"Slow transits on {_s(tr.get('date'))}"))
        out.append(("li", f"Saturn in {_s(tr.get('saturn_sign'))}, house {_s(tr.get('saturn_from_moon'))} "
                          "counted from the Moon"
                          + (f"; Sade Sati, {_s(tr.get('sade_sati_phase'))} phase"
                             if tr.get("sade_sati") else "; not Sade Sati")))
        out.append(("li", f"Jupiter in {_s(tr.get('jupiter_sign'))}, house "
                          f"{_s(tr.get('jupiter_from_moon'))} counted from the Moon"))
        if tr.get("double_transit_houses"):
            out.append(("li", "Houses (from the lagna) touched by both Jupiter and Saturn: "
                              + _join(tr["double_transit_houses"])))
        for t in av.get("transit") or []:
            out.append(("li", f"{_s(t.get('planet'))} is passing through house {_s(t.get('house'))} from "
                              f"the lagna ({_s(t.get('area'))}) with {_s(t.get('bindus'))} of 8 points: "
                              f"{_s(t.get('verdict'))}"))

    fd = pr.get("full_dasha") or []
    if fd:
        out += [("h2", "Vimshottari periods (Vedic)"),
                ("p", "Mahadasha, then its antardashas with start, end, tendency and the houses each "
                      "brings forward.")]
        out += _grouped(fd, "maha", lambda r: (
            f"{_s(r.get('antar'))} {_s(r.get('start'))} to {_s(r.get('end'))} "
            f"{_s(r.get('grade'))} (houses {_join(r.get('houses'))})"))
    return out


def _grouped(rows, key, fmt) -> List[Block]:
    """One line per run of rows sharing the same mahadasha lord."""
    out, cur, items = [], None, []
    for r in rows:
        if r.get(key) != cur and items:
            out.append(("li", f"{cur} mahadasha: " + "; ".join(items)))
            items = []
        cur = r.get(key)
        items.append(fmt(r))
    if items:
        out.append(("li", f"{cur} mahadasha: " + "; ".join(items)))
    return out


# ---------------------------------------------------------------------------
# KP
# ---------------------------------------------------------------------------
_VERDICT = {"strong": "promised", "partial": "partly promised",
            "weak": "weakly promised", "denied": "not promised"}
_GATE = {"supports": "supports it", "denies": "goes against it"}


def _window(w) -> str:
    return (f"{_s(w.get('start'))} to {_s(w.get('end'))} ({_s(w.get('maha'))} > {_s(w.get('bhukti'))} > "
            f"{_s(w.get('antara'))}, covers houses {_join(w.get('group_covered'))}, "
            f"score {float(w.get('score', 0)) * 100:.0f})")


def _event_blocks(d: Dict[str, Any], e: Dict[str, Any], today: date) -> List[Block]:
    p = e.get("promise") or {}
    verdict = _VERDICT.get(p.get("strength"), _s(p.get("strength"))) if p.get("promised") else "not promised"
    line = (f"{_s(e.get('name'))}: {verdict}. Cuspal sub lord of house {_s(e.get('promise_primary'))} is "
            f"{_s(p.get('csl'))}, in the star of {_s(p.get('csl_star_lord'))}; of the houses for this "
            f"matter it covers {_join(p.get('covered'))}")
    if p.get("missing"):
        line += f" and misses {_join(p.get('missing'))}"
    line += f"; its own sub lord {_GATE.get(p.get('gatekeeper'), 'is neutral')}."
    if p.get("negation_hit"):
        line += f" Houses working against it: {_join(p.get('negation_hit'))}."
    line += kp_text.birth_time_note(d, e.get("promise_primary"))
    out: List[Block] = [("li", line)]
    iso, soon = today.isoformat(), (today + timedelta(days=TRIGGER_HORIZON_DAYS)).isoformat()
    wins = sorted(e.get("strong_windows") or [], key=lambda w: _s(w.get("start")))
    ahead = [w for w in wins if _s(w.get("end")) >= iso]
    past = [w for w in wins if _s(w.get("end")) < iso] + (e.get("past_windows") or [])
    if ahead:
        out.append(("li", f"{_s(e.get('name'))}, favourable periods now or ahead: "
                          + "; ".join(_window(w) for w in ahead)))
    if past:
        out.append(("li", f"{_s(e.get('name'))}, favourable periods before today: "
                          + "; ".join(_window(w) for w in past)))
    if not wins and p.get("promised"):
        out.append(("li", f"{_s(e.get('name'))}: no high-confidence period was found in the years scanned."))
    nxt = next((w for w in ahead if _s(w.get("start")) <= soon and w.get("triggers")), None)
    if nxt:
        text = kp_text.trigger_text(nxt, most=20)
        if text:
            out.append(("li", f"{_s(e.get('name'))}, trigger windows inside "
                              f"{_s(nxt.get('start'))} to {_s(nxt.get('end'))}: {text}"))
    return out


def _kp_blocks(d: Dict[str, Any], today: date) -> List[Block]:
    ch = d.get("chart") or {}
    rp = d.get("ruling_planets") or {}
    out: List[Block] = [
        ("h1", "4. KP chart (Krishnamurti Paddhati)"),
        ("p", f"Krishnamurti ayanamsa {float(d.get('ayanamsa', 0)):.4f} degrees. Houses are Placidus."),
        ("h2", "Planets"),
    ]

    def chain(c):
        return (f"{_s(c.get('dms'))} {_s(c.get('sign'))}, sign lord {_s(c.get('sign_lord'))}, "
                f"{_s(c.get('nakshatra'))} nakshatra pada {_s(c.get('pada'))}, star lord "
                f"{_s(c.get('star_lord'))}, sub lord {_s(c.get('sub_lord'))}, sub-sub lord "
                f"{_s(c.get('sub_sub_lord'))}")
    psig = d.get("planet_significators") or {}
    byname = {p.get("name"): p for p in ch.get("planets") or []}
    for n in ORDER:
        p = byname.get(n)
        if p:
            out.append(("li", f"{n}: {chain(p)}; house {_s(p.get('house'))}"
                              + ("; retrograde" if p.get("retrograde") else "")
                              + f"; signifies houses {_join(psig.get(n))}"))
    out.append(("h2", "House cusps"))
    for c in ch.get("cusps") or []:
        m = kp_text.margin(d, c.get("house"))
        out.append(("li", f"Cusp {_s(c.get('house'))}: {chain(c)}"
                          + (f"; the sub lord changes if the birth was {kp_text.clock(m['earlier'])} earlier "
                             f"or {kp_text.clock(m['later'])} later (minutes:seconds)" if m else "")))
    out += [("h2", "House significators"),
            ("p", "A: planets in the star of an occupant. B: occupants. C: planets in the star of the "
                  "owner. D: the owner. A is the strongest level, D the weakest.")]
    hs = d.get("house_significators") or {}
    for h in range(1, 13):
        s = hs.get(str(h)) or hs.get(h) or {}
        extra = s.get("through_nodes") or {}
        out.append(("li", f"House {h}: " + "; ".join(
            f"{k} " + _join([n + ("*" if n in extra.get(k, []) else "") for n in s.get(k) or []])
            for k in "ABCD")))
    if d.get("nodes_act_for"):
        out.append(("p", "* is there only because Rahu or Ketu acts for another planet. " + kp_text.nodes_text(d)))
    if rp:
        out += [("h2", "Ruling planets at birth"),
                ("li", f"Strongest first: {kp_text.ruling_names(rp)}. Day lord {_s(rp.get('day_lord'))}. "
                       f"Retrograde among them: {_join(rp.get('retrograde'))}")]
    out += [("h2", "Life matters: is it promised, and when"),
            ("p", "KP judges each matter in two steps: whether the chart promises it, then the periods "
                  "in which the running dasha lords support it together. Periods are shown as "
                  "mahadasha > bhukti > antara. Listed for each matter are the next favourable periods "
                  "from the day this file was made, up to eight, and the last three before it. A year "
                  "without a listed period is not a bad or blocked time. The score only ranks "
                  "the periods against each other: it is Serenity's own weighting, not part of KP and "
                  "not a probability. Trigger windows are when the Sun, and then the Moon, passes a "
                  "point whose sign, star and sub belong to the lords running at that time (maha to "
                  "sukshma): the Sun points to the days, the Moon to the hours.")]
    for e in d.get("events") or []:
        out += _event_blocks(d, e, today)
    if d.get("dasha"):
        out += [("h2", "Vimshottari periods (KP)")]
        for m in d["dasha"]:
            subs = "; ".join(f"{_s(c.get('lord'))} {_s(c.get('start'))} to {_s(c.get('end'))}"
                             for c in m.get("children") or [])
            out.append(("li", f"{_s(m.get('lord'))} mahadasha, {_s(m.get('start'))} to {_s(m.get('end'))}. "
                              f"Bhuktis: {subs or 'not listed'}"))
    return out


# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------
def _reading_blocks(kp_reading: str, vedic_reading: str) -> List[Block]:
    given = [(t, r.strip()) for t, r in (("Vedic reading", vedic_reading or ""),
                                         ("KP reading", kp_reading or "")) if r.strip()]
    if not given:
        return []
    out: List[Block] = [
        ("h1", "5. The reading this person received on Serenity"),
        ("p", "Written by an AI model from the figures above. If a sentence here and a figure above "
              "ever disagree, the figure is right.")]
    for title, text in given:
        out.append(("h2", title))
        for para in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
            for ln in para.split("\n"):
                if ln.strip():
                    out.append(("read", _s(ln)))
    return out


def _blocks(kp, vedic, kp_reading, vedic_reading) -> List[Block]:
    today = date.today()
    out: List[Block] = [("h1", "1. Instructions for the AI assistant")]
    out += [("li", t) for t in INSTRUCTIONS]
    out += _birth_blocks(kp, today)
    out += _vedic_blocks(vedic)
    out += _kp_blocks(kp, today)
    out += _reading_blocks(kp_reading, vedic_reading)
    out.append(("p", "End of file."))
    return out


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------
def build_text(kp: Dict[str, Any], vedic: Dict[str, Any],
               kp_reading: str = "", vedic_reading: str = "") -> str:
    lines = [STARTER, "", "SERENITY BIRTH CHART FILE"]
    for kind, text in _blocks(kp, vedic, kp_reading, vedic_reading):
        if kind == "h1":
            lines += ["", "", text.upper()]
        elif kind == "h2":
            lines += ["", text]
        elif kind == "li":
            lines.append("- " + text)
        elif kind == "read":
            lines += ["", text]
        else:
            lines.append(text)
    return "\n".join(lines).strip() + "\n"


def build_pdf(kp: Dict[str, Any], vedic: Dict[str, Any],
              kp_reading: str = "", vedic_reading: str = "") -> bytes:
    import serenity_pdf as sp            # fonts, styles and page furniture
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import CondPageBreak, Paragraph, Spacer

    li = ParagraphStyle("ai_li", parent=sp.ST["body"], fontSize=8.8, leading=12.6,
                        leftIndent=9, bulletIndent=0, spaceAfter=3)
    body = ParagraphStyle("ai_p", parent=sp.ST["body"], fontSize=9, leading=13, textColor=sp.DIM)
    st = [Paragraph(f'<font name="{sp.F["body_semi"]}" color="#1c2147">For you:</font> attach this file '
                    "to a new chat in Claude, ChatGPT, Gemini or any AI assistant you use, and send "
                    f"this message with it:", sp.ST["body"]),
          Paragraph(sp._x(STARTER), sp.ST["read"]),
          Paragraph("Serenity does not see what you ask there. That company's own privacy policy "
                    "applies. This file contains your birth date, time and place.", sp.ST["note"]),
          Spacer(1, 4)]
    for kind, text in _blocks(kp, vedic, kp_reading, vedic_reading):
        t = sp._x(text)
        if kind == "h1":
            st += sp._section(*text.split(". ", 1))
        elif kind == "h2":
            st += [CondPageBreak(24 * mm), Paragraph(t, sp.ST["sub"])]
        elif kind == "li":
            st.append(Paragraph(t, li, bulletText="-"))
        elif kind == "read":
            head = sp._is_heading(text)
            if head:
                st.append(CondPageBreak(30 * mm))
            st.append(Paragraph(t, sp.ST["read_h" if head else "read"]))
        else:
            st.append(Paragraph(t, body))
    return sp._build(st, "Your Charts, for Your AI", sp._subline(kp.get("birth") or {}))
