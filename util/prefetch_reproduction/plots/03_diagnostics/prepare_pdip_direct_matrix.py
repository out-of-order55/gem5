#!/usr/bin/env python3
"""Freeze the requested noop/smallbank direct-L2 PDIP comparison; never launch it."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    root, reference = args.root.resolve(), args.reference.resolve()
    if not (root / "EXPERIMENT.md").is_file() or (root / "run-status.json").exists():
        parser.error("prepare an unused experiment document first")
    for folder in ("runtime", "binary", "source-evidence", "validation"):
        (root / folder).mkdir(exist_ok=True)
    config = root / "configuration"
    config.mkdir(exist_ok=False)
    shutil.copy2(repo / "gem5-configs/svr-simpoint-run-x86.py", config)
    shutil.copytree(repo / "gem5-configs/util", config / "util", ignore=shutil.ignore_patterns("__pycache__"))
    scripts = ("run_pdip_virtual_matrix.py", "analyze_pdip_virtual_matrix.py",
               "analyze_pdip_virtual_pair.py")
    for script in scripts:
        shutil.copy2(Path(__file__).parent / script, root / "runtime" / script)
    shutil.copy2(repo / "build/X86/gem5.fast", root / "binary/gem5.fast")
    old = json.loads((reference / "manifest.json").read_text())
    workloads = {"benchbase-noop", "benchbase-smallbank"}
    runs = []
    for entry in old["runs"]:
        if entry["workload"] not in workloads:
            continue
        row = dict(entry)
        output = root / "formal" / entry["workload"] / entry["arm"] / f"simpoint-{entry['sid']}"
        command = [arg.replace(str(reference), str(root)) for arg in entry["command"]]
        if "--pdip-local-entries" in command:
            command[command.index("--pdip-local-entries") + 1] = "512"
        else:
            command += ["--pdip-local-entries", "512"]
        row.update(run_output=str(output), command=command)
        runs.append(row)
    manifest = dict(workloads=[w for w in old["workloads"] if w["workload"] in workloads],
                    warmup=1000000, measurement=10000000, timeout=24000,
                    authorized_jobs=16, local_entries=512, direct_l2_issue=True, runs=runs)
    if len(runs) != 4:
        raise ValueError("expected exactly four requested tasks")
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    # Reuse the user-selected quick checkpoint paths; do not rehash external disk/checkpoints.
    (root / "validation/external-inputs.json").write_text("[]\n")
    (root / "scope.json").write_text(json.dumps(manifest["workloads"], indent=2) + "\n")
    snapshot = root / "source-evidence/files"
    names = subprocess.check_output(["git", "diff", "HEAD", "--name-only", "--", "src", "gem5-configs"], cwd=repo, text=True).splitlines()
    for name in names:
        source = repo / name
        if source.is_file():
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    (root / "source-evidence/source-sha256.json").write_text(json.dumps(
        {name: digest(repo / name) for name in names if (repo / name).is_file()}, indent=2) + "\n")
    for label, extra in (("index.patch", ["--cached"]), ("worktree.patch", [])):
        (root / "source-evidence" / label).write_bytes(subprocess.check_output(
            ["git", "diff", "--binary", *extra, "--", "src", "gem5-configs"], cwd=repo))
    command = ["bash", str(repo / "util/prefetch_reproduction/run_experiment.sh"), "run",
               "--out", str(root), "--expected-runs", "4", "--jobs", "16", "--wall-timeout", "28800",
               "--", "python3", str(root / "runtime/run_pdip_virtual_matrix.py"), "--root", str(root), "--jobs", "16"]
    (root / "start-comparison.sh").write_text("#!/bin/sh\nset -eu\nexec " + shlex.join(command) + "\n")
    ready = dict(ready=False, repo=str(repo), binary_sha256=digest(root / "binary/gem5.fast"),
                 reason="awaiting current-binary smoke validation; formal runner not launched")
    (root / "validation/launch-readiness.json").write_text(json.dumps(ready, indent=2) + "\n")
    files = [root / "manifest.json", root / "scope.json", root / "start-comparison.sh",
             root / "validation/external-inputs.json", *config.rglob("*.py"), *(root / "runtime").glob("*.py")]
    (root / "validation/input-sha256.json").write_text(json.dumps(
        {str(path.relative_to(root)): digest(path) for path in files}, indent=2) + "\n")
    print(json.dumps(dict(root=str(root), tasks=len(runs), ready=False, command=shlex.join(command)), indent=2))


if __name__ == "__main__":
    main()
