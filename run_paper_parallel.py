#!/usr/bin/env python3
"""Run paper-style checkpoint experiments with bounded parallelism.

The simulator and configuration are taken from this gem5 checkout.  Only the
kernel, disk image, and checkpoints default to the supplied PDIP-AE bundle.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


GEM5_ROOT = Path(__file__).resolve().parent
GEM5_BIN = GEM5_ROOT / "build/X86/gem5.fast"
GEM5_CONFIG = GEM5_ROOT / "configs/deprecated/example/fs.py"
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
                output: Path) -> list[str]:
    checkpoint = args.checkpoints / workload
    common = [
        str(args.gem5), f"--outdir={output}", str(args.config_script),
        "-s", "10000000", "-W", "10000000", "-I", "100000000",
        f"--kernel={args.checkpoints / 'boot/vmlinux-final'}",
        "--root-device=/dev/vda2", "--btb-entries=8192", "--ftqSize=24",
        f"--disk-image={args.checkpoints / 'boot/ubuntu-image-new_x86_octane.img'}",
        "--l2cache", "--l2_rp=LRU", "--emissary-retirement",
        "--emissary-enable-iq-empty", "--l2_size=1MB", "--l3cache",
        "--l3_size=2MB", "--l1i_size=32kB", "--l1i_assoc=8",
        "--l1d_assoc=16", "--cpu-type=DerivO3CPU", "--caches",
        "--bp-type=TAGE", f"--checkpoint-dir={checkpoint}", "-r", "1",
        "-n", "1", "--mem-size=8192MiB", "--disableApicTimerInterrupt",
        "--pdip-out-of-page", "--pdip-mispred-br-trigger",
        "--pdip-indirect-br-trigger", "--pdip-targets=2",
        "--pdip-next-n-lines=0", "--pdip-lookup-all-brs",
        "--pdip-tag-bits=10", "--pdip-compress-targets",
        "--pdip-compress-targets-range=4",
    ]
    if config == "fdip":
        return common + ["--fdip", "--preserve_ways=6"]
    return common + [
        "--fdip", "--preserve_ways=8", "--randomStarve",
        "--starveRandomnessPDIP=25", "--starveRandomness=3.125",
        "--enable-pdip", "--pdip-sets=512", "--pdip-assoc=8",
        "--randomStarvePDIP",
    ]


def run_one(args: argparse.Namespace, workload: str, config: str) -> bool:
    output = args.output / workload / config
    output.mkdir(parents=True, exist_ok=True)
    stats = output / "stats.txt"
    if stats.is_file() and stats.stat().st_size and not args.force:
        print(f"[{workload}/{config}] SKIP existing stats", flush=True)
        return True
    if not (args.checkpoints / workload).is_dir():
        print(f"[{workload}/{config}] missing checkpoint directory",
              file=sys.stderr, flush=True)
        return False
    command = command_for(args, workload, config, output)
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
    args.output.mkdir(parents=True, exist_ok=True)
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
