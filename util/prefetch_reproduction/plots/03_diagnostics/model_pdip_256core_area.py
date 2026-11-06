#!/usr/bin/env python3
"""Estimate 22nm core+cache+prefetch-table area, not placed die area."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

REPO = Path(__file__).resolve().parents[4]


def setparam(node, key, value):
    matches = node.findall(f"param[@name='{key}']")
    if not matches:
        matches = [ET.SubElement(node,'param',name=key)]
    for p in matches:
        p.set('value', str(value))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--config',type=Path,required=True)
    p.add_argument('--mcpat',type=Path,required=True)
    p.add_argument('--array-model',type=Path,required=True)
    p.add_argument('--cores',type=int,default=256)
    p.add_argument('--llc-mib',type=int,default=256)
    p.add_argument('--llc-banks',type=int,default=256)
    p.add_argument('--score-input',type=Path,
                   help='Optional accepted historical comparison.csv; scores are illustrative only')
    a = p.parse_args()
    root = a.out.resolve();root.mkdir(parents=True,exist_ok=False)
    b = json.loads(a.config.read_text())['board']
    c = b['processor']['cores'][1]['core'];h=b['cache_hierarchy']
    hz = 1e12/b['clk_domain']['clock'][0];mhz=hz/1e6
    text = (REPO/'ext/mcpat/regression/test-0/power_region0.xml').read_text()
    text = re.sub(r'"(?=[A-Za-z_][\w]*=)', '" ', text)
    tree = ET.fromstring(text);sysnode=tree.find('component')
    core = deepcopy(sysnode.find("component[@type='Core']"))
    cache = deepcopy(sysnode.find("component[@name='L2 Cache']"))
    for n in list(sysnode.findall('component')):
        sysnode.remove(n)
    for k,v in dict(core_tech_node=22,target_core_clockrate=mhz,temperature=350,
                    virtual_address_width=48,physical_address_width=52,add_ecc_b_=0).items():
        setparam(sysnode,k,v)
    for k,v in dict(clock_rate=mhz,number_hardware_threads=1,
            fetch_width=c['fetchWidth'],decode_width=c['decodeWidth'],
            issue_width=c['issueWidth'],peak_issue_width=c['issueWidth'],
            commit_width=c['commitWidth'],ROB_size=c['numROBEntries'],
            instruction_buffer_size=c['fetchBufferSize'],
            instruction_window_size=sum(q['numEntries'] for q in c['instQueues']),
            fp_instruction_window_size=0,phy_Regs_IRF_size=c['numPhysIntRegs'],
            phy_Regs_FRF_size=c['numPhysFloatRegs'],store_buffer_size=c['SQEntries'],
            load_buffer_size=c['LQEntries'],ALU_per_core=6,MUL_per_core=2,
            FPU_per_core=6,memory_ports=4,fp_issue_width=6,
            archi_Regs_IRF_size=16,archi_Regs_FRF_size=32,RAS_size=64,
            int_pipelines=1,fp_pipelines=1,int_pipeline_depth=14,fp_pipeline_depth=14).items():
        setparam(core,k,v)
    # Use supported tournament predictor as a common-core proxy. This is
    # deliberately not presented as a circuit model of TAGE-SC-L.
    for name,key in [('Instruction Cache','l1icaches'),('Data Cache','l1dcaches')]:
        node=core.find(f"component[@name='{name}']");g=h[key][1]
        for k,v in dict(size=g['size'],assoc=g['assoc'],block_size=64,
                        latency=g['data_latency'],throughput=1,
                        miss_buffer_size=g['mshrs'],clockrate=mhz,
                        Directory_type=3,num_cores=a.cores).items():setparam(node,k,v)
    for ty,side in [('InstructionTLB','itb'),('DataTLB','dtb')]:
        node=core.find(f"component[@type='{ty}']")
        setparam(node,'number_entries',c['mmu'][side]['size'])
        setparam(node,'latency',c['mmu'][side]['lookup_latency'])
    btb=core.find("component[@type='BranchTargetBuffer']")
    assert btb is not None
    # Cache-like BTB model stores one 64-bit target per entry.
    setparam(btb,'size',8192*8);setparam(btb,'block_size',8);setparam(btb,'assoc',8)
    l2=deepcopy(cache);g=h['l2caches'][1]
    for k,v in dict(size=g['size'],assoc=g['assoc'],num_banks=1,
            latency=g['data_latency'],throughput=1,clockrate=mhz,
            miss_buffer_size=g['mshrs'],fetch_buffer_size=32,
            prefetch_buffer_size=32,writeback_buffer_size=32).items():setparam(l2,k,v)
    setparam(l2,'Directory_type',3)
    setparam(l2,'num_cores',a.cores)
    llc=deepcopy(l2);llc.set('id','system.L30');llc.set('name','Shared LLC')
    for k,v in dict(level=3,size=a.llc_mib*1024**2,num_banks=a.llc_banks,
                    latency=40,throughput=1,assoc=16,Directory_type=2,
                    num_cores=a.cores).items():setparam(llc,k,v)
    binary=root/'mcpat';shutil.copy2(a.mcpat,binary)
    array=root/'array-model';shutil.copy2(a.array_model,array)
    units={'core-with-L1':core,'private-L2':l2,'shared-LLC':llc}
    for name,node in units.items():
        unit=deepcopy(tree);unit.find('component').append(node)
        ET.indent(unit)
        ET.ElementTree(unit).write(root/(name+'.xml'),encoding='unicode')
    def evaluate(name):
        cmd=[str(binary),'-infile',str(root/(name+'.xml')),'-print_level','5','-opt_for_clk','0']
        with (root/(name+'.log')).open('w') as f:
            r=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,timeout=180)
        text=(root/(name+'.log')).read_text()
        if r.returncode or 'ERROR:' in text or 'Assertion' in text:
            raise RuntimeError(name+': modeling failed; see '+str(root/(name+'.log')))
        area=re.search(r'\bSystem:\s*\n\s*Area = ([\d.eE+-]+)',text)
        if not area:raise ValueError(name+': missing system area')
        value=float(area[1]);assert value>0
        return name,dict(area_mm2=value,command=cmd)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=dict(pool.map(evaluate,units))
    tables={}
    for name,args in [('pdip',(40960,10,8,10,1,1,0)),('hbe',(2304,9,8,37,1,1,0))]:
        cmd=[str(array),*map(str,args)]
        result=subprocess.run(cmd,capture_output=True,text=True,timeout=60,check=True)
        (root/(name+'-table.log')).write_text(result.stdout+result.stderr)
        record=json.loads(next(x[10:] for x in result.stdout.splitlines() if x.startswith('AREA_JSON ')))
        assert record['area_mm2']>0;tables[name]=dict(**record,command=cmd)
    shared=a.cores*(results['core-with-L1']['area_mm2']+results['private-L2']['area_mm2'])+results['shared-LLC']['area_mm2']
    totals={k:shared+a.cores*t['area_mm2'] for k,t in tables.items()}
    sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
    summary=dict(technology_nm=22,cores=a.cores,private_L2s=a.cores,
        private_L2_bytes=g['size'],shared_LLC_count=1,shared_LLC_MiB=a.llc_mib,
        shared_LLC_banks=a.llc_banks,prefetchers=a.cores,clock_MHz=mhz,
        LLC_directory='Full sharer vector: one bit per core per 64B data line; CACTI SBT model',
        LLC_directory_MiB=a.llc_mib*a.cores/(64*8),
        units=results,prefetch_main_tables=tables,common_area_mm2=shared,
        subtotal_area_mm2=totals,saving_mm2=totals['pdip']-totals['hbe'],
        reduction_fraction=1-totals['hbe']/totals['pdip'],
        inverse_total_area_ratio=totals['pdip']/totals['hbe'],
        scope='256 cores with L1 and stock predictor/TLB proxy, 256 private L2, one banked LLC, 256 prefetch main tables. Algebraic replication of identical units; area only.',
        limitations=['Not a 256-core gem5 performance simulation or placed die area.',
            'No NoC, I/O, memory controllers, package or chiplet overhead.',
            'Common core uses stock McPAT predictor, 14-stage pipeline and scalar/FP proxy; not exact TAGE, vector, condition register or unified L2 TLB implementation.',
            'Prefetch extra64, training/transaction queues, miss/residency maps, decode and arbitration logic are not modeled. Thus totals are stated-scope subtotals, not complete implementations.',
            'Physical L2 unchanged for HBE; backing reservation is not charged as duplicate SRAM.',
            'Template activity values are placeholders; do not report power from these logs.'],
        provenance=dict(config=str(a.config.resolve()),config_sha256=sha(a.config),mcpat_sha256=sha(binary),
            array_sha256=sha(array),script_sha256=sha(__file__),time=datetime.now().astimezone().isoformat()))
    (root/'area-summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    components=[('cores-with-L1',a.cores*results['core-with-L1']['area_mm2']),
                ('private-L2s',a.cores*results['private-L2']['area_mm2']),
                ('shared-LLC-with-directory',results['shared-LLC']['area_mm2'])]
    area_rows=[dict(component=k,pdip_mm2=v,hbe_mm2=v) for k,v in components]
    area_rows.append(dict(component='prefetch-main-tables',
        pdip_mm2=a.cores*tables['pdip']['area_mm2'],hbe_mm2=a.cores*tables['hbe']['area_mm2']))
    assert math.isclose(sum(r['pdip_mm2'] for r in area_rows),totals['pdip'])
    assert math.isclose(sum(r['hbe_mm2'] for r in area_rows),totals['hbe'])
    with (root/'area-breakdown.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(area_rows[0]));w.writeheader();w.writerows(area_rows)
    if a.score_input:
        accepted=json.loads((a.score_input.parent/'validation.json').read_text())
        assert accepted['passed'] and accepted['total']==22
        scores=[]
        for r in csv.DictReader(a.score_input.open()):
            budget=100*float(r['ipc_ratio'])/(max(1,float(r['bandwidth_ratio']))*
                                             max(1,float(r['p99_ratio'])))
            scores.append(dict(workload=r['workload'],base_score=100.,
                original_budget_score=budget,
                illustrative_total_area_efficiency_score=budget*summary['inverse_total_area_ratio']))
        assert len(scores)==11
        with (root/'historical-score-scenarios.csv').open('w') as f:
            w=csv.DictWriter(f,fieldnames=list(scores[0]));w.writeheader();w.writerows(scores)
        base_score=math.exp(sum(math.log(r['original_budget_score']) for r in scores)/len(scores))
        (root/'historical-score-scenarios.json').write_text(json.dumps(dict(
            original_budget_score_geomean=base_score,
            illustrative_total_area_efficiency_geomean=base_score*summary['inverse_total_area_ratio'],
            source_sha256=sha(a.score_input),
            limitations='Historical single-core HBE+extra performance, NOT new-HBE or 256-core performance. '
                'The area-efficiency column deliberately changes the original formula by rewarding total-area reduction; '
                'it also uses main-table-only differential and excludes extra/control. Illustrative scenario only.'),indent=2)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(7,4));bottom=[0.,0.]
    for r in area_rows:
        values=[r['pdip_mm2'],r['hbe_mm2']]
        ax.bar(['Base PDIP','HBE'],values,bottom=bottom,label=r['component'])
        bottom=[x+y for x,y in zip(bottom,values)]
    ax.set_ylabel('Modeled area subtotal (mm²)')
    ax.set_title(f'{a.cores} cores, {a.cores} private L2s, {a.llc_mib} MiB shared LLC; 22nm')
    ax.legend(fontsize=8);fig.tight_layout()
    for ext in ('png','pdf'):fig.savefig(root/('area-breakdown.'+ext),dpi=160)
    print(json.dumps(summary,indent=2))

if __name__=='__main__':main()
