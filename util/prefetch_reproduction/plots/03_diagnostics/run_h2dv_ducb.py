#!/usr/bin/env python3
"""Matched H2DV DUCB validation for one or all workloads using the existing E2DV runner.

Run a fixed S256W12 reference, then online DUCB and 14 other fixed geometries.
An optional comparison reward adds one online run against the same fixed sweep.
--tuning-suite p0-p11 runs the twelve agreed policies in one global job pool.
--tuning-suite ipc-i0-i12 runs the thirteen IPC/threshold-penalty policies.
--reuse-fixed-experiment uses accepted fixed results and launches online runs only.
--fixed-l1-only runs one fixed local-only point per workload, without DUCB.
--fixed-only supports a fresh fixed sweep and optional matched Base PDIP runs.
--hierarchical-ucb calibrates online and performs masked set/way searches,
without loading offline measurements or launching a fixed sweep.
--atd-step-accesses sweeps ATD window sizes in the same global job pool.
Only the measurement core changes geometry. Other cores retain S256W12 unless
--pdip-measurement-core-only removes their PDIP instances entirely.
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime
from copy import deepcopy
import json
import math
from pathlib import Path
import shutil
import sys

from h2dv_ducb_metrics import ROOT, digest, read_metrics
from run_pdip_e2dv_matrix import run_one, set_option, backing_bytes


def now(): return datetime.now().astimezone().isoformat()


def tuning_profiles(suite='p0-p11'):
    """Named full policies; each suite varies one parameter from its base."""
    if suite == 'ipc-i4-i5':
        return {key: value for key, value in tuning_profiles('ipc-i0-i12').items()
                if key in ('online-I4', 'online-I5')}
    if suite == 'ipc-i0-i12':
        base = dict(step_accesses=50000, switch_warmup_accesses=1000,
                    gamma=.995, exploration=.010, reward_mode='ipc',
                    ipc_bandwidth_penalty=.05, bandwidth_penalty=False,
                    reward_weights=[.60, .40, 0, 0]) # unused compatibility field
        changes = [
            ('I0', 'IPC reference policy', {}),
            ('I1', '10k window', dict(step_accesses=10000)),
            ('I2', '20k window', dict(step_accesses=20000)),
            ('I3', '100k window', dict(step_accesses=100000)),
            ('I4', 'long switch warmup', dict(switch_warmup_accesses=3000)),
            ('I5', 'fast discount', dict(gamma=.990)),
            ('I6', 'slow discount', dict(gamma=.999)),
            ('I7', 'c .005', dict(exploration=.005)),
            ('I8', 'c .020', dict(exploration=.020)),
            ('I9', 'c .050', dict(exploration=.050)),
            ('I10', 'deduct .02', dict(ipc_bandwidth_penalty=.02)),
            ('I11', 'deduct .10', dict(ipc_bandwidth_penalty=.10)),
            ('I12', 'no bandwidth deduction', dict(ipc_bandwidth_penalty=0)),
        ]
        return {'online-' + label: dict(deepcopy(base), **change, label=label, description=description)
                for label, description, change in changes}
    if suite != 'p0-p11': raise ValueError('unknown tuning suite: ' + suite)
    base = dict(step_accesses=20000, switch_warmup_accesses=1000,
                gamma=.995, exploration=.10, reward_weights=[.60, .40, 0, 0],
                bandwidth_penalty=False)
    changes = [
        ('P0', 'reference policy', {}),
        ('P1', 'short window', dict(step_accesses=10000)),
        ('P2', 'long window', dict(step_accesses=50000)),
        ('P3', 'fast discount', dict(gamma=.99)),
        ('P4', 'slow discount', dict(gamma=.999)),
        ('P5', 'less exploration', dict(exploration=.05)),
        ('P6', 'more exploration', dict(exploration=.20)),
        ('P7', 'long switch warmup', dict(switch_warmup_accesses=3000)),
        ('P8', 'equal miss weights', dict(reward_weights=[.50, .50, 0, 0])),
        ('P9', 'higher FEC weight', dict(reward_weights=[.70, .30, 0, 0])),
        ('P10', 'five percent bandwidth weight', dict(reward_weights=[.57, .38, .025, .025])),
        ('P11', 'ten percent bandwidth weight', dict(reward_weights=[.54, .36, .05, .05])),
    ]
    return {'online-' + label: dict(deepcopy(base), **change, label=label, description=description)
            for label, description, change in changes}


def online_profiles(a):
    if getattr(a, 'tuning_suite', None):
        profiles = tuning_profiles(a.tuning_suite)
    else:
        profiles = scalar_profiles(a)
    result = {}
    for name, policy in profiles.items():
        for mode in getattr(a, 'selection_modes', ['legacy']):
            key = name if mode == 'legacy' else name + '-' + mode
            result[key] = dict(policy, selection_mode=mode,
                retest_interval=getattr(a, 'retest_interval', 4))
            if mode != 'legacy' and 'label' in policy:
                result[key]['label'] = policy['label'] + '-' + mode
    return result


def scalar_profiles(a):
    base = dict(step_accesses=a.step_accesses, switch_warmup_accesses=a.switch_warmup_accesses,
                gamma=a.gamma, exploration=a.exploration, reward_weights=a.reward_weights,
                bandwidth_penalty=getattr(a, 'reward_mode', 'mpki') == 'mpki' and not a.no_bandwidth_penalty,
                reward_mode=getattr(a, 'reward_mode', 'mpki'),
                ipc_bandwidth_penalty=getattr(a, 'ipc_bandwidth_penalty', .05))
    profiles = {'online': base}
    if getattr(a, 'comparison_weights', None) is not None:
        profiles['online-comparison'] = dict(base, reward_weights=a.comparison_weights)
    return profiles


INPUT_FLAGS = ('--workload', '--sid', '--kernel', '--disk',
               '--checkpoint-dir', '--simpoint-dir')


def functional_candidates(a, rows):
    """Use native Java workload names and the existing functional adapter layout.

    A synthetic SimPoint-0 index selects the functional start; it is not a
    representative SimPoint or an instruction offset into the checkpoint.
    """
    source = a.functional_checkpoint_root.resolve()
    if not source.is_dir():
        raise ValueError(f'functional checkpoint directory missing: {source}')
    tree = ast.parse((ROOT / 'gem5-configs/util/workloads.py').read_text())
    groups = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in (
                        'BENCHBASE_BMS', 'DACAPO_BMS', 'RENAISSANCE_BMS'):
                    groups[target.id] = ast.literal_eval(node.value)
    known = {prefix + name for group, prefix in (
        ('BENCHBASE_BMS', 'benchbase-'), ('DACAPO_BMS', 'dacapo-'),
        ('RENAISSANCE_BMS', 'renaissance-')) for name in groups[group]}
    names = sorted(p.name for p in source.iterdir() if p.is_dir())
    if a.workload != 'all':
        if a.workload not in names:
            raise ValueError(f'functional workload absent: {a.workload}')
        names = [a.workload]
    if not names or set(names) - known:
        raise ValueError(f'empty or unsupported functional workload scope: {set(names) - known}')
    template = next((row for row in rows if '--pdip-e2dv' in row['argv'] and
        Path(row['argv'][row['argv'].index('--kernel') + 1]).parent.name == source.name), None)
    if template is None:
        raise ValueError(f'no H2DV reference template for checkpoint family {source.name}')
    template = list(template['argv'])
    for flag in ('--h2dv-fixed-sets', '--h2dv-fixed-ways'):
        if flag in template:
            i = template.index(flag)
            del template[i:i + 2]
    if '--h2dv-fixed-l1-only' in template:
        template.remove('--h2dv-fixed-l1-only')
    if any(flag.startswith('--h2dv-ducb') for flag in template):
        raise ValueError('functional fixed sweep needs a fixed H2DV command template')
    for flag in ('--kernel', '--disk'):
        path = Path(template[template.index(flag) + 1])
        if not path.is_file():
            raise ValueError(f'{flag} input missing: {path}')
    links = a.out.resolve() / '.functional-inputs'
    candidates, inputs = {}, {}
    for name in names:
        checkpoint = source / name
        files = [checkpoint / 'm5.cpt', checkpoint / 'board.pc.south_bridge.ide.disks.image.cow']
        pmem = sorted(checkpoint.glob('board.physmem.store*.pmem'))
        if any(not f.is_file() or not f.stat().st_size for f in files) or not pmem:
            raise ValueError(f'incomplete functional checkpoint: {checkpoint}')
        inputs[name] = [dict(path=str(f), size=f.stat().st_size, mtime_ns=f.stat().st_mtime_ns)
                        for f in files + pmem]
        argv = list(template)
        for flag, value in (('--workload', name), ('--sid', 0),
                ('--checkpoint-dir', links / 'checkpoints'),
                ('--simpoint-dir', links / 'simpoints')):
            set_option(argv, flag, value)
        candidates[name] = dict(run=str(links / 'checkpoints' / name / 'cpt.SimPoint0'), argv=argv)
    return candidates, inputs


def stage_functional_inputs(a, names):
    # Match common.prepare_paper_inputs: private metadata/COW copies and shared
    # read-only checkpoint memory. The user-owned checkpoints are never edited.
    links = a.out.resolve() / '.functional-inputs'
    for name in names:
        source = a.functional_checkpoint_root.resolve() / name
        target = links / 'checkpoints' / name / 'cpt.SimPoint0'
        target.mkdir(parents=True)
        for filename in ('m5.cpt', 'board.pc.south_bridge.ide.disks.image.cow'):
            shutil.copy2(source / filename, target / filename)
        for pmem in source.glob('board.physmem.store*.pmem'):
            (target / pmem.name).symlink_to(pmem.resolve())
        simpoint = links / 'simpoints' / name
        simpoint.mkdir(parents=True)
        (simpoint / 'results.simpts').write_text('0 0\n')
        (simpoint / 'results.weights').write_text('1.0\n')


def base_control_commands(a, root, name, argv):
    commands = []
    if not getattr(a, 'base_pdip_registry', None): return commands
    sid = argv[argv.index('--sid') + 1]
    cmd = list(a.base_pdip_commands[name])
    for flag in ('--workload', '--sid', '--kernel', '--disk',
                 '--checkpoint-dir', '--simpoint-dir'):
        assert cmd[cmd.index(flag) + 1] == argv[argv.index(flag) + 1], (name, flag)
    assert '--disable-ptw-cache' in cmd
    run = root / 'base-pdip' / name / ('simpoint-' + sid)
    cmd[:3] = [argv[0], '--outdir=' + str(run), argv[2]]
    set_option(cmd, '--warmup-insts', a.warmup_insts)
    set_option(cmd, '--measurement-insts', a.measurement_insts)
    if a.pdip_measurement_core_only and '--pdip-measurement-core-only' not in cmd:
        cmd.append('--pdip-measurement-core-only')
    commands.append(dict(arm='Base-PDIP', run=str(run), argv=cmd))
    if getattr(a, 'include_base_fdip', False):
        run = root / 'base-fdip' / name / ('simpoint-' + sid)
        cmd = [arg for arg in cmd if arg not in (
            '--pdip', '--pdip-measurement-core-only', '--pdip-event-trigger-training')]
        cmd[1] = '--outdir=' + str(run)
        cmd.append('--fdp')
        commands.append(dict(arm='Base-FDIP', run=str(run), argv=cmd))
    return commands


def prepare_fixed_matrix(a, root, name, argv, common):
    commands = []
    ways = a.fixed_ways or [6, 12, 18]
    sid = argv[argv.index('--sid') + 1]
    for ns in (64, 128, 256, 512, 1024):
        for nw in ways:
            run = root / f'fixed-S{ns}W{nw}' / name / ('simpoint-' + sid)
            cmd = list(argv); cmd[1] = '--outdir=' + str(run)
            cmd += ['--h2dv-fixed-sets', str(ns), '--h2dv-fixed-ways', str(nw)]
            commands.append(dict(arm=f'S{ns}W{nw}', sets=ns, ways=nw,
                                 run=str(run), argv=cmd))
    if a.include_l1_only:
        run = root / 'fixed-L1-only' / name / ('simpoint-' + sid)
        cmd = list(argv); cmd[1] = '--outdir=' + str(run)
        cmd.append('--h2dv-fixed-l1-only')
        commands.append(dict(arm='L1-only', run=str(run), argv=cmd, backing_bytes=0))
    commands.extend(base_control_commands(a, root, name, argv))
    manifest = dict(created_at=now(), workload=name, runs=len(commands),
        warmup_insts=a.warmup_insts, measurement_insts=a.measurement_insts,
        jobs=a.jobs, timeout=a.timeout, **common, launch_argv=sys.argv,
        reference_commands=str(a.reference_commands.resolve()), fixed_only=True,
        changed_core=1, other_cores='FDIP only; no PDIP' if a.pdip_measurement_core_only else 'fixed S256W12',
        pdip_measurement_core_only=a.pdip_measurement_core_only,
        arm_sets=[64, 128, 256, 512, 1024], arm_ways=ways,
        include_l1_only=a.include_l1_only,
        base_pdip_registry=str(a.base_pdip_registry.resolve()) if a.base_pdip_registry else None,
        include_base_fdip=getattr(a, 'include_base_fdip', False),
        configuration_labels=[c['arm'] for c in commands],
        scope='Fixed configurations throughout warmup and ROI; no online learner; fresh measurements')
    (root / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return dict(name=name, root=root, commands=commands, baseline=None, online=None,
                manifest=manifest, states={c['arm']: 'pending' for c in commands})


def prepare(a, candidate, root, name, shared_binary, common):
    root.mkdir(parents=True, exist_ok=True)
    binary = root / 'binary/gem5.fast'
    if binary != shared_binary:
        binary.parent.mkdir()
        binary.symlink_to(shared_binary)
    argv = list(candidate['argv'])
    argv[0] = str(binary)
    if getattr(a, 'lazy_claim', False) or getattr(a, 'online_only', False):
        argv[2] = str(ROOT / 'gem5-configs/svr-simpoint-run-x86.py')
    if getattr(a, 'lazy_claim', False):
        argv.append('--pdip-e2dv-lazy-claim')
    if getattr(a, 'pdip_measurement_core_only', False):
        if '--pdip-measurement-core-only' not in argv:
            argv.append('--pdip-measurement-core-only')
    for flag, value in [('--pdip-e2dv-sets', 256), ('--pdip-e2dv-ways', 12),
                        ('--pdip-backing-size', str(backing_bytes(256, 12, True)) + 'B'),
                        ('--warmup-insts', a.warmup_insts),
                        ('--measurement-insts', a.measurement_insts)]:
        set_option(argv, flag, value)
    if getattr(a, 'fixed_only', False):
        return prepare_fixed_matrix(a, root, name, argv, common)
    if getattr(a, 'atd_weights', None):
        commands = []
        labels = [f'S{s}W{w}' for s in (64,128,256,512,1024) for w in (6,12,18)]
        allowed = sorted(labels.index(c) for c in (getattr(a, 'atd_candidates', None) or labels))
        fec_cycles = getattr(a, 'atd_fec_cycles', 0)
        fec_probability = getattr(a, 'atd_fec_probability', 100)
        fec_weight = getattr(a, 'atd_fec_weight', 1)
        feedback_slots = getattr(a, 'atd_feedback_slots', 32)
        switch_margin = getattr(a, 'atd_switch_margin', 0)
        for weight in a.atd_weights:
            arm = f'online-atd-hit{weight}'
            run = root / arm / name / Path(candidate['run']).name
            cmd = list(argv); cmd[1] = '--outdir=' + str(run)
            cmd += ['--h2dv-atd-weight', str(weight), '--h2dv-atd-seed', str(a.atd_seed),
                    '--h2dv-atd-switch-margin', str(switch_margin),
                    '--h2dv-ducb-only-db']
            if fec_cycles:
                cmd += ['--h2dv-atd-fec-cycles', str(fec_cycles),
                        '--h2dv-atd-fec-weight', str(fec_weight),
                        '--h2dv-atd-feedback-slots', str(feedback_slots),
                        '--h2dv-atd-fec-probability', str(fec_probability)]
            if getattr(a, 'atd_candidates', None):
                cmd += ['--h2dv-atd-arms', *map(str, allowed)]
            for flag, value in (('--pdip-e2dv-sets', 512), ('--pdip-e2dv-ways', 6),
                    ('--pdip-backing-size', '32768B'),
                    ('--h2dv-ducb-step', a.step_accesses),
                    ('--h2dv-ducb-switch-warmup', a.switch_warmup_accesses)):
                set_option(cmd, flag, value)
            row = dict(arm=arm, run=str(run), argv=cmd, atd_weight=weight)
            if getattr(a, 'atd_step_accesses', None):
                row['step_accesses'] = a.step_accesses
            commands.append(row)
        manifest = dict(created_at=now(), workload=name, runs=len(commands),
            warmup_insts=a.warmup_insts, measurement_insts=a.measurement_insts,
            jobs=a.jobs, timeout=a.timeout, **common, launch_argv=sys.argv,
            reference_commands=str(a.reference_commands.resolve()),
            controller='shared-atd',
            reward_mode='atd-feedback' if fec_cycles else 'atd-hit-count',
            atd_weights=a.atd_weights, atd_seed=a.atd_seed,
            atd_switch_margin=switch_margin,
            switch_rule='best_score - incumbent_score > atd_switch_margin; ties keep incumbent',
            sample_sets=64, tag_bits=10, atd_array_bytes=5954,
            metadata_sample_groups=[4,8,16,32,64], metadata_slots=2232,
            metadata_slot_bits=14, metadata_atd_bytes=3906, data_atd_bytes=2048,
            counter_bytes=120, score_only_counter_bytes=60,
            counter_model='split data/meta hit counters for audit; candidate scores derived; two query counters add 8B',
            atd_model='per-S shared tags with independent 6/12/18 survival masks; short-tag LRU; no payload/NRU/timing oracle',
            score=('ordinary hits + weight * useful issued lookup credits + FEC weight * FEC window credits'
                   if fec_cycles else 'ordinary predicted hits + weight * metadata predicted query hits'),
            atd_stream_version=6 if fec_cycles else 4,
            metadata_stream='accepted training allocates; shadow prediction hits touch; shadow misses do not insert',
            **(dict(atd_fec_cycles=fec_cycles, atd_fec_weight=fec_weight,
                    atd_fec_probability=fec_probability,
                    atd_feedback_slots=feedback_slots,
                    feedback_model='bounded lookup tokens; one tracked confirmed miss; same scored window only')
               if fec_cycles else {}),
            data_stream='core1 L1I/L1D demand misses plus demand hits on prefetched lines; both score and update LRU',
            action_count=len(allowed), allowed_arm_ids=allowed,
            allowed_configurations=[labels[i] for i in allowed], evaluated_action_count=15,
            arm_sets=[64,128,256,512,1024], arm_ways=[6,12,18],
            global_warmup_geometry='S512W6', initial_arm=9, pdip_measurement_core_only=True,
            other_cores='FDIP only; no PDIP', changed_core=1, reward_reference=None,
            step_accesses=a.step_accesses, switch_warmup_accesses=a.switch_warmup_accesses,
            trace_format='sqlite', trace_file='h2dv.sqlite',
            arithmetic_model='zero simulated-cycle; existing lazy reconfiguration costs retained',
            bandwidth_score='none: actual traffic recorded, no counterfactual bandwidth estimate')
        (root/'commands.json').write_text(json.dumps(commands, indent=2)+'\n')
        (root/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        return dict(name=name, root=root, commands=commands, baseline=None, online=commands[0],
                    manifest=manifest, states={r['arm']: 'pending' for r in commands})
    if getattr(a, 'hierarchical_ucb', False):
        run = root / 'online-hierarchical' / name / Path(candidate['run']).name
        argv[1] = '--outdir=' + str(run)
        argv += ['--h2dv-ducb-selection-mode', 'hierarchical', '--h2dv-ducb-only-db']
        for flag, value in (
            ('--h2dv-ducb-reward-mode', 'ipc'), ('--h2dv-ducb-gamma', a.gamma),
            ('--h2dv-ducb-c', a.exploration), ('--h2dv-ducb-step', a.step_accesses),
            ('--h2dv-ducb-switch-warmup', a.switch_warmup_accesses),
            ('--h2dv-ducb-ipc-bandwidth-penalty', a.ipc_bandwidth_penalty),
            ('--h2dv-ducb-calibration-epochs', a.calibration_epochs),
            ('--h2dv-ducb-sets-epochs', a.sets_epochs),
            ('--h2dv-ducb-ways-epochs', a.ways_epochs)):
            set_option(argv, flag, value)
        if getattr(a, 'hierarchical_continuous', False):
            argv.append('--h2dv-ducb-hierarchical-continuous')
        soft_reset = getattr(a, 'soft_reset_epochs', 100) if getattr(a, 'hierarchical_soft_reset', False) else 0
        if soft_reset:
            set_option(argv, '--h2dv-ducb-soft-reset-epochs', soft_reset)
        command = dict(arm='online-hierarchical', run=str(run), argv=argv)
        manifest = dict(created_at=now(), workload=name, runs=1, **common,
            warmup_insts=a.warmup_insts, measurement_insts=a.measurement_insts,
            jobs=a.jobs, timeout=a.timeout, launch_argv=sys.argv,
            reference_commands=str(a.reference_commands.resolve()),
            reference_source='Online S256W12 calibration; pooled counters, frozen within each search round',
            hierarchical_ucb=True, calibration_epochs=a.calibration_epochs,
            sets_epochs=a.sets_epochs, ways_epochs=a.ways_epochs,
            anchor_ways=12, way_candidates=[6, 12, 18],
            step_accesses=a.step_accesses, switch_warmup_accesses=a.switch_warmup_accesses,
            gamma=a.gamma, exploration=a.exploration, ipc_bandwidth_penalty=a.ipc_bandwidth_penalty,
            changed_core=1, other_cores='FDIP only; no PDIP', pdip_measurement_core_only=True,
            trace_format='sqlite', trace_file='h2dv.sqlite', only_h2dv_db=True,
            controller_start='After global warmup dump/reset; fixed S256W12 during warmup',
            arithmetic_model='Zero simulated-cycle controller arithmetic; existing reconfiguration costs retained',
            restart_search=getattr(a, 'hierarchical_continuous', False), offline_results_reused=False)
        manifest.update(soft_reset_epochs=soft_reset,
            local_refinement='Incumbent first, adjacent sets then ways; one fresh epoch each, ties retain incumbent' if soft_reset else None,
            reference_frozen_for_roi=bool(soft_reset), preserve_learning_history=bool(soft_reset))
        (root / 'commands.json').write_text(json.dumps([command], indent=2) + '\n')
        (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        return dict(name=name, root=root, commands=[command], baseline=None, online=command,
                    manifest=manifest, states={command['arm']: 'pending'})
    if getattr(a, 'fixed_l1_only', False):
        run = root / 'fixed-L1-only' / name / Path(candidate['run']).name
        argv[1] = '--outdir=' + str(run)
        argv.append('--h2dv-fixed-l1-only')
        command = dict(arm='L1-only', backing_bytes=0, run=str(run), argv=argv)
        manifest = dict(created_at=now(), workload=name, runs=1, jobs=a.jobs, timeout=a.timeout,
            warmup_insts=a.warmup_insts, measurement_insts=a.measurement_insts, **common,
            reference_commands=str(a.reference_commands.resolve()), launch_argv=sys.argv,
            fixed_l1_only=True, changed_core=1,
            other_cores='FDIP only; no PDIP' if getattr(a, 'pdip_measurement_core_only', False) else 'fixed S256W12',
            pdip_measurement_core_only=getattr(a, 'pdip_measurement_core_only', False),
            local_entries='inherited from reference', backing_bytes=0,
            scope='fixed L1-only throughout warmup and ROI; no online learner')
        (root / 'commands.json').write_text(json.dumps([command], indent=2) + '\n')
        (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        return dict(name=name, root=root, commands=[command], baseline=None, online=None,
                    manifest=manifest, states={'L1-only': 'pending'})
    commands = []
    for ns in (64, 128, 256, 512, 1024):
        for nw in (6, 12, 18):
            run = root / f'fixed-S{ns}W{nw}' / name / Path(candidate['run']).name
            cmd = list(argv); cmd[1] = '--outdir=' + str(run)
            cmd += ['--h2dv-fixed-sets', str(ns), '--h2dv-fixed-ways', str(nw)]
            commands.append(dict(arm=f'S{ns}W{nw}', sets=ns, ways=nw,
                                 run=str(run), argv=cmd))
    baseline = next(row for row in commands if row['sets'] == 256 and row['ways'] == 12)
    run = root / 'online' / name / Path(candidate['run']).name
    cmd = list(argv); cmd[1] = '--outdir=' + str(run)
    cmd += ['--h2dv-ducb-reference', str(root / 'reference.json')]
    cmd.append('--h2dv-ducb-only-db')
    set_option(cmd, '--h2dv-ducb-step', a.step_accesses)
    set_option(cmd, '--h2dv-ducb-switch-warmup', a.switch_warmup_accesses)
    set_option(cmd, '--h2dv-ducb-gamma', a.gamma)
    set_option(cmd, '--h2dv-ducb-c', a.exploration)
    cmd += ['--h2dv-ducb-weights'] + [str(w) for w in a.reward_weights]
    online = dict(arm='online', run=str(run), argv=cmd)
    if a.no_bandwidth_penalty:
        cmd.append('--h2dv-ducb-no-bandwidth-penalty')
    profiles = online_profiles(a)
    for arm, policy in profiles.items():
        variant = deepcopy(online)
        variant['arm'] = arm
        variant['run'] = str(root / arm / name / Path(candidate['run']).name)
        variant['argv'][1] = '--outdir=' + variant['run']
        for flag, key in (('--h2dv-ducb-step', 'step_accesses'),
                          ('--h2dv-ducb-switch-warmup', 'switch_warmup_accesses'),
                          ('--h2dv-ducb-gamma', 'gamma'), ('--h2dv-ducb-c', 'exploration')):
            set_option(variant['argv'], flag, policy[key])
        index = variant['argv'].index('--h2dv-ducb-weights') + 1
        variant['argv'][index:index + 4] = [str(w) for w in policy['reward_weights']]
        penalty_flag = '--h2dv-ducb-no-bandwidth-penalty'
        if penalty_flag in variant['argv']: variant['argv'].remove(penalty_flag)
        if policy.get('reward_mode', 'mpki') == 'mpki' and not policy['bandwidth_penalty']:
            variant['argv'].append(penalty_flag)
        set_option(variant['argv'], '--h2dv-ducb-reward-mode', policy.get('reward_mode', 'mpki'))
        set_option(variant['argv'], '--h2dv-ducb-ipc-bandwidth-penalty', policy.get('ipc_bandwidth_penalty', .05))
        set_option(variant['argv'], '--h2dv-ducb-selection-mode', policy['selection_mode'])
        set_option(variant['argv'], '--h2dv-ducb-retest-interval', policy['retest_interval'])
        if getattr(a, 'max_snake_start', False):
            set_option(variant['argv'], '--h2dv-ducb-initial-order', 'max-snake')
            for flag, value in (('--pdip-e2dv-sets', 1024), ('--pdip-e2dv-ways', 18),
                                ('--pdip-backing-size', '196608B')):
                set_option(variant['argv'], flag, value)
        if getattr(a, 'four_tier_start', False):
            initial_order = ('four-tier-performance' if getattr(a, 'four_tier_order', 'descending') == 'performance'
                             else 'four-tier-max')
            set_option(variant['argv'], '--h2dv-ducb-initial-order', initial_order)
            for flag, value in (('--pdip-e2dv-sets', 1024), ('--pdip-e2dv-ways', 12),
                                ('--pdip-backing-size', '131072B')):
                set_option(variant['argv'], flag, value)
        if getattr(a, 'include_l1_only', False):
            variant['argv'].append('--h2dv-ducb-include-l1-only')
        commands.append(variant)
    online = next(row for row in commands if row['arm'] == next(iter(profiles)))
    reused = getattr(a, 'reuse_fixed_experiment', None)
    reused_info = None
    if reused is not None:
        source_manifest = json.loads((reused / 'manifest.json').read_text())
        source = reused / name if source_manifest['workload'] == 'all' else reused
        acceptance = (reused / 'analysis' / name / 'acceptance.json'
                      if source_manifest['workload'] == 'all' else reused / 'analysis/acceptance.json')
        accepted = json.loads(acceptance.read_text())
        assert accepted['validation']['passed'] and accepted['failures'] == 0
        assert source_manifest['warmup_insts'] == a.warmup_insts
        assert source_manifest['measurement_insts'] == a.measurement_insts
        fixed = [row for row in json.loads((source / 'commands.json').read_text()) if 'sets' in row]
        assert len(fixed) == 15
        old_baseline = next(row for row in fixed if row['arm'] == 'S256W12')
        def normalized(command):
            command = list(command[2:])
            for flag in ('--h2dv-fixed-sets', '--h2dv-fixed-ways'):
                if flag in command:
                    index = command.index(flag); del command[index:index + 2]
            return command
        assert normalized(old_baseline['argv']) == normalized(argv), 'reused workload/configuration mismatch'
        (root / 'reused-fixed-commands.json').write_text(json.dumps(fixed, indent=2) + '\n')
        reference = json.loads((source / 'reference.json').read_text())
        assert reference['source_run'] == old_baseline['run']
        reference['controller_binary_sha256'] = common['binary_sha256']
        (root / 'reference.json').write_text(json.dumps(reference, indent=2) + '\n')
        reused_info = dict(source_experiment=str(reused.resolve()), source_workload=str(source.resolve()),
            binary_sha256=source_manifest['binary_sha256'], acceptance_sha256=digest(acceptance),
            binary_matches_controller=source_manifest['binary_sha256'] == common['binary_sha256'],
            scope='user-requested reuse of accepted fixed measurements; binary differences disclosed')
        commands = [row for row in commands if 'sets' not in row]
        baseline = None
    if getattr(a, 'online_only', False):
        commands = [r for r in commands if r is baseline or r['arm'].startswith('online')]
    reused_reference = getattr(a, 'reuse_reference_experiment', None)
    reference_info = None
    if reused_reference is not None:
        source_manifest = json.loads((reused_reference / 'manifest.json').read_text())
        binary_matches = source_manifest['binary_sha256'] == common['binary_sha256']
        assert binary_matches or getattr(a, 'allow_reference_binary_mismatch', False), 'reference binary mismatch'
        assert source_manifest['warmup_insts'] == a.warmup_insts
        assert source_manifest['measurement_insts'] == a.measurement_insts
        assert source_manifest['pdip_measurement_core_only']
        source = reused_reference / name if source_manifest['workload'] == 'all' else reused_reference
        old_baseline = next(r for r in json.loads((source / 'commands.json').read_text())
                            if r['arm'] == 'S256W12')
        def reference_args(command):
            return [v for v in command[3:] if v != '--pdip-e2dv-lazy-claim']
        assert reference_args(old_baseline['argv']) == reference_args(baseline['argv']), 'reference configuration mismatch'
        reference_path = source / 'reference.json'
        reference = json.loads(reference_path.read_text())
        assert reference['binary_sha256'] == source_manifest['binary_sha256']
        assert reference['source_run'] == old_baseline['run']
        measured = read_metrics(Path(old_baseline['run']), a.warmup_insts, a.measurement_insts)
        assert reference['raw'] == measured, 'reference counters/provenance mismatch'
        (root / 'reference.json').write_text(json.dumps(reference, indent=2) + '\n')
        reference_info = dict(source_reference=str(reference_path.resolve()),
            reference_sha256=digest(reference_path), source_run=old_baseline['run'],
            binary_sha256=source_manifest['binary_sha256'],
            controller_binary_sha256=common['binary_sha256'],
            binary_matches_controller=binary_matches,
            source_lazy_claim=source_manifest.get('lazy_claim', False),
            scope='user-requested shared reward reference; no fixed/reference simulation launched')
        commands = [r for r in commands if r['arm'].startswith('online')]
        baseline = None
    commands.extend(base_control_commands(a, root, name, argv))
    (root / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')
    manifest = dict(created_at=now(), workload=name, runs=len(commands),
                    warmup_insts=a.warmup_insts, measurement_insts=a.measurement_insts,
                    jobs=a.jobs, timeout=a.timeout, reference_arm='S256W12',
                    reference_commands=str(a.reference_commands.resolve()),
                    **common,
                    launch_argv=sys.argv, changed_core=1,
                    other_cores='FDIP only; no PDIP' if getattr(a, 'pdip_measurement_core_only', False) else 'fixed S256W12',
                    pdip_measurement_core_only=getattr(a, 'pdip_measurement_core_only', False),
                    arm_sets=[64, 128, 256, 512, 1024], arm_ways=[6, 12, 18],
                    step_accesses=a.step_accesses,
                    switch_warmup_accesses=a.switch_warmup_accesses,
                    gamma=a.gamma, exploration=a.exploration,
                    reward_weights=a.reward_weights, bandwidth_limit=1.05,
                    trace_format='sqlite', trace_file='h2dv.sqlite', only_h2dv_db=True,
                    bandwidth_penalty=not a.no_bandwidth_penalty,
                    arithmetic_model='zero simulated-cycle; existing reconfiguration costs retained')
    manifest['include_l1_only'] = getattr(a, 'include_l1_only', False)
    manifest['online_only'] = getattr(a, 'online_only', False)
    manifest['action_count'] = 16 if manifest['include_l1_only'] else 15
    manifest['action_labels'] = [f'S{s}W{w}' for s in manifest['arm_sets'] for w in manifest['arm_ways']] + (['L1-only'] if manifest['include_l1_only'] else [])
    manifest['online_variants'] = {arm: policy['reward_weights'] for arm, policy in profiles.items()}
    manifest['online_parameters'] = profiles
    manifest['controller_start'] = 'after global warmup dump/reset; fixed S256W12 during global warmup'
    manifest['initial_order'] = 'max-snake' if getattr(a, 'max_snake_start', False) else 'ascending'
    manifest['global_warmup_geometry'] = 'S1024W18' if getattr(a, 'max_snake_start', False) else 'S256W12'
    if getattr(a, 'max_snake_start', False):
        manifest['controller_start'] = 'after global warmup dump/reset; fixed S1024W18 during global warmup'
        manifest['initial_exploration_labels'] = [manifest['action_labels'][i] for i in
            (14, 13, 12, 9, 10, 11, 8, 7, 6, 3, 4, 5, 2, 1, 0)]
    if getattr(a, 'four_tier_start', False):
        manifest.update(initial_order='four-tier-max', global_warmup_geometry='S1024W12',
            controller_start='after global warmup dump/reset; fixed S1024W12 during global warmup',
            action_count=4, action_labels=['S128W12', 'S512W6', 'S1024W6', 'S1024W12'],
            action_ids=[4, 9, 12, 13],
            initial_exploration_labels=['S1024W12', 'S1024W6', 'S512W6', 'S128W12'],
            action_space='Four enabled arms; preserve original 15-slot trace IDs, inactive states remain zero')
        if getattr(a, 'four_tier_order', 'descending') == 'performance':
            manifest.update(initial_order='four-tier-performance',
                initial_exploration_labels=['S1024W12', 'S512W6', 'S128W12', 'S1024W6'])
    manifest['nearby_reference'] = 'arithmetic mean of bracketing S256W12 IPC; fixed bandwidth thresholds'
    manifest.update(reward_mode=getattr(a, 'reward_mode', 'mpki'),
                    ipc_bandwidth_penalty=getattr(a, 'ipc_bandwidth_penalty', .05),
                    bandwidth_penalty=next(iter(profiles.values()))['bandwidth_penalty'])
    if getattr(a, 'tuning_suite', None): manifest['tuning_suite'] = a.tuning_suite
    if reused_info is not None: manifest['reused_fixed'] = reused_info
    if reference_info is not None: manifest['reused_reference'] = reference_info
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return dict(name=name, root=root, commands=commands, baseline=baseline, online=online,
                manifest=manifest, states={row['arm']: 'pending' for row in commands})


def save_status(root, states):
    result = dict(updated_at=now(), completed=sum(v == 'complete' for v in states.values()),
                  total=len(states), failed=sum(v in ('failed', 'skipped') for v in states.values()),
                  arms=states)
    temp = root / 'status.tmp'
    temp.write_text(json.dumps(result, indent=2) + '\n')
    temp.replace(root / 'status.json')


def save_matrix(root, contexts, names, **manifest_overrides):
    manifest = dict(contexts[0]['manifest'], workload='all', workloads=names,
                    runs=sum(len(ctx['commands']) for ctx in contexts))
    manifest.update(manifest_overrides)
    (root / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    commands = [dict(row, workload=ctx['name']) for ctx in contexts for row in ctx['commands']]
    (root / 'commands.json').write_text(json.dumps(commands, indent=2) + '\n')


def save_reference(ctx, a):
    baseline = ctx['baseline']
    measured = read_metrics(Path(baseline['run']), a.warmup_insts, a.measurement_insts)
    reference = dict(metrics=measured['metrics'],
                     mpki_scale=[max(v, 1.0) for v in measured['metrics'][:2]],
                     source_run=baseline['run'], binary_sha256=ctx['manifest']['binary_sha256'],
                     definitions=['measurement-core finalizedFECs MPKI',
                                  'measurement-core L2 demandMisses MPKI',
                                  'measurement-core L2/L3 bidirectional payload B/tick',
                                  'system DRAM issued burst B/tick'], raw=measured)
    (ctx['root'] / 'reference.json').write_text(json.dumps(reference, indent=2) + '\n')


def execute(contexts, a, status):
    # One shared executor bounds gem5 concurrency across every workload and arm.
    # A workload's online run is admitted only after its own reference passes.
    with ThreadPoolExecutor(max_workers=a.jobs) as pool:
        futures = {}
        def submit(ctx, row):
            ctx['states'][row['arm']] = 'submitted'
            future = pool.submit(run_one, (Path(row['run']), row['argv']), a.timeout)
            futures[future] = (ctx, row)
        for ctx in contexts:
            if ctx['baseline'] is None:
                for row in ctx['commands']: submit(ctx, row)
            else:
                submit(ctx, ctx['baseline'])
        status()
        while futures:
            done, _ = wait(futures, return_when=FIRST_COMPLETED)
            for future in done:
                ctx, row = futures.pop(future)
                passed = False
                try:
                    passed = future.result()['complete']
                    if passed and ctx.get('manifest', {}).get('controller') == 'shared-atd':
                        sys.path.insert(0, str(ROOT/'util/prefetch_reproduction/plots/05_smoke_setup'))
                        from validate_h2dv_atd import validate as validate_atd
                        checked = validate_atd(Path(row['run']), a.warmup_insts, a.measurement_insts)
                        (Path(row['run'])/'atd-validation.json').write_text(json.dumps(checked,indent=2)+'\n')
                    if passed and row is ctx['baseline']: save_reference(ctx, a)
                except Exception as error:
                    passed = False
                    Path(row['run']).mkdir(parents=True, exist_ok=True)
                    (Path(row['run']) / 'runner-error.txt').write_text(repr(error))
                ctx['states'][row['arm']] = 'complete' if passed else 'failed'
                if row is ctx['baseline']:
                    if passed:
                        pending = [r for r in ctx['commands'] if r is not ctx['baseline']]
                        pending.sort(key=lambda r: not r['arm'].startswith('online'))
                        for item in pending: submit(ctx, item)
                    else:
                        for arm in ctx['states']:
                            if ctx['states'][arm] == 'pending': ctx['states'][arm] = 'skipped'
                status()
                print(now(), ctx.get('status_prefix', ctx['name']), row['arm'],
                      ctx['states'][row['arm']], flush=True)
    if any(v != 'complete' for c in contexts for v in c['states'].values()):
        raise SystemExit('incomplete H2DV validation; no aggregate accepted')
    print(now(), 'all runs complete; analysis/acceptance still required', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--reference-commands', type=Path, required=True)
    p.add_argument('--workload', required=True, help='Workload name or all (one saved SimPoint per workload)')
    p.add_argument('--binary', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--jobs', type=int, default=16)
    p.add_argument('--atd-weights', type=int, nargs='+', choices=[1,2,4,8],
                   help='Shared ATD suite: one policy per metadata hit weight; no reference simulations')
    p.add_argument('--atd-seed', type=int, default=1)
    p.add_argument('--atd-switch-margin', type=int, default=0,
                   help='Switch only when best score minus incumbent score strictly exceeds this margin')
    p.add_argument('--atd-fec-cycles', type=int, default=0,
                   help='Enable deferred ATD scoring; confirmed-miss FEC window in core cycles')
    p.add_argument('--atd-fec-probability', type=int, default=100,
                   help='Percent of eligible FEC window events credited; shared draw across candidates')
    p.add_argument('--atd-fec-weight', type=int, default=1,
                   help='Points per qualifying FEC; 0 selects useful-feedback scoring alone')
    p.add_argument('--atd-feedback-slots', type=int, default=32,
                   help='Maximum tracked lookups per scored window at a time')
    p.add_argument('--atd-candidates', nargs='+',
                   choices=[f'S{s}W{w}' for s in (64,128,256,512,1024) for w in (6,12,18)],
                   help='Restrict selectable ATD geometries; must include S512W6; shadow audit remains15')
    p.add_argument('--disable-ptw-cache', action='store_true', default=True,
                   help='PTW-off is required; reference commands must already disable PTW cache')
    p.add_argument('--timeout', type=int, default=12000)
    p.add_argument('--warmup-insts', type=int, default=10_000_000)
    p.add_argument('--measurement-insts', type=int, default=100_000_000)
    p.add_argument('--step-accesses', type=int, default=5000)
    p.add_argument('--atd-step-accesses', type=int, nargs='+', metavar='ACCESSES',
                   help='Sweep distinct ATD window sizes in one global pool; replaces --step-accesses')
    p.add_argument('--switch-warmup-accesses', type=int, default=1000)
    p.add_argument('--gamma', type=float, default=.99)
    p.add_argument('--exploration', type=float, default=.05)
    p.add_argument('--reward-weights', type=float, nargs=4, default=[.35, .25, .20, .20],
                   metavar=('FEC', 'L2', 'BW23', 'DRAM'))
    p.add_argument('--comparison-weights', type=float, nargs=4,
                   metavar=('FEC', 'L2', 'BW23', 'DRAM'),
                   help='Run a second online reward against the same fresh fixed sweep')
    p.add_argument('--tuning-suite', choices=['p0-p11', 'ipc-i0-i12', 'ipc-i4-i5'],
                   help='Named policy suite; requires fixed-result reuse; legacy hard penalty off')
    p.add_argument('--include-l1-only', action='store_true',
                   help='Include local-only action, or a fixed local-only run with --fixed-only')
    p.add_argument('--fixed-only', action='store_true',
                   help='Fresh fixed matrix only; no DUCB or reuse of old measurements')
    p.add_argument('--online-only', action='store_true',
                   help='Measure fresh S256W12 reference and online policies; omit the other fixed geometries')
    p.add_argument('--lazy-claim', action='store_true',
                   help='Opt-in timed ownership checks and first-write backing claims; core1-only runs')
    p.add_argument('--max-snake-start', action='store_true',
                   help='Online legacy 15-arm lazy DUCB: global S1024W18 warmup, then max-first snake initialization')
    p.add_argument('--four-tier-start', action='store_true',
                   help='Online lazy legacy DUCB restricted to S128W12/S512W6/S1024W6/S1024W12; maximum warmup and descending initialization')
    p.add_argument('--four-tier-order', choices=['descending', 'performance'], default='descending',
                   help='With --four-tier-start: descending=128/64/32/16KiB; performance=128/32/16/64KiB (offline-ranked, not performance-validated)')
    p.add_argument('--reuse-reference-experiment', type=Path,
                   help='With --online-only, reuse saved same-binary reward references and launch online tasks only')
    p.add_argument('--allow-reference-binary-mismatch', action='store_true',
                   help='Explicitly reuse the old reward scale with a new binary; record both hashes, without treating it as a matched performance baseline')
    p.add_argument('--hierarchical-ucb', action='store_true',
                   help='Online calibration, five-set UCB, three-way UCB, then lock; core1 PDIP only; no offline reference')
    p.add_argument('--hierarchical-continuous', action='store_true',
                   help='Repeat online calibration/set/way search without locking; requires --hierarchical-ucb')
    p.add_argument('--hierarchical-soft-reset', action='store_true',
                   help='Keep learned state, hold the winner, periodically remeasure its adjacent sets/ways')
    p.add_argument('--soft-reset-epochs', type=int, default=100,
                   help='Stable valid epochs between local sweeps when --hierarchical-soft-reset is enabled')
    p.add_argument('--calibration-epochs', type=int, default=3)
    p.add_argument('--sets-epochs', type=int, default=15)
    p.add_argument('--ways-epochs', type=int, default=9)
    p.add_argument('--fixed-ways', type=int, nargs='+', choices=[4, 6, 8, 12, 16, 18],
                   help='Ways for --fixed-only; defaults to the original 6/12/18')
    p.add_argument('--pdip-measurement-core-only', action='store_true',
                   help='Keep PDIP only on core1; core0/core2 have FDIP only')
    p.add_argument('--base-pdip-registry', type=Path,
                   help='With --fixed-only, rerun each selected Base PDIP command using the same binary and core scope')
    p.add_argument('--include-base-fdip', action='store_true',
                   help='With --fixed-only and --base-pdip-registry, measure matched FDIP-only controls too')
    p.add_argument('--functional-checkpoint-root', type=Path,
                   help='With --fixed-only, enumerate native Java workload directories and start from functional checkpoints')
    p.add_argument('--selection-modes', nargs='+', choices=['legacy', 'retest', 'nearby', 'combined'],
                   default=['legacy'], help='Cross each online policy with these controller modes')
    p.add_argument('--retest-interval', type=int, default=4,
                   help='Force oldest candidate every N choices after initialization')
    p.add_argument('--fixed-l1-only', action='store_true',
                   help='Run only fixed measurement-core L1-only; no DUCB and no fixed sweep')
    p.add_argument('--reward-mode', choices=['mpki', 'ipc'], default='mpki')
    p.add_argument('--ipc-bandwidth-penalty', type=float, default=.05,
                   help='Deduct once if either bandwidth exceeds 105% in IPC mode; zero disables deduction')
    p.add_argument('--reuse-fixed-experiment', type=Path,
                   help='Reuse accepted fixed runs and reference; launch only online tasks')
    p.add_argument('--no-bandwidth-penalty', action='store_true',
                   help='Disable the 105% hard penalty, retaining all four weighted terms')
    p.add_argument('--dry-run', action='store_true', help='Save commands without launching gem5')
    a = p.parse_args()
    if (not 0 <= a.atd_switch_margin <= 0xffffffff or
            (a.atd_switch_margin and not a.atd_weights)):
        p.error('--atd-switch-margin must be uint32 and requires --atd-weights')
    if (not 0 <= a.atd_fec_probability <= 100 or not 0 <= a.atd_fec_cycles <= 65535 or not 0 <= a.atd_fec_weight <= 255 or
            not 1 <= a.atd_feedback_slots <= 256 or
            (a.atd_fec_cycles and not a.atd_weights)):
        p.error('Invalid deferred ATD settings; nonzero --atd-fec-cycles requires --atd-weights')
    if a.atd_candidates is not None and (not a.atd_weights or
            len(set(a.atd_candidates)) != len(a.atd_candidates) or 'S512W6' not in a.atd_candidates):
        p.error('--atd-candidates requires --atd-weights, unique configurations and S512W6')
    if a.atd_weights:
        if (len(set(a.atd_weights)) != len(a.atd_weights) or not 1 <= a.atd_seed <= 0xffffffff or
                not a.lazy_claim or not a.pdip_measurement_core_only or not a.online_only or
                a.fixed_only or a.fixed_l1_only or a.include_l1_only or a.hierarchical_ucb or
                a.four_tier_start or a.max_snake_start or a.tuning_suite or a.comparison_weights or
                a.reuse_reference_experiment or a.reuse_fixed_experiment or a.base_pdip_registry or
                a.selection_modes != ['legacy'] or a.reward_mode != 'mpki' or
                a.fixed_ways or a.functional_checkpoint_root or a.include_base_fdip):
            p.error('ATD requires core1-only lazy --online-only, unique weights, nonzero uint32 seed; excludes reference/fixed/DUCB modes')

    if a.four_tier_order != 'descending' and not a.four_tier_start:
        p.error('--four-tier-order performance requires --four-tier-start')
    if a.four_tier_start and (a.max_snake_start or not a.online_only or not a.lazy_claim or
            not a.pdip_measurement_core_only or a.selection_modes != ['legacy'] or
            a.include_l1_only or a.hierarchical_ucb or a.fixed_only or
            a.fixed_l1_only or a.reuse_fixed_experiment or a.tuning_suite):
        p.error('--four-tier-start requires core1-only lazy --online-only legacy DUCB and excludes --max-snake-start')
    if a.max_snake_start and (not a.online_only or not a.lazy_claim or
            not a.pdip_measurement_core_only or a.selection_modes != ['legacy'] or
            a.include_l1_only or a.hierarchical_ucb or a.fixed_only or
            a.fixed_l1_only or a.reuse_fixed_experiment or a.tuning_suite):
        p.error('--max-snake-start requires core1-only lazy --online-only legacy 15-arm DUCB')
    if a.allow_reference_binary_mismatch and a.reuse_reference_experiment is None:
        p.error('--allow-reference-binary-mismatch requires --reuse-reference-experiment')
    if a.reuse_reference_experiment is not None:
        if (not a.online_only or not a.pdip_measurement_core_only or
                a.reuse_fixed_experiment or a.base_pdip_registry):
            p.error('--reuse-reference-experiment requires core1-only --online-only and excludes fixed reuse/Base PDIP runs')
        a.reuse_reference_experiment = a.reuse_reference_experiment.resolve()
    if a.hierarchical_continuous and not a.hierarchical_ucb:
        p.error('--hierarchical-continuous requires --hierarchical-ucb')
    if a.hierarchical_soft_reset and (not a.hierarchical_ucb or a.hierarchical_continuous):
        p.error('--hierarchical-soft-reset requires --hierarchical-ucb and excludes --hierarchical-continuous')
    if not 1 <= a.soft_reset_epochs <= 0xffffffff:
        p.error('--soft-reset-epochs must be a positive uint32 epoch interval')
    if a.hierarchical_ucb:
        if (a.fixed_only or a.fixed_l1_only or a.fixed_ways or a.include_l1_only or
                a.base_pdip_registry or a.reuse_fixed_experiment or a.tuning_suite or
                a.comparison_weights or a.selection_modes != ['legacy'] or a.no_bandwidth_penalty):
            p.error('--hierarchical-ucb excludes fixed/online suites, L1-only and offline-result reuse')
        if a.calibration_epochs < 1 or a.sets_epochs < 5 or a.ways_epochs < 3:
            p.error('hierarchical budgets require calibration>=1, sets>=5 and ways>=3')
        a.reward_mode = 'ipc'
        a.pdip_measurement_core_only = True
    if a.fixed_only and (a.fixed_l1_only or a.reuse_fixed_experiment or a.tuning_suite or
                         a.comparison_weights or a.selection_modes != ['legacy']):
        p.error('--fixed-only excludes online options, fixed-result reuse and --fixed-l1-only')
    if a.fixed_ways is not None and not a.fixed_only:
        p.error('--fixed-ways requires --fixed-only')
    if a.fixed_ways is not None and len(set(a.fixed_ways)) != len(a.fixed_ways):
        p.error('--fixed-ways must not contain duplicates')
    if a.lazy_claim and (not a.pdip_measurement_core_only or a.reuse_fixed_experiment):
        p.error('--lazy-claim requires core1-only PDIP and fresh fixed/reference measurements')
    if a.online_only and (a.fixed_only or a.fixed_l1_only or a.reuse_fixed_experiment or a.hierarchical_ucb):
        p.error('--online-only excludes fixed-only, fixed-l1-only, reused fixed and hierarchical modes')
    if a.base_pdip_registry and not (a.fixed_only or a.online_only):
        p.error('--base-pdip-registry requires --fixed-only or --online-only')
    if a.include_base_fdip and not a.base_pdip_registry:
        p.error('--include-base-fdip requires --fixed-only and --base-pdip-registry')
    if a.functional_checkpoint_root and (not a.fixed_only or not a.pdip_measurement_core_only):
        p.error('--functional-checkpoint-root requires --fixed-only and --pdip-measurement-core-only')
    if a.fixed_l1_only and (a.tuning_suite or a.include_l1_only or a.reuse_fixed_experiment or
                           a.comparison_weights is not None or a.selection_modes != ['legacy']):
        p.error('--fixed-l1-only cannot be combined with online policies or fixed-result reuse')
    if a.tuning_suite:
        if a.reuse_fixed_experiment is None:
            p.error('the tuning suite requires --reuse-fixed-experiment; no fixed runs will be launched')
        scalar_options = ('--step-accesses', '--switch-warmup-accesses', '--gamma',
                          '--exploration', '--reward-weights', '--comparison-weights',
                          '--reward-mode', '--ipc-bandwidth-penalty')
        if any(arg.split('=', 1)[0] in scalar_options for arg in sys.argv[1:]):
            p.error('the named tuning suite defines all policy parameters; omit individual policy options')
        if a.tuning_suite.startswith('ipc-') and a.no_bandwidth_penalty:
            p.error('IPC suite defines its deductions; omit the legacy --no-bandwidth-penalty')
        for key, value in next(iter(tuning_profiles(a.tuning_suite).values())).items():
            if key not in ('bandwidth_penalty', 'label', 'description'): setattr(a, key, value)
        a.no_bandwidth_penalty = True
    elif a.reward_mode == 'ipc':
        forbidden = ('--reward-weights', '--comparison-weights', '--no-bandwidth-penalty')
        if any(arg.split('=', 1)[0] in forbidden for arg in sys.argv[1:]):
            p.error('IPC mode uses only IPC and --ipc-bandwidth-penalty; omit legacy reward options')
    if len(set(a.selection_modes)) != len(a.selection_modes) or a.retest_interval < 1:
        p.error('selection modes must be unique; retest interval must be positive')
    if any(mode != 'legacy' for mode in a.selection_modes) and a.reward_mode != 'ipc':
        p.error('retest/nearby/combined modes require IPC reward')
    if not math.isfinite(a.ipc_bandwidth_penalty) or a.ipc_bandwidth_penalty < 0:
        p.error('IPC bandwidth penalty must be finite and nonnegative')
    if not 1 <= a.jobs <= 48 or a.timeout < 1:
        p.error('jobs must be 1..48; timeout must be positive')
    if a.atd_step_accesses is not None and (
            not a.atd_weights or len(set(a.atd_step_accesses)) != len(a.atd_step_accesses) or
            any(arg.split('=', 1)[0] == '--step-accesses' for arg in sys.argv[1:])):
        p.error('--atd-step-accesses requires ATD, unique sizes, and no --step-accesses')
    steps = a.atd_step_accesses or [a.step_accesses]
    if not all(0 <= a.switch_warmup_accesses < step <= 0xffffffff for step in steps):
        p.error('window must exceed its nonnegative switch warmup')
    if not math.isfinite(a.gamma) or not 0 < a.gamma < 1:
        p.error('gamma must be finite and between zero and one')
    if not math.isfinite(a.exploration) or a.exploration < 0:
        p.error('exploration must be finite and nonnegative')
    for weights in (a.reward_weights, a.comparison_weights):
        if weights is not None and (not all(math.isfinite(w) and w >= 0 for w in weights) or
                not math.isclose(sum(weights), 1, rel_tol=0, abs_tol=1e-9)):
            p.error('four finite nonnegative reward weights must sum to one')
    if a.out.exists(): p.error('refusing to reuse an output directory')
    rows = json.loads(a.reference_commands.read_text())
    candidates = {}
    for row in rows:
        candidates.setdefault(Path(row['run']).parts[-2], row)
    functional_inputs = None
    if a.functional_checkpoint_root:
        try:
            candidates, functional_inputs = functional_candidates(a, rows)
        except (OSError, ValueError, KeyError) as error:
            p.error(str(error))
    names = sorted(candidates) if a.workload == 'all' else [a.workload]
    if not names or any(name not in candidates for name in names):
        p.error('workload absent from reference commands')
    for name in names:
        argv = candidates[name]['argv']
        for flag in ('--pdip', '--pdip-source-virtualization', '--disable-ptw-cache',
                     '--pdip-e2dv-shared-tail', '--pdip-buffered-trigger-training'):
            if flag not in argv: p.error(name + ': missing required option ' + flag)
        if argv[argv.index('--pdip-e2dv-mapping') + 1] != 'bit-reverse':
            p.error(name + ': bit-reverse reference required')
    if not a.binary.is_file(): p.error('binary does not exist')
    if a.base_pdip_registry:
        registry = json.loads(a.base_pdip_registry.read_text())
        if registry['status'] != 'validated' or registry['ptw_cache_enabled']:
            p.error('Base PDIP registry must be validated and PTW-off')
        base_root = Path(registry['experiment_root'])
        a.base_pdip_commands = {r['workload']: json.loads(
            (base_root / r['path'] / 'command.json').read_text()) for r in registry['runs']}
        if a.functional_checkpoint_root:
            # Reuse the validated Base PDIP parameter definition, not old IPC
            # measurements or old SimPoint paths, for every native workload.
            template = next(iter(a.base_pdip_commands.values()))
            a.base_pdip_commands = {}
            for name in names:
                cmd, reference = list(template), candidates[name]['argv']
                for flag in INPUT_FLAGS:
                    set_option(cmd, flag, reference[reference.index(flag) + 1])
                a.base_pdip_commands[name] = cmd
        if not set(names) <= a.base_pdip_commands.keys():
            p.error('Base PDIP registry is missing requested workloads')
    if a.reuse_fixed_experiment is not None:
        a.reuse_fixed_experiment = a.reuse_fixed_experiment.resolve()
        old_status = json.loads((a.reuse_fixed_experiment / 'status.json').read_text())
        if old_status['completed'] != old_status['total'] or old_status['failed']:
            p.error('reused fixed experiment must be complete and accepted')
    root = a.out.resolve(); root.mkdir(parents=True)
    (root / 'binary').mkdir()
    binary = root / 'binary/gem5.fast'
    shutil.copy2(a.binary, binary)
    common = dict(lazy_claim=a.lazy_claim, binary_sha256=digest(binary), source_commit=__import__('subprocess').check_output(
        ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip())
    if functional_inputs is not None:
        common.update(checkpoint_kind='functional',
            functional_checkpoint_root=str(a.functional_checkpoint_root.resolve()),
            functional_stage_created=not a.dry_run,
            interval_scope='10M/100M defaults start at functional restore; synthetic index 0 is not a representative SimPoint',
            measurements_reused=False)
        (root / 'inputs.json').write_text(json.dumps(functional_inputs, indent=2) + '\n')
        if not a.dry_run:
            stage_functional_inputs(a, names)
    groups = {}
    if a.atd_step_accesses:
        contexts = []
        for step in steps:
            group_root = root / f'step{step}'
            group_binary = group_root / 'binary/gem5.fast'
            group_binary.parent.mkdir(parents=True)
            group_binary.symlink_to(binary)
            group_args = argparse.Namespace(**vars(a))
            group_args.step_accesses = step
            groups[step] = (group_root, group_args, [])
        # Interleave sizes for each workload before handing the queue to execute.
        for name in names:
            for group_root, group_args, group_contexts in groups.values():
                ctx = prepare(group_args, candidates[name], group_root / name, name, binary, common)
                ctx['status_prefix'] = f'{group_root.name}/{name}'
                group_contexts.append(ctx)
                contexts.append(ctx)
        for group_root, _, group_contexts in groups.values():
            save_matrix(group_root, group_contexts, names)
        save_matrix(root, contexts, names, step_accesses=None, atd_step_accesses=steps,
                    window_groups={str(step): group[0].name for step, group in groups.items()})
    else:
        contexts = [prepare(a, candidates[name], root / name if a.workload == 'all' else root,
                            name, binary, common) for name in names]
        if a.workload == 'all':
            save_matrix(root, contexts, names)

    def status():
        for ctx in contexts:
            save_status(ctx['root'], ctx['states'])
        for group_root, _, group_contexts in groups.values():
            save_status(group_root, {ctx['name'] + '/' + arm: state for ctx in group_contexts
                                     for arm, state in ctx['states'].items()})
        if groups or a.workload == 'all':
            save_status(root, {ctx.get('status_prefix', ctx['name']) + '/' + arm: state
                               for ctx in contexts for arm, state in ctx['states'].items()})
    status()
    print(now(), f"prepared {len(names)} workload(s), "
          f"{sum(len(c['commands']) for c in contexts)} runs; global concurrency {a.jobs}", flush=True)
    if a.dry_run: return
    execute(contexts, a, status)


if __name__ == '__main__': main()
