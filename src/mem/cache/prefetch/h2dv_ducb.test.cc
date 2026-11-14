/* Standalone semantic tests: g++ -std=c++17 -Isrc <this file> -o /tmp/h2dv-test */
#include <cassert>
#include <cmath>
#include <iostream>
#include "mem/cache/prefetch/h2dv_ducb.hh"

using gem5::prefetch::H2dvDucb;

int main()
{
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
