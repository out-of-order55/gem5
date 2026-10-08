# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: `pdip-prefetch-branch-mispredict-v1-20261007-211946`
- Status: `formal-data-complete; wrapper gate not recorded`
- Purpose: Attribute committed dynamic branch mispredictions to real PDIP L1I refill residencies, split by base/mask offset, branch type, and misprediction cause.
- Hypothesis or question: A branch fetched from a PDIP-filled FEC line retains its refill identity through eviction and can be closed against committed branch statistics without counting PDIP L1I-hit candidates or squashed instructions.
- Start time (ISO 8601 with timezone): 2026-10-07T21:20:45+08:00
- End time (ISO 8601 with timezone): 2026-10-08T01:47:14+08:00
- Replacement experiment, if rejected:

## Source and binary

- Repository branch: `pdip`
- Source commit: `9a32dc367c29bcc74da706bdec00c2667c9b4aa3` (working tree includes this instrumentation and unrelated pre-existing changes)
- Binary path: `/data1/GB/gem5/build/X86/gem5.fast`
- Binary SHA256: `95d39620f0bbf0a645d92cbf086ca30f61fd1a7c361b031ea3bacaab4f95f054`
- Configuration file and relevant parameters: `gem5-configs/svr-simpoint-run-x86.py`; FDIP+PDIP, `pdip_key_mode=unified-trigger`, PDIP 512x8, training 25%, primary BTB 8192, target mask default 4, source-relative/timely/FEC-BTB/ideal-FEC-BTB/victim-BTB disabled. Verify the generated `config.json` instance `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` before accepting results.

## Scope and launch

- Workload/SimPoint list: smoke `benchbase-noop`, SimPoint 0; formal fixed 11-row PDIP baseline list completed.
- Warmup instructions: smoke 100,000; formal 10,000,000.
- Measurement instructions: smoke 500,000; formal 100,000,000.
- Per-workload timeout: smoke 3,600 s; formal 86,400 s.
- Concurrency: smoke 1; formal at most 16 (`--jobs 16`).
- Launch command (SQL-on smoke, executable from `/data1/GB/gem5`): `build/X86/gem5.fast --outdir=results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/smoke-sql-on/benchbase-noop/pdip/simpoint-0 gem5-configs/svr-simpoint-run-x86.py --workload benchbase-noop --sid 0 --kernel /data1/GB/gem5-svr-bench/wkdir/amd64-java/kernel --disk /data1/GB/gem5-svr-bench/wkdir/amd64-java/disk.img --checkpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-checkpoints --simpoint-dir /data1/GB/gem5-svr-bench/results/amd64-java/simpoint-clusters --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-key-mode unified-trigger --btb-entries 8192 --l2-rp lru --pdip --warmup-insts 100000 --measurement-insts 500000 --pdip-debug-db results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/smoke-sql-on/benchbase-noop/pdip/simpoint-0/pdip-debug.sqlite`
- Launch command (SQL-off smoke): same command with `--outdir=results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/smoke-sql-off/benchbase-noop/pdip/simpoint-0` and without `--pdip-debug-db`.
- Formal launch command used: `results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/launch-formal.sh`; it consumed the frozen `quick-points.csv` (SHA256 `845463eeda24b25016a80141dd2ff541ac7d3fa3690c5cf2ea510bc89b0d3dca`) and selected SIDs 0/2/2/1/3/3/3/1/0/0/0. The completed run has no unified wrapper `run-status.json`, so its raw IPC remains diagnostic evidence rather than a reusable wrapper-validated formal version.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| `pdipPrefetchBranchCommits` | `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` (verify) | `PriorityDirectedPrefetcher::Stats` | Committed control instructions fetched from a real PDIP-filled residency | `mispredicts + correct = commits` |
| `pdipPrefetchBranchMispredicts` | same | same | Committed mispredicted controls from PDIP-filled lines | `mispredicts <= commits` |
| `pdipPrefetchBranchCorrect` | same | same | Committed correctly predicted controls from PDIP-filled lines | `mispredicts + correct = commits` |
| `pdipPrefetchBranchCommitsByOffset` | same | same | Commit count for offsets 0..4 | vector sum = scalar commits |
| `pdipPrefetchBranchMispredictsByOffset` | same | same | Mispredict count for offsets 0..4 | vector sum = scalar mispredicts |
| `pdipPrefetchBranchMispredictsByBranchType` | same | same | Mispredicts by generated `BranchType` enum | sum = scalar mispredicts |
| `pdipPrefetchBranchMispredictsByCause` | same | same | Direction/BTB/other cause classification | sum = scalar mispredicts |
| `pdip_prefetch_branch_events` | PDIP debug DB | SQLite event table | One committed event per attributed branch, with residency and tick identity | unique `(tid,seq_num)`, `fetch_tick >= fill_tick`, offsets in [0,4] |

### Smoke validation

- Smoke command: SQL-on command above; SQL-off repeats it without `--pdip-debug-db` and writes `smoke-sql-off/`.
- Expected completion marker: `end of SimPoint interval` in `gem5.log`.
- Expected values, bounds, or closure relations: real PDIP base fill and at least one mask fill in directed coverage; smoke accepts an explicit zero mispredict result only when commits and SQL/stats closure pass. Offset vector sums equal scalars; `mispredicts <= commits`; attributed lines have a current fill residency; PDIP-prefetched-line mispredicts do not exceed core total branch mispredicts.
- Smoke result and evidence: both arms exit 0 and contain `end of SimPoint interval`. SQL-on selected the actual `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` instance and reported fills=749, commits=2656, correct=1788, mispredicts=868, rate=0.326807; SQL event rows=2656. SQL-off reported fills=577, commits=1675, correct=1112, mispredicts=563, rate=0.336119 and produced no PDIP DB. The arms are debug-overhead diagnostics, not a matched performance comparison.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval`.
- Required nonempty files: selected `stats.txt`, `gem5.log`, generated `config.json`; SQL-on smoke also `pdip-debug.sqlite*`.
- Required database integrity checks: `PRAGMA integrity_check = ok`; event table closure and unique `(tid,seq_num)`.
- Required residual-process check: no runner or gem5 child remains for this experiment root.
- Required completed/total count: formal 11/11; smoke 1/1 per arm. All formal logs contain one `end of SimPoint interval`, stats/config are nonempty, and no formal SQLite files were produced.

## Analysis and outputs

- Completion-check command: `rg -L 'end of SimPoint interval' results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/**/gem5.log`; inspect process groups with `pgrep -af 'pdip-prefetch-branch-mispredict-v1-20261007-211946|gem5.fast'`.
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_prefetch_branch_mispredict.py --root results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946 --out results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis`.
- Figure command: the analysis command writes workload/status and offset/cause figures for completed inputs; raw mispredict counts are not GeoMean aggregated.
- IPC analysis command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_formal_ipc.py --root results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/formal --out results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal`.
- IPC analysis outputs: `analysis-formal/ipc-analysis.csv`, `analysis-formal/ipc-analysis.json`, `analysis-formal/ipc-by-workload.png`, `analysis-formal/ipc-by-workload.pdf`, and `analysis-formal/IPC_ANALYSIS.md`. IPC is recomputed from `board.processor.cores1.core.commitStats0.numInsts / board.processor.cores1.core.numCycles` and cross-checked against `board.processor.cores1.core.ipc`.
- FEC branch mispred analysis command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_fec_branch_mispred.py --branch-csv results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/pdip-prefetch-branch-mispredict.csv --ipc-csv results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal/ipc-analysis.csv --out results/prefetch_reproduction/06_running/pdip-prefetch-branch-mispredict-v1-20261007-211946/analysis-formal`.
- FEC branch mispred outputs: `analysis-formal/FEC_BRANCH_MISPRED_ANALYSIS.md`, `analysis-formal/fec-branch-mispred-summary.csv`, and `analysis-formal/fec-branch-mispred-summary.json`. The report keeps pooled raw counts separate from per-workload rates and validates offset/type/cause closure.
- Expected per-workload tables/figures: base/mask commits, mask bits 0..3, branch type, direction/BTB/other cause, total mispredict rate, and completion status.
- Normalization and GeoMean rule: report raw per-workload counts; only matched treatment/baseline normalized ratios may receive a GeoMean after identical binary/config/input validation.
- Known limitations and `unknown_or_overlap` cases: event SQL is smoke-only; formal uses stats. A dynamic branch must be fetched while its PDIP residency is live, and branch PCs without a matching fetch Request are excluded rather than guessed. Existing unrelated dirty artifacts are outside this experiment.

## Final result

- Final status: `formal-data-complete; wrapper gate not recorded`
- Completed/total: SQL-on smoke 1/1; SQL-off smoke 1/1; formal SQL-off 11/11.
- Failed or retried workloads: none.
- Evidence links: [`analysis-formal/IPC_ANALYSIS.md`](analysis-formal/IPC_ANALYSIS.md), [`analysis-formal/ipc-analysis.csv`](analysis-formal/ipc-analysis.csv), [`analysis-formal/ipc-by-workload.png`](analysis-formal/ipc-by-workload.png), [`analysis-formal/validation.json`](analysis-formal/validation.json), [`analysis-formal/pdip-prefetch-branch-mispredict.csv`](analysis-formal/pdip-prefetch-branch-mispredict.csv).
- Interpretation: formal treatment IPC ranges from `0.359289` (benchbase-noop) to `0.962929` (verilator). Across FEC-filled lines there are `18,885,032` committed controls and `4,067,071` mispredicts (`21.536%`); base/mask rates are `21.635%`/`21.352%`, and `Return`/`DirectCond` account for `87.526%` of mispredicts. `Resteer`/`BtbTargetMiss` account for `55.577%`/`38.200%`. Per-workload rates range from `11.763%` (TPCC2) to `31.943%` (tomcat); these are workload observations and do not establish an IPC cause.
- Coverage/benefit boundary: the `18,885,032` FEC-line control commits are `1.717%` of `1,100,000,029` total committed instructions, and the `4,067,071` FEC-line mispredicts are `0.370%`; this limits direct branch-prediction impact but does not measure all L1I preheat benefit. A hypothetical complete elimination at 10 cycles per mispredict would be about `2.119%` speedup on the pooled cycles, only as an upper-bound sensitivity model. No matched PDIP-disabled baseline exists in this run.
- Causal/performance claims and limits: only the PDIP treatment was run, with no matched PDIP-disabled baseline, so no IPC delta, speedup, or GeoMean is claimed. SQL-on remains smoke-only; formal is SQL-off. The direct runner completion lacks the required unified wrapper record, so these are per-workload raw diagnostics.
