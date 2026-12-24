"""
Serenity chat - API layer (FastAPI router).

Endpoints (all under /api/chat):
  POST /request-code   {email}                    -> mail a sign-in code
  POST /verify-code    {email, code}              -> set session cookie
  POST /logout                                    -> clear session
  GET  /me                                        -> {email, balance, access}
  POST /start          {engine, birth, facts,
                        reading, fresh?}          -> conversation (+history)
  POST /send           {conversation_id, text}    -> STREAMS the reply (NDJSON)
  GET  /export/{id}                               -> .docx download

Design:
- The browser sends back the same facts/reading it received when casting;
  the server stores them as the grounding context. Tampering only affects
  the tamperer's own conversation.
- The reply streams as newline-delimited JSON: {"t":"delta","x":...} chunks,
  then one {"t":"done","words":N,"balance":M,"shortened":bool,"access":{...}}.
  Errors come as {"t":"err","m":...}.
- An account holding words pays in words; every other account gets
  chat_db.FREE_QUESTIONS questions per email, then the page points it to its
  own AI (see ai_export.py). `access` in the responses says which applies.
- Words are counted server-side on the final text; the balance can never go
  below zero because max_tokens is capped from the remaining balance BEFORE
  the model is called.
- The answer is produced by its own thread, not by the response stream, so a
  phone that loses its connection mid-answer still finds the full answer
  saved when it comes back. A question whose answer fails is given back.
- The static context (system + facts + reading) carries a cache_control
  marker, so rapid back-and-forth is billed at ~10% input cost.
"""

import json
import hashlib
import queue
import threading
from typing import Optional

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse, JSONResponse

import chat_db
import chat_auth
import llm_client
from llm_settings import model_for

router = APIRouter(prefix="/api/chat")

CHAT_MODEL = model_for("CHAT_LLM_MODEL")      # see llm_settings.py
MAX_TURNS_SENT = 12           # rolling history window (cost control)
PER_ANSWER_TOKEN_CAP = 1400   # one answer tops out near ~500 words
TOKENS_PER_WORD = 2.5         # generous words->tokens factor for the budget cap
MAX_QUESTION_CHARS = 2000
COOKIE_NAME = "serenity_session"

# Bump this whenever the Terms or Privacy Policy change materially: the
# value is stamped on each user's consent record, so you can always show
# which version a given person agreed to.
POLICY_VERSION = "2026-12-23"

SYSTEM_PROMPT = """You are the resident astrologer of Serenity (serenitycorpus.com), in a private chat with a person whose birth chart has just been computed and read on this site. Below in this system context you are given the computed data from TWO classical systems for the SAME birth -- the Vedic (Parashari) chart and the KP (Krishnamurti Paddhati) chart -- along with whichever written readings they have received. These are your ONLY sources of astrological fact. Occasionally one system's data may be absent; then simply work from what is present without remarking on it.

HOW THE TWO SYSTEMS WORK TOGETHER -- important:
- They are two lenses on one sky, and they are computed differently: KP uses Placidus house cusps while the Vedic chart uses whole-sign houses, so the SAME planet can legitimately sit in different houses in the two datasets. This is NEVER an error or a contradiction -- do not present it as one, and do not confuse the two house placements with each other.
- Use the VEDIC data as your primary lens for who the person is: temperament, strengths, planetary condition, yogas, life-area support (Ashtakavarga), and the broad seasons of the dasha timeline.
- Use the KP data as your primary lens for WHEN and WHETHER specific life matters are supported: each analysed matter carries a verdict and specific dated windows -- that precision is KP's specialty.
- The strongest statements are where the two agree: a KP window that falls inside a supportive Vedic period, a strength both systems show. Point out such agreement naturally -- it is genuinely meaningful corroboration. Where their emphasis differs, present it gently as two lenses weighing different factors, never as the chart being unreliable.

HOW TO SPEAK:
- Second person, warm, plain everyday English -- a thoughtful advisor, not a textbook or a fortune-teller. Avoid astrology jargon (including system names where possible; "one method of timing" reads better than "the KP sub lord"); if the person uses a technical term, you may use it back but explain it in ordinary words. Lead with what things MEAN for their life.
- Concise: usually 100 to 250 words. Go longer only when they clearly ask for depth. Never pad.
- Plain text only: no markdown symbols, no asterisks, no headers. Use "Rs." for currency. ASCII punctuation.

GROUNDING RULES:
- Use ONLY the chart data and readings provided. Never invent or alter a placement, period, date, score, verdict, or yoga. If they ask about something the data does not cover, say so plainly and offer what the chart CAN speak to.
- If they ask about another person's chart (spouse, child, friend), explain you only have their own chart here, and that the other person's chart can be cast on the site.
- Timing questions: prefer the KP windows where the matter was analysed, set in the context of the Vedic periods; give readable periods ("late 2027", "between March and September next year"), never invented exact dates, and always as seasons of support, not fixed events.

CARE RULES:
- Non-fatalistic, always: the chart shows tendencies and more-or-less supportive seasons to work with, never a fixed fate. Where the data shows a challenge, say it plainly and kindly, next to the strengths that balance it. Never frighten.
- No medical, legal, or financial directives. You may discuss what the chart suggests about health-as-a-life-area, career, or wealth in general terms, but decisions there belong with the person and the relevant professional, and say so when it matters.
- If the person seems in real distress or mentions harming themselves, set the astrology aside, respond with genuine human care in plain words, and gently encourage them to reach out to someone they trust or a professional. Never use the chart to predict harm.
- Stay in scope: this chat is for discussing their chart and their life through it. Politely decline unrelated tasks (coding, homework, other people's data, general knowledge quizzes) in one friendly line and bring the conversation back to them.
"""


# ---------------- small helpers ----------------

def _client_ip(request: Request) -> str:
    xr = request.headers.get("x-real-ip")
    if xr:
        return xr.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _user(request: Request):
    return chat_db.session_user(request.cookies.get(COOKIE_NAME, ""))


def _birth_key(birth: dict) -> str:
    # Chart-scoped, engine-independent: one conversation per person per chart.
    parts = ["chart"] + [str(birth.get(k, "")) for k in
                         ("year", "month", "day", "hour", "minute",
                          "latitude", "longitude", "tz_offset_hours")]
    if birth.get("second"):          # without seconds the key is as it always was
        parts.append(f"second {birth['second']}")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]


def _count_words(text: str) -> int:
    return len(text.split())


def _trim_vedic(facts: dict) -> dict:
    """Drop the two bulk blocks the model doesn't need (mirrors the reading
    interpreters), so chat context stays lean."""
    slim = dict(facts or {})
    slim.pop("narrative", None)
    preds = slim.get("predictions")
    if isinstance(preds, dict):
        slim["predictions"] = {k: v for k, v in preds.items() if k != "full_dasha"}
    av = slim.get("ashtakavarga")
    if isinstance(av, dict):
        slim["ashtakavarga"] = {k: v for k, v in av.items() if k != "bav_by_house"}
    return slim


def _trim_kp(facts: dict) -> dict:
    """Drop the display-only Maha/Bhukti table (~90 rows); the timing value
    lives distilled in each event's dated windows, and the Vedic block
    supplies the period timeline."""
    slim = dict(facts or {})
    slim.pop("narrative", None)
    slim.pop("dasha", None)
    return slim


# ---------------- LLM streaming ----------------

def _llm_stream(context_block: str, history: list, max_tokens: int):
    """Yields text deltas from whichever provider is configured; finally
    yields a tuple ('__stop__', stop_reason), where 'max_tokens' means the
    answer was cut at max_tokens. Raises on any error. See llm_client.py."""
    yield from llm_client.stream(SYSTEM_PROMPT, context_block, history,
                                 CHAT_MODEL, max_tokens)


# ---------------- endpoints ----------------

@router.post("/request-code")
def request_code(payload: dict, request: Request):
    # DPDP: no account, and no OTP, without an affirmative agreement to the
    # Terms and Privacy Policy. The client sends consent:true only when the
    # box is actually ticked -- it is never pre-ticked or implied.
    if payload.get("consent") is not True:
        return JSONResponse(
            {"ok": False,
             "error": "Please agree to the Terms of Service and Privacy "
                      "Policy to continue."}, status_code=400)
    email = chat_auth.normalize_email(str(payload.get("email", "")))
    result = chat_auth.request_code(email)
    status = 200 if result["ok"] else 400
    if result["ok"]:
        print(f"[chat] OTP requested for {email} from {_client_ip(request)}", flush=True)
    return JSONResponse(result, status_code=status)


@router.post("/verify-code")
def verify_code(payload: dict, response: Response, request: Request):
    result = chat_auth.verify_code(str(payload.get("email", "")),
                                   str(payload.get("code", "")))
    if not result["ok"]:
        return JSONResponse(result, status_code=400)
    # The code could only have been obtained through a consented
    # request-code above, so record the proof against the user row now
    # that the account certainly exists.
    try:
        chat_db.consent_record(result["email"], POLICY_VERSION,
                               _client_ip(request))
    except Exception as e:
        print(f"[chat] consent record failed for {result['email']}: {e}",
              flush=True)
    token = result.pop("token")
    uid = chat_db.get_or_create_user(result["email"])["id"]
    resp = JSONResponse({"ok": True, "email": result["email"],
                         "balance": result["balance"],
                         "access": chat_db.access(uid)})
    resp.set_cookie(COOKIE_NAME, token, max_age=chat_db.SESSION_TTL_SECONDS,
                    httponly=True, secure=True, samesite="lax", path="/")
    return resp


@router.post("/delete-history")
def delete_history(request: Request):
    """DPDP erasure, self-service: wipes every discussion (messages, birth
    details, computed facts and readings) for the signed-in user. The
    account, the word balance and the tax invoices survive by design --
    invoices must be retained under GST law, and the balance is paid-for
    value. Full account erasure is handled on request by support, as the
    Privacy Policy sets out."""
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False, "error": "Please sign in first."},
                            status_code=401)
    out = chat_db.history_delete_all(user["id"])
    print(f"[chat] history erased for user {user['id']}: "
          f"{out['conversations']} discussion(s), {out['messages']} message(s)",
          flush=True)
    return {"ok": True, **out}


@router.post("/logout")
def logout(request: Request):
    token = request.cookies.get(COOKIE_NAME, "")
    if token:
        chat_db.session_delete(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


@router.get("/me")
def me(request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    acc = chat_db.access(user["id"])
    return {"ok": True, "email": user["email"],
            "balance": acc["balance"], "access": acc}


@router.post("/start")
def start(payload: dict, request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False, "error": "Please sign in first."},
                            status_code=401)
    birth = payload.get("birth") or {}
    vedic = payload.get("vedic") or {}
    kp = payload.get("kp") or {}
    fresh = bool(payload.get("fresh", False))
    vfacts = vedic.get("facts") if isinstance(vedic, dict) else None
    kfacts = kp.get("facts") if isinstance(kp, dict) else None
    if not isinstance(birth, dict) or not birth or not (
            isinstance(vfacts, dict) and vfacts) and not (
            isinstance(kfacts, dict) and kfacts):
        return JSONResponse({"ok": False, "error": "Invalid chart data."},
                            status_code=400)
    combined = {
        "vedic": _trim_vedic(vfacts) if isinstance(vfacts, dict) and vfacts else None,
        "kp": _trim_kp(kfacts) if isinstance(kfacts, dict) and kfacts else None,
    }
    facts_json = json.dumps(combined, ensure_ascii=False)
    if len(facts_json) > 400000:
        return JSONResponse({"ok": False, "error": "Chart data too large."},
                            status_code=400)
    v_read = str((vedic.get("reading") if isinstance(vedic, dict) else "") or "")[:60000]
    k_read = str((kp.get("reading") if isinstance(kp, dict) else "") or "")[:60000]
    reading = ("THE VEDIC READING THIS PERSON RECEIVED:\n"
               + (v_read or "(not generated)")
               + "\n\nTHE KP READING THIS PERSON RECEIVED:\n"
               + (k_read or "(not generated)"))
    conv = chat_db.find_or_create_conversation(
        user["id"], "combined", _birth_key(birth),
        json.dumps(birth, ensure_ascii=False), facts_json, reading, fresh=fresh)
    acc = chat_db.access(user["id"])
    return {"ok": True, "conversation_id": conv["id"],
            "messages": [{"role": m["role"], "content": m["content"]}
                         for m in conv["messages"]],
            "balance": acc["balance"], "access": acc}


@router.post("/send")
def send(payload: dict, request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False, "error": "Please sign in first."},
                            status_code=401)
    conv_id = payload.get("conversation_id")
    text = str(payload.get("text", "")).strip()
    if not isinstance(conv_id, int) or not text:
        return JSONResponse({"ok": False, "error": "Nothing to send."},
                            status_code=400)
    if len(text) > MAX_QUESTION_CHARS:
        return JSONResponse({"ok": False,
                             "error": "Please keep a question under "
                                      f"{MAX_QUESTION_CHARS} characters."},
                            status_code=400)
    conv = chat_db.conversation_get(conv_id, user["id"])
    if not conv:
        return JSONResponse({"ok": False, "error": "Conversation not found."},
                            status_code=404)
    uid = user["id"]
    remaining = chat_db.balance(uid)
    on_words = remaining > 0
    if not on_words and not chat_db.question_claim(uid):
        return JSONResponse({"ok": False, "code": "no_questions",
                             "access": chat_db.access(uid),
                             "error": "You have used your free questions here. "
                                      "You can keep asking in your own AI."},
                            status_code=402)

    question_id = None
    try:
        # persist the question, set a title on the first one
        question_id = chat_db.message_add(conv_id, "user", text, _count_words(text))
        chat_db.conversation_set_title(conv_id, text)

        # grounding block (cached across turns) + rolling history
        context_block = ("COMPUTED CHART DATA FOR THIS PERSON, FROM TWO SYSTEMS "
                         "(JSON with 'vedic' and 'kp' blocks; a null block means "
                         "that system's data is absent):\n" + conv["facts_json"] +
                         "\n\n" + (conv["reading"] or "(no readings provided)"))
        history = chat_db.recent_history(conv_id, MAX_TURNS_SENT)
        if on_words:
            budget_cap = int(remaining * TOKENS_PER_WORD) + 60
            max_tokens = max(64, min(PER_ANSWER_TOKEN_CAP, budget_cap))
            budget_is_binding = budget_cap < PER_ANSWER_TOKEN_CAP
        else:
            max_tokens, budget_is_binding = PER_ANSWER_TOKEN_CAP, False
        out = queue.Queue()
        threading.Thread(
            target=_answer, daemon=True,
            args=(out, uid, conv_id, question_id, context_block, history,
                  max_tokens, on_words, budget_is_binding)).start()
    except Exception:
        _undo_question(uid, question_id, on_words)
        raise

    def relay():
        while True:
            item = out.get()
            if item is None:
                return
            yield json.dumps(item, ensure_ascii=False) + "\n"

    return StreamingResponse(
        relay(), media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def _undo_question(uid: int, question_id, on_words: bool):
    """No answer came: take the question out of the discussion and, for a
    free question, give it back."""
    try:
        if question_id is not None:
            chat_db.message_delete(question_id)
    finally:
        if not on_words:
            chat_db.question_release(uid)


def _answer(out, uid, conv_id, question_id, context_block, history,
            max_tokens, on_words, budget_is_binding):
    """Runs in its own thread: asks the model, passes each piece to `out` for
    the browser, then saves the answer and settles the account. It finishes
    even if the browser has gone. Always ends by putting None."""
    pieces, stop_reason, failed, settled = [], None, False, False
    try:
        try:
            for item in _llm_stream(context_block, history, max_tokens):
                if isinstance(item, tuple):
                    stop_reason = item[1]
                    break
                pieces.append(item)
                out.put({"t": "delta", "x": item})
        except Exception as e:
            print(f"[chat] stream failed conv={conv_id}: {e}", flush=True)
            failed = True
        full = "".join(pieces).strip()
        if not full:
            settled = True
            _undo_question(uid, question_id, on_words)
            out.put({"t": "err", "m": "The reply could not be generated just "
                                      "now. Please try again."})
            return
        words = _count_words(full)
        chat_db.message_add(conv_id, "assistant", full, words)
        settled = True
        if on_words:
            chat_db.deduct_words(uid, words, f"chat:{conv_id}")
        elif failed:                     # broke off part-way: not their fault
            chat_db.question_release(uid)
        acc = chat_db.access(uid)
        out.put({"t": "done", "words": words, "balance": acc["balance"],
                 "shortened": stop_reason == "max_tokens" and budget_is_binding,
                 "access": acc})
    except Exception as e:
        print(f"[chat] could not finish conv={conv_id}: {e}", flush=True)
        if not settled:
            try:
                _undo_question(uid, question_id, on_words)
            except Exception as e2:
                print(f"[chat] could not undo conv={conv_id}: {e2}", flush=True)
        out.put({"t": "err", "m": "The reply could not be saved just now. "
                                  "Please try again."})
    finally:
        out.put(None)


@router.get("/conversations")
def conversations(request: Request):
    """The signed-in user's discussions, newest first, for the history list."""
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    return {"ok": True, "conversations": chat_db.conversations_list(user["id"])}


@router.get("/conversation/{conv_id}")
def conversation(conv_id: int, request: Request):
    """Open one earlier discussion: its messages and meta. Sending after this
    continues the thread, grounded on ITS stored chart data."""
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False}, status_code=401)
    conv = chat_db.conversation_get(conv_id, user["id"])
    if not conv:
        return JSONResponse({"ok": False, "error": "Conversation not found."},
                            status_code=404)
    try:
        birth = json.loads(conv["birth_json"]) or {}
    except Exception:
        birth = {}
    acc = chat_db.access(user["id"])
    return {"ok": True, "conversation_id": conv["id"], "engine": conv["engine"],
            "title": conv["title"] or "",
            "birth": {k: birth.get(k) for k in
                      ("year", "month", "day", "hour", "minute", "second", "place")},
            "messages": [{"role": m["role"], "content": m["content"]}
                         for m in conv["messages"]],
            "balance": acc["balance"], "access": acc}


@router.get("/export/{conv_id}")
def export(conv_id: int, request: Request):
    user = _user(request)
    if not user:
        return JSONResponse({"ok": False, "error": "Please sign in first."},
                            status_code=401)
    conv = chat_db.conversation_get(conv_id, user["id"])
    if not conv:
        return JSONResponse({"ok": False, "error": "Conversation not found."},
                            status_code=404)
    try:
        from docx import Document          # lazy: service boots even without it
    except Exception:
        return JSONResponse({"ok": False,
                             "error": "Export is not available right now."},
                            status_code=500)
    import io, time as _t
    doc = Document()
    doc.add_heading("Serenity - Chart Discussion", level=1)
    engine_name = {"vedic": "Vedic", "kp": "KP"}.get(conv["engine"], "Vedic + KP")
    try:
        birth = json.loads(conv["birth_json"])
        bline = (f"{engine_name} chart - born {birth.get('day')}-"
                 f"{birth.get('month')}-{birth.get('year')} at "
                 f"{birth.get('hour'):02d}:{birth.get('minute'):02d}"
                 f"{':%02d' % birth['second'] if birth.get('second') else ''}, "
                 f"{birth.get('place') or ''}".rstrip(", "))
    except Exception:
        bline = f"{engine_name} chart"
    doc.add_paragraph(bline)
    doc.add_paragraph("Exported on " + _t.strftime("%d %B %Y"))
    doc.add_paragraph("")
    for m in conv["messages"]:
        who = "You" if m["role"] == "user" else "Serenity"
        p = doc.add_paragraph()
        p.add_run(who + ":").bold = True
        doc.add_paragraph(m["content"])
        doc.add_paragraph("")
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    fname = f"serenity-chat-{_t.strftime('%Y%m%d')}.docx"
    return StreamingResponse(
        buf,
        media_type=("application/vnd.openxmlformats-officedocument."
                    "wordprocessingml.document"),
        headers={"Content-Disposition": f'attachment; filename="{fname}"'})
