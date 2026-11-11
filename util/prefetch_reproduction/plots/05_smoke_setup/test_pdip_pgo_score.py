#!/usr/bin/env python3
"""Analytic checks for cycle weighting and physical reservation boundaries."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'03_diagnostics'))
from pdip_pgo_score import score, validate_use_closure


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.p = dict(physical_sets=1024, physical_ways=16, sample_sets=2,
            scale=512, cpu_period=500, physical=[255, 256], retired_useful=10,
            timely_evidence=12, unknown_useful=0, bytes=[81920], sets=[512], ways=[16],
            useful_hit=[2], useful_miss=[3], fec_count=[10, 5], fec_cycles=[150, 300],
            depth=[[0]*32, [0]*32], hit_count=[10, 10], hit_ticks=[50000, 50000],
            miss_count=[10, 10], miss_ticks=[550000, 1050000])

    def test_weighting_and_reservation_boundary(self):
        # 80KiB reserves two ways in set255 but one in set256.
        self.p['depth'][1][14] = 2
        self.p['depth'][1][15] = 3
        self.p['depth'][1][30] = 7  # depth15 in set256 is retained
        self.p['depth'][1][31] = 11
        r = score(self.p)[0]
        self.assertEqual(r['estimated_benefit_cycles'], 2*15+3*60)
        self.assertEqual(r['estimated_extra_data_misses'], (2+3+11)*512)
        self.assertEqual(r['estimated_l2_cost_cycles'], (2+3+11)*512*200)
        self.assertEqual(r['score_cycles'], 210-(2+3+11)*512*200)
        self.assertTrue(r['valid'])

    def test_missing_calibration_is_explicit(self):
        p = copy.deepcopy(self.p)
        p['fec_count'][0] = 0
        r = score(p)[0]
        self.assertFalse(r['valid'])
        self.assertIsNone(r['score_cycles'])
        self.assertIn('no FEC calibration', r['missing'])

    def test_no_fixed_latency_fallback(self):
        self.p['depth'][0][15] = 1
        self.p['miss_count'][0] = 0
        self.assertFalse(score(self.p)[0]['valid'])


class UseClosureTest(unittest.TestCase):
    prefix = 'test.pdip'

    def counts(self, current, carry):
        return {self.prefix + '.prefetchMetricsV2.timelyUseful': current,
                self.prefix + '.prefetchMetricsV2.carryInTimely': carry}

    def test_warmup_prefetch_consumed_after_reset(self):
        # Regression: Tomcat1M+10M completed, but the old bound rejected it.
        profile = dict(retired_useful=9356, timely_evidence=15450)
        validate_use_closure(profile, self.counts(15449, 1), self.prefix)

    def test_same_epoch_and_empty_profile(self):
        validate_use_closure(dict(retired_useful=10, timely_evidence=12),
                             self.counts(12, 0), self.prefix)
        validate_use_closure(dict(retired_useful=0, timely_evidence=0),
                             self.counts(0, 0), self.prefix)

    def test_unexplained_use_is_still_rejected(self):
        with self.assertRaisesRegex(ValueError, 'carryInTimely=0'):
            validate_use_closure(dict(retired_useful=9356, timely_evidence=15450),
                                 self.counts(15449, 0), self.prefix)

    def test_retirement_cannot_exceed_evidence(self):
        with self.assertRaisesRegex(ValueError, 'retired=13, evidence=12'):
            validate_use_closure(dict(retired_useful=13, timely_evidence=12),
                                 self.counts(12, 5), self.prefix)


if __name__ == '__main__':
    unittest.main()
