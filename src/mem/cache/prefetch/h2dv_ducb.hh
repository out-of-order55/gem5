/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_DUCB_HH__
#define __MEM_CACHE_PREFETCH_H2DV_DUCB_HH__

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <vector>
#include <string>

namespace gem5::prefetch
{

/** Single-state discounted UCB. No state beyond the two per-arm tables. */
class H2dvDucb
{
  public:
    static constexpr std::array<unsigned, 5> Sets{64, 128, 256, 512, 1024};
    static constexpr std::array<unsigned, 3> Ways{6, 12, 18};
    static constexpr unsigned Arms = Sets.size() * Ways.size();
    // Initialization traversal only; arm numbering and UCB tie order stay fixed.
    static constexpr std::array<unsigned, Arms> MaxSnakeOrder{
        14, 13, 12, 9, 10, 11, 8, 7, 6, 3, 4, 5, 2, 1, 0};
    static constexpr std::array<unsigned, 4> FourTierOrder{13, 12, 9, 4};
    static constexpr std::array<unsigned, 4> FourTierPerformanceOrder{13, 9, 4, 12};
    const unsigned arms;
    std::vector<double> count, mean;
    std::vector<unsigned long long> samples;
    static unsigned sets(unsigned arm) { return arm == Arms ? 0 : Sets.at(arm / Ways.size()); }
    static unsigned ways(unsigned arm) { return arm == Arms ? 0 : Ways.at(arm % Ways.size()); }
    static std::string label(unsigned arm)
    { return arm == Arms ? "L1-only" : "S" + std::to_string(sets(arm)) + "W" + std::to_string(ways(arm)); }
    const double gamma, exploration;
    const bool maxSnake;
    const bool fourTiers;
    const bool performanceOrder;

    H2dvDucb(double discount, double c, bool includeL1Only = false,
             bool maxSnakeStart = false, bool fourTierStart = false,
             bool fourTierPerformance = false)
      : arms(Arms + includeL1Only), count(arms), mean(arms), samples(arms),
        gamma(discount), exploration(c), maxSnake(maxSnakeStart), fourTiers(fourTierStart),
        performanceOrder(fourTierPerformance)
    {
        if (!(gamma > 0 && gamma < 1) || !std::isfinite(c) || c < 0)
            throw std::invalid_argument("Invalid H2DV DUCB parameters");
        if (maxSnake && includeL1Only)
            throw std::invalid_argument("Max-snake initialization requires the 15 geometry arms");
        if (fourTiers && (includeL1Only || maxSnake))
            throw std::invalid_argument("Four-tier initialization excludes other action modes");
        if (performanceOrder && !fourTiers)
            throw std::invalid_argument("Four-tier performance order requires four enabled tiers");
    }

    bool enabled(unsigned arm) const
    {
        return !fourTiers || std::find(FourTierOrder.begin(), FourTierOrder.end(), arm) != FourTierOrder.end();
    }

    void update(unsigned arm, double reward)
    {
        if (arm >= arms || !enabled(arm) || !std::isfinite(reward) || reward < -1 || reward > 1)
            throw std::invalid_argument("Invalid H2DV DUCB observation");
        // Discount exactly once per completed, valid observation. An
        // unselected arm's reward sum and count decay equally: mean is fixed.
        for (auto &n : count) n *= gamma;
        count[arm] += 1;
        mean[arm] += (reward - mean[arm]) / count[arm];
        ++samples[arm];
    }

    unsigned select() const
    {
        if (fourTiers)
            for (auto i : performanceOrder ? FourTierPerformanceOrder : FourTierOrder)
                if (!samples[i]) return i;
        for (unsigned rank = 0; rank < arms; ++rank) {
            const unsigned i = maxSnake ? MaxSnakeOrder[rank] : rank;
            if (enabled(i) && !samples[i]) return i;
        }
        double total = 0;
        for (auto n : count) total += n;
        unsigned best = 0;
        double score = -std::numeric_limits<double>::infinity();
        for (unsigned i = 0; i < arms; ++i) {
            if (!enabled(i)) continue;
            const double p = mean[i] + exploration * std::sqrt(
                std::log(std::max(1.0, total)) / std::max(1e-12, count[i]));
            if (p > score) { score = p; best = i; }
        }
        return best;
    }

    /** Report by learned mean, not by exploration-inflated UCB score. */
    unsigned best() const
    {
        unsigned result = 0;
        double score = -std::numeric_limits<double>::infinity();
        for (unsigned i = 0; i < arms; ++i)
            if (enabled(i) && samples[i] && mean[i] > score) {
                result = i; score = mean[i];
            }
        return result;
    }

    unsigned select(const std::vector<unsigned> &active) const
    {
        if (active.empty()) throw std::invalid_argument("Empty H2DV active set");
        for (auto i : active)
            if (!samples.at(i)) return i;
        double total = 0, score = -std::numeric_limits<double>::infinity();
        unsigned result = active.front();
        for (auto i : active) total += count.at(i);
        for (auto i : active) {
            const double value = mean.at(i) + exploration * std::sqrt(
                std::log(std::max(1.0, total)) / std::max(1e-12, count.at(i)));
            if (value > score) { score = value; result = i; }
        }
        return result;
    }

    unsigned best(const std::vector<unsigned> &active) const
    {
        unsigned result = active.at(0);
        double score = -std::numeric_limits<double>::infinity();
        for (auto i : active)
            if (samples.at(i) && mean.at(i) > score) {
                score = mean[i]; result = i;
            }
        return result;
    }

    void reset()
    {
        std::fill(count.begin(), count.end(), 0);
        std::fill(mean.begin(), mean.end(), 0);
        std::fill(samples.begin(), samples.end(), 0);
    }

    static double clip(double x) { return std::clamp(x, -1.0, 1.0); }

    static double ipcReward(double ipc, double referenceIpc,
                            const std::array<double, 4> &value,
                            const std::array<double, 4> &reference,
                            double penalty)
    {
        if (!std::isfinite(ipc) || ipc < 0 || !std::isfinite(referenceIpc) ||
            referenceIpc <= 0 || !std::isfinite(penalty) || penalty < 0)
            throw std::invalid_argument("Invalid H2DV IPC reward parameters");
        const bool violation = value[2] > reference[2] * 1.05 ||
                               value[3] > reference[3] * 1.05;
        // Penalize either or both links once. No bandwidth saving bonus.
        return clip(ipc / referenceIpc - 1 - (violation ? penalty : 0));
    }

    static bool validWeights(const std::array<double, 4> &weights)
    {
        double sum = 0;
        for (auto w : weights) {
            if (!std::isfinite(w) || w < 0) return false;
            sum += w;
        }
        return std::abs(sum - 1) <= 1e-9;
    }

    static double reward(const std::array<double, 4> &value,
                         const std::array<double, 4> &reference,
                         const std::array<double, 2> &scale,
                         bool bandwidthPenalty = true,
                         const std::array<double, 4> &weights = {.35, .25, .20, .20})
    {
        // Zero reference bandwidth allows only zero bandwidth. Do not turn
        // epsilon into an arbitrary bandwidth allowance.
        if (bandwidthPenalty && (value[2] > reference[2] * 1.05 ||
                                 value[3] > reference[3] * 1.05))
            return -1;
        const auto bw = [&](unsigned j) {
            return reference[j] > 0 ? clip(1 - value[j] / reference[j]) : 0;
        };
        return clip(weights[0] * clip((reference[0] - value[0]) / scale[0]) +
                    weights[1] * clip((reference[1] - value[1]) / scale[1]) +
                    weights[2] * bw(2) + weights[3] * bw(3));
    }
};

} // namespace gem5::prefetch
#endif
