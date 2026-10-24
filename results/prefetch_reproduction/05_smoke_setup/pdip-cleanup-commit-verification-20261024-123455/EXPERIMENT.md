# PDIP cleanup commit verification

- ID: pdip-cleanup-commit-verification-20261024-123455
- Status: complete for source/build/static verification and revalidation of accepted working-tree evidence.
- Start: 2026-10-24T12:37:36.756025+08:00
- End: 2026-10-24T13:02:14.753871+08:00
- Branch/base commit: pdip / b41f30d2b29848ad4685b5f1d860233c4ca47dde
- Purpose: Commit only the two completed PDIP cleanup rounds, preserving unrelated staged/unstaged virtualization and diagnostic work.
- Scope: eleven source/config files; remove V1 target dictionary, old timely trigger, retired context/PHR key paths, confirmation/Bloom, PDIP-owned FEC-BTB, unused scans and parameters. Fix the example caller still passing removed FEC-BTB parameters.
- Retained: buffered triggers, target encoding, event triggers and existing uncommitted source virtualization. No further constructor/config simplification.

## Source and build validation

- Candidate delta: cleanup-source.patch; source hashes: verification.json.
- Verification worktree: /data1/GB/pdip-cleanup-commit-20261024-123455.
- Both binary builds pass; SHA256: binary-sha256.json. Build outputs are not committed.
- Build command: cd /data1/GB/pdip-cleanup-commit-20261024-123455 && /usr/bin/scons build/X86/gem5.fast -j16 PYTHON_CONFIG=/usr/bin/python3.12-config
- Logs: build-before-overlay-final.log and build-after.log. Earlier interrupted/failed attempts remain as build-before*.log.
- Pristine HEAD does not independently build: it already references untracked FEC headers/implementation, undeclared MSHR probe helpers and DynInst evidence fields. Identical frozen prerequisites are overlaid before/after: build-dependencies/, build-dependencies.json and build-dependencies.patch. Add Source('fec_line_monitor.cc') to the verification SConscript in both phases. These unrelated dependencies are excluded from the cleanup commit. This build validates the isolated cleanup delta with those declared dependencies, not a clean-checkout build claim.
- Syntax: python3 -m py_compile src/mem/cache/prefetch/Prefetcher.py gem5-configs/util/arguments.py gem5-configs/util/cache_configs.py gem5-configs/svr-simpoint-run-x86.py util/prefetch_reproduction/run_prefetchers.py configs/example/gem5_library/fdp-hello.py (PASS).
- CLI: python3 util/prefetch_reproduction/run_prefetchers.py --help (PASS).
- Example CLI: build/X86/gem5.fast configs/example/gem5_library/fdp-hello.py --help (PASS).

## Accepted runtime evidence

The existing fully wired working-tree validation is the runtime acceptance source. All eight source/config/analyzer snapshots in the second cleanup's source/after directory exactly match the current working tree (verification.json). The independent HEAD-based setup lacks Fetch/runtime evidence wiring; its three jobs exit normally but trainingEvents/issued are zero. That setup is **rejected** as a correctness test; its raw job outputs/binary copies were removed and are not mixed with accepted evidence.

- Accepted workload: libc-free SE metadata-migration, 128 blocks x 32 rounds, 128-byte stride; normal workload exit plus 1000000 settling ticks.
- Scope per cleanup stage: buffered/event/encoded/virtualized, before and after, 8/8 jobs, timeout 180s, concurrency 4; no SimPoint or performance measurement.
- Configured stats: system.cpu.icache.prefetcher and system.l2.pdipMetadata, final complete block.
- Retained counters and simTicks/simInsts/simOps exactly equal before/after; nonzero training and issue in all modes, active encoded feedback, active virtual backing with disabled feedback.
- Closure: reads=hits+misses; bytes=10*(reads+writes); retryAtReset+retryEnqueued=retryDequeued+retryAtDump; directResponses=directHits+directMisses; pending/writebacks/retryAtDump=0.
- Eight SQLite databases pass integrity_check in the most recent stage; three previously passed sanitizer-fixture records are verified. Revalidation PASS in revalidated-cleanup2.log and accepted-stage2/validation.json.
- Latest retained-counter comparisons: buffered 714, event 701, encoded 714, virtualized 714; differences zero in every mode.
- Latest per-mode training/issued: buffered 259/7944, event 258/7944, encoded 259/7944, virtualized 259/7942.
- Copyable revalidation/CSV/figure command: python3 util/prefetch_reproduction/plots/05_smoke_setup/analyze_pdip_cleanup_smoke.py --root /data1/GB/gem5/results/prefetch_reproduction/06_running/pdip-cleanup2-smoke-20261023-231921
- Original launches: smoke-runner.py and smoke-commands.json in each original accepted result directory; reproduction commands and hashes are in their EXPERIMENT.md. Copies of accepted JSON/CSV/PNG/PDF are in accepted-stage1/ and accepted-stage2/.
- No residual test gem5 process. No formal experiment, performance aggregate, speedup or GeoMean claim.

## Commit boundary

Only the isolated cleanup source delta, its analyzer and verification records are staged for this commit. The original index is backed up and unrelated staged work is preserved via a reconciled index. Existing virtualization and diagnostic source changes and all unrelated results remain outside this commit.
