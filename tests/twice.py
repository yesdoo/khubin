#!/usr/bin/env python3
"""pytest for GitHub's machines: a file in which something has failed gets a second chance alone. What fails again is wrong.

    python tests/twice.py -ra --timeout 300 -- -n 3 tests/driver        what stands behind -- is only for the first time

Many tests here are about time, and these machines are too slow for that now and then. Both rounds stand in the log, and what needed the second one is a
warning on the page of the run: it is shaky, and somebody has to find out why. A Python that has crashed gets no second chance: that is never about time."""
import os
import subprocess
import sys
from typing import Any

import pytest


class Failed:
    def __init__(self) -> None:
        self.tests: list[str] = []
        self.crashed = False

    def pytest_runtest_logreport(self, report: Any) -> None:
        if report.failed:
            self.tests.append(report.nodeid)
            self.crashed |= report.when not in ("setup", "call", "teardown")            # that is how xdist tells of a worker that has gone

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.tests.append(report.nodeid)


def main() -> int:
    sys.path[0] = os.getcwd()                           # as python -m pytest has it
    cut = sys.argv.index("--")
    always, first, failed = sys.argv[1:cut], sys.argv[cut + 1:], Failed()
    code = int(pytest.main([*always, *first], plugins=[failed]))
    if code != 1 or not failed.tests:                   # 1: tests have failed; anything else is worse
        return code
    if failed.crashed:
        print("\n\nPython itself has crashed: no second chance\n", flush=True)
        return code
    files = sorted({test.split("::")[0] for test in failed.tests})
    print(f"\n\nONCE MORE, ALONE: {' '.join(files)}\n", flush=True)
    code = subprocess.run([sys.executable, "-m", "pytest", *always, *files]).returncode
    for test in failed.tests if code == 0 else ():
        print(f"::warning title=Shaky::{test} failed at first", flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
