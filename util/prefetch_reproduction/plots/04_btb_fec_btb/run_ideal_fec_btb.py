#!/usr/bin/env python3
"""Freeze, run, and validate one online ideal FEC-BTB arm against saved PDIP."""
from __future__ import annotations
import argparse
import configparser
import csv
from datetime import datetime
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time

ROOT = Path(os.environ.get("IDEAL_FEC_BTB_ROOT", Path(__file__).resolve().parents[4]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pdip_baseline import BASELINE_KEY, BASELINE_PARAMS

BASELINE = ROOT / "results/prefetch_reproduction/03_diagnostics/pdip-trigger-online-two-rounds-v2-20261005-154535/formal/baseline"
POINTS = (("verilator", 0), ("kafka.final", 2),
          ("benchbase-tpcc2.no_security_features", 2), ("tomcat.dacapo-new", 1),
          ("benchbase-ycsb", 3), ("benchbase-twitter", 3), ("benchbase-voter", 3),
          ("benchbase-smallbank", 1), ("benchbase-tatp", 0),
          ("benchbase-sibench", 0), ("benchbase-noop", 0))
FIELDS = ("selections selectionUnmapped boundaryUnknown readFailures codeVersions "
          "decodedBranches fecVisits branchVisits btbMissVisits btbMissEvents "
          "conditionalMissVisits coldCond historyTaken historyNotTaken baseOnly "
          "maskOnly baseAndMask unknownSource metadataHits predictedTaken "
          "predictedNotTaken takenRecovered counterfactualMetadataTaken "
          "uncoveredIndirect uncoveredReturn uncoveredUnknown demandVisits "
          "demandEvents demandUnmatched metadataMismatch predTakenActualTaken "
          "predTakenActualNotTaken predNotTakenActualTaken predNotTakenActualNotTaken "
          "squashedMetadataHits unresolvedMetadataHits coalescedNotTaken mainBtbPromotions").split()
BIM_FIELDS = "bimSnapshots bimUnsupported bimWarmupHits bimPredictedTaken bimPredictedNotTaken bimTrainingUpdates bimColdHits bimTrainedHits bimFinalDisagreements".split()

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def stats(path):
    blocks, current = [], None
    for line in Path(path).read_text().splitlines():
        if "Begin Simulation Statistics" in line:
            current = {}
        elif "End Simulation Statistics" in line and current is not None:
            blocks.append(current); current = None
        elif current is not None:
            parts = line.split()
            if len(parts) > 1:
                try: current[parts[0]] = float(parts[1])
                except ValueError: pass
    if not blocks: raise ValueError(f"No complete stats block: {path}")
    return blocks[-1]

def ini(path):
    obj = configparser.ConfigParser(interpolation=None)
    obj.optionxform = str
    obj.read(path)
    return obj

def instances(path, ideal, sql=True):
    cfg = ini(Path(path) / "config.ini")
    targets = [s for s in cfg.sections()
               if cfg[s].get("decoupledFrontEnd") == "true"]
    if len(targets) != 1: raise ValueError(f"Ambiguous target core: {targets}")
    core = targets[0]
    enabled = [s for s in cfg.sections() if cfg[s].get("enableIdealFecBtb") == "true"]
    if enabled != ([core + ".branchPred"] if ideal else []):
        raise ValueError(f"Wrong ideal configured instance: {enabled}")
    pdips = [s for s in cfg.sections()
             if cfg[s].get("type") == "PriorityDirectedPrefetcher" and
             cfg[s].get("cpu") == core and cfg[s].get("monitor_only") == "false"]
    if len(pdips) != 1: raise ValueError(f"Ambiguous active PDIP: {pdips}")
    pdip = pdips[0]
    cache = pdip.split(".prefetcher.")[0]
    assert int(cfg[core + ".branchPred.btb"]["numEntries"]) == 8192
    for k, v in {"table_sets": "512", "table_assoc": "8", "targets_per_entry": "2",
                 "target_mask_bits": "4", "training_probability": "25"}.items():
        if cfg[pdip].get(k) != v: raise ValueError(f"Wrong PDIP {k}: {cfg[pdip].get(k)}")
    for k in ("source_relative_target_encoding", "target_dictionary", "timely_trigger"):
        if cfg[pdip].get(k, "false") != "false": raise ValueError(f"Unexpected {k}")
    if cfg[pdip].get("pdip_key_mode") != BASELINE_KEY:
        raise ValueError("Unexpected PDIP key")
    if cfg[core + ".branchPred"].get("enableFecBtb") != "false":
        raise ValueError("Finite FEC-BTB enabled")
    if cfg[core + ".branchPred.btb"].get("victimBtb") != "Null":
        raise ValueError("Victim BTB enabled")
    # Validate generated JSON using the same baseline definition as the PDIP
    # matrix. Directory/profile names and an INI file alone are insufficient.
    objects = {}
    def walk(value):
        if isinstance(value, dict):
            if "path" in value: objects[value["path"]] = value
            for item in value.values(): walk(item)
        elif isinstance(value, list):
            for item in value: walk(item)
    walk(json.loads((Path(path) / "config.json").read_text()))
    actual = objects.get(pdip, {})
    for key, expected in {**BASELINE_PARAMS, "pdip_key_mode": BASELINE_KEY,
                           "target_mask_bits": 4, "target_dictionary": False}.items():
        if actual.get(key) != expected:
            raise ValueError(f"JSON PDIP mismatch {pdip}.{key}: {actual.get(key)!r}")
    if (objects.get(core, {}).get("decoupledFrontEnd") is not True or
        objects.get(core + ".branchPred", {}).get("enableIdealFecBtb") != ideal or
        objects.get(core + ".branchPred", {}).get("enableFecBtb") is not False or
        objects.get(core + ".branchPred.btb", {}).get("numEntries") != 8192):
        raise ValueError("JSON configured instance mismatch")
    if ideal:
        configured_sql = cfg[core + ".branchPred"].get("idealFecBtbSql", "true") == "true"
        if configured_sql != sql or objects.get(core + ".branchPred", {}).get("idealFecBtbSql", True) != sql:
            raise ValueError("Ideal FEC-BTB SQL mode mismatch")
        configured_bim = cfg[core + ".branchPred"].get("enableIdealFecBim", "false") == "true"
        if objects.get(core + ".branchPred", {}).get("enableIdealFecBim", False) != configured_bim:
            raise ValueError("JSON FEC BIM mode mismatch")
    return cfg, core, pdip, cache

def validate(path, ideal=True, require_activity=True, sql=True):
    path = Path(path)
    if "end of SimPoint interval" not in (path / "gem5.log").read_text(errors="replace"):
        raise ValueError(f"Missing completion marker: {path}")
    cfg, core, pdip, cache = instances(path, ideal, sql)
    data = stats(path / "stats.txt")
    def need(name):
        if name not in data or not math.isfinite(data[name]):
            raise ValueError(f"Missing/invalid field {name} in {path}")
        return data[name]
    out = {"cycles": need(core + ".numCycles"), "ipc": need(core + ".ipc"),
           "fec_stall": need(pdip + ".fecDecodeStallCycles"),
           "icache_miss": need(cache + ".demandMisses::total")}
    out["instructions"] = need(core + ".commitStats0.numInsts")
    if out["cycles"] <= 0 or out["ipc"] <= 0: raise ValueError("Empty ROI")
    if not ideal: return out
    prefix = core + ".branchPred.idealFecBtb."
    c = {k: need(prefix + k) for k in FIELDS}
    if any(v < 0 or v != int(v) for v in c.values()):
        raise ValueError("Invalid negative/noninteger event counter")
    if not (c["btbMissVisits"] <= c["branchVisits"] <= c["fecVisits"]):
        raise ValueError("Miss/branch/FEC visit closure failed")
    if c["takenRecovered"] > c["metadataHits"]: raise ValueError("Recovery closure failed")
    if c["coldCond"] + c["historyTaken"] + c["historyNotTaken"] != c["conditionalMissVisits"]:
        raise ValueError("Conditional history closure failed")
    if sum(c[k] for k in ("baseOnly", "maskOnly", "baseAndMask", "unknownSource")) != c["btbMissVisits"]:
        raise ValueError("Source closure failed")
    if c["predictedTaken"] + c["predictedNotTaken"] != c["metadataHits"]:
        raise ValueError("Predicted direction closure failed")
    quadrants = ("predTakenActualTaken", "predTakenActualNotTaken",
                 "predNotTakenActualTaken", "predNotTakenActualNotTaken")
    if sum(c[k] for k in (*quadrants, "squashedMetadataHits", "unresolvedMetadataHits")) != c["metadataHits"]:
        raise ValueError("Metadata lifecycle closure failed")
    if (c["takenRecovered"] != c["predTakenActualTaken"] or
        c["counterfactualMetadataTaken"] != c["predTakenActualTaken"] + c["predNotTakenActualTaken"] or
        c["coalescedNotTaken"] != c["predictedNotTaken"]):
        raise ValueError("Recovery/coalesce closure failed")
    if c["metadataMismatch"] or c["btbMissEvents"] < c["btbMissVisits"]:
        raise ValueError("Invalid branch events")
    if c["metadataHits"] + c["uncoveredIndirect"] + c["uncoveredReturn"] + c["uncoveredUnknown"] != c["btbMissEvents"]:
        raise ValueError("Branch coverage closure failed")
    if require_activity and any(c[k] <= 0 for k in ("selections", "fecVisits", "metadataHits", "demandVisits", "coalescedNotTaken", "mainBtbPromotions")):
        raise ValueError(f"No oracle activity: {c}")
    if not sql:
        if list(path.glob("ideal-fec-btb.sqlite*")):
            raise ValueError("SQLite artifacts present with SQL disabled")
        return {**out, **c, "stat_instance": prefix, "epoch": None}
    db = sqlite3.connect(f"file:{path / 'ideal-fec-btb.sqlite'}?mode=ro", uri=True)
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise ValueError("Bad SQLite")
    epoch = db.execute("SELECT max(epoch) FROM epochs").fetchone()[0]
    counts = db.execute("SELECT count(*),coalesce(sum(branch),0),coalesce(sum(miss),0),"
                        "coalesce(sum(conditional),0),coalesce(sum(demand),0) FROM visits WHERE epoch=?", (epoch,)).fetchone()
    if tuple(c[k] for k in ("fecVisits", "branchVisits", "btbMissVisits", "conditionalMissVisits", "demandVisits")) != counts:
        raise ValueError(f"Visit database/stat closure: {counts} vs {c}")
    events = db.execute("SELECT coalesce(sum(b.miss),0),coalesce(sum(b.metadata),0),"
                        "coalesce(sum(b.metadata AND b.actual_taken=1),0),"
                        "coalesce(sum(b.metadata AND b.actual_taken=1 AND b.pred_taken=1),0) "
                        "FROM branches b JOIN visits v ON v.id=b.visit WHERE v.epoch=?", (epoch,)).fetchone()
    if tuple(c[k] for k in ("btbMissEvents", "metadataHits", "counterfactualMetadataTaken", "takenRecovered")) != events:
        raise ValueError(f"Branch database/stat closure: {events} vs {c}")
    lifecycle = db.execute("SELECT coalesce(sum(b.pred_taken=1 AND b.actual_taken=1),0),"
                           "coalesce(sum(b.pred_taken=1 AND b.actual_taken=0),0),"
                           "coalesce(sum(b.pred_taken=0 AND b.actual_taken=1),0),"
                           "coalesce(sum(b.pred_taken=0 AND b.actual_taken=0),0),"
                           "coalesce(sum(b.actual_taken=-2),0),coalesce(sum(b.actual_taken=-1),0) "
                           "FROM branches b JOIN visits v ON v.id=b.visit WHERE b.metadata=1 AND v.epoch=?", (epoch,)).fetchone()
    if tuple(c[k] for k in (*quadrants, "squashedMetadataHits", "unresolvedMetadataHits")) != lifecycle:
        raise ValueError(f"Lifecycle database/stat closure: {lifecycle}")
    bad = db.execute("SELECT count(*) FROM branches b JOIN visits v ON v.id=b.visit WHERE v.epoch=? "
                     "AND ((b.metadata=1 AND b.ready_tick>b.query_tick) OR "
                     "(b.decode_tick>0 AND b.query_tick>b.decode_tick) OR "
                     "(b.commit_tick>0 AND (b.decode_tick=0 OR b.decode_tick>b.commit_tick)) OR "
                     "(b.actual_taken=-2 AND (b.squash_tick<b.query_tick OR b.commit_tick>0)))", (epoch,)).fetchone()[0]
    if bad: raise ValueError(f"Invalid metadata/commit time ordering: {bad}")
    selections_bad = db.execute("SELECT count(*) FROM visits WHERE epoch=? AND selection_tick>query_tick", (epoch,)).fetchone()[0]
    demands = db.execute("SELECT count(*) FROM demands d JOIN visits v ON v.id=d.visit WHERE d.epoch=? AND v.epoch=?", (epoch, epoch)).fetchone()[0]
    if selections_bad or demands != c["demandEvents"]:
        raise ValueError("Selection timing/demand database closure failed")
    db.close()
    return {**out, **c, "stat_instance": prefix, "epoch": epoch}

def validate_arm(path, manifest):
    path = Path(path)
    sql = manifest.get("ideal_fec_btb_sql", True)
    metrics = validate(path, require_activity=manifest["smoke"], sql=sql)
    cfg = ini(Path(path) / "config.ini")
    bp = metrics["stat_instance"].removesuffix(".idealFecBtb.")
    expected_bim = manifest.get("ideal_fec_bim", False)
    if (cfg[bp].get("enableIdealFecBim", "false") == "true") != expected_bim:
        raise ValueError("Configured FEC BIM mode differs from frozen manifest")
    if expected_bim:
        if sql:
            from validate_fec_btb_bim import FIELDS as bim_fields, validate as validate_bim
            # Normal completion/config/lifecycle gates already passed above.
            checked = validate_bim(path, directed=True)
            metrics.update({k: checked[k] for k in bim_fields})
        else:
            values = stats(path / "stats.txt")
            prefix = metrics["stat_instance"]
            for field in BIM_FIELDS:
                value = values.get(prefix + field)
                if value is None or not math.isfinite(value) or value < 0 or value != int(value):
                    raise ValueError(f"Missing/invalid BIM field {prefix + field}")
                metrics[field] = int(value)
            if metrics["bimPredictedTaken"] + metrics["bimPredictedNotTaken"] != metrics["bimWarmupHits"]:
                raise ValueError("BIM direction closure failed")
            if metrics["bimColdHits"] + metrics["bimTrainedHits"] != metrics["bimWarmupHits"]:
                raise ValueError("BIM cold/trained closure failed")
            if metrics["bimWarmupHits"] > metrics["metadataHits"] or metrics["bimFinalDisagreements"] > metrics["bimWarmupHits"]:
                raise ValueError("BIM hit closure failed")
            if metrics["bimUnsupported"]:
                raise ValueError("Unsupported BIM predictor")
            if manifest["smoke"] and any(metrics[k] <= 0 for k in ("bimSnapshots", "bimWarmupHits", "bimTrainingUpdates")):
                raise ValueError("Required BIM smoke activity absent")
    return metrics

def check_matching(base, run, sql=True):
    b, bc, bp, bi = instances(base, False)
    r, rc, rp, ri = instances(run, True, sql)
    # Compare architectural resources and normal predictor settings. New
    # passive monitor fields are recorded but not interpreted as capacities.
    keys = "fetchWidth decodeWidth renameWidth dispatchWidth issueWidth wbWidth commitWidth squashWidth numROBEntries LQEntries SQEntries numPhysIntRegs numPhysFloatRegs numFTQEntries fetchTargetWidth minInstSize".split()
    pairs = [(bc, rc, keys), (bp, rp, "table_sets table_assoc tag_bits targets_per_entry target_mask_bits training_probability latency pfq_size".split()),
             (bc + ".branchPred", rc + ".branchPred", "type requiresBTBHit takenOnlyHistory updateBTBAtSquash".split()),
             (bc + ".branchPred.btb", rc + ".branchPred.btb", "numEntries associativity tagBits instShiftAmt".split())]
    for bs, rs, fields in pairs:
        for k in fields:
            if b[bs].get(k) != r[rs].get(k): raise ValueError(f"Config mismatch {bs}.{k}")
    for section in b.sections():
        if b[section].get("type") in ("Cache", "DDR3_1600_8x8"):
            for k in ("size", "assoc", "tag_latency", "data_latency", "response_latency", "mshrs", "tgts_per_mshr", "addr_ranges"):
                if b[section].get(k) != r[section].get(k): raise ValueError(f"Cache/memory mismatch {section}.{k}")

def process_count():
    count = 0
    for p in Path("/proc").iterdir():
        if p.name.isdigit():
            try:
                name = (p / "comm").read_text().strip()
                if name.startswith("gem5.") and not name.startswith("gem5py"): count += 1
            except (OSError, ValueError): pass
    return count

def record(path, manifest, status):
    template = (ROOT / "util/prefetch_reproduction/EXPERIMENT_TEMPLATE.md").read_text()
    template = re.sub(r"(^- [^\n]*:)\s*$", r"\1 See filled preflight record below.", template, flags=re.M)
    template = template.replace("`planned | smoke | running | complete | rejected`", f"`{status}`")
    template = template.replace("|  |  |  |  |  |", "| See filled statistics table below | See below | See below | See below | See below |")
    p = manifest
    text = template + "\n## Filled preflight record\n\n"
    text += f"- Experiment ID: `{path.name}`\n- Status: `{status}`\n- Purpose: 在线 FEC-selected direct metadata 的真实性能上界。\n"
    text += "- Hypothesis: 主 BTB/victim 缺失 metadata 限制前端，恢复 metadata 后由原方向预测器决定方向。\n"
    text += f"- Start time: {p['created']}\n- End time: pending\n- Branch: {p['branch']}\n- Source commit: {p['commit']}\n"
    text += f"- Binary: `{p['binary']}`\n- SHA256: `{p['binary_sha256']}`\n- Frozen config: `{p['config']}`\n"
    admission = p.get("admission_scope", "global")
    policy = ("本实验最多 11 个 gem5，不等待其他实验。" if admission == "experiment"
              else "/proc 全局最多 11 个 gem5，资源不足时排队。")
    text += f"- Scope: `{p['points']}`\n- Warmup: {p['warmup']}\n- Measurement: {p['measurement']}\n- Timeout: {p['timeout']} seconds\n- Concurrency: {p['jobs']}; admission scope `{admission}`; {policy}\n"
    sql_mode = "enabled" if p.get("ideal_fec_btb_sql", True) else "disabled"
    text += f"- Parameters: main BTB 8192; baseline PDIP 512x8, 25% training, 2 bases, 4 mask bits; finite FEC-BTB disabled; Ideal FEC-BTB SQL {sql_mode}.\n"
    script = Path(__file__).resolve()
    text += f"\n```bash\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {script} run --out {path}\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {script} validate --out {path}\nIDEAL_FEC_BTB_ROOT={ROOT} python3 {script} analyze --out {path}\n```\n"
    text += "\n### Required statistics and source instance\n\n"
    text += "Generated config must identify exactly one decoupled core and one active PDIP. Expected core `board.processor.cores1.core`, PDIP `board.cache_hierarchy.l1icaches1.prefetcher.prefetchers1`. Measurement uses the final complete stats block.\n\n"
    text += "| Statistic | Configured instance/source | Meaning and checks |\n| --- | --- | --- |\n"
    fields = FIELDS
    if p.get("ideal_fec_bim", False):
        from validate_fec_btb_bim import FIELDS as bim_fields
        fields = [*fields, *bim_fields]
    for k in fields:
        text += f"| {k} | target `branchPred.idealFecBtb.{k}`, `src/cpu/pred/ideal_fec_btb.cc`; SQLite visits/branches/selections/demands | See C++ ADD_STAT meaning; required emitted finite nonnegative value; missing is invalid |\n"
    text += "\n- Closures: miss_visits <= branch_visits <= fec_visits; taken_recovered <= metadata_hits; cold+history_taken+history_not_taken = conditional_miss_visits; base+mask+both+unknown = miss_visits; pred_taken+pred_NT = metadata_hits; ready <= query <= decode <= commit where present.\n"
    if p.get("ideal_fec_bim", False):
        text += "- BIM mode: online per-branch 2-bit state supplies only the TAGE BIM/alternate input; final TAGE/SC/loop selection stays active. schema3 warmup_branches and bim_training required. BIM taken+NT = warmup hits; cold+trained = warmup hits; consumption/snapshot/training DB counts equal counters; exported hardware index and all saturating training transitions validated.\n"
    text += "- Smoke: benchbase-noop SID0, 100K warmup + 500K measurement, one job; use separately prepared smoke directory. Expected completion marker, nonzero selection/visit/metadata/demand counts, zero metadataMismatch, all closures and DB integrity. Directed SE fixture covers cold/history/straddling/mask/repeats/ROI/code version. Formal run requires same-binary smoke validation certificate.\n"
    text += f"- Smoke command: `IDEAL_FEC_BTB_ROOT={ROOT} python3 {script} validate --out {path if p['smoke'] else Path(p['smoke_certificate']).parent}`; the archived smoke command.sh retains its original launch argv.\n"
    text += "- Completion: every requested log contains `end of SimPoint interval`; nonempty final stats, generated config match baseline, SQLite integrity and closures, zero processes owned by this runner. Timeout terminates all of the workload process group; failures stop further launches.\n"
    text += "- Outputs: command.sh, gem5.log, config.ini/json, stats.txt, ideal-fec-btb.sqlite; validation.json; per-workload.csv and performance.png/pdf after all 11 complete.\n"
    text += "- Analysis: cycles and raw event counts are summed, speedup=baseline_cycles/ideal_cycles; GeoMean only after all 11 finish. Counterfactual metadata+actual_taken is descriptive and does not control execution.\n"
    text += "- Unknowns: no trustworthy x86 instruction seed, failed functional read, instructions outside the scanned FTQ range, unmatched demand requests, indirect/return dynamic targets. Visits include speculative BAC queries; source bits union prior selections of the current byte version. Unknown boundaries reduce oracle coverage and must be reported alongside performance.\n"
    text += "- Reproducibility: baseline commands supply only workload/config inputs; no baseline dynamic trace or direction sequence is read. manifest.json preserves the exact argv, baseline stats/config SHA256 and source state.\n"
    if not p.get("ideal_fec_btb_sql", True):
        text = text.replace("; SQLite visits/branches/selections/demands", "; final stats.txt only")
        text = text.replace("schema3 warmup_branches and bim_training required. ", "")
        text = text.replace("consumption/snapshot/training DB counts equal counters; exported hardware index and all saturating training transitions validated.",
                            "bimUnsupported=0; transition/index evidence comes from same-binary SQL-enabled directed validation, not this formal arm.")
        text = text.replace("all closures and DB integrity", "all counter closures and absence of ideal-fec-btb.sqlite files")
        text = text.replace("SQLite integrity and closures", "counter closures and absence of ideal-fec-btb.sqlite files")
        text = text.replace("stats.txt, ideal-fec-btb.sqlite", "stats.txt (SQLite disabled)")
        text = text.replace("; ready <= query <= decode <= commit where present", "")
        text += "- SQL disabled: no event-level timestamps/rows are emitted; DB integrity, row/stat correspondence and per-event timestamp checks are not applicable. Counters, visit lifecycle, metadata, BIM training and simulation path remain enabled.\n"
    (path / "EXPERIMENT.md").write_text(text)

def prepare(args):
    if not 1 <= args.jobs <= 11: raise ValueError("Concurrency must be 1..11")
    path = args.out.resolve()
    path.mkdir(parents=True, exist_ok=False)
    binpath = args.binary.resolve()
    cfg = args.config.resolve()
    points = (("benchbase-noop", 0),) if args.smoke else POINTS
    data = {"created": now(), "branch": subprocess.check_output(["git", "branch", "--show-current"], cwd=ROOT, text=True).strip(),
            "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "binary": str(binpath), "binary_sha256": sha(binpath), "config": str(cfg),
            "config_sha256": sha(cfg), "baseline": str(args.baseline.resolve()), "points": points,
            "warmup": 100000 if args.smoke else 10000000,
            "measurement": 500000 if args.smoke else 100000000,
            "timeout": 3600 if args.smoke else 86400, "jobs": 1 if args.smoke else args.jobs,
            "admission_scope": args.admission_scope,
            "smoke": args.smoke, "ideal_fec_bim": args.bim,
            "ideal_fec_btb_sql": not args.no_sql,
            "smoke_certificate": str(args.smoke_certificate.resolve()) if args.smoke_certificate else None,
            "tasks": []}
    registry = json.loads(args.baseline_registry.read_text())
    if registry["status"] != "validated" or registry["params"]["pdip_key_mode"] != BASELINE_KEY:
        raise ValueError("Reference baseline registry is not validated T0")
    data["baseline_registry"] = str(args.baseline_registry.resolve())
    data["baseline_binary_sha256"] = registry["binary_sha256"]
    data["performance_comparison_valid"] = registry["binary_sha256"] == data["binary_sha256"]
    # Source changes require a new baseline measurement. User authorized only
    # C: retain the old T0 commands/config as inputs, and block normalization.
    data["baseline_role"] = "matching measurement" if data["performance_comparison_valid"] else "configuration reference only; different binary"
    for item in registry["inputs"]:
        inp = Path(item["path"])
        if not inp.is_file() or inp.stat().st_size != item["size"] or sha(inp) != item["sha256"]:
            raise ValueError(f"Frozen workload input changed: {inp}")
    data["frozen_inputs"] = registry["inputs"]
    data["configuration_hashes"] = {str(x): sha(x) for x in cfg.parent.rglob("*.py")}
    for name, sid in points:
        b = Path(data["baseline"]) / name / "pdip" / f"simpoint-{sid}"
        validate(b, False)
        argv = shlex.split((b / "command.sh").read_text().strip())
        if len(argv) < 3 or not argv[1].startswith("--outdir="):
            raise ValueError(f"Unsupported baseline command {b}")
        target = path / name / "pdip" / f"simpoint-{sid}"
        argv[:3] = [str(binpath), "--outdir=" + str(target), str(cfg)]
        for flag, value in (("--warmup-insts", data["warmup"]), ("--measurement-insts", data["measurement"])):
            argv[argv.index(flag) + 1] = str(value)
        argv.append("--ideal-fec-btb")
        if args.bim:
            argv.append("--ideal-fec-bim")
        if args.no_sql:
            argv.append("--ideal-fec-btb-no-sql")
        data["tasks"].append({"workload": name, "sid": sid, "out": str(target), "argv": argv,
                              "baseline_stats_sha256": sha(b / "stats.txt"), "baseline_config_sha256": sha(b / "config.ini")})
    (path / "manifest.json").write_text(json.dumps(data, indent=2) + "\n")
    record(path, data, "planned")
    with (path / "EXPERIMENT.md").open("a") as f:
        f.write(f"\n- C implementation: ideal not-taken direct conditionals share one FT; predictor histories consumed by branch PC, squash reverses prediction order. Metadata hit lifecycle = four committed direction quadrants + squashed + unresolved-at-dump gauge. Schema2 actual_taken: -1 pending, -2 squashed, 0/1 committed.\n- Common baseline key: `{BASELINE_KEY}`; registry: `{data['baseline_registry']}`; baseline role: {data['baseline_role']}. Only C launches; historical binary cannot normalize this arm. Analysis rejects speedup unless binary SHA256 matches the registered measurement.\n- FEC stall metric: target PDIP `fecDecodeStallCycles` (cycles), never `decodeStallEvents`.\n")
    print(path)

def run(args):
    path = args.out.resolve(); p = json.loads((path / "manifest.json").read_text())
    admission = p.get("admission_scope", "global")
    if admission not in ("global", "experiment") or not 1 <= p["jobs"] <= 11:
        raise ValueError("Invalid saved concurrency/admission policy")
    if sha(p["binary"]) != p["binary_sha256"] or sha(p["config"]) != p["config_sha256"]:
        raise ValueError("Frozen executable/config changed")
    for name, expected in p["configuration_hashes"].items():
        if sha(name) != expected: raise ValueError(f"Frozen configuration changed: {name}")
    for item in p["frozen_inputs"]:
        st = Path(item["path"]).stat()
        if st.st_size != item["size"] or st.st_mtime_ns != item["mtime_ns"]:
            raise ValueError(f"Workload input changed since hashing: {item['path']}")
    if not p["smoke"]:
        if not p["smoke_certificate"]:
            raise ValueError("Formal run requires a smoke certificate")
        cert = json.loads(Path(p["smoke_certificate"]).read_text())
        if not cert.get("valid") or cert["binary_sha256"] != p["binary_sha256"]:
            raise ValueError("Formal run requires validated smoke with identical binary")
        if cert.get("ideal_fec_bim", False) != p.get("ideal_fec_bim", False):
            raise ValueError("Formal run requires smoke with the same FEC BIM mode")
        if cert.get("ideal_fec_btb_sql", True) != p.get("ideal_fec_btb_sql", True):
            raise ValueError("Formal run requires smoke with the same SQL mode")
    # Keep the precise statistic definitions and frozen-source provenance
    # added during preflight; regenerating the template discarded them.
    document = path / "EXPERIMENT.md"
    status = "smoke" if p["smoke"] else "running"
    text = document.read_text().replace("Status: `planned`", f"Status: `{status}`")
    document.write_text(text + f"\n- Actual runner start: {now()}; admission scope `{admission}`; jobs {p['jobs']}.\n")
    waiting = list(p["tasks"]); active = {}; finished = []
    def stop():
        for proc, _, _ in active.values():
            try: os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError: pass
        for proc, _, _ in active.values():
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL); proc.wait()
    def interrupted(*_):
        stop()
        raise RuntimeError("Runner interrupted; all own process groups stopped")
    signal.signal(signal.SIGTERM, interrupted); signal.signal(signal.SIGINT, interrupted)
    try:
        while waiting or active:
            if (waiting and len(active) < p["jobs"] and
                    (admission == "experiment" or process_count() < 11)):
                task = waiting.pop(0); target = Path(task["out"])
                target.mkdir(parents=True, exist_ok=False)
                (target / "command.sh").write_text(shlex.join(task["argv"]) + "\n")
                log = (target / "gem5.log").open("wb")
                proc = subprocess.Popen(task["argv"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                log.close(); active[proc.pid] = (proc, task, time.monotonic())
            for pid, (proc, task, start) in list(active.items()):
                if time.monotonic() - start > p["timeout"]:
                    os.killpg(pid, signal.SIGTERM)
                    try: proc.wait(timeout=5)
                    except subprocess.TimeoutExpired: os.killpg(pid, signal.SIGKILL); proc.wait()
                    raise RuntimeError(f"Timeout: {task['workload']}")
                if proc.poll() is not None:
                    del active[pid]
                    if proc.returncode: raise RuntimeError(f"Exit {proc.returncode}: {task['workload']}")
                    validate_arm(task["out"], p)
                    b = Path(p["baseline"]) / task["workload"] / "pdip" / f"simpoint-{task['sid']}"
                    check_matching(b, task["out"], p.get("ideal_fec_btb_sql", True))
                    finished.append(task["workload"])
            (path / "run-status.json").write_text(json.dumps({"updated": now(), "completed": finished,
                "total": len(p["tasks"]), "active": list(active), "queued": len(waiting),
                "admission_scope": admission, "global_gem5": process_count()}, indent=2) + "\n")
            if waiting or active: time.sleep(1)
    except BaseException as e:
        stop()
        (path / "failure.json").write_text(json.dumps({"time": now(), "error": str(e), "completed": finished}, indent=2) + "\n")
        raise
    validate_all(path)

def validate_all(path):
    p = json.loads((path / "manifest.json").read_text())
    rows = []
    for task in p["tasks"]:
        metrics = validate_arm(task["out"], p)
        if abs(metrics["instructions"] - p["measurement"]) > 12:
            raise ValueError(f"Wrong ROI instruction count: {metrics['instructions']}")
        rows.append({"workload": task["workload"], **metrics})
        check_matching(Path(p["baseline"]) / task["workload"] / "pdip" / f"simpoint-{task['sid']}", task["out"], p.get("ideal_fec_btb_sql", True))
    residual = []
    for proc in Path("/proc").iterdir():
        if proc.name.isdigit() and int(proc.name) != os.getpid():
            try:
                argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
                is_gem5 = Path(argv[0]).name.startswith("gem5.")
                is_runner = len(argv) > 2 and Path(argv[1]).name == Path(__file__).name and argv[2] == "run"
                if (is_gem5 or is_runner) and any(str(path) in x for x in argv):
                    residual.append(int(proc.name))
            except OSError: pass
    if residual: raise ValueError(f"Residual processes: {residual}")
    cert = {"valid": True, "completed": len(rows), "total": len(p["tasks"]), "end": now(),
            "binary_sha256": p["binary_sha256"], "ideal_fec_bim": p.get("ideal_fec_bim", False),
            "ideal_fec_btb_sql": p.get("ideal_fec_btb_sql", True),
            "metrics": rows, "residual_processes": residual}
    cert["performance_comparison_valid"] = p["performance_comparison_valid"]
    (path / "validation.json").write_text(json.dumps(cert, indent=2) + "\n")
    with (path / "EXPERIMENT.md").open("a") as f:
        sql_gate = "SQLite integrity/closures passed" if cert["ideal_fec_btb_sql"] else "SQLite disabled and no DB files; counter closures passed"
        f.write(f"\n## Acceptance evidence\n\n- End: {cert['end']}\n- Completed/total: {len(rows)}/{len(rows)}\n- Marker, config and stats gates: passed; {sql_gate}\n- Failures/retries: 0\n- Residual workload/runner processes: none (excluding current validator)\n")
    print(json.dumps({"valid": True, "completed": len(rows)}))
    return cert

def analyze(path):
    p = json.loads((path / "manifest.json").read_text())
    if p["smoke"] or len(p["tasks"]) != 11: raise ValueError("Performance analysis requires formal 11-workload scope")
    cert = validate_all(path)
    if not p["performance_comparison_valid"]:
        raise ValueError("Performance comparison requires T0 baseline measured with identical binary SHA256")
    rows = []
    for task, ideal in zip(p["tasks"], cert["metrics"]):
        base = validate(Path(p["baseline"]) / task["workload"] / "pdip" / f"simpoint-{task['sid']}", False)
        row = {"workload": task["workload"], "sid": task["sid"]}
        for k in ("cycles", "ipc", "fec_stall", "icache_miss"):
            row["baseline_" + k] = base[k]; row["ideal_" + k] = ideal[k]
        row["speedup"] = base["cycles"] / ideal["cycles"]
        row["cycle_reduction"] = 1 - ideal["cycles"] / base["cycles"]
        row.update({k: ideal[k] for k in FIELDS})
        row["cold_cond_ratio"] = ideal["coldCond"] / ideal["conditionalMissVisits"] if ideal["conditionalMissVisits"] else None
        rows.append(row)
    out = path / "analysis"; out.mkdir(exist_ok=True)
    with (out / "per-workload.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n"); w.writeheader(); w.writerows(rows)
    geo = math.exp(sum(math.log(r["speedup"]) for r in rows) / 11)
    (out / "aggregate.json").write_text(json.dumps({"speedup_geomean": geo,
        "raw_sums": {k: sum(r[k] for r in rows) for k in rows[0] if k in FIELDS or k.endswith("cycles") or k.endswith("fec_stall") or k.endswith("icache_miss")}}, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 4))
    ax.bar([r["workload"] for r in rows] + ["GeoMean"], [r["speedup"] for r in rows] + [geo])
    ax.axhline(1, color="black", linewidth=.8); ax.set_ylabel("baseline cycles / ideal cycles")
    ax.tick_params(axis="x", labelrotation=60); fig.tight_layout()
    for suffix in ("png", "pdf"): fig.savefig(out / ("performance." + suffix))
    plt.close(fig)
    labels = [r["workload"].replace("benchbase-", "") for r in rows]
    fig, axes = plt.subplots(3, 1, figsize=(12, 10))
    for ax, metric in zip(axes, ("ipc", "fec_stall", "icache_miss")):
        x = list(range(11))
        ax.bar([v - .2 for v in x], [r["baseline_" + metric] for r in rows], .4, label="baseline")
        ax.bar([v + .2 for v in x], [r["ideal_" + metric] for r in rows], .4, label="ideal")
        ax.set_xticks(x); ax.set_xticklabels(labels, rotation=45, ha="right")
        ax.set_ylabel(metric); ax.legend()
    fig.tight_layout()
    for suffix in ("png", "pdf"): fig.savefig(out / ("raw-metrics." + suffix))
    plt.close(fig)
    fig, axes = plt.subplots(3, 1, figsize=(12, 10))
    for ax, fields, title in zip(axes,
            (("metadataHits", "uncoveredIndirect", "uncoveredReturn", "uncoveredUnknown"),
             ("coldCond", "historyTaken", "historyNotTaken"),
             ("baseOnly", "maskOnly", "baseAndMask", "unknownSource")),
            ("BTB miss events by metadata coverage", "First conditional miss in each visit", "BTB miss visits by FEC source")):
        bottom = [0] * 12
        for k in fields:
            values = [r[k] for r in rows] + [sum(r[k] for r in rows)]
            ax.bar(labels + ["All (sum)"], values, bottom=bottom, label=k)
            bottom = [a + b for a, b in zip(bottom, values)]
        ax.set_title(title); ax.set_ylabel("count"); ax.tick_params(axis="x", labelrotation=45); ax.legend()
    fig.tight_layout()
    for suffix in ("png", "pdf"): fig.savefig(out / ("metadata-coverage." + suffix))
    plt.close(fig)

def raw(path):
    """Report the measured C arm without incompatible baseline normalization."""
    p = json.loads((path / "manifest.json").read_text())
    if p["smoke"] or len(p["tasks"]) != 11:
        raise ValueError("Raw formal report requires all 11 workloads")
    cert = validate_all(path)
    fields = FIELDS + (BIM_FIELDS if p.get("ideal_fec_bim", False) else [])
    out = path / "analysis"; out.mkdir(exist_ok=True)
    rows = [{"workload": t["workload"], "sid": t["sid"],
             **{k: m[k] for k in ("cycles", "ipc", "fec_stall", "icache_miss", "instructions", *fields)}}
            for t, m in zip(p["tasks"], cert["metrics"])]
    with (out / "per-workload-raw.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader(); writer.writerows(rows)
    (out / "raw-sums.json").write_text(json.dumps({
        "completed": 11, "normalized_performance": None,
        "baseline_role": p["baseline_role"],
        "raw_sums": {k: sum(r[k] for r in rows) for k in ("cycles", "fec_stall", "icache_miss", *fields)}}, indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = [r["workload"].replace("benchbase-", "") for r in rows]
    fig, axes = plt.subplots(4, 1, figsize=(12, 12))
    for ax, key in zip(axes, ("cycles", "ipc", "fec_stall", "icache_miss")):
        ax.bar(labels, [r[key] for r in rows]); ax.set_ylabel(key)
        ax.tick_params(axis="x", labelrotation=45)
    fig.tight_layout()
    for extension in ("png", "pdf"): fig.savefig(out / ("cycles-fec-stall." + extension))
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(12, 5)); bottom = [0] * 11
    for key in ("predTakenActualTaken", "predTakenActualNotTaken", "predNotTakenActualTaken",
                "predNotTakenActualNotTaken", "squashedMetadataHits", "unresolvedMetadataHits"):
        values = [r[key] for r in rows]
        ax.bar(labels, values, bottom=bottom, label=key)
        bottom = [a + b for a, b in zip(bottom, values)]
    ax.set_ylabel("ideal metadata hits"); ax.legend(fontsize=8)
    ax.tick_params(axis="x", labelrotation=45); fig.tight_layout()
    for extension in ("png", "pdf"): fig.savefig(out / ("hit-lifecycle." + extension))
    plt.close(fig)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("prepare", "run", "validate", "analyze", "raw"))
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--binary", type=Path, default=ROOT / "build/X86/gem5.fast")
    ap.add_argument("--config", type=Path, default=ROOT / "gem5-configs/svr-simpoint-run-x86.py")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--bim", action="store_true", help="Prepare BTB+BIM prewarming, rather than metadata only")
    ap.add_argument("--no-sql", action="store_true", help="Disable Ideal FEC-BTB SQLite event persistence")
    ap.add_argument("--smoke-certificate", type=Path)
    ap.add_argument("--baseline", type=Path, default=BASELINE)
    ap.add_argument("--baseline-registry", type=Path, default=ROOT / "results/prefetch_reproduction/01_baseline/registry/pdip-trigger-online-two-rounds-v2-20261005-154535.json")
    ap.add_argument("--jobs", type=int, default=11)
    ap.add_argument("--admission-scope", choices=("global", "experiment"), default="global",
                    help="Saved at prepare: global waits for host slots; experiment caps only this arm")
    args = ap.parse_args()
    if args.action == "prepare": prepare(args)
    elif args.action == "run": run(args)
    elif args.action == "validate": validate_all(args.out.resolve())
    elif args.action == "raw": raw(args.out.resolve())
    else: analyze(args.out.resolve())

if __name__ == "__main__": main()
