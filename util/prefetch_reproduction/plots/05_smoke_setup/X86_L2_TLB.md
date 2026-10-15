# Optional x86 L2 TLB

Enable a unified per-core translation cache before instantiation:

```python
cpu.mmu.addL2TLB(size=1536, lookup_latency=8)
```

`gem5-configs/svr-simpoint-run-x86.py` accepts
`--l2-tlb-entries 1536 --l2-tlb-latency 8`. Entries default to zero, so existing
configurations keep their L1-only hierarchy. These are configurable model
parameters, not a claim to reproduce a specific Intel or AMD STLB.

To retain L1/L2 TLBs while removing the dedicated physical page-table data
cache, add `--disable-ptw-cache`. Both L1 walkers connect directly to the
ordinary L2 cache bus, with no MMUCache or extra MMU bus instantiated.
Ordinary L2/L3 caches can still hold page-table lines. Omitting this flag
preserves the existing PTW cache configuration.

Both L1 ITLB and DTLB consult the same fully associative LRU L2. Walker and SE
page-table fills populate both levels; L2 hits refill only the requesting L1.
L2 eviction does not invalidate L1 (non-inclusive). Each entry consumes one slot
regardless of page size; 4KiB, 2MiB, 4MiB and 1GiB use existing x86 page-size
metadata. Hits preserve permissions, memory attributes, PCID and global status.
NX is checked on execution hits, including mappings previously fetched as data.

In timing mode, every initial L1 miss waits the configured number of requester
CPU cycles before rechecking L1 and then looking in L2. A concurrent L1 fill
can satisfy that retry without an actual L2 query. Both L2 hit and miss pay
the lookup delay; a miss then uses the original requesting L1 walker and its
existing page-table-data cache connections. Squashed delayed requests finish
without querying L2 or walking. Drain waits for pending lookup callbacks.
There is no explicit L2 port bandwidth, contention, MSHR or lookup queue model.
Atomic translation uses the same capacity/refill rules without charging L2
latency; functional translation retains its existing page-table bypass.

MMU flush-all, non-global flush and page invalidation reach L2. Existing INVLPG
callers do not provide a PCID, so page invalidation conservatively removes the
matching VA in every PCID, including overlapping large-page translations.
The existing x86 CR3 write/no-flush behavior is unchanged; this is not a full
INVPCID implementation. TLB keys put PCID above the address prefix so large-page
lookup cannot mask the PCID. Checkpoints record keyVersion=2; old low-PCID keys
are converted, and an L2 absent in an old L1-only checkpoint starts empty.
Changing root TLB capacity still requires it to fit the restored entries.

New statistics on each L1:

| Field | Meaning |
| --- | --- |
| l2Lookups | Actual lower-level queries, excluding delayed retries/cancellations |
| l2Hits, l2Misses | Results of those queries |
| l2Refills | L1 fills supplied by L2, including subsequent permission faults |
| walks | Calls to the original walker after misses in the whole hierarchy |

`l2Lookups=l2Hits+l2Misses`, `l2Refills=l2Hits`. The L2's existing mode-specific
access/miss counters count incoming queries, including Execute prefetches.
Sum of L2 accesses equals sum of L1 l2Lookups. Walk counters count starts, not
PTE memory accesses or successful walks. Existing L1 access counters retain
their original walker-completion replay semantics. No demand/prefetch split
or counterfactual pollution attribution is added by this change.

Validation scripts in this directory:

- `x86_l2_tlb_smoke.py`: directed FS page walks, shared hits, exact latency,
  PCID/large-page/global behavior, permission faults, LRU, invalidation,
  cancellation, pending drain and checkpoint round-trip.
- `prepare_x86_l2_legacy.py`: derive old-format L1-only checkpoint fixture.
- `x86_l2_tlb_se.py`: bounded Timing/Atomic/O3 guest execution; optional raw-VA
  FDIP/PDIP integration. This is not a baseline performance configuration.
- `validate_x86_l2_tlb.py --out DIR`: validate markers, actual config and final
  complete stats block for all ten cases; write CSV, JSON and completion plots.

Copyable test commands and binary/source provenance are retained in the
completed smoke's `EXPERIMENT.md` and `commands.sh`.
