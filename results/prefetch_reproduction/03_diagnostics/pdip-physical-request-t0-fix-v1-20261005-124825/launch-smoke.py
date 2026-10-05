#!/usr/bin/env python3
import os, json, signal, subprocess
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
root = Path(__file__).resolve().parent
repo = Path('/data1/GB/gem5')
env = dict(os.environ, PDIP_GEM5_BIN=str(root / 'binary/gem5.fast'), PDIP_GEM5_CONFIG=str(root / 'configuration/svr-simpoint-run-x86.py'))
base = ['python3', str(repo / 'util/prefetch_reproduction/run_prefetchers.py'), '--config', 'pdip', '--jobs', '16', '--timeout', '1200', '--test-insts', '500000', '--pdip-debug-db']
arms = [('t0', ['--workload', 'benchbase-noop', '--workload', 'benchbase-sibench']), ('relative-t0', ['--workload', 'benchbase-noop', '--pdip-profile', 'source-relative-targets'])]
active = []
def now(): return datetime.now(ZoneInfo('Asia/Shanghai')).isoformat()
def stop(signum, frame):
 for proc, log, status in active:
  if proc.poll() is None: os.killpg(proc.pid, signal.SIGTERM)
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
for arm, options in arms:
 out = root / 'smoke' / arm
 out.mkdir(parents=True)
 command = base + options + ['--out', str(out)]
 log = (out / 'launch.log').open('w')
 proc = subprocess.Popen(command, cwd=repo, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
 (out / 'runner.pid').write_text(str(proc.pid) + '\n')
 status = dict(arm=arm, command=command, pid=proc.pid, start=now(), state='running')
 (out / 'status.json').write_text(json.dumps(status, indent=2) + '\n')
 active.append((proc, log, status))
failed = False
for proc, log, status in active:
 rc = proc.wait(); log.close()
 status.update(return_code=rc, end=now(), state='exited' if rc == 0 else 'failed')
 (root / 'smoke' / status['arm'] / 'status.json').write_text(json.dumps(status, indent=2) + '\n')
 failed |= rc != 0
raise SystemExit(1 if failed else 0)
