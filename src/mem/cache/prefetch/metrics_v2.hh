// SPDX-License-Identifier: BSD-3-Clause
#ifndef __MEM_CACHE_PREFETCH_METRICS_V2_HH__
#define __MEM_CACHE_PREFETCH_METRICS_V2_HH__

#include <cstddef>
#include <cstdint>
#include <optional>
#include <unordered_map>

namespace gem5
{
namespace prefetch
{

/** Cache-owned observation of instruction supply, independent of predictor
 * feedback and speculative trigger ownership. Identity retains the actual
 * RequestPtr in gem5, preventing pointer reuse until its supply is removed.
 */
template <class Identity>
class MetricsV2
{
  public:
    enum class Drop { Cache, Mshr, WriteBuffer };
    enum class Candidate { Merged, Filtered, Translation, Physical };
    struct Line
    {
        uint64_t address;
        bool secure;
        bool operator==(const Line &rhs) const
        { return address == rhs.address && secure == rhs.secure; }
    };
    struct Counts
    {
        uint64_t dequeued = 0, accepted = 0;
        uint64_t duplicateCache = 0, duplicateMshr = 0, duplicateWB = 0;
        uint64_t timelyUseful = 0, lateMshr = 0, lateReady = 0;
        uint64_t unused = 0, invalidated = 0, noFill = 0, error = 0;
        uint64_t unknown = 0, pending = 0;
        uint64_t carryInTimely = 0, carryInLate = 0, carryInClosed = 0;
        uint64_t timelyEpisodes = 0;
        uint64_t fillSamples = 0, acceptToFillTicks = 0;
        uint64_t firstDemandSamples = 0, acceptToDemandTicks = 0;
        uint64_t readyLeadTicks = 0, lateWaitTicks = 0;
        uint64_t candidates = 0, candidateMerged = 0, candidateFiltered = 0;
        uint64_t translationStarted = 0, physicalCandidates = 0;
        uint64_t translationSuccess = 0, translationFailed = 0;
        uint64_t translationPending = 0, translationTicks = 0;
        uint64_t pfqEnqueued = 0, pfqDequeued = 0, pfqCanceled = 0;
        uint64_t pfqPending = 0, preQueueDropped = 0, pfqWaitTicks = 0;

        uint64_t duplicates() const
        { return duplicateCache + duplicateMshr + duplicateWB; }
        uint64_t late() const { return lateMshr + lateReady; }
        uint64_t other() const { return invalidated + noFill + error; }
        uint64_t closed() const
        { return timelyUseful + late() + unused + other() + unknown; }
    };
    struct DemandCounts
    {
        uint64_t episodes = 0, timely = 0, miss = 0, unknown = 0;
    };

    void dequeued(uint32_t owner) { ++counts[owner].dequeued; }
    void candidate(uint32_t owner, Candidate disposition)
    {
        auto &c = counts[owner];
        ++c.candidates;
        if (disposition == Candidate::Merged) ++c.candidateMerged;
        else if (disposition == Candidate::Filtered) ++c.candidateFiltered;
        else if (disposition == Candidate::Translation) ++c.translationStarted;
        else ++c.physicalCandidates;
    }
    void begin(const Identity &id, uint32_t owner, bool translation, uint64_t now)
    { stages.emplace(id, Stage{owner, epoch, now, 0, translation, false}); }
    void translated(const Identity &id, bool failed, uint64_t now)
    {
        auto it = stages.find(id);
        if (it == stages.end() || !it->second.translating) return;
        auto &s = it->second;
        s.translating = false;
        if (s.epoch == epoch) {
            auto &c = counts[s.owner];
            if (failed) ++c.translationFailed;
            else ++c.translationSuccess;
            c.translationTicks += now - s.start;
        }
    }
    void queued(const Identity &id, uint64_t now)
    {
        auto it = stages.find(id);
        if (it == stages.end()) return;
        auto &s = it->second;
        s.inPfq = true;
        s.queued = now;
        if (s.epoch == epoch) ++counts[s.owner].pfqEnqueued;
    }
    void endStage(const Identity &id, bool dequeue, uint64_t now)
    {
        auto it = stages.find(id);
        if (it == stages.end()) return;
        const auto &s = it->second;
        if (s.epoch == epoch) {
            auto &c = counts[s.owner];
            if (!s.inPfq) ++c.preQueueDropped;
            else if (dequeue) {
                ++c.pfqDequeued;
                c.pfqWaitTicks += now - s.queued;
            } else ++c.pfqCanceled;
        }
        stages.erase(it);
    }
    void dropped(uint32_t owner, Drop reason)
    {
        auto &c = counts[owner];
        if (reason == Drop::Cache) ++c.duplicateCache;
        else if (reason == Drop::Mshr) ++c.duplicateMshr;
        else ++c.duplicateWB;
    }

    void accepted(const Identity &id, uint32_t owner, Line line, uint64_t now)
    {
        ++counts[owner].accepted;
        // Preserve a demand episode that opened before this admission. An
        // admission is a new supply generation, but it must not erase the
        // demand-side denominator or turn a demand miss into an unknown.
        bool demand_seen = false;
        if (auto old = supplies.find(line); old != supplies.end()) {
            demand_seen = old->second.demandSeen;
            if (old->second.hasRequest) {
                if (auto record = records.find(old->second.id);
                    record != records.end()) {
                    finish(record->second, Outcome::Unknown, now);
                    records.erase(record);
                }
            }
        }
        supplies[line] = Supply{id, true, demand_seen};
        records.emplace(id, Record{owner, epoch, now});
    }

    // Read-only provenance for feedback, sampled immediately before demand().
    // Use the same readable/whenReady gate and first-use generation as metrics.
    std::optional<Identity> timelySource(Line line, uint64_t arrival,
                                         bool satisfied, uint64_t ready) const
    {
        const auto supply = supplies.find(line);
        if (!satisfied || ready > arrival || supply == supplies.end() ||
            supply->second.demandSeen || !supply->second.hasRequest)
            return std::nullopt;
        const auto record = records.find(supply->second.id);
        if (record == records.end() || !record->second.resident ||
            record->second.finished)
            return std::nullopt;
        return supply->second.id;
    }

    /** One episode per generation, including coalesced misses. A satisfied
     * access whose whenReady is in the future is a readiness wait, not timely.
     */
    void demand(Line line, uint64_t arrival, bool satisfied, uint64_t ready)
    {
        auto [it, inserted] = supplies.emplace(line, Supply{});
        auto &s = it->second;
        if (s.demandSeen)
            return;
        s.demandSeen = true;
        ++demands.episodes;
        auto r = s.hasRequest ? records.find(s.id) : records.end();
        const bool supplied = r != records.end() && r->second.resident &&
                              satisfied;
        if (supplied && ready <= arrival) {
            ++demands.timely;
            ++counts[r->second.owner].timelyEpisodes;
        } else if (!satisfied || ready > arrival) {
            ++demands.miss;
        } else {
            // E.g. an atomic-warmup resident line with no timing provenance.
            ++demands.unknown;
        }
        if (r == records.end() || r->second.finished)
            return;
        auto &record = r->second;
        record.hasDemand = true;
        record.demandTick = arrival;
        if (supplied) {
            finish(record, ready <= arrival ? Outcome::Timely :
                                             Outcome::LateReady, ready);
        }
    }

    /** Called before MSHR targets are destroyed, after whenReady is known.
     * suppliedDemand must refer to a serviceable instruction demand target.
     */
    void response(const Identity &id, Line line, uint64_t now, uint64_t ready,
                  bool resident, bool suppliedDemand, bool failed,
                  bool dataFill)
    {
        auto r = records.find(id);
        if (r == records.end()) {
            // Preserve a demand-created episode through its fill.
            if (resident) supplies.try_emplace(line, Supply{});
            else supplies.erase(line);
            return;
        }
        auto &record = r->second;
        if (failed) {
            finish(record, Outcome::Error, ready);
        } else {
            if (dataFill && record.epoch == epoch) {
                ++counts[record.owner].fillSamples;
                counts[record.owner].acceptToFillTicks += now - record.accept;
            }
            if (suppliedDemand && dataFill && record.hasDemand) {
                finish(record, Outcome::LateMshr, ready);
            } else if (suppliedDemand && !record.hasDemand) {
                finish(record, Outcome::Unknown, ready);
            } else if (!resident || !dataFill) {
                finish(record, Outcome::NoFill, ready);
            }
        }
        record.resident = resident && dataFill && !failed;
        if (!record.resident) {
            supplies.erase(line);
            records.erase(r);
        }
    }

    enum class Removal { Eviction, Invalidation, Unknown };
    void remove(Line line, Removal reason)
    {
        auto s = supplies.find(line);
        if (s == supplies.end()) return;
        if (s->second.hasRequest) {
            auto r = records.find(s->second.id);
            if (r != records.end()) {
                finish(r->second, reason == Removal::Eviction ?
                    Outcome::Unused : reason == Removal::Invalidation ?
                    Outcome::Invalidated : Outcome::Unknown, 0);
                records.erase(r);
            }
        }
        supplies.erase(s);
    }

    void reset()
    {
        ++epoch;
        counts.clear();
        demands = {};
        // demandSeen survives: a pre-ROI consumed residency is not a new
        // episode. Unconsumed carry-in can still supply a new ROI episode.
    }

    Counts snapshot(uint32_t owner) const
    {
        Counts result;
        if (auto c = counts.find(owner); c != counts.end()) result = c->second;
        for (const auto &[id, r] : records)
            if (r.owner == owner && r.epoch == epoch && !r.finished)
                ++result.pending;
        for (const auto &[id, s] : stages) {
            if (s.owner != owner || s.epoch != epoch) continue;
            if (s.translating) ++result.translationPending;
            if (s.inPfq) ++result.pfqPending;
        }
        return result;
    }
    const DemandCounts &demandCounts() const { return demands; }
    Counts total() const
    {
        Counts result;
        // Count fields are additive; pending is computed from live records.
#define SUM_FIELD(field) result.field += c.field
        for (const auto &[owner, ignored] : counts) {
            const auto c = snapshot(owner);
            SUM_FIELD(dequeued); SUM_FIELD(accepted);
            SUM_FIELD(duplicateCache); SUM_FIELD(duplicateMshr); SUM_FIELD(duplicateWB);
            SUM_FIELD(timelyUseful); SUM_FIELD(lateMshr); SUM_FIELD(lateReady);
            SUM_FIELD(unused); SUM_FIELD(invalidated); SUM_FIELD(noFill); SUM_FIELD(error);
            SUM_FIELD(unknown); SUM_FIELD(pending);
            SUM_FIELD(carryInTimely); SUM_FIELD(carryInLate); SUM_FIELD(carryInClosed);
            SUM_FIELD(timelyEpisodes); SUM_FIELD(fillSamples); SUM_FIELD(acceptToFillTicks);
            SUM_FIELD(firstDemandSamples); SUM_FIELD(acceptToDemandTicks);
            SUM_FIELD(readyLeadTicks); SUM_FIELD(lateWaitTicks);
            SUM_FIELD(candidates); SUM_FIELD(candidateMerged); SUM_FIELD(candidateFiltered);
            SUM_FIELD(translationStarted); SUM_FIELD(physicalCandidates);
            SUM_FIELD(translationSuccess); SUM_FIELD(translationFailed);
            SUM_FIELD(translationPending); SUM_FIELD(translationTicks);
            SUM_FIELD(pfqEnqueued); SUM_FIELD(pfqDequeued); SUM_FIELD(pfqCanceled);
            SUM_FIELD(pfqPending); SUM_FIELD(preQueueDropped); SUM_FIELD(pfqWaitTicks);
        }
#undef SUM_FIELD
        return result;
    }
    size_t liveRequests() const { return records.size(); }
    size_t liveSupplies() const { return supplies.size(); }

  private:
    enum class Outcome { Timely, LateMshr, LateReady, Unused, Invalidated,
                         NoFill, Error, Unknown };
    struct Record
    {
        uint32_t owner;
        uint64_t epoch, accept;
        uint64_t demandTick = 0;
        bool hasDemand = false, resident = false, finished = false;
    };
    struct Supply
    {
        Identity id{};
        bool hasRequest = false, demandSeen = false;
    };
    struct Stage
    {
        uint32_t owner;
        uint64_t epoch, start, queued;
        bool translating, inPfq;
    };
    struct LineHash
    {
        size_t operator()(const Line &l) const
        { return std::hash<uint64_t>{}(l.address) ^ size_t(l.secure); }
    };
    uint64_t epoch = 0;
    std::unordered_map<uint32_t, Counts> counts;
    std::unordered_map<Identity, Record> records;
    std::unordered_map<Identity, Stage> stages;
    std::unordered_map<Line, Supply, LineHash> supplies;
    DemandCounts demands;

    void finish(Record &r, Outcome outcome, uint64_t ready)
    {
        if (r.finished) return;
        r.finished = true;
        auto &c = counts[r.owner];
        if (r.epoch != epoch) {
            if (outcome == Outcome::Timely) ++c.carryInTimely;
            else if (outcome == Outcome::LateMshr || outcome == Outcome::LateReady)
                ++c.carryInLate;
            else ++c.carryInClosed;
            return;
        }
        switch (outcome) {
          case Outcome::Timely: ++c.timelyUseful; break;
          case Outcome::LateMshr: ++c.lateMshr; break;
          case Outcome::LateReady: ++c.lateReady; break;
          case Outcome::Unused: ++c.unused; break;
          case Outcome::Invalidated: ++c.invalidated; break;
          case Outcome::NoFill: ++c.noFill; break;
          case Outcome::Error: ++c.error; break;
          case Outcome::Unknown: ++c.unknown; break;
        }
        if (outcome == Outcome::Timely || outcome == Outcome::LateMshr ||
            outcome == Outcome::LateReady) {
            ++c.firstDemandSamples;
            c.acceptToDemandTicks += r.demandTick - r.accept;
            if (outcome == Outcome::Timely)
                c.readyLeadTicks += r.demandTick - ready;
            else if (ready > r.demandTick)
                c.lateWaitTicks += ready - r.demandTick;
        }
    }
};

} // namespace prefetch
} // namespace gem5
#endif
