"""Run the existing SE smoke with a real mid-execution stats reset."""
from pathlib import Path
import runpy
import m5

simulate = m5.simulate


def split_simulation(ticks):
    reset_tick = 20_000_000
    assert ticks > reset_tick
    first = simulate(reset_tick)
    assert first.getCause() == 'simulate() limit reached'
    m5.stats.dump()
    m5.stats.reset()
    print('PDIP useful smoke: stats reset with resident extra entries')
    return simulate(ticks - reset_tick)


m5.simulate = split_simulation
runpy.run_path(str(Path(__file__).with_name('pdip_source_virtualization_smoke.py')),
               run_name='__m5_main__')
