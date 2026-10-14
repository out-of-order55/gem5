# PDIP VA + 32KiB PTW baseline handoff

## Purpose

This experiment is the matched control for the completed
`buf trigger + VA target encoding + 32KiB PTW page-table data cache` run.
The control keeps virtual-address target storage and the 32KiB physical
page-table data cache, and disables only buffered-trigger training.

The comparison is therefore:

| Item | Matched baseline | Completed treatment |
| --- | --- | --- |
| PDIP table | 512 sets x 8 ways, 10-bit tag, 25% training | same |
| key | `unified-trigger` | same |
| target representation | source-relative VA encoding, 60-bit payload, 2-bit confidence | same |
| PTW cache | per-core 32KiB physical PDE/PTE data cache, 4-way | same |
| buffered trigger | disabled | 6 entries, 10-cycle queue margin, enabled |
| BTB | 8192 entries | same |
| FDIP / FEC / dictionary / SQLite | FDIP enabled; FEC-BTB, ideal FEC-BTB, victim-BTB, target dictionary and SQLite disabled | same |

This is a controlled paired experiment only if the frozen binary, source,
configuration inputs, selected SimPoints, warmup and measurement interval are
identical. The current frozen binary is reused read-only; it is not rebuilt by
this handoff.

## Frozen artifacts

- Experiment directory: `results/prefetch_reproduction/06_running/pdip-va-ptw-baseline-v1-20261014-165338/`
- Current binary: `results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/binary/gem5.fast`
- Binary SHA256: `15508a13d8cee7837250565698f39b9167e9d137c40088ccf80a873d8fa7ed29`
- Frozen configuration: `results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/configuration/svr-simpoint-run-x86.py`
- Frozen runner: `results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/runtime/util/prefetch_reproduction/run_prefetchers.py`
- Frozen input scope: `.../inputs/quick-points.csv`, 11 selected SimPoints
- Source commit recorded by the binary provenance: `fc64bcfae0bf437d8567350adaf664dbfb42fec3`
- Existing treatment evidence: `results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/analysis/`

No TLB, walker, or final translation-cache modification is part of this arm.
The PTW cache is the existing MMUCache that stores physical page-table data;
it does not cache completed VA-to-PA translations.

## Exact configuration

The baseline runner command must contain:

```text
--config pdip
--pdip-profile source-relative-targets
--pdip-key-mode unified-trigger
--ptw-cache-size 32KiB
--btb-entries 8192
```

`source-relative-targets` enables VA target encoding but does not enable
buffered-trigger training. Do not use `baseline` or `buffered-va-walk-cache`
for this control: the former has physical targets and the latter enables the
buffer. The two arms must use the same `--pdip-key-mode unified-trigger`.

## User execution order

The agent has not launched this experiment. The user must execute the smoke
commands first, then start the formal wrapper. Run from `/data1/GB/gem5`.

### Smoke and short ROI validation

```bash
ROOT=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-va-ptw-baseline-v1-20261014-165338
SRC=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514
PDIP_REPO_ROOT=/data1/GB/gem5 \
PDIP_GEM5_BIN="$SRC/binary/gem5.fast" \
PDIP_GEM5_CONFIG="$SRC/configuration/svr-simpoint-run-x86.py" \
python3 "$SRC/runtime/util/prefetch_reproduction/run_prefetchers.py" \
  --config pdip --pdip-profile source-relative-targets \
  --pdip-key-mode unified-trigger --ptw-cache-size 32KiB \
  --btb-entries 8192 --workload benchbase-twitter \
  --quick-points "$SRC/inputs/quick-points.csv" \
  --test-insts 1000000 --jobs 1 --timeout 600 --out "$ROOT/smoke"

PDIP_REPO_ROOT=/data1/GB/gem5 \
PDIP_GEM5_BIN="$SRC/binary/gem5.fast" \
PDIP_GEM5_CONFIG="$SRC/configuration/svr-simpoint-run-x86.py" \
python3 "$SRC/runtime/util/prefetch_reproduction/run_prefetchers.py" \
  --config pdip --pdip-profile source-relative-targets \
  --pdip-key-mode unified-trigger --ptw-cache-size 32KiB \
  --btb-entries 8192 --workload benchbase-twitter \
  --quick-points "$SRC/inputs/quick-points.csv" \
  --warmup-insts 100000 --measurement-insts 100000 \
  --jobs 1 --timeout 600 --out "$ROOT/smoke-reset"
```

The short checks must confirm the source-relative PDIP parameters, buffered
trigger disabled, 32KiB MMUCache geometry, VA translation success/failure
counters, PDIP issue/acceptance closure, V2 lifecycle closure, and both MMU
cache hits and misses. A failed or ambiguous statistic invalidates this arm;
do not proceed to formal execution.

### Formal 11-point launch

After smoke validation, the user must start the outer wrapper. This command is
recorded in `formal/EXPERIMENT.md` and is the only formal launch command:

```bash
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-va-ptw-baseline-v1-20261014-165338/formal \
  --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 86400 -- \
  env PDIP_REPO_ROOT=/data1/GB/gem5 \
  PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/binary/gem5.fast \
  PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/configuration/svr-simpoint-run-x86.py \
  python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/runtime/util/prefetch_reproduction/run_prefetchers.py \
  --config pdip --pdip-profile source-relative-targets \
  --pdip-key-mode unified-trigger --ptw-cache-size 32KiB \
  --btb-entries 8192 --jobs 16 --timeout 24000 \
  --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buf-va-walk-cache-launch-v1-20261014-113514/inputs/quick-points.csv \
  --warmup-insts 10000000 --measurement-insts 100000000 \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-va-ptw-baseline-v1-20261014-165338/formal/results
```

Monitor with:

```bash
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh status \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-va-ptw-baseline-v1-20261014-165338/formal --follow
```

## Acceptance and analysis

Accept only 11/11 runs with one `end of SimPoint interval` marker, exit 0,
nonempty `stats.txt` and `config.json`, no fatal/panic/assert/timeout, no
SQLite output, and no remaining runner or gem5 process. Every actual
`config.json` must show `source_relative_target_encoding=true`,
`buffered_trigger_training=false`, `ptw-cache-size=32KiB`, and the same
FDIP/PDIP/BTB topology as the completed treatment.

For every arm, report from the final measurement block:

- IPC: `core1.commitStats0.numInsts / core1.numCycles`;
- PDIP accepted, dequeued/issued, translation started/success/failed;
- accuracy: `(timelyUseful + lateUseful) / accepted`;
- timely rate: `timelyUseful / (timelyUseful + lateUseful)`;
- MMUCache accesses/hits/misses and the V2/PDIP lifecycle closure counters.

The paired analysis must compare this arm against the completed treatment
using the same 11 workload/SimPoint pairs. Compute IPC speedup as
`buf-va-ptw IPC / va-ptw-baseline IPC`, then take the equal-weight GeoMean of
the 11 ratios. Sum raw request counters before computing aggregate accuracy or
timeliness; do not take a GeoMean of percentages. Do not compare this arm to
the old 8KiB or physical-target T0 as the primary causal baseline.

Until the new 11-point arm passes these gates, publish only raw per-workload
values. Do not update the reusable baseline registry or claim a final speedup.

## Known interpretation boundary

This isolates the buffered-trigger contribution only within the VA-encoded,
32KiB-PTW-cache configuration. It does not isolate VA encoding from the PTW
cache, because both are intentionally present in both arms. A separate
same-binary arm would be required for that 2-way decomposition.
