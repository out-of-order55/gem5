"""Exercise measurement-block, instance, and complete-matrix acceptance gates."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from active_seven_key_common import CORE, PREFIX, COUNTERS, MODES, WORKLOADS, validate_run
from pdip_baseline import ARMS
from active_seven_key_common import check_closure
from pdip_baseline import BATCHES
import analyze_insight1_active_intervention as analysis
import run_active_seven_key as runner


def stats_text(instructions=100_000_000, ipc=1.0, warmup=True):
    values = {counter: 0 for counter in COUNTERS}
    values.update(trainingEvents=4, tableLookups=10, predictorHits=3, predictorMisses=7,
                  pdipWindowHits=3, pdipWindowsClosed=2, pdipWindowsUnclosed=1,
                  tableInsertions=2, candidates=5, issued=2, finalizedFECs=10,
                  fecDecodeStallCycles=100, pdipQueueIssued=2, pdipAccepted=1,
                  pdipDropped=1, pdipAcceptedRefills=1, admissionTimelyUsefulPrefetches=1)
    block = '---------- Begin Simulation Statistics ----------\n'
    block += f'{CORE}.ipc {ipc}\n{CORE}.numCycles {instructions/ipc}\n{CORE}.commitStats0.numInsts {instructions}\n'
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
        {'path': PREFIX.replace('prefetchers1.', 'prefetchers0'), 'type': 'FetchDirectedPrefetcher', 'enabled': True},
        {'path': CORE+'.branchPred.btb', 'type':'SimpleBTB','numEntries':8192,
         'associativity':8,'victimBtb':None}]}


def fixture(root, mode='t0c-context', sid=2):
    root.mkdir(parents=True, exist_ok=True)
    (root/'config.json').write_text(json.dumps(config(mode)))
    (root/'command.sh').write_text(f'gem5.fast config.py --sid {sid} --warmup-insts 10000000 --measurement-insts 100000000\n')
    (root/'gem5.log').write_text('end of SimPoint interval\n')
    (root/'stats.txt').write_text(stats_text())


class AcceptanceTest(unittest.TestCase):
    def test_batches_have_exact_77_run_scope_and_single_t0(self):
        self.assertEqual([len(b) for b in BATCHES], [4, 3])
        self.assertEqual(ARMS[0], ('baseline', 'baseline', 'unified-trigger'))
        self.assertEqual(len({arm[2] for arm in ARMS}), 7)

    def test_runner_starts_four_then_three_configs_concurrently(self):
        barriers = (threading.Barrier(4), threading.Barrier(3))
        finished = set()
        lock = threading.Lock()

        def arm(args, directory, label, mode, smoke):
            index = 0 if directory in {a[0] for a in BATCHES[0]} else 1
            with lock:
                if index == 1:
                    self.assertTrue({a[0] for a in BATCHES[0]}.issubset(finished))
            # A pool with only two workers cannot pass either barrier.
            barriers[index].wait(timeout=3)
            with lock:
                finished.add(directory)
            return True

        argv = ['runner', '--out', '/tmp/unused-two-round-test', '--binary', '/tmp/unused-gem5.fast',
                '--phase', 'formal', '--dry-run']
        with patch.object(runner, 'preflight'), patch.object(runner, 'run_arm', side_effect=arm), \
                patch.object(runner.signal, 'signal'), patch('sys.argv', argv):
            self.assertEqual(runner.main(), 0)
        self.assertEqual(finished, {a[0] for a in ARMS})

    def test_runner_pauses_second_round_after_first_round_failure(self):
        launched = []

        def arm(args, directory, label, mode, smoke):
            launched.append(directory)
            return directory != 'baseline'

        argv = ['runner', '--out', '/tmp/unused-two-round-test', '--binary', '/tmp/unused-gem5.fast',
                '--phase', 'formal', '--dry-run']
        with patch.object(runner, 'preflight'), patch.object(runner, 'run_arm', side_effect=arm), \
                patch.object(runner.signal, 'signal'), patch('sys.argv', argv):
            self.assertEqual(runner.main(), 2)
        self.assertEqual(set(launched), {a[0] for a in BATCHES[0]})

    def test_identity_lifecycle_and_config_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp); fixture(run, 'unified-trigger')
            values = validate_run(run, 'unified-trigger', 2)
            values['pdipDropped'] += 1
            with self.assertRaisesRegex(ValueError, 'queue-issued'):
                check_closure(values)
            values = validate_run(run, 'unified-trigger', 2)
            values['admissionUnusedPrefetches'] += 1
            with self.assertRaisesRegex(ValueError, 'lifecycle closure'):
                check_closure(values)
            legacy = config('baseline')
            (run/'config.json').write_text(json.dumps(legacy))
            with self.assertRaisesRegex(ValueError, 'pdip_key_mode'):
                validate_run(run, 'unified-trigger', 2)
            wrong = config('unified-trigger'); wrong['objects'][2]['numEntries'] = 8704
            (run/'config.json').write_text(json.dumps(wrong))
            with self.assertRaisesRegex(ValueError, 'BTB8192'):
                validate_run(run, 'unified-trigger', 2)

    def test_accuracy_with_pending_and_undefined_denominators(self):
        row = {'admissionTimelyUsefulPrefetches': 1, 'admissionLatePrefetches': 1,
               'pdipAccepted': 4, 'pdipOutstandingInflight': 1,
               'pdipResidentUnconsumed': 1, 'pfUseful': 3, 'pfIssued': 6}
        result = analysis.outcome_rows([row])[0]
        self.assertEqual(result['window_observed_accuracy'], .5)
        self.assertEqual(result['timely_rate'], .5)
        self.assertEqual(result['end_pending_fraction'], .5)
        self.assertEqual(analysis.fraction(0, 0), 'N/A')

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
            for i,(directory,label,mode) in enumerate(ARMS):
                for workload,sid in points.items():
                    run=root/directory/workload/'pdip'/f'simpoint-{sid}'
                    fixture(run,mode,sid)
                    (run/'stats.txt').write_text(stats_text(ipc=1+0.1*i))
            rows,_=analysis.collect(root,points)
            comparisons=analysis.make_comparison(rows)
            increments=analysis.incremental_rows(rows)
            self.assertEqual(len(rows),77)
            self.assertEqual(len(comparisons),84)
            self.assertEqual(len(increments),84)
            geo=next(r for r in comparisons if r['variant']=='T3' and r['workload']=='GeoMean')
            self.assertAlmostEqual(geo['ipc_ratio_vs_baseline'],1.6)
            pair=next(r for r in increments if r['comparison']=='T1 vs T1a' and r['workload']=='GeoMean')
            self.assertAlmostEqual(pair['ipc_ratio'],1.4/1.2)
            (root/MODES[-1]/WORKLOADS[-1]/'pdip'/f'simpoint-{points[WORKLOADS[-1]]}'/'gem5.log').unlink()
            with self.assertRaisesRegex(ValueError,'missing nonempty'):
                analysis.collect(root,points)


if __name__ == '__main__':
    unittest.main()
