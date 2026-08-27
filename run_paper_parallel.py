#!/usr/bin/env python3
"""Run paper-style checkpoint experiments with bounded parallelism.

The simulator and configuration are taken from this gem5 checkout. Runtime
kernel, disk-image, and checkpoint inputs default to gem5-svr-bench.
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
GEM5_CONFIG = GEM5_ROOT / "gem5-configs/svr-simpoint-run-x86.py"
CKPT_ROOT = Path(os.environ.get("PDIP_CKPT_ROOT", "/data1/GB/gem5-svr-bench"))
DEFAULT_OUT = GEM5_ROOT / "results/paper-parallel"
FUNCTIONAL_OUT = GEM5_ROOT / "results/paper-functional"
WORKLOADS = (
    "cassandra-new1", "verilator", "kafka.final", "finagle-http",
    "benchbase-tpcc2.no_security_features", "xalan-final",
    "tomcat.dacapo-new", "dotty", "speedometer2.0", "benchbase-ycsb",
    "benchbase-twitter", "benchbase-voter", "benchbase-smallbank",
    "benchbase-tatp", "benchbase-sibench", "benchbase-noop",
)
CONFIGS = ("fdip", "pdip")
CHECKPOINT_KINDS = ("simpoint", "functional")
DEFAULT_WARMUP_INSTS = 10_000_000
DEFAULT_MEASUREMENT_INSTS = 100_000_000
GEM5_NAMES = {
    "cassandra-new1": "dacapo-cassandra", "verilator": "verilator",
    "kafka.final": "dacapo-kafka", "finagle-http": "renaissance-http",
    "benchbase-tpcc2.no_security_features": "benchbase-tpcc",
    "xalan-final": "dacapo-xalan", "tomcat.dacapo-new": "dacapo-tomcat",
    "dotty": "renaissance-dotty", "speedometer2.0": "speedometer2.0",
    "benchbase-ycsb": "benchbase-ycsb", "benchbase-twitter": "benchbase-twitter",
    "benchbase-voter": "benchbase-voter", "benchbase-smallbank": "benchbase-smallbank",
    "benchbase-tatp": "benchbase-tatp", "benchbase-sibench": "benchbase-sibench",
    "benchbase-noop": "benchbase-noop",
}


def source_paths(root: Path, workload: str,
                 checkpoint_kind: str = "simpoint") -> tuple[Path, Path, Path]:
    name = GEM5_NAMES[workload]
    family = (
        "amd64-java"
        if name.startswith(("benchbase-", "dacapo-", "renaissance-"))
        else "amd64"
    )
    if checkpoint_kind == "functional":
        checkpoint = root / "wkdir" / family / "checkpoints" / name
    else:
        checkpoint = root / "results" / family / "simpoint-checkpoints" / name
    return (checkpoint,
            root / "results" / family / "simpoint-clusters" / name,
            root / "wkdir" / family)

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
    _, _, wkdir = source_paths(
        args.checkpoints, workload, args.checkpoint_kind
    )
    common = [
        str(args.gem5), f"--outdir={output}", str(args.config_script),
        "--workload", GEM5_NAMES[workload], "--sid", "0",
        "--kernel", str(wkdir / "kernel"), "--disk", str(wkdir / "disk.img"),
        "--checkpoint-dir", str(checkpoint_root),
        "--simpoint-dir", str(simpoint_root),
        "--pdip-table-sets", "512", "--pdip-table-assoc", "8",
        "--btb-entries", "8192", "--l2-rp", "lru",
    ]
    if args.test_insts:
        common += ["--test-insts", str(args.test_insts)]
    else:
        common += [
            "--warmup-insts", str(args.warmup_insts),
            "--measurement-insts", str(args.measurement_insts),
        ]
    if config == "fdip":
        return common + ["--fdp"]
    return common + ["--pdip"]


def prepare_checkpoint(args: argparse.Namespace, workload: str) -> tuple[Path, Path]:
    """Return checkpoint and SimPoint roots expected by the runner config."""
    source, cluster_root, _ = source_paths(
        args.checkpoints, workload, args.checkpoint_kind
    )
    name = GEM5_NAMES[workload]
    if not source.is_dir():
        raise RuntimeError(f"no checkpoint under {source}")

    if args.checkpoint_kind == "simpoint":
        candidates = sorted(source.glob("cpt.SimPoint*"))
        if not candidates:
            raise RuntimeError(f"no SimPoint checkpoint under {source}")
        if not (cluster_root / "results.simpts").is_file() or not (
            cluster_root / "results.weights"
        ).is_file():
            raise RuntimeError(f"missing SimPoint metadata under {cluster_root}")
        return source.parent, cluster_root.parent

    required = ("m5.cpt", "board.pc.south_bridge.ide.disks.image.cow")
    pmem_files = tuple(source.glob("board.physmem.store*.pmem"))
    missing = [item for item in required if not (source / item).is_file()]
    if not pmem_files:
        missing.append("board.physmem.store*.pmem")
    if missing:
        raise RuntimeError(
            f"invalid functional checkpoint {source}: missing {', '.join(missing)}"
        )

    # The stdlib runner appends workload/cpt.SimPoint0 to --checkpoint-dir.
    # Stage only mutable metadata and the COW image; PMEM remains shared.
    staged_root = args.out / ".paper-links" / "functional-checkpoints"
    staged = staged_root / name / "cpt.SimPoint0"
    staged_pmem = tuple(staged.glob("board.physmem.store*.pmem"))
    if (
        not (staged / "m5.cpt").is_file()
        or not (staged / "board.pc.south_bridge.ide.disks.image.cow").is_file()
        or not staged_pmem
    ):
        if staged.exists():
            shutil.rmtree(staged)
        staged.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "m5.cpt", staged / "m5.cpt")
        shutil.copy2(
            source / "board.pc.south_bridge.ide.disks.image.cow",
            staged / "board.pc.south_bridge.ide.disks.image.cow",
        )
        for pmem in pmem_files:
            (staged / pmem.name).symlink_to(pmem.resolve())

    if (cluster_root / "results.simpts").is_file() and (
        cluster_root / "results.weights"
    ).is_file():
        return staged_root, cluster_root.parent

    # Functional checkpoints do not necessarily have SimPoint metadata. The
    # fixed paper intervals still need a weight entry for the runner config.
    fallback = args.out / ".paper-links" / "simpoints" / name
    fallback.mkdir(parents=True, exist_ok=True)
    (fallback / "results.simpts").write_text("0 0\n")
    (fallback / "results.weights").write_text("1.0\n")
    return staged_root, fallback.parent


def run_completed(output: Path, args: argparse.Namespace) -> bool:
    stats = output / "stats.txt"
    log = output / "gem5.log"
    if not stats.is_file() or not stats.stat().st_size or not log.is_file():
        return False
    text = log.read_text(errors="replace")
    marker = (
        "end of short instruction test"
        if args.test_insts else "end of SimPoint interval"
    )
    return marker in text and (args.test_insts or "Ran SimPoint" in text)


def run_one(args: argparse.Namespace, workload: str, config: str) -> bool:
    if _stopping.is_set():
        return False
    output = args.out / workload / config
    output.mkdir(parents=True, exist_ok=True)
    if run_completed(output, args) and not args.force:
        print(f"[{workload}/{config}] SKIP existing stats", flush=True)
        return True
    if not source_paths(args.checkpoints, workload,
                        args.checkpoint_kind)[0].is_dir():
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
        log_text = log.read_text(errors="replace")
        marker = (
            "end of short instruction test"
            if args.test_insts else "end of SimPoint interval"
        )
        if marker not in log_text or (not args.test_insts and "Ran SimPoint" not in log_text):
            print(f"[{workload}/{config}] FAILED: incomplete gem5 run",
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
    parser.add_argument(
        "--out", type=Path, default=None,
        help="Output directory (defaults to a separate directory per checkpoint kind).",
    )
    parser.add_argument("--checkpoints", type=Path, default=CKPT_ROOT)
    parser.add_argument("--gem5", type=Path, default=GEM5_BIN)
    parser.add_argument("--config-script", type=Path, default=GEM5_CONFIG)
    parser.add_argument(
        "--checkpoint-kind", choices=CHECKPOINT_KINDS, default="simpoint",
        help="Checkpoint source: SimPoint results or wkdir functional checkpoints.",
    )
    parser.add_argument("--workload", action="append", choices=WORKLOADS)
    parser.add_argument("--config", action="append", choices=CONFIGS)
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--warmup-insts", type=int, default=DEFAULT_WARMUP_INSTS,
        help="Warmup instructions per job (default: 10000000).",
    )
    parser.add_argument(
        "--measurement-insts", type=int, default=DEFAULT_MEASUREMENT_INSTS,
        help="Measurement instructions per job (default: 100000000).",
    )
    parser.add_argument("--test-insts", type=int, default=0,
                        help="Short restore test instead of paper intervals.")
    args = parser.parse_args()
    if args.jobs < 1 or args.timeout < 0:
        parser.error("--jobs must be positive and --timeout non-negative")
    if args.warmup_insts < 1 or args.measurement_insts < 1:
        parser.error("warmup and measurement instructions must be positive")
    if args.test_insts < 0:
        parser.error("test instructions must be non-negative")
    if args.test_insts and (
        args.warmup_insts != DEFAULT_WARMUP_INSTS
        or args.measurement_insts != DEFAULT_MEASUREMENT_INSTS
    ):
        parser.error("--test-insts cannot be combined with warmup/measurement options")
    if args.out is None:
        args.out = FUNCTIONAL_OUT if args.checkpoint_kind == "functional" else DEFAULT_OUT
    for path in (args.gem5, args.config_script):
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
