"""Negative tests for acceptance gates: absent fields never become zero."""
import tempfile
import json
import unittest
from pathlib import Path
import run_ideal_fec_btb as experiment


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name)
        base = experiment.BASELINE / "benchbase-noop/pdip/simpoint-0"
        self.cfg = experiment.ini(base / "config.ini")
        self.core = "board.processor.cores1.core"
        self.cfg[self.core + ".branchPred"]["enableIdealFecBtb"] = "true"
        self.data = experiment.stats(base / "stats.txt")
        self.json_config = json.loads((base / "config.json").read_text())
        self.json_config["board"]["processor"]["cores"][1]["core"]["branchPred"]["enableIdealFecBtb"] = True
        self.prefix = self.core + ".branchPred.idealFecBtb."
        self.data.update({self.prefix + k: 0 for k in experiment.FIELDS})
        (self.out / "gem5.log").write_text("end of SimPoint interval\n")

    def tearDown(self):
        self.temp.cleanup()

    def write(self):
        with (self.out / "config.ini").open("w") as f:
            self.cfg.write(f)
        (self.out / "config.json").write_text(json.dumps(self.json_config))
        (self.out / "stats.txt").write_text(
            "---------- Begin Simulation Statistics ----------\n" +
            "\n".join(f"{k} {v}" for k, v in self.data.items()) +
            "\n---------- End Simulation Statistics ----------\n")

    def test_missing_counter_is_invalid(self):
        del self.data[self.prefix + "metadataHits"]
        self.write()
        with self.assertRaisesRegex(ValueError, "Missing/invalid field"):
            experiment.validate(self.out, require_activity=False)

    def test_wrong_configured_core_is_invalid(self):
        self.cfg[self.core + ".branchPred"]["enableIdealFecBtb"] = "false"
        self.cfg["board.processor.cores0.core.branchPred"]["enableIdealFecBtb"] = "true"
        self.write()
        with self.assertRaisesRegex(ValueError, "configured instance"):
            experiment.validate(self.out, require_activity=False)

    def test_miss_visit_closure_is_required(self):
        self.data[self.prefix + "btbMissVisits"] = 1
        self.write()
        with self.assertRaisesRegex(ValueError, "visit closure"):
            experiment.validate(self.out, require_activity=False)

    def test_history_closure_is_required(self):
        self.data[self.prefix + "conditionalMissVisits"] = 1
        self.write()
        with self.assertRaisesRegex(ValueError, "history closure"):
            experiment.validate(self.out, require_activity=False)

    def test_source_closure_is_required(self):
        for k in ("fecVisits", "branchVisits", "btbMissVisits"):
            self.data[self.prefix + k] = 1
        self.write()
        with self.assertRaisesRegex(ValueError, "Source closure"):
            experiment.validate(self.out, require_activity=False)

    def test_completion_marker_is_required(self):
        self.write()
        (self.out / "gem5.log").write_text("end of warmup\n")
        with self.assertRaisesRegex(ValueError, "completion marker"):
            experiment.validate(self.out, require_activity=False)

    def test_every_miss_event_has_coverage_class(self):
        self.data[self.prefix + "btbMissEvents"] = 1
        self.write()
        with self.assertRaisesRegex(ValueError, "coverage closure"):
            experiment.validate(self.out, require_activity=False)

    def test_last_complete_stats_block(self):
        p = self.out / "stats.txt"
        p.write_text("Begin Simulation Statistics\ncycles 20\nEnd Simulation Statistics\n"
                     "Begin Simulation Statistics\ncycles 90\nEnd Simulation Statistics\n"
                     "Begin Simulation Statistics\ncycles 999\n")
        self.assertEqual(experiment.stats(p)["cycles"], 90)

    def test_unaccounted_metadata_hit_is_invalid(self):
        for key in ("fecVisits", "branchVisits", "btbMissVisits", "btbMissEvents", "baseOnly", "metadataHits", "predictedTaken"):
            self.data[self.prefix + key] = 1
        self.write()
        with self.assertRaisesRegex(ValueError, "Metadata lifecycle closure"):
            experiment.validate(self.out, require_activity=False)

    def test_json_wrong_key_is_invalid(self):
        self.json_config["board"]["cache_hierarchy"]["l1icaches"][1]["prefetcher"]["prefetchers"][1]["pdip_key_mode"] = "baseline"
        self.write()
        with self.assertRaisesRegex(ValueError, "JSON PDIP mismatch"):
            experiment.validate(self.out, require_activity=False)

    def disable_sql(self):
        self.cfg[self.core + ".branchPred"]["idealFecBtbSql"] = "false"
        self.json_config["board"]["processor"]["cores"][1]["core"]["branchPred"]["idealFecBtbSql"] = False

    def test_no_sql_keeps_counter_gates_without_database(self):
        self.disable_sql()
        self.write()
        result = experiment.validate(self.out, require_activity=False, sql=False)
        self.assertIsNone(result["epoch"])
        self.assertGreater(result["cycles"], 0)

    def test_no_sql_does_not_hide_missing_counter(self):
        self.disable_sql()
        del self.data[self.prefix + "metadataHits"]
        self.write()
        with self.assertRaisesRegex(ValueError, "Missing/invalid field"):
            experiment.validate(self.out, require_activity=False, sql=False)

    def test_no_sql_does_not_hide_lifecycle_failure(self):
        self.disable_sql()
        for key in ("fecVisits", "branchVisits", "btbMissVisits", "btbMissEvents", "baseOnly", "metadataHits", "predictedTaken"):
            self.data[self.prefix + key] = 1
        self.write()
        with self.assertRaisesRegex(ValueError, "Metadata lifecycle closure"):
            experiment.validate(self.out, require_activity=False, sql=False)

    def test_no_sql_requires_matching_json_flag(self):
        self.disable_sql()
        self.json_config["board"]["processor"]["cores"][1]["core"]["branchPred"]["idealFecBtbSql"] = True
        self.write()
        with self.assertRaisesRegex(ValueError, "SQL mode mismatch"):
            experiment.validate(self.out, require_activity=False, sql=False)

    def test_no_sql_rejects_existing_database(self):
        self.disable_sql()
        self.write()
        (self.out / "ideal-fec-btb.sqlite").touch()
        with self.assertRaisesRegex(ValueError, "SQLite artifacts"):
            experiment.validate(self.out, require_activity=False, sql=False)

    def test_no_sql_bim_accepts_manifest_string_path(self):
        self.disable_sql()
        self.cfg[self.core + ".branchPred"]["enableIdealFecBim"] = "true"
        self.json_config["board"]["processor"]["cores"][1]["core"]["branchPred"]["enableIdealFecBim"] = True
        self.data.update({self.prefix + k: 0 for k in experiment.BIM_FIELDS})
        self.write()
        manifest = {"smoke": False, "ideal_fec_bim": True, "ideal_fec_btb_sql": False}
        self.assertEqual(experiment.validate_arm(str(self.out), manifest)["bimUnsupported"], 0)


if __name__ == "__main__":
    unittest.main()
