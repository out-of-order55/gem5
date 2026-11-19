/* Standalone semantic tests: g++ -std=c++17 -Isrc <this file> -o /tmp/h2dv-test */
#include <cassert>
#include <cmath>
#include <iostream>
#include "mem/cache/prefetch/h2dv_ducb.hh"
#include "mem/cache/prefetch/h2dv_policy.hh"

using gem5::prefetch::H2dvDucb;
using gem5::prefetch::H2dvPolicy;

int main()
{
    // Preserve arm identity; only the first visit order changes. Once all
    // arms are observed, identical histories must choose identical UCB arms.
    H2dvDucb snake(.99, .01, false, true), ascending(.99, .01);
    const unsigned order[] = {14, 13, 12, 9, 10, 11, 8, 7, 6, 3, 4, 5, 2, 1, 0};
    for (auto arm : order) {
        assert(snake.select() == arm && snake.select() == arm);
        const double reward = .01 * arm;
        snake.update(arm, reward);
        ascending.update(arm, reward);
    }
    for (unsigned t = 0; t < 100; ++t) {
        assert(snake.select() == ascending.select());
        assert(snake.best() == ascending.best());
        const unsigned arm = snake.select();
        const double reward = t % 2 ? -.1 : .2;
        snake.update(arm, reward);
        ascending.update(arm, reward);
    }
    snake.reset();
    assert(snake.select() == 14);
    bool snakeRejected = false;
    try { H2dvDucb bad(.99, .01, true, true); }
    catch (const std::invalid_argument &) { snakeRejected = true; }
    assert(snakeRejected);
    H2dvDucb four(.99, .01, false, false, true);
    const unsigned tiers[] = {13, 12, 9, 4};
    for (auto arm : tiers) {
        assert(four.select() == arm);
        four.update(arm, arm == 9 ? .2 : -.1);
    }
    assert(four.best() == 9);
    for (unsigned t = 0; t < 1000; ++t) {
        const auto arm = four.select();
        assert(four.enabled(arm));
        four.update(arm, arm == 12 ? .3 : -.1);
        assert(four.enabled(four.best()));
    }
    assert(four.best() == 12);
    for (unsigned i = 0; i < four.arms; ++i)
        if (!four.enabled(i)) assert(!four.samples[i] && !four.count[i] && !four.mean[i]);
    bool inactiveRejected = false;
    try { four.update(14, .1); }
    catch (const std::invalid_argument &) { inactiveRejected = true; }
    assert(inactiveRejected);
    four.reset();
    assert(four.select() == 13);
    H2dvDucb performance(.99, .01, false, false, true, true);
    const unsigned performanceTiers[] = {13, 9, 4, 12};
    for (auto arm : performanceTiers) {
        assert(performance.select() == arm);
        performance.update(arm, arm == 9 ? .2 : -.1);
        four.update(arm, arm == 9 ? .2 : -.1);
    }
    for (unsigned t = 0; t < 100; ++t) {
        assert(performance.select() == four.select());
        assert(performance.best() == four.best());
        const auto arm = performance.select();
        performance.update(arm, .01 * (t % 7));
        four.update(arm, .01 * (t % 7));
    }
    performance.reset();
    assert(performance.select() == 13);
    for (const auto *mode : {"retest", "nearby", "combined"}) {
        H2dvDucb d(.995, .01, true);
        H2dvPolicy policy(mode, 4, d.arms);
        if (policy.nearby) d.update(H2dvPolicy::Anchor, 0);
        for (unsigned i = 0; i < d.arms; ++i) {
            if (policy.nearby && i == H2dvPolicy::Anchor) continue;
            const auto choice = policy.choose(d);
            assert(choice.arm == i && choice.reason == H2dvPolicy::Initialization);
            d.update(i, i == 0 ? .8 : -.9); policy.observed(i);
        }
        std::vector<unsigned> visits(d.arms);
        for (unsigned t = 0; t < 128; ++t) {
            const auto choice = policy.choose(d);
            assert(!policy.nearby || choice.arm != H2dvPolicy::Anchor);
            assert((choice.reason == H2dvPolicy::Retest) ==
                   (policy.retest && (t + 1) % 4 == 0));
            if (choice.reason == H2dvPolicy::Retest)
                for (unsigned i = 0; i < d.arms; ++i)
                    if (!policy.nearby || i != H2dvPolicy::Anchor)
                        assert(policy.lastSample[choice.arm] <= policy.lastSample[i]);
            ++visits[choice.arm];
            d.update(choice.arm, choice.arm == 0 ? .8 : -.9);
            policy.observed(choice.arm);
        }
        if (policy.retest)
            for (unsigned i = 0; i < d.arms; ++i)
                if (!policy.nearby || i != H2dvPolicy::Anchor) assert(visits[i] > 0);
    }
    const std::array<double, 4> nearbyBw{0, 0, 100, 100};
    assert(std::abs(H2dvDucb::ipcReward(1.6,
        H2dvPolicy::referenceIpc(1.5, 1.55), nearbyBw, nearbyBw, .05) -
        (1.6 / 1.525 - 1)) < 1e-12);
    // Default action numbering is unchanged; opt-in appends exactly one arm.
    H2dvDucb legacy(.99, 0), extended(.99, 0, true);
    assert(legacy.arms == 15 && extended.arms == 16);
    for (unsigned i = 0; i < extended.arms; ++i) {
        assert(extended.select() == i);
        extended.update(i, i == 15 ? .5 : -.5);
    }
    assert(extended.select() == 15 && extended.best() == 15);
    assert(H2dvDucb::sets(15) == 0 && H2dvDucb::ways(15) == 0);
    assert(H2dvDucb::label(15) == "L1-only");
    bool rejected = false;
    try { legacy.update(15, 0); } catch (const std::invalid_argument &) { rejected = true; }
    assert(rejected);
    // Independent history oracle: every reward has gamma^(age) weight,
    // including time spent executing other arms.
    H2dvDucb learner(.9, .05);
    const unsigned arm[] = {0, 1, 0, 2, 1, 0};
    const double reward[] = {.4, -.2, .8, -1, .6, -.5};
    for (unsigned t = 0; t < 6; ++t) {
        learner.update(arm[t], reward[t]);
        for (unsigned i = 0; i < 3; ++i) {
            double n = 0, sum = 0;
            for (unsigned j = 0; j <= t; ++j)
                if (arm[j] == i) {
                    const double weight = std::pow(.9, t - j);
                    n += weight; sum += weight * reward[j];
                }
            assert(std::abs(learner.count[i] - n) < 1e-12);
            if (n) assert(std::abs(learner.mean[i] - sum / n) < 1e-12);
        }
    }
    const std::array<double, 4> ref{10, 20, 100, 50};
    const std::array<double, 2> scale{10, 20};
    assert(H2dvDucb::reward(ref, ref, scale) == 0);
    assert(std::abs(H2dvDucb::reward({5, 10, 90, 45}, ref, scale) - .34) < 1e-12);
    assert(H2dvDucb::reward({0, 0, 105.001, 0}, ref, scale) == -1);
    // Disabling the hard constraint retains the four original weighted terms.
    assert(std::abs(H2dvDucb::reward({0, 0, 110, 100}, ref, scale, false)
                    - .38) < 1e-12);
    assert(H2dvDucb::reward({0, 0, 110, 100}, ref, scale, true) == -1);
    assert(H2dvDucb::reward({0, 0, 105, 0}, ref, scale) > -1);
    assert(H2dvDucb::reward({0, 0, 0, 0}, {0, 0, 0, 0}, {1, 1}) == 0);
    assert(H2dvDucb::reward({0, 0, 0, 1}, {0, 0, 0, 0}, {1, 1}) == -1);
    const std::array<double, 4> noBw{.60, .40, 0, 0};
    const std::array<double, 4> withBw{.54, .36, .05, .05};
    assert(H2dvDucb::validWeights(noBw) && H2dvDucb::validWeights(withBw));
    assert(!H2dvDucb::validWeights({0, 0, 0, 0}));
    assert(!H2dvDucb::validWeights({1, 1, 0, 0}));
    assert(!H2dvDucb::validWeights({1, 0, -.1, .1}));
    assert(!H2dvDucb::validWeights({NAN, 0, 0, 1}));
    // Same miss improvement, arbitrarily increased traffic: zero bandwidth
    // weights leave the score unchanged; the comparison arm penalizes traffic.
    assert(std::abs(H2dvDucb::reward({5, 10, 90, 45}, ref, scale, false, noBw) - .5) < 1e-12);
    assert(std::abs(H2dvDucb::reward({5, 10, 300, 150}, ref, scale, false, noBw) - .5) < 1e-12);
    assert(std::abs(H2dvDucb::reward({5, 10, 90, 45}, ref, scale, false, withBw) - .46) < 1e-12);
    assert(std::abs(H2dvDucb::reward({5, 10, 300, 150}, ref, scale, false, withBw) - .35) < 1e-12);
    assert(H2dvDucb::reward({5, 10, 300, 150}, ref, scale, true, noBw) == -1);
    const auto ipc = [&](double value, double bw23, double dram, double penalty=.05) {
        return H2dvDucb::ipcReward(value, 2, {0, 0, bw23, dram}, ref, penalty);
    };
    assert(ipc(2, 100, 50) == 0);
    assert(ipc(2, 0, 0) == 0); // no bandwidth bonus
    assert(std::abs(ipc(2.2, 105, 52.5) - .1) < 1e-12); // equality allowed
    assert(std::abs(ipc(2.2, 105.001, 0) - .05) < 1e-12);
    assert(std::abs(ipc(2.2, 0, 52.501) - .05) < 1e-12);
    assert(std::abs(ipc(2.2, 200, 100) - .05) < 1e-12); // deduct once
    assert(std::abs(ipc(1.8, 200, 100) + .15) < 1e-12); // IPC loss also penalized
    assert(std::abs(ipc(2.2, 200, 100, 0) - .1) < 1e-12); // I12
    assert(std::abs(ipc(4.04, 200, 100) - .97) < 1e-12); // clip AFTER penalty
    assert(ipc(0, 200, 100) == -1 && ipc(6, 0, 0) == 1);
    assert(H2dvDucb::ipcReward(2, 2, {0,0,0,0}, {0,0,0,0}, .05) == 0);
    assert(H2dvDucb::ipcReward(2, 2, {0,0,0,1}, {0,0,0,0}, .05) == -.05);
    for (auto bad : {0., -1., INFINITY * 1., NAN * 1.}) {
        bool rejected = false;
        try { H2dvDucb::ipcReward(2, bad, ref, ref, .05); }
        catch (const std::invalid_argument &) { rejected = true; }
        assert(rejected);
    }
    for (auto bad : {-1., INFINITY * 1., NAN * 1.}) {
        bool rejected = false;
        try { ipc(2, 100, 50, bad); }
        catch (const std::invalid_argument &) { rejected = true; }
        assert(rejected);
    }
    H2dvDucb phase(.99, .05);
    for (unsigned i = 0; i < H2dvDucb::Arms; ++i) {
        assert(phase.select() == i);
        phase.update(i, i == 0 ? .8 : -.5);
    }
    assert(phase.best() == 0);
    unsigned visits = 0;
    for (unsigned t = 0; t < 1000; ++t) {
        const auto a = phase.select();
        visits += a == H2dvDucb::Arms - 1;
        phase.update(a, a == H2dvDucb::Arms - 1 ? .9 : -.8);
    }
    assert(visits > 0 && phase.best() == H2dvDucb::Arms - 1);
    std::cout << "PASS: discounted history, initialization, reward bounds, "
                 "zero reference, phase adaptation\n";
}
