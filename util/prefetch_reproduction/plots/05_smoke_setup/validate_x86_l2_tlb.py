"""Validate final stats blocks and directed markers; generate correctness artifacts."""

import argparse
import csv
import json
from pathlib import Path


def final_stats(path):
    blocks = path.read_text().split("---------- Begin Simulation Statistics ----------")
    blocks = [b for b in blocks[1:] if "---------- End Simulation Statistics" in b]
    if not blocks:
        raise ValueError(f"No complete stats block: {path}")
    return {p[0]: float(p[1]) for line in blocks[-1].splitlines()
            if len(p := line.split()) >= 2 and not line.startswith(('#', '-'))}


def validate(out):
    rows = []
    for case in ("timing8", "timing0", "restore", "legacy"):
        directory = out / case
        log = (directory / "gem5.log").read_text()
        assert "X86 L2 TLB tests passed" in log, case
        translations = 14 if case == "timing0" else 16
        assert f"X86 L2 TLB PASS: {translations} translations" in log, case
        if case != "timing0":
            assert "X86 L2 pending lookup drained" in log, case
        if case == "legacy":
            assert "X86 L2 legacy checkpoint converted; new L2 is empty" in log
        config = json.loads((directory / "config.json").read_text())
        mmu = config["system"]["cpu"]["mmu"]
        assert mmu["itb"]["size"] == mmu["dtb"]["size"] == 2
        assert mmu["l2"]["size"] == 16 and mmu["l2"]["walker"] is None
        assert mmu["itb"]["next_level"] == mmu["dtb"]["next_level"]
        assert mmu["l2"]["lookup_latency"] == (0 if case == "timing0" else 8)
        stats = final_stats(directory / "stats.txt")

        def stat(tlb, field):
            return int(stats[f"system.cpu.mmu.{tlb}.{field}"])

        for tlb in ("itb", "dtb"):
            assert stat(tlb, "l2Lookups") == stat(tlb, "l2Hits") + stat(tlb, "l2Misses")
            assert stat(tlb, "l2Refills") == stat(tlb, "l2Hits") > 0
        assert stat("itb", "walks") == 1 and stat("dtb", "walks") == 2
        misses = sum(stat(t, "l2Misses") for t in ("itb", "dtb"))
        lookups = sum(stat(t, "l2Lookups") for t in ("itb", "dtb"))
        assert misses == 3
        assert sum(stat("l2", m + "Accesses") for m in ("rd", "wr", "ex")) == lookups
        assert sum(stat("l2", m + "Misses") for m in ("rd", "wr", "ex")) == misses
        assert stat("l2", "walks") == stat("l2", "l2Lookups") == 0
        assert lookups == (12 if case == "timing0" else 13)
        rows.append(dict(case=case, passed=1, translations=translations,
                         lookups=lookups, hits=lookups-misses, misses=misses,
                         itlb_walks=stat("itb", "walks"), dtlb_walks=stat("dtb", "walks")))
    for case in ("se-timing-on", "se-o3-on", "se-atomic-on", "se-timing-off",
                 "se-o3-off", "se-o3-prefetch"):
        directory = out / case
        log = (directory / "gem5.log").read_text()
        assert "Hello world!" in log and "exiting with last active thread context (code 0)" in log
        stats = final_stats(directory / "stats.txt")
        mmu = json.loads((directory / "config.json").read_text())["system"]["cpu"]["mmu"]
        lookups = hits = misses = 0
        for tlb in ("itb", "dtb"):
            values = {s: int(stats[f"system.cpu.mmu.{tlb}.{s}"])
                      for s in ("l2Lookups", "l2Hits", "l2Misses", "l2Refills", "walks")}
            assert values["l2Lookups"] == values["l2Hits"] + values["l2Misses"]
            assert values["l2Hits"] == values["l2Refills"]
            assert values["walks"] == 0
            lookups += values["l2Lookups"]
            hits += values["l2Hits"]
            misses += values["l2Misses"]
        if case.endswith("off"):
            assert "l2" not in mmu and lookups == 0
        else:
            assert mmu["l2"]["size"] == 32 and lookups > 0
            assert lookups == sum(int(stats[f"system.cpu.mmu.l2.{m}Accesses"])
                                  for m in ("rd", "wr", "ex"))
            assert misses == sum(int(stats[f"system.cpu.mmu.l2.{m}Misses"])
                                 for m in ("rd", "wr", "ex"))
        if case == "se-o3-prefetch":
            cpu = json.loads((directory / "config.json").read_text())["system"]["cpu"]
            pdip = cpu["icache"]["prefetcher"]["prefetchers"][1]
            assert pdip["virtual_targets"] and pdip["event_trigger_training"]
            assert not pdip["source_relative_target_encoding"]
            for index in (0, 1):
                assert stats[f"system.cpu.icache.prefetcher.prefetchers{index}.pfIssued"] > 0
        rows.append(dict(case=case, passed=1, translations="", lookups=lookups,
                         hits=hits, misses=misses, itlb_walks=0, dtlb_walks=0))
    with (out / "cases.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (out / "validation.json").write_text(json.dumps(dict(passed=True, cases=rows), indent=2) + "\n")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 3))
    ax.bar([r["case"] for r in rows], [r["passed"] for r in rows])
    ax.tick_params(axis="x", rotation=45)
    ax.set(ylabel="Correctness case passed", ylim=(0, 1.2),
           title="X86 shared L2 TLB correctness smoke")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(out / f"completion.{ext}")
    plt.close(fig)
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    validate(parser.parse_args().out)
