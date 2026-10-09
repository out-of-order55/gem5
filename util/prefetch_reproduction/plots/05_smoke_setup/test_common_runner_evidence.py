#!/usr/bin/env python3
"""Exercise runner success, failure and timeout evidence without launching gem5."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import common


class RunnerEvidence(unittest.TestCase):
    def setUp(self):
        common._stop_event.clear()

    def run_case(self, source, timeout=5):
        with tempfile.TemporaryDirectory(prefix="crft-runner-evidence-") as temporary:
            output = Path(temporary)
            run = output / "synthetic" / "crft" / "simpoint-0"
            argv = [sys.executable, "-c", source, str(run)]
            with patch.object(common, "command_for_paper", return_value=argv):
                success = common._run_paper_job(
                    output, "synthetic", "crft", output, output,
                    512, 8, 8192, "lru", False, timeout, False, test_insts=100,
                )
            status = json.loads((run / "exit-status.json").read_text())
            self.assertEqual(json.loads((run / "command.json").read_text()), argv)
            self.assertEqual(status["complete"], success)
            self.assertGreater(status["wall_seconds"], 0)
            self.assertFalse(status["cancelled"])
            self.assertFalse(common._active_processes)
            self.assertTrue((run / "process.json").is_file())
            self.assertTrue((run / "time.txt").is_file())
            return status

    def test_success(self):
        status = self.run_case(
            "from pathlib import Path; import sys; "
            "Path(sys.argv[1], 'stats.txt').write_text('test stats'); "
            "print('end of short instruction test')"
        )
        self.assertTrue(status["complete"])
        self.assertEqual(status["exit_code"], 0)
        self.assertFalse(status["timed_out"])

    def test_failure(self):
        status = self.run_case("import sys; sys.exit(7)")
        self.assertFalse(status["complete"])
        self.assertEqual(status["exit_code"], 7)
        self.assertFalse(status["timed_out"])

    def test_timeout(self):
        status = self.run_case("import time; time.sleep(60)", timeout=0.1)
        self.assertFalse(status["complete"])
        self.assertNotEqual(status["exit_code"], 0)
        self.assertTrue(status["timed_out"])


if __name__ == "__main__":
    unittest.main()
