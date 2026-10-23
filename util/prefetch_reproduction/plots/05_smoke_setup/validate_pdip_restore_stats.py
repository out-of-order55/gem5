#!/usr/bin/env python3
"""Validate restore-repair statistics on completed bounded FS correctness tests."""
import argparse
import csv
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="FS smoke root")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--expect-no-refill", action="store_true",
                        help="Require instruction fills to perform no metadata promotion")
    parser.add_argument("--expect-virtual-feedback-disabled", action="store_true",
                        help="Require virtual confidence feedback off in config and stats")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    sys.path.insert(0, str(repo/"util/prefetch_reproduction/plots/03_diagnostics"))
    from analyze_pdip_virtual_pair import stats_blocks, require
    root, out = args.root.resolve(), args.out.resolve()
    accepted = json.loads((root/"validation.json").read_text())
    require(accepted["passed"] and len(accepted["tests"])==4,"FS smoke incomplete")
    names = ["negativeHits","lookupDropped","retryAtReset","retryEnqueued",
             "retryDequeued","retryAtDump"]
    rows = []
    for test in accepted["tests"]:
        run = root/test["workload"]/test["arm"]
        config = json.loads((run/"config.json").read_text())["board"]
        pf = config["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"][1]
        require(pf["type"]=="PriorityDirectedPrefetcher","wrong configured object")
        require("end of short instruction test" in (run/"gem5.log").read_text(),"wrong marker")
        stats = stats_blocks(run/"stats.txt")[-1]
        prefix = pf["path"]+".virtualMetadata."
        values = {name:int(stats[prefix+name]) for name in names}
        if args.expect_no_refill:
            for name in ["fillRequests", "earlyHits"]:
                values[name] = int(stats[prefix+name])
                require(values[name] == 0, "instruction fill promoted metadata: "+name)
        require(all(v>=0 for v in values.values()),"negative counter")
        require(values["retryAtReset"]+values["retryEnqueued"] ==
                values["retryDequeued"]+values["retryAtDump"],"retry lifecycle not closed")
        require(values["lookupDropped"]<=stats[prefix+"requestFull"],"lookup rejection bound")
        require(stats[prefix+"pendingAtDump"]<=64,"hardware read queue over capacity")
        virtual = pf["source_virtualization"]
        if args.expect_virtual_feedback_disabled:
            require(pf["target_encoding_usefulness_feedback"] == (not virtual),
                    "wrong effective confidence feedback configuration")
            for name in ["targetEncodingConfidenceIncrements",
                         "targetEncodingConfidenceDecrements",
                         "targetEncodingConfidenceInvalidations"]:
                values[name] = int(stats[pf["path"]+"."+name])
                if virtual:
                    require(values[name] == 0, "virtual feedback still active: "+name)
            values["staleFeedback"] = int(stats[prefix+"staleFeedback"])
            require(values["staleFeedback"] == 0, "unexpected stale feedback")
        require(values["negativeHits"]>0 if virtual else not any(values[n] for n in names),
                "negative-hit path unexercised or baseline changed")
        rows.append(dict(workload=test["workload"],arm=test["arm"],**values))
    out.mkdir(parents=True,exist_ok=False)
    with (out/"counters.csv").open("w") as handle:
        writer = csv.DictWriter(handle,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader();writer.writerows(rows)
    report = {"passed":True,"tests":rows,
              "expect_no_refill":args.expect_no_refill,
              "expect_virtual_feedback_disabled":args.expect_virtual_feedback_disabled,
              "closure":"retryAtReset + retryEnqueued = retryDequeued + retryAtDump",
              "counter_semantics":"enqueue/dequeue attempts; retries can enqueue repeatedly; not unique training events",
              "stats_block":"last complete core1 correctness-test block; no performance ROI"}
    (out/"validation.json").write_text(json.dumps(report,indent=2)+"\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(11,4))
    labels=[r["workload"].replace("benchbase-","")+"\n"+r["arm"] for r in rows]
    for ax,name,title in zip(axes,["negativeHits","retryEnqueued"],
        ["Negative-cache hits","Deferred-update enqueue attempts"]):
        ax.bar(labels,[r[name] for r in rows]);ax.set_title(title)
        ax.tick_params(axis="x",labelsize=8)
    fig.suptitle("1M-instruction correctness tests: no performance comparison")
    fig.tight_layout()
    for ext in ["png","pdf"]:fig.savefig(out/f"counters.{ext}",dpi=160)
    plt.close(fig)
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
