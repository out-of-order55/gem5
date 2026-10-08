# Experiment record

## Identity and timing

- Experiment ID: crft-two-level-smoke-v3-20261008-180003
- Status: complete (smoke only)
- Purpose: validate two-target CRFT, inherited probe parameters and owned unused-residency feedback.
- Hypothesis or question: runtime call/cond training and multi-owner unused feedback have correct instance and lifecycle closure.
- Start time (ISO 8601 with timezone): 2026-10-08T18:00:03+08:00
- End time (ISO 8601 with timezone): 2026-10-08T18:01:35+08:00
- Replacement experiment, if rejected: none; replaces rejected crft-two-level-smoke-20261008-173446 and crft-two-level-smoke-v2-20261008-175258.

## Source and binary

- Repository branch: pdip
- Source commit: 4a31b19ee743485f689c78f782ab517bea645dc8 plus CRFT changes and pre-existing dirty dependencies. source-built.patch/source-untracked preserve the actual build inputs; this is not a clean-commit binary.
- Binary path: results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003/binary/gem5.fast
- Binary SHA256: 4b316d498e7ff14a455e133a84841cb6817af34a7341862b28dd64ed59a476c4
- Configuration file and relevant parameters: util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.py. 1GHz X86O3 decoupled frontend, fetchTargetWidth64/fetchBufferSize32, 64B lines, 1KiB direct-mapped L1I, 80ns SimpleMemory; BTB8192; CRFT context/function tables each 16x4; fixed two links/three cond footprints/five-bit masks, confidence threshold2; high-cost10 cycles, service40 cycles, global per-trigger request budget4; FEC-BTB off/on. FDIP/PDIP absent.

## Scope and launch

- Workload/SimPoint list: one static SE assembly executable, 300 outer calls alternating two nested targets; first half visits a distant cond target, second half skips it to exercise unused feedback; two sequential configurations; no SimPoint.
- Workload source/hash: util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.S; executable SHA256 1377fc20a154b69515f0ce38033b6660e92e7fb449e5514a8153c45bb9476245.
- Warmup instructions: 0; no stats reset.
- Measurement instructions: entire bounded integration executable; 1M instruction/2e9 tick bounds are failures if reached.
- Per-workload timeout: 180s
- Concurrency: 1, sequential smoke tests.
- Launch command (from /data1/GB/gem5; create the two empty output directories first):

```sh
root=results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003
gcc -nostdlib -static -no-pie -Wl,--build-id=none util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.S -o "$root/workload"
timeout --foreground 180s "$root/binary/gem5.fast" --outdir="$root/btb-off" util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.py --binary="$root/workload" > "$root/btb-off/gem5.log" 2>&1
timeout --foreground 180s "$root/binary/gem5.fast" --outdir="$root/btb-on" util/prefetch_reproduction/plots/05_smoke_setup/crft_two_level_smoke.py --binary="$root/workload" --fec-btb > "$root/btb-on/gem5.log" 2>&1
```

These are tests allowed by AGENTS.md; no formal wrapper or matrix is launched. Never overwrite output.

## Statistics to validate

All CRFT fields are required from `system.cpu.icache.prefetcher` in the only complete stats block. Source is CallRegionPrefetcher::Stats, except inherited pfIssued/pfUseful (Base::StatGroup). No database is generated.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| lookups/hits/misses | system.cpu.icache.prefetcher | CRFT Stats | exact call-trigger lookup | lookup=hit+miss; each nonzero |
| trainEvents/trainAccepted | same | CRFT Stats | relation FEC attempts/accepted | accepted<=events |
| callTrainAccepted/condTrainAccepted | same | CRFT Stats | separate call/cond confidence observations | sum=accepted; both nonzero |
| dataPrefetches/targetPrefetches | same | CRFT Stats | new call/cond translations, not merged requests | sum=translationRequests; both nonzero |
| translationRequests/Success/Failures | same | CRFT Stats | submitted and completed translations | 0<=requests-success-failures<=tq_size; failures0 |
| budgetDrops | same | CRFT Stats | candidates rejected at shared budget | nonnegative; merge consumes no budget |
| icacheMissesObserved | same | CRFT Stats | one demand instruction miss probe | equals L1I demandMisses::cpu.inst |
| decodeStallEvents/backendStallEvents | same | CRFT Stats | cycles/events matched to live misses | decode nonzero; backend may be0 |
| commitMatches/contextMisses/highCostCandidates | same | CRFT Stats | correct-path FEC confirmation/owner absent/high-cost | matches<=observed; context+highCost<=matches; highCost nonzero |
| unusefulFeedback/confidencePenalties/staleFeedback | same | CRFT Stats | distinct relation feedback/current or stale | feedback=penalties+stale; feedback/penalties nonzero; stale may be0 |
| btbUpdates | same | CRFT Stats | predecode metadata insertions | off0; on nonzero |
| pfIssued/pfUseful | same | Base StatGroup | actual accepted requests/useful demand probes | issued=L1I HardPFReq.mshrMisses requestor; both nonzero |

### Smoke validation

- Smoke command: launch commands above; `scons build/X86/gem5.fast build/X86/mem/cache/prefetch/call_region_footprint_table.test.opt -j2`; run the test binary.
- Expected completion marker: `CRFT smoke exit: exiting with last active thread context (code 0)`; process exit0.
- Expected values, bounds, or closure relations: table above, actual config instance, no panic/fatal/assert, no residual test processes. C++ tests establish dual targets, third-target replacement, confidence independence, shared function data, cond-version invalidation, outer trigger/inner owner, return ownership, five-bit masks and multi-source merging.
- Smoke result and evidence: PASS. Build completed; 16/16 C++ tests passed. Both SE runs exit0 with the completion marker, no fatal/panic/assert and no residual process. btb-off and btb-on each report lookup 601=600+1, training 2410 accepted, call/cond accepted 1205/1205, translations 1461=1461 success+0 failure, observed misses 3618 equal L1I demand misses, pfIssued/HardPFReq 308/308, pfUseful 4, unused feedback 4=4 penalties+0 stale. FEC-BTB updates are 0 off and 4 on.

## Formal acceptance gate

- Required completion marker for every workload: no formal scope requested; future SimPoint experiments require user launch through run_experiment.sh and `end of SimPoint interval` for each workload.
- Required nonempty files: both config.json/config.ini/stats.txt/gem5.log; build.log/unit-tests.log; analysis smoke.csv/closure.json/smoke.png/smoke.pdf.
- Required database integrity checks: not applicable, no DB.
- Required residual-process check: `pgrep -af '[g]em5.*crft-two-level-smoke-v3-20261008-180003'` must return no process after completion.
- Required completed/total count: 2/2 integration tests, 16/16 unit tests.

## Analysis and outputs

- Completion-check command, analysis/CSV command, figure command:

```sh
root=results/prefetch_reproduction/05_smoke_setup/crft-two-level-smoke-v3-20261008-180003
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_crft_two_level_smoke.py --run-dir "$root/btb-off" --run-dir "$root/btb-on" --out "$root/analysis"
```

- Expected per-workload tables/figures: smoke.csv with one row per test; closure.json; passed-check status figure PNG/PDF.
- Normalization and GeoMean rule: none; raw test counters only, no performance comparison.
- Known limitations and unknown_or_overlap cases: table tests prove corner-case mechanics; runtime smoke proves integration. Neither establishes workload-level causal/performance benefit. Outstanding queue entries at exit are a bounded residual. pfUnused is excluded due to Multi broadcast semantics.

## Final result

- Final status: complete smoke validation; not a formal performance experiment
- Completed/total: 2/2 integration tests; 16/16 unit tests
- Failed or retried workloads: none in this replacement directory.
- Evidence links: build.log/unit-tests.log/btb-off/btb-on/analysis.
- Interpretation: the two-level table and runtime request lifecycle are instantiated and closed on the intended CRFT object; both call and cond relation training, shared translation issuance, FEC-BTB predecode and current-generation unused feedback were observed. This is functional evidence only.
- Causal/performance claims and limits: no formal experiment or performance claim.
- Residual-process audit: 2026-10-08T18:02:54+08:00, no gem5 process referencing any of the three task smoke IDs; unrelated workloads preserved.
- Artifact lifecycle: final archived category is 05_smoke_setup/crft-two-level-smoke-v3-20261008-180003; commands below use that location. Raw gem5 logs/config may retain the original 06_running launch path as historical argv evidence.
