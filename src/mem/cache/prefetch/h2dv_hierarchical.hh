/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_HIERARCHICAL_HH__
#define __MEM_CACHE_PREFETCH_H2DV_HIERARCHICAL_HH__

#include <cstdint>
#include "mem/cache/prefetch/h2dv_ducb.hh"

namespace gem5::prefetch
{

/** One online calibration, two masked UCB searches, then a fixed winner.
 * Reuses the existing DUCB table; no additional per-arm history or payload. */
class H2dvHierarchical
{
  public:
    enum Stage { Calibration = 0, Sets = 1, Ways = 2, Locked = 3 };
    static constexpr unsigned Anchor = 7; // S256W12
    const unsigned calibrationBudget, setsBudget, waysBudget;
    Stage stage = Calibration;
    unsigned epochs = 0, selectedSet = 0, lockedArm = Anchor;
    uint64_t learningUpdates = 0;
    std::vector<unsigned> active{1, 4, 7, 10, 13};

    H2dvHierarchical(unsigned calibration, unsigned sets, unsigned ways)
      : calibrationBudget(calibration), setsBudget(sets), waysBudget(ways)
    {
        if (!calibration || sets < 5 || ways < 3)
            throw std::invalid_argument("H2DV hierarchy needs calibration>0, sets>=5, ways>=3");
    }

    bool ready() const { return stage != Calibration; }
    unsigned best(const H2dvDucb &d) const
    {
        return stage == Calibration ? Anchor :
               stage == Locked ? lockedArm : d.best(active);
    }

    unsigned observe(H2dvDucb &d, unsigned arm, double reward)
    {
        if (stage == Locked) return lockedArm;
        if (stage == Calibration) {
            if (arm != Anchor) throw std::logic_error("H2DV calibration must use S256W12");
            if (++epochs == calibrationBudget) { stage = Sets; epochs = 0; }
            return stage == Calibration ? Anchor : d.select(active);
        }
        if (std::find(active.begin(), active.end(), arm) == active.end())
            throw std::logic_error("H2DV observed an inactive arm");
        d.update(arm, reward);
        ++epochs;
        ++learningUpdates;
        if (stage == Sets && epochs == setsBudget) {
            const auto winner = d.best(active);
            selectedSet = H2dvDucb::sets(winner);
            const auto first = winner / 3 * 3;
            active = {first, first + 1, first + 2};
            d.reset(); // Fresh way-stage estimates, including W12.
            stage = Ways;
            epochs = 0;
        } else if (stage == Ways && epochs == waysBudget) {
            lockedArm = d.best(active);
            stage = Locked;
            epochs = 0;
            return lockedArm;
        }
        return d.select(active);
    }
};
} // namespace gem5::prefetch
#endif
