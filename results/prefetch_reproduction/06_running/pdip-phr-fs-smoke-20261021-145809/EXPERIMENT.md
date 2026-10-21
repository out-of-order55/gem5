# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: pdip-phr-fs-smoke-20261021-145809
- Status: complete (bounded full-system smoke)
- Purpose: Validate full-system core1 PHR observer wiring and stats reset, one bounded test.
- Hypothesis or question: Does frozen FTQ history observation produce core1 FEC count/stall closure through 10k warmup and 50k ROI?
- Start time (ISO 8601 with timezone): 2026-10-21T06:58:55.720104+00:00
- End time (ISO 8601 with timezone): 2026-10-21T07:00:22.799374+00:00
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: 380adab43c plus dirty-source and PHR observation patch, same binary as directed smoke.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918/binary/gem5.fast
- Binary SHA256: 3e7633628dfee4c6a4ba59519b77a4ab267143ad4fdf8c86ad022fc45b3028fc
- Configuration file and relevant parameters: /data1/GB/gem5/gem5-configs/svr-simpoint-run-x86.py; event/rawVA PDIP base, ignore returns, buffer/encoding/repeat off; observer includes returns; call7 cond16 commit-only FTQ-frozen.

## Scope and launch

- Workload/SimPoint list: verilator:0; instrumentation smoke only.
- Warmup instructions: 10000
- Measurement instructions: 50000
- Per-workload timeout: 180 seconds
- Concurrency: 1
- Launch command: `timeout --foreground 180s /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-fs-smoke-20261021-145809/verilator /data1/GB/gem5/gem5-configs/svr-simpoint-run-x86.py --workload verilator --sid 0 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64 --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64 --pdip-table-sets 512 --pdip-table-assoc 8 --disable-ptw-cache --l2-tlb-entries 1536 --l2-tlb-latency 8 --pdip-training-probability 25 --pdip-key-mode unified-trigger --pdip-virtual-targets --pdip-event-trigger-training --no-pdip-target-encoding-usefulness-feedback --btb-entries 8192 --l2-rp lru --pdip --warmup-insts 10000 --measurement-insts 50000 --phr-stability-db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-fs-smoke-20261021-145809/verilator/phr --phr-call-history-length 7 --phr-cond-history-length 16`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| FEC count/stall | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 | finalizedFECs/fecDecodeStallCycles; counters/fec | Confirmed FEC observations | Per-epoch row count and sum(stall_cycles) close to stats; history bounds and callback order checked by analyzer |

### Smoke validation

- Smoke command: same Launch command; agent-run bounded test.
- Expected completion marker: end of SimPoint interval; exit0
- Expected values, bounds, or closure relations: all created DB integrity; core1 two stats blocks 10000/50000±100; every epoch FEC count/stall cycles close to stats; all modes nonzero.
- Smoke result and evidence: PASS; launcher.log, exit.json, command.json; prior directed smoke /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918

## Formal acceptance gate

- Required completion marker for every workload: end of SimPoint interval
- Required nonempty files: config.json, stats.txt, phr.core1.sqlite, launcher.log
- Required database integrity checks: all core DBs integrity_check=ok; target core1 per-epoch FEC count/stall closure.
- Required residual-process check: no gem5 processes using this output after completion
- Required completed/total count: 1/1 bounded smoke

## Analysis and outputs

- Completion-check command: Python check exit.json, launcher marker, configured PDIP DB path, per-epoch FEC/stat closures.
- Analysis/CSV command: python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_phr_stability.py --db /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-fs-smoke-20261021-145809/verilator/phr.core1.sqlite --stats /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-fs-smoke-20261021-145809/verilator/stats.txt --prefix board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 --workload verilator-fs-smoke --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-phr-fs-smoke-20261021-145809/analysis
- Figure command: same analyzer generates PNG/PDF.
- Expected per-workload tables/figures: analysis/summary.csv, stability.png/pdf
- Normalization and GeoMean rule: No normalized performance claims; smoke stability values are not formal results.
- Known limitations and `unknown_or_overlap` cases: Commit-only observer, not TAGE folded PHR nor fetch-stage DJOLT; missing/boundary/invalid signatures excluded. FEC-only associations are not full-query precision.

## Final result

- Final status: COMPLETE
- Completed/total: 1/1 smoke; no residual gem5
- Failed or retried workloads: none
- Evidence links: command.json, launcher.log, config.json, stats.txt, DB and analysis
- Interpretation: full-system wiring validation only
- Causal/performance claims and limits: no formal performance or stability claim.

Preflight metadata normalized during smoke setup; actual argv was saved in command.json before launch.

Final acceptance: PASS1/1; end of SimPoint interval, exit0; core1 warmup/ROI instruction bounds and FEC count/stall-cycle closure, all3 DB integrity, three valid modes nonzero; no performance claim. Evidence validation.json and analysis/.
