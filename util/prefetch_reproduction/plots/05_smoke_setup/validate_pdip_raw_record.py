#!/usr/bin/env python3
"""Validate encoded regression and full raw-VA records with production methods."""
import sys
from pathlib import Path
import validate_pdip_metadata_record as fixture

raw = r'''
        // Raw VA addresses include high canonical bits and bits above the old
        // 60-bit payload. Exercise all 2048 real slots and line crossings.
        p.sourceRelativeTargetEncoding = false;
        cache.metadataRecordBytes = 20;
        for (auto &block : cache.blocks)
            std::fill(std::begin(block.data), std::end(block.data), 0xa5);
        expected.fill(0xa5);
        unsigned rawCrossing = 0;
        for (unsigned slot = 0; slot < 2048; ++slot) {
            Prefetcher::Entry row, decoded;
            row.tag = slot & 1023; row.nru = slot & 1;
            for (unsigned i = 0; i < slot % 3; ++i)
                row.targets.push_back({(uint64_t(0xffff800012340000ULL) +
                    uint64_t(slot) * 0x1000 + i * 64), uint64_t((slot + i) & 15), uint8_t((slot + i) & 3)});
            auto record = p.packMetadata(row);
            cache.writePdipMetadataRecord(slot, record);
            std::copy(record.bytes.begin(), record.bytes.end(), expected.begin() + slot * 20);
            auto restored = cache.readPdipMetadataRecord(slot);
            require(restored.bytes == record.bytes, "raw L2 record roundtrip failed");
            p.unpackMetadata(decoded, restored);
            require(decoded.tag == row.tag && decoded.nru == row.nru &&
                decoded.targets.size() == row.targets.size(), "raw header changed");
            for (unsigned i = 0; i < row.targets.size(); ++i) {
                require(decoded.targets[i].address == row.targets[i].address &&
                    decoded.targets[i].mask == row.targets[i].mask &&
                    decoded.targets[i].confidence == row.targets[i].confidence,
                    "raw full VA target truncated");
                require(p.targetAddress(decoded, decoded.targets[i], 0x123400) ==
                    row.targets[i].address, "raw target decode changed address");
            }
            if ((slot * 20) % 64 > 44) ++rawCrossing;
        }
        for (unsigned byte = 0; byte < expected.size(); ++byte)
            require(cache.blocks[byte / 64].data[byte % 64] == expected[byte], "raw write damaged adjacent slot");
        for (unsigned slot = 0; slot < 2048; ++slot) {
            auto record = cache.readPdipMetadataRecord(slot);
            for (unsigned b = 0; b < 20; ++b)
                require(record.bytes[b] == expected[slot * 20 + b], "later raw write damaged previous slot");
        }
        for (unsigned count = 3; count < 8; ++count) {
            PdipMetadataRecord record; record.putBits(0, 3, count);
            Prefetcher::Entry decoded;
            bool caught = false;
            try { p.unpackMetadata(decoded, record); }
            catch (const std::runtime_error &) { caught = true; }
            require(caught, "raw corrupt count accepted");
        }
        Prefetcher::Entry tooMany; tooMany.targets.resize(3);
        bool rawRejected = false;
        try { p.packMetadata(tooMany); }
        catch (const std::runtime_error &) { rawRejected = true; }
        require(rawRejected, "raw three targets accepted");
        std::printf("PASS raw_slots=2048 raw_crossing=%u corrupt_counts=5 full_VA=64bits raw_stride=20\n", rawCrossing);
        p.sourceRelativeTargetEncoding = true;
        cache.metadataRecordBytes = 10;
'''
fixture.MAIN = fixture.MAIN.replace('        Prefetcher::Entry source, restored;\n', raw + '\n        Prefetcher::Entry source, restored;\n')
if __name__ == '__main__':
    raise SystemExit(fixture.main())
