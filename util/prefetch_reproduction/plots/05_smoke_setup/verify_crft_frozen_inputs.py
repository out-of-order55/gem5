#!/usr/bin/env python3
"""Record and check frozen CRFT artifacts and external workload identities."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def identity(path):
    metadata = path.stat()
    return {"size": metadata.st_size, "mtime_ns": metadata.st_mtime_ns,
            "sha256": sha256(path)}


def capture(root):
    files = {}
    for directory in ("binary", "configuration", "runtime", "inputs", "source-untracked"):
        for path in sorted((root / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                files[str(path.relative_to(root))] = sha256(path)
    for name in ("launch.sh", "source-built.patch", "source-status.txt"):
        files[name] = sha256(root / name)
    external = set()
    for workload in json.loads((root / "input-paths.json").read_text())["workloads"]:
        external.update((Path(workload["kernel"]), Path(workload["disk"])))
        external.update(path for path in Path(workload["checkpoint"]).rglob("*") if path.is_file())
        simpoints = Path(workload["simpoint_dir_argument"]) / workload["gem5_workload"]
        external.update(path for path in simpoints.rglob("*") if path.is_file())
    identities = {}
    for path in sorted(external):
        print(f"hash input {path}", flush=True)
        identities[str(path.resolve())] = identity(path)
    manifest = {"files": files, "external_inputs": identities,
                "binary_sha256": files["binary/gem5.fast"]}
    (root / "frozen-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (root / "binary/SHA256SUMS").write_text(manifest["binary_sha256"] + "  gem5.fast\n")


def verify(root):
    manifest = json.loads((root / "frozen-manifest.json").read_text())
    for relative, checksum in manifest["files"].items():
        if sha256(root / relative) != checksum:
            raise ValueError(f"frozen artifact changed: {relative}")
    for source, expected in manifest["external_inputs"].items():
        path = Path(source)
        metadata = path.stat()
        if metadata.st_size != expected["size"] or metadata.st_mtime_ns != expected["mtime_ns"]:
            raise ValueError(f"external input identity changed: {source}")
    # External content is hashed at preparation; launches reject changed size/mtime.
    smoke = json.loads((root / "smoke-validation.json").read_text())
    if smoke["status"] != "passed" or smoke["binary_sha256"] != manifest["binary_sha256"]:
        raise ValueError("same-binary smoke validation is required")
    processes = subprocess.check_output(["ps", "-eo", "args="], text=True).splitlines()
    residual = [line for line in processes if str(root) in line and
                (line.startswith("python3 ") and "run_prefetchers.py" in line
                 or line.startswith(str(root / "binary/gem5.fast")))]
    if residual:
        raise ValueError(f"experiment processes remain: {residual}")
    print(json.dumps({"status": "passed", "binary_sha256": manifest["binary_sha256"],
                      "external_inputs": len(manifest["external_inputs"])}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.capture:
        capture(root)
    else:
        verify(root)


if __name__ == "__main__":
    main()
