"""Check: PDF reports can be built on this server.

Confirms that ReportLab is installed in this virtualenv, that the site fonts in
./pdf_fonts load, and that a KP and a Vedic report both build from sample data.
Nothing is sent anywhere and no AI reading is generated.

Run (before restarting the service):
  ssh root@YOUR-SERVER "/opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/check_pdf.py"

Exits non-zero on any failure.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILS = []


def check(cond, msg):
    print(("  [OK]   " if cond else "  [FAIL] ") + msg)
    if not cond:
        FAILS.append(msg)


print("PDF reports")
try:
    import reportlab
    check(True, f"ReportLab {reportlab.Version} installed")
except Exception as e:
    check(False, f"ReportLab missing ({e}) -- run: /opt/serenity_kp/venv/bin/pip install reportlab")
    sys.exit(1)

import serenity_pdf as sp

check(sp.FONT_DIR.is_dir(), f"font folder present at {sp.FONT_DIR}")
check(sp.F["body"].startswith("Srn-") and sp.F["display"].startswith("Srn-"),
      f"site fonts loaded (body {sp.F['body']}, headings {sp.F['display']})")
check(sp._SUPPORTED is not None and 0x2013 in sp._SUPPORTED and 0xB0 in sp._SUPPORTED,
      "font covers the dash and degree sign used in tables")

planets = [{"name": n, "sign": "Aries", "house": 10, "dms": "10°00'00.0\"",
            "nakshatra": "Ashwini", "star_lord": "Ketu", "sub_lord": "Saturn",
            "retrograde": n in ("Rahu", "Ketu"), "pada": 4} for n in sp.ORDER]
kp = {"birth": {"date": "1990-08-15 10:30", "place": "New Delhi", "lat": 28.6139,
                "lon": 77.2090, "tz_offset": 5.5},
      "ayanamsa": 23.6, "ruling_planets": {"ordered": ["Mercury"], "day_lord": "Mercury"},
      "chart": {"planets": planets,
                "cusps": [{"house": i + 1, "sign": sp.SIGNS[(i + 2) % 12], "dms": "10°00'",
                           "nakshatra": "Ardra", "star_lord": "Rahu", "sub_lord": "Ketu"}
                          for i in range(12)]},
      "dasha": [], "house_significators": {}, "events": []}
vd = {"birth": kp["birth"], "ayanamsa": 23.7,
      "lagna": {"sign": "Gemini", "dms": "10°00'", "nakshatra": "Punarvasu", "pada": 1},
      "overview": {"lagna_lord": "Mercury"},
      "planets": {p["name"]: dict(p, nakshatra_lord="Ketu", dignity="friend", grade="mixed",
                                  functional=["benefic"], summary="Sample.") for p in planets}}
reading = "Who You Are\n\nA short sample reading, used only to test the layout."

for name, fn, data in (("KP", sp.build_kp_pdf, kp), ("Vedic", sp.build_vedic_pdf, vd)):
    try:
        pdf = fn(data, reading, "sample")
        ok = pdf[:5] == b"%PDF-" and len(pdf) > 5000
        out = f"/tmp/serenity_check_{name.lower()}.pdf"
        with open(out, "wb") as f:
            f.write(pdf)
        check(ok, f"{name} report builds ({len(pdf) // 1024} KB, sample at {out})")
    except Exception as e:
        check(False, f"{name} report failed: {e!r}")

print()
if FAILS:
    print(f"FAIL -- {len(FAILS)} problem(s). Do not restart until fixed.")
    sys.exit(1)
print("PASS -- PDF reports are ready.")
