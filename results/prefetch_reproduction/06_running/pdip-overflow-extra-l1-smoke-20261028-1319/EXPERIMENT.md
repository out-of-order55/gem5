# PDIP L1 overflow extra-table smoke

## Identity and timing

- Experiment ID: `pdip-overflow-extra-l1-smoke-20261028-1319`
- Status: `smoke`
- Purpose: Validate a fully associative 64-entry L1 table with one compressed target per entry for sampled HBE overflow updates.
- Hypothesis: A target rejected at training for insufficient HBE payload can be retained as a signed VA line displacement and issued on a later matching source lookup without waiting for backing metadata.
- Start time: 2026-10-28 13:14:05 +08:00
- End time: 2026-10-28 13:19:24 +08:00

## Source and binary

- Repository branch: `pdip`
- Source commit: `5dc266d763` plus the current uncommitted extra-table changes
- Build output: `build/X86/gem5.fast`
- Binary SHA256: `7b6b5267f6b08d25c64f742cb54dbcbc813968a6da8701f2a4d54db4ba21c457`
- Workload binary: `results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918/binary/nested-calls`
- Workload binary SHA256: `a33843c83e29ddaf30c0dfee46d6ff1a78d88c4d9f91f78d2789b4730810d304`
- Configuration: X86 O3 SE; L1 local PDIP 64 entries/8-way; L2 metadata reservation 40KiB; signed-displacement HBE; payload forced to 12 bits to exercise overflow; 64-entry globally fully associative LRU extra table; training probability 100%.

## Scope and launch

- Scope: bounded `nested-calls` SE smoke, maximum 1,000,000,000 ticks.
- This is a targeted correctness smoke, not a formal performance experiment.
- Command:

```sh
build/X86/gem5.fast --outdir=/tmp/pdip-overflow-extra-insert-smoke-capped \
  util/prefetch_reproduction/plots/05_smoke_setup/pdip_source_virtualization_smoke.py \
  --binary results/prefetch_reproduction/06_running/pdip-phr-stability-smoke-20261021-143918/binary/nested-calls \
  --pdip-mode virtualized --local-entries 64 --backing-size 40KiB \
  --overflow-extra-entries 64 --payload-bits 12 --max-ticks 1000000000
```

## Statistics to validate

| Statistic | Configured instance | Expected relation | Smoke observation |
| --- | --- | --- | --- |
| `targetAddressOverflowsVaPayload` | `system.cpu.icache.prefetcher` | Sampled HBE targets rejected by payload | 20 |
| `targetAddressOverflowsVaSelected` | same | Selected rejections eligible for extra-table admission | 20 |
| `overflowExtraAccepted + overflowExtraUpdated` | same | Equals sampled rejected targets when enabled | 15 + 5 = 20 |
| `overflowExtraCapacityAtDump` | same | Configured capacity, bounded at 64 | 64 |
| `overflowExtraEntriesAtDump` | same | Resident entries no greater than capacity | 15 |
| `overflowExtraLookups / Hits / Candidates` | same | L1 lookup and bounded candidate issue activity | 39499 / 34018 / 66838 |

Candidate count is bounded to at most `targetsPerEntry` (two) per extra-table lookup hit. Targets use signed source-to-target line displacement and flow through the normal VA translation queue. The test does not establish performance benefit.

## Smoke validation

- Build: `scons build/X86/gem5.fast -j16` passed.
- Unit test: `scons build/X86/mem/cache/prefetch/pdip_overflow_extra_table.test.opt -j8` and `build/X86/mem/cache/prefetch/pdip_overflow_extra_table.test.opt` passed 4/4 tests: full associativity/LRU, address-space and context isolation, signed VA decode, duplicate update, and MRU ordering.
- Python syntax and CLI help validation passed for config and runner modules.
- Runtime result: `PDIP virtualization smoke exit: exiting with last active thread context (code 0)`.
- Evidence: `smoke/config.json`, `smoke/config.ini`, and `smoke/stats.txt`.

## Formal acceptance gate

No formal matrix launched. Any performance comparison must be prepared as a new timestamped experiment and launched by the user through `util/prefetch_reproduction/run_experiment.sh run`.

## Final result

- Final status: smoke passed.
- The table is a single global fully associative LRU of up to 64 entries; each entry stores one context-qualified source key and one compressed target displacement. Multiple targets for a source occupy multiple entries.
- No IPC, accuracy, timeliness, or coverage claim is made.
