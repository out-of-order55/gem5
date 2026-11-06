#!/usr/bin/env python3
"""Exercise production backing evaluation against reserved data blocks."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from validate_pdip_metadata_record import function

PREFIX = r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdio>
#include <memory>
#include <stdexcept>
#include <vector>
#include "mem/cache/pdip_metadata.hh"
#include "mem/cache/prefetch/pdip_raw34_layout.hh"
#undef panic_if
#define panic_if(c, ...) do {if(c) throw std::runtime_error("inband invariant");} while(false)
namespace gem5 {
class BaseCache {
 public:
 struct Block { std::array<uint8_t,64> bytes{}; uint8_t *data=bytes.data(); };
 unsigned blkSize=64, metadataRecordBytes=10, metadataAssoc=16;
 bool metadataRaw34Targets=false;
 std::array<Block,640> blocks;
 std::vector<Block*> metadataBlocks;
 struct MetadataRequest {PdipMetadataKey key; PdipMetadataResult write;};
 struct Tx {std::vector<unsigned> writeLines;};
 std::unique_ptr<Tx> metadataTransaction=std::make_unique<Tx>();
 struct {unsigned reads=0,writes=0,hits=0,misses=0,evictions=0;} metadataStats;
 BaseCache() {for(auto &b:blocks) metadataBlocks.push_back(&b);}
 unsigned pdipMetadataRecordCapacity(unsigned bytes) const {
  return bytes/metadataRecordBytes/metadataAssoc*metadataAssoc;
 }
 void tracePdipMetadata(const char*,const PdipMetadataKey*,bool,bool,PdipMetadataResult) {}
 PdipMetadataRecord readPdipMetadataRecord(unsigned) const;
 void writePdipMetadataRecord(unsigned,const PdipMetadataRecord&);
 PdipMetadataResult evaluatePdipMetadata(const MetadataRequest&);
};
'''

MAIN = r'''
}
int main() {
 using namespace gem5;
 for(uint64_t a:{0ULL,0x7fffffffffc0ULL,0xffff800000000000ULL,0xffffffff81a00000ULL}) {
  assert(pdipCanonical48(a));
  auto t=pdipLocalFullTag(a,32);
  assert(t<(1ULL<<37));
  assert(pdipLocalSource(t,(a>>6)%32,32)==a);
  for(unsigned sets:{8U,25U,32U,64U,128U,256U,512U,819U}) {
   assert(pdipEncodedSet(a,sets)<sets);
   assert(pdipEncodedTag(a,sets)<1024);
   auto line=a>>6;
   assert((line/sets)*sets+pdipEncodedSet(a,sets)==line);
  }
 }
 for(uint64_t a:{0x0000800000000000ULL,0xffff7fffffffffc0ULL,
                 0x1234000000400000ULL,0x8000000000400000ULL,
                 0x1357005100fc0ULL}) {
  assert(!pdipCanonical48(a));
  // Truncating these addresses would alias a different canonical trigger.
  assert(pdipLocalSource(pdipLocalFullTag(a,32),(a>>6)%32,32)!=a);
 }
 for(unsigned ways:{4U,8U,16U,32U}) {
  BaseCache c;c.metadataAssoc=ways;
  unsigned sets=c.pdipMetadataRecordCapacity(40960)/ways;
  auto req=[&](unsigned n,PdipMetadataResult r={}) {
   return c.evaluatePdipMetadata({{uint64_t(n)*sets*64,0,0,false},r});
  };
  PdipMetadataRecord r;r.targetCount(1);r.putBits(12,6,2);r.putBits(18,2,1);
  assert(!req(0));
  // Fill every way; after a full NRU round, overwrite way zero.
  for(unsigned i=0;i<ways;++i) req(i,r);
  for(unsigned i=0;i<ways;++i) assert(req(i));
  req(ways,r);assert(!req(0));assert(req(ways));
  for(unsigned i=1;i<ways;++i) assert(req(i));
  // Lookup aliases intentionally use only data-array short tags.
  assert(req(ways+1024));
  PdipMetadataRecord empty;
  req(ways,empty);assert(!req(ways));
  // An absent empty write must not evict a live row.
  auto ev=c.metadataStats.evictions;req(ways+1,empty);
  assert(c.metadataStats.evictions==ev);
  // Incoming local tag may differ; backing must regenerate it.
  r.putBits(2,10,999);req(37,r);
  assert(req(37)->getBits(2,10)==37);
  assert(c.metadataStats.reads==c.metadataStats.hits+c.metadataStats.misses);
  for(auto line:c.metadataTransaction->writeLines) assert(line<640);
 }
 puts("PASS canonical full-tag roundtrip; variable geometry; NRU; short-tag alias; empty invalidation; reindex");
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    repo = Path(__file__).resolve().parents[4]
    a.out.mkdir(parents=True, exist_ok=False)
    path = repo/'src/mem/cache/pdip_metadata.cc'
    source = path.read_text()
    methods = '\n'.join(function(source, sig) for sig in (
        'PdipMetadataResult\nBaseCache::evaluatePdipMetadata',
        'PdipMetadataRecord\nBaseCache::readPdipMetadataRecord',
        'void\nBaseCache::writePdipMetadataRecord'))
    fixture = a.out/'fixture.cc'
    fixture.write_text(PREFIX+methods+MAIN)
    exe = a.out/'fixture'
    cmd = ['g++','-std=c++17','-O1','-fsanitize=address,undefined',
           '-static-libasan','-static-libubsan','-fno-pie','-no-pie',
           '-Isrc','-Iinclude','-Ibuild/X86','-Iext',str(fixture),'-o',str(exe)]
    build = subprocess.run(cmd, cwd=repo, capture_output=True, text=True)
    (a.out/'build.log').write_text(build.stdout+build.stderr)
    if build.returncode:
        raise RuntimeError('fixture build failed; see build.log')
    run = subprocess.run([str(exe.resolve())], capture_output=True, text=True, timeout=60)
    (a.out/'test.log').write_text(run.stdout+run.stderr)
    result = dict(passed=run.returncode==0, production_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  exit_code=run.returncode, output=run.stdout)
    (a.out/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    raise SystemExit(run.returncode)


if __name__=='__main__': main()
