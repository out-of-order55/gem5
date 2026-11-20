// Standalone: g++ -std=c++17 -Isrc h2dv_atd.test.cc -o /tmp/h2dv-atd-test
#include <cassert>
#include <iostream>
#include <random>
#include <set>
#include "mem/cache/prefetch/h2dv_atd.hh"
using gem5::prefetch::H2dvAtd;
using gem5::prefetch::H2dvDucb;

int main()
{
    for (unsigned weight : {1, 4, 8}) {
        H2dvAtd d(weight);
        std::set<unsigned> physical;
        for (unsigned g = 0; g < 64; ++g) {
            assert(d.index(d.logical(g)) == int(g));
            physical.insert(d.physical(g));
        }
        assert(physical.size() == 64);
        // Exhaustively exercise all data depths, all S/W masks, hit vs miss,
        // and 10-bit hash identity. Data scoring must use the pre-touch rank.
        for (unsigned g = 0; g < 64; ++g) for (unsigned depth = 1; depth <= 16; ++depth) {
            auto &s = d.data[g]; s.clear();
            const uint64_t line = d.physical(g);
            const auto tag = H2dvAtd::hash(line);
            for (unsigned i = 1; i < depth; ++i) s.push_back((tag + i) & 1023);
            s.push_back(tag); d.resetCounts();
            d.dataAccess(line, false, false, true);
            for (unsigned a = 0; a < 15; ++a) {
                unsigned avail = d.physical(g) % (1024 / H2dvDucb::sets(a)) == 0 ?
                    16 - H2dvDucb::ways(a) / 6 : 16;
                assert(d.dataHits[a] == unsigned(depth <= avail));
                assert(d.score(a) == d.dataHits[a]);
            }
        }
        // Independent history oracle for trained sources. Choose hashes that are
        // unique within each S64 bucket; shared top-18 retention must give
        // exactly the same capacity hits in the absence of short-tag aliases.
        std::array<std::vector<uint64_t>, 1024> oracle[5];
        std::vector<uint64_t> sources;
        std::array<std::set<unsigned>, 64> tags;
        for (unsigned g = 0; g < 64; ++g) for (unsigned t = 0; t < 40; ++t) {
            uint64_t line = d.logical(g) + uint64_t(t) * 1024;
            while (tags[line % 64].count(H2dvAtd::hash(line))) line += 1024 * 41;
            tags[line % 64].insert(H2dvAtd::hash(line)); sources.push_back(line);
        }
        std::mt19937 rng(157);
        H2dvAtd model(weight);
        for (unsigned t = 0; t < 12000; ++t) {
            auto line = sources[rng() % sources.size()];
            const bool training = (t % 3) == 0, scoring = t >= 200;
            auto before = model.metaHits;
            std::array<unsigned, 5> ranks{};
            for (unsigned si = 0; si < 5; ++si) {
                auto &s = oracle[si][line % H2dvDucb::Sets[si]];
                auto it = std::find(s.begin(), s.end(), line);
                ranks[si] = it == s.end() ? 0 : it - s.begin() + 1;
                const auto actual = model.rank(H2dvDucb::Sets[si], line % H2dvDucb::Sets[si], H2dvAtd::hash(line));
                for (unsigned capacity : {6, 12, 18})
                    assert(bool(actual && actual <= capacity) == bool(ranks[si] && ranks[si] <= capacity));

            }
            if (training || ranks[4]) for (unsigned si = 0; si < 5; ++si) {
                auto &s = oracle[si][line % H2dvDucb::Sets[si]];
                auto it = std::find(s.begin(), s.end(), line);
                if (it != s.end()) s.erase(it);
                s.insert(s.begin(), line);
                if (si == 4 && s.size() > 18) s.pop_back();
            }
            model.metaAccess(line, training, scoring);
            for (unsigned a = 0; a < 15; ++a)
                assert(model.metaHits[a] - before[a] == unsigned(scoring && !training && ranks[a / 3] && ranks[a / 3] <= H2dvDucb::ways(a)));
            if (t == 6000) model.rebase();
        }
        // Repeated untrained predictions must never create a tag or points.
        H2dvAtd gating(weight);
        const auto line = gating.logical(0);
        for (unsigned n = 0; n < 50; ++n) gating.metaAccess(line, false, true);
        assert(gating.meta[0].empty() && gating.metaHits[14] == 0);
        assert(gating.events[4] == 50 && gating.events[2] == 0);
        gating.metaAccess(line, true, true);
        assert(gating.meta[0].size() == 1 && gating.metaHits[14] == 0);
        assert(gating.events[2] == 1 && gating.events[3] == 1);
        gating.metaAccess(line, false, true);
        assert(gating.metaHits[14] == 1 && gating.score(14) == weight);
        // Training repeat changes recency but cannot score prediction points.
        gating.metaAccess(line, true, true);
        assert(gating.metaHits[14] == 1 && gating.meta[0].size() == 1);
        gating.resetCounts();
        assert(gating.metaQueries == 0 && gating.events[2] == 0 && gating.meta[0].size() == 1);
        gating.dataAccess(gating.physical(0), false, false, true);
        gating.dataAccess(gating.physical(0), false, true, true);
        assert(gating.dataQueries == 2 && gating.events[0] == 1 && gating.events[1] == 1);
        assert(gating.dataHits[14] == 1);
        // Equal-tag records across maximal groups collapse in the folded view.
        model.meta[0] = {{3, 5}, {7, 3}};
        model.meta[1] = {{3, 9}, {8, 7}};
        for (unsigned g = 2; g < 64; ++g) model.meta[g].clear();
        assert(model.rank(64, model.bases[0], 3) == 1);
        assert(model.rank(64, model.bases[0], 8) == 2);
        auto prior = model.rank(64, model.bases[0], 7);
        model.rebase(); assert(model.rank(64, model.bases[0], 7) == prior);
        model.resetCounts(); model.dataQueries = model.metaQueries = 1;
        assert(model.select(12) == 12);
        model.metaHits[4] = 2; model.dataHits[12] = 1;
        assert(model.score(4) == weight * 2 && model.select(12) == 4);
        model.metaQueries = 0; assert(model.select(12) == 12);
    }
    std::cout << "ATD: all scoring depths, masks, shared fold oracle, aliases, rebase, weights and ties passed\n";
}
