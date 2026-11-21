/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_BANDIT_HH__
#define __MEM_CACHE_PREFETCH_H2DV_BANDIT_HH__

#include <array>
#include <memory>
#include <vector>

#include "base/statistics.hh"
#include "mem/cache/cache_probe_arg.hh"
#include "mem/cache/prefetch/h2dv_ducb.hh"
#include "mem/cache/prefetch/h2dv_atd.hh"
#include "mem/cache/prefetch/h2dv_policy.hh"
#include "mem/cache/prefetch/h2dv_hierarchical.hh"
#include "mem/cache/prefetch/h2dv_trace.hh"
#include "params/H2dvBandit.hh"
#include "sim/eventq.hh"
#include "sim/probe/probe.hh"
#include "sim/sim_object.hh"

namespace gem5
{
class BaseCache;
namespace prefetch
{
class PriorityDirectedPrefetcher;

/** Simulator model: zero simulated-cycle DUCB arithmetic; real existing
 * metadata reconfiguration/drain/eviction costs remain modeled. */
class H2dvBandit : public SimObject
{
  public:
    using Params = H2dvBanditParams;
    H2dvBandit(const Params &p);
    void regProbeListeners() override;
    void startup() override;
    void start();
    void finish();

  private:
    PriorityDirectedPrefetcher *pdip;
    BaseCache *l2;
    H2dvDucb ducb;
    std::unique_ptr<H2dvAtd> atd;
    unsigned atdBest = H2dvAtd::Initial;
    std::unique_ptr<H2dvPolicy> policy;
    std::unique_ptr<H2dvHierarchical> hierarchy;
    // One left reference and one pending candidate; no PDIP payload copies.
    struct Observation {
        uint64_t window = 0;
        unsigned arm = 0;
        double ipc = 0;
        std::array<double, 4> value{};
        bool forced = false;
    } leftReference, pendingCandidate;
    bool candidateForced = false;
    std::vector<double> policyRow;
    const unsigned step, switchWarmup;
    const bool autoStart, bandwidthPenalty;
    const bool ipcMode;
    double referenceIpc;
    const double ipcBandwidthPenalty;
    std::array<double, 4> reference;
    std::array<double, 2> scale;
    std::array<double, 4> rewardWeights;
    // tick, demand accesses, finalized FECs, L2 misses, L2/L3 bytes,
    // system DRAM bytes, committed instructions, CPU cycles, then existing
    // backing hit/miss reads, writes, training, local lookups and replacements.
    using Snapshot = std::array<double, 14>;
    // Whole decision interval, post-commit interval, and reward interval.
    // Excluded totals allow full-ROI closure without scoring the transition.
    Snapshot begin{}, activeBegin{}, sampleBegin{}, excluded{};
    Snapshot calibrationTotals{};
    enum class Phase { Switching, Warmup, Measuring };
    Phase phase = Phase::Measuring;
    bool switched = false;
    const statistics::Info *demandInfo = nullptr, *fecInfo = nullptr,
        *missInfo = nullptr, *instInfo = nullptr, *cycleInfo = nullptr;
    statistics::Vector2dInfo *busInfo = nullptr;
    static constexpr std::array<const char *, 6> AuditSuffixes{
        "virtualMetadata.restores", "virtualMetadata.restoreMisses",
        "virtualMetadata.writes", "trainingEvents", "tableLookups",
        "virtualMetadata.localReplacements"};
    std::vector<const statistics::Info *> dramInfo, auditInfo;
    const statistics::Info *reservedInfo = nullptr;
    unsigned busIndex = 0, current = 0, probeAccesses = 0;
    uint64_t windows = 0, invalid = 0, violations = 0, switches = 0;
    bool running = false, initialized = false;
    std::unique_ptr<H2dvTrace> trace;
    EventFunctionWrapper windowEvent;
    std::vector<ProbeListenerPtr<>> listeners;

    struct Stats : statistics::Group {
        statistics::Scalar windows, invalidWindows, bandwidthViolations,
            switches, partialAccesses;
        statistics::Vector armWindows, atdDataHits, atdMetaHits, atdScores;
        statistics::Scalar atdDataQueries, atdMetaQueries, atdWarmData, atdWarmMeta;
        statistics::Vector atdEvents, atdRawMetaHits, atdFecHits, atdFeedbackEvents;
        Stats(statistics::Group *parent, unsigned arms);
    } stats;
    static double read(const statistics::Info *info);
    void resolveMetrics();
    Snapshot snapshot();
    void apply(unsigned arm);
    void reconfigured();
    void closeWindow();
    void onAccess(const CacheAccessProbeArg &arg);
    unsigned policyObservation(bool valid, double reward,
                               const std::array<double, 4> &value, double ipc);
};
} // namespace prefetch
} // namespace gem5
#endif
