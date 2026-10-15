# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: pdip-mshr-compact-twitter-1m10m-20261015-213902
- Status: complete; 1/1 measurement and analysis gates passed
- Purpose: Twitter SP3 上以 compact MSHR SQL 诊断 PDIP 重复请求，区分 MSHR 初始创建者、同/不同 FTQ；仅分析最终 10M ROI。
- Hypothesis or question: PDIP admission 与 translation_snoop 的 MSHR hit 分别由 demand/FDIP/PDIP 创建的比例是什么？compact 记录能否满足 ROI/生命周期/统计闭合？
- Start time (ISO 8601 with timezone): 2026-10-15T22:02:20+08:00 (preparation was 2026-10-15T21:39:02.167612+08:00)
- End time (ISO 8601 with timezone): 2026-10-15T22:06:33+08:00; acceptance 2026-10-15T14:10:12.633649+00:00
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
- Launch command: /bin/sh /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/launch.sh (agent executes per latest explicit user authorization; complete wrapper argv below; automatically analyzes after successful wrapper completion)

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

- Final status: complete, accepted; 1/1; archived under 03_diagnostics
- Completed/total: 1/1
- Failed or retried workloads: none; failures0/retries0
- Evidence links: preparation-checks.json,runner-dry.log,provenance.json,frozen-sha256.json,inputs/external-identity.json; analysis/acceptance.json,analysis/validation.json,analysis/completion-record.json,analysis/repeat-context.json
- Interpretation: final epoch2 measured; PDIP-to-PDIP MSHR repetition dominates; only this new measurement is used
- Causal/performance claims and limits: one accepted diagnostic point; no matched-control performance improvement, causal attribution or reusable baseline registration

## Exact authorized wrapper command

```sh
/data1/GB/gem5/util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/formal --expected-runs 1 --jobs 16 --interval 15 --wall-timeout 3900 -- env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/configuration/gem5-configs/svr-simpoint-run-x86.py PDIP_CKPT_ROOT=/data2/cpu_workload/gem5/server_workload python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/runtime/util/prefetch_reproduction/run_prefetchers.py --config pdip --pdip-profile baseline --pdip-key-mode unified-trigger --ptw-cache-size 32KiB --mshr-trace-db --mshr-trace-mode pdip-mshr --workload benchbase-twitter --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/inputs/quick-points.csv --warmup-insts 1000000 --measurement-insts 10000000 --jobs 16 --timeout 3600 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902/formal
```

`launch.sh` checks frozen inputs, executes this wrapper, and then invokes `analyze.sh`. Preparation launched no process. The user subsequently explicitly authorized the agent to launch: “你直接运行就行”.

## Launch authorization update

- Authorization recorded at: 2026-10-15T22:02:19.763148+08:00
- Latest user instruction: “你直接运行就行”; explicitly supersedes the earlier user-executed-only restriction for this exact Twitter SP3 1M+10M scope.
- Launch source HEAD: db82a6e538cff7aaf41d438c10a5a0fa7a169342; frozen binary/config/inputs remain unchanged.

- Wrapper actual start time: 2026-10-15T14:02:20+00:00 (UTC; Asia/Shanghai 2026-10-15T22:02:20+08:00).

## Accepted measurement and analysis

- Final directory: /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902
- Historical command/config path retained by compatibility symlink: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-mshr-compact-twitter-1m10m-20261015-213902
- Measurement start/end (Asia/Shanghai): 2026-10-15T22:02:20+08:00 / 2026-10-15T22:06:33+08:00
- Measurement process wall time: 253.098 s; wrapper start/end: 2026-10-15T14:02:20+00:00 / 2026-10-15T14:06:35+00:00
- Final acceptance: 2026-10-15T14:10:12.633649+00:00; documentation: 2026-10-15T22:12:18.046359+08:00
- Completion: 1/1; failures 0; retries 0; residual wrapper/runner/gem5 processes 0.
- Final ROI: epoch2, 10,000,007 instructions (7 stop-overshoot), 12,812,023 cycles, IPC 0.780517; warmup excluded.
- PDIP admission: 159,410 dequeued = 115,709 accepted + 36,635 MSHR duplicates + 7,066 cache duplicates; WB duplicates0. MSHR duplicates/dequeued = 22.98%.
- All-recorded core1 lifetime closure, including warmup: 809,382 allocations = 809,380 retired + 2 outstanding at exit; outstanding entries are valid, not a trace leak.
- Three databases pass integrity/FK/schema/table-scope and reset/ROI/exit boundaries. Core1 DB admission/accepted counts match final scalar stats. Warmup and ROI V2, wrapper sums and shared denominators pass.

| Stage | Initial owner | Count | Share of stage MSHR hits |
| --- | --- | ---: | ---: |
| admission | demand | 2,461 | 6.72% |
| admission | fdip | 978 | 2.67% |
| admission | pdip | 33,196 | 90.61% |
| translation_snoop | demand | 745 | 1.05% |
| translation_snoop | fdip | 1,923 | 2.71% |
| translation_snoop | pdip | 68,309 | 96.24% |

- PDIP-owned hits: admission 33,196, translation_snoop 68,309; every one has the same core/tid but a different FTQ and the same target VA line as the owner.
- Among those PDIP-owned hits, same recorded table_lookup_key: admission 32,864/33,196 (99.00%); translation_snoop 67,304/68,309 (98.53%). This key is not event_trigger_line.
- All-owner FTQ relation: admission same677/different35957/unknown1; translation_snoop different70977. Owner unknown0. Exact core/tid/FTQ comparison is used.
- Observed request IDs at both MSHR-hit stages: 0; nevertheless stage counts have different denominators and are not a combined hit rate.
- Observation: this point is dominated by PDIP-to-PDIP repetition across dynamic FTQs with matching static lookup key and target VA line. A narrowly scoped in-flight target filter is an optimization candidate; this run does not validate a filter or a performance benefit.
- Cache-hit SQL detail and FDIP MSHR-hit detail remain not_recorded; their scalar counters are retained. Age units are ticks. No matched-control speedup, GeoMean, causal attribution, or reusable baseline registration.

### Reproduce analysis and figures

```sh
/bin/sh /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analyze.sh
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_mshr_repeat_context.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902
```

Primary command reruns all acceptance gates, CSVs and PNG/PDF. Supplemental command verifies persisted lookup-key context and produces repeat-context.csv/json. The frozen historical launch command above records the accepted measurement; a new measurement must use a new experiment ID/output directory.

## Duplicate timing diagnosis (2026-10-15T22:24:27.084839+08:00)

This is a read-only extension of the accepted measurement, analysis ID `timing-examples-v1-20261015-2220`. No source/binary/configuration change and no new gem5 run. Database SHA256 is in `analysis/timing-examples-v1-20261015-2220/summary.json`.

- Source path: FTQ insertion computes a lookup key from the current FTQ end/start line, then calls issueTargets for every new FTQ. The same static lookup key may recur across dynamic FTQ IDs. Training25% is table-update sampling, not an issue-rate limit.
- Raw-VA enqueue checks only duplicate `(address,tid)` entries still in translationq; it returns before the physical-target PFQ duplicate check. translationComplete checks cache/MSHR, pushes into PFQ without checking its existing target lines, then erases translationq. A target represented only in PFQ has no active translationq entry or allocated MSHR to match.
- All33,196 PDIP-owned admission duplicates finished translation strictly before the owner MSHR allocation. All have created==translated. They later meet the already allocated owner at admission. This is evidence for the pre-MSHR PFQ duplicate window, rather than a missing final MSHR check. PFQ insertion and negative snoop are inferred from the code path and timestamps; those two operations are not individual SQL rows.
- All68,309 PDIP-owned translation_snoop duplicates have created==translated==hit tick. Of those,66,469 were created after allocation and1,840 in the same tick; allocation identity and SQL event order show a live MSHR at observation. They are dropped by the existing early cache/MSHR check, before entering PFQ.

### Exact example: allocation699281

- Core1/tid0; slot1167663104/generation47081; owner request15032104/FTQ9485528.
- Lookup key `0x7f162cd606c0`, target VA line `0x7f162cb52080`, physical line `0x30152080`. Persisted event_trigger_line is separately `0x7f162cb1bfc0`; it is not the request lookup key.
- Anchor tick `364603374581000` is owner creation; clock period500ticks. Allocation at+1501ticks, retirement at+9000ticks.

| Relative tick | Request / FTQ | Recorded fact / source-path interpretation |
| ---: | --- | --- |
| 0 | 15032104 / 9485528 | Created and translated; later becomes initial owner |
| 500 | 15032107 / 9485529 | Created and translated before the MSHR exists; enters PFQ by code path |
| 1000 | 15032110 / 9485530 | Same lookup/target; created and translated before allocation |
| 1500 | 15032113 / 9485531 | Same lookup/target; created and translated before allocation |
| 1501 | 15032104 / 9485528 | Exactly one MSHR allocated, id699281 |
| 2000 | 15032116 / 9485532 | Translation-snoop hit; dropped at translation completion |
| 2500 through8500 | later distinct FTQs | Further13 translation-snoop hits, bringing stage count to14 |
| 8501,8502,8503 | FTQ9485529/30/31 | Earlier queued requests are dropped at admission |
| 9000 | allocation699281 | MSHR retired |

- This lifetime has exactly1 allocate,17 MSHR-hit events (3 admission+14 translation_snoop),1 retire. It does not allocate17 new MSHRs. Later FTQs repeatedly use start `0x7f162cd606a8`/end `0x7f162cd606c1`; this proves repeated predicted FTQ contexts, not that a loop committed correctly or that no squash occurred.
- PDIP issued++ runs in getPacket before cache admission; use accepted/duplicateMshr and allocation rows to interpret actual MSHR allocation.
- The six examined PDIP functions match binary source commit `f1aeeb1cfe94b5d31580a25d0f9ddea89b277380` exactly despite unrelated current worktree changes. The source reference retains the old X86 translateTiming implementation, which may complete translations synchronously; the database itself contains no per-request TLB-hit flag.
- Optimization candidates: cover `(tid,ASID/translation context,VA line)` across translationq and PFQ; after translation, compare physical line/security against PFQ as well as cache/MSHR. If extending through outstanding MSHRs, manage cancellation/failure/issue/fill lifetimes explicitly. No optimizer is implemented or performance-validated here.
- Outputs: `analysis/timing-examples-v1-20261015-2220/{timing-by-stage-owner.csv,example-events.csv,example-requests.csv,summary.json,source-reference.txt,example-timeline.png,example-timeline.pdf}`.
- Historical analysis command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_mshr_timing_examples.py --root /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902 --out /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/pdip-mshr-compact-twitter-1m10m-20261015-213902/analysis/timing-examples-v1-20261015-2220`. For reproduction choose a new output directory; the script refuses overwriting existing analysis.
