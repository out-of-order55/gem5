# Experiment record

## Identity and timing
- Experiment ID: mshr-provenance-db-20261014-232238
- Status: complete (implementation smoke only)
- Purpose: 实现可选 L1I SQLite MSHR provenance，区分 translation_snoop/admission，保留原始分配者和合并来源。
- Hypothesis or question: PDIP MSHR duplicates 能否关联唯一分配代次及原始 FTQ，而不依赖 tick 相等。
- Start time: 2026-10-14T23:22:38+08:00
- End time: 2026-10-15T00:08:38.766408+08:00
- Branch/source commit: pdip / 7c623ae219c8458290b348c7e2606ef4a4d9f2d2 + task patch; preexisting edits saved in pre-edit and preexisting.patch.
- Binary: /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/build/X86/gem5.fast
- Binary SHA256: 408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e
- Configuration: Cache.mshr_trace_db empty by default; raw VA unified PDIP512x8/tag10/train25%, encoding/buffer/timely OFF; FDIP alongside PDIP.

## Scope and launch
- Test only; no formal experiment launched by agent.
- Scope: bounded SE FDIP+PDIP workload and short Twitter FS smoke if SE does not exercise all origins/stages.
- Warmup/measurement: SE explicit tick reset, max 1M instructions; FS short 1M/ROI 100K+100K as needed.
- Timeout: each smoke <=600 seconds; concurrency 1; build -j16.
- Build: `scons /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/build/X86/gem5.fast -j16 > /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/build.log 2>&1`
- Smoke command: recorded in smoke-commands.json before execution with actual binary hash.

## Statistics to validate
| DB field | instance | meaning | closure |
| --- | --- | --- | --- |
| requests | configured L1I DB, metadata.cache identifies instance | origin/requestor/context/core/tid, FTQ NULL if missing, trigger domain, full target VA/PA, created/translated ticks | MSHR owner/current event foreign keys resolve; FDIP/PDIP FTQ non-NULL |
| allocations | same L1I | immutable owner, slot plus generation, line/secure, allocated/retired | one allocate per ID; retire <=1; allocated = retired + pending; generation monotonic per slot |
| events | same L1I | mshr_hit/cache_hit with translation_snoop/admission; allocate/merge/retire | hits lie inside allocation lifetime and match target physical line; admission duplicates agree with V2 in selected ROI |
| boundaries/epoch | same L1I | open/reset/dump/exit | ROI reset preserves outstanding allocation owner joins; no timestamp-only joins |

## Smoke validation
- Completion: bounded workload exit0 with expected SE/short-test marker.
- SQLite: integrity_check ok, foreign_key_check empty, nonzero FDIP/PDIP/demand origins, both MSHR hit stages, at least one owner differing from current and slot reused.
- DB-off control: no DB artifact and same simulated execution counters/IPC as DB-on, given same workload/config.
- Missing FTQ is NULL; unknown origins explicit; SQL addresses use signed SQLite INTEGER bit patterns.
- Result: final reviewed binary build passed; four bounded smokes completed; SQLite integrity/FK/identity/FTQ/lifecycle/stat-count gates passed. SE/Twitter DB-off controls matched 1068/1098 simulated counters.

## Formal acceptance gate
- Formal run: not applicable to implementation task; must be user launched via wrapper with fresh experiment ID and preflight.
- No performance or over-prefetch causal conclusion from this smoke.
- Completion-check/analysis: validator under util/prefetch_reproduction/plots/05_smoke_setup, explicit DB/out arguments.
- Outputs: binary hash, build log, smoke commands/logs/config/stats/DB, validation JSON/CSV/PNG/PDF.
- Residual-process check: no task smoke gem5 process after completion.

Final-source validation: final-smoke-commands.json; final binary SHA256 408f9971f674a8a15c00e354471871df23ce8c4de68c24d8103a70edce7ca76e. Earlier smoke artifacts are preliminary verification only. All four bounded smokes rerun with reviewed final source.

## Final result
- Completed/total: 4/4 final-source bounded smokes (SE on/off, Twitter on/off), exit0; no formal matrix launched.
- Failed/retried: preliminary validator assumed a final dump row; exit callback precedes final Python stats dump. Validator now accepts exit as end boundary. Source review clarified trigger domain for physical targets/nonbaseline keys; all four smokes rerun on final reviewed binary.
- Lifecycle: SE allocations3986 = retired3985 + pending1; Twitter core1 allocations84195 = retired84193 + pending2. Pending at bounded stop is expected; not forced retired.
- Carry-in allocation/reset joins exercised: 1. Slot reuse checked (SE7 / Twitter16 slots).
- Per-test CSV/figures: se-final-validation/hits.csv,hits.png,hits.pdf; twitter-final-validation/hits.csv,hits.png,hits.pdf. No normalized performance claim or GeoMean.
- Twitter PDIP MSHR hit counts by original creator: translation_snoop demand107/FDIP108/PDIP104; admission demand464/FDIP101/PDIP121. Admission total686 = core1 PDIP V2 duplicateMshr686; accepted677 and duplicateCache35 also reconcile. Short validation only, not the previous full baseline result.
- All three final Twitter core DB integrity checks pass. Disabled configs have empty mshr_trace_db and no SQLite artifacts under their output dirs.
- Residual-process check: no task smoke gem5 child remaining.
- Validation scope: current preserved dirty worktree, not a clean-HEAD build. Existing FecLineEvidence/FecTranslationEvidence and prior prefetch instrumentation are prerequisites, unchanged by this task and excluded from its commit.
- Legacy physical_snoop hook is implemented; these smoke runs exercise the requested VA path. No legacy physical-target coverage claim.
- Explicit boundary semantics: open/reset/dump/exit; a final dump row is not mandatory when exit callback closes DB first.

Copyable analysis/figure commands (run from /data1/GB/gem5):
```sh
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_mshr_trace.py --db /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/se-final-on.sqlite --stats /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/se-final-on/stats.txt --prefix system.cpu.icache --control-stats /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/se-final-off/stats.txt --require-all-origins --out /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/se-final-validation
python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_mshr_trace.py --db /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on.core1.sqlite --stats /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on/stats.txt --prefix board.cache_hierarchy.l1icaches1 --control-stats /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-off/stats.txt --require-all-origins --out /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-validation
```
Launch argv for all smoke tests retained in final-smoke-commands.json; completion markers in *-final-*.log.

Exact final bounded smoke commands (tests, not formal measurement):
```sh
timeout --foreground 600s /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/se-final-on util/prefetch_reproduction/plots/05_smoke_setup/mshr_trace_smoke.py --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/nested-calls --arm pdip --reset-tick 100000000 --db /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/se-final-on.sqlite
timeout --foreground 600s /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/se-final-off util/prefetch_reproduction/plots/05_smoke_setup/mshr_trace_smoke.py --binary /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/nested-calls --arm pdip --reset-tick 100000000
timeout --foreground 600s /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/configuration/svr-simpoint-run-x86.py --workload benchbase-twitter --sid 3 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-virtual-targets --no-pdip-target-encoding-usefulness-feedback --ptw-cache-size 32KiB --pdip-key-mode unified-trigger --btb-entries 8192 --l2-rp lru --pdip --test-insts 1000000 --mshr-trace-db /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-on
timeout --foreground 600s /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/build/X86/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/twitter-final-off /data1/GB/gem5/results/prefetch_reproduction/06_running/mshr-provenance-db-20261014-232238/configuration/svr-simpoint-run-x86.py --workload benchbase-twitter --sid 3 --kernel /data2/cpu_workload/gem5/server_workload/kernel/amd64-java/kernel --disk /data2/cpu_workload/gem5/server_workload/disk/amd64-java/disk.img --checkpoint-dir /data2/cpu_workload/gem5/server_workload/checkpoints/simpoint/amd64-java --simpoint-dir /data2/cpu_workload/gem5/server_workload/simpoints/clusters/amd64-java --pdip-table-sets 512 --pdip-table-assoc 8 --pdip-training-probability 25 --pdip-virtual-targets --no-pdip-target-encoding-usefulness-feedback --ptw-cache-size 32KiB --pdip-key-mode unified-trigger --btb-entries 8192 --l2-rp lru --pdip --test-insts 1000000
```
Runner FDIP/PDIP --mshr-trace-db dry-run and Python compile passed; per-SimPoint paths are unique (runner-dry.log).
