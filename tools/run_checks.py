#!/usr/bin/env python3
"""Runs every test and validator, each in its own process.

    python tools/run_checks.py
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VALIDATORS = ["check_ephemeris", "check_ayanamsa_isolation", "check_transit_windows",
              "check_pdf", "validate_kp", "validate_dasha", "validate_cusps",
              "validate_significators", "validate_vedic"]


def main() -> int:
    scripts = sorted((ROOT / "tests").glob("test_*.py"))
    scripts += [ROOT / "app" / f"{v}.py" for v in VALIDATORS]
    failed = []
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, SERENITY_DB=os.path.join(tmp, "test.db"), PYTHONUTF8="1")
        for s in scripts:
            r = subprocess.run([sys.executable, str(s)], cwd=s.parent, env=env,
                               capture_output=True, text=True, encoding="utf-8")
            print(f"[{'ok' if r.returncode == 0 else 'FAILED'}] {s.name}", flush=True)
            if r.returncode:
                failed.append(s.name)
                print(r.stdout[-1500:] + r.stderr[-1500:])
    print(f"\n{len(scripts) - len(failed)} of {len(scripts)} passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
