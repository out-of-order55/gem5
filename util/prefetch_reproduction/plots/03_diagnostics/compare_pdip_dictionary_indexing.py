#!/usr/bin/env python3
"""Compare matched PDIP target-dictionary indexing/associativity runs."""
import argparse
import csv
import math
import re
from pathlib import Path

import matplotlib.pyplot as plt

STAT = re.compile(r"^(\S+)\s+([0-9.eE+-]+)")
KEYS = ("targetDictionaryLookups", "targetDictionaryHits",
        "targetDictionaryAllocations", "targetDictionarySetFull",
        "targetDictionaryLiveEntries", "targetDictionaryValidEntries",
        "targetDictionaryPeakEntries")


def parse(path):
    dumps = []
    current = {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("---------- Begin Simulation Statistics"):
            current = {}
        m = STAT.match(line)
        if not m:
            continue
        name, value = m.groups()
        if "l1icaches1.prefetcher.prefetchers1." in name:
            for key in KEYS:
                if name.endswith(key): current[key] = float(value)
        if name == "board.processor.cores1.core.ipc": current["ipc"] = float(value)
        if line.startswith("---------- End Simulation Statistics") and current:
            dumps.append(current)
    if not dumps: raise ValueError(path)
    return dumps[-1]


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--baseline",type=Path,required=True)
    ap.add_argument("--xor",type=Path,required=True)
    ap.add_argument("--way8",type=Path,required=True)
    ap.add_argument("--out",type=Path,required=True)
    a=ap.parse_args(); a.out.mkdir(parents=True,exist_ok=True)
    configs=(("4way",a.baseline),("xor-4way",a.xor),("8way",a.way8)); rows=[]
    for config,root in configs:
        for stats in sorted(root.glob("*/pdip/simpoint-*/stats.txt")):
            d=parse(stats); workload=stats.parts[-4]
            d.update(config=config,workload=workload,
                     set_full_rate=d["targetDictionarySetFull"]/d["targetDictionaryLookups"],
                     hit_rate=d["targetDictionaryHits"]/d["targetDictionaryLookups"])
            rows.append(d)
    base={r["workload"]:r for r in rows if r["config"]=="4way"}
    for r in rows:
        b=base[r["workload"]]
        r["ipc_norm"]=r["ipc"]/b["ipc"]
        r["set_full_reduction"]=1-r["targetDictionarySetFull"]/b["targetDictionarySetFull"]
        r["set_full_rate_reduction"]=1-r["set_full_rate"]/b["set_full_rate"]
    fields=("workload","config","ipc","ipc_norm","targetDictionaryLookups","targetDictionaryHits","hit_rate","targetDictionaryAllocations","targetDictionarySetFull","set_full_rate","set_full_reduction","set_full_rate_reduction","targetDictionaryLiveEntries","targetDictionaryValidEntries","targetDictionaryPeakEntries")
    with (a.out/"dictionary-indexing-comparison.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows({k:r[k] for k in fields} for r in rows)
    workloads=sorted(base); labels=["4-way","XOR 4-way","8-way"]
    fig,ax=plt.subplots(1,2,figsize=(10,4))
    width=.25; x=range(len(workloads))
    for i,(config,_) in enumerate(configs):
        rs={r["workload"]:r for r in rows if r["config"]==config}
        ax[0].bar([v+(i-1)*width for v in x],[100*rs[w]["set_full_rate"] for w in workloads],width,label=labels[i])
        ax[1].bar([v+(i-1)*width for v in x],[rs[w]["ipc_norm"] for w in workloads],width,label=labels[i])
    for z in ax: z.set_xticks(list(x),workloads,rotation=15,ha="right"); z.legend()
    ax[0].set_ylabel("Set-full / lookup (%)"); ax[1].set_ylabel("IPC normalized to 4-way"); ax[1].axhline(1,color="black",lw=.8)
    fig.tight_layout(); fig.savefig(a.out/"dictionary-indexing-comparison.png",dpi=180); fig.savefig(a.out/"dictionary-indexing-comparison.pdf"); plt.close(fig)
    with (a.out/"dictionary-indexing-comparison.md").open("w") as f:
        f.write("| workload | config | set-full rate | rate reduction | IPC | normalized IPC |\n|---|---|---:|---:|---:|---:|\n")
        for r in rows: f.write(f"| {r['workload']} | {r['config']} | {100*r['set_full_rate']:.2f}% | {100*r['set_full_rate_reduction']:.2f}% | {r['ipc']:.6f} | {r['ipc_norm']:.4f} |\n")
        f.write("| GeoMean | 4way | - | - | - | 1.0000 |\n")
        for config in ("xor-4way","8way"):
            vals=[r["ipc_norm"] for r in rows if r["config"]==config]
            f.write(f"| GeoMean | {config} | - | - | - | {math.prod(vals)**(1/len(vals)):.4f} |\n")

if __name__=="__main__": main()
