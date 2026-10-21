# Copyright (c) 2024 Technical University of Munich
# All rights reserved.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
# Install dependencies

from gem5.components.processors.cpu_types import CPUTypes
from gem5.isas import ISA

import argparse


parser = argparse.ArgumentParser(
    description="gem5 configuration script to run a full system simulation"
)

parser.add_argument(
    "--l2-tlb-entries", type=int, default=0,
    help="Per-core unified X86 L2 TLB entries; 0 preserves the L1-only model",
)
parser.add_argument(
    "--l2-tlb-latency", type=int, default=8,
    help="L2 TLB lookup cycles before a refill or page walk in timing mode",
)

parser.add_argument(
    "--disable-ptw-cache", action="store_true",
    help="Bypass the dedicated page-table data cache; connect walkers to L2",
)

parser.add_argument(
    "--ptw-cache-size",
    choices=("2KiB", "8KiB", "32KiB", "256KiB"),
    default="8KiB",
    help=("Per-core page-table data cache shared by instruction/data walkers. "
          "32KiB holds the raw data of 4096 8-byte entries; "
          "256KiB holds 4096 64-byte cache lines."),
)

parser.add_argument(
    "--checkpoint-dir",
    type=str,
    default="simpoint-checkpoint",
)

parser.add_argument(
    "--simpoint-checkpoint-dir",
    type=str,
    default="",
    help=(
        "Directory where SimPoint checkpoints are written in checkpoint "
        "mode. Defaults to --checkpoint-dir."
    ),
)

parser.add_argument(
    "--simpoint-dir",
    type=str,
    default="./",
)

parser.add_argument(
    "--simpoint-mode",
    type=str,
    default="",
    choices=["", "analysis", "checkpoint"]
)

parser.add_argument(
    "--analysis-max-insts",
    type=int,
    default=0,
    help=(
        "Maximum instructions on the SimPoint measurement core in analysis "
        "mode; 0 (the default) relies only on guest m5 exit."
    ),
)

parser.add_argument(
    "--benchbase-jit-mode",
    choices=["c1", "c2", "legacy-c2"],
    default="c1",
    help=(
        "BenchBase JVM mode: c1 is the safe default, c2 keeps scalar x86 "
        "compatibility flags, and legacy-c2 reproduces the old JVM command."
    ),
)

parser.add_argument(
    "--java-checkpoint-boundary",
    choices=["active", "quiesced", "drained"],
    default="quiesced",
    help=(
        "Java checkpoint boundary: active reproduces the old live-JVM "
        "boundary, quiesced stops and syncs the JVM, and drained also "
        "temporarily excludes C2 compilation with a compiler directive."
    ),
)

parser.add_argument(
    "--java-c2-debug",
    action="store_true",
    help=(
        "Export HotSpot compiler diagnostics and crash replay artifacts for "
        "an isolated BenchBase C2 experiment."
    ),
)

parser.add_argument(
    "--test-insts",
    type=int,
    default=0,
    help=(
        "Run exactly this many instructions on the SimPoint measurement core "
        "without the normal SimPoint warmup; 0 disables short-test mode."
    ),
)

parser.add_argument(
    "--warmup-insts",
    type=int,
    default=0,
    help="Override the SimPoint warmup length in instructions; 0 uses the default.",
)

parser.add_argument(
    "--measurement-insts",
    type=int,
    default=0,
    help=(
        "Override the SimPoint measurement length in instructions; 0 uses "
        "the default."
    ),
)

parser.add_argument(
    "--simpoint-interval",
    type=int,
    default=200_000_000,
    help="Basic-block vector interval in instructions.",
)

parser.add_argument(
    "--nodeapp-service-checkpoint",
    action="store_true",
    help="Restore Nodeapp from its Atomic direct-service checkpoint.",
)

parser.add_argument(
    "--nodeapp-skip-service-checkpoint",
    action="store_true",
    help="Continue through Nodeapp's m5 fail 5 boundary without saving a checkpoint.",
)

parser.add_argument("--sid", type=int)

parser.add_argument(
    "--kernel",
    type=str,
    default="wkdir4/kernel",
    help="The kernel image to boot the system.",
)

parser.add_argument(
    "--disk",
    type=str,
    default="wkdir4/disk.img",
    help="The disk image to boot the system.",
)

parser.add_argument(
    "-w","--workload",
    type=str,
    help="""Specify a workload that should run in the simulator.""",
)

parser.add_argument(
    "--mode",
    type=str,
    default="setup",
    choices=["setup", "eval",],
    help="""Setup mode: Will boot linux using the kvm core, perform functional
            warming and then take a snapshot.
            Evaluation mode: Will start from a previously taken checkpoint and
            run the actual measurements using the specified core.""",
)

cpu_types = {
    "atomic": CPUTypes.ATOMIC,
    "timing": CPUTypes.TIMING,
    "o3": CPUTypes.O3,
}

parser.add_argument(
    "--cpu-type",
    type=str,
    default="atomic",
    help="The CPU model to use.",
    choices=cpu_types.keys(),
)

parser.add_argument(
    "--fdp",
    action="store_true",
    default=False,
    help="Enable FDP",
)

parser.add_argument(
    "--crft",
    action="store_true",
    default=False,
    help="Enable CRFT alone, or combine it with FDIP using --fdp.",
)

parser.add_argument(
    "--pdip",
    action="store_true",
    default=False,
    help="Enable priority-directed instruction prefetching in the L1I cache.",
)

parser.add_argument(
    "--crft-physical-requests",
    action="store_true",
    help="Issue CRFT demand-mapped physical lines without MMU translation.",
)

parser.add_argument(
    "--pdip-monitor-only",
    action="store_true",
    default=False,
    help="Attach only the observation-only PDIP FEC monitor; do not train or issue.",
)

parser.add_argument(
    "--udp",
    action="store_true",
    default=False,
    help="Enable utility-driven fetch-directed instruction prefetching.",
)

parser.add_argument(
    "--uftq",
    action="store_true",
    default=False,
    help=("Enable utility-driven fetch target queue sizing; combine with "
          "--udp for the UDP+UFTQ FDIP configuration."),
)

parser.add_argument(
    "--d-jolt",
    action="store_true",
    default=False,
    help="Enable D-JOLT alongside the FDIP prefetch path.",
)

parser.add_argument(
    "--pure-d-jolt",
    action="store_true",
    default=False,
    help="Enable D-JOLT without instantiating the FDIP prefetcher.",
)

parser.add_argument(
    "--eip",
    choices=["off", "2k", "4k", "8k"],
    default="off",
    help="Enable the entangling instruction prefetcher with this table size.",
)

parser.add_argument(
    "--pdip-table-sets",
    type=int,
    default=512,
    help="Number of PDIP predictor sets.",
)

parser.add_argument(
    "--pdip-table-assoc",
    type=int,
    default=8,
    help="PDIP predictor associativity.",
)

parser.add_argument(
    "--pdip-trigger-position",
    action="store_true",
    help="Include the branch byte position within its 64-byte line in the PDIP key.",
)

parser.add_argument(
    "--pdip-key-mode",
    choices=["baseline", "unified-trigger", "t0c-context", "t1a-context",
             "t1b-context", "t1-context", "t2-context", "t3-context"],
    default="unified-trigger",
    help="PDIP key; default T0 uses the same FTQ trigger for lookup/training.",
)

parser.add_argument(
    "--pdip-targets-per-entry",
    type=int,
    default=2,
    help="Maximum number of base FEC targets stored per PDIP entry.",
)

parser.add_argument(
    "--pdip-include-returns",
    action="store_true",
    help="Include return branches in PDIP redirect and committed last-taken "
         "triggers, including committed buffered resteers.",
)

parser.add_argument(
    "--pdip-event-trigger-training",
    action="store_true",
    help="Train on an applied redirect or last committed taken branch line; "
         "keep lookup on the current FTQ address.",
)

parser.add_argument(
    "--pdip-timely-trigger",
    action="store_true",
    help=("Train bare PDIP using the latest FTQ lookup whose lead covers the "
          "measured FEC demand miss-to-refill latency."),
)

parser.add_argument(
    "--pdip-timely-trigger-history-entries",
    type=int,
    default=64,
    help="Same-thread FTQ lookup history entries retained for timely PDIP.",
)

parser.add_argument(
    "--pdip-buffered-trigger-training",
    action="store_true",
    help="Lookup/train PDIP from a bounded history of applied branch redirects.",
)

parser.add_argument(
    "--pdip-buffered-trigger-entries",
    type=int,
    default=6,
    help="Number of applied branch redirect events retained for training.",
)

parser.add_argument(
    "--pdip-buffered-trigger-queue-margin",
    type=int,
    default=10,
    help="PQ allowance in cycles added to this miss's measured refill latency.",
)

parser.add_argument(
    "--pdip-buffered-trigger-service-latency",
    type=int,
    default=40,
    help=("Legacy compatibility value; buffered trigger selection uses the "
          "current miss's measured refill latency."),
)

parser.add_argument(
    "--pdip-v1",
    action="store_true",
    help="Use the shared-target dictionary implemented in pdip_v1.cc.",
)

parser.add_argument(
    "--pdip-target-dictionary-entries",
    type=int,
    default=2048,
    help="Number of entries in the PDIP V1 target dictionary.",
)

parser.add_argument(
    "--pdip-target-dictionary-assoc",
    type=int,
    default=4,
    help="Associativity of the PDIP V1 target dictionary.",
)

parser.add_argument(
    "--pdip-target-dictionary-xor-index",
    action="store_true",
    help="Mix higher target-line bits into the PDIP V1 dictionary set index.",
)

parser.add_argument(
    "--pdip-virtual-targets",
    action="store_true",
    help="Store full VA target lines without compression; translate before issue.",
)

parser.add_argument(
    "--pdip-source-relative-target-encoding",
    action="store_true",
    help="Use EIP-style source-relative virtual target compression in PDIP; translate targets before issue.",
)

parser.add_argument(
    "--pdip-target-encoding-payload-bits",
    type=int,
    default=60,
    help="Fixed destination payload bits for source-relative PDIP targets.",
)

parser.add_argument(
    "--pdip-target-encoding-confidence-bits",
    type=int,
    default=2,
    help="Per-target usefulness confidence bits in source-relative PDIP.",
)
parser.add_argument(
    "--pdip-target-encoding-issue-all",
    action="store_true",
    help="Issue every stored encoded target, including confidence-zero targets.",
)
parser.add_argument(
    "--pdip-target-encoding-usefulness-feedback",
    dest="pdip_target_encoding_usefulness_feedback",
    action="store_true",
    default=True,
    help="Update encoded target confidence from runtime usefulness outcomes.",
)
parser.add_argument(
    "--no-pdip-target-encoding-usefulness-feedback",
    dest="pdip_target_encoding_usefulness_feedback",
    action="store_false",
    help="Disable encoded target confidence updates from runtime outcomes.",
)

parser.add_argument("--call-cond-monitor", action="store_true",
                    help="Observe call first-taken conditional targets without issuing prefetches.")
parser.add_argument("--phr-stability-db", default="",
                    help="Three-mode PHR stability SQLite prefix; appends .coreN.sqlite")
parser.add_argument("--phr-call-history-length", type=int, default=7,
                    help="Observation DJOLT FIFO_RETCNT call history length")
parser.add_argument("--phr-cond-history-length", type=int, default=16,
                    help="Observation conditional PC+direction path length")

parser.add_argument("--mshr-trace-db", default="",
                    help="L1I provenance SQLite prefix; appends .coreN.sqlite")
parser.add_argument("--mshr-trace-mode", choices=("full", "pdip-mshr"),
                    default="full",
                    help="Full trace or PDIP MSHR hits plus all owner lifetimes.")

parser.add_argument(
    "--pdip-debug-db",
    type=str,
    default="",
    help="SQLite database for full PDIP target-dictionary debug tracing.",
)

parser.add_argument(
    "--pdip-debug-mode",
    choices=("full", "branch-events"),
    default="full",
    help=("PDIP SQLite trace schema: full keeps the existing diagnostic tables; "
          "branch-events records only committed PDIP-filled-line branch events."),
)

parser.add_argument(
    "--pdip-training-probability",
    type=int,
    choices=range(0, 101),
    default=25,
    metavar="PERCENT",
    help="Probability of admitting an eligible PDIP training event.",
)

parser.add_argument(
    "--pdip-row-replacement",
    choices=("max-confidence", "max-confidence-coverage", "sum-confidence", "nru"),
    default="max-confidence",
    help="PDIP full-set row replacement policy; max-confidence-coverage preserves coverage among equally strong rows.",
)

parser.add_argument(
    "--pdip-fec-filter-confirmation",
    action="store_true",
    help="Require a second FEC observation before PDIP table allocation.",
)

parser.add_argument(
    "--pdip-fec-filter-entries",
    type=int,
    default=1024,
    help="Maximum pending first-observation PDIP FEC correlations.",
)
parser.add_argument(
    "--pdip-fec-bloom-filter",
    action="store_true",
    help="Use a counting Bloom filter for PDIP FEC confirmation.",
)

parser.add_argument(
    "--btb-entries",
    type=int,
    default=8 * 1024,
    help="Number of BTB entries.",
)

parser.add_argument(
    "--fec-btb",
    action="store_true",
    help="Enable the separate FEC-BTB for direct branches on confirmed FEC lines.",
)
parser.add_argument(
    "--ideal-fec-btb", action="store_true",
    help="Online unlimited FEC metadata fallback; normal direction predictor",
)
parser.add_argument(
    "--ideal-fec-bim", action="store_true",
    help="Supply online FEC BIM state to TAGE BIM/alternate; requires --ideal-fec-btb",
)
parser.add_argument(
    "--ideal-fec-btb-no-sql", action="store_true",
    help="Disable per-event SQLite persistence for online ideal FEC-BTB",
)

parser.add_argument(
    "--fec-btb-entries",
    type=int,
    default=512,
    help="FEC-BTB entries; must be four times a power of two.",
)

parser.add_argument(
    "--fec-btb-branch-policy",
    choices=("all-direct", "direct-uncond-call", "optimized", "all-candidate"),
    default="all-direct",
    help="FEC-BTB insertion policy (default: all-direct).",
)

parser.add_argument(
    "--l2-rp",
    choices=["lru", "emissary"],
    default="lru",
    help="L2 replacement policy.",
)

parser.add_argument(
    "--emissary-protected-ways",
    type=int,
    default=8,
    help="Maximum FEC-protected ways per L2 set.",
)

parser.add_argument(
    "--fec-monitor",
    action="store_true",
    help="Attach a monitor-only PDIP instance for FEC statistics.",
)

isa_choices = {
    "X86": ISA.X86,
    "Arm": ISA.ARM,
    "RiscV": ISA.RISCV,
}

parser.add_argument(
    "--isa",
    type=str,
    default="X86",
    help="The ISA to simulate.",
    choices=isa_choices.keys(),
)

parser.add_argument(
    "--pdip-repeat-trigger-filter", action="store_true",
    help="Suppress PDIP lookups on the last-issued FTQ line until another line issues or FetchSquash.",
)
parser.add_argument(
    "--fdip-repeat-trigger-filter", action="store_true",
    help="Suppress FDIP candidates on its last-issued virtual line until another line issues or FetchSquash.",
)

args = parser.parse_args()


def isa_to_arch(isa: str) -> str:
    architectures = {
        "X86": "amd64",
        "Arm": "arm64",
        "RiscV": "riscv",
    }
    try:
        return architectures[isa]
    except KeyError as error:
        raise ValueError(f"Unsupported ISA: {isa}") from error
