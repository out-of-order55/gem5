#!/usr/bin/env python3
"""Check outstanding translations spanning the warmup statistics reset."""

from pathlib import Path
import unittest

from analyze_crft_11workloads import translation_outstanding


def stats(requests, successes, failures):
    return {"crft.translationRequests": requests,
            "crft.translationSuccess": successes,
            "crft.translationFailures": failures}


class TranslationAccounting(unittest.TestCase):
    def test_warmup_requests_complete_in_measurement(self):
        self.assertEqual(translation_outstanding(
            stats(100, 96, 1), stats(20, 21, 2), "crft.", Path("stats.txt")), (3, 0))

    def test_some_requests_remain(self):
        self.assertEqual(translation_outstanding(
            stats(100, 96, 1), stats(20, 17, 1), "crft.", Path("stats.txt")), (3, 5))

    def test_no_reset_carry(self):
        self.assertEqual(translation_outstanding(
            stats(100, 99, 1), stats(20, 19, 1), "crft.", Path("stats.txt")), (0, 0))


if __name__ == "__main__":
    unittest.main()
