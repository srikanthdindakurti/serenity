"""
Serenity chat - sign-in layer (passwordless email codes).

Flow: visitor gives an email -> a 6-digit code is mailed to it
-> visitor types the code -> a 30-day session
cookie is issued. No passwords exist anywhere.

SMTP settings come from the environment (/etc/serenity.env):
SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS.
"""

import os
import re
import smtplib
from email.mime.text import MIMEText

import chat_db

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SITE_NAME = "Serenity"


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def valid_email(email: str) -> bool:
    return bool(email) and len(email) <= 254 and bool(_EMAIL_RE.match(email))


def _send_mail(to_addr: str, subject: str, body: str):
    host = os.environ.get("SMTP_HOST", "")
    port = int(os.environ.get("SMTP_PORT", "465"))
    user = os.environ.get("SMTP_USER", "")
    password = os.environ.get("SMTP_PASS", "")
    if not (host and user and password):
        raise RuntimeError("SMTP is not configured on the server")
    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = f"{SITE_NAME} <{user}>"
    msg["To"] = to_addr
    if port == 465:
        s = smtplib.SMTP_SSL(host, port, timeout=20)
    else:
        s = smtplib.SMTP(host, port, timeout=20)
        s.starttls()
    try:
        s.login(user, password)
        s.send_message(msg)
    finally:
        s.quit()


def request_code(email: str) -> dict:
    """Create and email a sign-in code. Returns {'ok': True} or
    {'ok': False, 'error': human-readable reason}."""
    email = normalize_email(email)
    if not valid_email(email):
        return {"ok": False, "error": "Please enter a valid email address."}
    if not chat_db.otp_can_send(email):
        return {"ok": False, "error": "Too many codes requested. "
                                      "Please wait a few minutes and try again."}
    code = chat_db.otp_create(email)
    body = (
        f"Your {SITE_NAME} sign-in code is:\n\n"
        f"    {code}\n\n"
        f"It expires in 10 minutes.\n\n"
        f"If you did not request this, you can safely ignore this email.\n"
    )
    try:
        _send_mail(email, f"Your {SITE_NAME} sign-in code: {code}", body)
    except Exception as e:
        print(f"[chat_auth] OTP mail send failed for {email}: {e}", flush=True)
        return {"ok": False, "error": "We could not send the email just now. "
                                      "Please try again in a moment."}
    return {"ok": True}


def verify_code(email: str, code: str) -> dict:
    """Verify the code; on success create the user (with the one-time free
    allowance if new) and a session. Returns
    {'ok': True, 'token': ..., 'email': ..., 'balance': ...} or an error."""
    email = normalize_email(email)
    code = (code or "").strip()
    if not valid_email(email) or not (code.isdigit() and len(code) == 6):
        return {"ok": False, "error": "That code doesn't look right."}
    if not chat_db.otp_verify(email, code):
        return {"ok": False, "error": "Incorrect or expired code. "
                                      "Please check it or request a new one."}
    user = chat_db.get_or_create_user(email)
    token = chat_db.session_create(user["id"])
    return {"ok": True, "token": token, "email": user["email"],
            "balance": chat_db.balance(user["id"])}
