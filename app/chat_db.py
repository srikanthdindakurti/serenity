"""
Serenity chat - storage layer.

SQLite via stdlib only. One small database holds users, sign-in codes,
sessions, conversations, messages, and a word ledger (every grant and
every deduction of words, so balances are always auditable).

Design notes:
- A fresh connection per operation with WAL mode: simple and safe at this
  site's traffic level, no connection pooling to go wrong.
- All timestamps are unix seconds (UTC).
- Secrets (OTP codes, session tokens) are stored only as SHA-256 hashes.
- Who may ask what (see access()): an account that still holds words uses
  words; an account with none gets FREE_QUESTIONS questions, once per email.
  The count of questions used lives on the users row, so erasing discussions
  does not reset it, and it is claimed with one atomic UPDATE, so it holds
  across the site's two worker processes.
- New accounts receive no free words any more. CHAT_FREE_WORDS can bring
  them back; any grant goes through the ledger so it is visible in the books.
"""

import os
import sqlite3
import time
import hashlib
import secrets

DB_PATH = os.environ.get("SERENITY_DB", "/opt/serenity_kp/data/serenity.db")

FREE_WORDS = int(os.environ.get("CHAT_FREE_WORDS", "0"))
FREE_QUESTIONS = int(os.environ.get("CHAT_FREE_QUESTIONS", "2"))
OTP_TTL_SECONDS = 10 * 60          # a sign-in code lives 10 minutes
OTP_MAX_ATTEMPTS = 5               # wrong guesses before the code dies
OTP_SEND_WINDOW = 15 * 60          # rate window for sending codes
OTP_SEND_MAX = 3                   # max codes per email per window
SESSION_TTL_SECONDS = 30 * 24 * 3600   # signed in for 30 days


def _connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _add_column(con, table: str, col: str, ddl: str):
    """ALTER TABLE ... ADD COLUMN, tolerating the other worker process having
    added it a moment earlier (both run init_db at every start)."""
    try:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e).lower():
            raise


def init_db():
    con = _connect()
    try:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            balance_words INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS word_ledger(
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            delta INTEGER NOT NULL,
            reason TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS otps(
            id INTEGER PRIMARY KEY,
            email TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            used INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_otps_email ON otps(email, created_at);
        CREATE TABLE IF NOT EXISTS sessions(
            id INTEGER PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            user_id INTEGER NOT NULL REFERENCES users(id),
            expires_at INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS conversations(
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            engine TEXT NOT NULL,
            birth_key TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            birth_json TEXT NOT NULL,
            facts_json TEXT NOT NULL,
            reading TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_conv_user ON conversations(user_id, engine, birth_key);
        CREATE TABLE IF NOT EXISTS messages(
            id INTEGER PRIMARY KEY,
            conversation_id INTEGER NOT NULL REFERENCES conversations(id),
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            words INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, id);
        CREATE TABLE IF NOT EXISTS payments(
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            order_id TEXT NOT NULL,
            payment_id TEXT UNIQUE,
            pack_id TEXT NOT NULL,
            amount_paise INTEGER NOT NULL,
            words INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'created',
            created_at INTEGER NOT NULL,
            paid_at INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_pay_order ON payments(order_id);
        CREATE TABLE IF NOT EXISTS invoices(
            id INTEGER PRIMARY KEY,
            payment_id INTEGER NOT NULL UNIQUE REFERENCES payments(id),
            series TEXT NOT NULL,
            fy TEXT NOT NULL,
            serial INTEGER NOT NULL,
            number TEXT NOT NULL UNIQUE,
            buyer_email TEXT NOT NULL,
            buyer_state TEXT NOT NULL,
            buyer_country TEXT,
            buyer_gstin TEXT,
            buyer_name TEXT,
            taxable_paise INTEGER NOT NULL,
            cgst_paise INTEGER NOT NULL,
            sgst_paise INTEGER NOT NULL,
            igst_paise INTEGER NOT NULL,
            total_paise INTEGER NOT NULL,
            seller_json TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_inv_serial ON invoices(series, fy, serial);
        CREATE TABLE IF NOT EXISTS invoice_seq(
            series TEXT NOT NULL,
            fy TEXT NOT NULL,
            next_no INTEGER NOT NULL,
            PRIMARY KEY(series, fy)
        );
        """)
        # GST columns on payments (added Aug 2026). ALTER TABLE has no
        # IF NOT EXISTS in SQLite, so check the live schema first.
        have = {r["name"] for r in con.execute("PRAGMA table_info(payments)")}
        for col, ddl in (("buyer_state", "TEXT"),
                         ("buyer_country", "TEXT"),
                         ("buyer_gstin", "TEXT"),
                         ("buyer_name",  "TEXT"),
                         ("mode",        "TEXT NOT NULL DEFAULT 'test'")):
            if col not in have:
                _add_column(con, "payments", col, ddl)
        have_inv = {r["name"] for r in con.execute("PRAGMA table_info(invoices)")}
        if have_inv and "buyer_country" not in have_inv:
            _add_column(con, "invoices", "buyer_country", "TEXT")
        # DPDP consent record on users (added Aug 2026): proof of when the
        # person agreed, and to which version of the policies.
        have_u = {r["name"] for r in con.execute("PRAGMA table_info(users)")}
        for col, ddl in (("consent_at", "INTEGER"),
                         ("consent_version", "TEXT"),
                         ("consent_ip", "TEXT")):
            if col not in have_u:
                _add_column(con, "users", col, ddl)
        # Free questions used so far (added Dec 2026). Existing accounts
        # start at 0, so they get their questions once their words run out.
        if "free_questions_used" not in have_u:
            _add_column(con, "users", "free_questions_used",
                        "INTEGER NOT NULL DEFAULT 0")
        con.commit()
    finally:
        con.close()


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


# ---------------- OTP codes ----------------

def otp_can_send(email: str) -> bool:
    """True if this email hasn't exhausted its send quota in the window."""
    con = _connect()
    try:
        since = int(time.time()) - OTP_SEND_WINDOW
        n = con.execute("SELECT COUNT(*) FROM otps WHERE email=? AND created_at>?",
                        (email, since)).fetchone()[0]
        return n < OTP_SEND_MAX
    finally:
        con.close()


def otp_create(email: str) -> str:
    """Create a fresh 6-digit code for the email; returns the plain code
    (for emailing). Any previous unused codes for the email are voided."""
    code = f"{secrets.randbelow(1000000):06d}"
    now = int(time.time())
    con = _connect()
    try:
        con.execute("UPDATE otps SET used=1 WHERE email=? AND used=0", (email,))
        con.execute("INSERT INTO otps(email, code_hash, expires_at, created_at) "
                    "VALUES(?,?,?,?)",
                    (email, _sha(f"{email}:{code}"), now + OTP_TTL_SECONDS, now))
        con.commit()
        return code
    finally:
        con.close()


def otp_verify(email: str, code: str) -> bool:
    """Check a code. Counts attempts; a code dies after OTP_MAX_ATTEMPTS
    wrong guesses, on expiry, or on successful use."""
    now = int(time.time())
    con = _connect()
    try:
        row = con.execute(
            "SELECT id, code_hash, attempts FROM otps "
            "WHERE email=? AND used=0 AND expires_at>? "
            "ORDER BY id DESC LIMIT 1", (email, now)).fetchone()
        if not row:
            return False
        if row["attempts"] >= OTP_MAX_ATTEMPTS:
            return False
        ok = secrets.compare_digest(row["code_hash"], _sha(f"{email}:{code}"))
        if ok:
            con.execute("UPDATE otps SET used=1 WHERE id=?", (row["id"],))
        else:
            con.execute("UPDATE otps SET attempts=attempts+1 WHERE id=?", (row["id"],))
        con.commit()
        return ok
    finally:
        con.close()


# ---------------- users, sessions, balance ----------------

def get_or_create_user(email: str) -> dict:
    """Fetch the user; create the account if new."""
    now = int(time.time())
    con = _connect()
    try:
        row = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if row:
            return dict(row)
        cur = con.execute(
            "INSERT INTO users(email, balance_words, created_at) VALUES(?,?,?)",
            (email, FREE_WORDS, now))
        uid = cur.lastrowid
        if FREE_WORDS > 0:
            con.execute("INSERT INTO word_ledger(user_id, delta, reason, created_at) "
                        "VALUES(?,?,?,?)", (uid, FREE_WORDS, "free_allowance", now))
        con.commit()
        return {"id": uid, "email": email, "balance_words": FREE_WORDS,
                "created_at": now}
    finally:
        con.close()


def session_create(user_id: int) -> str:
    """Issue a session token (returned in plain for the cookie; stored hashed)."""
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    con = _connect()
    try:
        con.execute("INSERT INTO sessions(token_hash, user_id, expires_at, created_at) "
                    "VALUES(?,?,?,?)",
                    (_sha(token), user_id, now + SESSION_TTL_SECONDS, now))
        con.commit()
        return token
    finally:
        con.close()


def session_user(token: str):
    """Return the user dict for a live session token, else None."""
    if not token:
        return None
    con = _connect()
    try:
        row = con.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at>?",
            (_sha(token), int(time.time()))).fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def session_delete(token: str):
    con = _connect()
    try:
        con.execute("DELETE FROM sessions WHERE token_hash=?", (_sha(token),))
        con.commit()
    finally:
        con.close()


def balance(user_id: int) -> int:
    con = _connect()
    try:
        row = con.execute("SELECT balance_words FROM users WHERE id=?",
                          (user_id,)).fetchone()
        return int(row["balance_words"]) if row else 0
    finally:
        con.close()


def deduct_words(user_id: int, words: int, reason: str) -> int:
    """Deduct up to `words` (never below zero), record it, return new balance."""
    now = int(time.time())
    con = _connect()
    try:
        row = con.execute("SELECT balance_words FROM users WHERE id=?",
                          (user_id,)).fetchone()
        current = int(row["balance_words"]) if row else 0
        take = min(max(words, 0), current)
        if take > 0:
            con.execute("UPDATE users SET balance_words=balance_words-? WHERE id=?",
                        (take, user_id))
            con.execute("INSERT INTO word_ledger(user_id, delta, reason, created_at) "
                        "VALUES(?,?,?,?)", (user_id, -take, reason, now))
            con.commit()
        return current - take
    finally:
        con.close()


# ---------------- free questions ----------------

def access(user_id: int) -> dict:
    """What this account may do in the chat right now.
    mode 'words'     - it holds words; answers are deducted from the balance.
    mode 'questions' - it holds none; it has questions_left free questions."""
    con = _connect()
    try:
        row = con.execute("SELECT balance_words, free_questions_used FROM users "
                          "WHERE id=?", (user_id,)).fetchone()
    finally:
        con.close()
    bal = int(row["balance_words"]) if row else 0
    used = int(row["free_questions_used"]) if row else FREE_QUESTIONS
    return {"mode": "words" if bal > 0 else "questions", "balance": bal,
            "questions_left": max(0, FREE_QUESTIONS - used),
            "questions_total": FREE_QUESTIONS}


def question_claim(user_id: int) -> bool:
    """Use up one free question. The check and the count are ONE statement,
    so two questions sent at the same moment can never both take the last."""
    con = _connect()
    try:
        cur = con.execute(
            "UPDATE users SET free_questions_used=free_questions_used+1 "
            "WHERE id=? AND free_questions_used<?", (user_id, FREE_QUESTIONS))
        con.commit()
        return cur.rowcount == 1
    finally:
        con.close()


def question_release(user_id: int):
    """Give a claimed question back: its answer failed on our side."""
    con = _connect()
    try:
        con.execute("UPDATE users SET free_questions_used=free_questions_used-1 "
                    "WHERE id=? AND free_questions_used>0", (user_id,))
        con.commit()
    finally:
        con.close()


# ---------------- conversations & messages ----------------

def find_or_create_conversation(user_id: int, engine: str, birth_key: str,
                                birth_json: str, facts_json: str,
                                reading: str, fresh: bool = False) -> dict:
    """Auto-resume: the same person + engine + birth details maps to the same
    conversation, so a returning visitor continues where they stopped.
    `fresh=True` forces a new thread. The stored facts/reading are refreshed
    on resume so the chat always grounds on the latest computed data."""
    now = int(time.time())
    con = _connect()
    try:
        # Take the write lock BEFORE looking, so that two requests arriving
        # together (two worker processes) cannot both find nothing and both
        # create a discussion for the same chart.
        con.execute("BEGIN IMMEDIATE")
        if not fresh:
            row = con.execute(
                "SELECT id FROM conversations WHERE user_id=? AND engine=? "
                "AND birth_key=? ORDER BY updated_at DESC LIMIT 1",
                (user_id, engine, birth_key)).fetchone()
            if row:
                con.execute("UPDATE conversations SET facts_json=?, reading=?, "
                            "updated_at=? WHERE id=?",
                            (facts_json, reading, now, row["id"]))
                con.commit()
                return conversation_get(row["id"], user_id)
        cur = con.execute(
            "INSERT INTO conversations(user_id, engine, birth_key, birth_json, "
            "facts_json, reading, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (user_id, engine, birth_key, birth_json, facts_json, reading, now, now))
        con.commit()
        return conversation_get(cur.lastrowid, user_id)
    finally:
        con.close()


def conversation_get(conv_id: int, user_id: int):
    """The conversation with its messages -- only for its owner."""
    con = _connect()
    try:
        row = con.execute("SELECT * FROM conversations WHERE id=? AND user_id=?",
                          (conv_id, user_id)).fetchone()
        if not row:
            return None
        msgs = con.execute(
            "SELECT role, content, words, created_at FROM messages "
            "WHERE conversation_id=? ORDER BY id", (conv_id,)).fetchall()
        d = dict(row)
        d["messages"] = [dict(m) for m in msgs]
        return d
    finally:
        con.close()


def conversations_list(user_id: int, limit: int = 50):
    """The user's discussions, newest activity first, with message counts and
    a small parsed birth summary for display."""
    import json as _json
    con = _connect()
    try:
        rows = con.execute(
            "SELECT c.id, c.engine, c.title, c.birth_json, c.created_at, "
            "c.updated_at, "
            "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id) AS n "
            "FROM conversations c WHERE c.user_id=? "
            "ORDER BY c.updated_at DESC, c.id DESC LIMIT ?", (user_id, limit)).fetchall()
        out = []
        for r in rows:
            try:
                b = _json.loads(r["birth_json"]) or {}
            except Exception:
                b = {}
            out.append({"id": r["id"], "engine": r["engine"],
                        "title": r["title"] or "", "messages": int(r["n"]),
                        "created_at": r["created_at"],
                        "updated_at": r["updated_at"],
                        "birth": {k: b.get(k) for k in
                                  ("year", "month", "day", "hour",
                                   "minute", "second", "place")}})
        return out
    finally:
        con.close()


def consent_record(email: str, version: str, ip: str):
    """Stamp the user row with proof of consent (DPDP: the Data Fiduciary
    must be able to demonstrate that consent was given, and to which
    version of the notice). Re-consent on a later sign-in overwrites the
    stamp with the newer version -- the latest agreement is what governs."""
    con = _connect()
    try:
        con.execute("UPDATE users SET consent_at=?, consent_version=?, "
                    "consent_ip=? WHERE email=?",
                    (int(time.time()), str(version)[:32], str(ip)[:64],
                     email.strip().lower()))
        con.commit()
    finally:
        con.close()


def history_delete_all(user_id: int) -> dict:
    """Erase every discussion the user has: all messages, and the
    conversations themselves (which carry the birth details, computed
    facts and readings). Word balance, account and payment/invoice
    records are deliberately untouched -- balance is what they paid for,
    and tax invoices must be retained under GST law.

    Returns the counts erased, for the confirmation message and the log."""
    con = _connect()
    try:
        convs = [r["id"] for r in con.execute(
            "SELECT id FROM conversations WHERE user_id=?", (user_id,))]
        msgs = 0
        if convs:
            marks = ",".join("?" * len(convs))
            msgs = con.execute(
                f"SELECT COUNT(*) c FROM messages "
                f"WHERE conversation_id IN ({marks})", convs).fetchone()["c"]
            con.execute(f"DELETE FROM messages "
                        f"WHERE conversation_id IN ({marks})", convs)
            con.execute("DELETE FROM conversations WHERE user_id=?", (user_id,))
        con.commit()
        return {"conversations": len(convs), "messages": int(msgs)}
    finally:
        con.close()


def message_add(conv_id: int, role: str, content: str, words: int = 0) -> int:
    """Store one message; returns its id."""
    now = int(time.time())
    con = _connect()
    try:
        cur = con.execute("INSERT INTO messages(conversation_id, role, content, words, "
                          "created_at) VALUES(?,?,?,?,?)",
                          (conv_id, role, content, words, now))
        con.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conv_id))
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def message_delete(message_id: int):
    """Remove a question that got no answer, so asking again does not leave
    it in the discussion twice."""
    con = _connect()
    try:
        con.execute("DELETE FROM messages WHERE id=?", (message_id,))
        con.commit()
    finally:
        con.close()


def conversation_set_title(conv_id: int, title: str):
    con = _connect()
    try:
        con.execute("UPDATE conversations SET title=? WHERE id=? AND title=''",
                    (title[:80], conv_id))
        con.commit()
    finally:
        con.close()


def recent_history(conv_id: int, max_turns: int = 12):
    """The last `max_turns` messages as [{'role','content'}], oldest first.
    This is the rolling window sent to the model -- the cost control."""
    con = _connect()
    try:
        rows = con.execute(
            "SELECT role, content FROM messages WHERE conversation_id=? "
            "ORDER BY id DESC LIMIT ?", (conv_id, max_turns)).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
    finally:
        con.close()


# ---------------- payments (word packs) ----------------

def payment_create(user_id: int, order_id: str, pack_id: str,
                   amount_paise: int, words: int,
                   buyer_state: str = "", buyer_gstin=None,
                   buyer_name=None, buyer_country=None, mode: str = "test"):
    """Record a freshly created Razorpay order awaiting payment. The billing
    fields (state / optional GSTIN / optional name; country when the buyer
    is outside India) are frozen here so the invoice later reflects exactly
    what the buyer declared at checkout. `mode` is 'live' or 'test' from
    the Razorpay key prefix -- it decides the invoice series (real SRN
    sequence vs watermarked TST sequence)."""
    con = _connect()
    try:
        con.execute("INSERT INTO payments(user_id, order_id, pack_id, "
                    "amount_paise, words, status, created_at, "
                    "buyer_state, buyer_gstin, buyer_name, buyer_country, "
                    "mode) VALUES(?,?,?,?,?,'created',?,?,?,?,?,?)",
                    (user_id, order_id, pack_id, amount_paise, words,
                     int(time.time()), buyer_state, buyer_gstin,
                     buyer_name, buyer_country, mode))
        con.commit()
    finally:
        con.close()


def payment_last_billing(user_id: int):
    """The billing details from the user's most recent order, for prefilling
    the checkout form on a repeat purchase. None if they've never ordered."""
    con = _connect()
    try:
        row = con.execute(
            "SELECT buyer_state, buyer_gstin, buyer_name, buyer_country "
            "FROM payments "
            "WHERE user_id=? AND buyer_state IS NOT NULL AND buyer_state != '' "
            "ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def payment_get_by_order(order_id: str):
    con = _connect()
    try:
        row = con.execute("SELECT * FROM payments WHERE order_id=?",
                          (order_id,)).fetchone()
        return dict(row) if row else None
    finally:
        con.close()


def payment_mark_paid(order_id: str, payment_id: str):
    """Credit a paid order EXACTLY ONCE, no matter how many times the browser
    verify and the Razorpay webhook both arrive (or retry). The atomic UPDATE
    ... WHERE status='created' is the claim: only one caller wins it; every
    other caller sees the order already paid and skips the credit.

    Returns {'ok': True, 'credited': bool, 'user_id', 'words', 'balance'}
    or None if the order is unknown."""
    now = int(time.time())
    con = _connect()
    try:
        cur = con.execute(
            "UPDATE payments SET status='paid', payment_id=?, paid_at=? "
            "WHERE order_id=? AND status='created'",
            (payment_id, now, order_id))
        if cur.rowcount == 1:
            row = con.execute("SELECT user_id, words FROM payments "
                              "WHERE order_id=?", (order_id,)).fetchone()
            con.execute("UPDATE users SET balance_words=balance_words+? "
                        "WHERE id=?", (row["words"], row["user_id"]))
            con.execute("INSERT INTO word_ledger(user_id, delta, reason, "
                        "created_at) VALUES(?,?,?,?)",
                        (row["user_id"], row["words"],
                         f"purchase:{order_id}", now))
            con.commit()
            bal = con.execute("SELECT balance_words FROM users WHERE id=?",
                              (row["user_id"],)).fetchone()["balance_words"]
            return {"ok": True, "credited": True, "user_id": row["user_id"],
                    "words": int(row["words"]), "balance": int(bal)}
        # Already paid (or unknown): report without crediting again.
        row = con.execute("SELECT user_id, words, status FROM payments "
                          "WHERE order_id=?", (order_id,)).fetchone()
        if not row:
            return None
        bal = con.execute("SELECT balance_words FROM users WHERE id=?",
                          (row["user_id"],)).fetchone()["balance_words"]
        return {"ok": True, "credited": False, "user_id": row["user_id"],
                "words": int(row["words"]), "balance": int(bal)}
    finally:
        con.close()
