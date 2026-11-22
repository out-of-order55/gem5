from m5.SimObject import SimObject, PyBindMethod
from m5.params import *


class H2dvBandit(SimObject):
    type = "H2dvBandit"
    cxx_header = "mem/cache/prefetch/h2dv_bandit.hh"
    cxx_class = "gem5::prefetch::H2dvBandit"
    cxx_exports = [PyBindMethod("start"), PyBindMethod("finish")]

    atd_weight = Param.Unsigned(0, "Zero disables ATD; metadata hit weight 1, 2, 4 or 8")
    atd_seed = Param.Unsigned(1, "Fixed nested ATD sampling seed")
    atd_switch_margin = Param.Unsigned(0, "Switch only when best score minus incumbent score strictly exceeds this margin")
    atd_arms = VectorParam.Unsigned([], "Selectable ATD arm IDs; empty means all15, must include S512W6")
    atd_fec_cycles = Param.Unsigned(0, "Confirmed-miss FEC window; zero selects raw ATD scoring")
    atd_fec_probability = Param.Unsigned(100, "Percent of qualified FEC events credited; one draw per mask")
    atd_fec_weight = Param.Unsigned(1, "Score per FEC window redemption")
    atd_feedback_slots = Param.Unsigned(32, "Maximum live ATD lookup tokens per scored window")
    atd_l1s = VectorParam.BaseCache([], "Core1 L1 instruction/data caches for demand ATD")

    pdip = Param.PriorityDirectedPrefetcher("Controlled measurement-core PDIP")
    l2 = Param.BaseCache("Measurement-core L2")
    cpu_path = Param.String("Measurement CPU stats path")
    bus_path = Param.String("L2/L3 crossbar stats path")
    l3_path = Param.String("L3 stats path")
    dram_paths = VectorParam.String("DRAM interface stats paths (system scope)")
    reference = VectorParam.Float("FEC MPKI, L2 MPKI, L2/L3 B/tick, DRAM B/tick")
    mpki_scale = VectorParam.Float("Positive FEC and L2 MPKI reward scales")
    gamma = Param.Float(0.99, "Discount per valid observation")
    exploration = Param.Float(0.05, "DUCB exploration coefficient")
    reward_weights = VectorParam.Float([0.35, 0.25, 0.20, 0.20],
        "Nonnegative FEC, L2, L2/L3 and DRAM reward weights summing to one")
    bandwidth_penalty = Param.Bool(True, "Force reward to -1 above 105% bandwidth")
    reward_mode = Param.String("mpki", "Reward objective: mpki or ipc")
    reference_ipc = Param.Float(0, "Fixed S256W12 committed instructions / CPU cycles")
    ipc_bandwidth_penalty = Param.Float(0.05, "IPC reward deduction once if either bandwidth exceeds 105%; zero disables deduction")
    step_accesses = Param.Unsigned(5000, "Post-commit L2 accesses per window, including warmup")
    switch_warmup_accesses = Param.Unsigned(1000, "Post-switch accesses excluded from reward")
    include_l1_only = Param.Bool(False, "Append L1-only action with zero L2 metadata reservation")
    selection_mode = Param.String("legacy", "legacy, retest, nearby, combined or hierarchical")
    initial_order = Param.String("ascending", "ascending, max-snake, four-tier-max or four-tier-performance; restricted orders require legacy DUCB")
    hierarchical_continuous = Param.Bool(False, "Repeat calibration/set/way search without locking")
    hierarchical_soft_reset_epochs = Param.Unsigned(0,
        "Stable valid epochs before a fresh incumbent plus adjacent sets/ways sweep; zero disables")
    calibration_epochs = Param.Unsigned(3, "Online S256W12 calibration epochs for hierarchical UCB")
    sets_epochs = Param.Unsigned(15, "Valid set-stage epochs, including five-arm initialization")
    ways_epochs = Param.Unsigned(9, "Valid way-stage epochs, including three-arm initialization")
    retest_interval = Param.Unsigned(4, "Force oldest candidate every N post-initialization candidate choices")
    auto_start = Param.Bool(False, "Start at startup for short smoke tests")
