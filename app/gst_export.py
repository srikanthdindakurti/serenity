"""
Serenity - GST invoice export for filing (GSTR-1 workings).

Run on the server with the venv python (it imports chat_invoice):

  /opt/serenity_kp/venv/bin/python3 gst_export.py 2026-08 > aug26.csv
  /opt/serenity_kp/venv/bin/python3 gst_export.py 26-27  > fy2627.csv

The first form is one calendar month (judged in IST, like the invoices);
the second is a whole financial year. Only the real SRN series is listed;
add --include-test to also see the watermarked TST invoices.

Columns: one row per invoice with the taxable value and each tax head in
rupees, which is exactly what a CA needs to prepare B2C/B2B sections of
GSTR-1. B2B rows are the ones with a buyer GSTIN.
"""

import csv
import sys
import sqlite3
from datetime import datetime, timedelta, timezone

import chat_db
import chat_invoice


def _ist(ts):
    return datetime.fromtimestamp(int(ts), timezone.utc) + timedelta(hours=5, minutes=30)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    include_test = "--include-test" in sys.argv
    if len(args) != 1:
        print(__doc__)
        sys.exit(1)
    period = args[0]

    con = sqlite3.connect(chat_db.DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT i.*, p.order_id, p.payment_id AS rzp_payment_id, "
        "p.pack_id, p.words FROM invoices i "
        "JOIN payments p ON p.id = i.payment_id "
        "ORDER BY i.series, i.fy, i.serial").fetchall()
    con.close()

    out = csv.writer(sys.stdout)
    out.writerow(["invoice_no", "invoice_date_ist", "series",
                  "buyer_state_code", "buyer_state", "buyer_country", "buyer_gstin",
                  "buyer_name", "buyer_email", "description",
                  "sac", "taxable_rs", "cgst_rs", "sgst_rs", "igst_rs",
                  "total_rs", "order_id", "razorpay_payment_id"])
    n = 0
    for r in rows:
        if r["series"] != chat_invoice.SERIES_LIVE and not include_test:
            continue
        d = _ist(r["created_at"])
        if "-" in period and len(period) == 7:          # YYYY-MM month
            if d.strftime("%Y-%m") != period:
                continue
        else:                                           # FY label like 26-27
            if r["fy"] != period:
                continue
        import json as _json
        seller = _json.loads(r["seller_json"])
        out.writerow([
            r["number"], d.strftime("%d-%m-%Y"), r["series"],
            r["buyer_state"],
            chat_invoice.STATE_NAMES.get(r["buyer_state"], "?"),
            r["buyer_country"] or "",
            r["buyer_gstin"] or "", r["buyer_name"] or "",
            r["buyer_email"],
            chat_invoice.pack_description(r["pack_id"], int(r["words"])),
            seller.get("sac", ""),
            f"{r['taxable_paise'] / 100:.2f}",
            f"{r['cgst_paise'] / 100:.2f}",
            f"{r['sgst_paise'] / 100:.2f}",
            f"{r['igst_paise'] / 100:.2f}",
            f"{r['total_paise'] / 100:.2f}",
            r["order_id"], r["rzp_payment_id"] or ""])
        n += 1
    print(f"# {n} invoice(s) for {period}"
          f"{' (incl. test)' if include_test else ''}", file=sys.stderr)


if __name__ == "__main__":
    main()
