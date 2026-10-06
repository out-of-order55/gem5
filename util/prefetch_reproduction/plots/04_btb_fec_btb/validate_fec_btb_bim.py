#!/usr/bin/env python3
"""Accept FEC BTB+BIM setup data; missing stats or inconsistent rows fail."""
import argparse
import json
import math
import sqlite3
from pathlib import Path

import run_ideal_fec_btb as metadata

FIELDS = """bimSnapshots bimUnsupported bimWarmupHits bimPredictedTaken
bimPredictedNotTaken bimTrainingUpdates bimColdHits bimTrainedHits
bimFinalDisagreements""".split()


def validate(path, directed=False):
    path = Path(path)
    cfg = metadata.ini(path / "config.ini")
    cores = [s[:-len(".branchPred")] for s in cfg.sections()
             if cfg[s].get("enableIdealFecBim") == "true"]
    if len(cores) != 1:
        raise ValueError(f"Wrong configured BIM instance: {cores}")
    core = cores[0]
    if cfg[core + ".branchPred"].get("enableIdealFecBtb") != "true":
        raise ValueError("BIM enabled without FEC metadata")
    objects = {}

    def walk(value):
        if isinstance(value, dict):
            if "path" in value:
                objects[value["path"]] = value
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(json.loads((path / "config.json").read_text()))
    bp = objects.get(core + ".branchPred", {})
    if bp.get("enableIdealFecBim") is not True or bp.get("enableIdealFecBtb") is not True:
        raise ValueError("JSON configured BIM instance mismatch")
    predictor = cfg[core + ".branchPred.conditionalBranchPred"]
    if predictor["type"] not in ("TAGE", "TAGE_SC_L_64KB", "TAGE_SC_L_8KB", "LTAGE"):
        raise ValueError("Unsupported BIM predictor")
    values = metadata.stats(path / "stats.txt")
    prefix = core + ".branchPred.idealFecBtb."
    counters = {}
    for field in FIELDS:
        value = values.get(prefix + field)
        if value is None or not math.isfinite(value) or value < 0 or value != int(value):
            raise ValueError(f"Missing/invalid BIM field {prefix + field}")
        counters[field] = int(value)
    if (counters["bimPredictedTaken"] + counters["bimPredictedNotTaken"] != counters["bimWarmupHits"] or
        counters["bimColdHits"] + counters["bimTrainedHits"] != counters["bimWarmupHits"]):
        raise ValueError("BIM direction/cold closure failed")
    if counters["bimWarmupHits"] > values[prefix + "metadataHits"] or counters["bimFinalDisagreements"] > counters["bimWarmupHits"]:
        raise ValueError("BIM hit closure failed")
    if counters["bimUnsupported"] or not counters["bimSnapshots"] or not counters["bimWarmupHits"] or not counters["bimTrainingUpdates"]:
        raise ValueError("Required BIM activity absent or unsupported")
    with sqlite3.connect(f"file:{path / 'ideal-fec-btb.sqlite'}?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity failure")
        if db.execute("SELECT value FROM metadata WHERE key='schema'").fetchone()[0] != "3":
            raise ValueError("BIM requires schema3")
        epoch = db.execute("SELECT max(epoch) FROM epochs").fetchone()[0]
        snapshots, unsupported = db.execute(
            "SELECT coalesce(sum(b.bim_valid),0),coalesce(sum(1-b.bim_valid),0) "
            "FROM warmup_branches b JOIN selections s ON s.id=b.selection "
            "WHERE s.epoch=? AND b.type=4", (epoch,)).fetchone()
        if (snapshots, unsupported) != (counters["bimSnapshots"], counters["bimUnsupported"]):
            raise ValueError("BIM snapshot row closure failed")
        counts = db.execute(
            "SELECT count(*),coalesce(sum(b.bim_prediction),0),coalesce(sum(1-b.bim_prediction),0),"
            "coalesce(sum(1-b.bim_trained),0),coalesce(sum(b.bim_trained),0),"
            "coalesce(sum(b.pred_taken!=b.bim_prediction),0) "
            "FROM branches b JOIN visits v ON v.id=b.visit WHERE v.epoch=? AND b.bim_used=1",
            (epoch,)).fetchone()
        names = ("bimWarmupHits", "bimPredictedTaken", "bimPredictedNotTaken",
                 "bimColdHits", "bimTrainedHits", "bimFinalDisagreements")
        if counts != tuple(counters[k] for k in names):
            raise ValueError(f"BIM consumption row closure failed: {counts}")
        trained = db.execute("SELECT count(*) FROM bim_training WHERE epoch=?", (epoch,)).fetchone()[0]
        if trained != counters["bimTrainingUpdates"]:
            raise ValueError("BIM training row closure failed")
        bad = db.execute(
            "SELECT count(*) FROM bim_training WHERE before_counter NOT BETWEEN 0 AND 3 "
            "OR after_counter NOT BETWEEN 0 AND 3 OR actual_taken NOT IN (0,1) "
            "OR after_counter!=CASE WHEN actual_taken=1 THEN min(3,before_counter+1) "
            "ELSE max(0,before_counter-1) END").fetchone()[0]
        if bad:
            raise ValueError("BIM commit training transition invalid")
        bad = db.execute("SELECT count(*) FROM branches WHERE bim_used=1 AND "
                         "(metadata!=1 OR miss!=1 OR type!=4 OR bim_valid!=1)").fetchone()[0]
        if bad:
            raise ValueError("BIM used outside conditional FEC fallback")
        # Verify exported indices using the actual configured TAGE hash and
        # actual shared-hysteresis ratio, never a fixed assumed table size.
        tage = cfg[core + ".branchPred.conditionalBranchPred.tage"]
        shift = int(tage["instShiftAmt"])
        logsize = int(tage["logTagTableSizes"].split()[0])
        hyst_shift = int(tage["logRatioBiModalHystEntries"])
        rows = db.execute("SELECT DISTINCT pc,bim_index,bim_hysteresis_index "
                          "FROM warmup_branches WHERE bim_valid=1")
        for pc, index, hyst in rows:
            pc = (pc & ((1 << 64) - 1)) >> shift
            expected = pc ^ (pc >> 2) if tage["type"].startswith("TAGE_SC_L_TAGE") else pc
            expected &= (1 << logsize) - 1
            if index != expected or hyst != (expected >> hyst_shift):
                raise ValueError("Exported BIM index/hash mismatch")
    old = {} if directed else metadata.validate(path)
    if not directed and old["stat_instance"] != prefix:
        raise ValueError("Metadata and BIM statistics use different cores")
    return {"status": "validated", "directed": directed, "epoch": epoch,
            "stat_instance": prefix, "predictor": predictor["type"],
            **old, **counters}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--directed", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = validate(args.out, args.directed)
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    print(text, end="")
