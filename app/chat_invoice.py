"""
Serenity chat - GST invoices for word-pack payments.

Every credited payment gets exactly one invoice row, numbered from a
gap-free, financial-year-scoped sequence. The PDF is rendered on demand
from the stored row (nothing to lose, nothing to keep in sync); the row
itself is immutable once written.

Two series, decided automatically by the Razorpay key that created the
order:
  - live keys (rzp_live_...)  -> SRN/26-27/000001  (the real tax series)
  - test keys (rzp_test_...)  -> TST/26-27/000001  (watermarked
                                 "TEST MODE - NOT A TAX INVOICE")
So the whole pipeline can be exercised in test mode today without ever
consuming a real invoice number; the SRN sequence starts by itself with
the first live-key payment after KYC.

Endpoints (under /api/chat, session-cookie auth like the rest of chat):
  GET /invoices                 -> the signed-in user's paid orders with
                                   their invoice numbers / availability
  GET /invoice/{order_id}.pdf   -> the invoice PDF, owner-only; created
                                   lazily if the row is somehow missing

Pricing is GST-INCLUSIVE: the customer price
never changes; the taxable value is carved out of it at 18%.
Place of supply = what the buyer declares at checkout:
  the seller's own state               -> CGST 9% + SGST 9%
  every other Indian state              -> IGST 18%
  outside India (code 96)               -> zero-rated EXPORT of services
                                           under LUT: no GST is carved out,
                                           the full price is the taxable
                                           value, and the invoice carries
                                           the mandatory LUT endorsement.

Not tax advice: check the treatment, the SAC code and the invoice format with a
chartered accountant before using this for real sales.
"""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

import chat_db
import site_config
from chat_api import _user   # session -> user (shared with the chat router)

router = APIRouter(prefix="/api/chat")

# ---- the seller: from the settings file (see site_config.py); snapshot onto
#      every invoice so old invoices survive any later change ----
SAC = "998439"                 # service code for the word packs; confirm with a CA
SELLER = site_config.seller()  # {} when not set: no sales, no invoices

GST_RATE_PCT = 18              # prices are inclusive of this

SERIES_LIVE = "SRN"
SERIES_TEST = "TST"

# The GST scheme's own code for a recipient outside India. Never offered in
# the state dropdown; the India / Outside-India toggle sets it.
FOREIGN = "96"

EXPORT_ENDORSEMENT = ("SUPPLY MEANT FOR EXPORT UNDER LUT WITHOUT PAYMENT "
                      "OF INTEGRATED TAX")

# GST state codes (current list; 25 and 28 are defunct after mergers).
STATES = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab",
    "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana", "07": "Delhi",
    "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam",
    "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala",
    "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman & Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh",
}

# Display names: the selectable states plus the foreign marker.
STATE_NAMES = {**STATES, FOREIGN: "Foreign Country"}

if SELLER:
    SELLER.update(state_name=STATES.get(SELLER["state_code"], ""), sac=SAC)


# ---------------- pure helpers (unit-tested) ----------------

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_checksum(first14: str) -> str:
    """Mod-36 check character over the first 14 characters (verified
    against a real GSTIN: factors alternate 1,2,1,2... from the left)."""
    total = 0
    for i, ch in enumerate(first14):
        v = _GSTIN_CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += v // 36 + v % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def gstin_problem(gstin: str, state_code: str):
    """None if the GSTIN is acceptable for the chosen state, else a
    human-readable reason. Empty GSTIN is acceptable (B2C)."""
    g = (gstin or "").strip().upper()
    if not g:
        return None
    if len(g) != 15 or any(c not in _GSTIN_CHARS for c in g):
        return "That GST number doesn't look right (it should be 15 letters/digits)."
    if g[:2] not in STATES:
        return "That GST number's state code is not recognised."
    if g[:2] != state_code:
        return (f"That GST number belongs to {STATES[g[:2]]} - "
                "please pick the matching state above.")
    if gstin_checksum(g[:14]) != g[14]:
        return "That GST number fails its check digit - please re-check it."
    return None


def fy_label(unix_ts: int) -> str:
    """Indian financial-year label ('26-27') for a unix time, judged in IST
    (the server clock is UTC; the tax year is not)."""
    ist = datetime.fromtimestamp(int(unix_ts), timezone.utc) + timedelta(hours=5, minutes=30)
    y = ist.year % 100
    return f"{y:02d}-{(y + 1) % 100:02d}" if ist.month >= 4 else \
           f"{(y - 1) % 100:02d}-{y:02d}"


def ist_date_str(unix_ts: int) -> str:
    ist = datetime.fromtimestamp(int(unix_ts), timezone.utc) + timedelta(hours=5, minutes=30)
    return ist.strftime("%d-%b-%Y")


def split_inclusive(amount_paise: int, intra_state: bool) -> dict:
    """Carve the GST out of a GST-inclusive price. Integer paise throughout;
    round-half-up on the taxable value; the components always re-add to the
    charged amount exactly."""
    taxable = (amount_paise * 200 + GST_RATE_PCT + 100) // (2 * (100 + GST_RATE_PCT))
    gst = amount_paise - taxable
    if intra_state:
        cgst = gst // 2
        return {"taxable": taxable, "cgst": cgst, "sgst": gst - cgst,
                "igst": 0, "total": amount_paise}
    return {"taxable": taxable, "cgst": 0, "sgst": 0,
            "igst": gst, "total": amount_paise}


def split_for_state(amount_paise: int, buyer_state: str) -> dict:
    """The tax split a declared place of supply produces. A foreign buyer
    (code 96) is a zero-rated export under LUT: nothing is carved out, the
    full price is the taxable (export) value."""
    if buyer_state == FOREIGN:
        return {"taxable": amount_paise, "cgst": 0, "sgst": 0,
                "igst": 0, "total": amount_paise}
    return split_inclusive(amount_paise,
                           intra_state=(buyer_state == SELLER.get("state_code")))


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight",
         "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen",
         "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy",
         "Eighty", "Ninety"]


def _two(n):
    return _ONES[n] if n < 20 else (_TENS[n // 10] +
                                    (" " + _ONES[n % 10] if n % 10 else ""))


def _three(n):
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(_ONES[h] + " Hundred")
    if r:
        parts.append(_two(r))
    return " ".join(parts)


def rupees_in_words(paise: int) -> str:
    """Indian-system amount in words: 'Rupees Five Hundred Only',
    'Rupees One Hundred Ninety Nine and Fifty Paise Only'."""
    rup, p = divmod(int(paise), 100)
    if rup == 0 and p == 0:
        return "Rupees Zero Only"
    crore, rest = divmod(rup, 10000000)
    lakh, rest = divmod(rest, 100000)
    thou, last = divmod(rest, 1000)
    parts = []
    if crore:
        parts.append(_two(crore) + " Crore")
    if lakh:
        parts.append(_two(lakh) + " Lakh")
    if thou:
        parts.append(_two(thou) + " Thousand")
    if last:
        parts.append(_three(last))
    words = "Rupees " + " ".join(parts) if parts else "Rupees Zero"
    if p:
        words += " and " + _two(p) + " Paise"
    return words + " Only"


def pack_description(pack_id: str, words: int) -> str:
    return (f"Serenity chat word pack - {str(pack_id).capitalize()} "
            f"({words:,} words)")


# ---------------- invoice creation (gap-free, exactly-once) ----------------

def _tx_connect():
    """A connection with explicit transaction control, for the sequence
    claim. BEGIN IMMEDIATE takes the write lock up front, so two racing
    crediters serialize: no duplicate numbers, no gaps."""
    con = sqlite3.connect(chat_db.DB_PATH, timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def create_for_order(order_id: str):
    """Ensure the invoice row for a PAID order exists; return it (existing
    or fresh) as a dict, or None if the order isn't eligible (unknown,
    unpaid, or predates state capture). Idempotent and race-safe: the
    payment_id UNIQUE constraint plus the IMMEDIATE transaction guarantee
    one invoice and one consumed serial per payment."""
    if not SELLER:                # never issue an invoice with blanks on it
        print(f"[invoice] seller details not set; none for {order_id}", flush=True)
        return None
    con = _tx_connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        pay = con.execute("SELECT * FROM payments WHERE order_id=?",
                          (order_id,)).fetchone()
        if not pay or pay["status"] != "paid":
            con.execute("ROLLBACK")
            return None
        existing = con.execute("SELECT * FROM invoices WHERE payment_id=?",
                               (pay["id"],)).fetchone()
        if existing:
            con.execute("ROLLBACK")
            return dict(existing)
        state = (pay["buyer_state"] or "").strip()
        if state not in STATE_NAMES:
            con.execute("ROLLBACK")        # pre-GST test payment: no invoice
            return None
        email_row = con.execute("SELECT email FROM users WHERE id=?",
                                (pay["user_id"],)).fetchone()
        buyer_email = email_row["email"] if email_row else ""
        when = int(pay["paid_at"] or time.time())
        series = SERIES_LIVE if pay["mode"] == "live" else SERIES_TEST
        fy = fy_label(when)
        con.execute("INSERT OR IGNORE INTO invoice_seq(series, fy, next_no) "
                    "VALUES(?,?,1)", (series, fy))
        serial = con.execute("SELECT next_no FROM invoice_seq WHERE series=? "
                             "AND fy=?", (series, fy)).fetchone()["next_no"]
        con.execute("UPDATE invoice_seq SET next_no=next_no+1 "
                    "WHERE series=? AND fy=?", (series, fy))
        number = f"{series}/{fy}/{serial:06d}"
        s = split_for_state(int(pay["amount_paise"]), state)
        con.execute(
            "INSERT INTO invoices(payment_id, series, fy, serial, number, "
            "buyer_email, buyer_state, buyer_country, buyer_gstin, "
            "buyer_name, taxable_paise, cgst_paise, sgst_paise, igst_paise, "
            "total_paise, seller_json, created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (pay["id"], series, fy, serial, number, buyer_email, state,
             pay["buyer_country"], pay["buyer_gstin"], pay["buyer_name"],
             s["taxable"], s["cgst"], s["sgst"], s["igst"], s["total"],
             json.dumps(SELLER), when))
        con.execute("COMMIT")
        print(f"[invoice] {number} created for order {order_id}", flush=True)
        row = con.execute("SELECT * FROM invoices WHERE payment_id=?",
                          (pay["id"],)).fetchone()
        return dict(row)
    except Exception as e:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        print(f"[invoice] creation failed for order {order_id}: {e}", flush=True)
        return None
    finally:
        con.close()


# ---------------- PDF ----------------

def _latin(s) -> str:
    """fpdf2's core fonts are latin-1; make arbitrary buyer input safe."""
    return str(s or "").encode("latin-1", "replace").decode("latin-1")


def _wrap(pdf, text: str, width: float):
    """Greedy word-wrap at the CURRENT font, so every header line is placed
    with an explicit cell -- no multi_cell cursor surprises, no overlap."""
    out = []
    for para in str(text).split("\n"):
        cur = ""
        for word in para.split(" "):
            trial = (cur + " " + word).strip()
            if pdf.get_string_width(trial) <= width:
                cur = trial
            else:
                if cur:
                    out.append(cur)
                cur = word
        out.append(cur)
    return out


def render_pdf(inv: dict, pay: dict) -> bytes:
    from fpdf import FPDF                  # lazy: service boots without it

    seller = json.loads(inv["seller_json"])
    is_test = inv["series"] != SERIES_LIVE
    is_export = inv["buyer_state"] == FOREIGN
    intra = inv["buyer_state"] == seller["state_code"]
    rs = lambda p: f"{p / 100:,.2f}"

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    if is_test:                            # unmissable diagonal watermark
        pdf.set_font("Helvetica", "B", 58)
        pdf.set_text_color(228, 228, 228)
        with pdf.rotation(45, 105, 150):
            pdf.text(38, 162, "TEST MODE")
        pdf.set_text_color(0, 0, 0)

    pdf.set_font("Helvetica", "B", 15)
    title = "TEST INVOICE - NOT A TAX INVOICE" if is_test else "TAX INVOICE"
    pdf.cell(0, 9, title, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # Seller (left) and invoice meta (right): every line an explicit cell.
    y0 = pdf.get_y()
    LX, LW, RX, RW, LH = 10, 108, 122, 78, 4.8
    pdf.set_xy(LX, y0)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(LW, 6, seller["legal_name"])
    pdf.set_font("Helvetica", "", 9.5)
    left = (_wrap(pdf, f"Trade name: {seller['trade_name']}", LW)
            + _wrap(pdf, seller["address"], LW)
            + _wrap(pdf, f"GSTIN: {seller['gstin']}   State: "
                         f"{seller['state_name']} ({seller['state_code']})", LW)
            + _wrap(pdf, f"Email: {seller['email']}", LW))
    for i, ln in enumerate(left):
        pdf.set_xy(LX, y0 + 6.5 + i * LH)
        pdf.cell(LW, LH, ln)
    if is_export:
        pos = f"Place of Supply: Outside India - {_latin(inv['buyer_country'] or '')}".rstrip(" -")
    else:
        pos = (f"Place of Supply: {STATE_NAMES.get(inv['buyer_state'], '?')} "
               f"({inv['buyer_state']})")
    right = (_wrap(pdf, f"Invoice No: {inv['number']}", RW)
             + _wrap(pdf, f"Invoice Date: {ist_date_str(inv['created_at'])}", RW)
             + _wrap(pdf, pos, RW)
             + _wrap(pdf, "Reverse charge: No", RW))
    for i, ln in enumerate(right):
        pdf.set_xy(RX, y0 + i * LH)
        pdf.cell(RW, LH, ln)
    pdf.set_y(max(y0 + 6.5 + len(left) * LH, y0 + len(right) * LH) + 5)

    if is_export:                          # rule 46 endorsement, unmissable
        pdf.set_font("Helvetica", "B", 9)
        for ln in _wrap(pdf, EXPORT_ENDORSEMENT, 190):
            pdf.cell(0, 5, ln, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)

    # Buyer
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, "Bill To", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9.5)
    buyer_lines = []
    if inv["buyer_name"]:
        buyer_lines.append(_latin(inv["buyer_name"]))
    buyer_lines.append(_latin(inv["buyer_email"]))
    if inv["buyer_gstin"]:
        buyer_lines.append(f"GSTIN: {inv['buyer_gstin']}")
    if is_export:
        buyer_lines.append(f"Country: {_latin(inv['buyer_country'] or 'Outside India')}")
    else:
        buyer_lines.append(f"State: {STATE_NAMES.get(inv['buyer_state'], '?')} "
                           f"({inv['buyer_state']})")
    pdf.multi_cell(0, 5, "\n".join(buyer_lines))
    pdf.ln(4)

    # Line-item table
    desc = pack_description(pay["pack_id"], int(pay["words"]))
    half = GST_RATE_PCT // 2
    if is_export:
        widths = [96, 24, 35, 35]
        heads = ["Description", "SAC", "Taxable (Rs.)", "Total (Rs.)"]
        vals = [desc, seller["sac"], rs(inv["taxable_paise"]),
                rs(inv["total_paise"])]
    elif intra:
        widths = [66, 16, 27, 27, 27, 27]
        heads = ["Description", "SAC", "Taxable (Rs.)",
                 f"CGST {half}% (Rs.)", f"SGST {half}% (Rs.)", "Total (Rs.)"]
        vals = [desc, seller["sac"], rs(inv["taxable_paise"]),
                rs(inv["cgst_paise"]), rs(inv["sgst_paise"]),
                rs(inv["total_paise"])]
    else:
        widths = [80, 20, 30, 30, 30]
        heads = ["Description", "SAC", "Taxable (Rs.)",
                 f"IGST {GST_RATE_PCT}% (Rs.)", "Total (Rs.)"]
        vals = [desc, seller["sac"], rs(inv["taxable_paise"]),
                rs(inv["igst_paise"]), rs(inv["total_paise"])]
    pdf.set_font("Helvetica", "B", 8.5)
    for w, h in zip(widths, heads):
        pdf.cell(w, 7, h, border=1, align="C")
    pdf.ln()
    size = 9.0
    pdf.set_font("Helvetica", "", size)
    while pdf.get_string_width(_latin(desc)) > widths[0] - 3 and size > 6.5:
        size -= 0.5
        pdf.set_font("Helvetica", "", size)
    pdf.cell(widths[0], 8, _latin(desc), border=1)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(widths[1], 8, vals[1], border=1, align="C")
    for w, v in zip(widths[2:], vals[2:]):
        pdf.cell(w, 8, v, border=1, align="R")
    pdf.ln(12)

    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(0, 6, f"Total: Rs. {rs(inv['total_paise'])}",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.multi_cell(0, 5, rupees_in_words(inv["total_paise"]))
    pdf.ln(4)
    pdf.set_font("Helvetica", "", 8.5)
    if is_export:
        note = ("Zero-rated export of services under LUT; no GST charged. "
                "Supply of online information and database access or "
                "retrieval services.\n"
                "Whether tax is payable on reverse charge basis: No.\n"
                "This is a computer-generated invoice and does not "
                "require a signature.")
    else:
        note = ("Price is inclusive of GST. Supply of online information "
                "and database access or retrieval services.\n"
                "Whether tax is payable on reverse charge basis: No.\n"
                "This is a computer-generated invoice and does not "
                "require a signature.")
    pdf.multi_cell(0, 4.6, note)
    return bytes(pdf.output())


# ---------------- endpoints ----------------

@router.get("/invoices")
def invoices(request: Request):
    """The signed-in user's paid orders, newest first, with invoice
    numbers where issued and availability where not."""
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    con = chat_db._connect()
    try:
        rows = con.execute(
            "SELECT p.order_id, p.pack_id, p.words, p.amount_paise, "
            "p.paid_at, p.buyer_state, i.number "
            "FROM payments p LEFT JOIN invoices i ON i.payment_id = p.id "
            "WHERE p.user_id=? AND p.status='paid' "
            "ORDER BY p.paid_at DESC, p.id DESC LIMIT 100",
            (user["id"],)).fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        out.append({
            "order_id": r["order_id"],
            "number": r["number"],
            "available": bool(r["number"]) or
                         (r["buyer_state"] or "") in STATE_NAMES,
            "date": int(r["paid_at"] or 0),
            "pack": str(r["pack_id"]).capitalize(),
            "words": int(r["words"]),
            "amount_rs": f"{int(r['amount_paise']) / 100:,.2f}",
        })
    return {"ok": True, "invoices": out}


@router.get("/invoice/{order_id}.pdf")
def invoice_pdf(order_id: str, request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False, "error": "Please sign in first."},
                            status_code=401)
    pay = chat_db.payment_get_by_order(order_id)
    if not pay or pay["user_id"] != user["id"] or pay["status"] != "paid":
        return JSONResponse({"ok": False, "error": "Invoice not found."},
                            status_code=404)
    inv = create_for_order(order_id)       # returns the existing row if made
    if not inv:
        return JSONResponse({"ok": False,
                             "error": "No invoice is available for this "
                                      "payment (it predates GST invoicing)."},
                            status_code=404)
    try:
        pdf_bytes = render_pdf(inv, pay)
    except Exception as e:
        print(f"[invoice] PDF render failed for {order_id}: {e}", flush=True)
        return JSONResponse({"ok": False,
                             "error": "The invoice could not be generated "
                                      "just now. Please try again."},
                            status_code=500)
    fname = inv["number"].replace("/", "-") + ".pdf"
    return Response(content=pdf_bytes, media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'attachment; filename="{fname}"',
                             "Cache-Control": "no-store"})
