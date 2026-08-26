#!/usr/bin/env python3
"""Run paper-style checkpoint experiments with bounded parallelism.

The simulator and configuration are taken from this gem5 checkout.  Only the
kernel, disk image, and checkpoints default to the supplied PDIP-AE bundle.
"""

from __future__ import annotations

import argparse
import os
import signal
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


GEM5_ROOT = Path(__file__).resolve().parent
GEM5_BIN = GEM5_ROOT / "build/X86/gem5.fast"
GEM5_CONFIG = GEM5_ROOT / "gem5-configs/pdip-legacy-restore-x86.py"
CKPT_ROOT = Path("/data1/GB/pdip/PDIP-AE/x86.ckpts")
DEFAULT_OUT = GEM5_ROOT / "results/paper-parallel"
WORKLOADS = (
    "cassandra-new1", "verilator", "kafka.final", "finagle-http",
    "benchbase-tpcc2.no_security_features", "xalan-final",
    "tomcat.dacapo-new", "dotty", "speedometer2.0", "benchbase-ycsb",
    "benchbase-twitter", "benchbase-voter", "benchbase-smallbank",
    "benchbase-tatp", "benchbase-sibench", "benchbase-noop",
)
CONFIGS = ("fdip", "pdip")

_active: dict[int, subprocess.Popen[bytes]] = {}
_active_lock = threading.Lock()
_checkpoint_lock = threading.Lock()
_stopping = threading.Event()


def stop_process(proc: subprocess.Popen[bytes], force: bool = False) -> None:
    """Stop a gem5 process and every child in its process group."""
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL if force else signal.SIGTERM)
    except ProcessLookupError:
        return
    if not force:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            stop_process(proc, force=True)


def signal_handler(signum: int, _frame: object) -> None:
    if _stopping.is_set():
        return
    _stopping.set()
    print(f"received {signal.Signals(signum).name}; stopping gem5 jobs",
          file=sys.stderr, flush=True)
    with _active_lock:
        jobs = list(_active.values())
    for proc in jobs:
        stop_process(proc)


def command_for(args: argparse.Namespace, workload: str, config: str,
                output: Path, checkpoint_root: Path,
                simpoint_root: Path) -> list[str]:
    common = [
        str(args.gem5), f"--outdir={output}", str(args.config_script),
        "-n", "1", "--cpu-type", "DerivO3CPU",
        "--restore-with-cpu", "DerivO3CPU", "--mem-size", "8192MiB",
        "--kernel", str(args.checkpoints / "boot/vmlinux-final"),
        "--disk-image", str(args.checkpoints / "boot/ubuntu-image-new_x86_octane.img"),
        "--checkpoint-dir", str(checkpoint_root / workload), "-r", "1",
        "--caches", "--l2cache", "--l1i_size", "32kB", "--l1i_assoc", "8",
        "--l1d_assoc", "16", "--l2_size", "1MB",
        "--pdip-table-sets", "512", "--pdip-table-assoc", "8",
        "--btb-entries", "8192", "--l2-rp", "lru",
    ]
    if args.test_insts:
        common += ["--test-insts", str(args.test_insts)]
    else:
        common += ["--warmup-insts", "10000000", "--measurement-insts", "100000000"]
    if config == "fdip":
        return common + ["--paper-prefetcher", "fdip"]
    return common + ["--paper-prefetcher", "pdip"]


def prepare_checkpoint(args: argparse.Namespace, workload: str) -> tuple[Path, Path]:
    """Create an upgraded checkpoint copy and symlink its large data files."""
    source = args.checkpoints / workload
    candidates = sorted(path for path in source.glob("cpt.*") if path.is_dir())
    if len(candidates) != 1:
        raise RuntimeError(f"expected one checkpoint under {source}, found {len(candidates)}")
    root = args.out / ".paper-links"
    checkpoint_root = root / "checkpoints"
    simpoint_root = root / "simpoints" / workload
    link = checkpoint_root / workload / candidates[0].name
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink():
        link.unlink()
    if not link.exists():
        link.mkdir(exist_ok=True)
        for data_file in candidates[0].iterdir():
            target = link / data_file.name
            if target.exists() or target.is_symlink():
                continue
            if data_file.name == "m5.cpt":
                shutil.copy2(data_file, target)
                subprocess.run(
                    [sys.executable, str(GEM5_ROOT / "util/cpt_upgrader.py"),
                     "--no-backup", str(target)],
                    check=True,
                )
            else:
                target.symlink_to(data_file)
    simpoint_root.mkdir(parents=True, exist_ok=True)
    (simpoint_root / "results.simpts").write_text("0 0\n")
    (simpoint_root / "results.weights").write_text("1.0\n")
    return checkpoint_root, root / "simpoints"


def run_one(args: argparse.Namespace, workload: str, config: str) -> bool:
    if _stopping.is_set():
        return False
    output = args.out / workload / config
    output.mkdir(parents=True, exist_ok=True)
    stats = output / "stats.txt"
    if stats.is_file() and stats.stat().st_size and not args.force:
        print(f"[{workload}/{config}] SKIP existing stats", flush=True)
        return True
    if not (args.checkpoints / workload).is_dir():
        print(f"[{workload}/{config}] missing checkpoint directory",
              file=sys.stderr, flush=True)
        return False
    try:
        with _checkpoint_lock:
            checkpoint_root, simpoint_root = prepare_checkpoint(args, workload)
        command = command_for(args, workload, config, output,
                              checkpoint_root, simpoint_root)
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"[{workload}/{config}] FAILED: {error}", file=sys.stderr,
              flush=True)
        return False
    (output / "command.sh").write_text(
        " ".join(subprocess.list2cmdline([item]) for item in command) + "\n"
    )
    print(f"[{workload}/{config}] START", flush=True)
    env = os.environ.copy()
    env["M5_PATH"] = str(GEM5_ROOT)
    log = output / "gem5.log"
    proc = subprocess.Popen(
        command, cwd=GEM5_ROOT, env=env, stdout=log.open("w"),
        stderr=subprocess.STDOUT, start_new_session=True,
    )
    with _active_lock:
        _active[proc.pid] = proc
    try:
        try:
            proc.wait(timeout=args.timeout or None)
        except subprocess.TimeoutExpired:
            print(f"[{workload}/{config}] TIMEOUT; terminating process group",
                  file=sys.stderr, flush=True)
            stop_process(proc)
            return False
        if proc.returncode != 0:
            print(f"[{workload}/{config}] FAILED exit={proc.returncode}",
                  file=sys.stderr, flush=True)
            return False
        if "Exiting" not in log.read_text(errors="replace"):
            print(f"[{workload}/{config}] FAILED: no gem5 exit marker",
                  file=sys.stderr, flush=True)
            return False
        print(f"[{workload}/{config}] DONE", flush=True)
        return True
    finally:
        with _active_lock:
            _active.pop(proc.pid, None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=0,
                        help="Per-job timeout in seconds; 0 disables it.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--checkpoints", type=Path, default=CKPT_ROOT)
    parser.add_argument("--gem5", type=Path, default=GEM5_BIN)
    parser.add_argument("--config-script", type=Path, default=GEM5_CONFIG)
    parser.add_argument("--workload", action="append", choices=WORKLOADS)
    parser.add_argument("--config", action="append", choices=CONFIGS)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--test-insts", type=int, default=0,
                        help="Short restore test instead of paper intervals.")
    args = parser.parse_args()
    if args.jobs < 1 or args.timeout < 0:
        parser.error("--jobs must be positive and --timeout non-negative")
    for path in (args.gem5, args.config_script,
                 args.checkpoints / "boot/vmlinux-final",
                 args.checkpoints / "boot/ubuntu-image-new_x86_octane.img"):
        if not path.exists():
            parser.error(f"missing required path: {path}")
    workloads = args.workload or list(WORKLOADS)
    configs = args.config or list(CONFIGS)
    args.out.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    futures = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for workload in workloads:
            for config in configs:
                futures.append(pool.submit(run_one, args, workload, config))
        ok = all(future.result() for future in as_completed(futures))
    return 0 if ok and not _stopping.is_set() else 1


if __name__ == "__main__":
    raise SystemExit(main())
