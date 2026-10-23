#!/usr/bin/env python3
"""Reproduce unchanged-payload dirtying using production confidence/packing methods."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from validate_pdip_metadata_record import PREFIX, function


MAIN = r'''
using P = gem5::prefetch::PriorityDirectedPrefetcher;
int main() {
    try {
        P p;
        P::Entry entry;
        entry.metadataKey = {0x400000, 0x1000, 3, false};
        entry.nru = false;
        entry.targetEncodingBits = 8;
        entry.targets.push_back({7, 0, 3});
        entry.measurement = p.createEntryMeasurement();
        entry.measurement->metadataKey = entry.metadataKey;
        entry.measurement->generation = entry.generation;
        p.feedbackEntry = &entry;
        std::puts("case,payload_changed,dirty");
        for (bool absent : {false, true}) {
            entry.dirty = false;
            const auto before = p.packMetadata(entry);
            P::FecCorrelation correlation{entry.metadataKey.source,
                absent ? 0x900000 : p.targetAddress(entry, entry.targets[0],
                                                   entry.metadataKey.source)};
            p.updateTargetConfidence(correlation, 1, entry.measurement);
            const bool changed = p.packMetadata(entry).bytes != before.bytes;
            if (changed || !entry.dirty || entry.targets[0].confidence != 3)
                throw std::runtime_error("unexpected dirty trace");
            std::printf("%s,%u,%u\n", absent ? "absent_target" : "saturated_confidence",
                        unsigned(changed), unsigned(entry.dirty));
        }
    } catch (const std::exception &e) {
        std::fprintf(stderr, "FAIL %s\n", e.what());
        return 1;
    }
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cxx", default="/usr/bin/g++")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    paths = [repo / "src/mem/cache/prefetch/pdip.cc",
             repo / "src/mem/cache/prefetch/pdip_virtual.cc"]
    pdip, virtual = (p.read_text() for p in paths)
    methods = function(virtual, "PdipMetadataRecord\nPriorityDirectedPrefetcher::packMetadata")
    for signature in ("Addr\nPriorityDirectedPrefetcher::targetAddress",
                      "uint8_t\nPriorityDirectedPrefetcher::maxTargetConfidence",
                      "void\nPriorityDirectedPrefetcher::updateTargetConfidence"):
        methods += "\n" + function(pdip, signature)
    args.out.mkdir(parents=True, exist_ok=False)
    cpp = args.out / "feedback-dirty.cc"
    cpp.write_text(PREFIX + "\nnamespace gem5::prefetch {\n" + methods + "\n}\n" + MAIN)
    binary = (args.out / "feedback-dirty").resolve()
    command = [args.cxx, "-std=c++17", "-O1", "-g", "-fsanitize=address,undefined",
               "-fno-omit-frame-pointer", "-Isrc", "-Iinclude", "-Ibuild/X86", "-Iext",
               str(cpp.resolve()), "-o", str(binary)]
    build = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=120)
    (args.out / "build.log").write_text(build.stdout + build.stderr)
    result = dict(compile_exit=build.returncode, command=command, passed=False,
                  source_sha256={str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
                  limits="Actual confidence/packing methods; single live matching generation; stub lookup; no timing or workload incidence.")
    if build.returncode == 0:
        run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
        (args.out / "test.log").write_text(run.stdout + run.stderr)
        result.update(exit_code=run.returncode, passed=run.returncode == 0, output=run.stdout)
        if run.returncode == 0:
            (args.out / "trace.csv").write_text(run.stdout)
    (args.out / "validation.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
