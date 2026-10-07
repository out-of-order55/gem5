# Experiment record

## Identity and timing

- Experiment ID: `crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924`
- Status: `complete`
- Purpose: Validate the PDIP cache probe listener fix and rerun CRFT+FDIP versus canonical FDIP+PDIP on TPCC2 after the prior formal PDIP arm was invalidated.
- Hypothesis or question: Does registering PDIP Hit/Miss listeners through the parent cache probe manager restore PDIP miss observation, training, and request issuance without reintroducing duplicate callbacks?
- Start time (ISO 8601 with timezone): `2026-10-07T08:59:24+08:00`
- End time (ISO 8601 with timezone): `2026-10-07T09:10:37+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `f5d78b6b9c` (PDIP listener ordering fix); prior probe guards are in `55fc082bc9`. The repository had pre-existing unrelated dirty changes; the launch-time status snapshot is `source-status.txt`, so this result is a same-binary diagnostic comparison rather than a clean-tree release measurement.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/gem5.fast`
- Binary SHA256: `504f1158f3136c014111c642bb0918152edb7caf0cf39d9d41cff33e5a167c38` (build log: `/tmp/pdip-cache-listener-fix-build-20261007.log`)
- Configuration file and relevant parameters: X86 O3 full-system TPCC2 SimPoint 2, BTB8192; CRFT arm `--crft --fdp` with CRFT FEC-BTB enabled; PDIP arm `--pdip --pdip-key-mode unified-trigger`, 512 sets x 8 ways, 10-bit tag, 25% training, canonical PDIP FEC-BTB disabled.

## Scope and launch

- Workload/SimPoint list: `benchbase-tpcc2.no_security_features`, `benchbase-tpcc`, `sid=2`
- Warmup instructions: smoke 100,000; formal 1,000,000
- Measurement instructions: smoke 100,000; formal 1,000,000
- Per-workload timeout: 24,000 seconds
- Concurrency: 1; CRFT and PDIP sequential
- Launch command: `sh /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/launch.sh crft`; after completion `sh /data1/GB/gem5/results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/launch.sh pdip`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `thread_0.numInsts,numCycles,ipc` | `board.processor.cores1.core` | O3 core final block | measurement performance | IPC = instructions / cycles; instructions near target |
| L1I `demandMisses::processor.cores1.core.inst` | `board.cache_hierarchy.l1icaches1` | L1I cache final block | demand instruction misses | nonzero, same scope |
| PDIP `instCacheMisses,missesMatchedFTQ,trainingEvents,issued` | `l1icaches1.prefetcher.prefetchers1` | PDIP stats | PDIP cache-miss observation, training and issue | `instCacheMisses == L1I demand miss` within probe scope; training/issue may be zero only in smoke if no eligible stalls |
| PDIP lifecycle `pdipQueueIssued,pdipAccepted,pdipDropped` | `l1icaches1.prefetcher.prefetchers1` | PDIP stats | exact request lifecycle | `pdipQueueIssued = pdipAccepted + pdipDropped` |
| CRFT `icacheMissesObserved,trainAccepted,pfIssued,pfUseful` | `l1icaches1.prefetcher.prefetchers0` | CRFT stats | CRFT observation and usefulness | `icacheMissesObserved == L1I demand miss`; analyzer closures pass |
| FDIP `pfIssued,pfUseful` | `l1icaches1.prefetcher.prefetchers1` | FDIP stats | FDIP activity | analyzer requestor closure passes |

### Smoke validation

- Smoke command: `/usr/bin/time -v -o results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/smoke/pdip/benchbase-tpcc2.no_security_features/simpoint-2/time.txt timeout 24000 results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/gem5.fast --outdir=results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/smoke/pdip/benchbase-tpcc2.no_security_features/simpoint-2 gem5-configs/svr-simpoint-run-x86.py --workload benchbase-tpcc --sid 2 --kernel /data1/GB/gem5-svr-bench/wkdir/amd64-java/kernel --disk /data1/GB/gem5-svr-bench/wkdir/amd64-java/disk.img --checkpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-checkpoints --simpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-clusters --btb-entries 8192 --warmup-insts 100000 --measurement-insts 100000 --pdip --pdip-key-mode unified-trigger`
- Expected completion marker: `end of SimPoint interval`
- Expected values, bounds, or closure relations: PDIP `instCacheMisses` equals L1I demand misses; `missesMatchedFTQ + missesMatchedRecentFTQ` is nonzero; lifecycle closure holds; no fatal/assert/timeout/residual process.
- Smoke result and evidence: PASS. The 100K PDIP run exited 0 and contains both completion markers. `instCacheMisses=3256` equals L1I demand misses `3256`; `missesMatchedFTQ=3201`; `trainingEvents=105`; `issued=292`; and `pdipQueueIssued=292=pdipAccepted(226)+pdipDropped(66)`. No fatal/assert/timeout or residual process was found.

## Formal acceptance gate

- Required completion marker for every workload: `end of warmup, starting to simulate SimPoint` and `end of SimPoint interval`.
- Required nonempty files: each arm `gem5.log`, `stats.txt`, `config.json`, `config.ini`, `time.txt`.
- Required database integrity checks: not applicable for this formal comparison.
- Required residual-process check: no gem5/runner process may reference this experiment directory after each arm.
- Required completed/total count: 2/2 arms.

## Analysis and outputs

- Completion-check command: `rg -l 'end of SimPoint interval' results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/formal/*/*/*/gem5.log | wc -l` (result `2`).
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/formal/crft/benchbase-tpcc2.no_security_features/simpoint-2 --out results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924/analysis-crft --expected-insts 1000000`; `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_vs_pdip.py --root results/prefetch_reproduction/03_diagnostics/crft-vs-pdip-tpcc2-1m1m-pdip-miss-listener-fix-20261007-085924`.
- Figure command: the comparison parser emits `analysis/crft-vs-pdip.png` and `.pdf`.
- Expected per-workload tables/figures: one TPCC2 row per arm with IPC, cycles, committed instructions, L1I misses, CRFT/FDIP/PDIP counters, and probe closures.
- Normalization and GeoMean rule: one workload, report raw values and CRFT/PDIP IPC ratio; no GeoMean.
- Known limitations and `unknown_or_overlap` cases: CRFT enables FEC-BTB while canonical PDIP disables FEC-BTB, so this is a diagnostic comparison, not a fair isolated hardware gain. `pfUseful/accepted` is window-local; warmup-origin fills and ROI-boundary requests remain unknown/overlap.

## Final result

- Final status: complete
- Completed/total: 2/2 arms; CRFT and PDIP each exited 0, contain both required markers, have nonempty stats/config/time files, and leave no experiment process.
- Failed or retried workloads: none
- Evidence links: `formal/crft/benchbase-tpcc2.no_security_features/simpoint-2/`, `formal/pdip/benchbase-tpcc2.no_security_features/simpoint-2/`, `analysis-crft/`, `analysis/crft-vs-pdip.csv`, `analysis/crft-vs-pdip.png`, `analysis/crft-vs-pdip.pdf`.
- Interpretation: CRFT+FDIP measured `IPC=0.518642`, `cycles=1,928,116`, and `L1I demand misses=22,723`; FDIP+PDIP measured `IPC=0.529218`, `cycles=1,889,580`, and `L1I demand misses=19,239`. PDIP is `+2.039%` IPC relative to CRFT, with `1.999%` fewer cycles and `15.332%` fewer L1I demand misses. CRFT recorded `13,661` accepted and `2,083` useful requests; PDIP recorded `6,162` queue-issued, `5,026` accepted, `1,136` dropped, `5,026` fills, and `2,771` timely useful outcomes. The repaired PDIP probe path recorded `instCacheMisses=19,239`, exactly equal to L1I demand misses, and `ftq.inserts=ftqInsertions=tableLookups=1,262,788`.
- Causal/performance claims and limits: the PDIP probe-registration bug is validated by the smoke closure and the formal nonzero miss/training/issue counters. The IPC difference is diagnostic only: CRFT enables FEC-BTB while canonical PDIP disables it, so this does not isolate CRFT versus PDIP hardware benefit. `pfUseful` and admission outcomes are window-local and ROI-boundary outstanding requests remain an overlap case.
