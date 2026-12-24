# Serenity

A web app for Vedic (Parashari) and KP (Krishnamurti Paddhati) astrology. It
calculates both charts from one birth, explains them in plain language with an
AI model of your choice, and lets people take the result to their own AI
assistant. Live at [serenitycorpus.com](https://serenitycorpus.com).

Astrology is not a scientifically validated method of prediction. This software
is for entertainment, education and study.

## What it does

**KP**
- 249 sub-lord table, Placidus cusps, Vimshottari dasha to five levels
- Four-level house significators with node agency, ruling planets, horary (1 to 249)
- For each life matter: whether the chart promises it, then the dated periods
  that support it, and inside them the days and hours when the Sun and the Moon
  pass points ruled by the period's own lords
- For each cusp, how exact the birth time must be

**Vedic**
- Whole-sign houses, dignities by degree, Parashara's list of good and bad planets
  for each lagna, combustion, Navamsa
- Yogas, Ashtakavarga, a composite strength score, graded dasha periods and transits

**Around the charts**
- South Indian chart, printable PDF reports
- Readings and chat through Gemini, Claude, OpenAI or any OpenAI-compatible
  service, chosen in the settings
- "Keep asking, in your own AI": both charts as one PDF or text, written so that
  an AI assistant can read it reliably

## How the calculations are checked

- Positions come from the Swiss Ephemeris data files, as true (geometric)
  positions with mean nodes. For a test birth, all nine bodies agreed with
  Jagannatha Hora 8.0 to within about 1.4 arcseconds.
- KP uses the Krishnamurti ayanamsa and Vedic uses Lahiri. The two engines are
  kept apart, and a check traces every call to prove it.
- The KP engine is that of the
  [kp-astrology](https://github.com/srikanthdindakurti/kp-astrology) package. It
  follows Krishnamurti's own method and reproduces examples printed in his
  Readers; the package's README lists them, with the few choices that are ours.
- The Vedic side follows the Brihat Parashara Hora Shastra. On 800 random births
  its positions, nakshatras, nine divisional charts, dasha dates, aspects and
  friendships all agreed with
  [PyJHora](https://github.com/naturalstupid/PyJHora), a package that follows
  Jagannatha Hora, once both used the same settings.
- Two readings of the Ashtakavarga table are in print. They differ in four of 56
  rows, for the Moon and Venus. Serenity uses Varahamihira's, the one in B.V.
  Raman's books; Jagannatha Hora uses the other, so a house total there can
  differ by a point or two.
- The `validate_*.py` scripts compare the engine with separately written
  reference calculations: the sub-lord table and dashas in exact fractions, the
  Placidus cusps by an independent construction, and every Vedic rule written out
  again from the texts.
- What cannot be checked this way: the scores given to periods and planets.
  They are judgement-based blends of classical factors, not classical values.

## Run it on your computer

Needs Python 3.12 or newer. On Windows, `pyswisseph` has to be compiled for these
versions, which needs the Microsoft C++ Build Tools.

```
git clone https://github.com/srikanthdindakurti/serenity
cd serenity
python -m venv venv
venv/bin/pip install -r requirements.txt        # Windows: venv\Scripts\pip
cp .env.example .env                            # Windows: copy .env.example .env
venv/bin/uvicorn main:app --app-dir app --env-file .env
```

Open http://localhost:8000. Charts and PDF reports work straight away. Written
readings need `LLM_API_KEY` in `.env`, and chat also needs the `SMTP_*` settings
for sign-in codes.

Run all tests and validators:

```
venv/bin/python tools/run_checks.py
```

`deploy/` has example systemd and nginx files for a server.

## Settings

Everything private is read from the settings file, and nothing private is in the
code. `.env.example` lists every setting. If you change this repository, install
the check that refuses to commit keys or private files:

```
cp tools/pre-commit .git/hooks/pre-commit
```

## Where things are

| Path | What |
|---|---|
| `app/kp_*.py` | KP engine. `kp_engine`, `kp_dasha`, `kp_significators`, `kp_predict`, `kp_rank`, `kp_ruling`, `kp_horary` and `kp_transit` come from the kp-astrology package: change them there, then run `tools/engine_from_package.py` |
| `app/vedic_*.py` | Vedic engine |
| `app/*_interpret.py`, `app/llm_*.py` | Readings and the AI providers |
| `app/chat_*.py` | Sign-in, chat, payments, invoices |
| `app/serenity_pdf.py`, `app/ai_export.py` | PDF reports, and the file for your own AI |
| `app/main.py`, `static/` | Web server and pages |
| `ephe/` | Swiss Ephemeris data, 1800 to 2399 |

The pages in `static/` include Terms, Privacy and Refund texts written for
serenitycorpus.com. If you run your own copy, replace them with your own.

## Licence

[GNU Affero General Public License v3](LICENSE). If you run a changed version as
a public website, you must offer its visitors the source code of that version;
set `SOURCE_URL` and the footer links to it. Credits are in [NOTICE](NOTICE).
