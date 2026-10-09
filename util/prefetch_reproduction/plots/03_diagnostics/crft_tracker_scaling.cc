// Synthetic lifecycle and scan-cost diagnostic, not a workload measurement.
#include <chrono>
#include <iostream>

#include "mem/cache/prefetch/crft_call_tracker.hh"

int
main()
{
    using gem5::prefetch::CrftCallTracker;
    std::cout << "pending_observations,squash_calls,retained_before_retirement,scan_seconds,pending_after_retirement\n";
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
        if (!retained)
            return 1;
        if (tracker.retireBefore(count + 1) != count || !first.expired())
            return 2;
        std::cout << count << ",500," << retained << ',' << seconds << ','
                  << tracker.pendingCount() << '\n';
    }
}
