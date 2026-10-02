"""gem5 SE config for controlled same-line/cross-line/cross-page/nested calls."""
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

parser = argparse.ArgumentParser()
parser.add_argument("--binary", required=True)
parser.add_argument("--db", required=True)
parser.add_argument("--active", action="store_true")
parser.add_argument("--stress", action="store_true", help="One L1-I MSHR to exercise demand retries")
args = parser.parse_args()


class InstrumentedCache(TwoLevelFDPCacheHierarchy):
    def incorporate_cache(self, board):
        super().incorporate_cache(board)
        # Match the formal hierarchy: L2 has no additional prefetcher.
        self.l2cache.prefetcher = NULL
        if args.stress:
            self.l1icaches[0].mshrs = 1
            self.l1icaches[0].tgts_per_mshr = 2
        monitor = self.l1icaches[0].prefetcher.prefetchers[1]
        monitor.monitor_only = not args.active
        monitor.pdip_debug_db = args.db


processor = SimpleProcessor(cpu_type=CPUTypes.O3, isa=ISA.X86, num_cores=1)
cpu = processor.cores[0].core
cpu.decoupledFrontEnd = True
cpu.fetchBufferSize = 64
cpu.fetchTargetWidth = 64
cpu.minInstSize = 1
cpu.branchPred = BranchPredictor(instShiftAmt=0,
    btb=SimpleBTB(numEntries=8192, associativity=8),
    conditionalBranchPred=TAGE_SC_L_64KB(), requiresBTBHit=True, takenOnlyHistory=True)
board = SimpleBoard(clk_freq="3GHz", processor=processor,
    memory=SingleChannelDDR3_1600(size="512MiB"),
    cache_hierarchy=InstrumentedCache(l1d_size="32KiB", l1i_size="4KiB",
        l2_size="256KiB", l1i_assoc=2, pdip=True))
board.set_se_binary_workload(BinaryResource(local_path=args.binary))
simulator = Simulator(board=board)
simulator.run()
m5.stats.dump()
print("end of controlled cache-line microbenchmark")
