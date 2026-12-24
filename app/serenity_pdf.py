"""
Serenity — downloadable PDF reports (KP and Vedic).

Builds an A4 report that mirrors the web page section by section: the South
Indian rasi chart with planet degrees and aspects, every calculated table, and
the AI-generated reading when the visitor has generated one.

Design notes
------------
* The page DATA is recomputed on the server from the birth details (see the
  /api/report/* routes in main.py); only the reading text comes from the
  browser. So every number in the PDF is Serenity's own calculation.
* Typography matches the website: Cormorant Garamond for headings, Spectral
  for text. Both are SIL Open Font License fonts, embedded from ./pdf_fonts.
  If that folder is missing the report still builds with Times/Helvetica.
* The embedded fonts cover Latin text only. `_clean()` maps the few symbols
  the analysis text uses (arrows, >=, the retrograde sign) to safe forms and
  drops anything else the font cannot draw, so no character ever renders as
  an empty box.
* Print-friendly: white paper, navy ink, gold accents; no full-page fills.
"""

import io
import re
import unicodedata
from datetime import datetime, date
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape as _xml_escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable,
                                Frame, KeepTogether, PageTemplate, Paragraph,
                                Spacer, Table, TableStyle)

# ---------------------------------------------------------------------------
# Palette (print versions of the site's colours)
# ---------------------------------------------------------------------------
NAVY = colors.HexColor("#1c2147")
INK = colors.HexColor("#262a45")
DIM = colors.HexColor("#5d6386")
FAINT = colors.HexColor("#8a8fae")
GOLD = colors.HexColor("#a87b2c")
GOLD_SOFT = colors.HexColor("#d8b56f")
GOLD_WASH = colors.HexColor("#f7efdf")
RULE = colors.HexColor("#d9dbe7")
ZEBRA = colors.HexColor("#f6f7fb")
GOOD = colors.HexColor("#2f8a57")
BAD = colors.HexColor("#b4473f")
PARTIAL = colors.HexColor("#b07d12")

SIGNS = ["Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo", "Libra",
         "Scorpio", "Sagittarius", "Capricorn", "Aquarius", "Pisces"]
# South Indian layout: fixed sign boxes as (row, col) on a 4x4 grid, row 0 top.
SI_CELL = {"Pisces": (0, 0), "Aries": (0, 1), "Taurus": (0, 2), "Gemini": (0, 3),
           "Aquarius": (1, 0), "Cancer": (1, 3), "Capricorn": (2, 0), "Leo": (2, 3),
           "Sagittarius": (3, 0), "Scorpio": (3, 1), "Libra": (3, 2), "Virgo": (3, 3)}
ORDER = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]

import kp_text

try:                                    # single source of truth for drishti
    from vedic_engine import ASPECTS_AHEAD
except Exception:                       # pragma: no cover - keeps the module importable alone
    ASPECTS_AHEAD = {"Sun": [7], "Moon": [7], "Mercury": [7], "Venus": [7],
                     "Mars": [4, 7, 8], "Jupiter": [5, 7, 9], "Saturn": [3, 7, 10],
                     "Rahu": [7], "Ketu": [7]}


# ---------------------------------------------------------------------------
# Fonts
# ---------------------------------------------------------------------------
FONT_DIR = Path(__file__).parent / "pdf_fonts"
F = {"display": "Times-Bold", "display_it": "Times-Italic", "body": "Times-Roman",
     "body_light": "Times-Roman", "body_it": "Times-Italic", "body_med": "Times-Bold",
     "body_semi": "Times-Bold"}
_SUPPORTED: Optional[set] = None        # codepoints the body font can draw


def _register_fonts() -> None:
    global _SUPPORTED
    files = {"display": "CormorantGaramond-SemiBold.ttf",
             "display_it": "CormorantGaramond-MediumItalic.ttf",
             "body": "Spectral-Regular.ttf", "body_light": "Spectral-Light.ttf",
             "body_it": "Spectral-Italic.ttf", "body_med": "Spectral-Medium.ttf",
             "body_semi": "Spectral-SemiBold.ttf"}
    try:
        for key, fn in files.items():
            name = "Srn-" + fn[:-4]
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / fn)))
            F[key] = name
        # Glyph coverage straight from ReportLab's own parse of the font file.
        _SUPPORTED = set(pdfmetrics.getFont(F["body"]).face.charToGlyph.keys())
    except Exception:
        # Fonts missing: fall back to the built-in Times family. Latin-1 only.
        _SUPPORTED = set(range(0x20, 0x7F)) | set(range(0xA0, 0x100))
    if _SUPPORTED is not None:
        _SUPPORTED |= {0x0A, 0x09}


_register_fonts()

_MAP = {"→": "–", "←": "–", "⇒": "–", "➔": "–",
        "≥": ">=", "≤": "<=", "≠": "!=", "×": "x",
        "℞": "R", "✓": "", "✗": "", "★": "*", "☆": "*",
        "•": "•", "₹": "Rs."}


def _clean(text: Any) -> str:
    """Plain text safe for the embedded font. Never raises."""
    if text is None:
        return ""
    s = str(text)
    out = []
    for ch in s:
        if ch in _MAP:
            out.append(_MAP[ch])
            continue
        if _SUPPORTED is None or ord(ch) in _SUPPORTED:
            out.append(ch)
            continue
        base = unicodedata.normalize("NFKD", ch)
        base = "".join(c for c in base if _SUPPORTED and ord(c) in _SUPPORTED
                       and not unicodedata.combining(c))
        out.append(base)
    return "".join(out)


class M(str):
    """A string that is already Paragraph markup (escaped where needed).

    Table cells escape plain strings; only M values pass through as markup.
    This is what keeps a formatting tag from ever being printed as text."""


def _x(text: Any) -> str:
    """Cleaned and XML-escaped, for use inside a Paragraph."""
    return _xml_escape(_clean(text))


# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------
def _styles() -> Dict[str, ParagraphStyle]:
    s = {}
    s["body"] = ParagraphStyle("body", fontName=F["body"], fontSize=9.6, leading=14.4,
                               textColor=INK, spaceAfter=5)
    s["small"] = ParagraphStyle("small", parent=s["body"], fontSize=8.2, leading=11.6,
                                textColor=DIM, spaceAfter=3)
    s["note"] = ParagraphStyle("note", parent=s["body"], fontName=F["body_it"],
                               fontSize=8.4, leading=12, textColor=DIM, spaceAfter=6)
    s["cell"] = ParagraphStyle("cell", fontName=F["body"], fontSize=8.3, leading=10.8,
                               textColor=INK)
    s["cell_dim"] = ParagraphStyle("cell_dim", parent=s["cell"], fontSize=7.5,
                                   leading=9.8, textColor=DIM)
    s["cell_b"] = ParagraphStyle("cell_b", parent=s["cell"], fontName=F["body_semi"])
    s["th"] = ParagraphStyle("th", fontName=F["body_med"], fontSize=6.9, leading=9,
                             textColor=FAINT)
    s["sec"] = ParagraphStyle("sec", fontName=F["display"], fontSize=19, leading=23,
                              textColor=NAVY, spaceBefore=6, spaceAfter=3)
    s["sub"] = ParagraphStyle("sub", fontName=F["display"], fontSize=13.5, leading=17,
                              textColor=NAVY, spaceBefore=8, spaceAfter=3)
    s["meta"] = ParagraphStyle("meta", parent=s["body"], fontSize=9, leading=13.5,
                               textColor=DIM, spaceAfter=2)
    s["read_h"] = ParagraphStyle("read_h", fontName=F["display"], fontSize=14.5,
                                 leading=18, textColor=GOLD, spaceBefore=10, spaceAfter=4)
    s["read"] = ParagraphStyle("read", parent=s["body"], fontSize=10.4, leading=16.2,
                               spaceAfter=7)
    s["cover_k"] = ParagraphStyle("cover_k", fontName=F["body_med"], fontSize=8,
                                  leading=10, textColor=GOLD_SOFT, alignment=TA_LEFT)
    return s


ST = _styles()


def _p(text: str, style: str = "body") -> Paragraph:
    return Paragraph(text, ST[style])


def _section(num: str, title: str) -> List[Flowable]:
    return [CondPageBreak(42 * mm),
            Paragraph(f'<font name="{F["display_it"]}" color="#a87b2c">{num}</font>'
                      f'&nbsp;&nbsp;{_x(title)}', ST["sec"]),
            _Rule(GOLD_SOFT, 0.6), Spacer(1, 7)]


def _meta(pairs: List[tuple]) -> Paragraph:
    bits = [f'<font name="{F["body_semi"]}" color="#1c2147">{_x(k).replace(" ", "&nbsp;")}</font>'
            f'&nbsp;{_x(v)}'
            for k, v in pairs if v not in (None, "")]
    return Paragraph("&nbsp;&nbsp;&nbsp;&middot;&nbsp;&nbsp;&nbsp;".join(bits), ST["meta"])


class _Rule(Flowable):
    def __init__(self, color=RULE, width=0.5):
        super().__init__()
        self.color, self.lw = color, width

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, 2

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(self.lw)
        self.canv.line(0, 1, self.aw, 1)


def _table(rows: List[List[Any]], widths: List[float], header: bool = True,
           highlight_rows: Optional[List[int]] = None, zebra: bool = True,
           font_size: Optional[float] = None) -> Table:
    """Plain data table: hairline rules, faint header, optional zebra."""
    data = []
    for i, r in enumerate(rows):
        row = []
        for c in r:
            if isinstance(c, Flowable):
                row.append(c)
            else:
                st = "th" if (header and i == 0) else "cell"
                txt = c if isinstance(c, M) else _x(c)
                if header and i == 0:
                    txt = txt.upper()
                row.append(Paragraph(txt, ST[st]))
        data.append(row)
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0, hAlign="LEFT")
    cmds = [("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 3.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
            ("LINEBELOW", (0, 0), (-1, -1), 0.35, RULE)]
    if header:
        cmds += [("LINEBELOW", (0, 0), (-1, 0), 0.7, GOLD_SOFT),
                 ("BOTTOMPADDING", (0, 0), (-1, 0), 4)]
    if zebra:
        for i in range(1 if header else 0, len(data)):
            if (i - (1 if header else 0)) % 2 == 1:
                cmds.append(("BACKGROUND", (0, i), (-1, i), ZEBRA))
    for i in (highlight_rows or []):
        cmds.append(("BACKGROUND", (0, i), (-1, i), GOLD_WASH))
    t.setStyle(TableStyle(cmds))
    return t


def _b(text: Any) -> M:
    return M(f'<font name="{F["body_semi"]}">{_x(text)}</font>')


def _retro(name: str, retro: bool) -> M:
    return M(_b(name) + (' <font color="#b4473f" size="6.5">R</font>' if retro else ""))


def _tone(text: str, kind: str) -> M:
    col = {"good": "#2f8a57", "bad": "#b4473f", "mid": "#b07d12"}.get(kind, "#5d6386")
    return M(f'<font name="{F["body_semi"]}" color="{col}">{_x(text)}</font>')


# ---------------------------------------------------------------------------
# South Indian chart flowable
# ---------------------------------------------------------------------------
class SouthIndianChart(Flowable):
    """4x4 rasi chart: fixed sign boxes, gold house numbers, full planet names."""

    def __init__(self, size: float, houses: Dict[str, List[int]], lagna_sign: str,
                 lagna_dms: str, planets: List[dict], subtitle: str):
        super().__init__()
        self.size = size
        self.houses, self.lagna_sign, self.lagna_dms = houses, lagna_sign, lagna_dms
        self.planets, self.subtitle = planets, subtitle

    def wrap(self, aw, ah):
        return self.size, self.size

    def draw(self):
        c, n = self.canv, self.size
        cell = n / 4.0
        by_sign: Dict[str, List[dict]] = {s: [] for s in SIGNS}
        for p in self.planets:
            if p.get("sign") in by_sign:
                by_sign[p["sign"]].append(p)

        c.saveState()
        c.setStrokeColor(NAVY)
        c.setLineWidth(0.9)
        c.rect(0, 0, n, n)
        for sign, (r, col) in SI_CELL.items():
            x, y = col * cell, n - (r + 1) * cell
            if sign == self.lagna_sign:
                c.setFillColor(GOLD_WASH)
                c.setStrokeColor(GOLD)
                c.setLineWidth(1.1)
                c.rect(x, y, cell, cell, fill=1, stroke=1)
            else:
                c.setStrokeColor(colors.HexColor("#9aa0c2"))
                c.setLineWidth(0.45)
                c.rect(x, y, cell, cell, fill=0, stroke=1)

            pad = 3.2
            c.setFillColor(FAINT)
            c.setFont(F["body"], 6.2)
            c.drawString(x + pad, y + cell - pad - 6, _clean(sign))
            hs = self.houses.get(sign) or []
            if hs:
                c.setFillColor(GOLD)
                c.setFont(F["body_semi"], 8)
                c.drawRightString(x + cell - pad, y + cell - pad - 6.5,
                                  " · ".join(str(h) for h in hs))

            lines = []
            if sign == self.lagna_sign:
                lines.append(("LAGNA", True, False))
            for p in by_sign[sign]:
                lines.append((p["name"], False, bool(p.get("retro"))))
            if lines:
                avail = cell - 14.5
                fs = 8.0
                while fs > 5.2 and len(lines) * fs * 1.22 > avail:
                    fs -= 0.3
                yy = y + cell - 14.5 - fs
                for text, is_lag, retro in lines:
                    if is_lag:
                        c.setFillColor(GOLD)
                        c.setFont(F["body_semi"], fs * 0.82)
                        c.drawString(x + pad, yy, text)
                    else:
                        c.setFillColor(INK)
                        c.setFont(F["body"], fs)
                        c.drawString(x + pad, yy, _clean(text))
                        if retro:
                            w = pdfmetrics.stringWidth(_clean(text), F["body"], fs)
                            c.setFillColor(BAD)
                            c.setFont(F["body_semi"], fs * 0.72)
                            c.drawString(x + pad + w + 1.4, yy + fs * 0.32, "R")
                    yy -= fs * 1.22

        # Centre panel
        c.setStrokeColor(colors.HexColor("#9aa0c2"))
        c.setLineWidth(0.45)
        c.rect(cell, cell, 2 * cell, 2 * cell, fill=0, stroke=1)
        cx = n / 2.0
        c.setFillColor(NAVY)
        c.setFont(F["display"], 17)
        c.drawCentredString(cx, n / 2.0 + 9, "Rasi")
        c.setFillColor(DIM)
        c.setFont(F["body"], 7.6)
        c.drawCentredString(cx, n / 2.0 - 4, _clean(f"Lagna {self.lagna_sign} {self.lagna_dms}"))
        c.setFillColor(FAINT)
        c.setFont(F["body_it"], 7)
        c.drawCentredString(cx, n / 2.0 - 15, _clean(self.subtitle))
        c.restoreState()


def _aspected(name: str, house: Any) -> List[int]:
    try:
        h = int(house)
    except (TypeError, ValueError):
        return []
    if not 1 <= h <= 12:
        return []
    return sorted({((h - 1 + a - 1) % 12) + 1 for a in ASPECTS_AHEAD.get(name, [7])})


def _aspected_signs(name: str, sign: Any) -> List[str]:
    """The same aspects counted from sign to sign, as KP does."""
    if sign not in SIGNS:
        return []
    i = SIGNS.index(sign)
    return [SIGNS[(i + a - 1) % 12] for a in ASPECTS_AHEAD.get(name, [7])]


def _chart_block(houses, lagna_sign, lagna_dms, planets, subtitle, note,
                 aspect_signs: bool = False) -> List[Flowable]:
    size = 84 * mm
    chart = SouthIndianChart(size, houses, lagna_sign, lagna_dms, planets, subtitle)
    rows = [["Planet", "Degree", "Aspects signs" if aspect_signs else "Aspects houses"]]
    for p in planets:
        asp = (_aspected_signs(p["name"], p.get("sign")) if aspect_signs
               else _aspected(p["name"], p.get("house")))
        rows.append([_retro(p["name"], p.get("retro")), p.get("dms") or "–",
                     ", ".join(str(a) for a in asp) or "–"])
    side = _table(rows, [20 * mm, 22 * mm, 38 * mm] if aspect_signs
                  else [24 * mm, 25 * mm, 23 * mm])
    outer = Table([[chart, [side, Spacer(1, 6), _p(note, "note")]]],
                  colWidths=[size + 8 * mm, None], hAlign="LEFT")
    outer.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 0),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return [Spacer(1, 6), outer, Spacer(1, 6)]


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------
def _is_heading(block: str) -> bool:
    if "\n" in block:
        return False
    t = block.strip()
    words = t.split()
    return (0 < len(words) <= 9 and len(t) <= 70 and t[-1] not in ".!?:;,\""
            and not t.startswith(("-", "•", "*")))


def _reading_flowables(text: str, source_note: str) -> List[Flowable]:
    out: List[Flowable] = []
    text = _clean(text).replace("\r\n", "\n").replace("\r", "\n")
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    for blk in blocks:
        lines = [ln.strip() for ln in blk.split("\n") if ln.strip()]
        # A heading glued to its paragraph by a single newline.
        if len(lines) > 1 and _is_heading(lines[0]):
            out.append(CondPageBreak(30 * mm))
            out.append(Paragraph(_xml_escape(lines[0]), ST["read_h"]))
            lines = lines[1:]
            blk = "\n".join(lines)
        if _is_heading(blk):
            out.append(CondPageBreak(30 * mm))
            out.append(Paragraph(_xml_escape(blk), ST["read_h"]))
            continue
        for ln in lines if all(l.startswith(("-", "•")) for l in lines) else [" ".join(lines)]:
            out.append(Paragraph(_xml_escape(ln), ST["read"]))
    if source_note:
        out.append(Spacer(1, 4))
        out.append(_p(_x(source_note), "note"))
    return out


DISCLAIMER = ("This report is generated by Serenity from your birth details, following "
              "classical astrological method. The reading is written by an AI large language "
              "model. It is offered for entertainment and educational purposes "
              "only. AI can be inaccurate or speculative, astrology is not a scientifically "
              "validated method of prediction, and nothing here is medical, legal, psychological "
              "or financial advice. Timings describe periods when matters are more or less "
              "supported; they are tendencies, not fixed outcomes. Please do not make, delay or "
              "avoid any decision based on this report.")


def _closing(reading: Optional[str], page_label: str) -> List[Flowable]:
    out = []
    if not (reading and reading.strip()):
        out.append(_p("The personalised reading was not generated before this report was "
                      f"downloaded. Generate it on the {page_label} page at "
                      "serenitycorpus.com and download the report again to include it.", "note"))
    out += [Spacer(1, 10), KeepTogether([
        _Rule(RULE, 0.5), Spacer(1, 6),
        _p(f'<font name="{F["body_semi"]}" color="#1c2147">About this report.</font> '
           + _x(DISCLAIMER), "small")])]
    return out


# ---------------------------------------------------------------------------
# Page furniture
# ---------------------------------------------------------------------------
class _NumberedCanvas(rl_canvas.Canvas):
    """Two-pass canvas so the footer can say 'Page n of N'."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._saved = []

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved)
        for st in self._saved:
            self.__dict__.update(st)
            self.setFont(F["body"], 7.2)
            self.setFillColor(FAINT)
            self.drawRightString(A4[0] - 18 * mm, 11 * mm, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


def _decorate(title: str):
    def first(c, doc):
        c.saveState()
        w, h = A4
        band = 44 * mm
        c.setFillColor(NAVY)
        c.rect(0, h - band, w, band, fill=1, stroke=0)
        c.setFillColor(GOLD_SOFT)
        c.setFont(F["body_med"], 8.4)
        _spaced(c, 18 * mm, h - 15 * mm, "SERENITY", 3.2)
        c.setFillColor(colors.white)
        c.setFont(F["display"], 27)
        c.drawString(18 * mm, h - 27 * mm, _clean(title))
        c.setFillColor(colors.HexColor("#c9cce3"))
        c.setFont(F["body"], 8.6)
        c.drawString(18 * mm, h - 35.5 * mm, _clean(doc.serenity_subline))
        c.setStrokeColor(GOLD_SOFT)
        c.setLineWidth(1.2)
        c.line(0, h - band, w, h - band)
        _footer(c)
        c.restoreState()

    def later(c, doc):
        c.saveState()
        w, h = A4
        c.setFillColor(GOLD)
        c.setFont(F["body_med"], 7)
        _spaced(c, 18 * mm, h - 12 * mm, "SERENITY", 2.2)
        c.setFillColor(FAINT)
        c.setFont(F["body"], 7.6)
        c.drawRightString(w - 18 * mm, h - 12 * mm, _clean(title))
        c.setStrokeColor(RULE)
        c.setLineWidth(0.5)
        c.line(18 * mm, h - 14.5 * mm, w - 18 * mm, h - 14.5 * mm)
        _footer(c)
        c.restoreState()
    return first, later


def _spaced(c, x, y, text, spacing):
    for ch in text:
        c.drawString(x, y, ch)
        x += pdfmetrics.stringWidth(ch, c._fontname, c._fontsize) + spacing


def _footer(c):
    w, _h = A4
    c.setStrokeColor(RULE)
    c.setLineWidth(0.5)
    c.line(18 * mm, 15 * mm, w - 18 * mm, 15 * mm)
    c.setFillColor(FAINT)
    c.setFont(F["body"], 7.2)
    c.drawString(18 * mm, 11 * mm,
                 "serenitycorpus.com  ·  For entertainment and educational purposes only")


def _build(story: List[Flowable], title: str, subline: str) -> bytes:
    buf = io.BytesIO()
    w, h = A4
    doc = BaseDocTemplate(buf, pagesize=A4, title=_clean(title), author="Serenity",
                          subject="Astrology report", creator="serenitycorpus.com",
                          leftMargin=18 * mm, rightMargin=18 * mm,
                          topMargin=20 * mm, bottomMargin=20 * mm)
    doc.serenity_subline = subline
    first, later = _decorate(title)
    fw = w - 36 * mm
    f1 = Frame(18 * mm, 20 * mm, fw, h - 20 * mm - 52 * mm, id="first",
               leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    f2 = Frame(18 * mm, 20 * mm, fw, h - 20 * mm - 20 * mm, id="later",
               leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="First", frames=[f1], onPage=first,
                                       autoNextPageTemplate="Later"),
                          PageTemplate(id="Later", frames=[f2], onPage=later)])
    doc.build(story, canvasmaker=_NumberedCanvas)
    return buf.getvalue()


def _subline(birth: Dict[str, Any]) -> str:
    when = birth.get("date") or ""
    try:
        day, clock = when.split(" ", 1)
        when = f"{datetime.strptime(day, '%Y-%m-%d'):%d %B %Y}, {clock}"
    except Exception:
        pass
    place = birth.get("place") or ""
    gen = date.today().strftime("%d %B %Y")
    parts = [f"Born {when}" if when else "", place, f"Prepared {gen}"]
    return "   ·   ".join(p for p in parts if p)


def _birth_meta(b: Dict[str, Any]) -> Paragraph:
    tz = b.get("tz_offset")
    tzs = ""
    if tz is not None:
        try:
            tzs = f"UTC{'+' if float(tz) >= 0 else ''}{float(tz):g}"
        except Exception:
            tzs = ""
    try:
        coords = f"{float(b.get('lat')):.3f}, {float(b.get('lon')):.3f}"
    except Exception:
        coords = ""
    return _meta([("Born", b.get("date")), ("Place", b.get("place")),
                  ("Coords", f"{coords} ({tzs})" if coords else tzs),
                  ("Gender", (b.get("gender") or "").capitalize() or None)])


# ---------------------------------------------------------------------------
# KP report
# ---------------------------------------------------------------------------
def build_kp_pdf(d: Dict[str, Any], reading: Optional[str] = None,
                 reading_source: Optional[str] = None) -> bytes:
    st: List[Flowable] = []
    b = d.get("birth", {})
    ch = d.get("chart", {})
    planets = ch.get("planets", [])
    cusps = ch.get("cusps", [])
    asc = cusps[0] if cusps else {}
    moon = next((p for p in planets if p.get("name") == "Moon"), {})
    rp = d.get("ruling_planets") or {}

    # I. The Chart
    st += _section("I", "The Chart")
    st.append(_birth_meta(b))
    st.append(_meta([("Ascendant", f"{asc.get('sign', '')} · sub lord {asc.get('sub_lord', '')}"),
                     ("Moon sign", f"{moon.get('sign', '')} · {moon.get('nakshatra', '')}"
                                   + (f" pada {moon.get('pada')}" if moon.get("pada") else "")
                                   + f" · star lord {moon.get('star_lord', '')}"),
                     ("Ayanamsa", f"{float(d.get('ayanamsa', 0)):.4f}° (KP)")]))
    if rp:
        st.append(_meta([("Ruling Planets", kp_text.ruling_names(rp)),
                         ("Day lord", rp.get("day_lord")),
                         ("Retrograde RP", ", ".join(rp.get("retrograde") or []) or None)]))
    houses: Dict[str, List[int]] = {}
    for cu in cusps:
        houses.setdefault(cu.get("sign"), []).append(cu.get("house"))
    byname = {p.get("name"): p for p in planets}
    plist = [{"name": n, "sign": byname[n].get("sign"), "house": byname[n].get("house"),
              "dms": byname[n].get("dms"), "retro": byname[n].get("retrograde")}
             for n in ORDER if n in byname]
    st += _chart_block(houses, asc.get("sign"), asc.get("dms"), plist, "KP · Placidus cusps",
                       "Houses are Placidus: the gold number in each sign is the house cusp that "
                       "falls in it, so a sign can hold two cusps or none. Aspects are counted from "
                       "sign to sign: every planet aspects the 7th sign from its own; Mars also the "
                       "4th and 8th, Jupiter the 5th and 9th, Saturn the 3rd and 10th. "
                       "R marks a retrograde planet.", aspect_signs=True)

    # II. Life events & timing
    st += _section("II", "Life Events & Timing")
    st.append(_p("KP judges each matter in two stages: whether it is <i>promised</i> (the cuspal "
                 "sub lord of the primary house connects to the event's houses), then <i>when</i> "
                 "it is most supported (periods where the running dasha lords jointly signify "
                 "those houses). Shown are the next such periods from today, up to eight. Within a "
                 "favourable period, KP looks for the Sun, and then the "
                 "Moon, to pass a point whose sign, star and sub belong to the lords running at "
                 "that time, the sukshma lord included: the Sun points to the days, the Moon to the "
                 "hours. A Moon window is strong when the Sun is at such a point too. The score only "
                 "ranks the periods against each other: it is Serenity's own weighting, not part "
                 "of KP and not a probability.", "note"))
    today = date.today().isoformat()
    for e in d.get("events", []):
        p = e.get("promise", {})
        strength = p.get("strength")
        label = {"strong": "Promised", "partial": "Partly promised",
                 "weak": "Weakly promised", "denied": "Not promised"}.get(strength, strength or "")
        if not p.get("promised"):
            label, kind = "Not promised", "bad"
        else:
            kind = "good" if strength == "strong" else "mid"
        gate = {"supports": "sub-lord supports", "denies": "sub-lord vetoes"}.get(
            p.get("gatekeeper"), "sub-lord neutral")
        head = Paragraph(f'<font name="{F["display"]}" size="13.5" color="#1c2147">{_x(e.get("name"))}</font>'
                         f'&nbsp;&nbsp;&nbsp;{_tone(label, kind)}'
                         f'&nbsp;&nbsp;<font color="#8a8fae" size="8">{_x(gate)}</font>', ST["body"])
        covered = ", ".join(str(h) for h in p.get("covered", [])) or "–"
        missing = p.get("missing") or []
        csl = (f"Cuspal sub lord of house {e.get('promise_primary')} is {_b(p.get('csl'))} "
               f"(in star of {_x(p.get('csl_star_lord'))}); signifies via houses {covered}"
               + (f" (missing {', '.join(str(m) for m in missing)})" if missing else "") + ".")
        csl += _x(kp_text.birth_time_note(d, e.get("promise_primary")))
        block: List[Flowable] = [head, _p(csl, "small")]
        wins = e.get("strong_windows") or []
        if wins:
            rows = [["Favourable period", "Dasha lords", "Covers", "Triggers", "Score"]]
            for w in wins:
                t = w.get("triggers") or {}
                trig = (f"{t.get('total', 0)} ({t.get('strong_total', 0)} strong)"
                        if t else "–")
                rows.append([f"{w.get('start')} – {w.get('end')}",
                             f"{w.get('maha')} › {w.get('bhukti')} › {w.get('antara')}",
                             ", ".join(str(h) for h in w.get("group_covered", [])),
                             trig, f"{float(w.get('score', 0)) * 100:.0f}"])
            block.append(Spacer(1, 3))
            block.append(_table(rows, [42 * mm, 46 * mm, 30 * mm, 30 * mm, 14 * mm]))
            # Days and hours in the nearest current or upcoming period.
            nxt = next((w for w in wins if str(w.get("end", "")) >= today and w.get("triggers")), None)
            text = kp_text.trigger_text(nxt) if nxt else ""
            if text:
                block.append(Spacer(1, 3))
                block.append(_p(f'{_b("Trigger windows")} in the nearest favourable period '
                                f"({_x(nxt.get('start'))} – {_x(nxt.get('end'))}): {_x(text)}", "small"))
        elif p.get("promised"):
            block.append(_p("Promised, but no high-confidence window in the period scanned.", "small"))
        if e.get("past_windows"):
            block.append(Spacer(1, 3))
            block.append(_p("The last before today, to check against your life: " + _x("; ".join(
                f"{w.get('start')} – {w.get('end')} ({w.get('maha')} › {w.get('bhukti')} › {w.get('antara')})"
                for w in e["past_windows"])) + ".", "small"))
        block.append(Spacer(1, 9))
        # Keep the event's heading with its verdict line and windows table; the
        # trigger list after it may flow onto the next page.
        st.append(KeepTogether(block[:4]))
        st += block[4:]

    # III. Planetary positions
    st += _section("III", "Planetary Positions")
    rows = [["Planet", "Position", "Sign", "Nakshatra", "Star lord", "Sub", "House"]]
    for p in planets:
        rows.append([_retro(p.get("name"), p.get("retrograde")), p.get("dms"), p.get("sign"),
                     p.get("nakshatra"), p.get("star_lord"), p.get("sub_lord"), str(p.get("house"))])
    st.append(_table(rows, [24 * mm, 26 * mm, 24 * mm, 32 * mm, 22 * mm, 22 * mm, 14 * mm]))
    st.append(Spacer(1, 8))
    st.append(_p("House cusps (Placidus)", "sub"))
    rows = [["Cusp", "Position", "Sign", "Nakshatra", "Star lord", "Sub lord", "Time margin"]]
    for cu in cusps:
        m = kp_text.margin(d, cu.get("house"))
        rows.append([_b(cu.get("house")), cu.get("dms"), cu.get("sign"), cu.get("nakshatra"),
                     cu.get("star_lord"), cu.get("sub_lord"),
                     f"-{kp_text.clock(m['earlier'])} / +{kp_text.clock(m['later'])}" if m else "–"])
    st.append(_table(rows, [13 * mm, 25 * mm, 24 * mm, 33 * mm, 22 * mm, 22 * mm, 30 * mm]))
    st.append(Spacer(1, 4))
    st.append(_p("Time margin: by how much earlier or later the birth would give that cusp "
                 "another sub lord, in minutes and seconds.", "note"))

    # IV. Dasha timeline
    st += _section("IV", "Dasha Timeline")
    rows = [["Mahadasha", "From", "To", "Bhukti sub-periods"]]
    for m in d.get("dasha", []):
        subs = "; ".join(f"{c.get('lord')} ({c.get('start')} – {c.get('end')})"
                         for c in m.get("children", []) or [])
        rows.append([_b(m.get("lord")), m.get("start"), m.get("end"),
                     Paragraph(_x(subs), ST["cell_dim"])])
    st.append(_table(rows, [22 * mm, 20 * mm, 20 * mm, None]))

    # V. House significators
    st += _section("V", "House Significators")
    hs = d.get("house_significators", {})
    rows = [["House", "A – star of occupant", "B – occupant",
             "C – star of owner", "D – owner"]]
    for h in range(1, 13):
        s = hs.get(str(h)) or hs.get(h) or {}
        extra = s.get("through_nodes") or {}
        rows.append([_b(h)] + [", ".join(n + ("*" if n in extra.get(k, []) else "")
                                         for n in s.get(k, [])) or "–" for k in ("A", "B", "C", "D")])
    st.append(_table(rows, [15 * mm, 40 * mm, 34 * mm, 40 * mm, 34 * mm]))
    if d.get("nodes_act_for"):
        st.append(Spacer(1, 4))
        st.append(_p("* is there only because Rahu or Ketu acts for another planet; without these it "
                     "is the plain four-level table. " + _x(kp_text.nodes_text(d)), "note"))

    # VI. Reading
    st += _section("VI", "Reading")
    if reading and reading.strip():
        st += _reading_flowables(reading, reading_source or "")
    st += _closing(reading, "KP")

    return _build(st, "KP Astrology Report", _subline(b))


# ---------------------------------------------------------------------------
# Vedic report
# ---------------------------------------------------------------------------
def _grade_kind(g: str) -> str:
    if g in ("well-placed", "favourable"):
        return "good"
    if g in ("afflicted", "challenging"):
        return "bad"
    return "mid"


def build_vedic_pdf(d: Dict[str, Any], reading: Optional[str] = None,
                    reading_source: Optional[str] = None) -> bytes:
    st: List[Flowable] = []
    b = d.get("birth", {})
    lag = d.get("lagna", {})
    ov = d.get("overview", {})
    P = d.get("planets", {}) or {}
    moon = P.get("Moon", {})

    # I. The Chart
    st += _section("I", "The Chart")
    st.append(_birth_meta(b))
    mpada = moon.get("pada") or moon.get("nak_pada")
    st.append(_meta([("Lagna", f"{lag.get('sign', '')} {lag.get('dms', '')} · "
                               f"{lag.get('nakshatra', '')} (pada {lag.get('pada', '')})"),
                     ("Moon sign", (f"{moon.get('sign', '')} · {moon.get('nakshatra', '')}"
                                    + (f" (pada {mpada})" if mpada else "")) if moon else None),
                     ("Lagna lord", ov.get("lagna_lord")),
                     ("Ayanamsa", f"{float(d.get('ayanamsa', 0)):.4f}° (Lahiri)")]))
    st.append(_meta([("Benefics", ", ".join(ov.get("functional_benefics") or []) or "–"),
                     ("Malefics", ", ".join(ov.get("functional_malefics") or []) or "–"),
                     ("Yogakaraka", ", ".join(ov.get("yogakarakas") or []) or "–"),
                     ("Badhaka house", ov.get("badhaka_house"))]))
    li = SIGNS.index(lag.get("sign")) if lag.get("sign") in SIGNS else None
    houses = ({s: [((i - li) % 12) + 1] for i, s in enumerate(SIGNS)} if li is not None else {})
    plist = [{"name": n, "sign": P[n].get("sign"), "house": P[n].get("house"),
              "dms": P[n].get("dms"), "retro": P[n].get("retrograde")} for n in ORDER if n in P]
    st += _chart_block(houses, lag.get("sign"), lag.get("dms"), plist, "Vedic · whole-sign houses",
                       "Houses are whole sign: the gold number in each sign is its house, counted "
                       "from the lagna. Aspects (graha drishti): every planet aspects the 7th house "
                       "from itself; Mars also the 4th and 8th, Jupiter the 5th and 9th, Saturn the "
                       "3rd and 10th. R marks a retrograde planet.")

    # II. Planetary positions
    st += _section("II", "Planetary Positions")
    st.append(_p("Where each planet sits in the sidereal zodiac (Lahiri), the star it occupies, "
                 "and the house it falls in. Houses are whole sign.", "note"))
    rows = [["Planet", "Position", "Sign", "Nakshatra", "Pada", "Star lord", "House"]]
    for n in ORDER:
        c = P.get(n)
        if not c:
            continue
        rows.append([_retro(n, c.get("retrograde")), c.get("dms") or "–",
                     c.get("sign") or "–", c.get("nakshatra") or "–",
                     str(c.get("pada")) if c.get("pada") is not None else "–",
                     c.get("nakshatra_lord") or "–",
                     str(c.get("house")) if c.get("house") is not None else "–"])
    st.append(_table(rows, [24 * mm, 27 * mm, 25 * mm, 34 * mm, 14 * mm, 24 * mm, 16 * mm]))

    # III. Planetary condition
    st += _section("III", "Planetary Condition")
    st.append(_p("Each planet weighed as a whole: its sign, house, dignity, functional role for "
                 "this ascendant (Parashara's own list), overall condition, and a composite strength.",
                 "note"))
    STR = (d.get("predictions") or {}).get("strength") or {}
    rows = [["Planet", "Sign", "Ho.", "Dignity", "Functional", "Condition", "Strength"]]
    for n in ORDER:
        c = P.get(n)
        if not c:
            continue
        s = STR.get(n) or {}
        if s:
            tier = s.get("tier", "")
            sc = s.get("score")
            strength = M(_tone(tier.capitalize(), {"strong": "good", "weak": "bad"}.get(tier, "mid"))
                        + (f' <font color="#8a8fae" size="7">({"+" if (sc or 0) > 0 else ""}{sc})</font>'
                           if sc is not None else "")
                        + (' <font color="#a87b2c" size="6.5">vargottama</font>'
                           if s.get("vargottama") else ""))
        else:
            strength = "–"
        rows.append([_retro(n, c.get("retrograde")), c.get("sign"), str(c.get("house")),
                     c.get("dignity"), Paragraph(_x(", ".join(c.get("functional") or [])), ST["cell_dim"]),
                     _tone(c.get("grade") or "", _grade_kind(c.get("grade") or "")), strength])
    st.append(_table(rows, [22 * mm, 22 * mm, 10 * mm, 24 * mm, 40 * mm, 24 * mm, 32 * mm]))
    st.append(Spacer(1, 7))
    for n in ORDER:
        c = P.get(n)
        if c and c.get("summary"):
            st.append(_p(f"{_b(n)} – {_x(c.get('summary'))}", "small"))

    # IV. Ashtakavarga
    a = d.get("ashtakavarga") or {}
    summ = a.get("summary") or {}
    if summ:
        st += _section("IV", "Ashtakavarga – strength of each life area")
        if summ.get("takeaway"):
            st.append(_p(_x(summ["takeaway"]), "body"))
        rows = [["House", "Sign", "Life area", "Points", "", "Tier"]]
        for h in summ.get("houses", []):
            tier = h.get("tier", "")
            rows.append([_b(f"H{h.get('house')}"), h.get("sign"), h.get("area"), str(h.get("sav")),
                         _Bar(h.get("sav", 0), tier),
                         _tone(tier, {"strong": "good", "weak": "bad"}.get(tier, "mid"))])
        st.append(_table(rows, [14 * mm, 24 * mm, 54 * mm, 14 * mm, 40 * mm, 18 * mm]))
        if a.get("transit"):
            st.append(Spacer(1, 6))
            st.append(_p("Slow planets in transit, read through their own points", "sub"))
            for t in a["transit"]:
                tone = {"favourable": "good", "difficult": "bad"}.get(t.get("tone"), "mid")
                st.append(_p(f"{_b(t.get('planet'))} in {_b(t.get('sign'))} – your "
                             f"{_ord(t.get('house'))} house ({_x(t.get('area'))}): "
                             + _tone(f"{t.get('bindus')}/8 points, {t.get('verdict')}", tone)
                             + f' <font color="#8a8fae">({_x(t.get("pace"))})</font>', "small"))
        bav = a.get("bav_by_house") or {}
        if bav:
            st.append(Spacer(1, 6))
            st.append(_p("Full bindu grid by house", "sub"))
            rows = [["Planet"] + [f"H{i}" for i in range(1, 13)] + ["Total"]]
            for pl in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]:
                rows.append([_b(pl)] + [str(x) for x in bav.get(pl, [])]
                            + [_b((a.get("bav_totals") or {}).get(pl, ""))])
            rows.append([_b("SAV")] + [_b(x) for x in a.get("sav_by_house", [])]
                        + [_b(a.get("grand_total", ""))])
            t = _table(rows, [18 * mm] + [11.3 * mm] * 12 + [13 * mm],
                       highlight_rows=[len(rows) - 1])
            st.append(t)
            st.append(_p("Two readings of the points table are in print, differing only for the Moon "
                         "and Venus. This is Varahamihira's, as in B.V. Raman's books; Jagannatha Hora "
                         "uses the other, so a house there can differ by a point or two.", "note"))

    # V. Timing
    pr = d.get("predictions") or {}
    st += _section("V", "Timing – Dasha & Transits")
    cp = pr.get("current_period")
    if cp:
        st.append(_p(f'<font name="{F["display"]}" size="13.5" color="#1c2147">'
                     f"{_x(cp.get('maha'))} › {_x(cp.get('antar'))}</font>&nbsp;&nbsp;&nbsp;"
                     + _tone(cp.get("grade") or "", _grade_kind(cp.get("grade") or "")), "body"))
        st.append(_p(f"Ends {_x(cp.get('ends'))}. Activates houses "
                     f"{_x(', '.join(str(h) for h in cp.get('activated_houses', [])))}.", "small"))
        if cp.get("summary"):
            st.append(_p(_x(cp["summary"]), "body"))
        if cp.get("factors"):
            st.append(_p(_b("How this is judged"), "small"))
            for f in cp["factors"]:
                st.append(_p("• " + _x(f), "small"))
    fd = pr.get("full_dasha") or pr.get("timeline") or []
    if fd:
        st.append(Spacer(1, 6))
        st.append(_p("Mahadasha and Antardasha sequence", "sub"))
        rows = [["Mahadasha", "Antardasha", "From", "To", "House significations", "Tendency"]]
        hl, prev = [], None
        for r in fd:
            sig = ("; ".join(f"{s.get('house')} {s.get('label')}" for s in r.get("significations") or [])
                   or ", ".join(str(h) for h in r.get("houses") or []) or "–")
            ant = M(_x(r.get("antar")) + (' <font color="#a87b2c" size="6.5">NOW</font>'
                                        if r.get("current") else ""))
            rows.append([_b(r.get("maha")) if r.get("maha") != prev else "", ant,
                         r.get("start"), r.get("end"), Paragraph(_x(sig), ST["cell_dim"]),
                         _tone(r.get("grade") or "", _grade_kind(r.get("grade") or ""))])
            if r.get("current"):
                hl.append(len(rows) - 1)
            prev = r.get("maha")
        st.append(_table(rows, [21 * mm, 21 * mm, 19 * mm, 19 * mm, None, 23 * mm],
                         highlight_rows=hl, zebra=False))
    tr = pr.get("transits")
    if tr:
        st.append(Spacer(1, 6))
        st.append(_p("Current transits", "sub"))
        ss = (f"{_tone('Sade Sati', 'mid')} – {_x(tr.get('sade_sati_phase'))} phase"
              if tr.get("sade_sati") else f"Saturn {_ord(tr.get('saturn_from_moon'))} from the Moon")
        st.append(_p(f"{ss} · Saturn now in {_x(tr.get('saturn_sign'))}", "small"))
        st.append(_p(f"Jupiter in {_x(tr.get('jupiter_sign'))} "
                     f"({_ord(tr.get('jupiter_from_moon'))} from the Moon)", "small"))
        if tr.get("double_transit_houses"):
            st.append(_p(f"{_b('Double transit')} currently activating house(s) "
                         f"{_x(', '.join(str(h) for h in tr['double_transit_houses']))}", "small"))
        if tr.get("date"):
            st.append(_p(f"As of {_x(tr['date'])}", "note"))

    # VI. Yogas
    st += _section("VI", "Yogas")
    ys = d.get("yogas") or []
    if ys:
        for y in ys:
            st.append(KeepTogether([
                _p(f'<font name="{F["display"]}" size="12.5" color="#1c2147">{_x(y.get("name"))}</font>', "body"),
                _p(_x(y.get("rule")) + "." + (f' <font color="#8a8fae">{_x(y.get("note"))}</font>'
                                              if y.get("note") else ""), "small"),
                Spacer(1, 4)]))
    else:
        st.append(_p("No classical yogas were found formed in this chart.", "note"))

    # VII. Navamsa
    nv = d.get("navamsa_D9")
    if nv:
        st += _section("VII", "Navamsa (D9)")
        st.append(_p(f"The divisional chart of spouse, dharma, and inner strength. "
                     f"D9 lagna: {_b(nv.get('lagna_sign'))}.", "note"))
        rows = [["Planet", "D9 sign", "D9 house"]]
        for n in ORDER:
            pl = (nv.get("placements") or {}).get(n)
            if pl:
                rows.append([_b(n), pl.get("sign"), str(pl.get("house"))])
        st.append(_table(rows, [34 * mm, 40 * mm, 26 * mm]))

    # VIII. Reading
    st += _section("VIII", "Reading")
    if reading and reading.strip():
        st += _reading_flowables(reading, reading_source or "")
    st += _closing(reading, "Vedic")

    return _build(st, "Vedic Astrology Report", _subline(b))


class _Bar(Flowable):
    """Ashtakavarga points bar, scaled 0..56 with a tick at the 28 average."""

    def __init__(self, value, tier):
        super().__init__()
        try:
            self.v = max(0.0, min(56.0, float(value)))
        except Exception:
            self.v = 0.0
        self.col = {"strong": GOOD, "weak": BAD}.get(tier, PARTIAL)

    def wrap(self, aw, ah):
        self.w = aw
        return aw, 8

    def draw(self):
        c = self.canv
        c.setFillColor(ZEBRA)
        c.setStrokeColor(RULE)
        c.setLineWidth(0.3)
        c.rect(0, 1.5, self.w, 5, fill=1, stroke=1)
        c.setFillColor(self.col)
        c.rect(0, 1.5, max(1.5, self.w * self.v / 56.0), 5, fill=1, stroke=0)
        c.setStrokeColor(DIM)
        c.setDash(1, 1)
        c.line(self.w / 2, 0, self.w / 2, 8)


def _ord(n: Any) -> str:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return _x(n)
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"
