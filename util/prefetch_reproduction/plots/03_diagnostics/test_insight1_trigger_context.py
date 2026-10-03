#!/usr/bin/env python3
"""Small deterministic tests for the trigger-context replay helpers."""

from __future__ import annotations

import unittest

from analyze_insight1_trigger_context import key_for, replay, summarize


def event(index: int, target: int, successor: int, previous: int) -> dict[str, object]:
    return {
        "workload": "synthetic",
        "simpoint": "simpoint-0",
        "event_id": index,
        "epoch": index,
        "tick": index * 10,
        "physical_line": target,
        "trigger_addr": 0x100,
        "valid_trigger": 1,
        "target_pc": target,
        "cause": "last_taken",
        "stall_cycles": 10,
        "ftq_insert_tick": index * 10,
        "miss_tick": index * 10 + 2,
        "refill_tick": index * 10 + 3,
        "cfi_type": 1,
        "predicted_successor": successor,
        "previous_cfi1": previous,
        "previous_cfi2": -1,
        "path_hash": previous,
    }


class TriggerContextReplayTest(unittest.TestCase):
    def test_keys_are_online_fields_only(self) -> None:
        row = event(0, 0x200, 0x300, 0x400)
        self.assertEqual(key_for(row, "T0"), (0x100,))
        self.assertEqual(key_for(row, "T0C"), (0x100, "last_taken"))
        self.assertEqual(key_for(row, "T1a"), (0x100, 1))
        self.assertEqual(key_for(row, "T1b"), (0x100, 0x300))
        self.assertEqual(key_for(row, "T1"), (0x100, 1, 0x300))
        self.assertEqual(key_for(row, "T2"), (0x100, 1, 0x300, 0x400))
        self.assertEqual(key_for(row, "T3"),
                         (0x100, 1, 0x300, 0x400, -1))
        self.assertEqual(key_for(row, "K0"), key_for(row, "T0"))
        self.assertEqual(key_for(row, "K1"), key_for(row, "T1"))
        self.assertEqual(key_for(row, "K2"), key_for(row, "T3"))
        self.assertNotIn("target_pc", key_for.__code__.co_varnames)

    def test_time_split_and_entropy(self) -> None:
        rows = [event(i, 0x200 if i % 2 == 0 else 0x240,
                      0x300 + (i % 2), 0x400 + (i % 2))
                for i in range(10)]
        replayed = replay(rows, "K0")
        self.assertEqual(sum(row["split"] == "train" for row in replayed), 7)
        self.assertEqual(sum(row["split"] == "test" for row in replayed), 3)
        held_out = [row for row in replayed if row["split"] == "test"]
        self.assertTrue(all(row["prediction_available"] for row in held_out))
        self.assertGreater(held_out[0]["target_entropy"], 0.0)
        summary = summarize(replayed)[0]
        self.assertEqual(summary["test_events"], 3)
        self.assertEqual(summary["timing_events"], 3)
        self.assertIn("prediction_coverage", summary)
        self.assertIn("timely_top1_all_events", summary)


if __name__ == "__main__":
    unittest.main()
