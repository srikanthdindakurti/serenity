"""Serenity - generate the JHora comparison worksheet.

    /opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/jhora_worksheet.py > worksheet.txt

Prints, for a set of fixed test births, exactly the values Serenity computes,
laid out in the order Jagannatha Hora displays them so you can read down the
column and tick each line.

Automated validation already proves Serenity agrees with exact arithmetic.
What it CANNOT prove is that Serenity and JHora share the same conventions --
ayanamsa variant, node type, house system, dasha year length, and the many
small choices each implementation makes. That is what this worksheet is for:
it finds genuine methodology differences, not arithmetic mistakes.

Charts are deliberately varied: an ordinary daytime birth, a pre-sunrise birth
(which tests the day-lord rule), a far-northern birth (where Placidus houses
distort), a leap day, and a recent date.
"""

import sys
from datetime import datetime

sys.path.insert(0, __file__.rsplit("/", 1)[0] if "/" in __file__ else ".")

import kp_engine as kp                                    # noqa: E402
import kp_significators as sig                            # noqa: E402
import kp_dasha as kd                                     # noqa: E402
import vedic_engine as v                                  # noqa: E402

# (label, Y, M, D, hh, mm, lat, lon, tz, place)
CHARTS = [
    # For a validation comparison it does not matter which town centroid is
    # "right"; what matters is that both programs are given the SAME numbers.
    ("A  ordinary daytime birth", 1990, 8, 15, 10, 30, 28.6139, 77.2090, 5.5,
     "New Delhi"),
    ("B  pre-sunrise (day-lord rule)", 1975, 11, 3, 4, 15, 28.6139, 77.2090, 5.5,
     "New Delhi"),
    ("C  evening, southern India", 2001, 7, 19, 21, 40, 13.0827, 80.2707, 5.5,
     "Chennai"),
    ("D  leap day", 1962, 2, 28, 13, 5, 19.0760, 72.8777, 5.5, "Mumbai"),
    ("E  high latitude (Placidus stress)", 1988, 6, 21, 3, 30, 55.7558, 37.6173, 3.0,
     "Moscow"),
]


def dms(lon):
    """Degrees-minutes-seconds within the sign, as JHora shows them."""
    w = lon % 30
    d = int(w); m_ = (w - d) * 60; m = int(m_); s = (m_ - m) * 60
    return f"{d:2d}-{m:02d}-{s:05.2f}"


def ay_dms(a):
    d = int(a); m_ = (a - d) * 60; m = int(m_); s = (m_ - m) * 60
    return f"{d}-{m:02d}-{s:05.2f}"


def rule(ch="-", n=78):
    return ch * n


def kp_block(label, Y, M, D, hh, mm, lat, lon, tz, place):
    birth = datetime(Y, M, D, hh, mm)
    ch = kp.compute_chart(Y, M, D, hh, mm, 0, tz, lat, lon)
    idx = sig.build_index(ch)

    print(rule("="))
    print(f"CHART {label}")
    print(f"  {D:02d}-{M:02d}-{Y}  {hh:02d}:{mm:02d}:00   TZ {tz:+.1f}   {place}")
    print(f"  lat {lat:.4f}  lon {lon:.4f}")
    print(rule("="))
    print()
    print("KP SIDE   -- set JHora: Ayanamsa = KP (Krishnamurti), Houses = Placidus,")
    print("             Node = Mean, Chart = Cuspal/KP")
    print()
    print(f"  Ayanamsa (KP)      {ay_dms(ch.ayanamsa):>16}   JHora: ______________")
    print(f"  Day lord           {kp.day_lord(ch.jd_ut, lat, lon):>16}   JHora: ______________")
    print()
    print("  PLANETS")
    print(f"  {'Planet':<9}{'Deg in sign':>12} {'Sign':<12}{'H':>2} {'R':>1} "
          f"{'Nakshatra':<18}{'Pd':>2} {'Star':<8}{'Sub':<8}{'SubSub':<8}")
    print("  " + rule("-", 76))
    for p in ch.planets:
        c = p.chain
        print(f"  {p.name:<9}{dms(p.longitude):>12} {c.sign:<12}{p.house:>2} "
              f"{'R' if p.retrograde else ' ':>1} {c.nakshatra:<18}{c.nak_pada:>2} "
              f"{c.star_lord:<8}{c.sub_lord:<8}{c.sub_sub_lord:<8}")
    print()
    print("  CUSPS")
    print(f"  {'House':<9}{'Deg in sign':>12} {'Sign':<12}{'Nakshatra':<18}{'Pd':>2} "
          f"{'Star':<8}{'Sub':<8}{'SubSub':<8}")
    print("  " + rule("-", 76))
    for cu in ch.cusps:
        c = cu.chain
        print(f"  {cu.house:<9}{dms(cu.longitude):>12} {c.sign:<12}{c.nakshatra:<18}"
              f"{c.nak_pada:>2} {c.star_lord:<8}{c.sub_lord:<8}{c.sub_sub_lord:<8}")
    print()

    moon = next(p for p in ch.planets if p.name == "Moon")
    tl, star, elapsed = kd.build_dasha_timeline(birth, moon.longitude, max_level=2)
    bal_years = (tl[0].end - tl[0].start).days / kd.DAYS_PER_YEAR
    by = int(bal_years); bm = int((bal_years - by) * 12)
    bd = int((((bal_years - by) * 12) - bm) * 30.4375)
    print("  VIMSHOTTARI DASHA   (JHora: Vimshottari, 365.25-day year)")
    print(f"  Balance at birth   {star} {by}y {bm}m {bd}d          JHora: ______________")
    print(f"  {'Mahadasha':<12}{'starts':<14}{'ends':<14}   JHora start")
    print("  " + rule("-", 60))
    for m in tl[:5]:
        print(f"  {m.lord:<12}{m.start.strftime('%d-%m-%Y'):<14}"
              f"{m.end.strftime('%d-%m-%Y'):<14}   ______________")
    print()
    print("  FOUR-FOLD SIGNIFICATORS (A strongest -> D weakest)")
    print(f"  {'H':>2}  {'A (in star of occupant)':<26}{'B (occupants)':<20}"
          f"{'C (in star of owner)':<24}{'D (owner)'}")
    print("  " + rule("-", 76))
    for h in range(1, 13):
        hs = sig.house_significators(h, ch, idx)
        print(f"  {h:>2}  {','.join(hs.A) or '-':<26}{','.join(hs.B) or '-':<20}"
              f"{','.join(hs.C) or '-':<24}{','.join(hs.D) or '-'}")
    print()


def vedic_block(label, Y, M, D, hh, mm, lat, lon, tz, place):
    vc = v.compute_vedic_chart(Y, M, D, hh, mm, 0, tz, lat, lon)
    print("VEDIC SIDE   -- set JHora: Ayanamsa = Lahiri, Houses = Whole Sign / Rasi")
    print()
    print(f"  Ayanamsa (Lahiri)  {ay_dms(vc.ayanamsa):>16}   JHora: ______________")
    print(f"  Lagna              {dms(vc.lagna_longitude):>16} {vc.lagna_sign}, "
          f"{vc.lagna_nakshatra} pada {vc.lagna_pada}")
    print(f"                     {'':>16}   JHora: ______________")
    print()
    print(f"  {'Planet':<9}{'Deg in sign':>12} {'Sign':<12}{'H':>2} {'R':>1} "
          f"{'Nakshatra':<18}{'Pd':>2} {'Star lord':<10}")
    print("  " + rule("-", 76))
    for p in vc.planets:
        print(f"  {p.name:<9}{dms(p.longitude):>12} {p.sign:<12}{p.house:>2} "
              f"{'R' if p.retrograde else ' ':>1} {getattr(p,'nakshatra',''):<18}"
              f"{getattr(p,'pada',''):>2} {getattr(p,'nakshatra_lord',''):<10}")
    print()


def main():
    print(rule("#"))
    print("SERENITY <-> JAGANNATHA HORA COMPARISON WORKSHEET")
    print(f"generated {datetime.now().strftime('%d-%m-%Y %H:%M')}")
    print(rule("#"))
    print("""
HOW TO USE THIS SHEET

1. Open JHora and set the options listed above each section. The ayanamsa
   matters most: KP charts must use the Krishnamurti ayanamsa and Vedic
   charts Lahiri. They differ by 5.8 arc-minutes, which is enough to change
   sub lords -- compare with the wrong setting and everything will look
   broken when nothing is.

2. Enter the birth data exactly as printed, including the time zone.

3. Read DOWN each column, comparing JHora's value with the printed one.
   Write JHora's value on the blank line, or tick, only where they DIFFER.
   You are hunting for disagreements, so do not copy out matches.

4. Expect small differences in the seconds of a degree. Anything under about
   1 arc-second is noise from rounding or delta-T and is not worth reporting.

5. Report anything where a NAME differs -- a different sign, nakshatra, pada,
   star lord, sub lord or sub-sub lord, a planet in a different house, or a
   dasha date off by more than a day. Those are the real findings.

6. Send back only the lines that differ. That is enough to work from.
""")
    for c in CHARTS:
        kp_block(*c)
        vedic_block(*c)
        print()


if __name__ == "__main__":
    main()
