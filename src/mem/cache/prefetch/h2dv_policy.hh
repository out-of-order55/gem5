/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_POLICY_HH__
#define __MEM_CACHE_PREFETCH_H2DV_POLICY_HH__

#include <cstdint>
#include "mem/cache/prefetch/h2dv_ducb.hh"

namespace gem5::prefetch
{

/** Candidate scheduling only. Reference windows are not candidate choices. */
class H2dvPolicy
{
  public:
    static constexpr unsigned Anchor = 7; // S256W12
    enum Reason { Invalid, Initialization, Ucb, Retest, Reference };
    enum Role { Direct, AnchorWindow, Candidate };
    struct Choice { unsigned arm; Reason reason; };
    const bool nearby, retest;
    const unsigned interval;
    std::vector<uint64_t> lastSample;
    uint64_t observations = 0, postInitializationChoices = 0;

    H2dvPolicy(const std::string &mode, unsigned every, unsigned arms)
      : nearby(mode == "nearby" || mode == "combined"),
        retest(mode == "retest" || mode == "combined"), interval(every),
        lastSample(arms)
    {
        if ((mode != "retest" && mode != "nearby" && mode != "combined") ||
            !every || arms <= Anchor)
            throw std::invalid_argument("Invalid H2DV policy");
    }

    void observed(unsigned arm) { lastSample.at(arm) = ++observations; }

    Choice choose(const H2dvDucb &d)
    {
        for (unsigned i = 0; i < d.arms; ++i)
            if ((!nearby || i != Anchor) && !d.samples[i])
                return {i, Initialization};
        if (retest && ++postInitializationChoices % interval == 0) {
            unsigned oldest = d.arms;
            for (unsigned i = 0; i < d.arms; ++i)
                if ((!nearby || i != Anchor) &&
                    (oldest == d.arms || lastSample[i] < lastSample[oldest]))
                    oldest = i;
            return {oldest, Retest};
        }
        double total = 0, score = -std::numeric_limits<double>::infinity();
        unsigned best = d.arms;
        for (auto n : d.count) total += n;
        for (unsigned i = 0; i < d.arms; ++i) {
            if (nearby && i == Anchor) continue;
            const double value = d.mean[i] + d.exploration * std::sqrt(
                std::log(std::max(1.0, total)) / std::max(1e-12, d.count[i]));
            if (value > score) { score = value; best = i; }
        }
        return {best, Ucb};
    }

    // Arithmetic bracketing deliberately avoids claiming exact phase matching.
    static double referenceIpc(double left, double right)
    {
        if (!std::isfinite(left) || !std::isfinite(right) || left < 0 || right < 0 ||
            !(left + right > 0))
            throw std::invalid_argument("Invalid H2DV nearby reference IPC");
        return (left + right) / 2;
    }
};

} // namespace gem5::prefetch
#endif
