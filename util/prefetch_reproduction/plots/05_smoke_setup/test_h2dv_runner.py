#!/usr/bin/env python3
"""Test global concurrency and per-workload reference admission without gem5."""
from contextlib import redirect_stdout
import io
import json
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
    def test_restricted_atd_candidates_reach_simulator_and_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root/'gem5.fast'; binary.touch()
            args = SimpleNamespace(reference_commands=root/'reference.json',
                lazy_claim=True, online_only=True, pdip_measurement_core_only=True,
                atd_weights=[1,2,4], atd_seed=1,
                atd_candidates=['S64W18','S128W6','S128W18','S512W6','S1024W6','S1024W12'],
                warmup_insts=10000000, measurement_insts=100000000,
                step_accesses=100000, switch_warmup_accesses=3000, jobs=32, timeout=12000)
            ctx = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5','--outdir=old','config.py','--disable-ptw-cache']),
                root, 'test', binary, {})
            self.assertEqual(ctx['manifest']['action_count'],6)
            self.assertEqual(ctx['manifest']['allowed_configurations'],args.atd_candidates)
            self.assertEqual(ctx['manifest']['evaluated_action_count'],15)
            for row in ctx['commands']:
                cmd = row['argv']; i = cmd.index('--h2dv-atd-arms')
                self.assertEqual(cmd[i+1:i+7],['2','3','5','9','12','13'])

    def test_fec_sampling_reaches_every_weight_and_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root/'gem5.fast'; binary.touch()
            args = SimpleNamespace(reference_commands=root/'reference.json',
                lazy_claim=True, online_only=True, pdip_measurement_core_only=True,
                atd_weights=[1,2,4], atd_seed=1, atd_fec_cycles=100,
                atd_fec_weight=1, atd_feedback_slots=32, atd_fec_probability=25,
                atd_switch_margin=10,
                warmup_insts=10000000, measurement_insts=100000000,
                step_accesses=100000, switch_warmup_accesses=3000, jobs=32, timeout=12000)
            ctx = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5','--outdir=old','config.py','--disable-ptw-cache']),
                root, 'test', binary, {})
            self.assertEqual(ctx['manifest']['atd_fec_probability'],25)
            self.assertEqual(ctx['manifest']['atd_switch_margin'],10)
            self.assertEqual(ctx['manifest']['atd_stream_version'],6)
            for row in ctx['commands']:
                argv = row['argv']
                self.assertEqual(argv[argv.index('--h2dv-atd-fec-probability')+1], '25')
                self.assertEqual(argv[argv.index('--h2dv-atd-switch-margin')+1], '10')

    def test_shared_atd_suite_uses_one_scheduler_and_no_reference_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root/'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(reference_commands=root/'reference.json',
                lazy_claim=True, online_only=True, pdip_measurement_core_only=True,
                atd_weights=[1,2,4], atd_seed=1, warmup_insts=10000000,
                measurement_insts=100000000, step_accesses=100000,
                switch_warmup_accesses=3000, jobs=32, timeout=12000)
            ctx = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5','--outdir=old','config.py','--disable-ptw-cache']),
                root, 'test', binary, {})
            self.assertIsNone(ctx['baseline'])
            self.assertEqual(ctx['manifest']['controller'], 'shared-atd')
            self.assertEqual(ctx['manifest']['jobs'],32)
            self.assertEqual(ctx['manifest']['action_count'],15)
            self.assertEqual(ctx['manifest']['atd_switch_margin'],0)
            self.assertEqual(ctx['manifest']['atd_stream_version'],4)
            self.assertEqual(ctx['manifest']['metadata_sample_groups'],[4,8,16,32,64])
            self.assertEqual(ctx['manifest']['metadata_slots'],2232)
            self.assertIn('both score and update LRU',ctx['manifest']['data_stream'])
            self.assertEqual(len(ctx['commands']),3)
            for row,weight in zip(ctx['commands'],[1,2,4]):
                cmd=row['argv']
                for flag,value in [('--h2dv-atd-weight',weight),
                        ('--pdip-e2dv-sets',512),('--pdip-e2dv-ways',6),
                        ('--pdip-backing-size','32768B'),('--h2dv-ducb-step',100000),
                        ('--h2dv-ducb-switch-warmup',3000)]:
                    self.assertEqual(cmd[cmd.index(flag)+1],str(value))
                self.assertNotIn('--h2dv-ducb-reference',cmd)
                self.assertIn('--disable-ptw-cache',cmd)
                self.assertIn('--pdip-e2dv-lazy-claim',cmd)

    def test_four_tier_action_space_and_maximum_warmup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root/'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(reference_commands=root/'reference.json',
                lazy_claim=True, online_only=True, pdip_measurement_core_only=True,
                four_tier_start=True, warmup_insts=100000, measurement_insts=2000000,
                step_accesses=100000, switch_warmup_accesses=3000, gamma=.99, exploration=.01,
                reward_mode='ipc', ipc_bandwidth_penalty=.05, no_bandwidth_penalty=True,
                reward_weights=[.35, .25, .2, .2], jobs=1, timeout=300)
            ctx = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5', '--outdir=old', 'config.py', '--disable-ptw-cache']), root, 'test', binary, {})
            self.assertEqual(ctx['manifest']['action_count'], 4)
            self.assertEqual(ctx['manifest']['action_ids'], [4, 9, 12, 13])
            self.assertEqual(ctx['manifest']['initial_exploration_labels'],
                ['S1024W12', 'S1024W6', 'S512W6', 'S128W12'])
            online = ctx['online']['argv']
            for flag, expected in (('--pdip-e2dv-sets', '1024'), ('--pdip-e2dv-ways', '12'),
                    ('--pdip-backing-size', '131072B'), ('--h2dv-ducb-initial-order', 'four-tier-max')):
                self.assertEqual(online[online.index(flag)+1], expected)
            self.assertNotIn('--h2dv-ducb-initial-order', ctx['baseline']['argv'])
            args.four_tier_order = 'performance'
            alternative = root/'alternative'
            alternative.mkdir()
            changed = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5', '--outdir=old', 'config.py', '--disable-ptw-cache']),
                alternative, 'test', binary, {})
            self.assertEqual(changed['manifest']['initial_exploration_labels'],
                ['S1024W12', 'S512W6', 'S128W12', 'S1024W6'])
            self.assertEqual(changed['manifest']['global_warmup_geometry'], 'S1024W12')
            self.assertEqual(changed['manifest']['action_ids'], [4, 9, 12, 13])
            cmd = changed['online']['argv']
            self.assertEqual(cmd[cmd.index('--h2dv-ducb-initial-order')+1], 'four-tier-performance')

    def test_max_snake_changes_online_warmup_without_changing_reward_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root/'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            argv = ['gem5', '--outdir=old', 'config.py', '--disable-ptw-cache']
            args = SimpleNamespace(reference_commands=root/'reference.json',
                lazy_claim=True, online_only=True, pdip_measurement_core_only=True,
                max_snake_start=True, warmup_insts=100000, measurement_insts=2000000,
                step_accesses=1000, switch_warmup_accesses=100, gamma=.99, exploration=.01,
                reward_mode='ipc', ipc_bandwidth_penalty=.05, no_bandwidth_penalty=True,
                reward_weights=[.35, .25, .2, .2], jobs=1, timeout=300)
            ctx = runner.prepare(args, dict(run='/old/test/simpoint-0', argv=argv),
                                 root, 'test', binary, {})
            self.assertEqual([r['arm'] for r in ctx['commands']], ['S256W12', 'online'])
            for command in ctx['commands']:
                cmd = command['argv']; online = command['arm'] == 'online'
                for flag, expected in (('--pdip-e2dv-sets', '1024' if online else '256'),
                                       ('--pdip-e2dv-ways', '18' if online else '12'),
                                       ('--pdip-backing-size', '196608B' if online else '32768B')):
                    self.assertEqual(cmd[cmd.index(flag) + 1], expected)
                self.assertEqual('--h2dv-ducb-initial-order' in cmd, online)
                if online:
                    self.assertEqual(cmd[cmd.index('--h2dv-ducb-initial-order') + 1], 'max-snake')
            self.assertEqual(ctx['manifest']['reference_arm'], 'S256W12')
            self.assertEqual(ctx['manifest']['global_warmup_geometry'], 'S1024W18')
            self.assertEqual(ctx['manifest']['initial_exploration_labels'][0], 'S1024W18')
            self.assertEqual(len(set(ctx['manifest']['initial_exploration_labels'])), 15)

    def test_lazy_online_only_keeps_fresh_reference_and_same_binary_control(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); binary=root/'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            argv=['gem5','--outdir=old','config.py','--workload','test',
                '--sid','0','--kernel','kernel','--disk','disk',
                '--checkpoint-dir','checkpoints','--simpoint-dir','simpoints',
                '--pdip','--disable-ptw-cache','--pdip-local-entries','256']
            args=SimpleNamespace(reference_commands=root/'reference.json',
                lazy_claim=True, online_only=True, pdip_measurement_core_only=True,
                warmup_insts=100000, measurement_insts=2000000,
                step_accesses=1000, switch_warmup_accesses=100,
                gamma=.99,exploration=.01,reward_mode='ipc',
                ipc_bandwidth_penalty=.05,no_bandwidth_penalty=True,
                reward_weights=[.6,.4,0,0],jobs=4,timeout=300,
                base_pdip_registry=root/'base.json',
                base_pdip_commands={'test':argv+['--pdip-event-trigger-training']})
            ctx=runner.prepare(args,dict(run='/old/test/simpoint-0',argv=argv),
                root,'test',binary,{})
            self.assertEqual([r['arm'] for r in ctx['commands']],
                ['S256W12','online','Base-PDIP'])
            self.assertEqual(ctx['baseline']['arm'],'S256W12')
            for r in ctx['commands']:
                self.assertEqual(r['argv'][0],str(binary))
                self.assertEqual(r['argv'][2],str(runner.ROOT/'gem5-configs/svr-simpoint-run-x86.py'))
                self.assertEqual('--pdip-e2dv-lazy-claim' in r['argv'],r['arm']!='Base-PDIP')

    def test_functional_scope_and_matched_fdip_pdip_matrix(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'amd64-java'; source.mkdir()
            for name in ('benchbase-noop', 'dacapo-h2'):
                checkpoint = source / name; checkpoint.mkdir()
                for filename in ('m5.cpt', 'board.pc.south_bridge.ide.disks.image.cow',
                                 'board.physmem.store0.pmem'):
                    (checkpoint / filename).write_text('checkpoint input')
            (root / 'amd64-java/kernel').write_text('kernel')
            (root / 'amd64-java/disk.img').write_text('disk')
            argv = ['gem5','--outdir=old','config.py','--workload','benchbase-noop',
                '--sid','0','--kernel',str(source/'kernel'),'--disk',str(source/'disk.img'),
                '--checkpoint-dir','old','--simpoint-dir','old',
                '--pdip','--pdip-e2dv','--pdip-source-virtualization',
                '--pdip-e2dv-shared-tail','--pdip-e2dv-mapping','bit-reverse',
                '--pdip-buffered-trigger-training','--disable-ptw-cache',
                '--pdip-local-entries','256','--h2dv-fixed-sets','256','--h2dv-fixed-ways','12']
            args = SimpleNamespace(functional_checkpoint_root=source, workload='all',
                out=root/'out', warmup_insts=10_000_000, measurement_insts=100_000_000,
                jobs=16, timeout=72000, reference_commands=root/'reference.json',
                fixed_only=True, fixed_ways=[4,6,8,12,16,18], include_l1_only=True,
                pdip_measurement_core_only=True, base_pdip_registry=root/'base.json',
                include_base_fdip=True)
            candidates, inputs = runner.functional_candidates(args, [dict(argv=argv)])
            self.assertEqual(list(candidates), ['benchbase-noop','dacapo-h2'])
            self.assertFalse(args.out.exists())
            runner.stage_functional_inputs(args, candidates)
            staged=args.out/'.functional-inputs/checkpoints/dacapo-h2/cpt.SimPoint0'
            self.assertFalse((staged/'m5.cpt').is_symlink())
            self.assertFalse((staged/'board.pc.south_bridge.ide.disks.image.cow').is_symlink())
            self.assertTrue((staged/'board.physmem.store0.pmem').is_symlink())
            base=list(candidates['dacapo-h2']['argv'])
            base.remove('--pdip-buffered-trigger-training')
            base.append('--pdip-event-trigger-training')
            args.base_pdip_commands={'dacapo-h2':base}
            binary=args.out/'binary/gem5.fast'; binary.parent.mkdir();binary.touch()
            ctx=runner.prepare(args,candidates['dacapo-h2'],args.out/'dacapo-h2',
                'dacapo-h2',binary,{})
            self.assertEqual(len(ctx['commands']),33)
            by_arm={r['arm']:r['argv'] for r in ctx['commands']}
            self.assertIn('--h2dv-fixed-l1-only',by_arm['L1-only'])
            self.assertIn('--pdip-event-trigger-training',by_arm['Base-PDIP'])
            self.assertIn('--pdip-measurement-core-only',by_arm['Base-PDIP'])
            self.assertIn('--fdp',by_arm['Base-FDIP'])
            self.assertNotIn('--pdip',by_arm['Base-FDIP'])
            self.assertNotIn('--pdip-measurement-core-only',by_arm['Base-FDIP'])
            self.assertNotIn('--pdip-event-trigger-training',by_arm['Base-FDIP'])
            self.assertTrue(all('--disable-ptw-cache' in cmd for cmd in by_arm.values()))
            self.assertFalse(any(flag.startswith('--h2dv-ducb') for cmd in by_arm.values() for flag in cmd))

    def test_hierarchical_online_calibration_without_fixed_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root / 'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(reference_commands=root/'source.json',
                hierarchical_ucb=True, hierarchical_continuous=True, pdip_measurement_core_only=True,
                warmup_insts=10_000_000, measurement_insts=100_000_000,
                step_accesses=50000, switch_warmup_accesses=3000,
                calibration_epochs=3, sets_epochs=15, ways_epochs=9,
                gamma=.995, exploration=.01, ipc_bandwidth_penalty=.05,
                jobs=48, timeout=72000)
            ctx = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5', '--outdir=/old', 'config.py', '--disable-ptw-cache']),
                root, 'test', binary, {})
            self.assertEqual(len(ctx['commands']), 1)
            self.assertIsNone(ctx['baseline'])
            cmd = ctx['commands'][0]['argv']
            self.assertIn('--h2dv-ducb-hierarchical-continuous', cmd)
            self.assertTrue(ctx['manifest']['restart_search'])
            self.assertNotIn('--h2dv-ducb-reference', cmd)
            self.assertIn('--pdip-measurement-core-only', cmd)
            for flag, expected in (('--h2dv-ducb-selection-mode', 'hierarchical'),
                    ('--h2dv-ducb-calibration-epochs', '3'),
                    ('--h2dv-ducb-sets-epochs', '15'), ('--h2dv-ducb-ways-epochs', '9')):
                self.assertEqual(cmd[cmd.index(flag) + 1], expected)
            self.assertFalse(ctx['manifest']['offline_results_reused'])

    def test_three_policy_modes_cross_i4_i5(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root / 'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(warmup_insts=10_000_000, measurement_insts=100_000_000,
                step_accesses=50000, switch_warmup_accesses=3000, gamma=.995, exploration=.010,
                reward_weights=[.6,.4,0,0], no_bandwidth_penalty=True, reward_mode='ipc',
                ipc_bandwidth_penalty=.05, jobs=48, timeout=72000, include_l1_only=True,
                tuning_suite='ipc-i4-i5', selection_modes=['retest','nearby','combined'],
                retest_interval=4, reference_commands=root / 'source.json')
            context = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5','--outdir=/old','config.py','--disable-ptw-cache']), root, 'test', binary, {})
            online = [r for r in context['commands'] if r['arm'].startswith('online')]
            self.assertEqual(len(online), 6)
            self.assertEqual(len({r['run'] for r in online}), 6)
            for row in online:
                mode = row['arm'].split('-')[-1]
                argv = row['argv']
                self.assertEqual(argv[argv.index('--h2dv-ducb-selection-mode')+1], mode)
                self.assertEqual(argv[argv.index('--h2dv-ducb-retest-interval')+1], '4')
                self.assertIn('--disable-ptw-cache', argv)
            for row in context['commands']:
                if 'sets' in row:
                    self.assertNotIn('--h2dv-ducb-selection-mode', row['argv'])
    def test_fixed_l1_only_has_one_task_without_online_or_fixed_sweep(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root / 'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(warmup_insts=10_000_000, measurement_insts=100_000_000,
                jobs=48, timeout=72000, fixed_l1_only=True, reference_commands=root/'source.json')
            context = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5', '--outdir=/old', 'config.py', '--disable-ptw-cache',
                      '--pdip-local-entries', '256']), root, 'test', binary, {})
            self.assertEqual(len(context['commands']), 1)
            row = context['commands'][0]
            self.assertEqual(row['arm'], 'L1-only')
            self.assertEqual(row['argv'].count('--h2dv-fixed-l1-only'), 1)
            self.assertIn('--disable-ptw-cache', row['argv'])
            self.assertEqual(row['argv'][row['argv'].index('--pdip-local-entries')+1], '256')
            self.assertFalse(any(flag.startswith('--h2dv-ducb') for flag in row['argv']))
            self.assertIsNone(context['baseline'])
            self.assertIsNone(context['online'])
            self.assertEqual(context['manifest']['backing_bytes'], 0)
            self.assertEqual(context['manifest']['other_cores'], 'fixed S256W12')

    def test_i4_i5_sixteen_action_forwarding(self):
        profiles = runner.tuning_profiles('ipc-i4-i5')
        self.assertEqual(list(profiles), ['online-I4', 'online-I5'])
        self.assertEqual(profiles['online-I4'], runner.tuning_profiles('ipc-i0-i12')['online-I4'])
        self.assertEqual(profiles['online-I5'], runner.tuning_profiles('ipc-i0-i12')['online-I5'])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root / 'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(warmup_insts=10_000_000, measurement_insts=100_000_000,
                step_accesses=50000, switch_warmup_accesses=3000, gamma=.995, exploration=.010,
                reward_weights=[.6,.4,0,0], no_bandwidth_penalty=True, reward_mode='ipc',
                ipc_bandwidth_penalty=.05, jobs=48, timeout=72000, include_l1_only=True,
                tuning_suite='ipc-i4-i5', reference_commands=root / 'source.json')
            context = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5','--outdir=/old','config.py','--disable-ptw-cache']), root, 'test', binary, {})
            online = [r for r in context['commands'] if r['arm'].startswith('online')]
            self.assertEqual(len(online) * 11, 22)
            self.assertEqual(context['manifest']['action_count'], 16)
            self.assertEqual(context['manifest']['action_labels'][-1], 'L1-only')
            for row in online:
                self.assertEqual(row['argv'].count('--h2dv-ducb-include-l1-only'), 1)
                self.assertIn('--disable-ptw-cache', row['argv'])
            for row in context['commands']:
                if 'sets' in row: self.assertNotIn('--h2dv-ducb-include-l1-only', row['argv'])

    def test_ipc_suite_and_no_penalty_forwarding(self):
        expected = [
            (50000,1000,.995,.010,.05), (10000,1000,.995,.010,.05),
            (20000,1000,.995,.010,.05), (100000,1000,.995,.010,.05),
            (50000,3000,.995,.010,.05), (50000,1000,.990,.010,.05),
            (50000,1000,.999,.010,.05), (50000,1000,.995,.005,.05),
            (50000,1000,.995,.020,.05), (50000,1000,.995,.050,.05),
            (50000,1000,.995,.010,.02), (50000,1000,.995,.010,.10),
            (50000,1000,.995,.010,0),
        ]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); binary = root / 'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(warmup_insts=10_000_000, measurement_insts=100_000_000,
                step_accesses=50000, switch_warmup_accesses=1000, gamma=.995, exploration=.010,
                reward_weights=[.6,.4,0,0], no_bandwidth_penalty=True, reward_mode='ipc',
                ipc_bandwidth_penalty=.05, jobs=48, timeout=12000,
                tuning_suite='ipc-i0-i12', reference_commands=root / 'source.json')
            context = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5','--outdir=/old','config.py','--disable-ptw-cache']), root, 'test', binary, {})
            online = [r for r in context['commands'] if r['arm'].startswith('online')]
            self.assertEqual(len(online), 13)
            for i, row in enumerate(online):
                self.assertEqual(row['arm'], 'online-I' + str(i))
                argv = row['argv']
                actual = tuple(float(argv[argv.index(f) + 1]) for f in (
                    '--h2dv-ducb-step', '--h2dv-ducb-switch-warmup', '--h2dv-ducb-gamma',
                    '--h2dv-ducb-c', '--h2dv-ducb-ipc-bandwidth-penalty'))
                self.assertEqual(actual, expected[i])
                self.assertEqual(argv[argv.index('--h2dv-ducb-reward-mode')+1], 'ipc')
                self.assertNotIn('--h2dv-ducb-no-bandwidth-penalty', argv)
                self.assertIn('--disable-ptw-cache', argv)
            self.assertEqual(context['manifest']['reward_mode'], 'ipc')
            self.assertFalse(context['manifest']['bandwidth_penalty'])

    def test_missing_l1_only_fixed_replay_is_reported_without_fabrication(self):
        from analyze_h2dv_ducb import compare_ipc_variants
        import csv
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); variant = 'online-I4'; out = root / variant; out.mkdir()
            best = dict(configuration='S256W12', roi_reward=0, common_ipc_reward=0,
                        ipc=1, ipc_vs_reference=1)
            accepted = dict(validation=dict(passed=True, ipc_bandwidth_penalty=.05,
                switched_windows=16, retained_windows=4, step_accesses=50000,
                switch_warmup_accesses=3000, gamma=.995, exploration=.01), failures=0,
                learned_best_fixed_replay=None, learned_fixed_reward_rank=None,
                best_fixed=best, best_fixed_ipc=best, best_fixed_common_ipc_reward=best,
                online=best, total_windows=20)
            (out / 'acceptance.json').write_text(json.dumps(accepted))
            (out / 'metrics.csv').write_text('configuration,stats_sha256\nS256W12,hash\n')
            compare_ipc_variants(root, dict(workload='test'), {variant: []})
            with (root / 'selection-comparison.csv').open() as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row['selected_configuration'], 'L1-only')
            self.assertEqual(row['selected_fixed_ipc'], '')
            self.assertEqual(row['policy_reward_gap'], '')
            self.assertEqual(row['online_ipc'], '1')

    def test_ipc_report_distinguishes_reward_and_ipc_optima(self):
        from analyze_h2dv_ducb import compare_variants
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profiles = runner.tuning_profiles('ipc-i0-i12')
            variants = {k: v['reward_weights'] for k, v in profiles.items()}
            manifest = dict(workload='all', workloads=['test'], reward_mode='ipc', online_parameters=profiles)
            for arm, policy in profiles.items():
                out = root / arm / 'test'; out.mkdir(parents=True)
                best = dict(configuration='S256W12', roi_reward=0, common_ipc_reward=0,
                    ipc=1, ipc_vs_reference=1, fec_mpki=1, l2_mpki=2, l2_l3_GB_s=3, dram_GB_s=4)
                fast = dict(best, configuration='S1024W18', ipc=1.03, ipc_vs_reference=1.03,
                    roi_reward=.03-policy['ipc_bandwidth_penalty'], common_ipc_reward=-.02)
                policy_best = fast if policy['ipc_bandwidth_penalty'] < .03 else best
                accepted = dict(learned_best_fixed_replay=fast, best_fixed=policy_best,
                    best_fixed_ipc=fast, best_fixed_common_ipc_reward=best,
                    learned_fixed_reward_rank=1 if policy_best is fast else 2,
                    online=dict(ipc=.99, ipc_vs_reference=.99), total_windows=20, failures=0,
                    validation=dict(passed=True, switched_windows=15, retained_windows=5, **policy))
                (out / 'acceptance.json').write_text(json.dumps(accepted))
                (out / 'metrics.csv').write_text('configuration,stats_sha256\nS256W12,base\nS1024W18,fast\n')
            compare_variants(root, manifest, variants)
            import csv
            with (root / 'selection-comparison.csv').open() as stream:
                rows = {r['variant']:r for r in csv.DictReader(stream)}
            self.assertEqual(rows['online-I0']['best_policy_configuration'], 'S256W12')
            self.assertEqual(rows['online-I12']['best_policy_configuration'], 'S1024W18')
            self.assertEqual(float(rows['online-I12']['policy_reward_gap']), 0)
            self.assertEqual(float(rows['online-I0']['common_i0_reward_gap']), .02)
            self.assertEqual(float(rows['online-I0']['selected_ipc_vs_best_fixed']), 1)
            self.assertTrue((root / 'selection-comparison.png').exists())

    def test_tuning_report_compares_common_fixed_target(self):
        from analyze_h2dv_ducb import compare_variants
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profiles = runner.tuning_profiles()
            variants = {arm: policy['reward_weights'] for arm, policy in profiles.items()}
            manifest = dict(workload='all', workloads=['test'], online_parameters=profiles)
            for i, (arm, policy) in enumerate(profiles.items()):
                out = root / arm / 'test'; out.mkdir(parents=True)
                best = dict(configuration='S512W6', miss_only_reward=.8, fec_mpki=1,
                            l2_mpki=2, l2_l3_GB_s=3, dram_GB_s=4, ipc=1.5)
                selected = dict(best, configuration='S64W6', miss_only_reward=.4)
                accepted = dict(learned_best_fixed_replay=selected, best_fixed_miss_only=best,
                    learned_fixed_miss_only_rank=5, online=dict(ipc=1.1), total_windows=100,
                    validation=dict(switched_windows=80, retained_windows=20, **policy))
                (out / 'acceptance.json').write_text(json.dumps(accepted))
                (out / 'metrics.csv').write_text('configuration,stats_sha256\nS512W6,same-best\nS64W6,same-selected\n')
            compare_variants(root, manifest, variants)
            import csv
            with (root / 'selection-comparison.csv').open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 12)
            self.assertTrue(all(r['best_miss_only_configuration'] == 'S512W6' and
                                float(r['miss_only_reward_gap']) == .4 and
                                int(r['selected_rank_by_miss_only']) == 5 for r in rows))
            self.assertEqual(int(next(r for r in rows if r['variant'] == 'online-P2')['step_accesses']), 50000)
            self.assertTrue((root / 'selection-comparison.png').is_file())
            (root / 'online-P11/test/metrics.csv').write_text('configuration,stats_sha256\nS512W6,changed\n')
            with self.assertRaisesRegex(AssertionError, 'identical fixed measurements'):
                compare_variants(root, manifest, variants)

    def test_complete_suite_forwards_each_policy(self):
        expected = {
            'P0': (20000, 1000, .995, .10, [.60, .40, 0, 0]),
            'P1': (10000, 1000, .995, .10, [.60, .40, 0, 0]),
            'P2': (50000, 1000, .995, .10, [.60, .40, 0, 0]),
            'P3': (20000, 1000, .99, .10, [.60, .40, 0, 0]),
            'P4': (20000, 1000, .999, .10, [.60, .40, 0, 0]),
            'P5': (20000, 1000, .995, .05, [.60, .40, 0, 0]),
            'P6': (20000, 1000, .995, .20, [.60, .40, 0, 0]),
            'P7': (20000, 3000, .995, .10, [.60, .40, 0, 0]),
            'P8': (20000, 1000, .995, .10, [.50, .50, 0, 0]),
            'P9': (20000, 1000, .995, .10, [.70, .30, 0, 0]),
            'P10': (20000, 1000, .995, .10, [.57, .38, .025, .025]),
            'P11': (20000, 1000, .995, .10, [.54, .36, .05, .05]),
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / 'binary/gem5.fast'
            binary.parent.mkdir(); binary.touch()
            args = SimpleNamespace(warmup_insts=10_000_000, measurement_insts=100_000_000,
                step_accesses=20000, switch_warmup_accesses=1000, gamma=.995, exploration=.10,
                reward_weights=[.6, .4, 0, 0], no_bandwidth_penalty=True, jobs=48, timeout=72000,
                tuning_suite='p0-p11', reference_commands=root / 'source.json')
            context = runner.prepare(args, dict(run='/old/test/simpoint-0',
                argv=['gem5', '--outdir=/old', 'config.py']), root, 'test', binary, {})
            online = [r for r in context['commands'] if r['arm'].startswith('online')]
            self.assertEqual([r['arm'] for r in online], ['online-' + k for k in expected])
            self.assertEqual(len({r['run'] for r in online}), 12)
            for row in online:
                policy = expected[row['arm'].removeprefix('online-')]
                argv = row['argv']
                actual = tuple(float(argv[argv.index(flag) + 1]) for flag in
                    ('--h2dv-ducb-step', '--h2dv-ducb-switch-warmup', '--h2dv-ducb-gamma', '--h2dv-ducb-c'))
                self.assertEqual(actual, policy[:4])
                index = argv.index('--h2dv-ducb-weights') + 1
                self.assertEqual(list(map(float, argv[index:index + 4])), policy[4])
                self.assertEqual(argv.count('--h2dv-ducb-only-db'), 1)
                self.assertEqual(argv.count('--h2dv-ducb-no-bandwidth-penalty'), 1)
                self.assertEqual(context['manifest']['online_parameters'][row['arm']]['reward_weights'], policy[4])

    def test_full_matrix_uses_one_global_pool_and_runs_remaining_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            contexts = []
            for i in range(11):
                root = Path(directory) / str(i); root.mkdir()
                commands = [dict(arm=arm, run=str(root / arm), argv=[str(i), arm])
                            for arm in runner.tuning_profiles()]
                contexts.append(dict(name=str(i), root=root, commands=commands, baseline=None,
                                     states={r['arm']: 'pending' for r in commands}))
            active = peak = 0
            calls = set()
            lock = threading.Lock()
            def run_one(task, timeout):
                nonlocal active, peak
                with lock:
                    active += 1; peak = max(peak, active); calls.add(tuple(task[1]))
                time.sleep(.02)
                with lock: active -= 1
                self.assertEqual(timeout, 72000)
                return dict(complete=task[1] != ['0', 'online-P2'])
            with patch.object(runner, 'run_one', side_effect=run_one), \
                    patch.object(runner, 'save_reference') as reference, redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit):
                    runner.execute(contexts, SimpleNamespace(jobs=48, timeout=72000), lambda: None)
            reference.assert_not_called()
            self.assertEqual(len(calls), 132)
            self.assertGreater(peak, 1); self.assertLessEqual(peak, 48); self.assertEqual(active, 0)
            states = [s for c in contexts for s in c['states'].values()]
            self.assertEqual(states.count('failed'), 1); self.assertEqual(states.count('complete'), 131)

    def test_ipc_matrix_143_runs_global_limit_48(self):
        with tempfile.TemporaryDirectory() as directory:
            contexts = []
            for i in range(11):
                root = Path(directory) / str(i); root.mkdir()
                commands = [dict(arm=arm, run=str(root/arm), argv=[str(i),arm])
                            for arm in runner.tuning_profiles('ipc-i0-i12')]
                contexts.append(dict(name=str(i), root=root, commands=commands, baseline=None,
                    states={r['arm']:'pending' for r in commands}))
            lock = threading.Lock(); active = peak = 0
            def run_one(task, timeout):
                nonlocal active, peak
                self.assertEqual(timeout, 12000)
                with lock: active += 1; peak = max(peak, active)
                time.sleep(.02)
                with lock: active -= 1
                return dict(complete=True)
            with patch.object(runner, 'run_one', side_effect=run_one) as run, redirect_stdout(io.StringIO()):
                runner.execute(contexts, SimpleNamespace(jobs=48, timeout=12000), lambda:None)
            self.assertEqual(run.call_count, 143)
            self.assertGreater(peak, 1); self.assertLessEqual(peak, 48); self.assertEqual(active, 0)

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
        for extra in (['--atd-switch-margin', '-1'], ['--atd-switch-margin', '4294967296'],
                      ['--atd-switch-margin', '10'],
                      ['--gamma', 'nan'], ['--gamma', '1'], ['--exploration', '-1'],
                      ['--selection-modes', 'nearby'],
                      ['--selection-modes', 'retest', 'retest', '--reward-mode', 'ipc'],
                      ['--retest-interval', '0'],
                      ['--fixed-l1-only', '--selection-modes', 'combined'],
                      ['--reward-weights', '0', '0', '0', '0'],
                      ['--comparison-weights', '1', '1', '0', '0'],
                      ['--tuning-suite', 'p0-p11'],
                      ['--tuning-suite', 'p0-p11', '--reuse-fixed-experiment', 'unused', '--gamma', '.99'],
                      ['--tuning-suite', 'ipc-i0-i12', '--reuse-fixed-experiment', 'unused', '--ipc-bandwidth-penalty', '0'],
                      ['--reward-mode', 'ipc', '--no-bandwidth-penalty'],
                      ['--reward-mode', 'ipc', '--comparison-weights', '.6', '.4', '0', '0'],
                      ['--ipc-bandwidth-penalty', '-.1'], ['--ipc-bandwidth-penalty', 'nan'],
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
