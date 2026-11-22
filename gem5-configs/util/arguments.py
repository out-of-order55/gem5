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
    "--stats-window-insts",
    type=int,
    default=0,
    help=(
        "Dump selected measurement-core/cache/memory statistics every N "
        "committed instructions during the ROI; 0 disables windowed dumps."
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
    "--pdip-measurement-core-only",
    action="store_true",
    help="Instantiate PDIP only on measurement core 1; other cores retain FDIP only.",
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
    choices=["baseline", "unified-trigger"],
    default="unified-trigger",
    help="PDIP address key: baseline or unified-trigger.",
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

parser.add_argument("--pdip-source-virtualization", action="store_true",
                    help="Keep PDIP metadata source-resident with an L2 backing table.")
parser.add_argument("--pdip-e2dv", action="store_true",
                    help="Enable configurable E2DV S/W mapping for virtualized PDIP.")
parser.add_argument("--pdip-e2dv-shared-tail", action="store_true",
                    help="Share incomplete E2DV Super-Lines across logical sets.")
parser.add_argument("--pdip-e2dv-mapping", choices=["stride", "bit-reverse"],
                    default="stride", help="E2DV physical set placement.")
parser.add_argument("--pdip-e2dv-lazy-claim", action="store_true",
                    help="Preserve ordinary hits; claim backing lines on first metadata write, with timed type checks.")
parser.add_argument("--pdip-e2dv-sets", type=int, default=256,
                    help="E2DV logical PDIP set count (must divide physical L2 sets).")
parser.add_argument("--pdip-e2dv-ways", type=int, default=16,
                    help="E2DV logical PDIP entries per set (1..24).")
parser.add_argument("--h2dv-atd-weight", type=int, choices=[1, 2, 4, 8], default=0,
                    help="Shared 64-set ATD; ordinary hit +1, metadata hit +weight.")
parser.add_argument("--h2dv-atd-seed", type=int, default=1)
parser.add_argument("--h2dv-atd-switch-margin", type=int, default=0,
                    help="Switch only if best score minus incumbent score exceeds this nonnegative margin")
parser.add_argument("--h2dv-atd-fec-cycles", type=int, default=0,
                    help="Use deferred ATD scoring with this confirmed-miss FEC window; 0 uses raw hits.")
parser.add_argument("--h2dv-atd-fec-probability", type=int, default=100,
                    help="Percent of eligible FEC window events credited; one draw per mask, default100.")
parser.add_argument("--h2dv-atd-fec-weight", type=int, default=1)
parser.add_argument("--h2dv-atd-feedback-slots", type=int, default=32)
parser.add_argument("--h2dv-atd-arms", type=int, nargs='+', choices=range(15),
                    help="Restrict ATD selectable arm IDs; must include arm9 S512W6.")
parser.add_argument("--h2dv-ducb-reference", type=str, default=None,
                    help="JSON reference for online H2DV DUCB (off by default).")
parser.add_argument("--h2dv-ducb-include-l1-only", action="store_true",
                    help="Append action 15: retain local PDIP, release and disable L2 backing.")
parser.add_argument("--h2dv-ducb-step", type=int, default=5000,
                    help="Post-switch-completion accesses per window, including warmup.")
parser.add_argument("--h2dv-ducb-switch-warmup", type=int, default=1000,
                    help="Post-switch accesses excluded from reward; zero when unchanged.")
parser.add_argument("--h2dv-ducb-gamma", type=float, default=0.99)
parser.add_argument("--h2dv-ducb-c", type=float, default=0.05)
parser.add_argument("--h2dv-ducb-selection-mode", choices=["legacy", "retest", "nearby", "combined", "hierarchical"], default="legacy")
parser.add_argument("--h2dv-ducb-initial-order", choices=["ascending", "max-snake", "four-tier-max", "four-tier-performance"], default="ascending")
parser.add_argument("--h2dv-ducb-hierarchical-continuous", action="store_true")
parser.add_argument("--h2dv-ducb-soft-reset-epochs", type=int, default=0)
parser.add_argument("--h2dv-ducb-calibration-epochs", type=int, default=3)
parser.add_argument("--h2dv-ducb-sets-epochs", type=int, default=15)
parser.add_argument("--h2dv-ducb-ways-epochs", type=int, default=9)
parser.add_argument("--h2dv-ducb-retest-interval", type=int, default=4,
                    help="Force oldest candidate every N post-initialization choices.")
parser.add_argument("--h2dv-ducb-only-db", action="store_true",
                    help="Require H2DV SQLite to be the only enabled event database")
parser.add_argument("--h2dv-ducb-weights", type=float, nargs=4,
                    default=[0.35, 0.25, 0.20, 0.20],
                    metavar=("FEC", "L2", "BW23", "DRAM"),
                    help="Four nonnegative reward weights summing to one.")
parser.add_argument("--h2dv-ducb-no-bandwidth-penalty", action="store_true",
                    help="Disable the 105% bandwidth hard penalty; retain weighted reward.")
parser.add_argument("--h2dv-ducb-reward-mode", choices=["mpki", "ipc"], default="mpki")
parser.add_argument("--h2dv-ducb-ipc-bandwidth-penalty", type=float, default=0.05,
                    help="IPC objective: deduct once if either link exceeds 105%; 0 disables deduction.")
parser.add_argument("--h2dv-fixed-sets", type=int, default=None,
                    help="Fixed measurement-core geometry for matched DUCB validation.")
parser.add_argument("--h2dv-fixed-ways", type=int, default=None)
parser.add_argument("--h2dv-fixed-l1-only", action="store_true",
                    help="Measurement-core local PDIP only from startup; zero L2 backing.")
parser.add_argument("--pdip-local-entries", type=int, default=512,
                    help="Local metadata entries; 0 selects direct L2 virtualization.")
parser.add_argument("--pdip-local-assoc", type=int, default=8)
parser.add_argument("--pdip-backing-assoc", type=int, default=16,
                    help="Encoded L2 metadata ways (independent of L1/L2 cache ways).")
parser.add_argument("--pdip-backing-trace", action="store_true",
                    help="Write ordered L2 metadata CSV for each core in outdir.")
parser.add_argument("--pdip-backing-size", default="44KiB",
                    help="L2 metadata reservation: 0 or 4KiB..320KiB in 512B increments; "
                         "E2DV shared tail allows 64B increments from 64B.")
parser.add_argument("--pdip-mmio-base", type=lambda value: int(value, 0),
                    default=None,
                    help="Base address for per-core PDIP metadata MMIO (required with source virtualization).")

parser.add_argument(
    "--pdip-buffered-trigger-training",
    action="store_true",
    help=("Train from a bounded history of committed triggers selected at "
          "each refill; PHR modes buffer call signatures."),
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
    "--pdip-shared-base-target-encoding", action="store_true",
    help="Use shared-base signed offsets; requires --pdip-source-relative-target-encoding.",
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
    default=False,
    help="Update encoded target confidence from runtime usefulness outcomes.",
)
parser.add_argument(
    "--no-pdip-target-encoding-usefulness-feedback",
    dest="pdip_target_encoding_usefulness_feedback",
    action="store_false",
    help="Disable encoded target confidence updates from runtime outcomes.",
)

parser.add_argument(
    "--pdip-overflow-extra-entries",
    type=int,
    default=0,
    help="L1 HBE overflow target table entries (0 disables; maximum 64).",
)

parser.add_argument(
    "--pdip-overflow-extra-policy", choices=["original", "useful2"],
    default="original",
    help="Extra replacement policy: original training/lookup LRU (default), or useful2.",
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
parser.add_argument("--capacity-trace-db", default="",
                    help="Optional exact physical-line/L2-MSHR/demand evidence SQLite path")
parser.add_argument("--capacity-trace-core", type=int, default=1,
                    help="Exactly one L2 owner core for capacity evidence (default core 1)")
parser.add_argument("--capacity-trace-history-entries", type=int, default=65536,
                    help="Maximum retained physical-line/secure eviction records")
parser.add_argument("--mshr-trace-mode", choices=("full", "pdip-mshr"),
                    default="full",
                    help="Full trace or PDIP MSHR hits plus all owner lifetimes.")

parser.add_argument(
    "--pdip-debug-db",
    type=str,
    default="",
    help="SQLite database for full PDIP lifecycle debug tracing.",
)

parser.add_argument(
    "--pdip-debug-mode",
    choices=("full", "branch-events", "sampled-pairs"),
    default="full",
    help=("PDIP SQLite trace schema: full keeps the existing diagnostic tables; "
          "branch-events records only committed PDIP-filled-line branch events; "
          "sampled-pairs observes buffered sampled VA pairs only, without training."),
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
    default="nru",
    help="PDIP full-set row replacement policy; max-confidence-coverage preserves coverage among equally strong rows.",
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
    choices=["lru", "emissary", "drrip"],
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

parser.add_argument("--pdip-pgo", action="store_true",
                    help="Counter-only PGO; requires 320KiB/16-way direct shared-base HBE, local/extra=0")
parser.add_argument("--pdip-pgo-sample-sets", type=int, choices=(32, 64), default=64)
parser.add_argument("--pdip-pgo-sample-seed", type=int, default=1)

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
