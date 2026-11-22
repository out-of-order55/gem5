/* Copyright (c) 2026 */
#include "mem/cache/prefetch/h2dv_bandit.hh"

#include <iomanip>
#include <sstream>

#include "base/logging.hh"
#include "base/output.hh"
#include "mem/cache/base.hh"
#include "mem/cache/prefetch/pdip.hh"

namespace gem5::prefetch
{

H2dvBandit::Stats::Stats(statistics::Group *parent, unsigned arms)
  : statistics::Group(parent),
    ADD_STAT(windows, statistics::units::Count::get(), "Valid DUCB windows"),
    ADD_STAT(invalidWindows, statistics::units::Count::get(), "Skipped windows"),
    ADD_STAT(bandwidthViolations, statistics::units::Count::get(), "Windows exceeding reference bandwidth by 5%"),
    ADD_STAT(switches, statistics::units::Count::get(), "Geometry change requests"),
    ADD_STAT(partialAccesses, statistics::units::Count::get(), "Untrained final tail accesses"),
    ADD_STAT(armWindows, statistics::units::Count::get(), "Valid windows per arm"),
    ADD_STAT(atdDataHits, statistics::units::Count::get(), "Closed-window candidate ordinary demand hits"),
    ADD_STAT(atdMetaHits, statistics::units::Count::get(), "Closed-window candidate raw hits or useful feedback, according to ATD mode"),
    ADD_STAT(atdScores, statistics::units::Count::get(), "Closed-window data hits plus weighted metadata hits"),
    ADD_STAT(atdDataQueries, statistics::units::Count::get(), "Scored sampled L1 demand misses plus prefetched-line demand hits in closed windows"),
    ADD_STAT(atdMetaQueries, statistics::units::Count::get(), "Scored sampled prediction queries in closed windows"),
    ADD_STAT(atdWarmData, statistics::units::Count::get(), "Sampled unscored ordinary demands before ROI"),
    ADD_STAT(atdWarmMeta, statistics::units::Count::get(), "Sampled unscored prediction queries before ROI"),
    ADD_STAT(atdEvents, statistics::units::Count::get(), "Closed scored-interval ATD semantic events"),
    ADD_STAT(atdRawMetaHits, statistics::units::Count::get(), "Closed-window raw shadow hits before feedback"),
    ADD_STAT(atdFecHits, statistics::units::Count::get(), "Closed-window candidate FEC credits"),
    ADD_STAT(atdFeedbackEvents, statistics::units::Count::get(), "Closed scored-interval ATD feedback events")
{
    armWindows.init(arms).flags(statistics::total);
    atdEvents.init(5);
    const char *eventNames[] = {"l1Miss", "l1PrefetchHit", "acceptedTraining", "trainingAllocation", "predictionMissNoAllocate"};
    for (unsigned i = 0; i < 5; ++i) atdEvents.subname(i, eventNames[i]);
    atdFeedbackEvents.init(H2dvAtd::FeedbackEvents);
    for (unsigned i = 0; i < H2dvAtd::FeedbackEvents; ++i)
        atdFeedbackEvents.subname(i, H2dvAtd::FeedbackNames[i]);
    for (auto *v : {&atdDataHits, &atdMetaHits, &atdScores, &atdRawMetaHits, &atdFecHits}) {
        v->init(arms).flags(statistics::total);
        for (unsigned i = 0; i < arms; ++i) v->subname(i, H2dvDucb::label(i));
    }
    for (unsigned i = 0; i < arms; ++i)
        armWindows.subname(i, H2dvDucb::label(i));
}

H2dvBandit::H2dvBandit(const Params &p)
  : SimObject(p), pdip(p.pdip), l2(p.l2),
    ducb(p.gamma, p.exploration, p.include_l1_only, p.initial_order == "max-snake",
         p.initial_order == "four-tier-max" || p.initial_order == "four-tier-performance",
         p.initial_order == "four-tier-performance"),
    step(p.step_accesses), switchWarmup(p.switch_warmup_accesses),
    autoStart(p.auto_start), bandwidthPenalty(p.bandwidth_penalty),
    ipcMode(p.reward_mode == "ipc"), referenceIpc(p.reference_ipc),
    ipcBandwidthPenalty(p.ipc_bandwidth_penalty),
    windowEvent([this] { closeWindow(); }, name() + ".window"), stats(this, ducb.arms)
{
    fatal_if(p.atd_switch_margin && !p.atd_weight, "ATD switch margin requires ATD");
    if (p.atd_weight) {
        fatal_if(p.selection_mode != "legacy" || p.initial_order != "ascending" || p.include_l1_only,
                 "ATD uses the 15 geometry arms without DUCB policy modes");
        fatal_if(p.atd_fec_cycles && (!p.atd_feedback_slots ||
                 p.atd_feedback_slots > 256 || p.atd_fec_cycles > 65535 ||
                 p.atd_fec_weight > 255 || p.atd_fec_probability > 100), "Invalid ATD feedback configuration");
        atd = std::make_unique<H2dvAtd>(p.atd_weight, p.atd_seed, p.atd_arms,
            p.atd_fec_cycles, p.atd_fec_weight, p.atd_feedback_slots, p.atd_fec_probability,
            p.atd_switch_margin);
    }
    fatal_if(p.initial_order != "ascending" && p.initial_order != "max-snake" &&
             p.initial_order != "four-tier-max" && p.initial_order != "four-tier-performance",
             "Invalid H2DV initialization order");
    fatal_if(p.initial_order != "ascending" && p.selection_mode != "legacy",
             "Restricted initialization requires legacy DUCB");
    fatal_if(p.selection_mode != "legacy" && p.selection_mode != "retest" &&
             p.selection_mode != "nearby" && p.selection_mode != "combined" &&
             p.selection_mode != "hierarchical",
             "Invalid H2DV selection mode");
    fatal_if(!p.retest_interval || (p.selection_mode != "legacy" && !ipcMode),
             "H2DV policy modes require IPC reward and a positive retest interval");
    if (p.selection_mode == "hierarchical") {
        fatal_if(p.include_l1_only, "Hierarchical H2DV searches the original 15 geometries only");
        fatal_if(p.hierarchical_continuous && p.hierarchical_soft_reset_epochs,
                 "Local refinement requires a stable stage, not continuous global search");
        hierarchy = std::make_unique<H2dvHierarchical>(p.calibration_epochs,
            p.sets_epochs, p.ways_epochs, p.hierarchical_continuous,
            p.hierarchical_soft_reset_epochs);
    } else if (p.selection_mode != "legacy")
        policy = std::make_unique<H2dvPolicy>(p.selection_mode, p.retest_interval, ducb.arms);
    fatal_if(p.hierarchical_soft_reset_epochs && !hierarchy,
             "Local refinement requires hierarchical H2DV");
    fatal_if(p.reward_mode != "mpki" && p.reward_mode != "ipc", "Invalid H2DV reward mode");
    fatal_if(!std::isfinite(ipcBandwidthPenalty) || ipcBandwidthPenalty < 0 ||
             (ipcMode && ((!hierarchy && (!std::isfinite(referenceIpc) || referenceIpc <= 0)) || bandwidthPenalty)),
             "IPC reward requires positive reference IPC, nonnegative deduction and no legacy hard penalty");
    fatal_if(!step || switchWarmup >= step || p.reference.size() != 4 ||
             p.mpki_scale.size() != 2 || p.reward_weights.size() != 4,
             "H2DV requires a positive measurement interval after warmup "
             "and four reference metrics");
    std::copy(p.reference.begin(), p.reference.end(), reference.begin());
    std::copy(p.mpki_scale.begin(), p.mpki_scale.end(), scale.begin());
    std::copy(p.reward_weights.begin(), p.reward_weights.end(), rewardWeights.begin());
    fatal_if(!H2dvDucb::validWeights(rewardWeights),
             "H2DV requires four finite nonnegative reward weights summing to one");
    for (auto x : reference)
        fatal_if(!std::isfinite(x) || x < 0, "Invalid H2DV reference");
    for (auto x : scale)
        fatal_if(!std::isfinite(x) || x <= 0, "Invalid H2DV MPKI scale");
}

double
H2dvBandit::read(const statistics::Info *info)
{
    fatal_if(!info, "Missing H2DV bandit metric");
    if (auto *s = dynamic_cast<const statistics::ScalarInfo *>(info))
        return s->total();
    if (auto *v = dynamic_cast<const statistics::VectorInfo *>(info))
        return v->total();
    fatal("H2DV metric is not a scalar or vector: %s", info->name);
}

void
H2dvBandit::resolveMetrics()
{
    const auto &p = static_cast<const Params &>(params());
    const auto resolve = [](const std::string &name) {
        auto *info = statistics::resolve(name);
        fatal_if(!info, "H2DV metric does not exist: %s", name);
        return info;
    };
    demandInfo = resolve(l2->name() + ".demandAccesses");
    missInfo = resolve(l2->name() + ".demandMisses");
    fecInfo = resolve(pdip->name() + ".finalizedFECs");
    instInfo = resolve(p.cpu_path + ".commitStats0.numInsts");
    cycleInfo = resolve(p.cpu_path + ".numCycles");
    busInfo = const_cast<statistics::Vector2dInfo *>(
        dynamic_cast<const statistics::Vector2dInfo *>(
            resolve(p.bus_path + ".pktSize")));
    fatal_if(!busInfo, "H2DV L2/L3 metric must be pktSize Vector2d");
    const auto find = [](const auto &names, const std::string &value) {
        auto pos = std::find(names.begin(), names.end(), value);
        fatal_if(pos == names.end(), "Missing H2DV traffic endpoint %s", value);
        return unsigned(pos - names.begin());
    };
    busIndex = find(busInfo->subnames, l2->name() + ".mem_side_port") *
        busInfo->y + find(busInfo->y_subnames, p.l3_path + ".cpu_side_port");
    for (const auto &path : p.dram_paths) {
        dramInfo.push_back(resolve(path + ".dramBytesRead"));
        dramInfo.push_back(resolve(path + ".dramBytesWritten"));
    }
    fatal_if(dramInfo.empty(), "H2DV bandit needs DRAM interfaces");
    for (auto sets : H2dvDucb::Sets)
        for (auto ways : H2dvDucb::Ways)
            fatal_if(!l2->validPdipE2dvGeometry(sets, ways),
                     "Unsupported H2DV bandit geometry %u/%u", sets, ways);
    fatal_if(p.include_l1_only && !static_cast<const PriorityDirectedPrefetcherParams &>(pdip->params()).local_entries,
             "L1-only action requires a nonempty local table");
    for (const auto *suffix : AuditSuffixes)
        auditInfo.push_back(resolve(pdip->name() + "." + suffix));
    reservedInfo = resolve(l2->name() + ".pdipMetadata.reservedBytes");
    pdip->setMetadataReconfigurationCallback([this] { reconfigured(); });
    initialized = true;
}

H2dvBandit::Snapshot
H2dvBandit::snapshot()
{
    busInfo->prepare();
    double dram = 0;
    for (auto *info : dramInfo) dram += read(info);
    Snapshot result{double(curTick()), read(demandInfo), read(fecInfo),
            read(missInfo), double(busInfo->cvec.at(busIndex)), dram,
            read(instInfo), read(cycleInfo)};
    for (unsigned j = 0; j < auditInfo.size(); ++j) result[8 + j] = read(auditInfo[j]);
    return result;
}

void
H2dvBandit::regProbeListeners()
{
    if (!listeners.empty()) return;
    if (atd) {
        fatal_if(l2->pdipCacheSize() != 1024 * 1024,
                 "Shared ATD requires 1MiB, 1024-set, 16-way, 64B L2");
        const auto &p = static_cast<const Params &>(params());
        fatal_if(p.atd_l1s.size() != 2 || p.atd_l1s[0] == p.atd_l1s[1],
                 "ATD requires the measurement-core L1I and L1D");
        for (auto *cache : p.atd_l1s) {
            fatal_if(cache == l2 || cache->h2dvAtdDemandAccess, "Invalid/duplicate ATD L1 observer");
            cache->h2dvAtdDemandAccess = [this](Addr address, bool secure, bool prefetchedHit) {
                atd->dataAccess(address >> 6, secure, prefetchedHit, running && phase == Phase::Measuring);
            };
        }
        const auto scoring = [this] { return running && phase == Phase::Measuring; };
        pdip->h2dvAtdAccess = [this, scoring](Addr source, bool training) {
            const auto mask = atd->metaAccess(source >> 6, training, scoring());
            return atd->causal() && mask ? atd->track(mask) : H2dvAtdFeedbackPtr{};
        };
        if (atd->causal()) {
            pdip->h2dvAtdResolve = [this, scoring](const auto &token, bool hit,
                                                   ThreadID tid, Tick period) {
                if (scoring()) atd->resolve(token, hit, tid, curTick(), period);
            };
            pdip->h2dvAtdSent = [this, scoring](const auto &token) {
                if (scoring()) atd->sent(token);
            };
            pdip->h2dvAtdUseful = [this, scoring](const auto &token) {
                if (scoring()) atd->useful(token);
            };
            pdip->h2dvAtdFec = [this, scoring](ThreadID tid) {
                if (scoring()) atd->fecStall(tid, curTick());
            };
        }
    }
    using Listener = ProbeListenerArgFunc<CacheAccessProbeArg>;
    for (const auto *point : {"Hit", "Miss"})
        listeners.push_back(l2->getProbeManager()->connect<Listener>(point,
            [this](const auto &arg) { onAccess(arg); }));
}

void
H2dvBandit::startup()
{
    if (autoStart) start();
}

void
H2dvBandit::start()
{
    fatal_if(running || trace, "H2DV bandit may only start once per ROI");
    if (!initialized) resolveMetrics();
    trace = std::make_unique<H2dvTrace>(simout.resolve("h2dv.sqlite"));
    const auto &p = static_cast<const Params &>(params());
    if (atd) {
        trace->enableAtd(atd->causal());
        trace->metadata("atd_stream_version", atd->causal() ? "6" : "4");
        if (atd->causal()) {
            trace->metadata("atd_fec_probability", std::to_string(atd->fecProbability));
            trace->metadata("atd_fec_cycles", std::to_string(atd->fecCycles));
            trace->metadata("atd_fec_weight", std::to_string(atd->fecWeight));
            trace->metadata("atd_feedback_slots", std::to_string(atd->feedbackSlots.size()));
        }
        trace->metadata("atd_mask_geometry", "S64:4,S128:8,S256:16,S512:32,S1024:64 groups;18 slots; live bits6/12/18");
        trace->metadata("atd_l1_paths", p.atd_l1s[0]->name() + "," + p.atd_l1s[1]->name());
        trace->metadata("atd_weight", std::to_string(atd->weight));
        trace->metadata("atd_switch_margin", std::to_string(atd->switchMargin));
        trace->metadata("atd_seed", std::to_string(p.atd_seed));
        std::string candidates;
        for (auto a : atd->candidates)
            candidates += (candidates.empty() ? "" : ",") + std::to_string(a);
        trace->metadata("atd_allowed_arms", candidates);
        trace->metadata("atd_model", "Per-S shared tags10 with live masks6/12/18;124 nested sampled groups; L1 demand misses plus prefetched-line demand hits; no payload/NRU/timing oracle; no candidate bandwidth reward");
        std::string bases;
        for (auto b : atd->bases) bases += (bases.empty() ? "" : ",") + std::to_string(b);
        trace->metadata("atd_sample_bases", bases);
        stats.atdWarmData = atd->warmData; stats.atdWarmMeta = atd->warmMeta;
    }
    if (policy) trace->enablePolicy();
    if (hierarchy) {
        trace->enableHierarchy();
        trace->metadata("hierarchical_continuous", hierarchy->continuous ? "true" : "false");
        trace->metadata("hierarchy_stages", "0=calibration,1=sets,2=ways,3=locked,4=local-refine");
        trace->metadata("hierarchical_soft_reset_epochs", std::to_string(hierarchy->softResetEpochs));
        trace->metadata("hierarchy_budgets", std::to_string(hierarchy->calibrationBudget) + "," +
            std::to_string(hierarchy->setsBudget) + "," + std::to_string(hierarchy->waysBudget));
        trace->metadata("reference_source", "Online S256W12 pooled counters; frozen within each search round; no offline reference");
    }
    trace->metadata("selection_mode", p.selection_mode);
    trace->metadata("initial_order", p.initial_order);
    trace->metadata("retest_interval", std::to_string(p.retest_interval));
    trace->metadata("start_tick", std::to_string(curTick()));
    trace->metadata("policy_roles", "0=direct,1=reference,2=candidate");
    trace->metadata("policy_reward", "windows.reward uses fixed reference; policy_updates.learning_reward is the actual learner update");
    trace->metadata("nearby_reference", "arithmetic mean of bracketing S256W12 IPC; fixed bandwidth thresholds retained");
    trace->metadata("controller", name());
    trace->metadata("cpu_cycles_stat", p.cpu_path + ".numCycles");
    trace->metadata("instructions_stat", p.cpu_path + ".commitStats0.numInsts");
    trace->metadata("fec_stat", pdip->name() + ".finalizedFECs");
    trace->metadata("l2_misses_stat", l2->name() + ".demandMisses");
    trace->metadata("demand_accesses_stat", l2->name() + ".demandAccesses");
    trace->metadata("l2_l3_bytes_stat", p.bus_path + ".pktSize_" +
        l2->name() + ".mem_side_port::" + p.l3_path + ".cpu_side_port");
    std::string dramSources;
    for (const auto &path : p.dram_paths) {
        if (!dramSources.empty()) dramSources += ",";
        dramSources += path + ".dramBytesRead," + path + ".dramBytesWritten";
    }
    trace->metadata("dram_bytes_stats", dramSources);
    const auto numbers = [](const auto &values) {
        std::ostringstream out;
        out << std::setprecision(17) << '[';
        bool first = true;
        for (auto value : values) { out << (first ? "" : ",") << value; first = false; }
        out << ']';
        return out.str();
    };
    trace->metadata("gamma_exploration", numbers(std::array<double, 2>{ducb.gamma, ducb.exploration}));
    trace->metadata("step_switch_warmup", numbers(std::array<unsigned, 2>{step, switchWarmup}));
    trace->metadata("reference", numbers(reference));
    trace->metadata("mpki_scale", numbers(scale));
    trace->metadata("reward_weights", numbers(rewardWeights));
    trace->metadata("bandwidth_penalty", bandwidthPenalty ? "true" : "false");
    trace->metadata("reward_mode", ipcMode ? "ipc" : "mpki");
    trace->metadata("reference_ipc", numbers(std::array<double, 1>{referenceIpc}));
    trace->metadata("ipc_bandwidth_penalty", numbers(std::array<double, 1>{ipcBandwidthPenalty}));
    trace->metadata("include_l1_only", ducb.arms > H2dvDucb::Arms ? "true" : "false");
    for (unsigned j = 0; j < auditInfo.size(); ++j)
        trace->metadata("audit_stat_" + std::to_string(j), pdip->name() + "." + AuditSuffixes[j]);
    trace->metadata("reserved_bytes_source", l2->name() + ".pdipMetadataSize() live state");
    trace->metadata("reserved_bytes_stat", l2->name() + ".pdipMetadata.reservedBytes");
    trace->metadata("reserved_bytes_stat_scope", "dump-refreshed gauge; window field uses live state");
    running = true;
    apply(atd ? H2dvAtd::Initial : hierarchy ? H2dvHierarchical::Anchor :
        policy ? (policy->nearby ? H2dvPolicy::Anchor : policy->choose(ducb).arm) : ducb.select());
}

unsigned
H2dvBandit::policyObservation(bool valid, double reward,
                             const std::array<double, 4> &value, double ipc)
{
    const auto window = windows + invalid;
    const auto role = !policy->nearby ? H2dvPolicy::Direct :
        current == H2dvPolicy::Anchor ? H2dvPolicy::AnchorWindow : H2dvPolicy::Candidate;
    policyRow = {double(window), double(role), double(H2dvPolicy::Invalid), -1,
                 NAN, NAN, 0, 0, 0, -1, double(candidateForced), 0};
    if (!valid) return current;
    const auto update = [&](unsigned arm, double learned) {
        ducb.update(arm, learned);
        policy->observed(arm);
        policyRow[3] = arm; policyRow[4] = learned; policyRow[11] = 1;
    };
    const auto choose = [&]() {
        const auto choice = policy->choose(ducb);
        policyRow[2] = choice.reason;
        candidateForced = choice.reason == H2dvPolicy::Retest;
        return choice.arm;
    };
    if (!policy->nearby) {
        update(current, reward);
        return choose();
    }
    if (current != H2dvPolicy::Anchor) {
        fatal_if(!leftReference.window || pendingCandidate.window,
                 "H2DV candidate lacks an unconsumed reference");
        pendingCandidate = {window, current, ipc, value, candidateForced};
        policyRow[2] = H2dvPolicy::Reference;
        return H2dvPolicy::Anchor;
    }
    if (pendingCandidate.window) {
        policyRow[6] = leftReference.window;
        policyRow[7] = pendingCandidate.window;
        policyRow[8] = window;
        policyRow[9] = pendingCandidate.arm;
        policyRow[10] = pendingCandidate.forced;
        // Defensive guard against an undefined normalization denominator.
        if (leftReference.ipc + ipc > 0) {
            const double local = H2dvPolicy::referenceIpc(leftReference.ipc, ipc);
            const double learned = H2dvDucb::ipcReward(pendingCandidate.ipc,
                local, pendingCandidate.value, reference, ipcBandwidthPenalty);
            policyRow[5] = local;
            update(pendingCandidate.arm, learned);
        }
        pendingCandidate = {};
    } else if (!leftReference.window) {
        // Anchor has a neutral self-comparison, so it remains a selectable
        // final recommendation when every measured candidate loses to it.
        update(H2dvPolicy::Anchor, 0);
    }
    leftReference = {window, current, ipc, value, false};
    return choose();
}

void
H2dvBandit::apply(unsigned arm)
{
    current = arm;
    begin = activeBegin = sampleBegin = snapshot();
    probeAccesses = 0;
    switched = false;
    phase = Phase::Measuring;
    if (atd) atd->resetCounts();
    const unsigned sets = H2dvDucb::sets(arm);
    const unsigned ways = H2dvDucb::ways(arm);
    const bool off = arm == H2dvDucb::Arms;
    if (off ? (!pdip->metadataControlRead(0) && !pdip->metadataControlRead(16)) :
        (pdip->metadataControlRead(0) && pdip->metadataControlRead(16) &&
         pdip->metadataControlRead(72) == sets && pdip->metadataControlRead(80) == ways)) return;
    fatal_if(pdip->metadataControlRead(24) & 1,
             "H2DV bandit attempted overlapping reconfigurations");
    switched = true;
    phase = Phase::Switching;
    // Existing drain, bit-reverse preservation, and data eviction semantics.
    if (!off) {
        pdip->metadataControlWrite(56, sets);
        pdip->metadataControlWrite(64, ways);
    }
    const unsigned lines = sets * (ways / 6) + (sets * (ways % 6) + 5) / 6;
    pdip->metadataControlWrite(8, lines * 64);
    pdip->metadataControlWrite(0, off ? 2 : 3);
    fatal_if(pdip->metadataControlRead(24) & 2, "H2DV reconfiguration rejected");
    ++switches;
    stats.switches++;
}

void
H2dvBandit::reconfigured()
{
    if (!running || phase != Phase::Switching) return;
    // Called after PDIP publishes its active geometry and clears busy. Do
    // not consume drain accesses as the requested post-switch warmup.
    activeBegin = sampleBegin = snapshot();
    probeAccesses = 0;
    phase = switchWarmup ? Phase::Warmup : Phase::Measuring;
}

void
H2dvBandit::onAccess(const CacheAccessProbeArg &arg)
{
    if (!running || phase == Phase::Switching || windowEvent.scheduled())
        return;
    const auto cmd = arg.pkt->cmd;
    if (cmd != MemCmd::ReadReq && cmd != MemCmd::WriteReq &&
        cmd != MemCmd::WriteLineReq && cmd != MemCmd::ReadExReq &&
        cmd != MemCmd::ReadCleanReq && cmd != MemCmd::ReadSharedReq) return;
    // Schedule after the current cache callback; never reconfigure in access().
    const unsigned target = phase == Phase::Warmup ? switchWarmup :
        step - (switched ? switchWarmup : 0);
    if (++probeAccesses >= target) schedule(windowEvent, curTick());
}

void
H2dvBandit::closeWindow()
{
    if (!running) return;
    fatal_if(phase == Phase::Switching,
             "H2DV observation scheduled during reconfiguration");
    const auto end = snapshot();
    const unsigned target = phase == Phase::Warmup ? switchWarmup :
        step - (switched ? switchWarmup : 0);
    // The authoritative demandAccesses formula defines the window boundary.
    if (end[1] - sampleBegin[1] < target) {
        probeAccesses = unsigned(end[1] - sampleBegin[1]);
        return;
    }
    if (phase == Phase::Warmup) {
        // Reset every numerator and denominator together. No reward or DUCB
        // update is emitted for this unscored warmup segment.
        sampleBegin = end;
        probeAccesses = 0;
        phase = Phase::Measuring;
        return;
    }
    Snapshot delta{};
    bool valid = end[0] > sampleBegin[0] && end[6] > sampleBegin[6] &&
                 end[7] > sampleBegin[7];
    for (unsigned j = 0; j < delta.size(); ++j) {
        delta[j] = end[j] - sampleBegin[j];
        valid &= std::isfinite(delta[j]) && delta[j] >= 0;
    }
    const bool busy = pdip->metadataControlRead(24) & 1;
    fatal_if(busy, "H2DV geometry changed during a reward interval");
    const bool off = current == H2dvDucb::Arms;
    fatal_if(off ? (pdip->metadataControlRead(0) || pdip->metadataControlRead(16) || l2->pdipMetadataSize()) :
        (!pdip->metadataControlRead(0) || !pdip->metadataControlRead(16) ||
         pdip->metadataControlRead(72) != H2dvDucb::sets(current) ||
         pdip->metadataControlRead(80) != H2dvDucb::ways(current)),
        "H2DV active backing differs from selected arm");
    fatal_if(off && (delta[8] || delta[9] || delta[10]),
             "L1-only reward interval performed backing transactions");
    std::array<double, 4> value{};
    double reward = 0;
    bool violation = false;
    const auto before = ducb;
    const bool ready = !atd && (!hierarchy || hierarchy->ready());
    const unsigned oldStage = hierarchy ? hierarchy->stage : 0;
    const uint64_t oldEpochs = hierarchy ? hierarchy->epochs : 0;
    // Record the exact denominator used for this observation, before any
    // calibration completion or stage transition changes controller state.
    const double scoredReference = ready ? referenceIpc : NAN;
    const double scoredBw23 = ready ? reference[2] : NAN;
    const double scoredDram = ready ? reference[3] : NAN;
    if (valid) {
        value = {1000 * delta[2] / delta[6], 1000 * delta[3] / delta[6],
                 delta[4] / delta[0], delta[5] / delta[0]};
        if (ready) {
            reward = ipcMode ? H2dvDucb::ipcReward(delta[6] / delta[7], referenceIpc,
                               value, reference, ipcBandwidthPenalty) :
                               H2dvDucb::reward(value, reference, scale, bandwidthPenalty, rewardWeights);
            violation = value[2] > reference[2] * 1.05 ||
                        value[3] > reference[3] * 1.05;
        }
        if (!atd && !policy && !hierarchy) ducb.update(current, reward);
        ++windows;
        stats.windows++;
        stats.armWindows[current]++;
        if (violation) { ++violations; stats.bandwidthViolations++; }
    } else {
        ++invalid; stats.invalidWindows++;
    }
    unsigned next = current;
    std::vector<double> hierarchyRow;
    if (atd) {
        atd->validateMasks();
        if (atd->causal()) {
            atd->closeFeedback(curTick());
            for (unsigned i = 0; i < atd->feedbackEvents.size(); ++i)
                stats.atdFeedbackEvents[i] += atd->feedbackEvents[i];
            for (unsigned a = 0; a < H2dvDucb::Arms; ++a) {
                stats.atdRawMetaHits[a] += atd->rawMetaHits[a];
                stats.atdFecHits[a] += atd->fecHits[a];
            }
        }
        if (valid) next = atd->select(current);
        atdBest = next;
        stats.atdDataQueries += atd->dataQueries;
        stats.atdMetaQueries += atd->metaQueries;
        for (unsigned i = 0; i < atd->events.size(); ++i) stats.atdEvents[i] += atd->events[i];
        for (unsigned a = 0; a < H2dvDucb::Arms; ++a) {
            stats.atdDataHits[a] += atd->dataHits[a];
            stats.atdMetaHits[a] += atd->metaHits[a];
            stats.atdScores[a] += atd->score(a);
        }
    } else if (hierarchy) {
        if (valid) {
            if (!ready)
                for (unsigned j = 0; j < delta.size(); ++j) calibrationTotals[j] += delta[j];
            next = hierarchy->observe(ducb, current, reward);
            if (!ready && hierarchy->ready()) {
                referenceIpc = calibrationTotals[6] / calibrationTotals[7];
                reference = {1000 * calibrationTotals[2] / calibrationTotals[6],
                    1000 * calibrationTotals[3] / calibrationTotals[6],
                    calibrationTotals[4] / calibrationTotals[0],
                    calibrationTotals[5] / calibrationTotals[0]};
                scale = {std::max(1.0, reference[0]), std::max(1.0, reference[1])};
                const std::string suffix = hierarchy->continuous ?
                    "_round_" + std::to_string(hierarchy->completedRounds + 1) : "";
                trace->metadata("calibrated_reference_ipc" + suffix, std::to_string(referenceIpc));
                trace->metadata("calibration_completed_window" + suffix, std::to_string(windows + invalid));
            }
        }
        hierarchyRow = {double(windows + invalid), double(oldStage), double(hierarchy->stage),
            double(oldEpochs), double(hierarchy->epochs),
            double(valid && (oldStage == H2dvHierarchical::Sets || oldStage == H2dvHierarchical::Ways ||
                (hierarchy->softResetEpochs && (oldStage == H2dvHierarchical::Locked ||
                                               oldStage == H2dvHierarchical::LocalRefine)))),
            double(ready), scoredReference, scoredBw23, scoredDram,
            double(hierarchy->selectedSet), double(hierarchy->lockedArm)};
    } else {
        next = policy ? policyObservation(valid, reward, value,
            valid ? delta[6] / delta[7] : 0) : valid ? ducb.select() : current;
    }
    std::vector<double> row{double(windows + invalid), double(current),
        double(H2dvDucb::sets(current)),
        double(H2dvDucb::ways(current)), sampleBegin[0], end[0]};
    for (unsigned j = 1; j < 7; ++j) row.push_back(delta[j]);
    for (auto v : value) row.push_back(v);
    row.insert(row.end(), {reward, double(valid), double(violation), double(busy),
        double(pdip->metadataControlRead(72)), double(pdip->metadataControlRead(80)),
        double(next), double(switched), begin[0], activeBegin[0],
        activeBegin[1] - begin[1], sampleBegin[1] - activeBegin[1],
        sampleBegin[6] - begin[6], delta[7], delta[7] > 0 ? delta[6] / delta[7] : 0,
        sampleBegin[7] - begin[7]});
    std::array<double, 4> improvement{};
    if (valid && ready) {
        for (unsigned j = 0; j < 2; ++j)
            improvement[j] = H2dvDucb::clip((reference[j] - value[j]) / scale[j]);
        for (unsigned j = 2; j < 4; ++j)
            improvement[j] = reference[j] > 0 ? H2dvDucb::clip(1 - value[j] / reference[j]) : 0;
    }
    row.insert(row.end(), improvement.begin(), improvement.end());
    double objective = 0;
    for (unsigned j = 0; j < 4; ++j) {
        row.push_back(ipcMode ? 0 : rewardWeights[j] * improvement[j]);
        objective += row.back();
    }
    const double ipcImprovement = valid && ready && ipcMode ? delta[6] / delta[7] / referenceIpc - 1 : 0;
    row.push_back(H2dvDucb::clip(ipcMode ? ipcImprovement : objective));
    row.push_back(double(valid && bandwidthPenalty && violation));
    row.insert(row.end(), {ipcImprovement,
        valid && ipcMode && violation ? ipcBandwidthPenalty : 0,
        double(valid && ready && value[2] > reference[2] * 1.05),
        double(valid && ready && value[3] > reference[3] * 1.05)});
    row.insert(row.end(), {double(pdip->metadataControlRead(0)),
        double(pdip->metadataControlRead(16)), double(l2->pdipMetadataSize())});
    for (unsigned j = 8; j < delta.size(); ++j) row.push_back(delta[j]);
    trace->window(row, before, ducb, next, valid, policyRow, hierarchyRow, atd.get());
    for (unsigned j = 0; j < excluded.size(); ++j)
        excluded[j] += sampleBegin[j] - begin[j];
    // Reset only after recording the last way observation with its old
    // denominator. Calibration windows never score against the stale reference.
    if (hierarchy && ready && !hierarchy->ready()) {
        calibrationTotals.fill(0);
        referenceIpc = 0;
        reference.fill(0);
        scale = {1, 1};
    }
    apply(next);
}

void
H2dvBandit::finish()
{
    if (!running) return;
    running = false;
    if (windowEvent.scheduled()) deschedule(windowEvent);
    const auto end = snapshot();
    stats.partialAccesses = end[1] - begin[1];
    std::ostringstream summary;
    auto *out = &summary;
    *out << std::setprecision(17) << "{\"windows\":" << windows
        << ",\"invalid\":" << invalid << ",\"violations\":" << violations
        << ",\"switches\":" << switches << ",\"best_arm\":" << (atd ? atdBest : hierarchy ? hierarchy->best(ducb) : ducb.best())
        << ",\"pending_candidate_window\":" << pendingCandidate.window
        << ",\"partial_phase\":\""
        << (phase == Phase::Switching ? "switching" :
            phase == Phase::Warmup ? "warmup" : "measuring") << '\"'
        << ",\"excluded_delta\":[";
    for (unsigned j = 0; j < excluded.size(); ++j)
        *out << (j ? "," : "") << excluded[j];
    *out << ']'
        << ",\"partial_delta\":[";
    for (unsigned j = 0; j < end.size(); ++j)
        *out << (j ? "," : "") << end[j] - begin[j];
    *out << "],\"arms\":[";
    for (unsigned i = 0; i < ducb.arms; ++i)
        *out << (i ? "," : "") << "{\"arm\":" << i << ",\"sets\":"
            << H2dvDucb::sets(i) << ",\"ways\":"
            << H2dvDucb::ways(i)
            << ",\"samples\":" << ducb.samples[i] << ",\"count\":"
            << ducb.count[i] << ",\"mean\":" << ducb.mean[i] << '}';
    *out << ']';
    if (hierarchy) {
        *out << ",\"hierarchy\":{\"stage\":" << hierarchy->stage
            << ",\"continuous\":" << (hierarchy->continuous ? "true" : "false")
            << ",\"soft_reset_epochs\":" << hierarchy->softResetEpochs
            << ",\"completed_refinements\":" << hierarchy->completedRefinements
            << ",\"completed_rounds\":" << hierarchy->completedRounds
            << ",\"stage_epochs\":" << hierarchy->epochs
            << ",\"selected_set\":" << hierarchy->selectedSet
            << ",\"locked_arm\":" << hierarchy->lockedArm
            << ",\"learning_updates\":" << hierarchy->learningUpdates
            << ",\"reference_ready\":" << (hierarchy->ready() ? "true" : "false")
            << ",\"reference_ipc\":" << referenceIpc << ",\"reference\":[";
        for (unsigned j = 0; j < reference.size(); ++j) *out << (j ? "," : "") << reference[j];
        *out << "],\"calibration_totals\":[";
        for (unsigned j = 0; j < calibrationTotals.size(); ++j) *out << (j ? "," : "") << calibrationTotals[j];
        *out << "]}";
    }
    *out << "}\n";
    trace->finish(summary.str());
}

} // namespace gem5::prefetch
