#!/usr/bin/env python3
"""pytest for GitHub's machines: a file in which something has failed gets a second chance alone. What fails again is wrong.

    python tests/twice.py -ra --timeout 300 -- -n 3 tests/driver        what stands behind -- is only for the first time

Many tests here are about time, and these machines are too slow for that now and then. Both rounds stand in the log, so one can see what is shaky."""
import json
import subprocess
import sys
from pathlib import Path

FAILED = Path(".pytest_cache/v/cache/lastfailed")
cut = sys.argv.index("--")
always, first = [sys.executable, "-m", "pytest", *sys.argv[1:cut]], sys.argv[cut + 1:]
FAILED.unlink(missing_ok=True)
code = subprocess.run([*always, *first]).returncode
if code == 1 and FAILED.exists():                       # 1: tests have failed; anything else is worse
    files = sorted({test.split("::")[0] for test in json.loads(FAILED.read_text("utf-8"))})
    print(f"\n\nONCE MORE, ALONE: {' '.join(files)}\n", flush=True)
    code = subprocess.run([*always, *files]).returncode
sys.exit(code)
