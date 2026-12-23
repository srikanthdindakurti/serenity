"""
Serenity chat - word packs via Razorpay.

Flow:
  GET  /api/chat/packs           -> the packs on sale (server is the only
                                    source of prices; the client never sends
                                    an amount)
  POST /api/chat/pay/order       -> create a Razorpay Order for a pack;
                                    returns what Checkout needs
  POST /api/chat/pay/verify      -> browser hands back Checkout's result;
                                    signature is verified and words credited
  POST /api/chat/pay/webhook     -> Razorpay's server-to-server confirmation;
                                    same crediting, so a closed browser tab
                                    can never lose a paid pack

Both credit paths funnel into chat_db.payment_mark_paid, which credits
EXACTLY ONCE regardless of duplicates, retries, or races.

Environment (in /etc/serenity.env):
  RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET
  and the SELLER_* details for the invoice (see site_config.py)
"""

import os
import json
import hmac
import base64
import hashlib
import time
import urllib.request
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import chat_db
import chat_invoice
from chat_api import _user   # session -> user (shared with the chat router)

router = APIRouter(prefix="/api/chat")

# The packs on sale. Edit words/price here; everything else follows.
PACKS = {
    "starter":  {"label": "Starter",  "words": 3000,  "price_inr": 199},
    "standard": {"label": "Standard", "words": 10000, "price_inr": 500},
}

# International (outside-India) sales. OFF for now: the buyer sees a
# "coming soon" note and the server refuses state 96. Flip to True once
# the LUT is filed and Razorpay International Payments is enabled --
# nothing else needs to change; the export invoicing underneath is
# already built and tested.
INTERNATIONAL_SALES = False


def _keys():
    return (os.environ.get("RAZORPAY_KEY_ID", ""),
            os.environ.get("RAZORPAY_KEY_SECRET", ""))


@router.get("/packs")
def packs(request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    last = chat_db.payment_last_billing(user["id"]) or {}
    return {"ok": True, "packs": [
        {"id": pid, "label": p["label"], "words": p["words"],
         "price_inr": p["price_inr"]} for pid, p in PACKS.items()],
        "gst_note": "Prices are inclusive of GST (18%).",
        "intl": INTERNATIONAL_SALES,
        "states": sorted(([code, name] for code, name
                          in chat_invoice.STATES.items()),
                         key=lambda x: x[1]),
        "billing": {"state": last.get("buyer_state") or "",
                    "gstin": last.get("buyer_gstin") or "",
                    "name": last.get("buyer_name") or "",
                    "country": last.get("buyer_country") or ""}}


@router.post("/pay/order")
def create_order(payload: dict, request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False, "error": "Please sign in first."},
                            status_code=401)
    pack_id = str(payload.get("pack", ""))
    pack = PACKS.get(pack_id)
    if not pack:
        return JSONResponse({"ok": False, "error": "Unknown pack."},
                            status_code=400)
    # GST place of supply: the buyer declares it before paying. Indian
    # buyers pick a state; foreign buyers toggle "Outside India" (state
    # code 96) and give their country -- a zero-rated export under LUT.
    state = str(payload.get("state", "")).strip()
    gstin = str(payload.get("gstin", "")).strip().upper()
    country = " ".join(str(payload.get("country", "")).split())[:56]
    if state == chat_invoice.FOREIGN:
        if not INTERNATIONAL_SALES:
            return JSONResponse({"ok": False,
                                 "error": "International purchases are "
                                          "coming soon - right now we can "
                                          "accept payments from India "
                                          "only."}, status_code=400)
        if len(country) < 2:
            return JSONResponse({"ok": False,
                                 "error": "Please enter your country "
                                          "(it goes on the invoice)."},
                                status_code=400)
        if gstin:
            return JSONResponse({"ok": False,
                                 "error": "GST numbers apply to Indian "
                                          "billing - switch to India to "
                                          "use one."}, status_code=400)
    elif state in chat_invoice.STATES:
        country = ""
        problem = chat_invoice.gstin_problem(gstin, state)
        if problem:
            return JSONResponse({"ok": False, "error": problem},
                                status_code=400)
    else:
        return JSONResponse({"ok": False,
                             "error": "Please choose your billing state "
                                      "(needed for the GST invoice)."},
                            status_code=400)
    buyer_name = " ".join(str(payload.get("name", "")).split())[:120]
    key_id, key_secret = _keys()
    if not (key_id and key_secret and chat_invoice.SELLER):
        return JSONResponse({"ok": False,
                             "error": "Payments are not configured yet."},
                            status_code=503)
    mode = "live" if key_id.startswith("rzp_live_") else "test"
    amount_paise = pack["price_inr"] * 100
    notes = {"email": user["email"], "pack": pack_id,
             "words": str(pack["words"]), "state": state}
    if country:
        notes["country"] = country
    body = {
        "amount": amount_paise,
        "currency": "INR",
        "receipt": f"srn_{user['id']}_{int(time.time())}",
        "notes": notes,
    }
    auth = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
    req = urllib.request.Request(
        "https://api.razorpay.com/v1/orders",
        data=json.dumps(body).encode(),
        headers={"content-type": "application/json",
                 "authorization": "Basic " + auth},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            order = json.loads(r.read().decode())
    except Exception as e:
        print(f"[pay] order creation failed for {user['email']}: {e}", flush=True)
        return JSONResponse({"ok": False,
                             "error": "Could not start the payment just now. "
                                      "Please try again."}, status_code=502)
    order_id = order.get("id", "")
    if not order_id:
        return JSONResponse({"ok": False,
                             "error": "Could not start the payment just now. "
                                      "Please try again."}, status_code=502)
    chat_db.payment_create(user["id"], order_id, pack_id, amount_paise,
                           pack["words"], buyer_state=state,
                           buyer_gstin=(gstin or None),
                           buyer_name=(buyer_name or None),
                           buyer_country=(country or None), mode=mode)
    print(f"[pay] order {order_id} created: {user['email']} {pack_id}", flush=True)
    return {"ok": True, "order_id": order_id, "key_id": key_id,
            "amount": amount_paise, "currency": "INR",
            "pack": {"id": pack_id, "label": pack["label"],
                     "words": pack["words"], "price_inr": pack["price_inr"]},
            "email": user["email"]}


@router.post("/pay/verify")
def verify_payment(payload: dict, request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False, "error": "Please sign in first."},
                            status_code=401)
    order_id = str(payload.get("razorpay_order_id", ""))
    payment_id = str(payload.get("razorpay_payment_id", ""))
    signature = str(payload.get("razorpay_signature", ""))
    if not (order_id and payment_id and signature):
        return JSONResponse({"ok": False, "error": "Incomplete payment data."},
                            status_code=400)
    _, key_secret = _keys()
    expected = hmac.new(key_secret.encode(),
                        f"{order_id}|{payment_id}".encode(),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        print(f"[pay] BAD SIGNATURE on verify for order {order_id}", flush=True)
        return JSONResponse({"ok": False,
                             "error": "Payment verification failed."},
                            status_code=400)
    row = chat_db.payment_get_by_order(order_id)
    if not row or row["user_id"] != user["id"]:
        return JSONResponse({"ok": False, "error": "Order not found."},
                            status_code=404)
    result = chat_db.payment_mark_paid(order_id, payment_id)
    print(f"[pay] verify order {order_id}: credited={result['credited']}",
          flush=True)
    # Invoice at credit time. Guarded: an invoice hiccup must never
    # disturb the crediting result the buyer is waiting on.
    invoice_number = None
    try:
        inv = chat_invoice.create_for_order(order_id)
        invoice_number = inv["number"] if inv else None
    except Exception as e:
        print(f"[invoice] verify-path creation failed {order_id}: {e}",
              flush=True)
    return {"ok": True, "words_added": result["words"],
            "balance": result["balance"], "order_id": order_id,
            "invoice_number": invoice_number}


@router.post("/pay/webhook")
async def webhook(request: Request):
    """Razorpay's server-to-server confirmation. Authenticated purely by the
    webhook signature over the RAW body; returns 200 fast so Razorpay does
    not retry unnecessarily. Crediting is idempotent with /pay/verify."""
    secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
    raw = await request.body()
    given = request.headers.get("x-razorpay-signature", "")
    if not secret or not given:
        return JSONResponse({"ok": False}, status_code=400)
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, given):
        print("[pay] BAD SIGNATURE on webhook", flush=True)
        return JSONResponse({"ok": False}, status_code=400)
    try:
        event = json.loads(raw.decode())
    except Exception:
        return JSONResponse({"ok": False}, status_code=400)
    if event.get("event") != "payment.captured":
        return {"ok": True}                       # not ours; acknowledged
    try:
        ent = event["payload"]["payment"]["entity"]
        order_id, payment_id = ent["order_id"], ent["id"]
    except Exception:
        return {"ok": True}
    result = chat_db.payment_mark_paid(order_id, payment_id)
    if result is None:
        print(f"[pay] webhook for unknown order {order_id}", flush=True)
    else:
        print(f"[pay] webhook order {order_id}: credited={result['credited']}",
              flush=True)
        try:
            chat_invoice.create_for_order(order_id)   # idempotent with verify
        except Exception as e:
            print(f"[invoice] webhook-path creation failed {order_id}: {e}",
                  flush=True)
    return {"ok": True}
