"""Check: full test readings with the configured AI model, quality-checked.

Produces one KP reading, one Vedic reading and one chat answer for a fixed
SAMPLE birth (not a customer), through exactly the same code the site uses,
then checks each one against the rules the prompts set: it finished, the
sections are there, the length is in range, plain text only, no jargon, no
raw dates, and no years that are not in the computed facts. The texts are
saved so a person can read them, too.

Run after check_models.py passes, BEFORE restarting:
  ssh root@YOUR-SERVER "/opt/serenity_kp/venv/bin/python3 /opt/serenity_kp/app/check_readings.py"

Options:  --out DIR    where to save the texts (default /tmp/serenity-check)
          --no-chat    skip the chat answer
Cost: three model calls. Exits non-zero on any FAIL -- do not restart then.
"""

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm_settings as cfg  # noqa: E402

cfg.load_env_file("/etc/serenity.env")

import llm_client  # noqa: E402
import main  # noqa: E402  (the site itself: same code path as a visitor)
import ratelimit  # noqa: E402
import chat_api  # noqa: E402

SAMPLE = dict(year=1990, month=8, day=15, hour=10, minute=30, second=0,
              place="New Delhi", latitude=28.6139, longitude=77.2090,
              tz_offset_hours=5.5, interpret=True)
QUESTION = "When is a good time for me to think about changing my job?"

HEADINGS = {
    "KP": ["Who You Are", "What Your Chart Supports", "The Period You Are In", "In Short"],
    "Vedic": ["Who You Are", "Your Strengths", "The Key Areas of Your Life",
              "This Phase of Your Life", "In Short"],
}
JARGON = ["cuspal", "sub lord", "sub-lord", "CSL", "significator", "star lord",
          "Vimshottari", "bhukti", "antara", "the native", "A/B/C/D"]
NGINX_TIMEOUT = 300   # proxy_read_timeout in the nginx site config

rows, fails = [], 0


def slim_like_browser(facts):
    """What the web page sends to /api/chat/start (static/index.html, slotBody):
    no transit_triggers, and each window's trigger list reduced to its counts."""
    f = dict(facts)
    f.pop("narrative", None)
    if isinstance(f.get("events"), list):
        evs = []
        for ev in f["events"]:
            c = dict(ev)
            c.pop("transit_triggers", None)
            if isinstance(c.get("strong_windows"), list):
                c["strong_windows"] = [
                    dict(w, triggers={"total": w["triggers"].get("total"),
                                      "strong_total": w["triggers"].get("strong_total")})
                    if w.get("triggers") else w for w in c["strong_windows"]]
            evs.append(c)
        f["events"] = evs
    return f


def note(level, what, detail=""):
    global fails
    fails += level == "FAIL"
    rows.append((level, what, detail))


def check_reading(name, narrative, facts, seconds, word_range):
    if not narrative or narrative.get("source") != "llm":
        note("FAIL", f"{name}: written by the AI model",
             "fell back to the built-in template: " + str((narrative or {}).get("note", "no key")))
        return ""
    text = narrative["narrative"]
    words = len(text.split())
    lo, hi = word_range
    note("OK" if lo <= words <= hi else ("FAIL" if words < lo * 0.5 else "WARN"),
         f"{name}: length", f"{words} words (prompt asks {lo}-{hi})")
    lines = [ln.strip().lower() for ln in text.splitlines() if ln.strip()]
    missing = [h for h in HEADINGS[name] if not any(ln.startswith(h.lower()) for ln in lines)]
    note("OK" if not missing else ("FAIL" if "In Short" in missing else "WARN"),
         f"{name}: all sections present", "missing: " + ", ".join(missing) if missing else "")
    last = text.rstrip()[-1:]
    note("OK" if last in '.!?"\')' else "FAIL", f"{name}: finished (not cut off)",
         "" if last in '.!?"\')' else "ends with: ..." + text.rstrip()[-40:])
    md = re.findall(r"\*\*|^#+ |`", text, flags=re.M)
    note("OK" if not md else "WARN", f"{name}: plain text, no markdown", f"found {md[:5]}" if md else "")
    nonascii = sorted({ch for ch in text if ord(ch) > 127})
    note("OK" if not nonascii else "WARN", f"{name}: plain ASCII punctuation",
         "found " + " ".join(nonascii[:10]) if nonascii else "")
    raw_dates = re.findall(r"\b(?:19|20)\d\d-\d\d-\d\d\b", text)
    note("OK" if not raw_dates else "WARN", f"{name}: dates written as periods",
         f"raw dates: {raw_dates[:3]}" if raw_dates else "")
    used = [j for j in JARGON if re.search(r"\b" + re.escape(j) + r"\b", text, re.I)]
    note("OK" if not used else "WARN", f"{name}: no astrology jargon", ", ".join(used))
    blob = json.dumps(facts, ensure_ascii=False) + llm_client.today_line()   # the date is given too
    years = sorted(set(re.findall(r"\b(?:19|20)\d\d\b", text)))
    unknown = [y for y in years if y not in blob]
    note("OK" if not unknown else "WARN", f"{name}: every year mentioned is in the facts",
         "not in facts: " + ", ".join(unknown) if unknown else f"{len(years)} years, all grounded")
    note("OK" if seconds < NGINX_TIMEOUT * 0.6 else "WARN", f"{name}: time taken",
         f"{seconds:.0f}s (site allows {NGINX_TIMEOUT}s)")
    return text


def main_check():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/serenity-check")
    ap.add_argument("--no-chat", action="store_true")
    args = ap.parse_args()

    models = {"KP": main.interp.MODEL, "Vedic": main.vinterp.MODEL, "Chat": chat_api.CHAT_MODEL}
    print("Test readings for a sample birth (15 Aug 1990, 10:30, New Delhi)")
    for role, model in models.items():
        try:
            print(f"  {role:6s} {cfg.provider_for(model):9s} {model:22s} "
                  f"thinking={llm_client.thinking_label(model)}")
        except ValueError as e:
            print(f"  {role:6s} {e}")
    print("  (each reading takes a while...)\n")

    # The site's own request handlers, with the per-IP limit lifted for this run.
    ratelimit.allow = lambda *a, **k: True
    ratelimit.client_ip = lambda request: "check_readings"
    req = main.BirthRequest(**SAMPLE)

    t = time.time()
    kp = main.chart(req, None)
    kp_text = check_reading("KP", kp.get("narrative"), kp, time.time() - t, (800, 1100))
    t = time.time()
    vd = main.vedic(req, None)
    vd_text = check_reading("Vedic", vd.get("narrative"), vd, time.time() - t, (800, 1100))

    chat_text, chat_stop = "", None
    if not args.no_chat:
        combined = {"vedic": chat_api._trim_vedic(slim_like_browser(vd)),
                    "kp": chat_api._trim_kp(slim_like_browser(kp))}
        context = ("COMPUTED CHART DATA FOR THIS PERSON, FROM TWO SYSTEMS (JSON with "
                   "'vedic' and 'kp' blocks; a null block means that system's data is "
                   "absent):\n" + json.dumps(combined, ensure_ascii=False) + "\n\n"
                   + "THE VEDIC READING THIS PERSON RECEIVED:\n" + (vd_text or "(not generated)")
                   + "\n\nTHE KP READING THIS PERSON RECEIVED:\n" + (kp_text or "(not generated)"))
        t = time.time()
        try:
            pieces = []
            for item in llm_client.stream(chat_api.SYSTEM_PROMPT, context,
                                          [{"role": "user", "content": QUESTION}],
                                          chat_api.CHAT_MODEL, chat_api.PER_ANSWER_TOKEN_CAP):
                if isinstance(item, tuple):
                    chat_stop = item[1]
                else:
                    pieces.append(item)
            chat_text = "".join(pieces).strip()
            secs = time.time() - t
            words = len(chat_text.split())
            note("OK" if chat_text else "FAIL", "Chat: answered", f"{secs:.0f}s, stop={chat_stop}")
            note("OK" if 60 <= words <= 320 else "WARN", "Chat: length",
                 f"{words} words (prompt: usually 100-250)")
            note("OK" if chat_stop != "max_tokens" else "WARN", "Chat: not cut off", "")
            md = re.findall(r"\*\*|^#+ |`", chat_text, flags=re.M)
            note("OK" if not md else "WARN", "Chat: plain text, no markdown", f"found {md[:5]}" if md else "")
        except Exception as e:
            note("FAIL", "Chat: answered", str(e))

    os.makedirs(args.out, exist_ok=True)
    for fname, text in (("kp_reading.txt", kp_text), ("vedic_reading.txt", vd_text),
                        ("chat_answer.txt", ("Q: " + QUESTION + "\n\n" + chat_text) if chat_text else "")):
        if text:
            with open(os.path.join(args.out, fname), "w", encoding="utf-8") as f:
                f.write(f"[{models['Chat' if fname.startswith('chat') else ('KP' if fname.startswith('kp') else 'Vedic')]}]\n\n{text}\n")

    print(f"{'':6s}{'check':48s} detail")
    for level, what, detail in rows:
        print(f"[{level}]{' ' * (5 - len(level))} {what:48s} {detail}")
    print(f"\nTexts saved in {args.out}/ -- read them before switching the live site.")
    if fails:
        print("FAIL -- do not restart with this model/setting.")
        sys.exit(1)
    print("PASS" + (" (with warnings -- read the texts)" if any(r[0] == "WARN" for r in rows) else "")
          + " -- safe to restart.")


if __name__ == "__main__":
    main_check()
