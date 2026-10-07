# Experiment record

## Identity and timing

- Experiment ID: `crft-pdip-shared-fdip-restore-20261007-2025`
- Status: `complete`
- Purpose: Restore the historical FDIP behavior requested by the user and use FDIP in CRFT the same way as in PDIP.
- Hypothesis or question: Does the rebuilt binary reproduce the old 0.518642 CRFT result with old child order, and how does aligning the child order with PDIP affect the result?
- Start time (ISO 8601 with timezone): `2026-10-07T20:25:00+08:00`
- End time (ISO 8601 with timezone): `2026-10-07T20:38:16+08:00`; exact arm end timestamps retained in logs/time files.
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip`
- Source commit: `61cbe222de` plus this restoration and pre-existing unrelated dirty changes. Final source change is FDIP listener registration and analyzer instance discovery. A CRFT child-order experiment was validated but kept only in the frozen `configuration` snapshot; the main config retains historical `[CRFT,FDIP]` ordering to fulfill exact 0.51 restoration. Full tracked source diff and relevant source checksums at build time are retained separately.
- Binary path: experiment-relative `binary/gem5.fast`, copied from rebuilt `build/X86/gem5.fast`.
- Binary SHA256: `f62fcf7fe2c741f07d2ee4c9ee9c8db22fcaa405ff87c3c887f5b51711818f41`
- Configuration file and relevant parameters: frozen `configuration/svr-simpoint-run-x86.py` and util modules; legacy CRFT configuration is a separate snapshot differing only in `[CRFT,FDIP]` ordering. All runs use the same binary and fixed workload/checkpoint. The aligned diagnostic uses `[FDIP,CRFT]`; PDIP uses `[FDIP,PDIP]`; final main CRFT config matches `configuration-legacy` with `[CRFT,FDIP]`. Shared FDIP PFQ/TQ40, latency1, virtual translation, cache_snoop and PREFETCH flags are identical. CRFT retains `(callPc,regionBase)`,512x8,4 data slots,2 conditional positions,4 request budget. PDIP uses canonical `unified-trigger`,512x8,tag10,train25%,2 targets; source-relative/timely/FEC/ideal-FEC/victim-BTB disabled. CRFT's own FEC-BTB remains enabled as its architectural feature.
- Behavior change: remove the FDIP CPU-listener early return to match the historical PDIP binary. Base cache listeners remain idempotent; PDIP and CRFT predictor/training/cache listeners remain single registration. This is intentional historical behavior restoration, not an assertion that duplicate FTQ callbacks are a valid hardware model.
- Build/static validation: `scons build/X86/gem5.fast -j8` passed; only `fdp.cc`, date/tags and linking rebuilt. Python compile and shell syntax checks required before launch.

## Scope and launch

- Workload/SimPoint list: `benchbase-tpcc2.no_security_features`, workload argument `benchbase-tpcc`, SimPoint 2, three arms: `legacy-crft`, `crft`, `pdip`.
- Warmup instructions: 1,000,000 for each formal arm.
- Measurement instructions: 1,000,000 for each formal arm.
- Per-workload timeout: 24,000 seconds.
- Concurrency: 1 simulator, sequential launches; no additional workload matrix.
- Launch command: `bash results/prefetch_reproduction/06_running/crft-pdip-shared-fdip-restore-20261007-2025/launch.sh legacy-crft smoke`; repeat for crft/pdip, then formal after all smoke checks pass. Copyable command for all arms: `for arm in legacy-crft crft pdip; do bash results/prefetch_reproduction/06_running/crft-pdip-shared-fdip-restore-20261007-2025/launch.sh "$arm" formal || exit; done`.

## Statistics to validate

No statistic implementation is added or changed. Analyzer changes discover child stats instances by configured type, to avoid reading the wrong object after order alignment.

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `thread_0.numInsts,numCycles,ipc,commitStats0.numUserInsts` | `board.processor.cores1.core` | final complete stats block | measured throughput and user/kernel composition | instruction stop overshoot <=12; IPC=instructions/cycles; user<=all |
| L1I `demandMisses::processor.cores1.core.inst` | `board.cache_hierarchy.l1icaches1` | final complete stats block | instruction demand misses | matches CRFT observed misses or PDIP instCacheMisses |
| CRFT lookup/request/usefulness counters | type `CallRegionPrefetcher` under core1 L1I wrapper | final complete stats block | CRFT activity | lookups=hits+misses; translations=data+targets; accepted=pfIssued; useful nonzero |
| FDIP issue/useful/candidate/translation counters | type `FetchDirectedPrefetcher` under core1 L1I wrapper | final complete stats block | shared FDIP behavior | same configured parameters across arms; accepted/useful nonzero; first/second candidate samples reflect historical double FTQ callback |
| PDIP lookup/request lifecycle | type `PriorityDirectedPrefetcher` under core1 L1I wrapper | final complete stats block | once-per-FTQ predictor use and request identity closure | core FTQ inserts=PDIP ftqInsertions=tableLookups; queue-issued=accepted+dropped; issued=queue-issued; fills<=accepted |
| Multi issued/dropped/requestor totals | core1 L1I wrapper and cache requestor breakdown | final complete stats block | common packet arbitration and cache acceptance | wrapper dequeued=accepted+duplicate drops; accepted=requestor sum; drops=cache+MSHR+WB drops |

### Smoke validation

- Smoke command: launch script with `smoke`, 100,000 instructions per arm; then `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py --root results/prefetch_reproduction/06_running/crft-pdip-shared-fdip-restore-20261007-2025 --smoke`.
- Expected completion marker: `end of short instruction test`.
- Expected values, bounds, or closure relations: all specified configured-instance, instruction, miss, FTQ and request/wrapper closures pass. PDIP may have zero trained/issued targets at 100K, but FTQ and miss callbacks must be nonzero and one-to-one. FDIP must have accepted/useful requests.
- Smoke result and evidence: 3/3 passed, all configured-instance, miss/FTQ, requestor and wrapper closures pass; shared FDIP parameters identical. Legacy CRFT cycles=519,292, misses=4,763, accepted/useful=658/55, reproducing historical short run. Aligned CRFT cycles=514,122, misses=4,690, accepted/useful=630/47. PDIP core FTQ inserts=ftqInsertions=tableLookups=253,617; miss callbacks=cache misses=4,588; queue-issued=88=68 accepted+20 dropped. Evidence: `validation-smoke/{validation.json,comparison.csv}`.

## Formal acceptance gate

- Required completion marker for every workload: exactly one warmup reset marker and one `end of SimPoint interval` per arm.
- Required nonempty files: `gem5.log`, `stats.txt`, `config.json`, `config.ini`, `time.txt`.
- Required database integrity checks: not applicable; no SQLite configured.
- Required residual-process check: no runner or gem5 process references this experiment directory after completion.
- Required completed/total count: 3/3 smoke and 3/3 formal arms.
- Provenance/config gates: same frozen binary for all arms, configuration SHA256 checks, exact child order per arm, PDIP shared baseline parameters, identical FDIP parameters excluding path/name, expected BTB/FEC switch settings.

## Analysis and outputs

- Completion-check command: `rg -n 'end of SimPoint interval|fatal:|panic:|Assertion|Traceback' results/prefetch_reproduction/06_running/crft-pdip-shared-fdip-restore-20261007-2025/formal/*/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log`.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py --root results/prefetch_reproduction/06_running/crft-pdip-shared-fdip-restore-20261007-2025`.
- Figure command: the analysis command emits `analysis/comparison.png` and `.pdf` plus `comparison.csv` and `validation.json`.
- Expected per-workload tables/figures: one TPCC2 row per arm with IPC, cycles, L1I misses, accepted/useful requests, FDIP translations and user instruction share.
- Normalization and GeoMean rule: only this workload is measured; report absolute per-arm values and scope-limited ratios. No reusable matrix aggregate, registered baseline version or GeoMean; three arms compare historical restoration/child order as well as prefetcher structures.
- Known limitations and `unknown_or_overlap` cases: duplicate FDIP probe registration is historical software behavior. Equal use across PDIP and CRFT permits controlled reproduction, but does not validate two lookups per hardware FTQ insertion. Different timing may change the user/kernel instruction population in a 1M full-system ROI. CRFT and PDIP retain their architecture-specific target-address and FEC-BTB differences.

## Final result

- Final status: complete; 3/3 formal completion/config/stat/lifecycle/request/process gates passed. Main source and `build/X86/gem5.fast` restore historical shared FDIP behavior; main external config exactly matches validated `configuration-legacy`.
- Completed/total: 3/3 smoke, 3/3 formal
- Failed or retried workloads: none
- Evidence links: `analysis/{comparison.csv,comparison.png,comparison.pdf,validation.json}`, `validation-smoke/{comparison.csv,validation.json}`, arm-specific `formal/*/benchbase-tpcc2.no_security_features/simpoint-2/{gem5.log,stats.txt,config.json,time.txt}`.
- Interpretation: legacy-crft IPC=0.518642, cycles=1,928,116, CRFT accepted/useful=13,661/2,083, FDIP accepted/useful=99,991/46,758, user instructions=551,509. PDIP IPC=0.529218, cycles=1,889,580, PDIP accepted/useful=5,026/2,772, FDIP accepted/useful=97,097/48,100, user instructions=548,499. Both precisely reproduce historical key raw metrics with this one rebuilt binary. Swapping CRFT child order gives IPC=0.360315, cycles=2,775,352, CRFT accepted/useful=4,615/421, FDIP accepted/useful=66,515/23,198, user instructions=944,089; it changes execution timing/population and is retained as a separate diagnostic rather than becoming the default restoration.
- Causal/performance claims and limits: shared FDIP restoration is verified. Using the same FDIP implementation/parameters, packet transport, cache snoop and MSHR admission is reasonable for historical comparison; duplicating CPU notifications remains an unreasonable hardware abstraction. The two predictors keep separate architectural address/lookup/training/FEC features. Swapping list order is an additional behavior change, not required to use the same transport. In this short full-system scope it drastically changes the user/kernel ROI population, so the result cannot establish an architecture speedup. Do not normalize against any older registered baseline version.

## PDIP path and reasonableness

- Composition: canonical PDIP uses `MultiPrefetcher([FDIP,PDIP])`; main CRFT retains historical `[CRFT,FDIP]` to reproduce 0.51 exactly. The `[FDIP,CRFT]` diagnostic is separately measured. Both predictors share the same FDIP object type, parameters, MMU registration, cache, request flags, and Multi/cache admission path. Multi rotates its starting child on each packet attempt; it does not implement fixed priority. The second child is checked first on the initial attempt because `lastChosenPf` starts at zero. Swapping order also changes probe callback order; the combined timing consequences are observed, but the arbitration and callback contributions are not individually isolated.
- Transport: FDIP translates virtual instruction lines, creates `HardPFReq` packets, waits for `readyTime`, then competes through Multi for the same cache MSHR resources. Cache rejects requests already in tags/MSHR/write buffer; surviving packets receive one accepted notification and an MSHR. CRFT uses that same transport after its own virtual-address translation. PDIP's baseline target entries contain physical addresses and therefore bypass translation; changing CRFT to pretend its virtual targets are physical would be incorrect.
- Stateful callbacks: PDIP predictor lookups/train/cache observations and CRFT lookup/train/cache observations stay singly registered; demand miss observations and PDIP FTQ lookups remain one-to-one. Restoring FDIP's repeated CPU probes does not justify duplicating either predictor's stateful training.
- Historical compatibility: repeating FDIP FTQ subscriptions exactly restores old software behavior and makes FDIP usage equal across both arms. It is not a reasonable hardware model: initialization repeats a notification for the same FTQ insertion without a distinct request port, bandwidth cost, or new fetch target. This limitation applies equally to the restored PDIP reference, not only to CRFT.
- Separate pre-existing FDIP issue: `fdp.hh` compares a stored 64-bit address with `const int&` in `PrefetchRequest::operator==`; `std::find` passes a full-width address and narrows it. This can defeat PFQ/TQ address deduplication for x86 addresses not representable as an int. PDIP and CRFT's own queue comparisons use full-width address fields. This source-level defect is documented but intentionally not fixed during exact historical restoration; its performance impact has not been isolated here and must not be conflated with the proven listener ablation.

## Final configuration and archived commands

- Main config byte-equals `configuration-legacy/util/cache_configs.py`; default CRFT+FDIP reproduces legacy-crft. `configuration/` is the measured order-change diagnostic, not the final default.
- Source build and 3/3 smoke checks are separate from 3/3 formal acceptance. All arm exit codes are zero; required completion markers/files and config/stat/lifecycle checks pass. No database is configured and no owned process remains. Main binary and frozen binary have identical SHA256. The analyzer also validated the historical CRFT/PDIP results after its type-based path update.
- A future launch requires a new timestamped output directory and preflight; existing launch script refuses overwrite. Commands below identify the archived outputs for checking and analysis.

```sh
rg -n 'end of SimPoint interval|fatal:|panic:|Assertion|Traceback' results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/formal/*/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py --root results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025 --smoke
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_shared_fdip.py --root results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025
cmp gem5-configs/util/cache_configs.py results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/configuration-legacy/util/cache_configs.py
sha256sum build/X86/gem5.fast results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/binary/gem5.fast
ps -eo pid,ppid,etime,args | awk '/crft-pdip-shared-fdip-restore/ && !/awk/ && !/zsh/ {print}'
```

CSV/PNG/PDF are emitted by the formal analysis command. The archived launch script can be inspected with `bash results/prefetch_reproduction/03_diagnostics/crft-pdip-shared-fdip-restore-20261007-2025/launch.sh legacy-crft formal`, but it intentionally exits instead of overwriting the completed run.
