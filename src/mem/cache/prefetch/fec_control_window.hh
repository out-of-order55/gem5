/* Observation-only dynamic cache-line windows. No predictor state changes. */
#ifndef __MEM_CACHE_PREFETCH_FEC_CONTROL_WINDOW_HH__
#define __MEM_CACHE_PREFETCH_FEC_CONTROL_WINDOW_HH__

#include <algorithm>
#include <cstdint>
#include <unordered_map>
#include <vector>

namespace gem5::prefetch
{

// Zero means no anchor; 33 means beyond the recorded 32-line window.
struct FecWindowPosition
{
    uint64_t visit = 0;
    uint64_t globalId = 0, localId = 0;
    unsigned globalPosition = 0, localPosition = 0;
    unsigned globalKind = 0; // 1 call, 2 return
    unsigned globalPrediction = 0, localPrediction = 0;
    bool associationKnown = true;
};

class FecControlWindow
{
  public:
    static constexpr unsigned MaxPosition = 32;
    struct Anchor {
        uint64_t id = 0;
        unsigned kind = 0, prediction = 0, lines = 0;
    };
    Anchor global, local;
    uint64_t nextVisit = 0;
    uint64_t lastVirtual = UINT64_MAX, lastPhysical = UINT64_MAX;
    bool newTarget = false;
    bool pathKnown = false, haveExpectedPC = false;
    uint64_t expectedPC = 0;

    bool contiguous(uint64_t macro_pc) const
    {
        return !haveExpectedPC || macro_pc == expectedPC;
    }
    void expect(uint64_t next_macro_pc)
    {
        expectedPC = next_macro_pc;
        haveExpectedPC = true;
    }

    // Called for a fetched byte-line segment accepted onto the correct path.
    // Instruction counts and branch commit timestamps never enter distances.
    bool visit(uint64_t vline, uint64_t pline, FecWindowPosition &position)
    {
        const bool fresh = newTarget || vline != lastVirtual ||
                           pline != lastPhysical;
        if (fresh) {
            ++nextVisit;
            if (global.id)
                global.lines = std::min(global.lines + 1, MaxPosition + 1);
            if (local.id)
                local.lines = std::min(local.lines + 1, MaxPosition + 1);
            lastVirtual = vline;
            lastPhysical = pline;
            newTarget = false;
        }
        position = {nextVisit, global.id, local.id, global.lines, local.lines,
                    global.kind, global.prediction, local.prediction, pathKnown};
        return fresh;
    }

    void control(uint64_t id, unsigned kind, unsigned prediction)
    {
        if (kind == 1 || kind == 2) {
            global = {id, kind, prediction, 0};
            local = {};
        } else {
            local = {id, kind, prediction, 0};
        }
        newTarget = true;
        pathKnown = true;
    }

    void discontinuity()
    {
        global = {};
        local = {};
        lastVirtual = lastPhysical = UINT64_MAX;
        newTarget = false;
        pathKnown = false;
        haveExpectedPC = false;
    }
};

// Exact distinct-line reuse distance for actual L1-I demand requests. The
// Fenwick tree retains only the latest occurrence of each physical line.
class FecReuseDistance
{
    uint64_t ordinal = 0;
    std::vector<uint32_t> tree = std::vector<uint32_t>(1024, 0);
    std::unordered_map<uint64_t, uint64_t> last;
    void add(uint64_t index, int delta)
    {
        for (; index < tree.size(); index += index & -index)
            tree[index] += delta;
    }
    uint64_t sum(uint64_t index) const
    {
        uint64_t value = 0;
        for (; index; index -= index & -index)
            value += tree[index];
        return value;
    }
  public:
    int64_t access(uint64_t line)
    {
        if (++ordinal >= tree.size()) {
            tree.assign(tree.size() * 2, 0);
            for (const auto &[address, previous] : last)
                add(previous, 1);
        }
        auto previous = last.find(line);
        const int64_t distance = previous == last.end() ? -1 :
            static_cast<int64_t>(last.size() - sum(previous->second));
        if (previous != last.end())
            add(previous->second, -1);
        last[line] = ordinal;
        add(ordinal, 1);
        return distance;
    }
};

} // namespace gem5::prefetch
#endif
