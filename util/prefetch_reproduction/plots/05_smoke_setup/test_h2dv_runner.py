#!/usr/bin/env python3
"""Test global concurrency and per-workload reference admission without gem5."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import subprocess
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '03_diagnostics'))
import run_h2dv_ducb as runner


class SchedulerTest(unittest.TestCase):
    def test_reused_reference_submits_only_online_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            commands = [dict(arm=arm, run=str(root / arm), argv=[arm])
                        for arm in ('online', 'online-comparison')]
            context = dict(name='test', root=root, commands=commands, baseline=None,
                online=commands[0], states={row['arm']: 'pending' for row in commands})
            def run_one(task, timeout):
                self.assertIn(task[1][0], ('online', 'online-comparison'))
                return dict(complete=True)
            with patch.object(runner, 'run_one', side_effect=run_one) as run, \
                    patch.object(runner, 'save_reference') as reference, redirect_stdout(io.StringIO()):
                runner.execute([context], SimpleNamespace(jobs=48, timeout=72000), lambda: None)
            self.assertEqual(run.call_count, 2)
            reference.assert_not_called()
            self.assertTrue(all(v == 'complete' for v in context['states'].values()))

    def test_tuned_parameters_reach_online_only(self):
        for weights in ([.60, .40, 0, 0], [.54, .36, .05, .05]):
            with self.subTest(weights=weights), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                binary = root / 'binary/gem5.fast'
                binary.parent.mkdir(); binary.touch()
                args = SimpleNamespace(warmup_insts=10_000_000, measurement_insts=100_000_000,
                    step_accesses=20000, switch_warmup_accesses=1000, gamma=.995, exploration=.10,
                    reward_weights=weights, no_bandwidth_penalty=True, jobs=48, timeout=72000,
                    reference_commands=root / 'source.json')
                args.comparison_weights = [.54, .36, .05, .05]
                candidate = dict(run='/old/test/simpoint-0', argv=['gem5', '--outdir=/old', 'config.py'])
                context = runner.prepare(args, candidate, root, 'test', binary, {})
                cmd = context['online']['argv']
                for flag, expected in [('--h2dv-ducb-gamma', '.995'), ('--h2dv-ducb-c', '0.1'),
                                       ('--h2dv-ducb-step', '20000')]:
                    self.assertEqual(float(cmd[cmd.index(flag) + 1]), float(expected))
                start = cmd.index('--h2dv-ducb-weights') + 1
                self.assertEqual(list(map(float, cmd[start:start + 4])), weights)
                self.assertIn('--h2dv-ducb-no-bandwidth-penalty', cmd)
                self.assertIn('--h2dv-ducb-only-db', cmd)
                self.assertEqual(context['manifest']['trace_file'], 'h2dv.sqlite')
                self.assertEqual(context['manifest']['reward_weights'], weights)
                self.assertEqual(len(context['commands']), 17)
                second = next(r for r in context['commands'] if r['arm'] == 'online-comparison')
                index = second['argv'].index('--h2dv-ducb-weights') + 1
                self.assertEqual(list(map(float, second['argv'][index:index + 4])), args.comparison_weights)
                self.assertEqual(context['manifest']['online_variants']['online-comparison'], args.comparison_weights)
                for row in context['commands']:
                    if not row['arm'].startswith('online'):
                        self.assertNotIn('--h2dv-ducb-weights', row['argv'])

    def test_invalid_parameters_rejected_before_artifacts(self):
        for extra in (['--gamma', 'nan'], ['--gamma', '1'], ['--exploration', '-1'],
                      ['--reward-weights', '0', '0', '0', '0'],
                      ['--comparison-weights', '1', '1', '0', '0'],
                      ['--reward-weights', '.6', '.4', '-.1', '.1']):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as directory:
                out = Path(directory) / 'out'
                result = subprocess.run([sys.executable, str(Path(runner.__file__)),
                    '--reference-commands', 'unused', '--workload', 'all', '--binary', 'unused',
                    '--out', str(out), *extra], capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(out.exists())

    def exercise(self, failed_reference=False, invalid_reference=False):
        with tempfile.TemporaryDirectory() as directory:
            contexts = []
            for name in ('one', 'two', 'three'):
                root = Path(directory) / name
                root.mkdir()
                commands = [dict(arm=arm, run=str(root / arm), argv=[name, arm])
                            for arm in ('reference', 'online', 'online-comparison', 'fixed1', 'fixed2')]
                contexts.append(dict(name=name, root=root, commands=commands,
                    baseline=commands[0], online=commands[1],
                    states={r['arm']: 'pending' for r in commands}))
            lock = threading.Lock()
            active = peak = 0
            admitted, calls = set(), []

            def run_one(task, timeout):
                nonlocal active, peak
                run, argv = task
                name, arm = argv
                with lock:
                    self.assertEqual(timeout, 72000)
                    if arm != 'reference': self.assertIn(name, admitted)
                    active += 1; peak = max(peak, active); calls.append((name, arm))
                time.sleep(.01)
                with lock: active -= 1
                return dict(complete=not (failed_reference and name == 'one' and arm == 'reference'))

            def save_reference(ctx, args):
                if invalid_reference and ctx['name'] == 'one':
                    raise ValueError('invalid reference counters')
                with lock: admitted.add(ctx['name'])

            def status():
                for ctx in contexts: runner.save_status(ctx['root'], ctx['states'])

            args = SimpleNamespace(jobs=2, timeout=72000)
            with patch.object(runner, 'run_one', run_one), patch.object(
                    runner, 'save_reference', save_reference), redirect_stdout(io.StringIO()):
                if failed_reference or invalid_reference:
                    with self.assertRaises(SystemExit): runner.execute(contexts, args, status)
                else:
                    runner.execute(contexts, args, status)
            self.assertEqual(peak, 2)
            self.assertEqual(active, 0)
            for ctx in contexts:
                if ctx['name'] == 'one' and (failed_reference or invalid_reference):
                    self.assertEqual(ctx['states']['reference'], 'failed')
                    self.assertTrue(all(ctx['states'][a] == 'skipped'
                                        for a in ('online', 'online-comparison', 'fixed1', 'fixed2')))
                    self.assertEqual([arm for name, arm in calls if name == 'one'], ['reference'])
                else:
                    self.assertTrue(all(v == 'complete' for v in ctx['states'].values()))

    def test_global_limit_and_reference_dependency(self): self.exercise()
    def test_failed_reference_isolated(self): self.exercise(failed_reference=True)
    def test_reference_validation_failure_isolated(self): self.exercise(invalid_reference=True)


if __name__ == '__main__': unittest.main()
