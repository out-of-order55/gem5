/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_HIERARCHICAL_HH__
#define __MEM_CACHE_PREFETCH_H2DV_HIERARCHICAL_HH__

#include <cstdint>
#include "mem/cache/prefetch/h2dv_ducb.hh"

namespace gem5::prefetch
{

/** Online calibration and two masked UCB searches; optionally repeat or refine.
 * Reuses DUCB history; local refinement adds at most five fresh reward slots. */
class H2dvHierarchical
{
  public:
    enum Stage { Calibration = 0, Sets = 1, Ways = 2, Locked = 3, LocalRefine = 4 };
    static constexpr unsigned Anchor = 7; // S256W12
    const unsigned calibrationBudget, setsBudget, waysBudget;
    const bool continuous;
    const uint64_t softResetEpochs;
    uint64_t completedRounds = 0;
    uint64_t completedRefinements = 0;
    Stage stage = Calibration;
    uint64_t epochs = 0;
    unsigned selectedSet = 0, lockedArm = Anchor;
    uint64_t learningUpdates = 0;
    std::vector<unsigned> active{1, 4, 7, 10, 13};
    // Opt-in local sweep only: at most five fresh rewards, no second Q table.
    std::vector<double> localRewards;

    H2dvHierarchical(unsigned calibration, unsigned sets, unsigned ways,
                     bool repeat = false, uint64_t softReset = 0)
      : calibrationBudget(calibration), setsBudget(sets), waysBudget(ways),
        continuous(repeat), softResetEpochs(softReset)
    {
        if (!calibration || sets < 5 || ways < 3)
            throw std::invalid_argument("H2DV hierarchy needs calibration>0, sets>=5, ways>=3");
        if (continuous && softResetEpochs)
            throw std::invalid_argument("H2DV local refinement requires a stable locked stage");
    }

    bool ready() const { return stage != Calibration; }
    unsigned best(const H2dvDucb &d) const
    {
        return stage == Calibration ? Anchor :
               (stage == Locked || stage == LocalRefine) ? lockedArm : d.best(active);
    }

    unsigned observe(H2dvDucb &d, unsigned arm, double reward)
    {
        if (stage == Locked) {
            if (!softResetEpochs) return lockedArm;
            if (arm != lockedArm) throw std::logic_error("H2DV stable arm changed");
            d.update(arm, reward);
            ++learningUpdates;
            if (++epochs < softResetEpochs) return lockedArm;
            // Re-measure the incumbent first, then its Manhattan neighbours
            // in the actual sets/ways grid; never wrap the flattened index.
            active = {lockedArm};
            const unsigned s = lockedArm / 3, w = lockedArm % 3;
            if (s) active.push_back(lockedArm - 3);
            if (s + 1 < H2dvDucb::Sets.size()) active.push_back(lockedArm + 3);
            if (w) active.push_back(lockedArm - 1);
            if (w + 1 < H2dvDucb::Ways.size()) active.push_back(lockedArm + 1);
            localRewards.assign(active.size(), 0);
            stage = LocalRefine;
            epochs = 0;
            return lockedArm;
        }
        if (stage == LocalRefine) {
            if (epochs >= active.size() || arm != active[epochs])
                throw std::logic_error("H2DV local sweep order changed");
            d.update(arm, reward);
            ++learningUpdates;
            localRewards[epochs++] = reward;
            if (epochs < active.size()) return active[epochs];
            unsigned winner = 0;
            for (unsigned i = 1; i < active.size(); ++i)
                if (localRewards[i] > localRewards[winner]) winner = i;
            lockedArm = active[winner];
            selectedSet = H2dvDucb::sets(lockedArm);
            ++completedRefinements;
            stage = Locked;
            epochs = 0;
            return lockedArm;
        }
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
            if (!softResetEpochs) d.reset(); // Legacy behaviour is unchanged.
            stage = Ways;
            epochs = 0;
        } else if (stage == Ways && epochs == waysBudget) {
            lockedArm = d.best(active);
            ++completedRounds;
            epochs = 0;
            if (!continuous) { stage = Locked; return lockedArm; }
            // Each round uses fresh estimates and a new online reference.
            d.reset();
            active = {1, 4, 7, 10, 13};
            selectedSet = 0;
            stage = Calibration;
            return Anchor;
        }
        return d.select(active);
    }
};
} // namespace gem5::prefetch
#endif
