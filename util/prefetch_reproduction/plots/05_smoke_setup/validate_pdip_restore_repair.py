#!/usr/bin/env python3
"""Regression-check fill identity, update retries and negative-cache coherence.

Extracts the constructor extension fragment and complete production metadata
methods. Row storage, Request, clock and backing transport are bounded stubs.
This validates metadata control flow, not full CPU timing or IPC.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

from validate_pdip_fill_identity import PREFIX, SUFFIX
from validate_pdip_metadata_record import function


MAIN = r'''
using P = gem5::prefetch::PriorityDirectedPrefetcher;
using Key = gem5::PdipMetadataKey;
void require(bool condition, const char *message) {
    if (!condition) throw std::runtime_error(message);
}
void check(P &p, const char *name) {
    require(p.metadataRetryStart+p.metadataRetryAdds ==
        p.metadataRetryTakes+p.metadataRetries.size(), "retry lifecycle closure");
    require(p.metadataPending.size()<=64 && p.metadataMisses.size()<=256,
        "bounded read/negative cache capacity");
    std::printf("%s,1\n",name);
}
gem5::PdipMetadataRecord record(unsigned payload) {
    gem5::PdipMetadataRecord r; r.putBits(18,6,payload); return r;
}
int main() {
  try {
    const Key a{0x4000,0x1000,3,false}, b{0x8000,0x1000,3,false};
    const gem5::Addr pb=0x18000, pc=0x1c000;
    {
        P p; p.backing.live.insert(pb); P::FTQState state{a,true};
        auto req=p.snapshot(a.source,b.source,&state);
        require(req->snapshot->key==b && req->snapshot->directLookup,
                "target identity/direct provenance not preserved");
        p.sourceMetadataFill(req,pb);
        require(p.metadataResidencies.at(b)==pb && p.metadataPending.empty() &&
                !p.rows.count(b) && !p.metadataResidencies.count(a),
                "fill promoted metadata into local table");
        check(p,"target_B_fill_tracks_residency_without_metadata_refill");
    }
    {
        P p; p.backing.live.insert(pb); p.rows[a]=P::Entry{};
        p.sourceMetadataFill(p.snapshot(a.source,b.source,nullptr),pb);
        require(!p.rows.at(a).sourceResident && p.metadataResidencies.at(b)==pb &&
                p.metadataPending.empty() && !p.rows.count(b),
                "fill changed local metadata state");
        check(p,"fill_does_not_protect_or_refill_local_metadata");
    }
    {
        P p; p.backing.live.insert(pb); p.backing.live.insert(pc);
        P::FTQState state{a,false};
        p.sourceMetadataFill(p.snapshot(a.source,b.source,&state),pb);
        p.sourceMetadataFill(p.snapshot(a.source,0xc000,&state),pc);
        auto c=b; c.source=0xc000;
        require(p.metadataResidencies.at(b)==pb && p.metadataResidencies.at(c)==pc &&
                p.metadataResidencies.size()==2 && p.metadataPending.empty() &&
                p.rows.empty(),"fill allocated or overwrote local metadata");
        check(p,"different_targets_keep_separate_residencies");
    }
    {
        P p; p.backing.live.insert(pb);
        p.sourceMetadataFill(std::make_shared<gem5::prefetch::FakeRequest>(),pb);
        require(p.virtualStats.fillMissingAddress==1 && p.metadataPending.empty(),
                "missing snapshot not ignored");
        check(p,"missing_snapshot_control");
    }
    {
        P p; unsigned applied=0;
        for (unsigned i=0;i<64;++i) {auto k=a; k.source+=64*i;p.restoreMetadata(k,{});}
        p.restoreMetadata(b,[&]{require(p.rows.count(b),"training lacks row");++applied;},false,{},true);
        require(p.metadataRetries.size()==1 && applied==0,"full key queue lost update");
        p.serviceMetadata();p.backing.completeMisses();
        p.serviceMetadata();p.backing.completeMisses();
        p.serviceMetadata();p.backing.completeMisses();
        require(applied==1 && p.metadataRetries.empty(),"retry not applied exactly once");
        check(p,"64_key_limit_retries_training_exactly_once");
    }
    {
        P p; unsigned applied=0;
        for (unsigned i=0;i<64;++i) p.restoreMetadata(a,{},false,[](const P::Entry &){});
        p.restoreMetadata(a,[&]{++applied;},false,{},true);
        p.serviceMetadata();p.backing.completeMisses();
        p.serviceMetadata();p.backing.completeMisses();
        require(applied==1 && p.metadataRetries.empty() && p.backing.reads==1 &&
                p.virtualStats.negativeHits==1,"same-key retry failed");
        check(p,"64_waiter_limit_retries_training_after_negative_response");
    }
    {
        P p; unsigned applied=0;p.allocationBlocked=true;
        p.restoreMetadata(a,[&]{++applied;},false,{},true);
        p.serviceMetadata();p.backing.completeMisses();
        require(applied==0 && p.metadataRetries.size()==1,"allocation failure lost update");
        p.serviceMetadata();require(applied==0 && p.metadataRetries.size()==1,"blocked retry lost");
        p.allocationBlocked=false;p.serviceMetadata();
        require(applied==1 && p.metadataRetries.empty(),"allocation retry failed");
        check(p,"local_allocation_backpressure_keeps_training");
    }
    {
        P p; unsigned applied=0;p.allocationBlocked=true;
        p.metadataWritebacks[a].record=record(42);
        p.restoreMetadata(a,[&]{require(p.rows.at(a).payload==42,"writeback payload lost");++applied;},false,{},true);
        require(applied==0 && p.metadataRetries.size()==1,"writeback bypass lost update");
        p.allocationBlocked=false;p.serviceMetadata();
        require(applied==1,"writeback bypass retry failed");
        check(p,"writeback_bypass_backpressure_preserves_record");
    }
    {
        P p; unsigned applied=0;p.allocationBlocked=true;
        p.restoreMetadata(a,[&]{require(p.rows.at(a).payload==29,"read-hit payload lost");++applied;},false,{},true);
        p.serviceMetadata();p.backing.complete(record(29));
        require(applied==0 && p.metadataRetries.size()==1,"read hit allocation failure lost update");
        p.allocationBlocked=false;p.serviceMetadata();p.backing.complete(record(29));
        require(applied==1,"read-hit retry failed");
        check(p,"L2_hit_allocation_backpressure_preserves_record");
    }
    {
        P p;
        p.restoreMetadata(a,{},false,[](const P::Entry &){});
        p.serviceMetadata();p.backing.completeMisses();
        p.restoreMetadata(a,{},false,[](const P::Entry &){});
        p.serviceMetadata();p.backing.completeMisses();
        require(p.backing.reads==1 && p.virtualStats.negativeHits==1 &&
                p.virtualStats.directMisses==2 && p.virtualStats.directResponses==2,
                "negative hit not suppressed/accounted");
        check(p,"repeated_absence_uses_negative_cache");
    }
    {
        P p; unsigned applied=0;
        p.restoreMetadata(a,{});p.serviceMetadata();p.backing.completeMisses();
        p.restoreMetadata(a,[&]{require(p.metadataReplay && p.rows.count(a),"missing replay row");++applied;},false,{},true);
        require(applied==1 && !p.metadataMisses.count(a),"allocation did not invalidate negative");
        check(p,"negative_hit_training_allocates_and_invalidates");
    }
    {
        P p;p.rememberMetadataMiss(a,p.metadataMissEpoch);
        P::Entry e;e.valid=true;e.dirty=true;e.metadataKey=a;e.payload=17;
        p.writebackMetadata(e);
        require(!p.metadataMisses.count(a) && p.metadataWritebacks.count(a) && !e.dirty,
                "writeback did not invalidate absence");
        check(p,"production_writeback_invalidates_negative");
    }
    {
        P p;
        p.restoreMetadata(a,{});p.serviceMetadata(); // read miss in flight
        auto *e=p.allocateMetadata(a);e->dirty=true;e->payload=31;
        p.writebackMetadata(*e);p.rows.erase(a);p.serviceMetadata();
        require(p.backing.completions.size()==2,"race fixture not read+write");
        // Complete the newer write first; then deliver the older read miss.
        auto write=std::move(p.backing.completions[1]);
        auto read=std::move(p.backing.completions[0]);p.backing.completions.clear();
        write({});read({});
        require(!p.metadataWritebacks.count(a) && !p.metadataMisses.count(a),
                "old read cached absence after completed write");
        check(p,"old_read_miss_cannot_hide_completed_new_write");
    }
    {
        P p;
        for(unsigned i=0;i<257;++i){auto k=a;k.source+=64*i;p.rememberMetadataMiss(k,p.metadataMissEpoch);}
        require(p.metadataMisses.size()==256 && !p.metadataMisses.count(a),"negative capacity/LRU failure");
        check(p,"negative_cache_is_bounded_to_256_keys");
    }
    {
        P p;unsigned applied=0;p.metadataEnabled=false;
        p.restoreMetadata(a,[&]{++applied;},false,{},true);
        p.serviceMetadata();require(applied==0 && p.metadataRetries.size()==1,"disabled update lost");
        p.metadataEnabled=true;p.serviceMetadata();p.backing.completeMisses();
        require(applied==1,"enabled retry failed");
        check(p,"disabled_updates_resume_without_resampling");
    }
    {
        P p;unsigned applied=0;p.metadataReconfiguring=true;
        p.rememberMetadataMiss(a,p.metadataMissEpoch);
        p.restoreMetadata(a,[&]{++applied;},false,{},true);
        p.serviceMetadata();
        require(!p.metadataReconfiguring && p.metadataMisses.empty() &&
                p.metadataRetries.size()==1,"reconfigure lost retry or absence");
        p.serviceMetadata();p.backing.completeMisses();
        require(applied==1,"reconfigured retry failed");
        check(p,"reconfiguration_clears_negatives_and_keeps_updates");
    }
    {
        P p;unsigned feedback=0;
        p.restoreMetadata(a,[&]{require(!p.rows.count(a),"feedback allocated empty row");++feedback;});
        p.serviceMetadata();p.backing.completeMisses();
        require(feedback==1,"feedback control failed");
        check(p,"feedback_miss_does_not_allocate_training_row");
    }
    {
        P p; unsigned received=0;
        p.restoreMetadata(a,{},false,[&](const P::Entry &e){
            require(e.payload==23 && !p.rows.count(a),"lookup installed local row");++received;
        });
        p.serviceMetadata();p.backing.complete(record(23));
        require(received==1 && p.allocationCalls==0 && p.rows.empty(),
                "L2 lookup allocated local metadata");
        check(p,"L2_lookup_hit_decodes_without_local_allocation");
    }
    {
        P p; unsigned received=0;p.allocationBlocked=true;
        auto *untouched=&p.rows[b];untouched->valid=true;untouched->dirty=true;untouched->payload=37;
        p.restoreMetadata(a,{},false,[&](const P::Entry &e){require(e.payload==19,"lost direct target");++received;});
        p.serviceMetadata();p.backing.complete(record(19));
        require(received==1 && p.allocationCalls==0 && p.rows.size()==1 &&
                p.rows.at(b).payload==37 && p.rows.at(b).dirty && p.metadataWritebacks.empty(),
                "lookup replaced or wrote back dirty local row");
        check(p,"blocked_local_table_does_not_block_or_replace_for_lookup");
    }
    {
        P p;unsigned received=0;p.metadataWritebacks[a].record=record(41);
        p.restoreMetadata(a,{},false,[&](const P::Entry &e){require(e.payload==41,"lost bypass record");++received;});
        require(received==1 && p.allocationCalls==0 && p.rows.empty() &&
                p.metadataWritebacks.count(a) && p.virtualStats.writebackBypasses==1,
                "writeback lookup promoted metadata");
        check(p,"writeback_bypass_lookup_has_no_local_allocation");
    }
    {
        P p;unsigned received=0,trained=0;
        p.restoreMetadata(a,{},false,[&](const P::Entry &e){require(e.payload==27,"merged lookup lost record");++received;});
        p.restoreMetadata(a,[&]{require(p.rows.at(a).payload==27,"training lost restored history");
            p.rows.at(a).payload=28;p.rows.at(a).dirty=true;++trained;},false,{},true);
        p.serviceMetadata();p.backing.complete(record(27));
        require(received==1 && trained==1 && p.allocationCalls==1 && p.rows.at(a).payload==28,
                "merged training did not retain update semantics");
        check(p,"merged_lookup_and_training_installs_only_for_update");
    }
    {
        P p;unsigned received=0,trained=0;p.allocationBlocked=true;
        p.restoreMetadata(a,{},false,[&](const P::Entry &e){require(e.payload==21,"blocked merged lookup lost record");++received;});
        p.restoreMetadata(a,[&]{require(p.rows.at(a).payload==21,"retry lost history");++trained;},false,{},true);
        p.serviceMetadata();p.backing.complete(record(21));
        require(received==1 && trained==0 && p.metadataRetries.size()==1,
                "allocation backpressure blocked lookup or lost update");
        p.allocationBlocked=false;p.serviceMetadata();p.backing.complete(record(21));
        require(trained==1 && p.metadataRetries.empty(),"merged update retry failed");
        check(p,"merged_lookup_delivered_while_training_allocation_retries");
    }
    {
        P p;unsigned received=0;
        p.restoreMetadata(a,{},false,[&](const P::Entry &e){require(e.payload==33,"new local copy not preferred");++received;});
        p.serviceMetadata();auto *e=p.allocateMetadata(a);e->payload=33;e->dirty=true;
        p.backing.complete(record(9));
        require(received==1 && p.allocationCalls==1 && p.rows.at(a).payload==33 && p.rows.at(a).dirty,
                "old read overwrote newer local copy");
        check(p,"lookup_response_preserves_newer_local_update");
    }
    {
        P p;unsigned received=0;
        p.restoreMetadata(a,{},false,[&](const P::Entry &e){require(e.payload==45,"latest writeback not preferred");++received;});
        p.serviceMetadata();p.metadataWritebacks[a].record=record(45);p.backing.complete(record(8));
        require(received==1 && p.allocationCalls==0 && p.rows.empty(),
                "late writeback lookup allocated row");
        check(p,"lookup_response_bypasses_newer_write_without_refill");
    }
    {
        P p;p.backing.live.insert(pb);auto *e=p.allocateMetadata(b);e->payload=12;
        const auto calls=p.allocationCalls;P::FTQState state{a,false};
        p.sourceMetadataFill(p.snapshot(a.source,b.source,&state),pb);
        require(p.rows.at(b).sourceResident && p.rows.at(b).payload==12 &&
                p.allocationCalls==calls && p.metadataPending.empty(),
                "fill changed existing row other than residency");
        check(p,"fill_updates_existing_residency_without_metadata_read");
    }
    {
        P p;unsigned applied=0;
        for(unsigned i=0;i<64;++i){auto k=a;k.source+=64*i;p.restoreMetadata(k,{});}
        p.restoreMetadata(b,[&]{++applied;},false,{},true);
        auto c=b;c.source+=64;
        p.restoreMetadata(c,{},false,[](const P::Entry &){});
        require(p.virtualStats.lookupDropped==1 && !p.metadataPending.count(c),
                "speculative read stole deferred-update capacity");
        check(p,"full_pending_queue_rejects_new_lookup_and_preserves_training");
    }
    {
        P p;unsigned applied=0,received=0;p.allocationBlocked=true;
        p.restoreMetadata(a,[&]{++applied;},false,{},true);
        p.serviceMetadata();p.backing.completeMisses();
        require(p.metadataRetries.size()==1 && p.metadataPending.empty(),"missing blocked training");
        p.restoreMetadata(b,{},false,[&](const P::Entry &e){require(e.payload==24,"lost admitted lookup");++received;});
        require(p.metadataPending.count(b) && p.virtualStats.lookupDropped==0,
                "training retry blocked lookup despite free capacity");
        p.serviceMetadata();p.backing.complete(record(24));
        require(received==1 && applied==0 && p.metadataRetries.size()==1 && !p.rows.count(b),
                "lookup blocked by local allocation or training lost");
        p.allocationBlocked=false;p.serviceMetadata();
        require(applied==1 && p.metadataRetries.empty(),"training did not resume exactly once");
        check(p,"blocked_training_allows_lookup_in_free_pending_slot");
    }
    {
        P p;unsigned received=0;
        p.deferMetadataUpdate({b,[]{},true});
        for(unsigned i=0;i<63;++i){auto k=a;k.source+=64*i;p.restoreMetadata(k,{});}
        p.restoreMetadata(b,{},false,[&](const P::Entry &){++received;});
        require(p.metadataPending.size()==64 && p.metadataPending.count(b) &&
                p.virtualStats.lookupDropped==0,"last free read slot was denied");
        auto c=b;c.source+=64;
        p.restoreMetadata(c,{},false,[](const P::Entry &){});
        require(p.metadataPending.size()==64 && !p.metadataPending.count(c) &&
                p.virtualStats.lookupDropped==1 && p.metadataRetries.size()==1,
                "read limit or deferred update not preserved");
        check(p,"retry_backlog_uses_last_free_slot_but_keeps_64_key_bound");
    }
    {
        P p;unsigned received=0;
        for(unsigned i=0;i<64;++i){auto k=a;k.source+=64*i;p.restoreMetadata(k,{});}
        p.deferMetadataUpdate({b,[]{},true});
        p.restoreMetadata(a,{},false,[&](const P::Entry &){++received;});
        require(p.metadataPending.at(a).lookups.size()==1 && p.virtualStats.lookupDropped==0,
                "same-key merge rejected at full capacity");
        p.serviceMetadata();p.backing.complete(record(18));
        require(received==1,"merged lookup response missing");
        check(p,"full_queue_with_retry_still_allows_same_key_lookup_merge");
    }
  } catch(const std::exception &error) {
    std::fprintf(stderr,"FAIL: %s\n",error.what());return 1;
  }
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    pdip = (repo/"src/mem/cache/prefetch/pdip.cc").read_text()
    virtual = (repo/"src/mem/cache/prefetch/pdip_virtual.cc").read_text()
    # Stub declarations track the production interface. Function bodies below
    # are extracted unchanged; row packing/storage and transport remain stubs.
    prefix = PREFIX.replace("#include <cstdio>", "#include <cstdio>\n#include <deque>\n#include <algorithm>")
    prefix = prefix.replace("Addr trigger = 0;", "Addr trigger = 0; bool dirty=false; unsigned payload=0;")
    prefix = prefix.replace("    struct Pending {", """    struct MetadataUpdate {
        PdipMetadataKey key; std::function<void()> callback; bool allocateOnMiss=false;
    };
    struct Pending {""")
    prefix = prefix.replace("uint64_t started=0;", "uint64_t started=0, missEpoch=0;")
    prefix = prefix.replace("std::vector<std::function<void()>> callbacks;", "std::vector<MetadataUpdate> callbacks;")
    prefix = prefix.replace("unsigned reconfigurations=0;", "unsigned reconfigurations=0, negativeHits=0, lookupDropped=0, dirtyEvictions=0;")
    prefix = prefix.replace("uint64_t tick=1;", """uint64_t tick=1, metadataMissEpoch=0, metadataMissAge=0, metadataWriteVersion=0;
    uint64_t metadataRetryStart=0, metadataRetryAdds=0, metadataRetryTakes=0;
    bool allocationBlocked=false; unsigned allocationCalls=0;
    std::deque<MetadataUpdate> metadataRetries;
    std::map<PdipMetadataKey,uint64_t> metadataMisses;""")
    prefix = prefix.replace("void completeMisses() {", "void complete(PdipMetadataResult result) {")
    prefix = prefix.replace("callback({});", "callback(result);")
    prefix = prefix.replace("    }\n};\nclass Priority", "    }\n    void completeMisses() { complete({}); }\n};\nclass Priority")
    prefix = prefix.replace("return &rows[key];", """++allocationCalls; if(allocationBlocked) return nullptr;
        invalidateMetadataMiss(key); auto &e=rows[key]; e.valid=true;e.metadataKey=key;return &e;""")
    prefix = prefix.replace("void unpackMetadata(Entry &, const PdipMetadataRecord &) {}", """void unpackMetadata(Entry &e, const PdipMetadataRecord &r) { e.payload=r.getBits(18,6); }
    PdipMetadataRecord packMetadata(const Entry &e) {PdipMetadataRecord r;r.putBits(18,6,e.payload);return r;}
    void writebackMetadata(Entry &);
    void deferMetadataUpdate(MetadataUpdate);
    void deliverMetadataUpdate(MetadataUpdate,bool);
    void invalidateMetadataMiss(const PdipMetadataKey &);
    void rememberMetadataMiss(const PdipMetadataKey &,uint64_t);""")
    suffix = SUFFIX.replace("lookup={});", "lookup={}, bool allocate_on_miss=false);")
    start = pdip.index("    auto source = std::make_shared<PdipSourceAddress>();",
                       pdip.index("PriorityDirectedPrefetcher::PrefetchRequest::PrefetchRequest("))
    fragment = pdip[start:pdip.index("    if (_owner.markReqAsPrefetch)", start)]
    methods = "\nnamespace gem5::prefetch {\n" + "\n".join(
        function(virtual, "void\nPriorityDirectedPrefetcher::"+name)
        for name in ["invalidateMetadataMiss", "rememberMetadataMiss", "deferMetadataUpdate",
                     "deliverMetadataUpdate", "writebackMetadata", "sourceMetadataFill",
                     "restoreMetadata", "serviceMetadata"]) + "\n}\n"
    source = out/"repair-fixture.cc"
    source.write_text(prefix+fragment+suffix+methods+MAIN)
    command = ["/usr/bin/g++","-std=c++17","-O1","-g","-fsanitize=address,undefined",
               "-fno-omit-frame-pointer","-Isrc","-Iinclude","-Ibuild/X86","-Iext",
               str(source),"-o",str(out/"repair-fixture")]
    build = subprocess.run(command,cwd=repo,capture_output=True,text=True,timeout=120)
    (out/"build.log").write_text(build.stdout+build.stderr)
    files = ["src/mem/cache/prefetch/pdip.cc", "src/mem/cache/prefetch/pdip_virtual.cc",
             "src/mem/cache/prefetch/pdip.hh", "src/mem/cache/pdip_metadata.hh"]
    result = {"compile_command":command,"compile_exit":build.returncode,"passed":False,
              "source_sha256":{n:hashlib.sha256((repo/n).read_bytes()).hexdigest() for n in files}}
    if build.returncode == 0:
        run = subprocess.run([str(out/"repair-fixture")],cwd=repo,
                             capture_output=True,text=True,timeout=60)
        (out/"test.log").write_text(run.stdout+run.stderr)
        result.update(test_exit=run.returncode,passed=run.returncode==0,
                      cases=run.stdout.splitlines())
        (out/"cases.csv").write_text("case,passed\n"+run.stdout)
        if run.returncode == 0:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            rows=list(csv.DictReader((out/"cases.csv").open()))
            fig,ax=plt.subplots(figsize=(12,8))
            ax.barh([r["case"] for r in rows],[int(r["passed"]) for r in rows])
            ax.set_xlim(0,1.1);ax.set_xticks([0,1],["Fail","Pass"])
            ax.set_title("PDIP restore repair: production-method regressions")
            fig.tight_layout()
            for ext in ["png","pdf"]: fig.savefig(out/f"cases.{ext}",dpi=160)
            plt.close(fig)
    result["end_time"]=datetime.now(timezone.utc).isoformat()
    (out/"validation.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
