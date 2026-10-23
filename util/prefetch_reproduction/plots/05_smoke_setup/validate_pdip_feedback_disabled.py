#!/usr/bin/env python3
"""Check the production virtualization feedback policy and runtime early exit."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

from validate_pdip_metadata_record import PREFIX, function

MAIN = r"""
using P = gem5::prefetch::PriorityDirectedPrefetcher;
struct Params { bool target_encoding_usefulness_feedback, source_virtualization; };
bool policy(const Params &p) { return POLICY_EXPRESSION; }
int main() {
    std::puts("case,passed");
    for (bool virt : {false, true}) {
        for (bool requested : {false, true}) {
            const bool expected = requested && !virt;
            if (policy({requested, virt}) != expected) return 1;
            if (!virt) continue;
            for (bool installed : {false, true}) {
                P p; p.targetEncodingUsefulnessFeedback = policy({requested, virt});
                P::Entry entry; entry.metadataKey = {0x400000,0x1000,3,false};
                entry.targetEncodingBits = 8; entry.targets.push_back({7,0,2});
                entry.dirty = false;
                if (installed) p.feedbackEntry = &entry;
                auto measurement = p.createEntryMeasurement();
                measurement->metadataKey = entry.metadataKey; measurement->generation = 0;
                P::FecCorrelation correlation{entry.metadataKey.source,
                    p.targetAddress(entry, entry.targets[0], entry.metadataKey.source)};
                for (int delta : {-1, 1}) p.updateTargetConfidence(correlation, delta, measurement);
                if (entry.dirty || entry.targets[0].confidence != 2 ||
                    p.virtualStats.staleFeedback || p.virtualStats.pausedOperations ||
                    p.stats.targetEncodingConfidenceIncrements ||
                    p.stats.targetEncodingConfidenceDecrements ||
                    p.stats.targetEncodingConfidenceInvalidations) return 2;
                std::printf("virtual_requested_%u_local_%u_no_feedback_or_restore,1\n",
                            unsigned(requested), unsigned(installed));
            }
        }
    }
    std::puts("constructor_policy_preserves_nonvirtual_requested_setting,1");
}
"""

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[4]
    cpp_path = repo / "src/mem/cache/prefetch/pdip.cc"
    cfg_path = repo / "gem5-configs/util/cache_configs.py"
    cpp = cpp_path.read_text()
    expression = re.search(r"targetEncodingUsefulnessFeedback\(([^)]*)\)", cpp).group(1)
    tree = ast.parse(cfg_path.read_text())
    expressions = [n.value for n in ast.walk(tree) if isinstance(n, ast.keyword) and
                   n.arg == "target_encoding_usefulness_feedback"]
    assert len(expressions) == 1
    for virt in [False, True]:
        for requested in [False, True]:
            owner = SimpleNamespace(_pdip_source_virtualization=virt,
                _pdip_target_encoding_usefulness_feedback=requested)
            got = eval(compile(ast.Expression(expressions[0]), str(cfg_path), "eval"), {"self":owner})
            assert got == (requested and not virt)
    methods = '\n'.join(function(cpp, signature) for signature in [
        "Addr\nPriorityDirectedPrefetcher::targetAddress",
        "uint8_t\nPriorityDirectedPrefetcher::maxTargetConfidence",
        "void\nPriorityDirectedPrefetcher::updateTargetConfidence"])
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=False)
    source = out / "feedback-disabled.cc"
    source.write_text(PREFIX + "\nnamespace gem5::prefetch {\n" + methods + "\n}\n" +
                      MAIN.replace("POLICY_EXPRESSION", expression))
    command = ["/usr/bin/g++","-std=c++17","-O1","-g","-fsanitize=address,undefined",
               "-fno-omit-frame-pointer","-Isrc","-Iinclude","-Ibuild/X86","-Iext",
               str(source),"-o",str(out/"feedback-disabled")]
    build = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=120)
    (out/"build.log").write_text(build.stdout+build.stderr)
    result = dict(passed=False, compile_exit=build.returncode, command=command,
                  source_sha256={str(p.relative_to(repo)):hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in [cpp_path,cfg_path]},
                  limits="Production constructor expression, Python configuration expression and confidence-update body; stub lookup/restore; no CPU timing. A restore attempt throws.")
    if build.returncode == 0:
        run = subprocess.run([str(out/"feedback-disabled")],capture_output=True,text=True,timeout=30)
        (out/"test.log").write_text(run.stdout+run.stderr)
        result.update(passed=run.returncode==0,test_exit=run.returncode)
        (out/"cases.csv").write_text(run.stdout)
    (out/"validation.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))
    return 0 if result["passed"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
