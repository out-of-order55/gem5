#!/usr/bin/env python3
"""Read-only H2DV experiment monitor. --interval 10 refreshes until Ctrl-C."""
import argparse
from collections import Counter, deque
from datetime import datetime
import json
from pathlib import Path
import sys
import time
from h2dv_trace import read_windows, read_summary


def action_label(sets, ways):
    return 'L1-only' if not int(sets) else f'S{int(sets)}W{int(ways)}'


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def processes(root):
    active = {}
    runners = []
    for path in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv = [arg.decode(errors='replace') for arg in
                    path.read_bytes().split(b'\0') if arg]
            for arg in argv:
                if not arg.startswith('--outdir='):
                    continue
                run = Path(arg.split('=', 1)[1]).resolve()
                try:
                    run.relative_to(root)
                except ValueError:
                    continue
                active.setdefault(str(run), []).append(int(path.parent.name))
            if any(arg.endswith('/run_h2dv_ducb.py') for arg in argv) and '--out' in argv:
                index = argv.index('--out')
                if index + 1 < len(argv) and Path(argv[index + 1]).resolve() == root:
                    runners.append(int(path.parent.name))
        except (OSError, ValueError):
            continue
    return active, runners


def snapshot(root):
    manifest = read_json(root / 'manifest.json')
    commands = read_json(root / 'commands.json')
    status = read_json(root / 'status.json') or {}
    if manifest is None or commands is None:
        raise ValueError('实验目录缺少可读的 manifest.json 或 commands.json')
    active, runners = processes(root)
    rows = []
    complete = failed = waiting = 0
    online = None
    for entry in commands:
        run = Path(entry['run']).resolve()
        result = read_json(run / 'exit-status.json')
        pids = active.get(str(run), [])
        if pids:
            state = '运行中'
        elif result and result.get('complete') and result.get('returncode') == 0:
            state = '已完成'; complete += 1
        elif result:
            state = '超时' if result.get('timeout') else '失败'; failed += 1
        else:
            state = '排队中' if runners else '未启动或已中断'; waiting += 1
        label = (entry.get('workload', '') + '/' if manifest['workload'] == 'all' else '') + entry['arm']
        recorded = status.get('arms', {}).get(label)
        if not pids and recorded in ('failed', 'skipped'):
            if state == '已完成': complete -= 1
            if state in ('排队中', '未启动或已中断'): waiting -= 1
            if state not in ('失败', '超时'): failed += 1
            state = '失败' if recorded == 'failed' else '跳过'
        rows.append((label, state, ','.join(map(str, pids)) or '-'))
        if entry['arm'] == 'online' and manifest['workload'] != 'all':
            online = run
    lines = [datetime.now().astimezone().isoformat(timespec='seconds'), str(root),
             f"完成 {complete}/{len(commands)} | 失败/超时 {failed} | "
             f"实际 gem5 并行 {sum(map(len, active.values()))}/{manifest['jobs']} | 待运行 {waiting}",
             'Runner PID: ' + (','.join(map(str, runners)) or '无'),
             '状态文件更新时间: ' + status.get('updated_at', '未知') + '（状态文件按任务结束更新）',
             '', f"{'配置':<15} {'状态':<12} PID"]
    lines += [f'{arm:<15} {state:<12} {pid}' for arm, state, pid in rows]
    lines += ['', f"Workload: {manifest['workload']} | "
              f"warmup {manifest['warmup_insts']:,} | ROI {manifest['measurement_insts']:,}"]
    if manifest.get('tuning_suite'):
        lines += ['', '参数组进度:']
        for arm, policy in manifest['online_parameters'].items():
            tasks = [r for r in commands if r['arm'] == arm]
            passed = sum(bool((result := read_json(Path(r['run']) / 'exit-status.json')) and
                              result.get('complete') and result.get('returncode') == 0) for r in tasks)
            running = sum(bool(active.get(str(Path(r['run']).resolve()))) for r in tasks)
            lines.append(f"{policy['label']}: 完成 {passed}/{len(tasks)} | 运行 {running} | "
                         f"窗口 {policy['step_accesses']} 预热 {policy['switch_warmup_accesses']} "
                         f"gamma {policy['gamma']} c {policy['exploration']} " +
                         (f"IPC 奖励，带宽超限扣分 {policy['ipc_bandwidth_penalty']}"
                          if policy.get('reward_mode') == 'ipc' else f"权重 {policy['reward_weights']}"))
    if online:
        trace = online / 'h2dv-windows.csv'
        if (online / 'h2dv.sqlite').exists() or trace.exists():
            windows = instructions = 0
            arms = set()
            recent = deque(maxlen=100)
            for row in read_windows(online):
                try:
                    inst = int(float(row['instructions']))
                    arm = int(row['arm'])
                    int(row['next_arm'])  # Ignore an incomplete last line.
                    # Include excluded instructions in full-ROI progress.
                    inst += int(float(row.get('excluded_instructions', 0)))
                except (ValueError, TypeError, KeyError):
                    continue
                windows += 1; instructions += inst; arms.add(arm); recent.append(row)
            target = manifest['measurement_insts']
            total_arms = manifest.get('action_count', len(manifest['arm_sets']) * len(manifest['arm_ways']))
            lines.append(f'在线 ROI 已结算 {instructions:,}/{target:,} 条指令 '
                         f'({instructions / target:.2%}) | 窗口 {windows:,} | 已探索 {len(arms)}/{total_arms} 臂')
            lines.append('此进度只含已结算窗口，未包含当前窗口和最终尾段。')
            if recent:
                last = recent[-1]
                lines.append(f"最近已结算配置: {action_label(last['sets'], last['ways'])} | "
                             f"下个动作编号: {last['next_arm']}")
                dominant, count = Counter((r['sets'], r['ways']) for r in recent).most_common(1)[0]
                lines.append(f'最近 {len(recent)} 个窗口最常用: {action_label(*dominant)} '
                             f'({count}/{len(recent)})；仅为选择轨迹，不代表最优结论。')
            summary = read_summary(online)
            if summary:
                best = summary['arms'][summary['best_arm']]
                lines.append(f"在线运行结束时学得的偏好: {action_label(best['sets'], best['ways'])}；"
                             '仍需独立验收，不等于固定配置全局最优。')
        elif str(online) in active:
            lines.append('在线运行处于 warmup 或初始化阶段，尚无 ROI 学习窗口。')
    if manifest['workload'] == 'all' or manifest.get('tuning_suite'):
        lines += ['', '各 workload 在线窗口进度（仅已结算窗口）:']
        for entry in commands:
            if not entry['arm'].startswith('online'): continue
            trace = Path(entry['run']) / 'h2dv-windows.csv'
            count = instructions = 0; last = None
            for row in read_windows(Path(entry['run'])):
                try:
                    int(row['next_arm'])
                    inst = float(row['instructions']) + float(row.get('excluded_instructions', 0))
                    ipc = float(row.get('ipc', 'nan'))
                except (ValueError, TypeError, KeyError):
                    continue
                count += 1; instructions += int(inst); last = row
            name = entry.get('workload', manifest['workload'])
            label = name + '/' + entry['arm'] if manifest['workload'] == 'all' else entry['arm']
            state = status.get('arms', {}).get(label, 'pending')
            detail = (f" | 最近 {action_label(last['sets'], last['ways'])} IPC={last.get('ipc', '未记录')}"
                      if last else '')
            lines.append(f"{name}/{entry['arm']}: {state} | 窗口 {count} | "
                         f"指令 {instructions:,}/{manifest['measurement_insts']:,}{detail}")
    if complete == len(commands) and not active and not runners:
        lines.append('全部模拟已完成且无残留进程；结果分析/验收状态需另行检查。')
    elif failed:
        lines.append('存在失败或超时，请查看对应目录的 exit-status.json 和 gem5.log。')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experiment', required=True, type=Path)
    parser.add_argument('--interval', type=float, default=0,
                        help='刷新间隔秒数；默认 0 只显示一次，持续监视建议 10')
    args = parser.parse_args()
    if args.interval < 0 or 0 < args.interval < 1:
        parser.error('--interval 须为 0 或至少 1 秒')
    root = args.experiment.resolve()
    try:
        while True:
            output = snapshot(root)
            if args.interval and sys.stdout.isatty():
                print('\033[2J\033[H', end='')
            print(output, flush=True)
            if not args.interval:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print('\n监视已退出，实验继续运行。')
    except (OSError, ValueError) as error:
        parser.exit(1, f'监视失败: {error}\n')


if __name__ == '__main__':
    main()
