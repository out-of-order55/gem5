# Experiment record

## Identity and timing

- Experiment ID: x86-l2-tlb-smoke-v3-20261015-2102
- Status: complete
- Purpose: Validate optional per-core shared X86 L2 TLB implementation, not workload performance.
- Hypothesis or question: L2 hits refill L1 without walks; permissions, PCID, large pages and invalidations remain correct.
- Start time (ISO 8601 with timezone): 2026-10-15T21:00:58+08:00
- End time (ISO 8601 with timezone): 2026-10-15T21:05:11.245601+08:00
- Replacement experiment, if rejected: none

## Source and binary

- Repository branch: pdip
- Source commit: f1aeeb1cfe94b5d31580a25d0f9ddea89b277380 plus task patch and preserved pre-existing dirty changes (source.patch).
- Binary path: build/X86/gem5.fast
- Binary SHA256: 5c90b6c0228d4654d96e8f592a8db66063df96d22a1379e5dbb940b595b197fd
- Configuration file and relevant parameters: util/prefetch_reproduction/plots/05_smoke_setup/x86_l2_tlb_smoke.py; L1 I/D each 2 entries; shared L2 16 entries; latency 8 or 0 requester CPU cycles; 1GHz; 64MiB physical RAM; timing memory 10ns; original L1 walkers; no extra MMUCache.

## Scope and launch

- Workload/SimPoint list: Four directed FS cases (timing8, timing0, restore, legacy) and six SE hello cases below. No SimPoints.
- Warmup instructions: not applicable, synthetic correctness test
- Measurement instructions: not applicable, no performance measurement
- Per-workload timeout: 120 seconds wall, 100000000 simulation ticks
- Concurrency: 1 (short tests)
- Launch command: see commands.sh; tests exempt from formal wrapper in AGENTS.md.

## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| l2Lookups | system.cpu.mmu.itb/dtb | final stats.txt block | Actual next-level lookups, not event retries | l2Lookups=l2Hits+l2Misses |
| l2Hits/l2Refills | system.cpu.mmu.itb/dtb | final stats.txt block | L2 lookup supplied L1 entry, including later permission faults | l2Hits=l2Refills; both nonzero |
| l2Misses | system.cpu.mmu.itb/dtb | final stats.txt block | Next-level absent mapping | sum=3 |
| walks | system.cpu.mmu.itb/dtb | final stats.txt block | Calls to walker start after whole hierarchy misses | itb=1, dtb=2 |
| rd/wr/exAccesses and Misses | system.cpu.mmu.l2 | final stats.txt block | Queries by requesting mode, including Execute prefetch | sum accesses=sum L1 l2Lookups; sum misses=sum L1 l2Misses |
| walks/l2Lookups | system.cpu.mmu.l2 | final stats.txt block | Terminal lookup-only L2 has no walker or lower TLB | both zero |

### Smoke validation

- Smoke command: timeout 120s build/X86/gem5.fast --outdir=OUT/timing8 util/prefetch_reproduction/plots/05_smoke_setup/x86_l2_tlb_smoke.py --latency 8 --checkpoint
- Expected completion marker: X86 L2 TLB tests passed
- Expected values, bounds, or closure relations: 14 (zero latency) or 16 (timing) translations, correct PAs and fault outcomes; exact L2-hit latency, zero L1-hit latency; walker fill shared into L2; D-to-I refill; NX/RO faults; prefetch Execute walk; 2MiB hits; PCID isolation on 4KiB and 2MiB; global/non-global/all flush; INVLPG on large pages across PCIDs; full-associative LRU; checkpoint restores nonzero-PCID entries. Relations above.
- Smoke result and evidence: PASS, final validation.json and cases.csv, markers in per-case gem5.log. 10/10 cases passed.

## Formal acceptance gate

- Required completion marker for every workload: X86 L2 TLB tests passed (correctness smoke, not SimPoint experiment)
- Required nonempty files: gem5.log, config.json, stats.txt, checkpoint/m5.cpt for timing8
- Required database integrity checks: not applicable; no SQLite
- Required residual-process check: all timeout commands returned; no gem5 child for this output path
- Required completed/total count: 4/4 directed cases plus 6/6 SE integrations

## Analysis and outputs

- Completion-check command: python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_x86_l2_tlb.py --out OUT
- Analysis/CSV command: same command writes validation.json and cases.csv
- Figure command: same command writes completion.png and completion.pdf
- Expected per-workload tables/figures: directed cases table and completion figure
- Normalization and GeoMean rule: not applicable for correctness counters
- Known limitations and unknown_or_overlap cases: Fully associative non-inclusive STLB abstraction, no lookup-port bandwidth/queue limit; atomic translates capacity without charging latency, functional bypass unchanged. Conservative all-PCID INVLPG because existing caller supplies no PCID. Original walker replay still contributes to existing L1 access counters. No FDIP/PDIP pollution or performance claim. Existing CR3 write semantics unchanged (no complete INVPCID model).

## Final result

- Final status: complete; build, Python syntax, CLI --help, isolated generic TLB syntax and 10 smoke cases passed.
- Completed/total: 10/10
- Failed or retried workloads: 0 in v3; v1/v2 test-configuration failures rejected and excluded as recorded below.
- Evidence links: commands.sh, binary.sha256, source.patch, per-case config.json/stats.txt/gem5.log, validation.json
- Interpretation: shared refill, permission checks, PCID/large-page tags, invalidation, cancellation, pending drain and checkpoint compatibility passed the synthetic assertions; SE guest execution passed with L2 enabled/disabled, including raw-VA FDIP/PDIP. This does not measure pollution or speedup.
- Causal/performance claims and limits: synthetic correctness only

## Additional integration smoke preflight

- Scope: SE hello (tests/test-progs/hello/bin/x86/linux/hello), Timing L2 on/off, Atomic L2 on, O3 L2 on/off, O3 + FDIP/raw-VA PDIP + L2. Six bounded correctness cases, 1M instruction cap, 120s wall timeout each, sequential. No warmup, SimPoint or performance claim.
- Statistics: L2-on cases require nonzero root l2Lookups and closure; terminal L2 accesses equal sum root lookups; walks zero (SE uses emulated page table); L2-off has no l2 object and zero next-level counters. Expected marker: exiting with last active thread context, code 0, Hello world!
- Commands: se-commands.sh. Output: se-* subdirectories. Config: util/prefetch_reproduction/plots/05_smoke_setup/x86_l2_tlb_se.py; L1 I/D=2 entries, L2=32 or disabled, latency=8cycles, caches I4KiB/D16KiB, 1GHz. FDIP/PDIP smoke uses virtual targets and is not a baseline measurement.

## Extended correctness gate

- Adds squashed pending request (no L2 query, no walk), then an L2 hit paused before delivery: Python calls m5.drain, which must finish its callback before checkpoint. Expect `X86 L2 pending lookup drained` for nonzero latency.
- Legacy restore derives old-format checkpoint from timing8 checkpoint: remove L2 object/Entry sections, remove keyVersion, convert L1 high PCID keys to historical low 12-bit tags. Restore with --legacy and assert `X86 L2 legacy checkpoint converted; new L2 is empty` before running all tests. Script prepare_x86_l2_legacy.py; input/output explicitly specified.
- Final directed expected lookups/hits/misses: timing8, restore, legacy =13/10/3; timing0 =12/9/3; walker counts always ITLB=1,DTLB=2.
- Replacement for v1: original 3 directed tests passed, but SE O3 config used unsupported default branch predictor (branchPlaceholder panic); v2 sets explicit decoupled-frontend-compatible TAGE_SC_L_64KB/SimpleBTB. Binary rebuilt for added cancellation/drain assertions; no data reused.

- v2 rejected before first case completed: added drain-test fixture seeded PCID0 mapping while previous isolation step left PCID2 active. Correct fixture switches PCID before seed; translation implementation unchanged. All cases rerun with new binary.

## Validation record

- Build: `scons build/X86/gem5.fast -j24 PYTHON_CONFIG=/usr/bin/python3.12-config`, exit 0, build.log.
- Static: Python py_compile, CLI --help exposing both new flags, git diff --check passed. Intended generic TLB source/header (excluding unrelated dirty FEC instrumentation) passed `g++ -std=c++17 -DTRACING_ON=0 -fsyntax-only -I/tmp/x86-l2-index-files/src -Ibuild/X86 -Isrc -Iext -Iinclude -Iext/pybind11/include -I/usr/include/python3.12 /tmp/x86-l2-index-files/src/arch/x86/tlb.cc`.
- Configured objects: system.cpu.mmu.itb/dtb -> system.cpu.mmu.l2, walker=null; existing two L1 walkers connected to same memory bus. Both FDIP and event-trigger raw-VA PDIP emitted nonzero pfIssued in SE integration.
- No SQLite generated. All 10 commands returned exit 0; no runner/gem5 processes for this directory remain. Original launch output path was under 06_running; moved only after all gates passed.
- Tested binary includes preserved unrelated dirty cache/prefetch/FEC changes. Full source.patch/source-snapshot and hashes remain in the artifact directory; commit excludes those unrelated implementations. TLB-only FEC compatibility adjustments remain with that dirty instrumentation.

| Case | Passed | L2 queries | Hits | Misses | I walks | D walks |
| --- | --- | --- | --- | --- | --- | --- |
| timing8 | yes | 13 | 10 | 3 | 1 | 2 |
| timing0 | yes | 12 | 9 | 3 | 1 | 2 |
| restore | yes | 13 | 10 | 3 | 1 | 2 |
| legacy | yes | 13 | 10 | 3 | 1 | 2 |
| se-timing-on | yes | 479 | 423 | 56 | 0 | 0 |
| se-o3-on | yes | 626 | 530 | 96 | 0 | 0 |
| se-atomic-on | yes | 479 | 423 | 56 | 0 | 0 |
| se-timing-off | yes | 0 | 0 | 0 | 0 | 0 |
| se-o3-off | yes | 0 | 0 | 0 | 0 | 0 |
| se-o3-prefetch | yes | 1322 | 773 | 549 | 0 | 0 |

## Reproduction after archiving

- Historical executed commands: launch-commands-original.sh, and exact argv in each gem5.log.
- To repeat, prepare a new unique 06_running/ID/EXPERIMENT.md with current binary SHA/source ID, then run `bash /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102/commands.sh /data1/GB/gem5/results/prefetch_reproduction/06_running/ID`. The script refuses to overwrite an existing timing8 case.
- Analyze or regenerate CSV/figures: `python3 util/prefetch_reproduction/plots/05_smoke_setup/validate_x86_l2_tlb.py --out /data1/GB/gem5/results/prefetch_reproduction/05_smoke_setup/x86-l2-tlb-smoke-v3-20261015-2102`.
