#!/usr/bin/env python3
"""
Stops keys, passwords, user data and personal details from being published.

    python tools/check_secrets.py            check every file git would publish
    python tools/check_secrets.py FOLDER     check every file in a folder

Prints the file and line of anything suspicious, never the value itself, and
exits with 1. To run it before every commit, copy tools/pre-commit to
.git/hooks/pre-commit.

Optional: put your own private words (an address, a phone number, a server
address), one per line, in a file called .private-words in your HOME folder.
They are looked for as well, ignoring case.
"""

import re
import subprocess
import sys
from pathlib import Path

RULES = [
    ("Google API key", r"AIza[0-9A-Za-z_\-]{30,}|\bAQ\.[0-9A-Za-z_\-]{30,}"),
    ("Anthropic key", r"sk-ant-[0-9A-Za-z_\-]{20,}"),
    ("OpenAI-style key", r"\bsk-[0-9A-Za-z_\-]{24,}"),
    ("Razorpay key", r"rzp_(?:live|test)_[0-9A-Za-z]{10,}"),
    ("GitHub token", r"\bgh[pousr]_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,}"),
    ("AWS key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("secret written in the code",
     r"(?i)[A-Z_]*(?:API_KEY|SECRET|PASS|PASSWORD|TOKEN|MEMBERS_CODE)\"?[ \t]*[=:,][ \t]*"
     r"[\"'](?![^\"']*test)[^\"'\s]{8,}[\"']"),   # made-up test keys say "test"
    ("GST number", r"\b\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]\b"),
    ("PAN", r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b"),
    ("Indian phone number", r"\+91[\s\-]?\d{5}[\s\-]?\d{5}\b"),
]
# KEY=value lines, checked in every file except Python code (PASS = 0 is not a secret)
SETTING = ("filled-in secret setting",
           r"(?m)^\s*(?:export\s+)?[A-Z_]*(?:API_KEY|SECRET|PASS|PASSWORD|TOKEN|KEY_ID|MEMBERS_CODE)"
           r"[ \t]*=[ \t]*[^\s#]\S*")
IP = re.compile(r"(?<![\w.=])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
LOCAL_IP = re.compile(r"^(?:127\.|0\.|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)")
BAD_NAME = re.compile(r"(?i)(^|/)\.env(\.(?!example$).*)?$|\.env$|\.(db|sqlite3?|pem|key|gpg|"
                      r"p12|pfx|gz|tar|zip|7z)$|\.db-|\.bak|backup_pass|(^|/)(data|backups)/")
BINARY = {".ttf", ".se1", ".png", ".jpg", ".ico", ".pdf"}


def files(argv):
    if argv:
        root = Path(argv[0]).resolve()
        return root, [p.relative_to(root).as_posix() for p in root.rglob("*")
                      if p.is_file() and ".git" not in p.relative_to(root).parts]
    root = Path(__file__).resolve().parent.parent
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         cwd=root, capture_output=True, check=True).stdout.decode()
    return root, [n for n in out.split("\0") if n and (root / n).is_file()]


def main() -> int:
    root, names = files(sys.argv[1:])
    words_file = Path.home() / ".private-words"
    words = []
    if words_file.is_file():
        words = [w.strip().lower() for w in words_file.read_text(encoding="utf-8").splitlines()
                 if w.strip()]
    found = []
    for name in sorted(names):
        if BAD_NAME.search(name):
            found.append(f"{name}: this kind of file must not be published")
        if Path(name).suffix.lower() in BINARY:
            continue
        text = (root / name).read_text(encoding="utf-8", errors="replace")
        line_of = lambda pos: text.count("\n", 0, pos) + 1
        for label, pattern in RULES + ([] if name.endswith(".py") else [SETTING]):
            for m in re.finditer(pattern, text):
                found.append(f"{name}:{line_of(m.start())}: {label}")
        for m in IP.finditer(text):
            if not LOCAL_IP.match(m.group()):
                found.append(f"{name}:{line_of(m.start())}: public server address")
        low = text.lower()
        for w in words:
            pos = low.find(w)
            if pos >= 0:
                found.append(f"{name}:{line_of(pos)}: a word from your .private-words file")
    for f in found:
        print("  " + f)
    print(f"{'STOP' if found else 'OK'}: {len(names)} files checked, {len(found)} problem(s).")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
