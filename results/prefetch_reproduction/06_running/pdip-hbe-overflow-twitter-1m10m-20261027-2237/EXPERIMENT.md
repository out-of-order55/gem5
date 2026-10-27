# Experiment record

## Identity and timing

- Experiment ID: pdip-hbe-overflow-twitter-1m10m-20261027-2237
- Status: planned; prepared for user launch, not launched by the agent.
- Purpose: Capture real HBE target-overflow address pairs and correlate each overflow source with its other training targets.
- Hypothesis or question: HBE payload overflows are caused by signed VA line displacements whose width exceeds the 60-bit payload after mask and confidence fields; determine whether one buffered trigger produces multiple targets and whether those targets are selected or trained.
- Start time (ISO 8601 with timezone): preparation 2026-10-27T22:37:35+08:00; runtime start is recorded by the wrapper.
- End time (ISO 8601 with timezone): not started.
- Replacement experiment, if rejected: not applicable.

## Source and binary

- Repository branch: pdip
- Source commit: 05600c9c93f843c2d53f1e525c98c83fa21eec6c; binary includes the frozen dirty source snapshot used by the accepted four-arm experiment.
- Binary path: /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-delta34-four-arm-20261027-152820/binary/gem5.fast
- Binary SHA256: e59280a8da4803b6aea975aaaa8dcbc7448e832fee88dca1aeae81c8e0422b8b
- Configuration file and relevant parameters: frozen svr-simpoint-run-x86.py; benchbase-twitter SimPoint 3, core1, BTB8192, L2 TLB 1536/8 cycles, PTW32KiB, L2 1MiB/16 LRU. HBE: source virtualization, local512/8, backing40KiB, signed variable payload60, mask4, confidence2, buffered trigger entries6/margin10, max-confidence replacement, training25%, unified-trigger, Return ignored.

## Scope and launch

- Workload/SimPoint list: benchbase-twitter/SP3 only.
- Warmup instructions: 1000000 on core1.
- Measurement instructions: 10000000 on core1.
- Per-workload timeout: 12000 seconds.
- Concurrency: 1.
- Launch command: `bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237/launch.sh`

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| targetAddressOverflowsVaPayload and width/direction histograms | board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1 | final ROI stats | variable signed displacement candidates rejected by payload capacity | width total and direction total equal payload overflow counter |
| pdip_target_overflow_events.source/target/delta_lines/delta_width | core1 `pdip.sqlite.core1` | SQLite overflow table | exact VA source/target pair and signed cache-line displacement | delta equals `(target>>6)-(source>>6)`; required bits = width + 4 + 2; required > 60 |
| pdip_target_overflow_events.selected | core1 `pdip.sqlite.core1` | SQLite overflow table | whether the rejected candidate passed training sampling | values are 0 or 1; report selected and unselected separately |
| active_lifecycle_events | core1 `pdip.sqlite.core1` | SQLite lifecycle table | other targets observed/trained for the same source | group by trigger_addr; distinguish candidate, accept, insert, update |
| bufferedTriggerSelected/Fallback/Squashed | core1 PDIP stats | final ROI stats | buffered trigger selection activity | selected = timelySelected + fallback; selected > 0 |
| committed instructions/cycles/ipc | board.processor.cores1.core | warmup and final ROI stats | interval boundary sanity only | warmup near 1M, ROI near 10M; IPC = committed instructions / cycles |

### Smoke validation

- Smoke command: Existing accepted HBE Twitter 1M correctness smoke at `../pdip-delta34-four-arm-20261027-152820/smoke/run`; it produced 108 core1 overflow DB rows with signed 59-bit examples. No new smoke is required because this run adds no instrumentation or source change.
- Expected completion marker: `end of SimPoint interval` exactly once, with one warmup marker.
- Expected values, bounds, or closure relations: core1 DB integrity `ok`; overflow DB row count equals core1 `targetAddressOverflowDbRows`; each row satisfies exact signed-delta arithmetic and payload closure; lifecycle rows are retained for source correlation.
- Smoke result and evidence: accepted prior HBE smoke; formal diagnostic remains unstarted.

## Formal acceptance gate

- Required completion marker for every workload: `end of SimPoint interval` exactly once plus one warmup marker; exit code 0 and no fatal/panic/timeout.
- Required nonempty files: `gem5.log`, `stats.txt`, `config.json`, `command.json`, `exit-status.json`, and `pdip.sqlite.core1`.
- Required database integrity checks: SQLite `PRAGMA integrity_check` equals `ok`; overflow row/counter closure; exact delta and width checks; no mixed stats epochs.
- Required residual-process check: no runner or gem5 process from this experiment remains after completion.
- Required completed/total count: 1/1.

## Analysis and outputs

- Completion-check command: `bash /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237/status.sh`
- Analysis/CSV command: `python3 util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_overflow_db.py --run-dir results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237 --out results/prefetch_reproduction/06_running/pdip-hbe-overflow-twitter-1m10m-20261027-2237/analysis`
- Figure command: not applicable; this is an address/lifecycle diagnostic. The analyzer writes CSV and Markdown evidence.
- Expected per-workload tables/figures: `analysis/overflow-events.csv`, `analysis/source-summary.csv`, `analysis/source-lifecycle.csv`, `analysis/analysis.md`.
- Normalization and GeoMean rule: no IPC comparison, speedup, coverage, or GeoMean is published; IPC is only an interval sanity value.
- Known limitations and `unknown_or_overlap` cases: debug DB captures overflow events and lifecycle events, but does not by itself prove that buffered trigger selection caused every source/target pair. Source matches absent from lifecycle are reported as unmatched rather than inferred.

## Final result

- Final status: prepared, not launched.
- Completed/total: 0/1.
- Failed or retried workloads: none.
- Evidence links: `launch.sh`, `status.sh`, and `util/prefetch_reproduction/plots/03_diagnostics/analyze_pdip_overflow_db.py`.
- Interpretation: awaiting user launch and DB analysis.
- Causal/performance claims and limits: address-level correlation is measured; causal attribution to buffering requires comparing source/target populations with buffering disabled.
