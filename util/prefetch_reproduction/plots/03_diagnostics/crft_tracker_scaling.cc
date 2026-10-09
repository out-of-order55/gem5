// Synthetic lifecycle and scan-cost diagnostic, not a workload measurement.
#include <chrono>
#include <iostream>

#include "mem/cache/prefetch/crft_call_tracker.hh"

int
main()
{
    using gem5::prefetch::CrftCallTracker;
    std::cout << "pending_observations,squash_calls,retained_after_fifo_eviction,scan_seconds\n";
    for (const unsigned count : {2000U, 20000U, 100000U}) {
        CrftCallTracker tracker;
        std::weak_ptr<CrftCallTracker::Call> first;
        for (unsigned i = 1; i <= count; ++i) {
            auto call = tracker.observe(i, {0x1000, 0x2000}, i);
            if (i == 1)
                first = call;
        }
        // Model consumed wrong-path FTQs: no commit and no matching FTQ squash.
        const bool retained = !first.expired();
        const auto start = std::chrono::steady_clock::now();
        for (unsigned i = 0; i < 500; ++i)
            tracker.squash(count + i + 1);
        const auto seconds = std::chrono::duration<double>(
            std::chrono::steady_clock::now() - start).count();
        std::cout << count << ",500," << retained << ',' << seconds << '\n';
        if (!retained)
            return 1;
        tracker.reset();
        if (!first.expired())
            return 2;
    }
}
