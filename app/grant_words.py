#!/usr/bin/env python3
"""
Serenity - grant free words to any email (admin utility).

USAGE (on the VPS):
    python3 /opt/serenity_kp/app/grant_words.py someone@example.com 5000

  - Creates the account if that email has never signed in; the words are
    waiting the first time they do.
  - Records every grant in the word ledger as 'admin_grant', so your books
    always distinguish gifts from free allowances and real purchases.
  - Pass a NEGATIVE number to take words back (never goes below zero):
        python3 grant_words.py someone@example.com -1000
  - Runs against the live database; no service restart needed. The new
    balance shows on the visitor's next page refresh.

CHECK a balance without changing it:  pass 0 as the amount.
"""

import os
import sys
import time
import sqlite3

DB_PATH = os.environ.get("SERENITY_DB", "/opt/serenity_kp/data/serenity.db")


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    email = sys.argv[1].strip().lower()      # sign-in normalises the same way
    try:
        words = int(sys.argv[2])
    except ValueError:
        print("The amount must be a whole number, e.g. 5000")
        sys.exit(1)

    now = int(time.time())
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=5000")
    try:
        row = con.execute("SELECT id, balance_words FROM users WHERE email=?",
                          (email,)).fetchone()
        if row:
            uid, before = row["id"], int(row["balance_words"])
            created = False
        else:
            uid = con.execute(
                "INSERT INTO users(email, balance_words, created_at) "
                "VALUES(?,0,?)", (email, now)).lastrowid
            before, created = 0, True

        delta = words if words >= 0 else -min(-words, before)
        if delta:
            con.execute("UPDATE users SET balance_words=balance_words+? "
                        "WHERE id=?", (delta, uid))
            con.execute("INSERT INTO word_ledger(user_id, delta, reason, "
                        "created_at) VALUES(?,?,?,?)",
                        (uid, delta, "admin_grant", now))
        con.commit()
        after = con.execute("SELECT balance_words FROM users WHERE id=?",
                            (uid,)).fetchone()["balance_words"]
    finally:
        con.close()

    if created:
        print(f"new account created for {email}")
    print(f"{email}: {before} -> {after} words ({delta:+d})")


if __name__ == "__main__":
    main()
