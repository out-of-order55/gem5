/* Copyright (c) 2026 */
#include "mem/cache/prefetch/pdip_metadata_control.hh"

#include "mem/packet_access.hh"

namespace gem5::prefetch
{
PdipMetadataControl::PdipMetadataControl(const Params &p)
    : BasicPioDevice(p, p.pio_size), pdip(p.pdip)
{}

Tick
PdipMetadataControl::read(PacketPtr pkt)
{
    pkt->makeAtomicResponse();
    const auto offset = pkt->getAddr() - pioAddr;
    panic_if(offset & 7 || offset > 24, "Invalid PDIP metadata register offset %#x", offset);
    const auto value = pdip->metadataControlRead(offset);
    if (pkt->getSize() == 8) pkt->setLE<uint64_t>(value);
    else if (pkt->getSize() == 4) pkt->setLE<uint32_t>(value);
    else panic("PDIP control supports 32/64-bit reads");
    return pioDelay;
}

Tick
PdipMetadataControl::write(PacketPtr pkt)
{
    pkt->makeAtomicResponse();
    const auto offset = pkt->getAddr() - pioAddr;
    panic_if(offset & 7 || offset > 24, "Invalid PDIP metadata register offset %#x", offset);
    const auto value = pkt->getSize() == 8 ? pkt->getLE<uint64_t>() :
        pkt->getSize() == 4 ? pkt->getLE<uint32_t>() :
        (panic("PDIP control supports 32/64-bit writes"), 0);
    pdip->metadataControlWrite(offset, value);
    return pioDelay;
}
}
