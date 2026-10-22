#!/usr/bin/env python3
"""Run one bounded PDIP table-entry utilization validation workload."""

import json
from pathlib import Path
import subprocess
import time


ROOT = Path(__file__).resolve().parent
RUN = ROOT / "run"
BINARY = ROOT / "build/X86/gem5.fast"
CONFIG = Path("gem5-configs/svr-simpoint-run-x86.py").resolve()
COMMON = [
    str(CONFIG), "--workload", "benchbase-ycsb", "--sid", "0",
    "--kernel", "/data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel",
    "--disk", "/data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img",
    "--checkpoint-dir", "/data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java",
    "--simpoint-dir", "/data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java",
    "--pdip-table-sets", "512", "--pdip-table-assoc", "8",
    "--pdip-training-probability", "25", "--pdip-virtual-targets",
    "--no-pdip-target-encoding-usefulness-feedback", "--ptw-cache-size", "32KiB",
    "--pdip-key-mode", "unified-trigger", "--btb-entries", "8192",
    "--l2-rp", "lru", "--pdip", "--test-insts", "1000000",
    "--pdip-event-trigger-training",
]


def main():
    RUN.mkdir()
    argv = [str(BINARY), f"--outdir={RUN}", *COMMON]
    started = time.time()
    timed_out = False
    with (RUN / "gem5.log").open("w") as log:
        try:
            result = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT,
                                    timeout=600, check=False)
            exit_code = result.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = 124
    status = {
        "argv": argv,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "wall_seconds": time.time() - started,
    }
    (RUN / "exit-status.json").write_text(json.dumps(status, indent=2) + "\n")
    if exit_code != 0 or timed_out:
        raise SystemExit(exit_code or 124)
    print(f"completed in {status['wall_seconds']:.1f}s: {RUN}")


if __name__ == "__main__":
    main()
