// SPDX-License-Identifier: BSD-3-Clause
#ifndef __MEM_CACHE_PREFETCH_REPEAT_TRIGGER_FILTER_HH__
#define __MEM_CACHE_PREFETCH_REPEAT_TRIGGER_FILTER_HH__

#include <cstdint>
#include <unordered_map>

#include "base/types.hh"

namespace gem5::prefetch
{

// One last-issued virtual line per thread, independent for each prefetcher.
// A squash generation prevents an older queued request from restoring a
// record which FetchSquash has already invalidated. Lines are aligned by
// the caller using its configured cache block size.
class RepeatTriggerFilter
{
  private:
    struct Entry {
        Addr line = 0;
        uint64_t epoch = 0;
        bool valid = false;
    };
    std::unordered_map<ThreadID, Entry> entries;

  public:
    bool matches(ThreadID tid, Addr line) const
    {
        const auto it = entries.find(tid);
        return it != entries.end() && it->second.valid &&
               it->second.line == line;
    }

    uint64_t epoch(ThreadID tid) const
    {
        const auto it = entries.find(tid);
        return it == entries.end() ? 0 : it->second.epoch;
    }

    bool issued(ThreadID tid, Addr line, uint64_t request_epoch)
    {
        auto &entry = entries[tid];
        if (entry.epoch != request_epoch)
            return false;
        entry.line = line;
        entry.valid = true;
        return true;
    }

    void squash(ThreadID tid)
    {
        auto &entry = entries[tid];
        entry.valid = false;
        ++entry.epoch;
    }
};

} // namespace gem5::prefetch
#endif
