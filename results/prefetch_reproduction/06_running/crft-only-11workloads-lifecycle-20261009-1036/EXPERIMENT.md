# Experiment record

## Identity and timing

- Experiment ID: crft-only-11workloads-lifecycle-20261009-1036
- Status: planned; prepared for user launch, no formal process started
- Purpose: rerun CRFT-only after pending-call cleanup, preserving the requested 11-workload scope.
- Hypothesis or question: does bounded pending state eliminate growing simulator overhead and permit the complete matrix to pass all lifecycle checks?
- Start time (ISO 8601 with timezone): 2026-10-09T10:36:00+08:00 (preparation; actual launch recorded by wrapper)
- End time (ISO 8601 with timezone): not started
- Replacement experiment, if rejected: none; replaces the incomplete indexed run for future measurement, without mixing its results.

## Source and binary

- Repository branch: pdip
- Source commit: d9f74e24893fe3b91a05ad5d25321ae59856724e plus pre-existing dirty dependencies; source-built.patch, source-status.txt and source-untracked retain the actual build inputs.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/binary/gem5.fast
- Binary SHA256: 0c54a890d6bf9380b802c23b02b95a1967cdba8e0836ed78c4db31c36e9b3390
- Configuration file and relevant parameters: frozen configuration/svr-simpoint-run-x86.py and configuration/util; measured core1 X86 O3 2GHz/width12/ROB512/IQ194/FTQ24, 64B lines, BTB8192, L2 LRU. FDIP+CRFT uses --fdp --crft; FDIP PFQ40/TQ64, CRFT512x8/two links/three shared cond footprints/five-bit mask/budget4/PFQ40/TQ40/high-cost10/service40. PDIP, FEC-BTB, ideal and victim BTB disabled.
- Input provenance: inputs/quick-points.csv and input-paths.json specify workload/SID and external inputs. Frozen binary/configuration/runtime/input selection are hashed. All external kernels/disks/selected checkpoint files/SimPoint files are SHA256 hashed at preparation; launch and completion reject changes to their size/mtime. External data stay in their original read-only experiment inputs; changing them requires a new experiment.

## Scope and launch

- Workload/SimPoint list: verilator/0, kafka.final/2, benchbase-tpcc2.no_security_features/2, tomcat.dacapo-new/1, benchbase-ycsb/3, benchbase-twitter/3, benchbase-voter/3, benchbase-smallbank/1, benchbase-tatp/0, benchbase-sibench/0, benchbase-noop/0; CRFT only, 11 runs.
- Warmup instructions: 10000000 core1 committed instructions
- Measurement instructions: 100000000 core1 committed instructions
- Per-workload timeout: 24000 seconds; outer wall timeout604800 seconds
- Concurrency: outer and inner --jobs16; at most11 gem5 processes for this scope
- Launch command: user executes `sh results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/launch.sh` from /data1/GB/gem5. The script validates frozen inputs, uses the mandatory outer wrapper and analyzes only after all runs finish. Exact wrapper command:

```sh
util/prefetch_reproduction/run_experiment.sh run \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036 \
  --expected-runs 11 --jobs 16 --interval 30 --wall-timeout 604800 -- \
  env PDIP_REPO_ROOT=/data1/GB/gem5 PDIP_BENCH_ROOT=/data1/GB/gem5-svr-bench \
  PDIP_CKPT_ROOT=/data1/GB/gem5-svr-bench \
  PDIP_GEM5_BIN=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/binary/gem5.fast \
  PDIP_GEM5_CONFIG=/data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/configuration/svr-simpoint-run-x86.py \
  python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/runtime/run_prefetchers.py \
  --config crft --checkpoint-kind simpoint \
  --workload verilator --workload kafka.final \
  --workload benchbase-tpcc2.no_security_features --workload tomcat.dacapo-new \
  --workload benchbase-ycsb --workload benchbase-twitter --workload benchbase-voter \
  --workload benchbase-smallbank --workload benchbase-tatp --workload benchbase-sibench \
  --workload benchbase-noop \
  --quick-points /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/inputs/quick-points.csv \
  --jobs 16 --timeout 24000 --warmup-insts 10000000 --measurement-insts 100000000 \
  --out /data1/GB/gem5/results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/formal
```

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| pendingCalls, pendingCallsPeak | core1 L1-I prefetchers1 CRFT | final complete stats block | current pending predictions; sum of lifetime per-thread peaks (survives stats reset) | 0<=current<=peak<=4096 conservative growth guard; exceeding guard requires investigation |
| pendingCallsPruned, pendingCallsSquashed | core1 CRFT | final complete stats block | unmatched old FTQ calls removed at committed controls; pending calls removed by FTQ/ROB squash | nonnegative; smoke proves both nonzero and SE pruning zero; do not interpret as all wrong-path instructions |
| lookups/hits/misses | core1 CRFT | final complete stats block | relation table lookups | lookups=hits+misses |
| trainAccepted/callTrainAccepted/condTrainAccepted | core1 CRFT | final complete stats block | accepted FEC relation training | accepted=call+cond |
| translationRequests/dataPrefetches/targetPrefetches/success/failures | core1 CRFT | warmup and final complete blocks | new translations and their completion | requests=data+target; end outstanding=warmup residual+measurement requests-success-failures; start/end in[0,TQ40]; translation failures do not penalize confidence |
| unusefulFeedback/confidencePenalties/staleFeedback | core1 CRFT | final complete stats block | relation-specific unused feedback | feedback=penalties+stale; child pfUnused excluded because Multi broadcasts |
| icacheMissesObserved/demandMisses | core1 CRFT/L1-I | final complete stats block | demand misses observed | exact equality |
| pfIssued/HardPFReq.mshrMisses requestor | core1 CRFT/L1-I | final complete stats block | accepted CRFT requests | exact equality; total requestors=FDIP+CRFT; Multi issued=accepted+late; late=cache/MSHR/WB drops |
| thread_0.numInsts/numCycles/ipc | board.processor.cores1.core | final complete stats block | measurement instructions/cycles/IPC | instructions100M to100M+12; ipc=inst/cycles within1e-6 |
| btbUpdates | core1 CRFT | final complete stats block | FEC-BTB writes | zero when disabled |
| hostSeconds/time.txt/exit-status.json | root/process | final block/GNU time/runner | simulation host time, process time/RSS/exit | positive timing, exit0, no timeout/cancellation |

### Smoke validation

- Smoke command: recorded in ../crft-lifecycle-smoke-20261009-1016/EXPERIMENT.md; TPCC2 SID2 100K then TPCC2 SID2/Tomcat SID1 5M --test-insts; SE FEC-BTB off/on.
- Expected completion marker: end of short instruction test; SE CRFT smoke exit code0
- Expected values, bounds, or closure relations: exact configured core1 CRFT instance, closures above, bounded lifetime peak; 21 C++ unit tests cover training identity, stale generation/version, two targets, masks, merged owners and cleanup.
- Smoke result and evidence: 3/3 FS and2/2 SE passed on identical binary SHA256; TPCC2 100K/5M pending peaks76/82, Tomcat5M peak76; hostSeconds7.85/732.74/53.35; observed/pruned/squash counters emitted at intended instance and all closures pass. frozen smoke-validation.json links this binary; source smoke analysis remains in the original smoke directory.

## Formal acceptance gate

- Required completion marker for every workload: exactly one end of SimPoint interval and one end of warmup, starting to simulate SimPoint; exit0 and no timeout/fatal/panic/assertion/traceback.
- Required nonempty files: each run gem5.log, stats.txt, config.json, config.ini, time.txt, command.json, process.json, exit-status.json; wrapper status complete11/11 and matching frozen binary/configuration/input scope.
- Required database integrity checks: SQLite integrity_check=ok for any emitted database; SQL disabled, none expected.
- Required residual-process check: frozen-input verifier checks no experiment runner/gem5 remains after wrapper returns; preserve unrelated processes.
- Required completed/total count: 11/11; do not publish partial IPC/MPKI aggregate or GeoMean.

## Analysis and outputs

- Completion-check command: `util/prefetch_reproduction/run_experiment.sh status --out results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036 --follow`
- Analysis/CSV command: `python3 results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/runtime/analyze_crft_11workloads.py --root results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036 --out results/prefetch_reproduction/06_running/crft-only-11workloads-lifecycle-20261009-1036/analysis`
- Figure command: same analyzer emits crft-summary.png/pdf with per-workload IPC and L1-I MPKI.
- Expected per-workload tables/figures: analysis/crft-per-workload.csv, validation.json, crft-summary.png/pdf.
- Normalization and GeoMean rule: CRFT-only per-workload raw IPC/cycles/misses/usefulness/activity/runtime; prior FDIP/PDIP binaries differ, so no normalized comparison or GeoMean. Baseline normalization requires a new same-binary complete comparison.
- Known limitations and unknown_or_overlap cases: smoke establishes bounded pending state, not formal110M completion or hotspot proportions. TPCC2 host work includes other cores (5M core1 smoke includes115M core0 instructions); host time is distinct from architectural performance. External size/mtime validation assumes files are not modified while restoring original timestamps.

## Final result

- Final status: prepared, awaiting user launch
- Completed/total: 0/11 formal; no formal process started by agent
- Failed or retried workloads: none
- Evidence links: smoke-validation.json, frozen-manifest.json, binary/SHA256SUMS, source-built.patch, source-status.txt, source-untracked/, input-paths.json, launch.sh
- Interpretation: pending user execution and11/11 acceptance
- Preparation validation: wrapper preflight passed; launch.sh shell syntax passed; dry-run emitted11 CRFT commands without launching gem5; frozen input verification passed70 external files; analyzer selects expected first/final TPCC2 smoke blocks, rejects the old incomplete matrix, and passes3 reset-boundary translation-accounting tests. Analyzer has not accepted a new formal matrix because none has run.
- Causal/performance claims and limits: no formal performance claim yet; old incomplete results remain excluded.
