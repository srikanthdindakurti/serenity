#!/usr/bin/env python3
"""Copies the KP engine from the kp-astrology package into app/.

The website and the package (https://github.com/srikanthdindakurti/kp-astrology)
run the same engine. Change it in the package, then:

    python tools/engine_from_package.py ../kp-astrology
    python tools/run_checks.py

With --check nothing is written; it fails if the two have drifted apart.
"""

import re
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
MODULES = {"engine": "kp_engine", "dasha": "kp_dasha", "significators": "kp_significators",
           "events": "kp_predict", "ranking": "kp_rank", "ruling": "kp_ruling",
           "horary": "kp_horary", "transit": "kp_transit"}

# The site keeps the ephemeris files in ephe/ beside app/, and its Vedic engine
# calls the library directly, in any thread: SE_EPHE_PATH covers those too.
OURS = '''    pathlib.Path(__file__).resolve().parent.parent / "ephe")
os.environ["SE_EPHE_PATH"] = EPHE_PATH
swe.set_ephe_path(EPHE_PATH)
'''
THEIRS = '''    pathlib.Path(__file__).resolve().parent / "ephe")
'''


def convert(name: str, text: str, version: str) -> str:
    if name == "engine":
        assert text.count(THEIRS) == 1
        text = text.replace(THEIRS, OURS)
    text = re.sub(r"^from \. import (\w+) as (\w+)$",
                  lambda m: f"import {MODULES[m[1]]} as {m[2]}", text, flags=re.M)
    for old, new in MODULES.items():
        text = text.replace(f"{old}.py", f"{new}.py")
    assert "from ." not in text and "import ." not in text, name
    return (f"# From kp-astrology {version}, {name}.py. Change it there; see "
            f"tools/engine_from_package.py.\n{text}")


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--check"]
    if len(args) != 1:
        print(__doc__)
        return 2
    src = Path(args[0]) / "src" / "kp_astrology"
    version = re.search(r'__version__ = "(.+)"', (src / "__init__.py").read_text())[1]
    differ = []
    for name, ours in MODULES.items():
        text = convert(name, (src / f"{name}.py").read_text(encoding="utf-8"), version)
        target = APP / f"{ours}.py"
        if "--check" not in sys.argv:
            target.write_text(text, encoding="utf-8", newline="\n")
        elif target.read_text(encoding="utf-8") != text:
            differ.append(target.name)
    print(f"differs from kp-astrology {version}: {', '.join(differ)}" if differ
          else f"the engine is that of kp-astrology {version}")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
