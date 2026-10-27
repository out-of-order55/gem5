#!/usr/bin/env python3
"""Bounded ASan/UBSan checks of production signed delta34 codec/backing methods.

Extracts the current methods verbatim. The backing fixture completes event
callbacks synchronously; it checks records, short tags and NRU, not timing.
Full-system smoke separately exercises the actual event and translation path.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

import validate_pdip_metadata_record as fixture


EXTRA = r'''
    struct StatGroup {
        uint64_t reads=0,writes=0,hits=0,misses=0,evictions=0;
        uint64_t normalPriorityWaits=0,bytes=0;
    } metadataStats;
    struct MetadataRequest {
        PdipMetadataKey key;
        PdipMetadataResult write;
        PdipMetadataCallback callback;
    };
    struct FixtureEvent {
        std::function<void()> callback;
        FixtureEvent() = default;
        FixtureEvent(std::function<void()> f, std::string, bool):callback(f){}
        bool scheduled()const{return true;}
    } metadataEvent;
    using FixtureEventWrapper = FixtureEvent;
    std::deque<MetadataRequest> metadataRequests;
    bool metadataRaw34Targets=true, sequentialAccess=false;
    unsigned metadataInflight=0,lookupLatency=3,dataLatency=4,responseLatency=2;
    uint64_t metadataNormalUntil=0,metadataAge=0;
    std::vector<PdipMetadataKey> metadataKeys;
    std::vector<bool> metadataValid;
    std::vector<uint64_t> metadataAges;
    unsigned pdipMetadataRecordCapacity(unsigned bytes)const
    {return (bytes / metadataRecordBytes / 16)*16;}
    bool isBlocked()const{return false;}
    std::string name()const{return "fixture";}
    template<class T> uint64_t clockEdge(T cycles)const{return uint64_t(cycles);}
    void schedule(FixtureEvent &,uint64_t){}
    void schedule(FixtureEvent *event,uint64_t)
    {event->callback();delete event;}
    void servicePdipMetadata();
'''

MAIN = r'''
using namespace gem5;
using namespace gem5::prefetch;
using Prefetcher = PriorityDirectedPrefetcher;
void require(bool value,const char *message)
{if(!value)throw std::runtime_error(message);}
int main(){try{
    BaseCache cache;
    cache.metadataRecordBytes=11;
    Prefetcher p;
    p.sourceRelativeTargetEncoding=false;
    p.targetEncodingConfidenceBits=0;
    unsigned crossings=0,rejected=0;
    std::array<uint8_t,44*1024> expected{};
    for(unsigned slot=0;slot<4096;++slot){
        Prefetcher::Entry row,decoded;
        row.valid=true;row.tag=slot&1023;row.nru=slot&1;
        for(unsigned i=0;i<slot%3;++i)
            row.targets.push_back({i==0?uint64_t(1):(uint64_t(0)-(uint64_t(1)<<33)),
                                   uint64_t((slot+i)&15),0});
        const auto record=p.packMetadata(row);
        cache.writePdipMetadataRecord(slot,record);
        std::copy(record.bytes.begin(),record.bytes.end(),expected.begin()+slot*11);
        const auto actual=cache.readPdipMetadataRecord(slot);
        require(actual.bytes==record.bytes,"raw record storage mismatch");
        p.unpackMetadata(decoded,actual);
        require(decoded.valid && decoded.tag==row.tag && decoded.nru==row.nru &&
                decoded.targets.size()==row.targets.size(),"raw header changed");
        for(unsigned i=0;i<row.targets.size();++i)
            require(decoded.targets[i].address==row.targets[i].address &&
                    decoded.targets[i].mask==row.targets[i].mask &&
                    decoded.targets[i].confidence==0,"raw target changed");
        crossings+=(slot*11)%64>53;
    }
    for(unsigned byte=0;byte<expected.size();++byte)
        require(cache.blocks[byte/64].data[byte%64]==expected[byte],
                "neighbor record damaged");
    for(uint64_t address:{uint64_t(1)<<33,uint64_t(0),
            uint64_t(0x7f16314a58c0ULL),uint64_t(0)-(uint64_t(1)<<33)-1}){
        Prefetcher::Entry row;row.targets.push_back({address,0,0});
        bool caught=false;try{p.packMetadata(row);}catch(const std::runtime_error&){caught=true;}
        require(caught,"invalid signed displacement accepted or truncated");++rejected;
    }
    // Production variable-payload codec: sign extension across all legal
    // widths, plus common-width resizing and masks/confidence preservation.
    unsigned signed_roundtrips=0;
    p.sourceRelativeTargetEncoding=true;
    p.targetEncodingConfidenceBits=2;
    for(unsigned width=2;width<=54;++width){
        const uint64_t bound=uint64_t(1)<<(width-1);
        for(uint64_t code:{bound-1,uint64_t(0)-bound}){
            Prefetcher::Entry row,decoded;
            row.targetEncodingBits=width;row.targets.push_back({code,13,3});
            p.unpackMetadata(decoded,p.packMetadata(row));
            require(decoded.targets.size()==1 && decoded.targets[0].address==code &&
                    decoded.targets[0].mask==13 && decoded.targets[0].confidence==3,
                    "signed variable payload lost sign/mask/confidence");
            ++signed_roundtrips;
        }
    }
    for(unsigned width=1;width<=54;++width){
        Prefetcher::Entry row,decoded;
        row.targetEncodingBits=width;row.targets.push_back({~uint64_t(0),5,2});
        p.unpackMetadata(decoded,p.packMetadata(row));
        require(decoded.targets[0].address==~uint64_t(0),"width change lost negative sign");
        ++signed_roundtrips;
    }
    p.sourceRelativeTargetEncoding=false;
    p.targetEncodingConfidenceBits=0;
    // Check the actual backing service: all 4096 slots are searchable,
    // address identity is exactly the baseline set9/tag10, with in-row NRU.
    for(auto &block:cache.blocks)std::fill(std::begin(block.data),std::end(block.data),0);
    auto access=[&](PdipMetadataKey key,PdipMetadataResult write){
        PdipMetadataResult result;bool completed=false;
        cache.metadataRequests.push_back({key,write,[&](auto r){result=r;completed=true;}});
        cache.servicePdipMetadata();require(completed,"callback missing");return result;
    };
    for(unsigned set=0;set<512;++set){
        for(unsigned way=0;way<8;++way){
            const uint64_t source=(uint64_t(way)<<15)|(set<<6);
            Prefetcher::Entry row;row.tag=way;row.targets.push_back({source+1,way,0});
            access({source,0,0,false},p.packMetadata(row));
        }
    }
    for(unsigned set=0;set<512;++set)
        for(unsigned way=0;way<8;++way){
            const uint64_t source=(uint64_t(way)<<15)|(set<<6);
            auto result=access({source,0,0,false},{});
            require(bool(result),"one of 4096 backing slots was lost");
            Prefetcher::Entry row;p.unpackMetadata(row,*result);
            require(row.targets[0].address==source+1,"backing target mismatched");
        }
    require(cache.metadataKeys.empty() && cache.metadataAges.empty() &&
            cache.metadataValid.empty(),"free external directory was used");
    require(cache.metadataStats.reads==4096 && cache.metadataStats.hits==4096 &&
            cache.metadataStats.writes==4096 && cache.metadataStats.evictions==0,
            "4096 row closure failed");
    const uint64_t alias=uint64_t(1)<<40;
    require(bool(access({alias,77,2,false},{})),"short tag alias unexpectedly rejected");
    Prefetcher::Entry extra;extra.tag=8;extra.targets.push_back({0x40000,3,0});
    access({uint64_t(8)<<15,0,0,false},p.packMetadata(extra));
    require(!access({0,0,0,false},{}),"NRU did not evict first way");
    require(bool(access({uint64_t(1)<<15,0,0,false},{})),"NRU damaged another way");
    require(cache.metadataStats.evictions==1,"NRU eviction not counted");
    require(cache.metadataStats.bytes==11*(cache.metadataStats.reads+cache.metadataStats.writes),
            "metadata transport byte closure failed");
    std::printf("PASS slots=4096 record_bits=88 record_bytes=11 table_bytes=45056 "
                "crossings=%u rejected=%u service_slots=4096 nru_evictions=1 "
                "extra_directory_entries=0 signed_payload_roundtrips=%u\n",crossings,rejected,signed_roundtrips);
}catch(const std::exception &error){std::fprintf(stderr,"FAIL %s\n",error.what());return 1;}}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    paths = [repo/'src/mem/cache/prefetch/pdip_virtual.cc',
             repo/'src/mem/cache/pdip_metadata.cc',
             repo/'src/mem/cache/prefetch/pdip_raw34_layout.hh',
             repo/'src/mem/cache/pdip_metadata.hh']
    virtual, cache = (p.read_text() for p in paths[:2])
    prefix = fixture.PREFIX.replace('#include <algorithm>',
        '#include <algorithm>\n#include <deque>\n#include <string>')
    prefix = prefix.replace('namespace gem5 {',
        'namespace gem5 { inline uint64_t fixtureCurTick(){return 100;}')
    prefix = prefix.replace('std::array<Block, 640>', 'std::array<Block, 704>')
    prefix = prefix.replace('    PdipMetadataRecord readPdipMetadataRecord',
        EXTRA+'\n    PdipMetadataRecord readPdipMetadataRecord')
    methods = '\nnamespace gem5::prefetch {\n'
    for sig in ['PdipMetadataRecord\nPriorityDirectedPrefetcher::packMetadata',
                'void\nPriorityDirectedPrefetcher::unpackMetadata']:
        methods += fixture.function(virtual, sig)+'\n'
    methods += '}\nnamespace gem5 {\n'
    for sig in ['PdipMetadataRecord\nBaseCache::readPdipMetadataRecord',
                'void\nBaseCache::writePdipMetadataRecord',
                'void\nBaseCache::servicePdipMetadata']:
        body = fixture.function(cache, sig)
        body = body.replace('new EventFunctionWrapper', 'new FixtureEventWrapper')
        body = body.replace('curTick()', 'fixtureCurTick()')
        methods += body+'\n'
    source = out/'fixture.cc'
    source.write_text(prefix+methods+'}\n'+MAIN)
    command = ['g++','-std=c++17','-O1','-g','-fsanitize=address,undefined',
               '-static-libasan','-static-libubsan','-fno-pie','-no-pie',
               '-fno-omit-frame-pointer','-Isrc','-Iinclude','-Ibuild/X86',
               '-Iext',str(source),'-o',str(out/'fixture')]
    build = subprocess.run(command,cwd=repo,capture_output=True,text=True)
    (out/'build.log').write_text(build.stdout+build.stderr)
    result = dict(compile_exit=build.returncode,passed=False,
        source_sha256={str(p.relative_to(repo)):hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in paths})
    if build.returncode==0:
        run = subprocess.run([str(out/'fixture')],cwd=repo,capture_output=True,
                             text=True,timeout=60)
        (out/'test.log').write_text(run.stdout+run.stderr)
        result.update(test_exit=run.returncode,output=run.stdout,passed=run.returncode==0)
    (out/'validation.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))
    return 0 if result['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
