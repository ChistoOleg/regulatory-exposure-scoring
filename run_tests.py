#!/usr/bin/env python3
"""Run every test suite and print one summary.

    python3 run_tests.py           run all
    python3 run_tests.py -q        totals only

Each suite also runs on its own with plain python, and the whole set works under
pytest if it is installed. There are no test dependencies either way.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = os.path.join(HERE, "tests")

SUITES = [
    ("test_qualifier", "qualification logic, every verdict path"),
    ("test_datasources", "CSV, provider import, Apollo adapter"),
    ("test_enrichment", "SBTi, CBAM, EU ETS, name matching"),
    ("test_hubspot_sink", "HubSpot write back, offline"),
    ("test_pipeline", "the single entry point the AI HUB calls"),
    ("test_ets", "EEA ETS sector pressure, real data"),
    ("test_api", "HUB surface: pure functions, injected DB, derivations"),
    ("test_security", "regression tests for the security fixes"),
]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Run all test suites")
    p.add_argument("-q", "--quiet", action="store_true")
    args = p.parse_args(argv)

    total = passed = 0
    failed_suites = []
    print()
    for name, description in SUITES:
        path = os.path.join(TESTS, f"{name}.py")
        if not os.path.exists(path):
            print(f"  {name:<20} MISSING")
            failed_suites.append(name)
            continue
        proc = subprocess.run([sys.executable, path], capture_output=True, text=True)
        last = [line for line in proc.stdout.strip().split("\n") if "passed" in line]
        summary = last[-1].strip() if last else "no result"
        ok = proc.returncode == 0
        if not ok:
            failed_suites.append(name)
        try:
            got, want = summary.split()[0].split("/")
            passed += int(got)
            total += int(want)
        except (ValueError, IndexError):
            pass
        mark = "ok  " if ok else "FAIL"
        print(f"  {mark} {name:<20} {summary:<16} {description}")
        if not ok and not args.quiet:
            for line in proc.stdout.split("\n"):
                if line.startswith(("FAIL", "ERROR")):
                    print(f"         {line}")

    print(f"\n  {passed}/{total} tests passed across {len(SUITES)} suites")
    if failed_suites:
        print(f"  failing suites: {', '.join(failed_suites)}\n")
        return 1
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
