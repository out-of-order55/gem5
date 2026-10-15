#!/usr/bin/env python3
"""Shared runner and SimPoint/statistics helpers for the PDIP figures."""

from __future__ import annotations

import csv
from datetime import datetime
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable


GEM5_ROOT = Path(os.environ.get('PDIP_REPO_ROOT', Path(__file__).resolve().parents[2]))
SVR_BENCH_ROOT = Path(os.environ.get(
    "PDIP_BENCH_ROOT", "/data1/GB/gem5-svr-bench"
))
# Historical results remain in the benchmark checkout; all workload inputs
# use the migrated data root by default.
BENCH_ROOT = SVR_BENCH_ROOT
GEM5_BIN = Path(os.environ.get("PDIP_GEM5_BIN", GEM5_ROOT / "build/X86/gem5.fast"))
GEM5_CONFIG = Path(os.environ.get(
    "PDIP_GEM5_CONFIG", GEM5_ROOT / "gem5-configs/svr-simpoint-run-x86.py"
))
PAPER_CKPT_ROOT = Path(os.environ.get(
    "PDIP_CKPT_ROOT", os.environ.get(
        "SERVER_WORKLOAD_ROOT", "/data2/cpu_workload/gem5/server_workload")
))

WORKLOADS = (
    "cassandra-new1",
    "verilator",
    "kafka.final",
    "finagle-http",
    "benchbase-tpcc2.no_security_features",
    "xalan-final",
    "tomcat.dacapo-new",
    "dotty",
    "speedometer2.0",
    "benchbase-ycsb",
    "benchbase-twitter",
    "benchbase-voter",
    "benchbase-smallbank",
    "benchbase-tatp",
    "benchbase-sibench",
    "benchbase-noop",
)

# Non-paper server workloads with native X86 runner definitions and functional
# checkpoints. Nodeapp variants are intentionally excluded: their service
# orchestration requires a separate direct-services flow.
NONPAPER_WORKLOADS = (
    "compression", "hashing", "libc", "mediawiki", "mediawiki-nginx",
    "proto", "stl", "swissmap", "tcmalloc",
)
RUNNER_WORKLOADS = WORKLOADS + NONPAPER_WORKLOADS

CHECKPOINT_KINDS = ("simpoint", "functional")


def figure_root(name: str, checkpoint_kind: str) -> Path:
    """Keep functional and SimPoint result matrices separate."""
    suffix = "" if checkpoint_kind == "simpoint" else "-functional"
    return GEM5_ROOT / f"results/prefetch_reproduction/{name}{suffix}"

PAPER_LABELS = {
    "cassandra-new1": "csndra",
    "verilator": "verilator",
    "kafka.final": "kafka",
    "finagle-http": "fngl",
    "benchbase-tpcc2.no_security_features": "tpcc",
    "xalan-final": "xln",
    "tomcat.dacapo-new": "tomcat",
    "dotty": "dotty",
    "speedometer2.0": "spm2",
    "benchbase-ycsb": "ycsb",
    "benchbase-twitter": "twitter",
    "benchbase-voter": "voter",
    "benchbase-smallbank": "sbank",
    "benchbase-tatp": "tatp",
    "benchbase-sibench": "sib",
    "benchbase-noop": "noop",
}

PAPER_ORDER = (
    "cassandra-new1", "tomcat.dacapo-new", "kafka.final", "xalan-final",
    "finagle-http", "dotty", "benchbase-tpcc2.no_security_features",
    "benchbase-ycsb", "benchbase-twitter", "benchbase-voter",
    "benchbase-smallbank", "benchbase-tatp", "benchbase-sibench",
    "benchbase-noop", "verilator", "speedometer2.0",
)


def paper_label(workload: str) -> str:
    return PAPER_LABELS.get(workload, workload)


def paper_workload_order(workloads: Iterable[str]) -> list[str]:
    available = set(workloads)
    return [workload for workload in PAPER_ORDER if workload in available]


def paper_rc() -> None:
    """Set the compact serif style used by the paper's plots."""
    import matplotlib
    matplotlib.rcParams.update({
        "font.family": "serif",
        "font.serif": ["Times New Roman", "DejaVu Serif"],
        "font.size": 7,
        "axes.labelsize": 8,
        "axes.titlesize": 8,
        "xtick.labelsize": 7,
        "ytick.labelsize": 7,
        "legend.fontsize": 7,
        "axes.linewidth": 0.6,
        "xtick.major.width": 0.5,
        "ytick.major.width": 0.5,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    })

GEM5_NAMES = {
    "cassandra-new1": "dacapo-cassandra",
    "verilator": "verilator",
    "kafka.final": "dacapo-kafka",
    "finagle-http": "finagle-http",
    "benchbase-tpcc2.no_security_features": "benchbase-tpcc",
    "xalan-final": "dacapo-xalan",
    "tomcat.dacapo-new": "dacapo-tomcat",
    "dotty": "dotty",
    "speedometer2.0": "speedometer2.0",
    "benchbase-ycsb": "benchbase-ycsb",
    "benchbase-twitter": "benchbase-twitter",
    "benchbase-voter": "benchbase-voter",
    "benchbase-smallbank": "benchbase-smallbank",
    "benchbase-tatp": "benchbase-tatp",
    "benchbase-sibench": "benchbase-sibench",
    "benchbase-noop": "benchbase-noop",
    **{name: name for name in NONPAPER_WORKLOADS},
}

# Names used by the paper -> keys in the vendored server workload config.
# Entries absent from this map are reported as unavailable and skipped.
PAPER_TO_GEM5 = {
    "cassandra-new1": "dacapo-cassandra",
    "verilator": "verilator",
    "kafka.final": "dacapo-kafka",
    "finagle-http": "renaissance-http",
    "benchbase-tpcc2.no_security_features": "benchbase-tpcc",
    "tomcat.dacapo-new": "dacapo-tomcat",
    "xalan-final": "dacapo-xalan",
    "dotty": "renaissance-dotty",
    "speedometer2.0": "speedometer2.0",
    "benchbase-ycsb": "benchbase-ycsb",
    "benchbase-twitter": "benchbase-twitter",
    "benchbase-voter": "benchbase-voter",
    "benchbase-smallbank": "benchbase-smallbank",
    "benchbase-tatp": "benchbase-tatp",
    "benchbase-sibench": "benchbase-sibench",
    "benchbase-noop": "benchbase-noop",
    **{name: name for name in NONPAPER_WORKLOADS},
}


def run_configs(
    output: Path,
    configs: Iterable[str],
    *,
    pdip_assoc: int = 8,
    pdip_sets: int = 512,
    # PDIP paper Table 1 / Figure 12 baseline.
    btb_entries: int = 8 * 1024,
    l2_rp: str = "lru",
    fec_monitor: bool = False,
    jobs: int = 16,
    timeout: int = 7200,
    force: bool = False,
    dry_run: bool = False,
    workloads: Iterable[str] | None = None,
    max_weight_only: bool = False,
    checkpoint_kind: str = "simpoint",
    test_insts: int = 0,
    warmup_insts: int = 10_000_000,
    measurement_insts: int = 100_000_000,
    simpoint_selection: dict[str, int] | None = None,
    fec_btb_entries: int | None = None,
    fec_btb_branch_policy: str = "all-direct",
    victim_btb_entries: int = 0,
    pdip_options: tuple[str, ...] = (),
) -> None:
    if checkpoint_kind not in CHECKPOINT_KINDS:
        raise ValueError(f"unknown checkpoint kind: {checkpoint_kind}")
    if test_insts < 0 or warmup_insts < 1 or measurement_insts < 1:
        raise ValueError("warmup_insts and measurement_insts must be positive")
    if workloads is not None:
        selected_workloads = list(workloads)
    elif simpoint_selection is not None:
        selected_workloads = list(simpoint_selection)
    else:
        selected_workloads = list(WORKLOADS)
    if simpoint_selection is not None:
        missing_points = [name for name in selected_workloads if name not in simpoint_selection]
        if missing_points:
            raise ValueError(
                "quick-point selection has no SimPoint for: "
                + ", ".join(missing_points)
            )
    selected_configs = list(configs)
    selected_workloads = (max_weight_workloads(selected_workloads)
                          if max_weight_only else selected_workloads)
    unavailable = []
    for name in selected_workloads:
        try:
            _checkpoint_source(name, checkpoint_kind)
        except RuntimeError:
            unavailable.append(name)
    if unavailable and (workloads is not None or simpoint_selection is not None):
        raise RuntimeError("missing checkpoints under " + str(PAPER_CKPT_ROOT)
                           + ": " + ", ".join(unavailable))
    for name in unavailable:
        print(f"[{name}] SKIP: no equivalent workload in gem5-configs", file=sys.stderr)
    selected_workloads = [name for name in selected_workloads
                          if name not in unavailable]
    if not selected_workloads:
        raise RuntimeError("no runnable checkpoints under " + str(PAPER_CKPT_ROOT))
    if dry_run:
        checkpoint_root, simpoint_root = prepare_paper_inputs(
            output, selected_workloads, checkpoint_kind
        )
        for workload in selected_workloads:
            for config in selected_configs:
                simpoint_id = (simpoint_selection or {}).get(workload, 0)
                print(" ".join(command_for_paper(
                    output, workload, config, checkpoint_root, simpoint_root,
                    pdip_sets, pdip_assoc, btb_entries, l2_rp, fec_monitor,
                    checkpoint_kind, test_insts, warmup_insts, measurement_insts,
                    simpoint_id=simpoint_id,
                    fec_btb_entries=fec_btb_entries,
                    fec_btb_branch_policy=fec_btb_branch_policy,
                    victim_btb_entries=victim_btb_entries,
                    pdip_options=pdip_options,
                )))
        return

    output.mkdir(parents=True, exist_ok=True)
    checkpoint_root, simpoint_root = prepare_paper_inputs(
        output, selected_workloads, checkpoint_kind
    )
    task_list = [
        (workload, config, (simpoint_selection or {}).get(workload, 0))
        for workload in selected_workloads for config in selected_configs
    ]
    failures = run_paper_tasks(
        output, task_list, checkpoint_root, simpoint_root,
        pdip_sets, pdip_assoc, btb_entries, l2_rp, fec_monitor,
        jobs_limit=jobs,
        timeout=timeout, force=force,
        checkpoint_kind=checkpoint_kind,
        test_insts=test_insts,
        warmup_insts=warmup_insts,
        measurement_insts=measurement_insts,
        fec_btb_entries=fec_btb_entries,
        fec_btb_branch_policy=fec_btb_branch_policy,
        victim_btb_entries=victim_btb_entries,
        pdip_options=pdip_options,
    )
    if failures:
        raise RuntimeError(f"{failures} paper gem5 jobs failed or were cancelled")


_active_processes: dict[int, subprocess.Popen[bytes]] = {}
_active_lock = threading.Lock()
_stop_event = threading.Event()


def _terminate_process_group(process: subprocess.Popen[bytes], force: bool = False) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
    except ProcessLookupError:
        return
    if not force:
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _terminate_process_group(process, force=True)


def _stop_all(signum: int, _frame: object) -> None:
    if _stop_event.is_set():
        return
    _stop_event.set()
    print(f"received {signal.Signals(signum).name}; terminating gem5 jobs",
          file=sys.stderr, flush=True)
    with _active_lock:
        processes = list(_active_processes.values())
    for process in processes:
        _terminate_process_group(process)


def checkpoint_directory(workload: str, checkpoint_kind: str = "simpoint") -> Path:
    """Resolve migrated, legacy checkout, or direct paper-bundle layouts."""
    if checkpoint_kind not in CHECKPOINT_KINDS:
        raise RuntimeError(f"unknown checkpoint kind: {checkpoint_kind}")
    gem5_workload = PAPER_TO_GEM5[workload]
    migrated = (PAPER_CKPT_ROOT / "checkpoints" / checkpoint_kind
                / family(workload) / gem5_workload)
    if migrated.is_dir():
        return migrated
    if checkpoint_kind == "functional":
        source = (PAPER_CKPT_ROOT / "wkdir" / family(workload)
                  / "checkpoints" / gem5_workload)
        if not source.is_dir():
            source = PAPER_CKPT_ROOT / workload
        return source
    source = PAPER_CKPT_ROOT / workload
    if not source.is_dir():
        source = (
            PAPER_CKPT_ROOT / "results" / family(workload)
            / "simpoint-checkpoints" / gem5_workload
        )
    if not source.is_dir() and gem5_workload != GEM5_NAMES[workload]:
        source = (PAPER_CKPT_ROOT / "results" / family(workload)
                  / "simpoint-checkpoints" / GEM5_NAMES[workload])
    return source


def _checkpoint_source(workload: str, checkpoint_kind: str = "simpoint") -> Path:
    source = checkpoint_directory(workload, checkpoint_kind)
    if checkpoint_kind == "functional":
        if source.is_dir() and (source / "m5.cpt").is_file():
            return source
        raise RuntimeError(f"no functional checkpoint found under {source}")
    candidates = sorted(path for path in source.glob("cpt.*") if path.is_dir())
    if not candidates:
        raise RuntimeError(f"no checkpoint found under {source}")
    # The external SVR benchmark checkout normally has several SimPoints;
    # the figure scripts use the first representative unless a direct paper
    # bundle supplies exactly one checkpoint.
    if len(candidates) > 1:
        preferred = source / "cpt.SimPoint0"
        if preferred.is_dir():
            return preferred
        return candidates[0]
    return candidates[0]


def checkpoint_source(workload: str, checkpoint_kind: str = "simpoint") -> Path | None:
    """Return an external checkpoint source when the workload is available."""
    try:
        return _checkpoint_source(workload, checkpoint_kind)
    except RuntimeError:
        return None


def _workload_input(name: str, filename: str) -> Path:
    is_kernel = filename == "vmlinux-final"
    migrated = PAPER_CKPT_ROOT / ("kernel" if is_kernel else "disk")
    if migrated.is_dir():
        return migrated / family(name) / ("kernel" if is_kernel else "disk.img")
    direct = PAPER_CKPT_ROOT / "boot" / filename
    if direct.is_file():
        return direct
    legacy_root = PAPER_CKPT_ROOT if (PAPER_CKPT_ROOT / "wkdir").is_dir() else SVR_BENCH_ROOT
    return legacy_root / "wkdir" / family(name) / (
        "kernel" if is_kernel else "disk.img"
    )


def simpoint_directory(workload: str) -> Path:
    gem5_workload = PAPER_TO_GEM5[workload]
    migrated = (PAPER_CKPT_ROOT / "simpoints" / "clusters"
                / family(workload) / gem5_workload)
    if migrated.is_dir():
        return migrated
    return (PAPER_CKPT_ROOT / "results" / family(workload)
            / "simpoint-clusters" / gem5_workload)


def prepare_paper_inputs(
    output: Path, workloads: Iterable[str], checkpoint_kind: str = "simpoint"
) -> tuple[Path, Path]:
    """Prepare SimPoint or functional checkpoints for the common runner."""
    if checkpoint_kind not in CHECKPOINT_KINDS:
        raise ValueError(f"unknown checkpoint kind: {checkpoint_kind}")
    links = output / ".paper-links"
    checkpoint_root = links / "checkpoints"
    simpoint_root = links / "simpoints"
    for workload in workloads:
        source = _checkpoint_source(workload, checkpoint_kind)
        gem5_workload = PAPER_TO_GEM5[workload]
        if checkpoint_kind == "functional":
            required = ("m5.cpt", "board.pc.south_bridge.ide.disks.image.cow")
            pmem_files = tuple(source.glob("board.physmem.store*.pmem"))
            missing = [item for item in required if not (source / item).is_file()]
            if not pmem_files:
                missing.append("board.physmem.store*.pmem")
            if missing:
                raise RuntimeError(
                    f"invalid functional checkpoint {source}: missing {', '.join(missing)}"
                )
            staged = checkpoint_root / gem5_workload / "cpt.SimPoint0"
            if (not (staged / "m5.cpt").is_file()
                    or not (staged / "board.pc.south_bridge.ide.disks.image.cow").is_file()
                    or not list(
                staged.glob("board.physmem.store*.pmem")
            )):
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
        simpoint = simpoint_root / gem5_workload
        simpoint.mkdir(parents=True, exist_ok=True)
        (simpoint / "results.simpts").write_text("0 0\n")
        (simpoint / "results.weights").write_text("1.0\n")
    return checkpoint_root, simpoint_root


def config_flags(config: str) -> tuple[str, ...]:
    if config == "crft":
        return ("--fdp", "--crft")
    if config == "crft-physical":
        return ("--fdp", "--crft", "--crft-physical-requests")
    if config == "pdip-monitor":
        return ("--pdip-monitor-only",)
    if config == "fdip":
        return ("--fdp",)
    if config == "pdip":
        return ("--pdip",)
    if config == "pdip-fec-btb":
        return ("--pdip",)
    if config == "eip":
        # PDIP Figure 12 compares against EIP(46), the 4K-entry
        # storage-limited configuration, not EIP-Analytical/8K.
        return ("--eip", "4k")
    if config == "udp-uftq":
        return ("--udp", "--uftq")
    if config == "udp":
        return ("--udp",)
    if config == "d-jolt":
        return ("--d-jolt",)
    if config == "pure-d-jolt":
        return ("--pure-d-jolt",)
    raise ValueError(f"unknown paper prefetcher configuration: {config}")


def command_for_paper(
    output: Path,
    workload: str,
    config: str,
    checkpoint_root: Path,
    simpoint_root: Path,
    pdip_sets: int,
    pdip_assoc: int,
    btb_entries: int,
    l2_rp: str,
    fec_monitor: bool,
    checkpoint_kind: str = "simpoint",
    test_insts: int = 0,
    warmup_insts: int = 10_000_000,
    measurement_insts: int = 100_000_000,
    simpoint_id: int = 0,
    fec_btb_entries: int | None = None,
    fec_btb_branch_policy: str = "all-direct",
    victim_btb_entries: int = 0,
    pdip_options: tuple[str, ...] = (),
) -> list[str]:
    run_output = output / workload / config / f"simpoint-{simpoint_id}"
    gem5_workload = PAPER_TO_GEM5[workload]
    if checkpoint_kind == "functional":
        checkpoint_dir = output / ".paper-links" / "checkpoints"
    else:
        source = _checkpoint_source(workload)
        # svr-simpoint-run-x86.py appends <workload>/cpt.SimPoint<sid>.
        checkpoint_dir = source.parent.parent
    cluster = simpoint_directory(workload)
    simpoint_dir = (simpoint_root if checkpoint_kind == "functional"
                    else cluster.parent if cluster.is_dir() else simpoint_root)
    command = [
        str(GEM5_BIN), f"--outdir={run_output}", str(GEM5_CONFIG),
        "--workload", gem5_workload, "--sid", str(simpoint_id),
        "--kernel", str(_workload_input(workload, "vmlinux-final")),
        "--disk", str(_workload_input(workload, "ubuntu-image-new_x86_octane.img")),
        "--checkpoint-dir", str(checkpoint_dir),
        "--simpoint-dir", str(simpoint_dir),
        "--pdip-table-sets", str(pdip_sets), "--pdip-table-assoc", str(pdip_assoc),
        *[option.replace("@RUN_OUTPUT@", str(run_output / "pdip-debug.sqlite"))
                 .replace("@MSHR_DB@", str(run_output / "mshr-trace"))
          for option in pdip_options],
        "--btb-entries", str(btb_entries), "--l2-rp", l2_rp,
        *config_flags(config),
    ]
    if victim_btb_entries:
        command += ["--victim-btb-entries", str(victim_btb_entries)]
    if test_insts:
        command += ["--test-insts", str(test_insts)]
    else:
        command += [
            "--warmup-insts", str(warmup_insts),
            "--measurement-insts", str(measurement_insts),
        ]
    if fec_monitor:
        command.append("--fec-monitor")
    if config == "pdip-monitor":
        command.extend(("--pdip-debug-db",
                        str(run_output / "pdip-debug.sqlite")))
    if config == "pdip-fec-btb":
        if fec_btb_entries is None:
            raise ValueError("pdip-fec-btb requires fec_btb_entries")
        command += ["--fec-btb", "--fec-btb-entries", str(fec_btb_entries)]
        command += ["--fec-btb-branch-policy", fec_btb_branch_policy]
    return command


def _run_paper_job(output: Path, workload: str, config: str,
                   checkpoint_root: Path, simpoint_root: Path,
                   pdip_sets: int, pdip_assoc: int, btb_entries: int,
                   l2_rp: str, fec_monitor: bool, timeout: int,
                   force: bool, checkpoint_kind: str = "simpoint",
                   test_insts: int = 0, warmup_insts: int = 10_000_000,
                   measurement_insts: int = 100_000_000,
                   simpoint_id: int = 0,
                   fec_btb_entries: int | None = None,
                   fec_btb_branch_policy: str = "all-direct",
                   victim_btb_entries: int = 0,
                   pdip_options: tuple[str, ...] = ()) -> bool:
    if _stop_event.is_set():
        return False
    run_output = output / workload / config / f"simpoint-{simpoint_id}"
    stats = run_output / "stats.txt"
    log_path = run_output / "gem5.log"
    completion_marker = (
        "end of short instruction test" if test_insts
        else "end of SimPoint interval"
    )
    completed = (
        stats.is_file() and stats.stat().st_size
        and log_path.is_file()
        and completion_marker in log_path.read_text(errors="replace")
    )
    if completed and not force:
        print(f"[{workload}/{config}] SKIP existing stats", flush=True)
        return True
    run_output.mkdir(parents=True, exist_ok=True)
    command = command_for_paper(
        output, workload, config, checkpoint_root, simpoint_root,
        pdip_sets, pdip_assoc, btb_entries, l2_rp, fec_monitor,
        checkpoint_kind, test_insts, warmup_insts, measurement_insts,
        simpoint_id=simpoint_id,
        fec_btb_entries=fec_btb_entries,
        fec_btb_branch_policy=fec_btb_branch_policy,
        victim_btb_entries=victim_btb_entries,
        pdip_options=pdip_options,
    )
    (run_output / "command.sh").write_text(
        " ".join(subprocess.list2cmdline([part]) for part in command) + "\n"
    )
    (run_output / "command.json").write_text(json.dumps(command, indent=2) + "\n")
    print(f"[{workload}/{config}] START", flush=True)
    env = os.environ.copy()
    env["M5_PATH"] = str(GEM5_ROOT)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    timer = time.monotonic()
    timed_out = False
    with log_path.open("w") as log:
        process = subprocess.Popen(
            ["/usr/bin/time", "-v", "-o", str(run_output / "time.txt"), *command],
            cwd=GEM5_ROOT, env=env, stdout=log,
            stderr=subprocess.STDOUT, start_new_session=True,
        )
        with _active_lock:
            _active_processes[process.pid] = process
        (run_output / "process.json").write_text(json.dumps({
            "pid": process.pid, "process_group": process.pid,
            "started_at": started,
        }, indent=2) + "\n")
        try:
            try:
                process.wait(timeout=timeout or None)
            except subprocess.TimeoutExpired:
                timed_out = True
                print(f"[{workload}/{config}] TIMEOUT; terminating process group",
                      file=sys.stderr, flush=True)
                _terminate_process_group(process)
                return False
            if process.returncode != 0:
                print(f"[{workload}/{config}] FAILED exit={process.returncode}",
                      file=sys.stderr, flush=True)
                return False
        finally:
            with _active_lock:
                _active_processes.pop(process.pid, None)
            (run_output / "exit-status.json").write_text(json.dumps({
                "pid": process.pid, "exit_code": process.returncode,
                "timed_out": timed_out, "cancelled": _stop_event.is_set(),
                "started_at": started,
                "ended_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "wall_seconds": time.monotonic() - timer,
                "complete": process.returncode == 0 and not timed_out
                and not _stop_event.is_set()
                and completion_marker in log_path.read_text(errors="replace")
                and stats.is_file() and stats.stat().st_size > 0,
            }, indent=2) + "\n")
    text = log_path.read_text(errors="replace")
    marker = "end of short instruction test" if test_insts else "end of SimPoint interval"
    if marker not in text:
        print(f"[{workload}/{config}] FAILED: missing completion marker",
              file=sys.stderr, flush=True)
        return False
    if not stats.is_file() or not stats.stat().st_size:
        print(f"[{workload}/{config}] FAILED: missing stats.txt",
              file=sys.stderr, flush=True)
        return False
    print(f"[{workload}/{config}] DONE", flush=True)
    return True


def run_paper_tasks(
    output: Path, task_list: list[tuple[str, str] | tuple[str, str, int]], checkpoint_root: Path,
    simpoint_root: Path, pdip_sets: int, pdip_assoc: int, btb_entries: int,
    l2_rp: str, fec_monitor: bool, jobs_limit: int, timeout: int,
    force: bool,
    checkpoint_kind: str = "simpoint",
    test_insts: int = 0,
    warmup_insts: int = 10_000_000,
    measurement_insts: int = 100_000_000,
    fec_btb_entries: int | None = None,
    fec_btb_branch_policy: str = "all-direct",
    victim_btb_entries: int = 0,
    pdip_options: tuple[str, ...] = (),
) -> int:
    _stop_event.clear()
    signal.signal(signal.SIGINT, _stop_all)
    signal.signal(signal.SIGTERM, _stop_all)
    failures = 0
    with ThreadPoolExecutor(max_workers=jobs_limit) as executor:
        futures = [executor.submit(
            _run_paper_job, output, task[0], task[1], checkpoint_root,
            simpoint_root, pdip_sets, pdip_assoc, btb_entries, l2_rp,
            fec_monitor, timeout, force,
            checkpoint_kind,
            test_insts,
            warmup_insts,
            measurement_insts,
            task[2] if len(task) > 2 else 0,
            fec_btb_entries=fec_btb_entries,
            fec_btb_branch_policy=fec_btb_branch_policy,
            victim_btb_entries=victim_btb_entries,
            pdip_options=pdip_options,
        ) for task in task_list]
        for future in as_completed(futures):
            try:
                if not future.result():
                    failures += 1
            except Exception as error:
                print(f"paper gem5 worker failed: {error}", file=sys.stderr)
                failures += 1
    return failures


def max_weight_workloads(workloads: Iterable[str]) -> list[str]:
    # The supplied paper bundle has one checkpoint per workload.  Keep all
    # selected workloads; each is already a single SimPoint representative.
    return list(workloads)


def stats_blocks(path: Path) -> list[dict[str, float]]:
    blocks: list[dict[str, float]] = []
    current: dict[str, float] | None = None
    for line in path.read_text(errors="replace").splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line:
            if current is not None:
                blocks.append(current)
            current = None
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2:
                try:
                    current[fields[0]] = float(fields[1])
                except ValueError:
                    pass
    return blocks


def last_value(stats: dict[str, float], suffix: str) -> float | None:
    values = [value for key, value in stats.items() if key.endswith(suffix)]
    return values[-1] if values else None


def sum_values(stats: dict[str, float], suffix: str) -> float | None:
    values = [value for key, value in stats.items() if key.endswith(suffix)]
    return sum(values) if values else None


def measurement(run_dir: Path) -> dict[str, float] | None:
    stats_path = run_dir / "stats.txt"
    if not stats_path.is_file():
        return None
    blocks = stats_blocks(stats_path)
    return blocks[-1] if blocks else None


def family(workload: str) -> str:
    gem5_workload = PAPER_TO_GEM5[workload]
    return ("amd64-java" if gem5_workload.startswith(
        ("benchbase-", "dacapo-", "renaissance-")
    ) else "amd64")


def weights(workload: str) -> dict[int, float]:
    path = simpoint_directory(workload) / "results.weights"
    result: dict[int, float] = {}
    if not path.is_file():
        # The paper checkpoint bundle supplies one representative checkpoint
        # per workload rather than the gem5-svr-bench SimPoint cluster files.
        return {0: 1.0}
    for line in path.read_text().splitlines():
        fields = line.split()
        if len(fields) == 2:
            try:
                result[int(fields[1])] = float(fields[0])
            except ValueError:
                pass
    return result or {0: 1.0}


def weighted_metric(
    root: Path,
    workload: str,
    config: str,
    suffix: str,
) -> float | None:
    total = 0.0
    weight_sum = 0.0
    run_root = root / workload / config
    for sid, weight in weights(workload).items():
        stats = measurement(run_root / f"simpoint-{sid}")
        if stats is None:
            continue
        value = sum_values(stats, suffix)
        if value is None:
            continue
        total += weight * value
        weight_sum += weight
    return total / weight_sum if weight_sum else None


def monitor_metric(
    root: Path,
    workload: str,
    config: str,
    stat_name: str,
) -> float | None:
    """Weighted stat from the monitor-only PDIP instance in each run.

    The MultiPrefetcher index is configuration-dependent (FDIP puts the
    monitor at index 1, while PDIP/EIP commonly put it at index 2), so infer
    it from config.ini instead of hard-coding an object number.
    """
    total = 0.0
    weight_sum = 0.0
    run_root = root / workload / config
    for sid, weight in weights(workload).items():
        run_dir = run_root / f"simpoint-{sid}"
        stats = measurement(run_dir)
        config_path = run_dir / "config.ini"
        if stats is None or not config_path.is_file():
            continue
        text = config_path.read_text(errors="replace")
        monitor_indices: list[int] = []
        section_index: int | None = None
        for line in text.splitlines():
            if line.startswith("[") and "prefetchers" in line:
                marker = line.split("prefetchers", 1)[1].split("]", 1)[0]
                section_index = int(marker) if marker.isdigit() else None
            elif line.startswith("["):
                section_index = None
            elif (section_index is not None and
                  line.strip() == "monitor_only=true"):
                monitor_indices.append(section_index)
        values = [
            value for key, value in stats.items()
            if any(key.endswith(f"prefetchers{index}.{stat_name}")
                   for index in monitor_indices)
        ]
        if not values:
            continue
        total += weight * sum(values)
        weight_sum += weight
    return total / weight_sum if weight_sum else None


def weighted_ipc(root: Path, workload: str, config: str) -> float | None:
    weighted_insts = 0.0
    weighted_cycles = 0.0
    weight_sum = 0.0
    run_root = root / workload / config
    for sid, weight in weights(workload).items():
        stats = measurement(run_root / f"simpoint-{sid}")
        if stats is None:
            continue
        insts = sum_values(stats, "thread_0.numInsts")
        cycles = sum_values(stats, "core.numCycles")
        if insts is None or cycles is None or cycles <= 0:
            continue
        weighted_insts += weight * insts
        weighted_cycles += weight * cycles
        weight_sum += weight
    if not weight_sum or weighted_cycles <= 0:
        return None
    return weighted_insts / weighted_cycles


def geomean(values: Iterable[float]) -> float:
    values = list(values)
    return math.exp(sum(math.log(value) for value in values) / len(values))


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_manifest(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n")
