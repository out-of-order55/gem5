#!/usr/bin/env python3
"""Launch a gem5 experiment and keep a durable progress record.

The script is deliberately a thin process supervisor.  It does not know how
to construct a gem5 command; the command after ``--`` is run exactly as
provided.  The result directory is scanned for ``gem5.log``/``stats.txt``
pairs, so it works with the existing matrix runners as well as custom runners.

Typical use::

    python3 util/prefetch_reproduction/run_experiment.py run \
        --out results/prefetch_reproduction/06_running/example-20261007-210000 \
        --expected-runs 77 --jobs 16 -- \
        python3 util/prefetch_reproduction/run_prefetchers.py \
        --config fdip --config pdip --jobs 16 --out \
        results/prefetch_reproduction/06_running/example-20261007-210000

The foreground ``run`` command prints progress.  A detached run can be
observed with::

    python3 util/prefetch_reproduction/run_experiment.py status \
        --out results/prefetch_reproduction/06_running/example-20261007-210000 \
        --follow
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[2]
RUNNING_ROOT = ROOT / "results/prefetch_reproduction/06_running"
STATUS_NAME = "run-status.json"
COMMAND_NAME = "launch-command.sh"
LAUNCH_LOG_NAME = "launcher.log"
PROGRESS_LOG_NAME = "progress.log"
DEFAULT_MARKER = "end of SimPoint interval"
ERROR_RE = re.compile(
    r"(?:^|\s)(?:fatal|panic):|segmentation fault|terminated by signal|"
    r"\b(?:timeout|timed out|failed)\b",
    re.IGNORECASE,
)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def resolve_output(path: Path) -> Path:
    output = path.expanduser()
    if not output.is_absolute():
        output = ROOT / output
    output = output.resolve()
    try:
        output.relative_to(RUNNING_ROOT.resolve())
    except ValueError as error:
        raise ValueError(
            f"--out must be below {RUNNING_ROOT}; got {output}"
        ) from error
    if output == RUNNING_ROOT.resolve():
        raise ValueError("--out must name an experiment directory, not 06_running")
    return output


def require_preflight(output: Path) -> None:
    document = output / "EXPERIMENT.md"
    if not document.is_file() or not document.read_text(errors="replace").strip():
        raise ValueError(
            f"missing or empty preflight document: {document}; "
            "fill it from util/prefetch_reproduction/EXPERIMENT_TEMPLATE.md"
        )
    text = document.read_text(errors="replace")
    required_sections = (
        "## Identity and timing",
        "## Source and binary",
        "## Scope and launch",
        "## Statistics to validate",
        "## Formal acceptance gate",
    )
    missing_sections = [section for section in required_sections if section not in text]
    if missing_sections:
        raise ValueError(
            f"{document} is missing required sections: {', '.join(missing_sections)}"
        )
    required_fields = (
        "Experiment ID:", "Purpose:", "Hypothesis or question:",
        "Start time (ISO 8601 with timezone):", "Repository branch:",
        "Source commit:",
        "Binary path:", "Binary SHA256:", "Workload/SimPoint list:",
        "Warmup instructions:", "Measurement instructions:",
        "Per-workload timeout:", "Concurrency:", "Launch command:",
        "Smoke command:", "Expected completion marker:",
        "Expected values, bounds, or closure relations:",
        "Required completion marker for every workload:",
    )
    empty_fields = []
    for field in required_fields:
        match = re.search(rf"^-\s*{re.escape(field)}\s*(.*)$", text, re.MULTILINE)
        if match is None or not match.group(1).strip():
            empty_fields.append(field)
    if empty_fields:
        raise ValueError(
            f"{document} has unfilled preflight fields: {', '.join(empty_fields)}"
        )
    table_match = re.search(
        r"\| Statistic or DB field \|.*?\n\|[- |]+\|\n(?P<rows>(?:\|.*\n?)*)",
        text,
    )
    if table_match is None or not any(
            row.strip() and not set(row.strip()) <= {"|", "-", " "}
            for row in table_match.group("rows").splitlines()):
        raise ValueError(
            f"{document} has no statistic validation row; record a changed "
            "statistic or write an explicit None row"
        )


def atomic_write(path: Path, value: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(value, encoding="utf-8")
    temporary.replace(path)


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"{path} does not contain a JSON object")
    return value


def tail_lines(path: Path, count: int = 12) -> list[str]:
    try:
        return path.read_text(errors="replace").splitlines()[-count:]
    except OSError:
        return []


def log_state(log: Path, marker: str) -> str:
    if not log.is_file():
        return "pending"
    try:
        text = log.read_text(errors="replace")
    except OSError:
        return "incomplete"
    stats = log.with_name("stats.txt")
    if marker in text and stats.is_file() and stats.stat().st_size > 0:
        return "complete"
    if ERROR_RE.search(text):
        return "failed"
    return "incomplete"


def snapshot(output: Path, marker: str, expected: int | None) -> dict[str, Any]:
    runs: list[dict[str, Any]] = []
    for log in sorted(output.rglob("gem5.log")):
        relative = str(log.relative_to(output))
        state = log_state(log, marker)
        runs.append({
            "path": relative,
            "state": state,
            "log_bytes": log.stat().st_size if log.exists() else 0,
            "tail": tail_lines(log),
        })
    counts = {state: sum(item["state"] == state for item in runs)
              for state in ("complete", "failed", "incomplete", "pending")}
    discovered = len(runs)
    accounted = counts["complete"] + counts["failed"]
    pending = max(expected - accounted, 0) if expected is not None else 0
    return {
        "expected": expected,
        "discovered": discovered,
        "complete": counts["complete"],
        "failed": counts["failed"],
        "incomplete": counts["incomplete"],
        "pending": pending,
        "runs": runs,
    }


def process_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def load_status(output: Path) -> dict[str, Any]:
    return read_json(output / STATUS_NAME)


def save_status(output: Path, status: dict[str, Any]) -> None:
    status["updated_at"] = now()
    atomic_write(output / STATUS_NAME, json.dumps(status, indent=2, sort_keys=True) + "\n")


def format_progress(status: dict[str, Any]) -> str:
    progress = status.get("progress", {})
    expected = progress.get("expected")
    target = str(expected) if expected is not None else "?"
    return (
        f"[{status.get('updated_at', now())}] "
        f"state={status.get('state', 'unknown')} "
        f"complete={progress.get('complete', 0)}/{target} "
        f"discovered={progress.get('discovered', 0)} "
        f"incomplete={progress.get('incomplete', 0)} "
        f"failed={progress.get('failed', 0)} "
        f"pending={progress.get('pending', 0)}"
    )


def write_progress(output: Path, status: dict[str, Any], force: bool = False) -> None:
    line = format_progress(status)
    progress_log = output / PROGRESS_LOG_NAME
    previous = progress_log.read_text(errors="replace").splitlines()[-1:] if progress_log.is_file() else []
    if force or not previous or previous[0] != line:
        with progress_log.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        print(line, flush=True)


def update_progress(output: Path, status: dict[str, Any], force: bool = False) -> None:
    status["progress"] = snapshot(
        output, status["marker"], status.get("expected_runs")
    )
    save_status(output, status)
    write_progress(output, status, force=force)


def terminate_group(process: subprocess.Popen[Any], grace: float = 10.0) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def run_experiment(args: argparse.Namespace) -> int:
    output = resolve_output(args.out)
    require_preflight(output)
    if not args.command and not args.resume:
        raise ValueError("run requires a command after '--'")
    status_path = output / STATUS_NAME
    if status_path.exists() and not args.resume:
        raise ValueError(f"{status_path} already exists; use --resume to continue monitoring")
    if args.jobs < 1 or args.jobs > 16:
        raise ValueError("--jobs must be in the range 1..16")
    if not args.resume and (args.expected_runs is None or args.expected_runs < 1):
        raise ValueError("--expected-runs must be positive for a new run")
    if args.interval <= 0 or args.wall_timeout < 0:
        raise ValueError("--interval must be positive and --wall-timeout non-negative")
    output.mkdir(parents=True, exist_ok=True)

    if args.resume:
        status = load_status(output)
        if status.get("state") not in {"running", "incomplete"}:
            print(format_progress(status))
            return 0 if status.get("state") == "complete" else 1
        if not process_alive(status.get("pid")):
            status["state"] = "orphaned"
            update_progress(output, status, force=True)
            return 1
        return follow_existing(output, args.interval, args.wall_timeout)

    marker = args.marker
    status = {
        "schema": 1,
        "state": "starting",
        "experiment_dir": str(output),
        "command": args.command,
        "command_shell": shlex.join(args.command),
        "marker": marker,
        "expected_runs": args.expected_runs,
        "jobs": args.jobs,
        "interval_seconds": args.interval,
        "wall_timeout_seconds": args.wall_timeout,
        "pid": None,
        "started_at": now(),
        "updated_at": now(),
        "exit_code": None,
    }
    atomic_write(output / COMMAND_NAME,
                 "#!/bin/sh\nset -eu\nexec " + shlex.join(args.command) + "\n")
    (output / COMMAND_NAME).chmod(0o755)
    save_status(output, status)

    interrupted = {"signal": None}

    def stop_handler(signum: int, _frame: Any) -> None:
        interrupted["signal"] = signum

    previous_int = signal.signal(signal.SIGINT, stop_handler)
    previous_term = signal.signal(signal.SIGTERM, stop_handler)
    process: subprocess.Popen[Any] | None = None
    exit_code = -1
    try:
        with (output / LAUNCH_LOG_NAME).open("w", encoding="utf-8") as log:
            try:
                process = subprocess.Popen(
                    args.command,
                    cwd=ROOT,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as error:
                status["state"] = "failed"
                status["error"] = str(error)
                status["exit_code"] = exit_code
                status["ended_at"] = now()
                save_status(output, status)
                write_progress(output, status, force=True)
                raise
            status["pid"] = process.pid
            status["state"] = "running"
            save_status(output, status)
            deadline = (time.monotonic() + args.wall_timeout
                        if args.wall_timeout else None)
            while process.poll() is None:
                update_progress(output, status)
                if interrupted["signal"] is not None:
                    status["state"] = "stopping"
                    save_status(output, status)
                    terminate_group(process)
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    status["state"] = "timed_out"
                    save_status(output, status)
                    terminate_group(process)
                    break
                time.sleep(args.interval)
            exit_code = process.wait()
    finally:
        signal.signal(signal.SIGINT, previous_int)
        signal.signal(signal.SIGTERM, previous_term)

    status["exit_code"] = exit_code
    status["ended_at"] = now()
    # Rescan after the runner exits so a job that finished between polling
    # intervals is included in the final acceptance decision.
    status["progress"] = snapshot(
        output, status["marker"], status.get("expected_runs")
    )
    status["state"] = final_state(status, interrupted["signal"] is not None)
    save_status(output, status)
    write_progress(output, status, force=True)
    return 0 if status["state"] == "complete" else 1


def final_state(status: dict[str, Any], interrupted: bool = False) -> str:
    if interrupted or status.get("state") == "stopping":
        return "stopped"
    if status.get("state") == "timed_out":
        return "timed_out"
    progress = status.get("progress", {})
    if (status.get("exit_code") == 0 and progress.get("failed", 0) == 0
            and progress.get("incomplete", 0) == 0):
        expected = progress.get("expected")
        discovered = progress.get("discovered", 0)
        if discovered and (expected is None or progress.get("complete", 0) == expected):
            return "complete"
    return "incomplete"


def follow_existing(output: Path, interval: float, wall_timeout: float) -> int:
    status = load_status(output)
    started = time.monotonic()
    while True:
        pid = status.get("pid")
        alive = process_alive(pid)
        if status.get("state") == "running" and not alive:
            status["state"] = "orphaned"
        update_progress(output, status)
        if not alive:
            write_progress(output, status, force=True)
            return 0 if status.get("state") == "complete" else 1
        if wall_timeout and time.monotonic() - started >= wall_timeout:
            return 2
        time.sleep(interval)
        status = load_status(output)


def status_experiment(args: argparse.Namespace) -> int:
    output = resolve_output(args.out)
    status = load_status(output)
    if args.follow and status.get("state") in {"starting", "running", "stopping"}:
        return follow_existing(output, args.interval, args.wall_timeout)
    if args.json:
        status["progress"] = snapshot(
            output, status["marker"], status.get("expected_runs")
        )
        save_status(output, status)
        print(json.dumps(status, indent=2, sort_keys=True))
    else:
        update_progress(output, status, force=True)
        print(format_progress(status))
    return 0 if status.get("state") in {
        "starting", "running", "stopping", "complete"
    } else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    run = subparsers.add_parser("run", help="launch a runner and monitor it")
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--expected-runs", type=int,
                     help="exact number of workload/SimPoint jobs expected (required for a new run)")
    run.add_argument("--jobs", type=int, default=16)
    run.add_argument("--marker", default=DEFAULT_MARKER,
                     help="completion text required in each gem5.log")
    run.add_argument("--interval", type=float, default=30.0,
                     help="progress polling interval in seconds")
    run.add_argument("--wall-timeout", type=float, default=0.0,
                     help="supervisor timeout in seconds; 0 disables it")
    run.add_argument("--resume", action="store_true",
                     help="attach to an existing run-status.json")
    run.add_argument("command", nargs=argparse.REMAINDER,
                     help="runner command after '--'")
    run.set_defaults(handler=run_experiment)

    status = subparsers.add_parser("status", help="show or follow a recorded run")
    status.add_argument("--out", type=Path, required=True)
    status.add_argument("--follow", action="store_true")
    status.add_argument("--interval", type=float, default=30.0)
    status.add_argument("--wall-timeout", type=float, default=0.0)
    status.add_argument("--json", action="store_true")
    status.set_defaults(handler=status_experiment)
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if hasattr(args, "command"):
        args.command = list(args.command)
        if args.command[:1] == ["--"]:
            args.command = args.command[1:]
    try:
        return args.handler(args)
    except (OSError, ValueError) as error:
        print(f"run_experiment: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
