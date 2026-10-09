// Synthetic history cancellation diagnostic, not a workload measurement.
#include <chrono>
#include <iostream>

#include "mem/cache/prefetch/crft_call_tracker.hh"

int
main()
{
    using gem5::prefetch::CrftCallTracker;
    std::cout << "live_histories,cancellations,cancel_seconds,pending_after_cancel,lifecycle_closed\n";
    for (const unsigned count : {2000U, 20000U, 100000U}) {
        CrftCallTracker tracker;
        std::vector<CrftCallTracker::CallPtr> histories;
        std::weak_ptr<CrftCallTracker::Call> first;
        for (unsigned i = 1; i <= count; ++i) {
            auto call = tracker.observe(i, {0x1000, 0x2000}, i);
            histories.push_back(call);
            if (i == 1)
                first = call;
        }
        if (tracker.pendingCount() != count || first.expired())
            return 1;
        const auto start = std::chrono::steady_clock::now();
        for (unsigned i = 0; i < 500; ++i)
            histories[i]->cancel(gem5::CrftCallRecord::Cancellation::Squashed);
        const auto seconds = std::chrono::duration<double>(
            std::chrono::steady_clock::now() - start).count();
        if (tracker.pendingCount() != count - 500)
            return 2;
        for (const auto &call : histories)
            call->cancel(gem5::CrftCallRecord::Cancellation::Squashed);
        histories.clear();
        const auto &counts = tracker.counts();
        const bool closed = counts.observed == counts.committed + counts.squashed +
            counts.corrected + counts.discarded + counts.reset + counts.pending;
        if (!closed || tracker.pendingCount() || !first.expired())
            return 3;
        std::cout << count << ",500," << seconds << ','
                  << tracker.pendingCount() << ',' << closed << '\n';
    }
}
