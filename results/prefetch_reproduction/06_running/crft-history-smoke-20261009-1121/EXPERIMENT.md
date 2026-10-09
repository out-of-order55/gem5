# Experiment record

## Identity and timing

- Experiment ID: crft-history-smoke-20261009-1121
- Status: complete (bounded smoke validation only)
- Purpose: validate CRFT call identities carried by BPU history and DynInst, without a separate pending map.
- Hypothesis or question: direct history cancellation preserves predicted readiness through FIFO eviction and closes every predicted-call lifecycle.
- Start time (ISO 8601 with timezone): 2026-10-09T11:21:00+08:00
- End time (ISO 8601 with timezone): 2026-10-09T11:27:00+08:00
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: 84124add6f32b912916614e4c66a11ffe5b3d1e9 plus source-built.patch and source-untracked.tar; unrelated dirty work preserved.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/binary/gem5.fast
- Binary SHA256: 545509bd56f78b8477c58d996ef717589614ce78a4ef74503b91f23a2b910e7d
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py and configuration/util; FDIP+CRFT core1 O3, 2GHz, width12, ROB512, FTQ24, 64B lines, BTB8192, CRFT512x8, budget4, PFQ40/TQ40, high-cost10, estimated service40, FEC-BTB off. SE uses crft_two_level_smoke.py, CRFT16x4, nested calls, alternating indirect targets, taken conditions and FEC-BTB off/on.

## Scope and launch

- Workload/SimPoint list: TPCC2 SID2 at 100K and 1M, Tomcat SID1 at 1M committed core1 instructions; SE nested-calls program twice; 26 C++ unit tests; synthetic 2K/20K/100K live histories.
- Warmup instructions: none; short --test-insts mode.
- Measurement instructions: none; validation-only instruction limits 100000 and 1000000.
- Per-workload timeout: FS 600s; SE 60s.
- Concurrency: runner --jobs 16, at most two FS test jobs.
- Launch command: bounded commands below; no formal or non-test experiment launched.

```sh
env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/runtime/run_prefetchers.py --config crft --workload benchbase-tpcc2.no_security_features --quick-points results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/quick-points.csv --jobs 16 --timeout 600 --test-insts 100000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/fs-100k
env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/runtime/run_prefetchers.py --config crft --workload benchbase-tpcc2.no_security_features --workload tomcat.dacapo-new --quick-points results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/quick-points.csv --jobs 16 --timeout 600 --test-insts 1000000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/fs-1m
timeout --foreground 60s results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/binary/gem5.fast --outdir=results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/se-off util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.py --binary results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/binary/nested-calls
# Repeat SE with --outdir ending se-on and --fec-btb.
```

## Statistics to validate

All call lifecycle values are lifetime counters, survive statistics reset, and use the final complete stats block of core1 CRFT `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`; SE uses `system.cpu.icache.prefetcher`. Actual instance paths must be checked in config.json.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| pendingCalls | intended CRFT instance | CrftCallLifecycle.pending | valid uncommitted predictions in any history/DynInst/FIFO holder | current <= peak <=4096 smoke guard |
| pendingCallsPeak | intended CRFT instance | per-thread lifetime peak | sum of per-thread high-water marks | positive; guard is not a hardware capacity |
| pendingCallsObserved | intended CRFT instance | observed | records allocated at FTQ insertion | observed=committed+squashed+corrected+pruned+reset+pending |
| pendingCallsCommitted | intended CRFT instance | committed | predicted identities consumed at precise CPU commit | positive; fallback identities excluded |
| pendingCallsSquashed | intended CRFT instance | squashed | identities canceled by BPU history squash | positive; repeated notification counts once |
| pendingCallsCorrected | intended CRFT instance | corrected | wrong target/direction invalidation, including commit fallback | nonnegative; old readyTick cannot train corrected target |
| pendingCallsPruned | intended CRFT instance | discarded | last release or history destruction without explicit consumption/cancellation | zero in integration smoke; changed definition, not comparable to old FTQ pruning |
| pendingCallsReset | intended CRFT instance | reset | valid pending identities invalidated by tracker epoch reset | nonnegative; includes records outside FIFO |
| existing lookup/training/request/feedback | intended CRFT instance | final stats block | relation and request lifecycle | lookups=hits+misses; accepted=call+cond<=attempts; translationRequests=data+target; residual in [0,TQ]; feedback=penalties+stale |
| demand / accepted | CRFT and same L1-I | final stats block | observed misses / accepted CRFT requests | icacheMissesObserved=demandMisses; pfIssued=requestor HardPFReq.mshrMisses |
| instruction count / hostSeconds | core1 / root | final stats block | bounded test completion / host time | limit<=count<=limit+12; time positive; no performance normalization |

### Smoke validation

- Smoke command: commands above; `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/call_region_footprint_table.test.opt -j32`; run C++ target; `g++ -O2 -std=c++17 -Isrc -Ibuild/X86 util/prefetch_reproduction/plots/03_diagnostics/crft_tracker_scaling.cc -o <root>/binary/tracker-scaling`; run scaling binary to tracker-scaling.csv.
- Expected completion marker: FS end of short instruction test; SE exiting with last active thread context, code0.
- Expected values, bounds, or closure relations: table above; FIFO eviction must preserve live call_id/readyTick; return retains FIFO but closes owner; reset reaches evicted records; no duplicate counter decrement; target correction invalidates miss snapshot.
- Smoke result and evidence: build passed; 26/26 C++ tests, 3/3 FS, 2/2 SE and 3/3 synthetic cases passed. Actual config instances and final complete blocks validated; all call/request/feedback closures passed; no unexplained discarded records.

## Formal acceptance gate

- Required completion marker for every workload: smoke markers above; formal experiments are outside this validation scope and must be user-started through wrapper.
- Required nonempty files: gem5.log, stats.txt, config.json; FS also command.json, exit-status.json, time.txt.
- Required database integrity checks: SQLite integrity_check for any produced SQLite; SQL disabled.
- Required residual-process check: no runner or gem5 child referring to this experiment after completion; unrelated existing processes preserved.
- Required completed/total count: 3/3 FS, 2/2 SE, 26/26 unit tests, 3/3 synthetic cases.

## Analysis and outputs

- Completion-check command: validators below check log markers, intended config instances, final stats blocks and FS process exit status.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_two_level_smoke.py --history --run-dir results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/se-off --run-dir results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/se-on --out results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/analysis-se`
- Figure command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_lifecycle_smoke.py --history --root results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121 --case fs-100k benchbase-tpcc2.no_security_features 2 100000 --case fs-1m benchbase-tpcc2.no_security_features 2 1000000 --case fs-1m tomcat.dacapo-new 1 1000000 --out results/prefetch_reproduction/06_running/crft-history-smoke-20261009-1121/analysis`
- Expected per-workload tables/figures: analysis/lifecycle-smoke.csv, validation.json, lifecycle-smoke.png/pdf; analysis-se/smoke.csv, closure.json; tracker-scaling.csv.
- Normalization and GeoMean rule: none; different binary from historical runs, no workload speedup/aggregate causal claim.
- Known limitations and unknown_or_overlap cases: no host hotspot profile; BPU/RAS lifecycle is reused, speculative RAS return addresses do not replace committed CRFT owner frames. Six recent candidates and active owner stack remain by design.

## Final result

- Final status: complete (smoke only).
- Completed/total: 26/26 C++ tests, 3/3 FS, 2/2 SE, 3/3 synthetic cases. Process inspection found no test runner/gem5 remaining; unrelated processes preserved. No SQLite produced.
- Failed or retried workloads: no simulation failure or retry. Initial validator rejected omitted zero-valued Tomcat CRFT MSHR row; validator now proves zero using the emitted total/requestor sum. No binary/statistic change or rerun required for this parser boundary.
- Evidence links: build.log, unit-tests.log, source-built.patch, source-untracked.tar, binary/SHA256SUMS, analysis/lifecycle-smoke.csv, analysis/validation.json, analysis/lifecycle-smoke.png, analysis/lifecycle-smoke.pdf, analysis-se/closure.json, tracker-scaling.csv.
- Interpretation: TPCC2 100K/1M and Tomcat 1M committed core1 instructions100003/1000005/1000003; core0 instructions271742/1917025/6172; hostSeconds7.45/42.70/9.70; process wall25.572/59.867/27.614s. pending current0/3/3, peak76/76/76, observed23660/197297/78585, committed1813/22756/10144, squashed21812/174444/67143, corrected35/94/1295; pruned/reset both zero. Lifecycle equality holds in each case. TPCC2 accepted CRFT requests99/4609; Tomcat accepted0 with3 completed translations. SE each601=301 committed+299 corrected+1 squashed, pending0/peak2; FEC-BTB updates0/4. Synthetic500 cancellations with2K/20K/100K live histories took4.078/5.190/4.798 microseconds; all histories canceled/released and counters closed. This tests direct cancellation cost, not the previous unrelated-FTQ lookup operation or workload speedup.
- Causal/performance claims and limits: no formal performance result.
