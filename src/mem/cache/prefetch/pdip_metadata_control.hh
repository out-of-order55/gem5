/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_PDIP_METADATA_CONTROL_HH__
#define __MEM_CACHE_PREFETCH_PDIP_METADATA_CONTROL_HH__

#include "dev/io_device.hh"
#include "mem/cache/prefetch/pdip.hh"
#include "params/PdipMetadataControl.hh"

namespace gem5::prefetch
{
class PdipMetadataControl : public BasicPioDevice
{
  public:
    PARAMS(PdipMetadataControl);
    explicit PdipMetadataControl(const Params &p);
    Tick read(PacketPtr pkt) override;
    Tick write(PacketPtr pkt) override;
  private:
    PriorityDirectedPrefetcher *pdip;
};
}
#endif
