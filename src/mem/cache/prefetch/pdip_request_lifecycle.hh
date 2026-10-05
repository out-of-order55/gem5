/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_PDIP_REQUEST_LIFECYCLE_HH__
#define __MEM_CACHE_PREFETCH_PDIP_REQUEST_LIFECYCLE_HH__

#include <cassert>
#include <cstdint>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace gem5::prefetch
{

// Identity is a retained Request pointer, not a line address. Info retains the
// RequestPtr so allocator reuse cannot alias a still-live lifecycle.
template<class Info>
class PdipRequestLifecycle
{
  public:
    enum class State { Queued, Inflight, Resident, Used };
    enum class Outcome { Timely, Late, Unused, Invalidated, NoAllocation };
    struct Entry {
        uint64_t line;
        Info info;
        State state = State::Queued;
        bool measured = true;
        bool demandSeen = false;
    };
    struct Event { Info info; Outcome outcome; bool measured; };
    struct Counters {
        uint64_t issued = 0, accepted = 0, dropped = 0, fills = 0;
        uint64_t timely = 0, late = 0, unused = 0;
        uint64_t invalidated = 0, noAllocation = 0;
        uint64_t inflight = 0, resident = 0;
    };
    std::unordered_map<uintptr_t, Entry> entries;
    std::unordered_map<uint64_t, std::unordered_set<uintptr_t>> byLine;
    Counters counters;

    void queue(uintptr_t id, uint64_t line, const Info &info) {
        const bool inserted = entries.emplace(id, Entry{line, info}).second;
        assert(inserted);
        (void)inserted;
        byLine[line].insert(id);
        ++counters.issued;
    }
    bool accept(uintptr_t id) {
        auto it = entries.find(id);
        if (it == entries.end()) return false;
        assert(it->second.state == State::Queued);
        it->second.state = State::Inflight;
        if (it->second.measured) ++counters.accepted;
        return true;
    }
    bool drop(uintptr_t id) {
        auto it = entries.find(id);
        if (it == entries.end()) return false;
        assert(it->second.state == State::Queued);
        if (it->second.measured) ++counters.dropped;
        erase(id);
        return true;
    }
    std::vector<Event> demand(uint64_t line, bool miss) {
        std::vector<Event> events;
        auto found = byLine.find(line);
        if (found == byLine.end()) return events;
        for (const auto id : found->second) {
            auto &entry = entries.at(id);
            if (entry.state == State::Inflight && miss)
                entry.demandSeen = true;
            if (entry.state == State::Resident && !miss) {
                entry.state = State::Used;
                if (entry.measured) ++counters.timely;
                events.push_back({entry.info, Outcome::Timely, entry.measured});
            }
        }
        return events;
    }
    std::vector<Event> fill(uintptr_t id, bool demand, bool resident) {
        auto it = entries.find(id);
        if (it == entries.end()) return {};
        auto &entry = it->second;
        assert(entry.state == State::Inflight);
        if (entry.measured) ++counters.fills;
        std::vector<Event> events;
        if (demand) {
            entry.state = State::Used;
            if (entry.measured) ++counters.late;
            events.push_back({entry.info, Outcome::Late, entry.measured});
        } else {
            entry.state = State::Resident;
        }
        if (!resident) {
            if (!demand) {
                if (entry.measured) ++counters.noAllocation;
                events.push_back({entry.info, Outcome::NoAllocation, entry.measured});
            }
            erase(id);
        }
        return events;
    }
    std::vector<Event> remove(uint64_t line, bool eviction) {
        std::vector<Event> events;
        auto found = byLine.find(line);
        if (found == byLine.end()) return events;
        const auto ids = found->second;
        for (const auto id : ids) {
            const auto &entry = entries.at(id);
            if (entry.state == State::Queued || entry.state == State::Inflight)
                continue;
            if (entry.state == State::Resident) {
                const auto outcome = eviction ? Outcome::Unused : Outcome::Invalidated;
                if (entry.measured) {
                    if (eviction) ++counters.unused;
                    else ++counters.invalidated;
                }
                events.push_back({entry.info, outcome, entry.measured});
            }
            erase(id);
        }
        return events;
    }
    void reset() {
        counters = {};
        for (auto &[id, entry] : entries) entry.measured = false;
    }
    Counters snapshot() const {
        auto result = counters;
        for (const auto &[id, entry] : entries) {
            if (!entry.measured) continue;
            if (entry.state == State::Inflight) ++result.inflight;
            if (entry.state == State::Resident) ++result.resident;
        }
        return result;
    }
  private:
    void erase(uintptr_t id) {
        const auto line = entries.at(id).line;
        entries.erase(id);
        auto found = byLine.find(line);
        found->second.erase(id);
        if (found->second.empty()) byLine.erase(found);
    }
};
}
#endif
