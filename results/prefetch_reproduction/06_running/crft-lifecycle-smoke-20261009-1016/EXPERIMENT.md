# Experiment record

## Identity and timing

- Experiment ID: crft-lifecycle-smoke-20261009-1016
- Status: complete (bounded smoke validation only)
- Purpose: validate pending-call lifecycle cleanup and host-runtime scaling.
- Hypothesis or question: consumed wrong-path predictions retain pending state; indexed squash and in-order retirement cleanup should bound it.
- Start time (ISO 8601 with timezone): 2026-10-09T10:16:00+08:00 (preparation)
- End time (ISO 8601 with timezone): 2026-10-09T10:33:00+08:00
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: f909fb5db65ca39d1ac242117343bb5065ad0206 plus dirty source; exact patch retained in source-built.patch.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/binary/gem5.fast
- Binary SHA256: 0c54a890d6bf9380b802c23b02b95a1967cdba8e0836ed78c4db31c36e9b3390
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py and configuration/util; FDIP+CRFT, core1 O3, 2GHz, width12, ROB512, FTQ24, 64B lines, BTB8192, CRFT512x8, two targets, three cond footprints, budget4, PFQ40/TQ40, high-cost10, estimated service40, FEC-BTB disabled.
- Inputs: external read-only kernel/disk/checkpoints/clusters under /data1/GB/gem5-svr-bench, same paths as the old 11-workload experiment. quick-points.csv freezes SID selection. This smoke is not a reusable performance baseline.

## Scope and launch

- Workload/SimPoint list: TPCC2 SID2 at 100K; TPCC2 SID2 and Tomcat SID1 at 5M committed core1 instructions; CRFT only. Existing bounded SE smoke also exercises FEC-BTB off/on.
- Warmup instructions: none; --test-insts short-test mode
- Measurement instructions: none; smoke limits are 100000 and 5000000
- Per-workload timeout: 100K 300s; 5M 900s; SE 60s
- Concurrency: runner --jobs 16, at most two FS smoke jobs; no formal matrix launched
- Launch command: the following two bounded smoke commands; successful commands require PDIP_REPO_ROOT=/data1/GB/gem5 and absolute --out paths as recorded in per-job command.json.
- Smoke command: the following commands with those environment/path corrections; no formal matrix.

```sh
env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/runtime/run_prefetchers.py --config crft --workload benchbase-tpcc2.no_security_features --quick-points results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/quick-points.csv --jobs 16 --timeout 300 --test-insts 100000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/fs-100k-retry
env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/binary/gem5.fast PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/configuration/svr-simpoint-run-x86.py python3 results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/runtime/run_prefetchers.py --config crft --workload benchbase-tpcc2.no_security_features --workload tomcat.dacapo-new --quick-points results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/quick-points.csv --jobs 16 --timeout 900 --test-insts 5000000 --out /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/fs-5m
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| pendingCalls | core1 CRFT prefetchers1 | single complete stats block | currently retained uncommitted predictions | 0 <= current <= peak |
| pendingCallsPeak | core1 CRFT prefetchers1 | single complete stats block | sum of lifetime per-thread high-water marks; survives stats reset | positive and <=4096 smoke guard; compare 100K and 5M |
| pendingCallsPruned | core1 CRFT prefetchers1 | single complete stats block | unmatched older FTQ records removed at committed controls | positive in FS validation; not a count of committed calls |
| pendingCallsSquashed | core1 CRFT prefetchers1 | single complete stats block | records removed by FTQ/instruction squash | positive in FS validation |
| lookup/training/request/feedback | core1 CRFT prefetchers1 | single complete stats block | existing relation lifecycle | lookup=hit+miss; accepted=call+cond; translationRequests=data+target; feedback=penalties+stale; translation residual in [0,TQ] |
| icacheMissesObserved / pfIssued | core1 CRFT and L1-I | single complete stats block | observed demand misses / accepted prefetch requests | equals demandMisses / CRFT requestor HardPFReq.mshrMisses |
| thread_0.numInsts / hostSeconds | core1 / root | single complete stats block | stopped instruction count / host simulation time | requested count to requested+12; host time positive |
| time.txt / exit-status.json | process | GNU time / runner | host wall/user/RSS and timeout/exit evidence | successful exit, marker, nonempty stats and positive wall |

### Smoke validation

- Expected completion marker: end of short instruction test; SE exits with code0.
- Expected values, bounds, or closure relations: table above; 4096 is a conservative smoke guard, not a derived hardware capacity. Unit tests cover stale snapshots, sibling calls, nested owner, return FIFO, two targets and merged owners.
- Smoke result and evidence: passed; build, 21/21 C++ unit tests, 3/3 runner success/failure/timeout tests, 3/3 FS tests and 2/2 SE tests. Synthetic scaling removes all pending state at retirement and changes unrelated squash to logarithmic lookup.
- SE smoke commands: `gcc -nostdlib -static -Wl,-e,_start util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.S -o /tmp/crft-lifecycle-se-20261009`; `timeout --foreground 60s results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/binary/gem5.fast --outdir=results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/se-off util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.py --binary /tmp/crft-lifecycle-se-20261009`; repeat with --outdir ending se-on and --fec-btb. gem5 stdout/stderr is recorded as each run's gem5.log; SE validation: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_two_level_smoke.py --run-dir results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/se-off --run-dir results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/se-on --out results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/analysis-se`.

## Formal acceptance gate

- Required completion marker for every workload: this test uses end of short instruction test; no formal matrix authorized for agent launch.
- Required nonempty files: gem5.log, stats.txt, config.json, config.ini, command.json, time.txt, exit-status.json.
- Required database integrity checks: SQLite integrity_check if any DB is produced; SQL disabled.
- Required residual-process check: no smoke runner/gem5 child referencing this directory.
- Required completed/total count: 3/3 FS tests plus 2/2 SE tests.
- Progress diagnostic: SIGUSR1 at 2026-10-09T10:27+08:00 dumps TPCC2 cumulative statistics without resetting. Validate the final complete block; TPCC2 5M has two blocks. Intermediate core1 instructions 3223790, core0 instructions 70290825, hostSeconds447.22, pending0/peak82. These system instructions explain why core1-only instruction count is insufficient to extrapolate host time; they do not alone establish a causal model.
- Profiling limits: perf_event_paranoid=4 denies perf sampling; Yama denies debugger attachment. No hotspot profile was obtained; system policy was not modified.

## Analysis and outputs

- Completion-check command: inspect exit-status.json and marker in each gem5.log; validator below checks both.
- Analysis/CSV command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_lifecycle_smoke.py --root results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016 --out results/prefetch_reproduction/06_running/crft-lifecycle-smoke-20261009-1016/analysis
- Figure command: same validator writes lifecycle-smoke.png and lifecycle-smoke.pdf.
- Expected per-workload tables/figures: lifecycle-smoke.csv, validation.json, lifecycle-smoke.png/pdf; SE closure.json and smoke.csv.
- Normalization and GeoMean rule: no performance speedup/GeoMean; host runtime is a software diagnostic. Prior runs used a different binary.
- Known limitations and unknown_or_overlap cases: no live profile from the old timed-out experiment; this smoke cannot establish formal 110M completion. pfUnused is broadcast by Multi, so use unusefulFeedback.

## Final result

- Final status: complete (smoke only)
- Completed/total: 3/3 FS and 2/2 SE; no residual runner/gem5 process at 2026-10-09T10:33:00+08:00; no SQLite generated.
- Failed or retried workloads: first 100K setup omitted PDIP_REPO_ROOT for the relocated frozen runner; inferred cwd caused GNU time to fail before gem5 started. Its artifacts are excluded; retry at fs-100k-retry passes. No simulated test failed or timed out.
- Evidence links: source-built.patch, source-status.txt, build.log, binary/gem5.fast, frozen runtime/configuration, analysis/
- Interpretation: TPCC2 100K / TPCC2 5M / Tomcat 5M hostSeconds 7.85/732.74/53.35, process wall 26.066/750.407/70.936s; pending current 0/19/5, lifetime peak76/82/76, pruned2939/136146/59105, squashed18885/840029/248484. All lookup/training/translation/feedback/demand/accepted closures pass. SE pending peak2; pruning0/squash3 validates zero/nonzero counter behavior. FEC-BTB off/on updates0/4.
- Synthetic result: 500 unrelated squashes with 2K/20K/100K retained observations take 0.0000165/0.0000391/0.0000508s; retirement clears all. Old scan cost at100K was about0.847s. This is a microbenchmark, not workload speedup.
- Runtime limitation: TPCC2 5M includes115350759 committed core0 instructions; Tomcat includes8180. Host cost cannot be extrapolated from core1-only instruction count. perf/debugger policies prevented sampling, so no claim about hotspot percentage.
- Causal/performance claims and limits: host runtime and pending state only; no hardware performance or cross-binary speedup claims.
