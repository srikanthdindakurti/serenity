"""Make the app/ modules importable when running tests from tests/.
pytest and plain `python3 test_*.py` both pick this up if run from this dir,
since Python adds the script's directory to sys.path. For pytest, conftest.py
is auto-loaded."""
import os
import sys

_APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
if _APP not in sys.path:
    sys.path.insert(0, _APP)
