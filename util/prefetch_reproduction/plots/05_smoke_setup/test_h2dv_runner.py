#!/usr/bin/env python3
"""Test global concurrency and per-workload reference admission without gem5."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '03_diagnostics'))
import run_h2dv_ducb as runner


class SchedulerTest(unittest.TestCase):
    def exercise(self, failed_reference=False, invalid_reference=False):
        with tempfile.TemporaryDirectory() as directory:
            contexts = []
            for name in ('one', 'two', 'three'):
                root = Path(directory) / name
                root.mkdir()
                commands = [dict(arm=arm, run=str(root / arm), argv=[name, arm])
                            for arm in ('reference', 'online', 'fixed1', 'fixed2')]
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
                    self.assertTrue(all(ctx['states'][a] == 'skipped' for a in ('online', 'fixed1', 'fixed2')))
                    self.assertEqual([arm for name, arm in calls if name == 'one'], ['reference'])
                else:
                    self.assertTrue(all(v == 'complete' for v in ctx['states'].values()))

    def test_global_limit_and_reference_dependency(self): self.exercise()
    def test_failed_reference_isolated(self): self.exercise(failed_reference=True)
    def test_reference_validation_failure_isolated(self): self.exercise(invalid_reference=True)


if __name__ == '__main__': unittest.main()
