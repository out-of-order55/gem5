/* CRFT call identity carried by branch history and dynamic instructions. */
#ifndef __CPU_PRED_CRFT_CALL_HH__
#define __CPU_PRED_CRFT_CALL_HH__

#include <algorithm>
#include <memory>

#include "base/types.hh"

namespace gem5
{

struct CrftTriggerTag
{
    Addr callPc = MaxAddr;
    Addr calleeEntry = MaxAddr;
    bool operator==(const CrftTriggerTag &other) const
    {
        return callPc == other.callPc && calleeEntry == other.calleeEntry;
    }
    bool valid() const { return callPc != MaxAddr && calleeEntry != MaxAddr; }
};

struct CrftCallLifecycle
{
    uint64_t epoch = 0;
    size_t pending = 0, peak = 0;
    uint64_t observed = 0, committed = 0, squashed = 0;
    uint64_t corrected = 0, discarded = 0, reset = 0;
};

struct CrftCallRecord
{
    enum class Cancellation { Squashed, Corrected, Discarded };

    CrftCallRecord(uint64_t id, CrftTriggerTag tag, uint64_t ftq_id,
                   Tick ready_tick, std::shared_ptr<CrftCallLifecycle> lifecycle,
                   bool committed = false)
        : id(id), tag(tag), ftqId(ftq_id), readyTick(ready_tick),
          committed(committed), consumed(committed),
          lifecycle(std::move(lifecycle)), epoch(this->lifecycle->epoch)
    {
        if (!committed) {
            ++this->lifecycle->observed;
            ++this->lifecycle->pending;
            this->lifecycle->peak = std::max(this->lifecycle->peak,
                                             this->lifecycle->pending);
        }
    }

    ~CrftCallRecord() { cancel(Cancellation::Discarded); }
    CrftCallRecord(const CrftCallRecord &) = delete;
    CrftCallRecord &operator=(const CrftCallRecord &) = delete;

    bool valid() const { return live && epoch == lifecycle->epoch; }

    void cancel(Cancellation reason)
    {
        if (!valid() || committed)
            return;
        live = false;
        --lifecycle->pending;
        switch (reason) {
          case Cancellation::Squashed: ++lifecycle->squashed; break;
          case Cancellation::Corrected: ++lifecycle->corrected; break;
          case Cancellation::Discarded: ++lifecycle->discarded; break;
        }
    }

    void commit()
    {
        if (!valid() || committed)
            return;
        --lifecycle->pending;
        ++lifecycle->committed;
        committed = true;
    }

    uint64_t id;
    CrftTriggerTag tag;
    uint64_t ftqId;
    Tick readyTick;
    bool committed;
    bool consumed;

  private:
    std::shared_ptr<CrftCallLifecycle> lifecycle;
    uint64_t epoch;
    bool live = true;
};

} // namespace gem5
#endif
