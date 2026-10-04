"""Exercise measurement-block, instance, and complete-matrix acceptance gates."""
import json
from pathlib import Path
import tempfile
import unittest

from active_seven_key_common import CORE, PREFIX, COUNTERS, MODES, WORKLOADS, validate_run
import analyze_insight1_active_intervention as analysis


def stats_text(instructions=100_000_000, ipc=1.0, warmup=True):
    values = {counter: 0 for counter in COUNTERS}
    values.update(trainingEvents=4, tableLookups=10, predictorHits=3, predictorMisses=7,
                  pdipWindowHits=3, pdipWindowsClosed=2, pdipWindowsUnclosed=1,
                  tableInsertions=2, candidates=5, issued=2, finalizedFECs=10,
                  fecDecodeStallCycles=100)
    block = '---------- Begin Simulation Statistics ----------\n'
    block += f'{CORE}.ipc {ipc}\n{CORE}.numCycles {instructions}\n{CORE}.commitStats0.numInsts {instructions}\n'
    block += ''.join(f'{PREFIX}{name} {value}\n' for name,value in values.items())
    block += '---------- End Simulation Statistics ----------\n'
    return block.replace(f'{CORE}.ipc {ipc}', f'{CORE}.ipc 99') + block if warmup else block


def config(mode):
    return {'objects': [
        {'path': PREFIX[:-1], 'type': 'PriorityDirectedPrefetcher', 'cpu': CORE,
         'pdip_key_mode': mode, 'monitor_only': False, 'enabled': True,
         'table_sets': 512, 'table_assoc': 8, 'tag_bits': 10, 'training_probability': 25,
         'targets_per_entry': 2, 'source_relative_target_encoding': False,
         'timely_trigger': False, 'pdip_debug_db': ''},
        {'path': PREFIX.replace('prefetchers1.', 'prefetchers0'), 'type': 'FetchDirectedPrefetcher'}]}


def fixture(root, mode='t0c-context', sid=2):
    root.mkdir(parents=True, exist_ok=True)
    (root/'config.json').write_text(json.dumps(config(mode)))
    (root/'command.sh').write_text(f'gem5.fast config.py --sid {sid} --warmup-insts 10000000 --measurement-insts 100000000\n')
    (root/'gem5.log').write_text('end of SimPoint interval\n')
    (root/'stats.txt').write_text(stats_text())


class AcceptanceTest(unittest.TestCase):
    def test_uses_complete_measurement_block_and_core_cycles(self):
        with tempfile.TemporaryDirectory() as tmp:
            run=Path(tmp)
            fixture(run)
            values=validate_run(run,'t0c-context',2)
            self.assertEqual(values['ipc'],1)
            self.assertEqual(values['numCycles'],100_000_000)
            (run/'stats.txt').write_text(stats_text(warmup=False))
            with self.assertRaisesRegex(ValueError,'complete stats blocks'):
                validate_run(run,'t0c-context',2)

    def test_missing_stats_wrong_instance_and_wrong_sid_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            run=Path(tmp)
            fixture(run)
            (run/'stats.txt').write_text(stats_text().replace(f'{PREFIX}predictorHits 3\n',''))
            with self.assertRaisesRegex(ValueError,'missing measurement stats'):
                validate_run(run,'t0c-context',2)
            fixture(run)
            c=config('t0c-context');c['objects'][0]['cpu']='board.processor.cores0.core'
            (run/'config.json').write_text(json.dumps(c))
            with self.assertRaisesRegex(ValueError,'measurement-core'):
                validate_run(run,'t0c-context',2)
            fixture(run)
            with self.assertRaisesRegex(ValueError,'--sid 3'):
                validate_run(run,'t0c-context',3)

    def test_full_matrix_csv_and_pair_ratios(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            points={workload:i%4 for i,workload in enumerate(WORKLOADS)}
            for i,mode in enumerate(MODES):
                for workload,sid in points.items():
                    run=root/mode/workload/'pdip'/f'simpoint-{sid}'
                    fixture(run,mode,sid)
                    (run/'stats.txt').write_text(stats_text(ipc=1+0.1*i))
            rows,_=analysis.collect(root,points)
            comparisons=analysis.make_comparison(rows)
            increments=analysis.incremental_rows(rows)
            self.assertEqual(len(rows),88)
            self.assertEqual(len(comparisons),96)
            self.assertEqual(len(increments),96)
            geo=next(r for r in comparisons if r['variant']=='T3' and r['workload']=='GeoMean')
            self.assertAlmostEqual(geo['ipc_ratio_vs_A0'],1.7)
            pair=next(r for r in increments if r['comparison']=='T1 vs T1a' and r['workload']=='GeoMean')
            self.assertAlmostEqual(pair['ipc_ratio'],1.5/1.3)
            (root/MODES[-1]/WORKLOADS[-1]/'pdip'/f'simpoint-{points[WORKLOADS[-1]]}'/'gem5.log').unlink()
            with self.assertRaisesRegex(ValueError,'missing nonempty'):
                analysis.collect(root,points)


if __name__ == '__main__':
    unittest.main()
