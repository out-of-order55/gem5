#!/usr/bin/env python3
"""Input layout and migration regression tests, without gem5 processes."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import common

WORKLOAD = "benchbase-tpcc2.no_security_features"
KEY = "benchbase-tpcc"


class WorkloadPathsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patcher = patch.object(common, "PAPER_CKPT_ROOT", self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def file(self, relative, text=""):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_migrated_simpoint_and_selected_sid(self):
        parent = f"checkpoints/simpoint/amd64-java/{KEY}"
        self.file(parent + "/cpt.SimPoint0/m5.cpt")
        target = self.file(parent + "/cpt.SimPoint2/m5.cpt")
        cluster = self.file(f"simpoints/clusters/amd64-java/{KEY}/results.simpts")
        self.file(f"simpoints/clusters/amd64-java/{KEY}/results.weights", "0.4 0\n0.6 2\n")
        common.prepare_paper_inputs(self.root / "out", [WORKLOAD])
        command = common.command_for_paper(self.root / "out", WORKLOAD, "pdip",
            self.root / "unused", self.root / "unused", 512, 8, 8192, "lru",
            False, simpoint_id=2)
        checkpoint_arg = Path(command[command.index("--checkpoint-dir") + 1])
        cluster_arg = Path(command[command.index("--simpoint-dir") + 1])
        self.assertEqual(checkpoint_arg / KEY / "cpt.SimPoint2/m5.cpt", target)
        self.assertEqual(cluster_arg / KEY / "results.simpts", cluster)
        self.assertEqual(common.weights(WORKLOAD), {0: 0.4, 2: 0.6})

    def test_migrated_functional_layout(self):
        path = self.file(f"checkpoints/functional/amd64-java/{KEY}/m5.cpt")
        self.assertEqual(common.checkpoint_source(WORKLOAD, "functional"), path.parent)

    def test_migrated_images_never_fall_back_during_partial_copy(self):
        kernel = self.file("kernel/amd64-java/kernel")
        (self.root / "disk/amd64-java").mkdir(parents=True)
        self.assertEqual(common._workload_input(WORKLOAD, "vmlinux-final"), kernel)
        self.assertEqual(common._workload_input(WORKLOAD, "ubuntu-image-new_x86_octane.img"),
                         self.root / "disk/amd64-java/disk.img")

    def test_legacy_checkout_override(self):
        path = self.file(f"results/amd64-java/simpoint-checkpoints/{KEY}/cpt.SimPoint0/m5.cpt")
        kernel = self.file("wkdir/amd64-java/kernel")
        self.assertEqual(common.checkpoint_source(WORKLOAD), path.parent)
        self.assertEqual(common._workload_input(WORKLOAD, "vmlinux-final"), kernel)

    def test_direct_paper_bundle(self):
        path = self.file(f"{WORKLOAD}/cpt.paper/m5.cpt")
        image = self.file("boot/ubuntu-image-new_x86_octane.img")
        self.assertEqual(common.checkpoint_source(WORKLOAD), path.parent)
        self.assertEqual(common._workload_input(WORKLOAD, image.name), image)

    def test_explicit_missing_workload_is_error(self):
        with self.assertRaisesRegex(RuntimeError, "missing checkpoints"):
            common.run_configs(self.root / "out", ["fdip"], workloads=[WORKLOAD],
                               dry_run=True)


if __name__ == "__main__":
    unittest.main()
