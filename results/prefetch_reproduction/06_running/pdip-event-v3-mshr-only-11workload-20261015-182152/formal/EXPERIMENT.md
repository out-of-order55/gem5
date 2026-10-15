# Experiment record

## Identity and timing

- Experiment ID: pdip-event-v3-mshr-only-11workload-20261015-182152
- Status: planned; user launch required; no formal runner or gem5 launched.
- Purpose: v3 PDIP MSHR重复请求、MSHR最初owner和FTQ来源诊断，只开启L1I MSHR SQLite。
- Hypothesis or question: event-trigger修正后，PDIP的admission/translation_snoop重复分别来自哪些owner，是否同FTQ？
- Start time (ISO 8601 with timezone): preparation 2026-10-15T18:23:08.963836+08:00; actual user launch recorded by wrapper.
- End time (ISO 8601 with timezone): not started.
- Replacement experiment, if rejected: none.

## Source and binary

- Repository branch: pdip; unrelated dirty source remains untouched.
- Source commit: bb553cc31e64baaab2d6f81e53443dbcfcdbeff9; use the already validated dirty-worktree binary/source provenance from pdip-event-trigger-fixed-smoke-20261015-175628, no live rebuild.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/binary/gem5.fast
- Binary SHA256: 136b3260a02ac5aeb6a9e6142bc021ca551f79188da1bb1c3e15914abc03eca3
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/configuration/svr-simpoint-run-x86.py; baseline fdip-pdip-event-trigger-raw-va-ptw32-v3, FDIP+PDIP,event training,unified-trigger,raw VA,512x8/tag10/train25%,BTB8192,PTW32KiB. buffered/timely/source-relative/feedback/FEC-BTB/ideal/victim off; TLB/walker unchanged.
- SQL scope: --mshr-trace-db only. PDIP pdip_debug_db empty and call_cond_monitor false. No PDIP debug/line_window/passive/active/branch-event tables. The MSHR DB necessarily retains requests,allocations,events,boundaries,metadata,pdip_key_context and the mshr_hits view for duplicate-owner/FTQ/address joins.
- Frozen inputs: frozen.json SHA256 for binary/config/runtime/selection; external input identities in inputs/external-identity.json, small files additionally hashed. Large shared disk/pmem retained by path/identity, not full hash or copy.

## Scope and launch

- Workload/SimPoint list: verilator/SP0, kafka.final/SP2, benchbase-tpcc2.no_security_features/SP2, tomcat.dacapo-new/SP1, benchbase-ycsb/SP3, benchbase-twitter/SP3, benchbase-voter/SP3, benchbase-smallbank/SP1, benchbase-tatp/SP0, benchbase-sibench/SP0, benchbase-noop/SP0
- Warmup instructions: 10000000/core1 per run.
- Measurement instructions: 100000000/core1 per run; no --test-insts in formal scope.
- Per-workload timeout: 24000 seconds; wrapper wall timeout604800 seconds.
- Concurrency: jobs16,11 total jobs.
- Launch command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/launch.sh

```sh
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/formal --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 604800 -- env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/configuration/svr-simpoint-run-x86.py PDIP_CKPT_ROOT=/data2/cpu_workload/gem5/server_workload python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/runtime/util/prefetch_reproduction/run_prefetchers.py --config pdip --pdip-profile baseline --pdip-key-mode unified-trigger --ptw-cache-size 32KiB --btb-entries 8192 --mshr-trace-db --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/inputs/quick-points.csv --warmup-insts 10000000 --measurement-insts 100000000 --jobs 16 --timeout 24000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/formal
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| duplicateMshr,duplicateCache,accepted | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers{0,1}.prefetchMetricsV2 | final stats block; events/requests | admission duplicates and allocation counts for FDIP/PDIP | final epoch DB mshr_hit/cache_hit/allocate counts equal respective counters |
| owner/slot/generation/allocated/retired | each L1I MSHR DB, analysis core1 | allocations,events | immutable first MSHR owner and slot lifetime | allocate/retire closure,owner equality,no overlap,event inside lifetime,FK/integrity |
| core/tid/ftq/trigger/VA/PA | each L1I MSHR DB | requests,pdip_key_context | issuing lookup key and event/source snapshot,distinct from historical training source | requests FK,non-null prefetch FTQ,PA line match,creation/translation ordering |
| stage,owner_origin,owner_ftq | measurement core1 MSHR DB | mshr_hits final epoch | duplicate owner and same/different FTQ | stages kept separate,unknown explicit; no nearest-tick joins |

### Smoke validation

- Smoke command: timeout --foreground 600s /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/smoke/twitter /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/configuration/svr-simpoint-run-x86.py --workload benchbase-twitter --sid 3 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-virtual-targets --no-pdip-target-encoding-usefulness-feedback --ptw-cache-size 32KiB --pdip-key-mode unified-trigger --btb-entries 8192 --l2-rp lru --pdip --test-insts 1000000 --pdip-event-trigger-training --mshr-trace-db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/smoke/twitter/mshr-trace
- Expected completion marker: end of short instruction test once; exit0.
- Expected values, bounds, or closure relations: same 8957 non-host numerical counters as accepted DB-off Twitter SP3 1M smoke;3core MSHR integrity/FK/exit;no non-MSHR SQL tables or PDIP DB;core1 lifecycle/stat closure.
- Smoke result and evidence: PASS: supplementary Twitter SP3 1M smoke exit0 with the unique short-test marker; all 3 MSHR DBs pass integrity/FK/exit and exact allowed schema; core1 owner/slot/lifetime/translation and DB/stat closure pass; all 8,957 non-host simulated counters match accepted DB-off control. smoke-validation.json ready=true gates launch. Initial fullDB/on-off smoke and six unit tests/build already passed in accepted prior record. This diagnostic preflight was finalized during supplementary smoke preparation; formal preflight is complete before any formal launch.

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval exactly once; warmup completion exactly once.
- Required nonempty files:11/11 gem5.log,stats.txt,config.json,exit-status.json and3core MSHR DB per workload.
- Required database integrity checks: integrity_check=ok,foreign_key_check empty,exit boundary,only allowed MSHR schema;core1 owner/slot/lifetime/translation/address/reset and final-epoch DB/stat closure.
- Required residual-process check: no experiment wrapper/runner/gem5 remains after wrapper complete.
- Required completed/total count:11/11; incomplete matrix excluded from aggregate claims.

## Analysis and outputs

- Completion-check command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/monitor.sh
- Analysis/CSV command: python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-event-v3-mshr-only-11workload-20261015-182152/analyze.py
- Figure command: same analyze.py generates per-workload status PNG/PDF and final-epoch owner CSV/PNG/PDF for each workload.
- Expected per-workload tables/figures: analysis/per-workload.csv,status.png/pdf,<workload>/roi/pdip-events-roi.csv,pdip-owners-roi.csv,pdip-ftq-relations-roi.csv,pdip-owners-roi.png/pdf,validation.json.
- Normalization and GeoMean rule: event attribution only;raw counts per workload/stage;no IPC/speedup/GeoMean claim.
- Known limitations and unknown_or_overlap cases: MSHR owner denotes initial allocation,not an upstream causal root;translation_snoop/admission are separate stages. Count only MAX(boundaries.epoch),not warmup. pdip_key_context is issuing event context,not table training provenance. Tag aliases remain possible;NULL owner/FTQ classified unknown.

## Final result

- Final status: planned,user has not launched formal run.
- Completed/total:0/11 formal.
- Failed or retried workloads: none started.
- Evidence links:smoke-validation.json,dry-run.log,frozen.json,inputs/external-identity.json.
- Interpretation:no formal results available.
- Causal/performance claims and limits:none.
