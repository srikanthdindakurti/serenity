"""
The KP pages against printed examples, and what the server makes of the engine.
Run: python3 test_kp_by_the_book.py
"""
import os, random, sys, tempfile
os.environ.setdefault("SERENITY_DB", os.path.join(tempfile.mkdtemp(), "test.db"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))

from datetime import datetime, timedelta, timezone
import kp_engine as kp
import main

PASS = FAIL = 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond: PASS += 1; print(f"  [PASS] {name}")
    else: FAIL += 1; print(f"  [FAIL] {name}  {detail}")

def horary(number, event, y, mo, d, h, mi, lat, lon, tz=5.5, **more):
    return main.horary(main.HoraryRequest(number=number, event=event, year=y, month=mo, day=d, hour=h,
                                          minute=mi, second=0, place="x", latitude=lat, longitude=lon,
                                          tz_offset_hours=tz, **more))

print("=== A. Horary, as printed ===")
# Krishnamurti, Reader III, pp. 368-372: number 145, 23 July 1970, 10:31 pm, 22-54 N 88-25 E
r = horary(145, "career_service", 1970, 7, 23, 22, 31, 22.9, 88 + 25/60)
check("145 rises at Libra 29-26-40", (r["ascendant"]["sign"], r["ascendant"]["dms"][:6]) == ("Libra", "29\u00b026\u0027"), r["ascendant"])
check("Rahu rules for Jupiter and Saturn, Ketu does not", r["ruling_planets"]["node_agents"] == {"Rahu": ["Jupiter", "Saturn"]}, r["ruling_planets"])
# Reader III, p. 492: number 206
r = horary(206, "wealth", 2026, 12, 24, 9, 0, 12.97, 77.59)
check("206 rises at Capricorn 26-06-40", (r["ascendant"]["sign"], r["ascendant"]["dms"][:6]) == ("Capricorn", "26\u00b006\u0027"), r["ascendant"])
# A. Dutta, Lecture Note, example 2: "Am I pregnant?" His answer is no.
r = horary(248, "childbirth", 2007, 4, 15, 19, 16, 17 + 25/60, 78 + 27/60)
check("248: no, because of retrograde Saturn", r["verdict"].startswith("No.") and r["promise"]["retro_block"]
      and (r["promise"]["csl"], r["promise"]["csl_star_lord"]) == ("Mercury", "Saturn"), r["verdict"])
check("248: no periods are offered", r["windows"] == [])

# The number's own degree had just risen: the other houses must still be those that go with it
for event, lord in (("childbirth", "Rahu"), ("promotion", "Mars")):
    r = horary(212, event, 2026, 12, 24, 10, 30, 12.9716, 77.5946)
    check(f"212 just after its degree rose: {event} is decided by {lord}", r["promise"]["csl"] == lord, r["promise"]["csl"])

print("\n=== B. The moment of a question ===")
a = horary(60, "marriage", 2026, 12, 24, 10, 30, 12.97, 77.59)
b = horary(60, "marriage", 2026, 12, 24, 5, 0, 12.97, 77.59, utc=True)
check("UT and the place's clock give the same chart", a == b)
c = horary(60, "marriage", 2027, 7, 1, 2, 0, 40.71, -74.01, tz=None, utc=True)
check("the place's own clock, summer time included", c["moment"] == "30 Jun 2027, 22:00" and c["tz_label"] == "UTC-04:00", (c["moment"], c["tz_label"]))

print("\n=== C. A delayed answer ===")
seen = 0
for number in range(1, 250, 3):
    r = horary(number, "wealth", 2026, 7, 5, 12, 0, 12.97, 77.59)            # Mercury is retrograde
    if r["promise"]["delayed"]:
        seen += 1
        late = r["verdict"].split("turned back on ")[1][:11]
        check(f"{number}: periods start after the delay", r["verdict"].startswith("Yes, but after a delay")
              and all(datetime.strptime(w["start"], "%Y-%m-%d") >= datetime.strptime(late, "%d %b %Y")
                      for w in r["windows"]), r["verdict"])
check("some answers were delayed", seen > 0)

print("\n=== D. Which periods are shown ===")
def chart(year):
    return main.chart(main.BirthRequest(year=year, month=8, day=15, hour=10, minute=30, place="x", latitude=28.6139,
                                        longitude=77.2090, tz_offset_hours=5.5, interpret=False), None)
now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
grown = chart(1990)
for e in grown["events"]:
    w, past = e["strong_windows"], e["past_windows"]
    if not w: continue
    check(f"{e['name']}: from today on, in order", all(x["end"] >= yesterday for x in w)
          and [x["start"] for x in w] == sorted(x["start"] for x in w) and all(x["end"] <= now for x in past))
    check(f"{e['name']}: triggers lie inside their period", all(
        x["start"] <= t["date"] <= x["end"] for x in w for t in x["triggers"]["windows"] + x["triggers"]["sun"]))
child = chart(datetime.now().year - 2)
adult = next(e for e in child["events"] if e["key"] == "wealth")["strong_windows"]
check("a child's chart: adult matters from 18", adult and all(int(x["end"][:4]) >= datetime.now().year + 16 for x in adult), adult[:2])
gone = [e for e in chart(1890)["events"] if e["strong_windows"]]
check("a chart of long ago still shows periods", len(gone) > 0)

print("\n=== E. How exact the birth time must be ===")
m = grown["time_margins"][5]
def sub5(seconds):
    t = datetime(1990, 8, 15, 10, 30) + timedelta(seconds=seconds)
    return kp.compute_chart(t.year, t.month, t.day, t.hour, t.minute, t.second, 5.5, 28.6139, 77.2090).cusps[4].chain.sub_lord
check("cusp 5 keeps its sub lord within the margin", sub5(0) == sub5(-m["earlier"] + 1) == sub5(m["later"] - 1))
check("and changes it just outside", sub5(-m["earlier"]) != sub5(0) != sub5(m["later"]))
def at(t):                                                 # each second as someone would type it
    return main._time_margins(c := kp.compute_chart(t.year, t.month, t.day, t.hour, t.minute, t.second, 5.5, 28.6139, 77.2090),
                              28.6139, 77.2090), [x.chain.sub_lord for x in c.cusps]
rnd, wrong, seen = random.Random(6), 0, 0
moments = [datetime(1990, 8, 15, 10, 29, s) for s in (0, 14, 15, 16, 17)]
moments += [datetime(rnd.randint(1930, 2030), rnd.randint(1, 12), rnd.randint(1, 28), rnd.randint(0, 23), rnd.randint(0, 59), rnd.randint(0, 59)) for _ in range(60)]
for t in moments:
    margins, subs = at(t)
    for h, m in margins.items():
        for way, n in ((-1, m["earlier"]), (1, m["later"])):
            seen += 1
            wrong += n < 1 or at(t + timedelta(seconds=way * (n - 1)))[1][h - 1] != subs[h - 1]
            wrong += n < 3600 and at(t + timedelta(seconds=way * n))[1][h - 1] == subs[h - 1]
check(f"{seen} margins: the first whole second of change, on both sides", wrong == 0, wrong)
check("10:29:15 changes after 1 second, not 0", at(moments[2])[0][5]["later"] == 1 and at(moments[3])[0][5]["earlier"] == 1)

print("\n=== F. Seconds of the birth time ===")
import chat_api, serenity_pdf
def born(second):
    return main.BirthRequest(year=1990, month=8, day=15, hour=10, minute=30, second=second, place="x", latitude=28.6139,
                             longitude=77.2090, tz_offset_hours=5.5, interpret=False)
want = kp.compute_chart(1990, 8, 15, 10, 30, 45, 5.5, 28.6139, 77.2090)
for route in (main.chart, main.vedic):
    plain, exact = route(born(0), None), route(born(45), None)
    check(f"{route.__name__}: shown only when given", (plain["birth"]["date"], exact["birth"]["date"])
          == ("1990-08-15 10:30", "1990-08-15 10:30:45"))
    check(f"{route.__name__}: in the PDF's heading too", "10:30:45" in serenity_pdf._subline(exact["birth"])
          and "10:30 " in serenity_pdf._subline(plain["birth"]))
got = main.chart(born(45), None)["chart"]["cusps"]
check("the cusps are those of the second", [c["longitude"] for c in got] == [round(c.longitude, 6) for c in want.cusps])
b = dict(year=1990, month=8, day=15, hour=10, minute=30, latitude=28.6, longitude=77.2, tz_offset_hours=5.5)
check("a discussion from before keeps its key", chat_api._birth_key({**b, "second": 0}) == chat_api._birth_key(b))
check("another second is another chart", chat_api._birth_key({**b, "second": 45}) != chat_api._birth_key(b))

print(f"\n==== RESULT: {PASS} passed, {FAIL} failed ====")
exit(1 if FAIL else 0)
