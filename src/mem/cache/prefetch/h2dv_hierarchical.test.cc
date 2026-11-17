/* Standalone semantic tests: g++ -std=c++17 -Isrc <this file> -o /tmp/h2dv-hierarchy-test */
#include <cassert>
#include <iostream>
#include <numeric>
#include "mem/cache/prefetch/h2dv_hierarchical.hh"

using gem5::prefetch::H2dvDucb;
using gem5::prefetch::H2dvHierarchical;

int main()
{
    // Complete the initial search through the real controller decisions.
    H2dvDucb d(.99, .01);
    H2dvHierarchical h(3, 15, 9, false, 50);
    unsigned current = 7;
    while (h.stage != H2dvHierarchical::Locked) {
        const auto before = std::accumulate(d.samples.begin(), d.samples.end(), 0ULL);
        const auto stage = h.stage;
        const double r = current == 7 ? .8 : -.2;
        current = h.observe(d, current, r);
        const auto after = std::accumulate(d.samples.begin(), d.samples.end(), 0ULL);
        assert(after == before + (stage != H2dvHierarchical::Calibration));
    }
    assert(current == 7 && h.completedRounds == 1);
    assert(h.learningUpdates == 24);

    // Stable periods must last exactly the configured number of valid epochs.
    for (const unsigned interval : {50, 100}) {
        // Every geometry, including corners: a local sweep must never wrap a
        // row boundary or include a diagonal configuration.
        for (unsigned center = 0; center < 15; ++center) {
            H2dvDucb learner(.995, .005);
            for (unsigned i = 0; i < 15; ++i) learner.update(i, .9);
            const auto historicalSamples = learner.samples;
            H2dvHierarchical local(3, 15, 9, false, interval);
            local.stage = H2dvHierarchical::Locked;
            local.lockedArm = center;
            local.selectedSet = H2dvDucb::sets(center);
            for (unsigned i = 1; i <= interval; ++i) {
                assert(local.observe(learner, center, -.5) == center);
                assert(local.stage == (i < interval ?
                    H2dvHierarchical::Locked : H2dvHierarchical::LocalRefine));
            }
            assert(local.epochs == 0 && local.active.front() == center);
            const auto candidates = local.active;
            const unsigned s = center / 3, w = center % 3;
            assert(candidates.size() == 1U + (s > 0) + (s < 4) + (w > 0) + (w < 2));
            for (auto arm : candidates) {
                const unsigned ns = arm / 3, nw = arm % 3;
                assert(arm == center || (ns == s && (nw + 1 == w || w + 1 == nw)) ||
                       (nw == w && (ns + 1 == s || s + 1 == ns)));
            }
            // New observations win even if the old Q ranking disagrees.
            const unsigned winner = candidates.back();
            unsigned next = center;
            for (auto arm : candidates) {
                assert(next == arm && local.best(learner) == center);
                next = local.observe(learner, arm, arm == winner ? .2 : -.4);
            }
            assert(local.stage == H2dvHierarchical::Locked);
            assert(local.lockedArm == winner && next == winner);
            assert(local.selectedSet == H2dvDucb::sets(winner));
            assert(local.completedRefinements == 1 && local.epochs == 0);
            for (unsigned i = 0; i < 15; ++i) {
                const bool visited = std::find(candidates.begin(), candidates.end(), i) != candidates.end();
                assert(learner.samples[i] == historicalSamples[i] +
                    (i == center ? interval : 0) + visited);
            }
            // A second timer and sweep start at the new winner; all-equal
            // fresh rewards retain it, regardless of historical means.
            for (unsigned i = 0; i < interval; ++i)
                assert(local.observe(learner, winner, -.5) == winner);
            const auto second = local.active;
            for (auto arm : second) local.observe(learner, arm, 0);
            assert(local.lockedArm == winner && local.completedRefinements == 2);
        }
    }
    // Disabled soft reset preserves existing locked and continuous modes.
    H2dvDucb legacy(.99, .01);
    H2dvHierarchical locked(1, 5, 3);
    locked.stage = H2dvHierarchical::Locked;
    for (unsigned i = 0; i < 100; ++i) assert(locked.observe(legacy, 7, .5) == 7);
    assert(locked.epochs == 0 && locked.learningUpdates == 0 && legacy.samples[7] == 0);
    H2dvHierarchical repeat(1, 5, 3, true);
    current = 7;
    while (!repeat.completedRounds) current = repeat.observe(legacy, current, .1);
    assert(repeat.stage == H2dvHierarchical::Calibration && current == 7);
    assert(std::accumulate(legacy.samples.begin(), legacy.samples.end(), 0ULL) == 0);
    bool rejected = false;
    try { H2dvHierarchical invalid(1, 5, 3, true, 50); }
    catch (const std::invalid_argument &) { rejected = true; }
    assert(rejected);
    std::cout << "PASS: preserved search history, 50/100 stable epochs, all 15 grid "
                 "neighbourhoods, fresh migration, ties, repeat timer and legacy modes\n";
}
