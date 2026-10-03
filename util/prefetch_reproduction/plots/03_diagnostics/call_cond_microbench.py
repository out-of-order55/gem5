"""Controlled first-actual-taken conditional observation, no extra prefetches."""
import argparse
import m5
from m5.params import NULL
from m5.objects import BranchPredictor, SimpleBTB, TAGE_SC_L_64KB
from gem5.components.boards.simple_board import SimpleBoard
from gem5.components.cachehierarchies.classic.two_level_fdp_cache_hierarchy import TwoLevelFDPCacheHierarchy
from gem5.components.memory import SingleChannelDDR3_1600
from gem5.components.processors.simple_processor import SimpleProcessor
from gem5.components.processors.cpu_types import CPUTypes
from gem5.isas import ISA
from gem5.resources.resource import BinaryResource
from gem5.simulate.simulator import Simulator
p=argparse.ArgumentParser()
p.add_argument('--binary',required=True)
p.add_argument('--db',required=True)
p.add_argument('--trace-off',action='store_true')
p.add_argument('--btb-entries',type=int,default=8192)
a=p.parse_args()
class CallCondCacheHierarchy(TwoLevelFDPCacheHierarchy):
    def incorporate_cache(self,board):
        super().incorporate_cache(board)
        self.l2cache.prefetcher=NULL
        monitor=self.l1icaches[0].prefetcher.prefetchers[1]
        monitor.monitor_only=True
        monitor.pdip_debug_db=a.db
        monitor.call_cond_monitor=not a.trace_off
processor=SimpleProcessor(cpu_type=CPUTypes.O3,isa=ISA.X86,num_cores=1)
cpu=processor.cores[0].core
cpu.decoupledFrontEnd=True
cpu.fetchBufferSize=64
cpu.fetchTargetWidth=64
cpu.minInstSize=1
cpu.branchPred=BranchPredictor(instShiftAmt=0,btb=SimpleBTB(numEntries=a.btb_entries,associativity=8),conditionalBranchPred=TAGE_SC_L_64KB(),requiresBTBHit=True,takenOnlyHistory=True)
board=SimpleBoard(clk_freq='3GHz',processor=processor,memory=SingleChannelDDR3_1600(size='512MiB'),cache_hierarchy=CallCondCacheHierarchy(l1d_size='32KiB',l1i_size='4KiB',l2_size='256KiB',l1i_assoc=2,pdip=True))
board.set_se_binary_workload(BinaryResource(local_path=a.binary))
sim=Simulator(board=board)
sim.run()
m5.stats.dump()
print('end of controlled call-cond microbenchmark')
