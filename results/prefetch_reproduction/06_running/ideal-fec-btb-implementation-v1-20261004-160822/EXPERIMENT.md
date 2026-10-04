# Experiment record

Copy this file to the new timestamped directory before launching any gem5
process. Replace every placeholder and commit the completed record with the
experiment artifacts or its final report.

## Identity and timing

- Experiment ID: See filled record below.
- Status: `smoke`
- Purpose: See filled record below.
- Hypothesis or question: See filled record below.
- Start time (ISO 8601 with timezone): See filled record below.
- End time (ISO 8601 with timezone): See filled record below.
- Replacement experiment, if rejected: See filled record below.
## Source and binary

- Repository branch: See filled record below.
- Source commit: See filled record below.
- Binary path: See filled record below.
- Binary SHA256: See filled record below.
- Configuration file and relevant parameters: See filled record below.
## Scope and launch

- Workload/SimPoint list: See filled record below.
- Warmup instructions: See filled record below.
- Measurement instructions: See filled record below.
- Per-workload timeout: See filled record below.
- Concurrency: See filled record below.
- Launch command: See filled record below.
## Statistics to validate

| Statistic or DB field | Configured instance | Source block/table | Expected meaning | Validation relation |
| --- | --- | --- | --- | --- |
| See below | See below | See below | See below | See below |

### Smoke validation

- Smoke command: See filled record below.
- Expected completion marker: See filled record below.
- Expected values, bounds, or closure relations: See filled record below.
- Smoke result and evidence: See filled record below.
## Formal acceptance gate

- Required completion marker for every workload: See filled record below.
- Required nonempty files: See filled record below.
- Required database integrity checks: See filled record below.
- Required residual-process check: See filled record below.
- Required completed/total count: See filled record below.
## Analysis and outputs

- Completion-check command: See filled record below.
- Analysis/CSV command: See filled record below.
- Figure command: See filled record below.
- Expected per-workload tables/figures: See filled record below.
- Normalization and GeoMean rule: See filled record below.
- Known limitations and `unknown_or_overlap` cases: See filled record below.
## Final result

- Final status: See filled record below.
- Completed/total: See filled record below.
- Failed or retried workloads: See filled record below.
- Evidence links: See filled record below.
- Interpretation: See filled record below.
- Causal/performance claims and limits: See filled record below.
## Filled implementation and directed-test record

- ID: ideal-fec-btb-implementation-v1-20261004-160822; status: smoke; start: 2026-10-04T16:40:36.867875+08:00; end pending.
- Purpose: implement online ideal FEC metadata fallback and verify cold/history, source identity and lifecycle gates before a separate FS smoke.
- Hypothesis: metadata recovery can expose otherwise missed direct branches to the unchanged direction predictor.
- Branch: pdip; HEAD: 878a988d37799f90a6a14b7661e820f723c2479a. Binary includes the preserved preexisting source modifications and the implementation patch, recorded in source-built.patch and source-files-sha256.json; HEAD alone does not represent the entire build tree.
- Actual binary: /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-implementation-v1-20261004-160822/binary/gem5.fast; SHA256: 1e9b4087c3e19c8e11482fb19b456040efbfc47263b363e9deec621e31172195. Frozen FS config: /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-implementation-v1-20261004-160822/frozen-config/svr-simpoint-run-x86.py.
- Directed workload: fixture.elf, one SE thread, no SimPoint/warmup/measurement; timeout 120 seconds; concurrency 1. Fixed .text base 0x400000.
- Source stats: system.cpu.branchPred.idealFecBtb.*, implemented by src/cpu/pred/ideal_fec_btb.cc. SQLite metadata/selections/visits/branches/demands/epochs. All fields are retained; static ADD_STAT definitions and the FS validator enumerate every field.
- Expected assertions: direct conditional/call/jump type, length and target; branch crossing byte 64; mask offset; main/victim precedence; cold then committed NT/taken; two misses in one visit; base+mask source union; no invented return target; unseeded line unknown; ROI history retained and old lookup recovery excluded; changed CR3/code bytes invalidate matching.
- Statistics validation: directed test validates behavior through fatal assertions, not formal ROI counter aggregation. A separate FS smoke must validate every required emitted counter, configured core/PDIP instance, final measurement block, all closure relations, and SQLite row/counter agreement. No formal matrix before that certificate and verified instrumentation commit.
- Completion: directed log contains 'Ideal FEC-BTB directed tests passed', exit zero, nonempty stats and SQLite integrity, no directed gem5 process remains. FS completion uses 'end of SimPoint interval'. Failures require a new timestamped smoke after any source/statistic fix.
- Build command: scons build/X86/gem5.fast -j8 PYTHON_CONFIG=/usr/bin/python3.12-config

```bash
gcc -nostdlib -static -Wl,-Ttext=0x400000 -o /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-implementation-v1-20261004-160822/fixture/fixture.elf util/prefetch_reproduction/plots/04_btb_fec_btb/ideal_fec_btb_fixture.S
timeout 120 /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-implementation-v1-20261004-160822/binary/gem5.fast --outdir=/data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-implementation-v1-20261004-160822/fixture/directed util/prefetch_reproduction/plots/04_btb_fec_btb/test_ideal_fec_btb.py /data1/GB/gem5/results/prefetch_reproduction/06_running/ideal-fec-btb-implementation-v1-20261004-160822/fixture/fixture.elf
python3 util/prefetch_reproduction/plots/04_btb_fec_btb/test_ideal_fec_validation.py
```

- Acceptance test result: 7/7 negative parser/config/closure/marker tests passed.
- Analysis: no performance claims from directed tests or smoke. Formal per-workload CSV and PNG/PDF are produced by run_ideal_fec_btb.py analyze after all 11 runs finish; raw counters sum, speedup uses saved baseline cycles / actual ideal cycles, speedup GeoMean only for 11/11.
- Unknown cases: lack of online true instruction boundary, failed functional code reads, indirect/return target and unmatched demand. Code version is exact line plus 16 lookahead bytes, address space CR3/PCID + execution mode + CS base, source identity VA; PA appears only in demand/cache correspondence.

- Directed setup attempt 1 rejected before instantiate: TimingSimpleCPU ISA list is empty before createThreads. Test config now constructs X86ISA explicitly; binary/statistics unchanged. Replacement directed-v2 uses the same binary and assertions.

- Directed setup attempt 2 rejected: fixture CPU lacked X86 interrupt controller. Replacement directed-v3 connects interrupt ports; binary/statistics unchanged.

- Directed-v3: passed, exit 0, SQLite integrity ok, final stats nonempty, no residual directed process; 2026-10-04T16:41:35+08:00.

- Final statistics gate: FS smoke ideal-fec-btb-smoke-v1-20261004-164218 completed 1/1 on the frozen binary; 500004 committed instructions, intended core/PDIP configured, all counters emitted, closures and SQLite row checks passed, integrity ok and no residual process. 8/8 negative acceptance tests passed. Additional event closure: metadata_hits + indirect + return + unknown = BTB_miss_events (24892+59+209+221=25381).
