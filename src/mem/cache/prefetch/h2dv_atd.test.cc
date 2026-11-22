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
    for (unsigned weight : {1, 2, 4}) {
        H2dvAtd d(weight);
        assert(H2dvAtd::Initial == 9);
        std::set<unsigned> physical;
        unsigned groups = 0;
        for (unsigned si = 0; si < 5; ++si) {
            assert(d.meta[si].size() == H2dvDucb::Sets[si] / 16);
            groups += d.meta[si].size();
        }
        assert(groups == 124);
        for (unsigned g = 0; g < 64; ++g) {
            assert(d.index(d.logical(g)) == int(g));
            physical.insert(d.physical(g));
        }
        assert(physical.size() == 64);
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
            }
            // Original data behavior: prefetched-line demand hits have the
            // same score/recency effects as a demand miss reference.
            auto reference = d;
            const auto queries = d.dataQueries;
            d.dataAccess(line + 1024, false, true, true);
            reference.dataAccess(line + 1024, false, false, true);
            assert(d.data == reference.data && d.dataHits == reference.dataHits);
            assert(d.dataQueries == queries + 1 && d.events[1] == 1);
            const auto hits = d.dataHits;
            const auto warm = d.warmData;
            d.dataAccess(line, false, true, false);
            reference.dataAccess(line, false, false, false);
            assert(d.data == reference.data && d.dataHits == hits);
            assert(d.warmData == warm + 1);

        }

        // Regression: a maximum-capacity hit never revives a smaller table.
        H2dvAtd::Group g;
        g.access(0, true);
        for (unsigned tag = 1; tag <= 6; ++tag) g.access(tag, true);
        assert(g.membership(0) == 6); // absent6, present12/18
        g.access(0, false); g.access(0, false);
        assert(g.entries.front().tag == 0 && g.membership(0) == 6);
        for (unsigned tag = 7; tag <= 18; ++tag) g.access(tag, true);
        assert(g.membership(0) == 4); // absent6/12, present18
        g.access(0, false); g.access(0, false);
        assert(g.entries.front().live == 4);
        g.access(19, true); g.validate();
        assert(g.membership(0) == 4 && g.entries.size() == 18);
        g.access(0, true); g.validate();
        assert(g.membership(0) == 7); // only training restores membership
        g.access(0, true); g.validate();
        assert(g.entries.size() == 18);

        // 15 independently updated bounded LRU tables. No shared history in
        // the oracle: prediction misses do not insert or touch, even when
        // another candidate hits. Hash collisions and all S mappings included.
        std::array<std::vector<std::vector<uint16_t>>, 15> oracle;
        for (unsigned a = 0; a < 15; ++a) oracle[a].resize(H2dvDucb::sets(a));
        H2dvAtd model(weight);
        std::mt19937 rng(300 + weight);
        for (unsigned t = 0; t < 100000; ++t) {
            uint64_t line = model.logical(rng() % 64) + uint64_t(rng() % 160) * 1024;
            const bool training = rng() % 4 == 0, scoring = t >= 200;
            const auto tag = H2dvAtd::hash(line);
            auto before = model.metaHits;
            std::array<bool,15> expected{};
            for (unsigned a = 0; a < 15; ++a) {
                auto &q = oracle[a][line % H2dvDucb::sets(a)];
                auto it = std::find(q.begin(), q.end(), tag);
                expected[a] = it != q.end();
                if (training || expected[a]) {
                    if (it != q.end()) q.erase(it);
                    q.insert(q.begin(), tag);
                    if (q.size() > H2dvDucb::ways(a)) q.pop_back();
                }
            }
            model.metaAccess(line, training, scoring);
            for (unsigned a = 0; a < 15; ++a) {
                assert(model.metaHits[a] - before[a] == unsigned(scoring && !training && expected[a]));
                std::vector<uint16_t> actual;
                for (const auto &e : model.group(a / 3, line).entries)
                    if (e.live & (1u << (a % 3))) actual.push_back(e.tag);
                assert(actual == oracle[a][line % H2dvDucb::sets(a)]);
            }
            if (t % 1000 == 0) model.validateMasks();
        }
        model.validateMasks();
        H2dvAtd gate(weight);
        const auto line = gate.logical(0);
        for (unsigned n = 0; n < 50; ++n) gate.metaAccess(line, false, true);
        assert(gate.group(4,line).entries.empty() && gate.events[4] == 50);
        gate.metaAccess(line,true,true);
        assert(gate.metaHits[14] == 0 && gate.events[3] == 1);
        gate.metaAccess(line,false,true);
        assert(gate.metaHits[14] == 1 && gate.score(14) == weight);
        gate.resetCounts();
        assert(gate.group(4,line).membership(H2dvAtd::hash(line)) == 7);
        assert(gate.metaQueries == 0 && gate.events[3] == 0);
        gate.dataQueries = gate.metaQueries = 1;
        assert(gate.select(9) == 9);
        // Excluded arms cannot win even with higher scores. Tie behavior and
        // the no-evidence guard remain identical within the allowed set.
        H2dvAtd restricted(weight, 1, {13, 2, 9, 5, 12, 3});
        assert((restricted.candidates == std::vector<unsigned>{2,3,5,9,12,13}));
        restricted.dataHits[14] = 10000;
        assert(restricted.select(9) == 9);
        restricted.dataQueries = restricted.metaQueries = 1;
        assert(restricted.select(9) == 9);
        restricted.metaHits[12] = 2;
        assert(restricted.select(9) == 12);
        restricted.metaHits[9] = 2;
        assert(restricted.select(9) == 9);
        // Absolute hysteresis uses the incumbent's current-window score.
        H2dvAtd margin(weight, 1, {2, 9, 12, 13}, 100, 1, 32, 25, 10);
        margin.dataHits[9] = 100;
        margin.dataHits[12] = 111;
        assert(margin.select(9) == 9); // no query evidence
        margin.dataQueries = margin.metaQueries = 1;
        margin.dataHits[12] = 110;
        assert(margin.select(9) == 9); // exactly10 stays
        margin.dataHits[12] = 111;
        assert(margin.select(9) == 12); // gain11 switches
        margin.dataHits[13] = 111;
        assert(margin.select(9) == 12); // equal challengers: ascending arm
        assert(margin.select(13) == 13); // incumbent wins ties
        margin.dataHits[14] = 1000;
        assert(margin.select(9) == 12); // excluded candidate cannot win
        margin.dataHits[9] = UINT32_MAX - 10;
        margin.dataHits[12] = UINT32_MAX;
        assert(margin.select(9) == 9); // no overflow at score ceiling
        --margin.dataHits[9];
        assert(margin.select(9) == 12);
        H2dvAtd disabled(weight, 1, {9, 12}, 0, 1, 32, 100, UINT32_MAX);
        disabled.dataQueries = disabled.metaQueries = 1;
        disabled.dataHits[12] = UINT32_MAX;
        assert(disabled.select(9) == 9);
        for (auto invalid : {std::vector<unsigned>{2,3}, {9,9}, {9,15}}) {
            bool rejected = false;
            try { H2dvAtd bad(weight, 1, invalid); }
            catch (const std::invalid_argument &) { rejected = true; }
            assert(rejected);
        }
    }
    H2dvAtd deferred(4, 1, {9, 13}, 100, 1, 1);
    const auto line = deferred.logical(0);
    deferred.metaAccess(line, true, true);
    for (unsigned i = 1; i <= 6; ++i)
        deferred.metaAccess(line + i * 1024, true, true);
    const auto mask = deferred.metaAccess(line, false, true);
    assert(mask & (1u << 13));
    assert(!(mask & (1u << 9)));
    assert(deferred.group(4, line).entries.front().tag == H2dvAtd::hash(line));
    assert(deferred.score(13) == 0);
    auto token = deferred.track(mask);
    assert(token && token->mask == (1u << 13));
    assert(!deferred.track(mask));
    deferred.resolve(token, true, 0, 0, 2);
    deferred.sent(token);
    deferred.useful(token);
    deferred.useful(token);
    assert(deferred.score(13) == 4 && deferred.score(9) == 0);

    auto miss = deferred.track(mask);
    assert(miss);
    deferred.resolve(miss, false, 0, 10, 2);
    miss.reset();
    auto overlap = deferred.track(mask);
    deferred.resolve(overlap, false, 0, 13, 2);
    overlap.reset();
    assert(deferred.feedbackEvents[H2dvAtd::Busy] == 1);
    deferred.fecStall(1, 200); // wrong thread
    deferred.fecStall(0, 10);  // same cycle as miss
    assert(deferred.score(13) == 4);
    deferred.fecStall(0, 210); // inclusive deadline
    deferred.fecStall(0, 210);
    assert(deferred.score(13) == 5 && deferred.score(9) == 0);
    auto late = deferred.track(mask);
    deferred.resolve(late, false, 0, 300, 2);
    deferred.fecStall(0, 501);
    assert(deferred.feedbackEvents[H2dvAtd::Expired] == 1);
    deferred.resetCounts();
    deferred.useful(token);
    assert(deferred.score(13) == 0);
    assert(deferred.feedbackEvents[H2dvAtd::Stale] == 1);

    // Exactly one sample is shared by all candidates, and rejection closes
    // the pending window. Independent from training and stable across resets.
    for (unsigned probability : {0, 25, 100}) {
        H2dvAtd sampled(4, 1, {9, 13}, 100, 1, 1, probability);
        H2dvAtd replay = sampled;
        constexpr uint16_t both = (1u << 9) | (1u << 13);
        for (unsigned i = 0; i < 40000; ++i) {
            for (auto *model : {&sampled, &replay}) {
                auto feedback = model->track(both);
                assert(feedback);
                model->resolve(feedback, false, 0, i * 1024, 1);
                model->fecStall(1, i * 1024 + 1);
                assert(model->pendingMask == both); // wrong thread never samples
                model->fecStall(0, i * 1024 + 1);
                assert(model->pendingMask == 0); // also when sample rejected
                model->fecStall(0, i * 1024 + 2); // no redraw or double credit
            }
            assert(sampled.fecHits == replay.fecHits);
            assert(sampled.fecHits[9] == sampled.fecHits[13]);
        }
        const auto accepted = sampled.feedbackEvents[H2dvAtd::Fec];
        const auto rejected = sampled.feedbackEvents[H2dvAtd::FecRejected];
        assert(sampled.feedbackEvents[H2dvAtd::FecObserved] == 40000);
        assert(accepted + rejected == 40000);
        if (probability == 0) assert(accepted == 0);
        if (probability == 100) assert(rejected == 0);
        if (probability == 25) assert(9400 < accepted && accepted < 10600);
        auto useful = sampled.track(both);
        sampled.resolve(useful, true, 0, 50000000, 1);
        sampled.sent(useful);
        sampled.useful(useful);
        assert(sampled.metaHits[9] == 1 && sampled.metaHits[13] == 1);
        const auto random = sampled.fecRandom;
        sampled.resetCounts();
        assert(sampled.fecRandom == random);
        assert(sampled.feedbackEvents[H2dvAtd::FecObserved] == 0);
    }

    std::cout << "PASS: 300000 events vs15 independent short-tag LRUs; survival-mask regression, all data depths, restored L1-hit scoring/touches, weights, reset, ties and strict switch-margin boundaries\n";
}
