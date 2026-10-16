# Experiment record

## Identity and timing

- Experiment ID: `pdip-buffered-canonical-fec-10m-smoke-20261016-1534`
- Status: `smoke`
- Purpose: Validate committed-only buffered resteer and canonical FEC lifecycle against matched event-trigger PDIP.
- Hypothesis or question: Buffered mode previously used the old FTQ-owned miss path while event mode used request-owned canonical evidence; share the latter and compare training/request counts.
- Start time (ISO 8601 with timezone): `2026-10-16T15:35:28.368289+08:00`
- End time: pending
- Replacement experiment: none; supersedes commit-only smoke for the current source.

## Source and binary

- Repository branch: `pdip`
- Source commit: `7628580fade227ba8aafdd1f00bdadde6a3ce017` plus captured local source-pdip.patch; unrelated worktree changes preserved.
- Binary path: `/data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534/binary/gem5.fast`
- Binary SHA256: `bf2090a02c42f2de496347552327d42fd3d009f555921b7922a7589fee8eeabb`
- Build: `scons build/X86/gem5.fast -j16`, exit 0; build.log.
- Configuration: PDIP 512 sets x 8 ways, tag10, training25%, unified-trigger lookup, virtual targets, BTB8192, encoding/feedback disabled. Explicit matched diagnostic override: L1 TLB64, shared L2 TLB1536/8, PTW Cache disabled, matching the previous smoke. This is not the standard PTW32 baseline registration.

## Scope and launch

- Workload/SimPoint list: benchbase-twitter / 3; arms pdip and pdip-buffered.
- Warmup instructions: no separate warmup; short-test mode restores the same SimPoint checkpoint.
- Measurement instructions: 10,000,000 per arm via --test-insts.
- Per-workload timeout: 600s per arm; outer 1800s.
- Concurrency: 2 (two requested smoke jobs).
- Launch command: `util/prefetch_reproduction/run_experiment.sh run --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534/smoke --expected-runs 2 --jobs 2 --marker "end of short instruction test" --interval 10 --wall-timeout 1800 -- env PYTHONPATH=/data1/GB/gem5/util/prefetch_reproduction python3 /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534/run_smoke.py`

## Statistics to validate

All PDIP counters come from `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1` in the only complete stats block. IPC uses `board.processor.cores1.core`.

| Statistic or DB field | Configured instance | Source block | Meaning | Validation |
| --- | --- | --- | --- | --- |
| prefetchMetricsV2.accepted, pdipAcceptedRefills, pdipOutstandingInflight | measurement PDIP child | stats.txt | accepted lifecycle | accepted = refills + inflight; accepted > 0 |
| prefetchMetricsV2.translationStarted, targetTranslationRequests | same | stats.txt | translation traffic | nonzero; report terminal/inflight closure where available |
| finalizedFECs, criticalBlocks, trainingEvents | same | stats.txt | confirmed FEC / training chain | nonzero; criticalBlocks <= finalizedFECs |
| bufferedTriggerSelected, bufferedTriggerTimelySelected, bufferedTriggerFallback | same | stats.txt | committed history selection | selected = timely + fallback; baseline zero |
| bufferedTriggerObserved, bufferedTriggerSquashed, source missing/mismatch | same | stats.txt | speculative candidate diagnostics | do not interpret observed as committed admissions |
| predictorHits, predictorMisses, ftqInsertions | same | stats.txt | FTQ lookup traffic | hits + misses = FTQ insertions in unified mode |
| resteerTriggers, lastTakenTriggers | same | stats.txt | training trigger labels | report raw counts; overlap/definition checked in source |
| commitStats0.numInsts, numCycles | measurement core1 | stats.txt | IPC | approximately 10M committed instructions, positive cycles |

### Smoke validation

- Smoke command: launch command above.
- Expected completion marker: exactly one `end of short instruction test` per arm.
- Expected values, bounds, or closure relations: 2/2, exit 0, nonempty configured stats; actual config validates arm flags and matching dimensions/TLBs; closure relations above.
- Result: pending.

## Formal acceptance gate

- This is an authorized smoke, not a formal matrix.
- Required completion marker for every workload: `end of short instruction test`; 2/2, completion markers, exit-status zero without timeout/cancelled.
- Files: config.json, stats.txt, gem5.log, command.json, exit-status.json and wrapper records.
- Database integrity: no SQLite requested; verify absence.
- Residual processes: no matching runner or gem5 child after wrapper exits.

## Analysis and outputs

- Completion: `util/prefetch_reproduction/run_experiment.sh status --out /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534/smoke`
- Analysis/figure command: `python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_committed_buffer_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-buffered-canonical-fec-10m-smoke-20261016-1534`
- Outputs: analysis/per-arm.csv, metrics.csv, validation.json, comparison.png, comparison.pdf.
- Normalization: single-workload smoke ratios only; no suite aggregate or reusable baseline registration.
- Limits: trigger policy changes affect cache misses/timing; raw FEC counts need not equal across arms. Shared lifecycle code alone does not prove every dynamic difference causal.

## Final result

- Status: pending
- Completed/total: pending
- Failed/retried: pending
- Evidence: smoke/ and analysis/.


## Rejected validation

{
  "rejected": true,
  "reason": "canonical request creation/finalization enabled, but buffered commit confirmation omitted; confirmed remains false, finalizedFECs=0 and accepted=0; smoke validation correctly rejected.",
  "replacement": "pdip-buffered-canonical-fec-v2-10m-smoke-20261016-1541",
  "gem5_completed": 2,
  "validated": 0,
  "runner_exit": 1,
  "residual": [],
  "end": "2026-10-16T15:40:30.692599+08:00"
}
