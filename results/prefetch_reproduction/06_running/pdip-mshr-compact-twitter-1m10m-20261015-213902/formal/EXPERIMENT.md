# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: pdip-mshr-compact-twitter-1m10m-20261015-213902
- Status: planned; user launch required; no gem5 process started
- Purpose: Twitter SP3 上以 compact MSHR SQL 诊断 PDIP 重复请求，区分 MSHR 初始创建者、同/不同 FTQ；仅分析最终 10M ROI。
- Hypothesis or question: PDIP admission 与 translation_snoop 的 MSHR hit 分别由 demand/FDIP/PDIP 创建的比例是什么？compact 记录能否满足 ROI/生命周期/统计闭合？
- Start time (ISO 8601 with timezone): 2026-10-15T21:39:02.167612+08:00 (preparation; actual launch time recorded by wrapper)
- End time (ISO 8601 with timezone): not started; wrapper/analysis will record completion
- Replacement experiment, if rejected: none; cancelled old 11-workload data are not reused

## Source and binary

- Repository branch: pdip
- Source commit: binary built from f1aeeb1cfe94b5d31580a25d0f9ddea89b277380 plus then-dirty worktree; preparation HEAD e236a8b3034fa40ed4f2815af0b45ff932213403; reuse accepted compact smoke binary/config, not present shared build
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/binary/gem5.fast
- Binary SHA256: 547094fb40ab63e22bc3b66eba014e2c280bff5ca2c380f5562395828f2c9dd7
- Configuration file and relevant parameters: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/configuration/gem5-configs/svr-simpoint-run-x86.py; fdip-pdip-event-trigger-raw-va-ptw32-v3; unified-trigger; raw VA; 512x8/tag10/train25%; BTB8192; PTW32KiB; unchanged L1-only 64-entry ITLB/DTLB; buffered/encoding/feedback/timely/FEC/ideal/victim disabled. mshr_trace_mode=pdip-mshr; pdip_debug_db empty on all cores.

## Scope and launch

- Workload/SimPoint list: benchbase-twitter / SP3 only, inputs/quick-points.csv (1/1 required)
- Warmup instructions: 1000000 instructions on measurement core1; exclude warmup SQL epoch from reported hit distribution
- Measurement instructions: 10000000 instructions on measurement core1; final complete stats block; allow stop overshoot <=12 instructions
- Per-workload timeout: 3600 seconds; wrapper wall timeout3900 seconds
- Concurrency: --jobs16 upper limit; only one Twitter/pdip/SP3 task (actual concurrency1)
- Launch command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/launch.sh (user executes; complete wrapper argv below; automatically analyzes after successful wrapper completion)

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| PDIP admission MSHR hit | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 | final stats prefetchMetricsV2.duplicateMshr; events admission/mshr_hit | 已准入检查时发现已有MSHR | ROI epoch2 DB count equals scalar |
| FDIP/PDIP accepted | core1 prefetchers0/1 | final stats prefetchMetricsV2.accepted; events allocate | MSHR allocation准入 | each origin allocation count in epoch2 equals scalar |
| Initial owner/FTQ | core1 L1I | allocations.owner plus requests; mshr_hits view | immutable初始创建者，保留carry-in owner | owner FK,one allocate,retire,lifetime,slot generation,address identity |
| Translation-snoop hit | core1 PDIP | events translation_snoop/mshr_hit | 翻译完成时观察到的MSHR | DB-only split by initial owner and exact core/tid/FTQ; not combined with admission |
| Admission/usefulness/translation/PFQ | core1 MultiPrefetcher and children | final prefetchMetricsV2 counters | scalar accounting without extra SQL | dequeue=accepted+duplicates; duplicate bins; accepted lifecycle; candidate/translation/PFQ closure and wrapper sums |
| Scope/ROI/omissions | each core L1I | metadata,boundaries | compact schema3 and final epoch2 | no cache-hit/non-PDIP mshr_hit SQL; zero rows means not_recorded; initial+warmup resets,exit and complete stats |

### Smoke validation

- Smoke command: python3 util/prefetch_reproduction/plots/05_smoke_setup/test_mshr_trace_modes.py; python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_mshr_trace_modes.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-smoke-20261015-200057 (read-only revalidation of accepted smoke; do not overwrite or rerun existing jobs)
- Expected completion marker: accepted smoke end of short instruction test; new 1M+10M measurement requires end of SimPoint interval
- Expected values, bounds, or closure relations: six unit cases passed; accepted same-binary smoke 3/3,8957 non-host stats identical,183453 retained event rows equal,83828 allocations=retirements. Formal validation checks final epoch2 PDIP duplicateMshr and both FDIP/PDIP accepted; request/lifetime/FK/context checks and V2 closure; omitted cache-hit/non-PDIP-hit SQL is not_recorded, never zero.
- Smoke result and evidence: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-smoke-20261015-200057/analysis/validation.json; SHA256 matches this frozen binary. This preparation also passed Python/shell checks, all-core baseline config checks and current runner dry-run; no new simulation.

## Formal acceptance gate

- Required completion marker for every workload: 1/1 exact end of SimPoint interval and one end of warmup, starting to simulate SimPoint; exit0,complete=true,no timeout/cancel/error
- Required nonempty files: formal/benchbase-twitter/pdip/simpoint-3/{gem5.log,stats.txt,config.json,command.json,exit-status.json,mshr-trace.core0.sqlite,mshr-trace.core1.sqlite,mshr-trace.core2.sqlite}; final stats10M and warmup stats1M
- Required database integrity checks: all three DB integrity_check=ok,foreign_key_check empty,schema3/pdip-mshr,only six MSHR tables; exit boundary; reset epoch1 and2 with dump aligned to ROI reset; core1 allocation/owner/slot/generation/address/lifetime and final DB/stat closure
- Required residual-process check: no wrapper run, run_prefetchers.py or gem5.fast process scoped to this experiment after wrapper completion
- Required completed/total count: 1/1; no retries or prior/partial results mixed; wrapper complete plus analyzer acceptance required

## Analysis and outputs

- Completion-check command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/monitor.sh; /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/analyze.sh
- Analysis/CSV command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/analyze.sh (also runs automatically after successful launch.sh)
- Figure command: same analyze.sh generates analysis/roi/pdip-owners-roi.png and .pdf after validation
- Expected per-workload tables/figures: analysis/{acceptance.json,validation.json,per-workload.csv,metrics-v2.csv}; analysis/roi/{pdip-owners-roi.csv,pdip-ftq-relations-roi.csv,pdip-ftq-examples-roi.csv,pdip-events-roi.csv,roi-summary.json,pdip-owners-roi.png,pdip-owners-roi.pdf}
- Normalization and GeoMean rule: no matched control; no normalized performance or GeoMean. Raw IPC/cycles are per-workload context only; owner counts summed separately by stage.
- Known limitations and `unknown_or_overlap` cases: same core/tid/FTQ is contextual identity, not causality; unknown metadata remain unknown; stages can overlap and must not be added into a common hit rate; no cache-hit SQL detail (scalar duplicateCache still emitted); carry-in owners are preserved, not reset away; external disk frozen by path/size/mtime, other inputs SHA256 hashed.

## Final result

- Final status: planned, unlaunched; awaiting user execution
- Completed/total: 0/1
- Failed or retried workloads: none (not started)
- Evidence links: preparation-checks.json,runner-dry.log,provenance.json,frozen-sha256.json,inputs/external-identity.json; measurement analysis absent until execution
- Interpretation: no new 1M+10M data yet; do not substitute historical PTW8 or old full-SQL results
- Causal/performance claims and limits: none before completion; one diagnostic point does not establish performance improvement or reusable baseline version

## Exact user-executed wrapper command

```sh
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/formal --expected-runs 1 --jobs 16 --interval 15 --wall-timeout 3900 -- env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/configuration/gem5-configs/svr-simpoint-run-x86.py PDIP_CKPT_ROOT=/data2/cpu_workload/gem5/server_workload python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/runtime/util/prefetch_reproduction/run_prefetchers.py --config pdip --pdip-profile baseline --pdip-key-mode unified-trigger --ptw-cache-size 32KiB --mshr-trace-db --mshr-trace-mode pdip-mshr --workload benchbase-twitter --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/inputs/quick-points.csv --warmup-insts 1000000 --measurement-insts 10000000 --jobs 16 --timeout 3600 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/formal
```

`launch.sh` checks frozen inputs, executes this wrapper, and then invokes `analyze.sh`. No process has been launched during preparation.
