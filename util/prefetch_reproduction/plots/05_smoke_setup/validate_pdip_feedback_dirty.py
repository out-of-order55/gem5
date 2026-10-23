#!/usr/bin/env python3
"""Check confidence payload changes and dirty state with production methods."""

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
        unsigned checks = 0;
        for (unsigned test = 0; test < 9; ++test) {
            const bool absent = test == 1;
            const bool initially_dirty = test == 7;
            const bool stale = test == 8;
            const int delta = test == 2 ? 0 :
                (test == 4 || test == 5 || test == 6 ? -1 : 1);
            const unsigned initial_confidence = test == 3 || test == 4 ? 2 :
                (test == 5 ? 1 : (test == 6 ? 0 : 3));
            entry.targets.clear();
            entry.targetEncodingBits = 8;
            entry.targets.push_back({7, 0, uint8_t(initial_confidence)});
            entry.dirty = initially_dirty;
            const auto before = p.packMetadata(entry);
            P::FecCorrelation correlation{entry.metadataKey.source,
                absent ? 0x900000 : p.targetAddress(entry, entry.targets[0],
                                                   entry.metadataKey.source)};
            auto measurement = std::make_shared<P::Measurement>(*entry.measurement);
            if (stale) --measurement->generation;
            p.updateTargetConfidence(correlation, delta, measurement);
            const bool changed = p.packMetadata(entry).bytes != before.bytes;
            const bool expected_change = test >= 3 && test <= 6;
            if (changed != expected_change || entry.dirty != (expected_change || initially_dirty) ||
                ((test == 5 || test == 6) && !entry.targets.empty()) ||
                (test == 3 && entry.targets[0].confidence != 3) ||
                (test == 4 && entry.targets[0].confidence != 1))
                throw std::runtime_error("unexpected dirty trace");
            const char *names[] = {"saturated_confidence", "absent_target", "zero_delta",
                "increment", "decrement", "invalidate_one", "invalidate_zero",
                "preserve_dirty", "stale_generation"};
            std::printf("%s,%u,%u\n", names[test],
                        unsigned(changed), unsigned(entry.dirty));
            ++checks;
        }
        if (p.virtualStats.staleFeedback != 1 || checks != 9)
            throw std::runtime_error("feedback closure");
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
