/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_ATD_HH__
#define __MEM_CACHE_PREFETCH_H2DV_ATD_HH__

#include <algorithm>
#include <array>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <vector>

#include "mem/cache/prefetch/h2dv_ducb.hh"

namespace gem5::prefetch
{

/** Functional sampled LRU model, independent of the real metadata NRU.
 * Only tags/recency are stored; no targets, timing or counterfactual requests.
 * The shared short-tag merge is an approximation when tags alias across sets.
 */
class H2dvAtd
{
  public:
    static constexpr unsigned Samples = 64, PhysicalSets = 1024;
    static constexpr unsigned Initial = 9; // S512W6
    struct Entry { uint16_t tag; uint32_t time; };
    using Counts = std::array<uint32_t, H2dvDucb::Arms>;
    // Host diagnostics split the score into two counters for closure. A
    // score-only hardware bank needs one uint32 per candidate; split counters
    // would instead need 120B for 15 candidates, excluding query counters.
    Counts dataHits{}, metaHits{};
    uint32_t dataQueries = 0, metaQueries = 0;
    // Current scored interval: L1 misses, useful hits, accepted training,
    // training allocations, prediction misses without local tag allocation.
    std::array<uint32_t, 5> events{};
    uint64_t warmData = 0, warmMeta = 0;
    const unsigned weight;
    std::array<unsigned, 4> bases{};
    std::array<std::vector<uint16_t>, Samples> data;
    std::array<std::vector<Entry>, Samples> meta;

    explicit H2dvAtd(unsigned w, uint32_t seed = 1) : weight(w)
    {
        if ((w != 1 && w != 4 && w != 8) || !seed)
            throw std::invalid_argument("ATD needs weight 1/4/8 and nonzero seed");
        for (unsigned i = 0; i < bases.size(); ++i) {
            seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
            bases[i] = i * 16 + seed % 16;
        }
        for (auto &s : data) s.reserve(16);
        for (auto &s : meta) s.reserve(18);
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
    void resetCounts() { dataHits.fill(0); metaHits.fill(0); dataQueries = metaQueries = 0; events.fill(0); }
    uint32_t score(unsigned arm) const
    {
        const uint64_t n = uint64_t(dataHits.at(arm)) + uint64_t(weight) * metaHits.at(arm);
        if (n > UINT32_MAX) throw std::overflow_error("ATD window score overflow");
        return n;
    }
    unsigned select(unsigned current) const
    {
        // No metadata query evidence: do not switch on data-only preference.
        if (!dataQueries || !metaQueries) return current;
        unsigned best = current;
        for (unsigned a = 0; a < H2dvDucb::Arms; ++a)
            if (score(a) > score(best)) best = a;
        return best;
    }
    static void increment(uint32_t &n)
    {
        if (n == UINT32_MAX) throw std::overflow_error("ATD window count overflow");
        ++n;
    }
    // Exactly one L1 demand miss or demand hit on a prefetched line.
    // No L2 callback, prefetch packet, fill or eviction feeds this stack.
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

    // Rank after folding maximal sets. Equal 10-bit tags collapse to their
    // newest occurrence in this view. Never store a source-key directory.
    unsigned rank(unsigned sets, unsigned set, uint16_t tag) const
    {
        uint32_t target = 0;
        for (unsigned g = 0; g < Samples; ++g)
            if (logical(g) % sets == set)
                for (const auto &e : meta[g]) if (e.tag == tag) target = std::max(target, e.time);
        if (!target) return 0;
        std::array<uint16_t, 18> newer{};
        unsigned count = 0;
        for (unsigned g = 0; g < Samples; ++g) {
            if (logical(g) % sets != set) continue;
            for (const auto &e : meta[g]) {
                if (e.time <= target || std::find(newer.begin(), newer.begin() + count, e.tag) != newer.begin() + count)
                    continue;
                newer[count++] = e.tag;
                if (count == 18) return 19;
            }
        }
        return count + 1;
    }
    void metaAccess(uint64_t line, bool training, bool scoring)
    {
        const int g = index(line & 1023);
        if (g < 0) return;
        const auto tag = hash(line);
        if (!training && !scoring) ++warmMeta;
        if (!training && scoring) {
            increment(metaQueries);
            for (unsigned si = 0; si < H2dvDucb::Sets.size(); ++si) {
                const unsigned sets = H2dvDucb::Sets[si];
                const unsigned depth = rank(sets, line % sets, tag);
                if (depth) for (unsigned wi = 0; wi < 3; ++wi)
                    if (depth <= H2dvDucb::Ways[wi]) increment(metaHits[si * 3 + wi]);
            }
        }
        auto &s = meta[g];
        const auto it = std::find_if(s.begin(), s.end(), [tag](const auto &e) { return e.tag == tag; });
        if (training && scoring) increment(events[2]);
        if (it == s.end()) {
            if (!training) {
                if (scoring) increment(events[4]);
                return; // Prediction miss never allocates a shared tag.
            }
            if (scoring) increment(events[3]);
        }
        if (clock == UINT32_MAX) rebase();
        if (it != s.end()) s.erase(it);
        s.insert(s.begin(), {tag, ++clock});
        if (s.size() > 18) s.pop_back();
    }
    void rebase()
    {
        std::vector<Entry *> entries;
        for (auto &s : meta) for (auto &e : s) entries.push_back(&e);
        std::sort(entries.begin(), entries.end(), [](const auto *a, const auto *b) { return a->time < b->time; });
        clock = 0;
        for (auto *e : entries) e->time = ++clock;
    }
  private:
    uint32_t clock = 0;
};
}
#endif
