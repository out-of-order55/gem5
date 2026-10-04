#!/usr/bin/env python3
"""Unit and source-alignment checks for the seven active PDIP keys."""

from __future__ import annotations

from pathlib import Path
import unittest

from analyze_insight1_trigger_context import KEY_FIELDS, key_for


ROOT = Path(__file__).resolve().parents[4]
PDIP_CC = ROOT / "src/mem/cache/prefetch/pdip.cc"
RUNNER = ROOT / "util/prefetch_reproduction/run_prefetchers.py"


class PdipKeyModeTest(unittest.TestCase):
    def test_online_field_mapping_matches_replay(self) -> None:
        self.assertEqual(KEY_FIELDS["T0"], ("trigger_addr",))
        self.assertEqual(KEY_FIELDS["T0C"], ("trigger_addr", "cause"))
        self.assertEqual(KEY_FIELDS["T1a"], ("trigger_addr", "cfi_type"))
        self.assertEqual(KEY_FIELDS["T1b"],
                         ("trigger_addr", "predicted_successor"))
        self.assertEqual(KEY_FIELDS["T1"],
                         ("trigger_addr", "cfi_type", "predicted_successor"))
        self.assertEqual(KEY_FIELDS["T2"], KEY_FIELDS["T1"] + ("previous_cfi1",))
        self.assertEqual(KEY_FIELDS["T3"], KEY_FIELDS["T2"] + ("previous_cfi2",))

    def test_each_context_field_changes_only_its_key(self) -> None:
        base = {
            "valid_trigger": 1, "trigger_addr": 0x100, "cause": "last_taken",
            "cfi_type": 1, "predicted_successor": 0x300,
            "previous_cfi1": 0x400, "previous_cfi2": 0x500,
        }
        changed = {
            "cause": "resteer", "cfi_type": 2,
            "predicted_successor": 0x340, "previous_cfi1": 0x440,
            "previous_cfi2": 0x540,
        }
        for level in ("T0", "T0C", "T1a", "T1b", "T1", "T2", "T3"):
            left = key_for(base, level)
            right = key_for({**base, **changed}, level)
            self.assertEqual(len(left), len(KEY_FIELDS[level]))
            self.assertEqual(len(right), len(KEY_FIELDS[level]))
            self.assertEqual(left == right, level == "T0")

    def test_cxx_and_runner_expose_all_modes(self) -> None:
        source = PDIP_CC.read_text(encoding="utf-8")
        runner = RUNNER.read_text(encoding="utf-8")
        for mode in ("t0c-context", "t1a-context", "t1b-context"):
            self.assertIn(mode, source)
            self.assertIn(mode, runner)
        key_body = source[source.index("PriorityDirectedPrefetcher::predictorKey"):
                           source.index("PriorityDirectedPrefetcher::lookupKey")]
        self.assertIn("state.cause", source[source.index("lookupKey"):
                                               source.index("trainingKey")])
        self.assertIn("TriggerCause cause", key_body)
        self.assertNotIn("miss.pc", key_body)
        self.assertNotIn("pathHash", key_body)


if __name__ == "__main__":
    unittest.main()
