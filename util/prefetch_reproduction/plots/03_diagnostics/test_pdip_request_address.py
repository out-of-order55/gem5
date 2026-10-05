#!/usr/bin/env python3
"""Regression checks for PDIP's physical/virtual request boundary."""

from pathlib import Path
import ast
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]


class PdipRequestAddressTest(unittest.TestCase):
    def test_production_request_and_packet_addresses_in_fast_mode(self):
        source = (ROOT / "src/mem/cache/prefetch/pdip.cc").read_text()
        methods = source[source.index(
            "PriorityDirectedPrefetcher::PrefetchRequest::PrefetchRequest("):
            source.index("void\nPriorityDirectedPrefetcher::PrefetchRequest::startTranslation()")]
        target = source[source.index("        const Addr training_target ="):
                        source.index("        const bool trained = train(table_training_key")]
        harness = r'''
#include <memory>
#include <stdexcept>
#include "mem/request.hh"
#include "mem/packet.hh"
using namespace gem5;
namespace gem5::Gem5Internal { __thread Tick *_curTickPtr; }
namespace gem5 {
 void Packet::print(std::ostream &, int, const std::string &) const {}
}
// Allocation and CPU scheduling do not affect the address construction.
// Use the real Request and Packet constructors, with an allocation-free wrapper.
class TestPacket : public gem5::Packet {
 public:
 TestPacket(const RequestPtr &r, MemCmd cmd) : gem5::Packet(r, cmd) {}
 void allocate() {}
};
#undef panic_if
#define panic_if(cond, ...) do { if (cond) throw std::runtime_error("panic"); } while (0)
struct Context { ContextID id; ContextID contextId() const { return id; } };
struct CPU {
 Context contexts[2] = {{3}, {7}};
 Context *getContext(ThreadID tid) { return &contexts[tid]; }
};
namespace o3 { using FTSeqNum = uint64_t; }
class PriorityDirectedPrefetcher {
 public:
 bool sourceRelativeTargetEncoding = false, markReqAsPrefetch = true;
 unsigned blkSize = 64;
 RequestorID requestorId = 17;
 CPU *cpu;
 struct Correlation { Addr trigger, target; };
 struct PrefetchRequest {
  using Packet = TestPacket;
  PriorityDirectedPrefetcher &owner;
  Addr addr;
  Correlation correlation;
  ThreadID tid;
  o3::FTSeqNum ftn;
  uint8_t targetOffset;
  bool btbMissTrigger;
  uint64_t windowToken;
  RequestPtr req;
  Packet *pkt = nullptr;
  PrefetchRequest(PriorityDirectedPrefetcher &, Addr, Addr, Addr, ThreadID,
                  o3::FTSeqNum, uint8_t, bool, uint64_t);
  void createPkt();
  ~PrefetchRequest() { delete pkt; }
 };
};
void require(bool value) { if (!value) throw std::runtime_error("check failed"); }
Addr blockAddress(Addr a) { return a & ~Addr(63); }
Addr trainingTarget(bool sourceRelativeTargetEncoding, Addr va, Addr pa) {
 struct { Addr pc, address; } miss{va, pa};
'''
        main = r'''
int main() {
 Tick tick = 0; Gem5Internal::_curTickPtr = &tick;
 // Reproduce the old fast-mode failure using the actual gem5 constructors.
 auto old = std::make_shared<Request>(0x12345000, 64, Request::INST_FETCH,
                                     17, 0x12345000, 3);
 gem5::Packet invalid(old, MemCmd::HardPFReq);
 require(!old->hasPaddr() && invalid.getAddr() == 0);
 CPU cpu; PriorityDirectedPrefetcher p; p.cpu = &cpu;
 for (ThreadID tid = 0; tid < 2; ++tid) {
  for (Addr pa : {Addr(0), Addr(0x12345000), Addr(0x12345040)}) {
   PriorityDirectedPrefetcher::PrefetchRequest r(p, pa, 0x8000, pa, tid, 1, 0, false, 0);
   require(r.req->hasPaddr() && r.req->getPaddr() == pa);
   require(!r.req->hasVaddr());
   require(r.req->isInstFetch() && r.req->isPrefetch());
   require(r.req->requestorId() == p.requestorId);
   require(r.req->contextId() == cpu.contexts[tid].id);
   r.createPkt(); require(r.pkt->getAddr() == pa);
  }
 }
 p.sourceRelativeTargetEncoding = true;
 PriorityDirectedPrefetcher::PrefetchRequest r(p, 0xdeadb000, 0x8000, 0xdeadb000, 0, 1, 0, false, 0);
 require(r.req->hasVaddr() && r.req->getVaddr() == 0xdeadb000);
 require(!r.req->hasPaddr());
 bool rejected = false;
 try { r.createPkt(); } catch (const std::runtime_error &) { rejected = true; }
 require(rejected && r.pkt == nullptr);
 r.req->setPaddr(0x12345000); r.createPkt();
 require(r.pkt->getAddr() == 0x12345000 && r.pkt->getAddr() != r.addr);
 require(trainingTarget(false, 0xdeadb000, 0x12345009) == 0x12345000);
 require(trainingTarget(true, 0xdeadb000, 0x12345009) == 0xdeadb000);
}
'''
        cpp_text = harness + target + "return training_target;\n}\n" + methods + main
        compiler = shutil.which("g++")
        self.assertIsNotNone(compiler)
        with tempfile.TemporaryDirectory() as d:
            cpp, binary = Path(d) / "address.cc", Path(d) / "address"
            cpp.write_text(cpp_text)
            built = subprocess.run(
                [compiler, "-std=c++17", "-O2", "-DNDEBUG", "-I" + str(ROOT / "src"),
                 "-I" + str(ROOT / "build/X86"), "-I" + str(ROOT / "ext"),
                 str(cpp), "-o", str(binary)],
                capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_default_t0_and_explicit_legacy_forwarding(self):
        paths = ("gem5-configs/util/arguments.py",
                 "util/prefetch_reproduction/run_prefetchers.py")
        for path in paths:
            tree = ast.parse((ROOT / path).read_text())
            calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                     and any(isinstance(a, ast.Constant) and a.value == "--pdip-key-mode"
                             for a in n.args)]
            self.assertEqual(len(calls), 1)
            defaults = [k.value.value for k in calls[0].keywords if k.arg == "default"]
            self.assertEqual(defaults, ["unified-trigger"])
        runner = (ROOT / paths[1]).read_text()
        self.assertIn('pdip_options = (*pdip_options, "--pdip-key-mode", args.pdip_key_mode)', runner)
        self.assertNotIn('if args.pdip_key_mode != "baseline":', runner)
        tree = ast.parse((ROOT / "src/mem/cache/prefetch/Prefetcher.py").read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef)
                   and n.name == "PriorityDirectedPrefetcher")
        param = next(n for n in cls.body if isinstance(n, ast.Assign)
                     and any(isinstance(t, ast.Name) and t.id == "pdip_key_mode"
                             for t in n.targets))
        self.assertEqual(param.value.args[0].value, "unified-trigger")
        tree = ast.parse((ROOT / "gem5-configs/util/cache_configs.py").read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef)
                   and n.name == "GNRCacheHierarchy")
        init = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
                    and n.name == "__init__")
        defaults = dict(zip((a.arg for a in init.args.args[-len(init.args.defaults):]),
                            init.args.defaults))
        self.assertEqual(defaults["pdip_key_mode"].value, "unified-trigger")


if __name__ == "__main__":
    unittest.main()
