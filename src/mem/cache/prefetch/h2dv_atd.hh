/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_ATD_HH__
#define __MEM_CACHE_PREFETCH_H2DV_ATD_HH__

#include <algorithm>
#include <array>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <utility>
#include <vector>

#include "mem/cache/prefetch/h2dv_atd_feedback.hh"
#include "mem/cache/prefetch/h2dv_ducb.hh"

namespace gem5::prefetch
{

/** Sampled tag-only capacity model, independent of real metadata NRU.
 * Each S has its own sampled groups. Within a group, one shared MRU order and
 * three survival bits reproduce independent 6/12/18-way short-tag LRU tables.
 * No targets, timestamps, cross-S folding or counterfactual requests.
 */
class H2dvAtd
{
  public:
    static constexpr unsigned Samples = 64, PhysicalSets = 1024;
    static constexpr unsigned Initial = 9; // S512W6
    struct Entry { uint16_t tag; uint8_t live; };
    struct Group {
        std::vector<Entry> entries;
        Group() { entries.reserve(18); }
        uint8_t membership(uint16_t tag) const
        {
            const auto it = std::find_if(entries.begin(), entries.end(),
                [tag](const auto &e) { return e.tag == tag; });
            return it == entries.end() ? 0 : it->live;
        }
        void access(uint16_t tag, bool training)
        {
            auto it = std::find_if(entries.begin(), entries.end(),
                [tag](const auto &e) { return e.tag == tag; });
            if (!training && it == entries.end()) return;
            // Exclude an existing target before independent capacity checks.
            Entry touched{tag, 7};
            if (it != entries.end()) {
                if (!training) touched.live = it->live;
                entries.erase(it);
            }
            if (training) for (unsigned wi = 0; wi < 3; ++wi) {
                const uint8_t bit = 1u << wi;
                const unsigned count = std::count_if(entries.begin(), entries.end(),
                    [bit](const auto &e) { return e.live & bit; });
                if (count == H2dvDucb::Ways[wi]) {
                    // Last surviving entry is this candidate's own LRU.
                    auto victim = std::find_if(entries.rbegin(), entries.rend(),
                        [bit](const auto &e) { return e.live & bit; });
                    victim->live &= ~bit;
                }
            }
            entries.erase(std::remove_if(entries.begin(), entries.end(),
                [](const auto &e) { return !e.live; }), entries.end());
            entries.insert(entries.begin(), touched);
        }
        void validate() const
        {
            if (entries.size() > 18) throw std::logic_error("ATD group exceeds18 slots");
            for (unsigned i = 0; i < entries.size(); ++i) {
                const auto &e = entries[i];
                if (e.live != 4 && e.live != 6 && e.live != 7)
                    throw std::logic_error("ATD non-nested survival mask");
                for (unsigned j = 0; j < i; ++j)
                    if (entries[j].tag == e.tag) throw std::logic_error("ATD duplicate tag");
            }
            for (unsigned wi = 0; wi < 3; ++wi)
                if (std::count_if(entries.begin(), entries.end(), [wi](const auto &e) {
                    return e.live & (1u << wi); }) > H2dvDucb::Ways[wi])
                    throw std::logic_error("ATD candidate capacity exceeded");
        }
    };
    using Counts = std::array<uint32_t, H2dvDucb::Arms>;
    // Host diagnostics split the score into two counters for closure. A
    // score-only hardware bank needs one uint32 per candidate; split counters
    // would instead need 120B for 15 candidates, excluding query counters.
    Counts dataHits{}, metaHits{}, rawMetaHits{}, fecHits{};
    enum FeedbackEvent {
        ShadowHit, Tracked, SlotFull, RealHit, RealMiss, Sent, Useful,
        Armed, Busy, Expired, Fec, Boundary, Stale, FecObserved, FecRejected, FeedbackEvents
    };
    static constexpr std::array<const char *, FeedbackEvents> FeedbackNames{
        "shadow_hit", "tracked", "slot_full", "real_hit", "real_miss",
        "sent", "useful", "armed", "busy", "expired", "fec", "boundary",
        "stale", "fec_observed", "fec_rejected"
    };
    std::array<uint32_t, FeedbackEvents> feedbackEvents{};
    const unsigned fecCycles, fecWeight, fecProbability;
    // Independent xorshift32 stream: never consume PDIP training randomness.
    // Keep state across scored windows and draw once per qualified FEC.
    uint32_t fecRandom;
    uint64_t feedbackEpoch = 0;
    std::vector<std::weak_ptr<H2dvAtdFeedback>> feedbackSlots;
    uint16_t candidateMask = 0, pendingMask = 0;
    unsigned pendingThread = 0;
    uint64_t pendingStart = 0, pendingDeadline = 0;
    uint32_t dataQueries = 0, metaQueries = 0;
    // Scored interval diagnostics: L1 misses, L1 prefetch hits,
    // accepted training, S1024 training allocations, S1024 prediction misses.
    std::array<uint32_t, 5> events{};
    uint64_t warmData = 0, warmMeta = 0;
    const unsigned weight, switchMargin;
    std::vector<unsigned> candidates;
    std::array<unsigned, 4> bases{};
    std::array<std::vector<uint16_t>, Samples> data;
    std::array<std::vector<Group>, 5> meta;

    explicit H2dvAtd(unsigned w, uint32_t seed = 1,
                     std::vector<unsigned> allowed = {}, unsigned fec_cycles = 0,
                     unsigned fec_weight = 1, unsigned slots = 32,
                     unsigned fec_probability = 100, unsigned switch_margin = 0)
      : fecCycles(fec_cycles), fecWeight(fec_weight),
        fecProbability(fec_probability), fecRandom(seed ^ 0x9e3779b9u),
        feedbackSlots(fec_cycles ? slots : 0), weight(w), switchMargin(switch_margin),
        candidates(std::move(allowed))
    {
        if (fecProbability > 100)
            throw std::invalid_argument("ATD FEC probability must be 0..100 percent");
        if (!fecRandom) fecRandom = 1;
        if ((w != 1 && w != 2 && w != 4 && w != 8) || !seed)
            throw std::invalid_argument("ATD needs weight 1/2/4/8 and nonzero seed");
        if (candidates.empty())
            for (unsigned a = 0; a < H2dvDucb::Arms; ++a) candidates.push_back(a);
        std::sort(candidates.begin(), candidates.end());
        if (candidates.back() >= H2dvDucb::Arms ||
            std::adjacent_find(candidates.begin(), candidates.end()) != candidates.end() ||
            !std::binary_search(candidates.begin(), candidates.end(), Initial))
            throw std::invalid_argument("ATD candidates must be unique valid arms including S512W6");
        for (unsigned arm : candidates) candidateMask |= uint16_t(1) << arm;
        for (unsigned i = 0; i < bases.size(); ++i) {
            seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
            bases[i] = i * 16 + seed % 16;
        }
        for (auto &s : data) s.reserve(16);
        for (unsigned si = 0; si < meta.size(); ++si)
            meta[si].resize(4 * (H2dvDucb::Sets[si] / 64));
    }

    static uint16_t hash(uint64_t line)
    {
        line ^= line >> 30; line *= 0xbf58476d1ce4e5b9ULL;
        line ^= line >> 27; line *= 0x94d049bb133111ebULL;
        line ^= line >> 31;
        return line & 0x3ff;
    }
    static unsigned reverse(unsigned x)
    {
        unsigned r = 0;
        for (unsigned b = 0; b < 10; ++b) { r = (r << 1) | (x & 1); x >>= 1; }
        return r;
    }
    int index(unsigned logical1024) const
    {
        for (unsigned j = 0; j < bases.size(); ++j)
            if ((logical1024 & 63) == bases[j]) return j * 16 + (logical1024 >> 6);
        return -1;
    }
    unsigned logical(unsigned group) const { return bases[group / 16] + 64 * (group % 16); }
    unsigned physical(unsigned group) const { return reverse(logical(group)); }
    bool causal() const { return fecCycles != 0; }
    void resetCounts()
    {
        dataHits.fill(0);
        metaHits.fill(0);
        rawMetaHits.fill(0);
        fecHits.fill(0);
        dataQueries = metaQueries = 0;
        events.fill(0);
        feedbackEvents.fill(0);
        pendingMask = 0;
        ++feedbackEpoch;
        for (auto &slot : feedbackSlots) slot.reset();
    }
    void award(Counts &counts, uint16_t mask)
    {
        for (unsigned arm : candidates)
            if (mask & (uint16_t(1) << arm)) increment(counts[arm]);
    }
    H2dvAtdFeedbackPtr track(uint16_t mask)
    {
        mask &= candidateMask;
        if (!mask) return {};
        increment(feedbackEvents[ShadowHit]);
        for (auto &slot : feedbackSlots) {
            if (auto active = slot.lock(); active && !active->credited)
                continue;
            auto token = std::make_shared<H2dvAtdFeedback>(
                H2dvAtdFeedback{mask, feedbackEpoch});
            slot = token;
            increment(feedbackEvents[Tracked]);
            return token;
        }
        increment(feedbackEvents[SlotFull]);
        return {};
    }
    void expire(uint64_t now)
    {
        if (pendingMask && now > pendingDeadline) {
            increment(feedbackEvents[Expired]);
            pendingMask = 0;
        }
    }
    void closeFeedback(uint64_t now)
    {
        expire(now);
        if (pendingMask) {
            increment(feedbackEvents[Boundary]);
            pendingMask = 0;
        }
    }
    bool currentFeedback(const H2dvAtdFeedbackPtr &token)
    {
        if (token->epoch == feedbackEpoch) return true;
        increment(feedbackEvents[Stale]);
        return false;
    }
    void resolve(const H2dvAtdFeedbackPtr &token, bool hit, unsigned thread,
                 uint64_t now, uint64_t period)
    {
        if (!currentFeedback(token) || token->resolved) return;
        token->resolved = true;
        increment(feedbackEvents[hit ? RealHit : RealMiss]);
        if (hit) return;
        expire(now);
        if (pendingMask) {
            increment(feedbackEvents[Busy]);
            return;
        }
        pendingMask = token->mask;
        pendingThread = thread;
        pendingStart = now;
        pendingDeadline = now + uint64_t(fecCycles) * period;
        increment(feedbackEvents[Armed]);
    }
    void sent(const H2dvAtdFeedbackPtr &token)
    {
        if (currentFeedback(token)) increment(feedbackEvents[Sent]);
    }
    void useful(const H2dvAtdFeedbackPtr &token)
    {
        if (!currentFeedback(token) || token->credited) return;
        token->credited = true;
        award(metaHits, token->mask);
        increment(feedbackEvents[Useful]);
    }
    bool sampleFec()
    {
        if (fecProbability == 100) return true;
        if (fecProbability == 0) return false;
        // xorshift32 has a nonzero state space. Reject its final 95
        // values so residues1..100 are equally represented.
        constexpr uint32_t limit = UINT32_MAX - UINT32_MAX % 100;
        do {
            fecRandom ^= fecRandom << 13;
            fecRandom ^= fecRandom >> 17;
            fecRandom ^= fecRandom << 5;
        } while (fecRandom > limit);
        return fecRandom % 100 < fecProbability;
    }
    void fecStall(unsigned thread, uint64_t now)
    {
        expire(now);
        if (!pendingMask || thread != pendingThread || now <= pendingStart)
            return;
        increment(feedbackEvents[FecObserved]);
        if (sampleFec()) {
            award(fecHits, pendingMask);
            increment(feedbackEvents[Fec]);
        } else {
            increment(feedbackEvents[FecRejected]);
        }
        // A rejected sample also consumes the whole observation window.
        pendingMask = 0;
    }
    uint32_t score(unsigned arm) const
    {
        const uint64_t n = uint64_t(dataHits.at(arm)) +
            uint64_t(weight) * metaHits.at(arm) +
            uint64_t(fecWeight) * fecHits.at(arm);
        if (n > UINT32_MAX) throw std::overflow_error("ATD window score overflow");
        return n;
    }
    unsigned select(unsigned current) const
    {
        if (!std::binary_search(candidates.begin(), candidates.end(), current))
            throw std::invalid_argument("ATD incumbent is outside allowed candidates");
        // No metadata query evidence: do not switch on data-only preference.
        if (!dataQueries || !metaQueries) return current;
        unsigned best = current;
        for (unsigned a : candidates)
            if (score(a) > score(best)) best = a;
        // best is never worse than current, so subtraction cannot underflow.
        // A tie or a gain exactly equal to the margin keeps the incumbent.
        return score(best) - score(current) > switchMargin ? best : current;
    }
    static void increment(uint32_t &n)
    {
        if (n == UINT32_MAX) throw std::overflow_error("ATD window count overflow");
        ++n;
    }
    // Restore the original L1 demand-miss plus prefetched-line demand-hit
    // reference stream. Both events score pre-touch hits and update LRU.
    void dataAccess(uint64_t line, bool secure, bool prefetchedHit, bool scoring)
    {
        const unsigned p = line & 1023;
        const int g = index(reverse(p));
        if (g < 0) return;
        auto &s = data[g];
        const uint16_t tag = hash(line) | (secure ? 1024 : 0);
        auto it = std::find(s.begin(), s.end(), tag);
        const unsigned depth = it == s.end() ? 0 : it - s.begin() + 1;
        if (!scoring) ++warmData;
        if (scoring) {
            increment(dataQueries);
            increment(events[prefetchedHit ? 1 : 0]);
            if (depth) for (unsigned a = 0; a < H2dvDucb::Arms; ++a) {
                const unsigned sets = H2dvDucb::sets(a), k = H2dvDucb::ways(a) / 6;
                const unsigned available = p % (PhysicalSets / sets) == 0 ? 16 - k : 16;
                if (depth <= available) increment(dataHits[a]);
            }
        }
        if (it != s.end()) s.erase(it);
        s.insert(s.begin(), tag);
        if (s.size() > 16) s.pop_back();
    }

    Group &group(unsigned si, uint64_t line)
    {
        const unsigned sets = H2dvDucb::Sets.at(si);
        const int g = index(line & 1023);
        if (g < 0) throw std::invalid_argument("Unsampled ATD metadata group");
        return meta[si].at((g / 16) * (sets / 64) + ((line % sets) >> 6));
    }
    uint16_t metaAccess(uint64_t line, bool training, bool scoring)
    {
        if (index(line & 1023) < 0) return 0;
        uint16_t mask = 0;
        const auto tag = hash(line);
        const bool maximalHit = group(4, line).membership(tag) != 0;
        if (!training && !scoring) ++warmMeta;
        if (scoring) {
            if (training) {
                increment(events[2]);
                if (!maximalHit) increment(events[3]);
            } else {
                increment(metaQueries);
                if (!maximalHit) increment(events[4]);
            }
        }
        for (unsigned si = 0; si < H2dvDucb::Sets.size(); ++si) {
            auto &g = group(si, line);
            const auto live = g.membership(tag);
            if (!training && scoring)
                for (unsigned wi = 0; wi < 3; ++wi)
                    if (live & (1u << wi)) {
                        const unsigned arm = si * 3 + wi;
                        mask |= uint16_t(1) << arm;
                        increment(causal() ? rawMetaHits[arm] : metaHits[arm]);
                    }
            g.access(tag, training);
        }
        return mask;
    }
    void validateMasks() const
    {
        for (const auto &bank : meta) for (const auto &g : bank) g.validate();
    }
};
}
#endif
