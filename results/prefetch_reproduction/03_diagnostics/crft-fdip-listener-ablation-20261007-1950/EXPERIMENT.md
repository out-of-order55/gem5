# Experiment record

## Identity and timing

- Experiment ID: `crft-fdip-listener-ablation-20261007-1950`
- Status: `complete`
- Purpose: Identify why restoring the CRFT two-field key did not reproduce IPC 0.518642.
- Hypothesis or question: Does removing only the FDIP listener-registration guard reproduce the saved 504f binary's execution, while guarded registration reproduces the current rollback binary?
- Start time (ISO 8601 with timezone): `2026-10-07T19:50:00+08:00`
- End time (ISO 8601 with timezone): `2026-10-07T20:00:26+08:00`
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: `pdip` in the main worktree; isolated detached build worktree `/tmp/gem5-old-source-reconstruct`.
- Source commit: `f5d78b6b9c` plus the frozen `source-final.patch` from `crft-fdip-tpcc2-1m1m-20261006-2236`, applied with three-way merge; five required existing FEC evidence/monitor source files copied from the main worktree. Relevant CRFT/FDIP/fetch/cache/TLB files match the main rollback source before ablation. Ideal-FEC-BTB is disabled in this experiment.
- Binary path: experiment-relative `binary/guard-on/gem5.fast` and `binary/guard-off/gem5.fast`; copied after successful isolated builds, never the main build.
- Binary SHA256: guard-on `0a6e73682829a2998036a0f7ba1f3eba918dc5945d834f9d7228742a4e2266b0`; guard-off `f8ec8dd0589e3a85a67a4936677a60fa5b3b52521fb8a1aa30ef3803cdcd72ad`. Each launch verified its frozen binary and configuration against `SHA256SUMS`.
- Configuration file and relevant parameters: frozen `configuration/svr-simpoint-run-x86.py` and its util modules; three O3 cores with measurement on core 1; BTB8192; CRFT512x8, four data slots, two conditional positions, request budget four, PFQ/TQ40; `--crft --fdp`; two-field `(callPc, regionBase)` key; ideal-FEC-BTB disabled.
- Independent variable: only the early `if (!listeners.empty()) return;` in `FetchDirectedPrefetcher::regProbeListeners()` is removed for guard-off. CRFT and PDIP/UDP registration guards remain unchanged.
- Build command: `cd /tmp/gem5-old-source-reconstruct && scons build/X86/gem5.fast -j8`; incremental rebuild after the FDIP-only patch. Save the patch and source SHA256 list in this directory.

## Scope and launch

- Workload/SimPoint list: `benchbase-tpcc2.no_security_features`, workload argument `benchbase-tpcc`, SimPoint 2; guard-on and guard-off diagnostic arms only.
- Warmup instructions: 1,000,000 per formal arm.
- Measurement instructions: 1,000,000 per formal arm.
- Per-workload timeout: 24,000 seconds.
- Concurrency: 1 simulator; build may overlap an already frozen arm's simulation.
- Launch command: `bash results/prefetch_reproduction/06_running/crft-fdip-listener-ablation-20261007-1950/launch.sh guard-on formal`, then the same with `guard-off` after smoke validation.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `thread_0.numInsts,numCycles,ipc` | `board.processor.cores1.core` | final complete stats block | measured instruction throughput | 1M instructions within stop overshoot; IPC=instructions/cycles |
| `demandMisses::processor.cores1.core.inst` | `board.cache_hierarchy.l1icaches1` | final complete stats block | L1I demand misses | equals CRFT `icacheMissesObserved` |
| CRFT lookup/translation/issue/usefulness fields | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers0` | final complete stats block | same CRFT behavior and accounting | analyzer lookup, request, translation-bound and accepted closures pass |
| FDIP issue/usefulness/candidate/translation fields | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` | final complete stats block | prefetch supply and registration-sensitive candidate traffic | nonzero; compare candidate-history and translation counts; FDIP `fdipInsertions` is declared but not incremented, excluded |
| `commitStats0.numUserInsts` and `ftq.inserts` | `board.processor.cores1.core` | final complete stats block | execution composition and FTQ activity | user instructions between zero and all instructions; raw per-arm values only |
| wrapper issue/drop/accepted fields | `board.cache_hierarchy.l1icaches1.prefetcher` and L1I requestor breakdown | final complete stats block | arbitration and accepted requests | wrapper dequeued=accepted+duplicate drops; requestor sum equals total |

### Smoke validation

- Smoke command: `bash results/prefetch_reproduction/06_running/crft-fdip-listener-ablation-20261007-1950/launch.sh guard-on smoke`; repeat for guard-off.
- Expected completion marker: `end of short instruction test` after 100,000 instructions.
- Expected values, bounds, or closure relations: CRFT miss callback exactly once per demand miss; nonzero CRFT/FDIP accepted and useful counts; analyzer closures pass. No statistic definition is changed by this diagnostic.
- Smoke result and evidence: both passed. Guard-on instructions=100,006, cycles=504,329, CRFT observed/cache misses=4,745/4,745, CRFT accepted/useful=615/46. Guard-off instructions=100,001, cycles=519,292, CRFT observed/cache misses=4,763/4,763, CRFT accepted/useful=658/55. All analyzer closures pass. Evidence is in `validation-smoke/<arm>`.

## Formal acceptance gate

- Required completion marker for every workload: warmup reset and `end of SimPoint interval`.
- Required nonempty files: `gem5.log`, `stats.txt`, `config.json`, `config.ini`, `time.txt`.
- Required database integrity checks: not applicable; no database configured.
- Required residual-process check: no process references this experiment directory or build worktree after all diagnostics finish.
- Required completed/total count: 2/2 formal arms and 2/2 smoke arms.
- Actual config comparison: recursively compare generated config JSON across arms; only `path`, `name`, and their arm-specific output prefix may differ. Reject any functional parameter difference.

## Analysis and outputs

- Completion-check command: `rg -n 'end of SimPoint interval|fatal:|panic:|Assertion|Traceback' results/prefetch_reproduction/06_running/crft-fdip-listener-ablation-20261007-1950/formal/*/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log`.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir results/prefetch_reproduction/06_running/crft-fdip-listener-ablation-20261007-1950/formal/guard-on/benchbase-tpcc2.no_security_features/simpoint-2 --out results/prefetch_reproduction/06_running/crft-fdip-listener-ablation-20261007-1950/analysis/guard-on`; repeat with guard-off.
- Figure command: the analysis command emits PNG and PDF for each arm; comparison command to be recorded after completion.
- Expected per-workload tables/figures: one TPCC2 row per arm; IPC, cycles, misses, CRFT/FDIP accepted/useful counts, FDIP translations, user instruction share.
- Normalization and GeoMean rule: diagnostic ablation with one workload; absolute metrics and explicit arm ratios only, no reusable PDIP baseline or aggregate claim.
- Known limitations and `unknown_or_overlap` cases: full-system 1M windows can include different user/kernel instruction populations when timing changes. Reproducing all relevant raw metrics establishes the behavior difference in this scope, not CRFT architectural superiority. Historical saved binary/source provenance is inconsistent with its actual FDIP/UDP listener guards.

## Final result

- Final status: complete; after all gates, archived under `03_diagnostics/crft-fdip-listener-ablation-20261007-1950`.
- Completed/total: 2/2 formal, 2/2 smoke
- Failed or retried workloads: none
- Evidence links: `analysis/comparison/comparison.csv`, `analysis/comparison/comparison-validation.json`, `analysis/comparison/comparison.png`, `analysis/comparison/comparison.pdf`; per-arm `analysis/<arm>/{crft-fdip.csv,validation.json}`; formal logs and stats under `formal/<arm>/`.
- Interpretation: functional generated configs are identical. Guard-on exactly matches the rollback run: IPC=0.387751, cycles=2,578,985, instructions=1,000,005, L1I misses=15,737, CRFT accepted/useful=4,697/441, FDIP accepted/useful=69,900/24,098. Guard-off exactly matches the historical 0.51 run: IPC=0.518642, cycles=1,928,116, instructions=1,000,001, L1I misses=22,723, CRFT accepted/useful=13,661/2,083, FDIP accepted/useful=99,991/46,758. The comparison analyzer reports zero differences for both pairs across all emitted numeric metrics.
- Causal/performance claims and limits: within this controlled one-workload ablation, the large regression is caused by the FDIP probe-registration guard difference, not the restored CRFT key. Guard-off reproduces the old binary exactly, including its duplicate FTQ listener behavior. That old behavior is a registration bug and should not be reintroduced as the canonical implementation without an explicit compatibility mode; use the preserved binary for exact historical reproduction. User/kernel instruction composition is also reported because full-system timing changes the 1M ROI contents.

## Archived commands and checks

Run from `/data1/GB/gem5`. The launch script refuses to overwrite existing output. To reproduce later, use a new timestamped experiment directory and a new completed preflight record.

```sh
bash results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950/launch.sh guard-off formal
rg -n 'end of SimPoint interval|fatal:|panic:|Assertion|Traceback' results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950/formal/*/benchbase-tpcc2.no_security_features/simpoint-2/gem5.log
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950/formal/guard-on/benchbase-tpcc2.no_security_features/simpoint-2 --out results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950/analysis/guard-on
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_fdip.py --run-dir results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950/formal/guard-off/benchbase-tpcc2.no_security_features/simpoint-2 --out results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950/analysis/guard-off
python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_crft_listener_ablation.py --experiment results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950 --historical-run results/prefetch_reproduction/03_diagnostics/crft-oldbinary-provenance-20261007-1905/formal/benchbase-tpcc2.no_security_features/simpoint-2 --rollback-run results/prefetch_reproduction/06_running/crft-basekey-tpcc2-1m1m-20261007-1745/formal/benchbase-tpcc2.no_security_features/simpoint-2 --out results/prefetch_reproduction/03_diagnostics/crft-fdip-listener-ablation-20261007-1950/analysis/comparison
ps -eo pid,ppid,etime,args | awk '/crft-fdip-listener-ablation|crft-oldbinary-provenance|gem5-old-source-reconstruct/ && !/awk/ && !/zsh/ {print}'
```

Analyzer commands emit the CSV and PNG/PDF figures. Final checks: both smoke and formal arms exited 0; every required file is nonempty; all closures pass; actual functional configs identical; no ideal-FEC switches enabled; no database configured; no owned simulator/runner/build process remains. The main binary SHA256 remains `19598209b51452e330c054ebaeaffc77da329a8f22399539835e1e54942fd1ad`. The FDIP-only patch remains confined to the detached diagnostic worktree.
