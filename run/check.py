"""Is the repo sound? One command that prints failures only.

From the repo root:
    .venv/Scripts/python.exe -m run.check --quick           # under a minute: before and during edits
    .venv/Scripts/python.exe -m run.check                   # everything: before a commit
    .venv/Scripts/python.exe -m run.check --quick --break   # must fail: heat constant +2 % in the reference check

Quick: lint, simulator tests except those marked `episode`, the 8 reference episodes at 25 C.
Full:  lint, all tests in 3 parts with a separate DATABASE_URL each, all 12 reference episodes, and SHA-256
       checksums of the finished data (runs/paper and runs/pi_logs, listed in runs/finished_data.sha256).

At most 3 simulation processes run at once. Exit code 0 = sound, 1 = something failed.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKSUMS = ROOT / "runs/finished_data.sha256"
FINISHED_DATA = ("runs/paper", "runs/pi_logs")

SIMULATOR_TESTS = (
    "tests/test_energy.py",
    "tests/test_thermal_model.py",
    "tests/test_fleet.py",
    "tests/test_dispatcher.py",
    "tests/test_cta_dispatch.py",
    "tests/test_event_gateway.py",
    "tests/test_dwell_estimate.py",
    "tests/test_episode_metrics.py",
    "tests/test_double_booking.py",
    "tests/test_fleet_tables.py",
    "tests/test_secondary_checks.py",
    "tests/test_confirmation_rules.py",
)
# Parts 1 and 2 of the full run, balanced by measured time. Part 3 is every test not named here, so a new test
# always runs; a renamed one makes its part fail.
SLOW_TESTS = (
    (
        "tests/test_allocators.py::test_scale_out_3_5_10_drones_reduces_wait_time",
        "tests/test_event_gateway.py::test_mission_end_and_battery_equal_the_shared_estimate_with_what_really_happened",
        "tests/test_dwell_estimate.py::test_a_report_far_in_the_future_changes_no_earlier_decision",
    ),
    (
        "tests/test_milp_and_experiments.py::test_paper_episode_cta_vs_insertion640_and_plotting_smoke",
        "tests/test_dwell_estimate.py::test_decisions_until_t_do_not_depend_on_what_happens_after_t",
        "tests/test_dwell_estimate.py::test_no_forecast_knows_what_the_drones_will_see",
        "tests/test_allocators.py::test_s6_burst_of_10_reports_both_allocators_serve_all",
    ),
)
TAIL_LINES = 40  # of a failing step's output

Step = tuple[str, list[str], dict[str, str]]  # name, arguments after "python -m", extra environment


def _pytest(name: str, args: list[str], db_dir: str) -> Step:
    url = f"sqlite:///{Path(db_dir) / (name.replace(' ', '_') + '.db')}"
    return name, ["pytest", "-q", "--tb=short", "-p", "no:cacheprovider", *args], {"DATABASE_URL": url}


def _run(step: Step) -> str | None:
    """None when the step passes, else its name and the end of its output."""
    name, args, env = step
    done = subprocess.run(
        [sys.executable, "-m", *args],
        cwd=ROOT,
        env={**os.environ, **env},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode == 0:
        return None
    tail = "\n".join(done.stdout.strip().splitlines()[-TAIL_LINES:])
    return f"FAILED {name} (exit {done.returncode})\n{tail}"


def _run_together(steps: list[Step]) -> list[str]:
    with ThreadPoolExecutor(len(steps)) as pool:
        return [failure for failure in pool.map(_run, steps) if failure]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def changed_data(checksums: Path = CHECKSUMS) -> list[str]:
    """Finished data files that are missing, new or different from `checksums` (git-ignored files are skipped)."""
    saved = {}
    for line in checksums.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        saved[name] = digest
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", *FINISHED_DATA],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    present = {name for name in listed.split("\0") if name and (ROOT / name).is_file()}
    problems = [f"missing: {name}" for name in saved.keys() - present]
    problems += [f"new: {name}" for name in present - saved.keys()]
    problems += [f"changed: {name}" for name in present & saved.keys() if _sha256(ROOT / name) != saved[name]]
    return sorted(problems)


def check(*, quick: bool, broken: bool = False) -> list[str]:
    """Every failure found, as printable text."""
    reference = ["run.reference_check", *(["--break"] if broken else [])]
    lint: Step = ("lint", ["ruff", "check", "."], {})
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as db_dir:
        if quick:
            return _run_together(
                [
                    lint,
                    _pytest("simulator tests", ["-m", "not episode", *SIMULATOR_TESTS], db_dir),
                    ("reference check", [*reference, "--quick", "--workers", "2"], {}),
                ]
            )
        failures = _run_together([lint])
        problems = changed_data()
        if problems:
            shown = "\n".join(problems[:TAIL_LINES])
            failures.append(f"FAILED finished data ({len(problems)} files differ from {CHECKSUMS.name})\n{shown}")
        rest = [arg for part in SLOW_TESTS for test in part for arg in ("--deselect", test)]
        parts = [*(list(part) for part in SLOW_TESTS), rest]
        failures += _run_together([_pytest(f"tests part {i}", args, db_dir) for i, args in enumerate(parts, 1)])
        failures += _run_together([("reference check", [*reference, "--workers", "3"], {})])
        return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the repo and print failures only.")
    parser.add_argument("--quick", action="store_true", help="lint, simulator tests and 8 reference episodes")
    parser.add_argument("--break", dest="broken", action="store_true", help="change one parameter; the check must fail")
    a = parser.parse_args()
    start = time.perf_counter()
    failures = check(quick=a.quick, broken=a.broken)
    print("\n\n".join(failures), end="\n\n" if failures else "")
    verdict = f"FAILED: {len(failures)} step(s)" if failures else "passed"
    print(f"{'quick' if a.quick else 'full'} check {verdict} ({time.perf_counter() - start:.0f} s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
