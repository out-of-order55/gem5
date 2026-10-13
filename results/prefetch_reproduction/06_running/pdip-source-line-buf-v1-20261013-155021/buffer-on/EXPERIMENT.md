# Experiment record

## Identity and timing

- Experiment ID: `pdip-source-line-buf-v1-20261013-155021`
- Status: `planned; not launched`
- Purpose: 使用redirect源分支行及源FTQ时间修正，只测 buf-trigger：逐 workload IPC、PDIP accuracy/timelyRate 与训练选择计数。
- Hypothesis or question: FTQ 自身 key 查询、无 redirect 仍查询；buf训练key为redirect源分支行，时间仅绑定该动态分支自身源FTQ的真实查询；miss-refill+10cycles 在正式 workload 下是否满足统计闭合，其请求表现如何。
- Start time (ISO 8601 with timezone): preflight prepared `2026-10-13T15:50:21.888535+08:00`; execution start to be recorded by user-launched wrapper.
- End time (ISO 8601 with timezone): not launched; recorded by wrapper and acceptance after completion.
- Replacement experiment, if rejected: replaces rejected pdip-ftq-lookup-buf-v1-20261013-141022; invalid successor-binding run was stopped and excluded; no old measurements reused.

## Source and binary

- Repository branch: `pdip`
- Source commit: `ccda745ce2d544887daf3437c9d9bad1cf7d10b5` plus preserved dirty dependencies; binary from accepted source-line smoke, with 8 relevant source hashes rechecked unchanged. See `source/current-tracked.patch.gz` and tested source hashes.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/binary/gem5.fast`
- Binary SHA256: `d485ba83d7815cc6dc4b5b25f339bb00914c8d59b7426f676effe705e9cc1c30`
- Configuration file and relevant parameters: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/configuration/svr-simpoint-run-x86.py`; FDIP+PDIP, unified-trigger,512sets×8ways,tag10,training25%,BTB8192,buffer6,queue-margin10cycles,ignore_returns=true. Direct target encoding; source-relative,target-dictionary,timely-trigger,FEC-BTB,ideal-FEC,victim-BTB,SQLite disabled.
- Frozen binary/configuration/runner/runtime/input/source hashes: provenance.json. All70 external input identities unchanged; recorded full input hashes reused only after identity equality. Binary/configuration/runner are copied from accepted current-code smoke; no rebuild required for this command.

## Scope and launch

- Workload/SimPoint list: verilator:0; kafka.final:2; benchbase-tpcc2.no_security_features:2; tomcat.dacapo-new:1; benchbase-ycsb:3; benchbase-twitter:3; benchbase-voter:3; benchbase-smallbank:1; benchbase-tatp:0; benchbase-sibench:0; benchbase-noop:0; frozen inputs/quick-points.csv, one selected SimPoint per workload. CSV historical IPC columns are selection provenance only and are not current baselines.
- Warmup instructions: 10000000 (10M).
- Measurement instructions: 100000000 (100M).
- Per-workload timeout: 24000 seconds.
- Concurrency: jobs16 maximum; 11 tasks, buffer-on only.
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/buffer-on --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 604800 -- python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 --arm buffer-on --jobs 16 --timeout 24000`

```bash
cd /data1/GB/gem5
util/prefetch_reproduction/run_experiment.sh run --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/buffer-on --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 604800 -- python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/run_pdip_buffered_refill_arm.py --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 --arm buffer-on --jobs 16 --timeout 24000
```

Equivalent user entrypoint: `bash results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/launch-user.sh`.
Wrapper, runner and gem5 processes must be started by the user. Preparation/dry-run create no gem5 process. Wrapper wall timeout604800seconds; progress interval30seconds; no force/overwrite/restart old outputs.

## Statistics to validate

Configured PDIP instance: `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; CPU `board.processor.cores1.core`. Read two stats blocks: first10M warmup, second/final100M measurement. Core0/core2 are service CPUs without decoupled FTQ. History can carry across reset; binding now occurs atomically at redirect admission, so source binding closure is exact in both blocks.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| ftqInsertions/tableLookups/branchBlockLookups/nipLookups | core1 PDIP | FTQInsert/query, both blocks | each insertion queries its own FTQ key | tableLookups=ftqInsertions=branchBlockLookups+nipLookups; tableLookups=predictorHits+predictorMisses |
| bufferedTriggerNoSourceLookups | core1 PDIP | FTQInsert, both blocks | CHANGED semantics: queries performed without redirect, not skipped | 0<=noSourceLookups<=tableLookups; smoke1046 and all117392 FTQ insertions queried; formal natural coverage may differ |
| bufferedTriggerObserved; bufferedRedirectSeen/Ignored/Rejected/Duplicate | each PDIP instance | applied redirect probe, both blocks | unique applied dynamic branch event admissions | seen=observed+ignored+rejected+duplicate; production unit tests verify dedup and return policy |
| bufferedTriggerLookups; tableKey/lookupTick; Squashed | core1 PDIP | redirect admission / squash | source branch line key and its own dynamic source FTQ query time | queryKey=source branch key, queryTick<=redirectTick; successor FTQ must not provide key/time |
| bufferedTriggerSourceLookupMissing/Mismatch | each PDIP instance | redirect admission, both stats blocks | NEW: missing source snapshot or incompatible source key/time; exclude timing/fallback | observed=bound+missing+mismatch; production helper rejects successor/future query and same-PC recurrence mixing |
| bufferedTriggerSelected/TimelySelected/Fallback/NoEligibleHistory/LeadCycles | core1 PDIP | matched refill selection | latest timely or earliest valid pre-miss fallback | selected=timely+fallback=histogram samples=sum(all numeric bins); +10cycles boundaries tested |
| bufferedTriggerOriginalRedirect/NoSourceTraining/lastTakenTriggers | core1 PDIP | final training gate | missing source only blocks training; buf uses selected redirect source-branch tableKey; original fallback also requires matching source evidence | lastTakenTriggers=0; noSource never suppresses FTQ lookup |
| pdipQueueIssued/pdipAccepted/pdipDropped/pdipAcceptedRefills/pdipOutstandingInflight | core1 PDIP | both blocks | measured request cohort | issued=accepted+dropped; accepted=acceptedRefills+inflight; acceptedRefills=V2.fillSamples; accepted=V2.accepted |
| prefetchMetricsV2 | core1 FDIP/PDIP/Multi,L1I | both blocks | request lifecycle/outcome/PFQ/provenance | frozen V2 validator: candidate/translation/queue/dequeue/outcome/shared-demand/requestor closure |
| thread_0.numInsts; commitStats0.numInsts; numCycles; ipc | core1 CPU | warmup/final | ROI instruction interval and measured IPC |10M/100M macro instruction bounds; IPC=committed instructions/cycles within rounding |
| SQL fields | none | disabled | no SQL instrumentation involved | unexpected SQLite rejects acceptance |

### Smoke validation

- Smoke command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_pdip_buffered_refill_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/preflight-smoke-recheck --redirect-events --queue-margin 10 --ftq-lookup --source-lookup`; reproduces analysis of accepted tests, not a new simulation. Test launch/build commands in `/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/EXPERIMENT.md`.
- Expected completion marker: exactly one `end of short instruction test` per compression100K arm, exit0.
- Expected values, bounds, or closure relations: tableLookups=FTQ insertions for both arms; buffer-on noSource1046,117392queries,ignoredReturn33; source1641=bound1559+missing0+mismatch82; selection147=147timely+0fallback; buffer-off all dedicated buffer counters zero; config/V2 closure.
- Smoke result and evidence: gem5.fast build,27/27 production-helper tests,2/2 current-code100K compression tests passed; frozen binary matches tested binary SHA256. `/data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/pdip-source-line-smoke-20261013-145928/analysis/validation.json`, build.log,unit-tests.log. New analyzer FTQ/source gates checked against test stats and reject corrupted counts; source closure validates all3 PDIP instances×2 smoke arms. Source time ordering, exact margin, missing/mismatched/future queries, dynamic identity, dedup and squash have27 helper tests.
- Limits: one compression short test per arm verifies paths and counters; it does not establish Kafka IPC or performance benefit.

## Formal acceptance gate

- Required completion marker for every workload: exactly one `end of SimPoint interval`, expected warmup marker; exit0 and no timeout,cancellation,fatal,panic/assert or traceback.
- Required nonempty files: gem5.log,stats.txt,config.json,config.ini,command.json,command.sh,exit-status.json,time.txt; wrapper run-status/launch/progress/launcher records.
- Required database integrity checks: SQLite disabled; reject unexpected database before aggregation.
- Required residual-process check: no experiment-owned wrapper,runner,gem5 process after completion; strict analyzer checks /proc.
- Required completed/total count: 11/11; wrapper complete/exit0,discovered11,completed11,failed0,incomplete0,pending0; all hashes/config/core/ROI/closure gates pass.
- Legacy fills carried in from warmup are recorded separately; V2 accepted cohort is the denominator for accuracy/timeliness.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/buffer-on --follow`; strict final acceptance by analyzer below.
- Analysis/CSV command: `python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/analysis`
- Figure command: same analyzer emits analysis/buffer-on.png and .pdf after11/11acceptance.
- Expected per-workload tables/figures: per-workload.csv,validation.json,buffer-on.png/.pdf; raw instructions/cycles,IPC,V2 request outcomes,accuracy,timelyRate,redirect/buffer/FTQ query counters.
- Normalization and GeoMean rule: single arm; rawIPC only, accuracy=(timely+late)/accepted, timelyRate=timely/(timely+late); raw counts summed if pooled ratios are reported. No partial aggregate,baseline normalization or speedup/GeoMean. New same-binary T0 is required for controlled relative IPC; old measurements are not current baselines.
- Known limitations and unknown_or_overlap cases: fixed+10PQ allowance,6event history at refill; no per-miss freezing/adaptivePQ/cache-ready redesign. Source query missing/mismatch does not invent target time; 82 smoke mismatches have no event-level cause attribution. One selected quickSimPoint each,not all-SimPoint weighted/multiseed study. Source-relative/context modes untested. Selection timely fraction and actual prefetch usefulness have different denominators; pending/unknown remain explicit.

```bash
util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/buffer-on --follow
python3 results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/runtime/util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_redirect_margin_buf.py --root results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021 --out results/prefetch_reproduction/06_running/pdip-source-line-buf-v1-20261013-155021/analysis
```

## Final result

- Final status: planned, not launched.
- Completed/total: 0/11; no formal process started during preparation.
- Failed or retried workloads: none scheduled or run.
- Evidence links: provenance.json,source/,inputs/quick-points.csv,accepted current-code smoke; preflight-validation.json after preparation checks.
- Interpretation: await user launch and full11/11acceptance.
- Causal/performance claims and limits: none at preparation; previous Kafka measurements describe prior implementation.

Preparation validation: both preflight documents passed;11 dry-run argv validated (binary/config/scope/profile/margin/ROI),frozen hashes and all70 external identities checked,Python/shell syntax passed,current-code smoke2/2 rechecked,FTQ and source closure corruption rejected,no gem5 processes launched or remaining. See preflight-validation.json and dry-run-commands.json.
