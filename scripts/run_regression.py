"""Clean, zero-masking regression runner for Windows PowerShell & CI (Task 14H Blocker C).

Why this exists:
  Python's `unittest` writes normal progress (`test_... ok`, `Ran N tests`, `OK`) to stderr.
  In Windows PowerShell 5.1, piping stderr via `2>&1 | Tee-Object` turns stderr lines into
  `NativeCommandError` (`RemoteException`), causing PowerShell to exit with code 1 even when
  Python's actual process exit code is 0.

This runner executes `unittest` directly in-process (or captures stdout+stderr faithfully),
writes the full verbatim log to `--output`, prints exact collected/passed/failed/errors/skipped
counts plus the REAL exit code, and exits with 0 ONLY when failed==0 and errors==0.
Never masks failures.
"""
from __future__ import annotations

import argparse
import io
import sys
import time
import unittest
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Run full unittest regression with faithful exit code.")
    parser.add_argument("--start-dir", default="tests", help="Test discovery root directory.")
    parser.add_argument("--pattern", default="test*.py", help="Test filename pattern.")
    parser.add_argument("--output", default=None, help="Optional file path to save full verbose test output.")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    start_path = root / args.start_dir
    for p in (str(root), str(start_path)):
        if p not in sys.path:
            sys.path.insert(0, p)

    loader = unittest.defaultTestLoader
    suite = loader.discover(start_dir=str(start_path), pattern=args.pattern, top_level_dir=str(start_path))
    total_collected = suite.countTestCases()

    buf = io.StringIO()
    started = time.perf_counter()
    runner = unittest.TextTestRunner(stream=buf, verbosity=2)
    result = runner.run(suite)
    elapsed = time.perf_counter() - started

    passed = result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped)
    exit_code = 0 if result.wasSuccessful() else 1

    summary_lines = [
        "",
        "=" * 70,
        "REGRESSION SUMMARY (VERBATIM — ZERO EXIT-CODE MASKING)",
        f"Total collected : {total_collected}",
        f"Tests run       : {result.testsRun}",
        f"Passed          : {passed}",
        f"Failed          : {len(result.failures)}",
        f"Errors          : {len(result.errors)}",
        f"Skipped         : {len(result.skipped)}",
        f"Elapsed seconds : {elapsed:.3f}",
        f"ACTUAL_EXIT_CODE: {exit_code}",
        "=" * 70,
    ]
    full_text = buf.getvalue() + "\n".join(summary_lines) + "\n"

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(full_text, encoding="utf-8")

    # Print concise summary to stdout (never stderr) so PowerShell 5.1 does not emit false NativeCommandError.
    print("\n".join(summary_lines), flush=True)
    if exit_code != 0:
        for test, tb in result.failures + result.errors:
            print(f"\nFAILURE/ERROR: {test}\n{tb}", flush=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
