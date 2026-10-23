#!/usr/bin/env python3
"""Audit PDIP fill identity and restore admission with extracted production code.

The request constructor's extension-building fragment and the complete fill,
restore and service methods are copied verbatim. Cache, requests, row storage,
clock and L2 transport are bounded stubs. This diagnoses routing/admission;
it is not a gem5 timing or benchmark-performance test.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

from validate_pdip_metadata_record import function


PREFIX = r'''
#include <cstdio>
#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <vector>
#include "mem/cache/pdip_metadata.hh"
#undef panic_if
#define panic_if(condition, ...) do { if (condition) \
    throw std::runtime_error("production panic"); } while (false)
namespace gem5::prefetch {
struct FakeRequest {
    std::shared_ptr<PdipSourceAddress> snapshot;
    bool isSecure() const { return false; }
    template<class T> std::shared_ptr<T> getExtension() { return snapshot; }
    void setExtension(std::shared_ptr<PdipSourceAddress> value) { snapshot=value; }
};
using RequestPtr = std::shared_ptr<FakeRequest>;
struct FakeCache {
    std::set<Addr> live;
    std::vector<PdipMetadataCallback> completions;
    unsigned reads = 0;
    bool inCache(Addr line, bool) { return live.count(line); }
    bool pdipMetadataAccess(PdipMetadataKey, PdipMetadataResult record,
                            PdipMetadataCallback callback) {
        if (!record) ++reads;
        completions.push_back(std::move(callback));
        return true;
    }
    bool pdipMetadataIdle() { return completions.empty(); }
    bool resizePdipMetadata(unsigned) { return true; }
    void completeMisses() {
        auto ready = std::move(completions);
        completions.clear();
        for (auto &callback : ready) callback({});
    }
};
class PriorityDirectedPrefetcher {
  public:
    struct Entry {
        bool valid = false, sourceResident = false, fillRestored = false;
        Addr trigger = 0;
        PdipMetadataKey metadataKey;
    };
    struct FTQState { PdipMetadataKey metadataKey; bool metadataDirect=false; };
    struct Pending {
        uint64_t started=0;
        bool fill=false, submitted=false;
        std::vector<std::function<void()>> callbacks;
        std::vector<std::function<void(const Entry &)>> lookups;
    };
    struct Write { PdipMetadataRecord record; unsigned version=0; bool submitted=false; };
    struct Counters {
        unsigned fillMissingAddress=0, fillRequests=0, pausedOperations=0;
        unsigned writebackBypasses=0, requestFull=0, merged=0, writes=0;
        unsigned restores=0, restoreMisses=0, restoreTicks=0;
        unsigned directResponses=0, directHits=0, directMisses=0;
        unsigned reconfigurations=0;
    } virtualStats;
    bool sourceVirtualization=true, metadataEnabled=true;
    bool metadataReconfiguring=false, metadataReplay=false;
    unsigned activeBackingSize=40960, pendingBackingSize=40960, scheduled=0;
    uint64_t tick=1;
    FakeCache backing;
    FakeCache *cache=&backing, *fecCache=&backing;
    std::map<PdipMetadataKey, Entry> rows;
    std::map<PdipMetadataKey, Addr> metadataResidencies;
    std::map<PdipMetadataKey, Pending> metadataPending;
    std::map<PdipMetadataKey, Write> metadataWritebacks;
    std::map<unsigned, std::weak_ptr<bool>> metadataLookupSquashes;
    std::vector<int> pfq, translationq;
    std::vector<std::vector<Entry>> table;
    Addr blockAddress(Addr a) const { return a & ~Addr(63); }
    uint64_t curTick() const { return tick; }
    void scheduleMetadata() { ++scheduled; }
    Entry *findMetadata(const PdipMetadataKey &key) {
        auto it=rows.find(key); return it==rows.end() ? nullptr : &it->second;
    }
    Entry *allocateMetadata(const PdipMetadataKey &key) { return &rows[key]; }
    void unpackMetadata(Entry &, const PdipMetadataRecord &) {}
    FTQState *findFTQByNum(unsigned, unsigned) { return nullptr; }
    PdipMetadataKey metadataKey(Addr source, unsigned) {
        return {blockAddress(source), 0x1000, 3, false};
    }
    RequestPtr snapshot(Addr _trigger, Addr addr, const FTQState *source_state) {
        auto &_owner=*this;
        unsigned ftn=1, tid=3;
        auto req=std::make_shared<FakeRequest>();
        (void)addr;
'''

SUFFIX = r'''
        return req;
    }
    void sourceMetadataFill(const RequestPtr &, Addr);
    void restoreMetadata(const PdipMetadataKey &, std::function<void()>,
        bool fill=false, std::function<void(const Entry &)> lookup={});
    void serviceMetadata();
};
}
'''

MAIN = r'''
using P = gem5::prefetch::PriorityDirectedPrefetcher;
using Key = gem5::PdipMetadataKey;
void require(bool value, const char *message) {
    if (!value) throw std::runtime_error(message);
}
void result(const char *name) { std::printf("%s,1\n", name); }
int main() {
  try {
    const Key a{0x4000,0x1000,3,false}, b{0x8000,0x1000,3,false};
    const gem5::Addr pb=0x18000, pc=0x1c000;
    {
        P p; p.backing.live.insert(pb);
        P::FTQState state{a,true};
        auto req=p.snapshot(a.source,b.source,&state);
        require(req->snapshot->key==a && req->snapshot->directLookup,
                "constructor fragment did not preserve trigger identity");
        p.sourceMetadataFill(req,pb);
        require(p.metadataResidencies.count(a)==1 &&
                p.metadataResidencies.at(a)==pb &&
                !p.metadataResidencies.count(b), "expected A-to-pB mapping");
        require(p.metadataPending.count(a)==1 && !p.metadataPending.count(b),
                "expected restore for A instead of B");
        result("target_B_fill_registers_and_restores_A");
    }
    {
        P p; p.backing.live.insert(pb); p.rows[a]=P::Entry{};
        p.sourceMetadataFill(p.snapshot(a.source,b.source,nullptr),pb);
        require(p.rows.at(a).sourceResident && !p.rows.count(b),
                "existing A was not falsely marked resident");
        result("fallback_snapshot_falsely_protects_existing_A");
    }
    {
        P p; p.backing.live.insert(pb); p.backing.live.insert(pc);
        P::FTQState state{a,false};
        p.sourceMetadataFill(p.snapshot(a.source,b.source,&state),pb);
        p.sourceMetadataFill(p.snapshot(a.source,0xc000,&state),pc);
        require(p.metadataResidencies.at(a)==pc &&
                p.metadataResidencies.size()==1,"latest target did not overwrite residency");
        result("second_target_C_overwrites_A_residency");
    }
    {
        P p; p.backing.live.insert(pb);
        auto req=std::make_shared<gem5::prefetch::FakeRequest>();
        req->snapshot=std::make_shared<gem5::PdipSourceAddress>();
        req->snapshot->key=b; // Actual-line identity control, as CPU/FDIP do.
        p.sourceMetadataFill(req,pb);
        require(p.metadataResidencies.at(b)==pb && p.metadataPending.count(b),
                "actual-line identity control failed");
        result("actual_B_identity_registers_and_restores_B");
    }
    {
        P p; p.backing.live.insert(pb);
        auto req=std::make_shared<gem5::prefetch::FakeRequest>();
        p.sourceMetadataFill(req,pb);
        require(p.virtualStats.fillMissingAddress==1 && p.metadataPending.empty(),
                "missing snapshot control failed");
        result("missing_snapshot_is_ignored");
    }
    {
        P p; unsigned trained=0;
        for (unsigned i=0;i<64;++i) {
            auto key=a; key.source+=64*i;
            p.restoreMetadata(key,{});
        }
        auto key=b; key.source+=0x100000;
        p.restoreMetadata(key,[&]{++trained;});
        require(p.virtualStats.requestFull==1 && !p.metadataPending.count(key),
                "new-key training not rejected at 64 keys");
        p.serviceMetadata(); p.backing.completeMisses();
        require(trained==0 && p.metadataPending.empty(),"dropped training retried");
        result("full_key_queue_drops_training_without_retry");
    }
    {
        P p; unsigned lookups=0, trained=0;
        for (unsigned i=0;i<64;++i)
            p.restoreMetadata(a,{},false,[&](const P::Entry &){++lookups;});
        p.restoreMetadata(a,[&]{++trained;});
        require(p.virtualStats.requestFull==1 &&
                p.metadataPending.at(a).callbacks.empty(),
                "same-key training not rejected by lookup callbacks");
        p.serviceMetadata(); p.backing.completeMisses();
        require(trained==0 && lookups==0 && p.virtualStats.directMisses==64,
                "unexpected callback after read miss");
        result("64_lookup_waiters_drop_same_key_training");
    }
    {
        P p; unsigned trained=0;
        p.restoreMetadata(a,[&]{++trained;});
        p.serviceMetadata(); p.backing.completeMisses();
        require(trained==1 && p.virtualStats.restoreMisses==1,
                "admitted training callback lost on L2 miss");
        result("admitted_training_runs_even_on_L2_miss");
    }
    {
        P p;
        for (unsigned i=0;i<2;++i) {
            p.restoreMetadata(a,{});
            p.serviceMetadata(); p.backing.completeMisses();
        }
        require(p.backing.reads==2 && p.virtualStats.restoreMisses==2,
                "negative result unexpectedly cached");
        result("repeated_negative_key_issues_another_L2_read");
    }
  } catch (const std::exception &error) {
    std::fprintf(stderr,"FAIL: %s\n",error.what()); return 1;
  }
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path,
                        default=Path(__file__).resolve().parents[4])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cxx", default="/usr/bin/g++")
    parser.add_argument("--reference", type=Path, required=True,
                        help="Completed measurement root with frozen source hashes")
    args = parser.parse_args()
    repo, out = args.repo.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    files = ["src/mem/cache/prefetch/pdip.cc",
             "src/mem/cache/prefetch/pdip_virtual.cc", "src/mem/cache/pdip_metadata.hh"]
    hashes = {name: hashlib.sha256((repo/name).read_bytes()).hexdigest() for name in files}
    frozen = json.loads((args.reference / "source-evidence/source-sha256.json").read_text())
    if any(hashes[name] != frozen[name] for name in files):
        raise ValueError("production sources differ from measured binary snapshot")
    pdip, virtual = ((repo/name).read_text() for name in files[:2])
    constructor = pdip[pdip.index("PriorityDirectedPrefetcher::PrefetchRequest::PrefetchRequest("):]
    start = constructor.index("    auto source = std::make_shared<PdipSourceAddress>();")
    end = constructor.index("    if (_owner.markReqAsPrefetch)", start)
    fragment = constructor[start:end]
    methods = "\nnamespace gem5::prefetch {\n" + "\n".join(
        function(virtual, "void\nPriorityDirectedPrefetcher::" + name)
        for name in ["sourceMetadataFill", "restoreMetadata", "serviceMetadata"]) + "\n}\n"
    source = out / "fill-identity-fixture.cc"
    source.write_text(PREFIX + fragment + SUFFIX + methods + MAIN)
    command = [args.cxx,"-std=c++17","-O1","-g","-fsanitize=address,undefined",
               "-fno-omit-frame-pointer","-Isrc","-Iinclude","-Ibuild/X86","-Iext",
               str(source),"-o",str(out/"fill-identity-fixture")]
    build = subprocess.run(command,cwd=repo,capture_output=True,text=True,timeout=120)
    (out/"build.log").write_text(build.stdout+build.stderr)
    validation = {"source_sha256":hashes,"matches_measured_sources":True,
                  "constructor_fragment":fragment,"compile_command":command,
                  "compile_exit":build.returncode,"passed":False,
                  "scope":"identity and admission, not timing or IPC"}
    if build.returncode == 0:
        run = subprocess.run([str(out/"fill-identity-fixture")],cwd=repo,
                             capture_output=True,text=True,timeout=60)
        (out/"test.log").write_text(run.stdout+run.stderr)
        validation.update(test_exit=run.returncode,passed=run.returncode==0,
                          checks=run.stdout.splitlines())
        (out/"cases.csv").write_text("case,confirmed\n"+run.stdout)
        if run.returncode == 0:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            with (out/"cases.csv").open() as handle:
                rows=list(csv.DictReader(handle))
            fig,ax=plt.subplots(figsize=(11,5))
            ax.barh([r["case"] for r in rows],[int(r["confirmed"]) for r in rows])
            ax.set_xlim(0,1.1)
            ax.set_xticks([0,1], ["Unconfirmed","Confirmed"])
            ax.set_title("Production-code fixture: defect reproduction and controls")
            fig.tight_layout()
            for suffix in ["png","pdf"]:
                fig.savefig(out/f"cases.{suffix}",dpi=160)
            plt.close(fig)
    validation["end_time"]=datetime.now(timezone.utc).isoformat()
    (out/"validation.json").write_text(json.dumps(validation,indent=2)+"\n")
    print(json.dumps(validation,indent=2))
    return 0 if validation["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
