"""Damage a real directed-run copy and ensure BIM evidence is rejected."""
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

import validate_fec_btb_bim as checker


@unittest.skipUnless(os.environ.get("FEC_BIM_VALIDATION_REFERENCE"),
                     "Set FEC_BIM_VALIDATION_REFERENCE to a verified directed run")
class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name)
        reference = Path(os.environ["FEC_BIM_VALIDATION_REFERENCE"])
        for name in ("config.ini", "config.json", "stats.txt"):
            shutil.copy2(reference / name, self.out / name)
        # gem5 can leave committed data in the WAL at process exit. Snapshot
        # through SQLite rather than copying the main file without its WAL.
        with sqlite3.connect(f"file:{reference / 'ideal-fec-btb.sqlite'}?mode=ro",
                             uri=True) as source:
            with sqlite3.connect(self.out / "ideal-fec-btb.sqlite") as target:
                source.backup(target)

    def tearDown(self):
        self.temp.cleanup()

    def sql(self, text):
        with sqlite3.connect(self.out / "ideal-fec-btb.sqlite") as db:
            db.execute(text)

    def reject(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            checker.validate(self.out, directed=True)

    def test_real_evidence_passes(self):
        self.assertEqual(checker.validate(self.out, directed=True)["status"], "validated")

    def test_missing_counter_is_invalid(self):
        path = self.out / "stats.txt"
        path.write_text("\n".join(line for line in path.read_text().splitlines()
                                   if ".bimTrainingUpdates " not in line))
        self.reject("Missing/invalid BIM field")

    def test_missing_config_instance_is_invalid(self):
        path = self.out / "config.ini"
        path.write_text(path.read_text().replace("enableIdealFecBim=true", "enableIdealFecBim=false"))
        self.reject("configured BIM instance")

    def test_old_schema_is_invalid(self):
        self.sql("UPDATE metadata SET value='2' WHERE key='schema'")
        self.reject("requires schema3")

    def test_counter_without_db_consumption_is_invalid(self):
        self.sql("UPDATE branches SET bim_used=0 WHERE bim_used=1")
        self.reject("consumption row closure")

    def test_commit_transition_is_required(self):
        self.sql("UPDATE bim_training SET after_counter=9")
        self.reject("training transition invalid")

    def test_training_epoch_is_required(self):
        self.sql("UPDATE bim_training SET epoch=-1")
        self.reject("training row closure")

    def test_real_hardware_index_is_required(self):
        self.sql("UPDATE warmup_branches SET bim_index=bim_index+1 WHERE bim_valid=1")
        self.reject("index/hash mismatch")

    def test_only_conditional_fallback_consumes_bim(self):
        self.sql("UPDATE branches SET type=5 WHERE bim_used=1")
        self.reject("outside conditional FEC fallback")


if __name__ == "__main__":
    unittest.main()
