#include "mem/cache/prefetch/call_region_footprint_table.hh"

#include <algorithm>

#include "base/logging.hh"

namespace gem5::prefetch
{

CallRegionFootprintTable::CallRegionFootprintTable(unsigned sets, unsigned assoc)
    : numSets(sets), numWays(assoc),
      contexts(sets, std::vector<ContextEntry>(assoc)),
      functions(sets, std::vector<FunctionStorage>(assoc))
{
    fatal_if(!sets || !assoc || (sets & (sets - 1)),
             "CRFT requires nonzero associativity and power-of-two sets");
}

uint64_t
CallRegionFootprintTable::mix(uint64_t value)
{
    value += 0x9e3779b97f4a7c15ULL;
    value = (value ^ (value >> 30)) * 0xbf58476d1ce4e5b9ULL;
    value = (value ^ (value >> 27)) * 0x94d049bb133111ebULL;
    return value ^ (value >> 31);
}

size_t
CallRegionFootprintTable::contextSet(const TriggerTag &tag) const
{
    return mix(tag.callPc ^ mix(tag.calleeEntry)) & (numSets - 1);
}

size_t
CallRegionFootprintTable::functionSet(Addr target) const
{
    return mix(target) & (numSets - 1);
}

CallRegionFootprintTable::ContextEntry *
CallRegionFootprintTable::findContext(const TriggerTag &tag)
{
    for (auto &entry : contexts[contextSet(tag)])
        if (entry.valid && entry.tag == tag)
            return &entry;
    return nullptr;
}

const CallRegionFootprintTable::ContextEntry *
CallRegionFootprintTable::findContext(const TriggerTag &tag) const
{
    for (const auto &entry : contexts[contextSet(tag)])
        if (entry.valid && entry.tag == tag)
            return &entry;
    return nullptr;
}

CallRegionFootprintTable::FunctionStorage *
CallRegionFootprintTable::findFunction(Addr target)
{
    for (auto &storage : functions[functionSet(target)])
        if (storage.entry.valid && storage.entry.actualCallTarget == target)
            return &storage;
    return nullptr;
}

const CallRegionFootprintTable::FunctionStorage *
CallRegionFootprintTable::findFunction(Addr target) const
{
    for (const auto &storage : functions[functionSet(target)])
        if (storage.entry.valid && storage.entry.actualCallTarget == target)
            return &storage;
    return nullptr;
}

unsigned
CallRegionFootprintTable::value(const TargetLink &link)
{
    unsigned total = link.callConfidence;
    for (auto confidence : link.condConfidence)
        total += confidence;
    return total;
}

CallRegionFootprintTable::ContextEntry &
CallRegionFootprintTable::allocateContext(const TriggerTag &tag)
{
    auto &set = contexts[contextSet(tag)];
    auto victim = std::find_if(set.begin(), set.end(),
        [](const auto &entry) { return !entry.valid; });
    if (victim == set.end()) {
        victim = std::min_element(set.begin(), set.end(),
            [](const auto &left, const auto &right) {
                return value(left.targets[0]) + value(left.targets[1]) <
                       value(right.targets[0]) + value(right.targets[1]);
            });
    }
    *victim = ContextEntry{};
    victim->valid = true;
    victim->tag = tag;
    return *victim;
}

void
CallRegionFootprintTable::resetCondConfidence(Addr target, uint16_t version)
{
    for (auto &set : contexts) {
        for (auto &entry : set) {
            for (auto &link : entry.targets) {
                if (link.valid && link.actualCallTarget == target) {
                    link.condConfidence.fill(0);
                    link.footprintVersion = version;
                    link.generation = nextGeneration++;
                }
            }
        }
    }
}

CallRegionFootprintTable::FunctionStorage &
CallRegionFootprintTable::allocateFunction(Addr target)
{
    auto &set = functions[functionSet(target)];
    auto victim = std::find_if(set.begin(), set.end(),
        [](const auto &storage) { return !storage.entry.valid; });
    if (victim == set.end()) {
        victim = std::min_element(set.begin(), set.end(),
            [](const auto &left, const auto &right) {
                return left.age < right.age;
            });
        resetCondConfidence(victim->entry.actualCallTarget, 0);
    }
    *victim = FunctionStorage{};
    victim->entry.valid = true;
    victim->entry.actualCallTarget = target;
    victim->entry.version = 1;
    victim->age = ++clock;
    // A function can be reallocated while its call links remain resident.
    resetCondConfidence(target, victim->entry.version);
    return *victim;
}

CallRegionFootprintTable::TargetLink &
CallRegionFootprintTable::allocateTarget(ContextEntry &context, Addr target,
                                        uint16_t version)
{
    auto victim = std::find_if(context.targets.begin(), context.targets.end(),
        [](const auto &link) { return !link.valid; });
    if (victim == context.targets.end()) {
        victim = std::min_element(context.targets.begin(), context.targets.end(),
            [](const auto &left, const auto &right) {
                if (value(left) != value(right))
                    return value(left) < value(right);
                return left.replacementAge > right.replacementAge;
            });
        ++counters.targetReplacements;
    }
    *victim = TargetLink{};
    victim->valid = true;
    victim->actualCallTarget = target;
    victim->generation = nextGeneration++;
    victim->footprintVersion = version;
    return *victim;
}

uint8_t
CallRegionFootprintTable::lineBit(Addr anchor, Addr line)
{
    anchor = lineAddress(anchor);
    line = lineAddress(line);
    if (line < anchor || line - anchor >= MaskBits * LineBytes)
        return 0;
    return 1U << ((line - anchor) / LineBytes);
}

std::optional<CallRegionFootprintTable::LookupResult>
CallRegionFootprintTable::lookup(const TriggerTag &trigger)
{
    ++counters.lookups;
    auto *context = trigger.valid() ? findContext(trigger) : nullptr;
    if (!context) {
        ++counters.misses;
        return std::nullopt;
    }
    ++counters.hits;
    LookupResult result;
    result.tag = trigger;
    for (unsigned index = 0; index < MaxTargets; ++index) {
        result.targets[index].link = context->targets[index];
        if (auto *function = findFunction(context->targets[index].actualCallTarget)) {
            result.targets[index].function = function->entry;
            function->age = ++clock;
        }
        result.order[index] = index;
    }
    const auto first = value(context->targets[0]);
    const auto second = value(context->targets[1]);
    if (second > first || (second == first && context->nextTarget))
        std::swap(result.order[0], result.order[1]);
    if (first == second)
        context->nextTarget ^= 1;
    return result;
}

bool
CallRegionFootprintTable::train(const TriggerTag &trigger, Addr actual_target,
                               Addr demand_line, Addr cond_anchor, bool timely)
{
    ++counters.trainEvents;
    if (!trigger.valid() || actual_target == MaxAddr || demand_line == MaxAddr)
        return false;
    const Addr anchor = cond_anchor == MaxAddr ? actual_target : cond_anchor;
    const auto bit = lineBit(anchor, demand_line);
    if (!bit)
        return false;
    auto *function = findFunction(actual_target);
    if (!function)
        function = &allocateFunction(actual_target);
    function->age = ++clock;
    auto *context = findContext(trigger);
    if (!context)
        context = &allocateContext(trigger);
    auto link = std::find_if(context->targets.begin(), context->targets.end(),
        [actual_target](const auto &item) {
            return item.valid && item.actualCallTarget == actual_target;
        });
    TargetLink *relation = link == context->targets.end() ?
        &allocateTarget(*context, actual_target, function->entry.version) : &*link;
    for (auto &item : context->targets)
        if (item.valid && item.replacementAge < 255)
            ++item.replacementAge;
    relation->replacementAge = 0;

    uint8_t *confidence = &relation->callConfidence;
    if (cond_anchor == MaxAddr) {
        relation->callMask |= bit;
    } else {
        auto &entry = function->entry;
        auto cond = std::find_if(entry.cond.begin(), entry.cond.end(),
            [cond_anchor](const auto &item) {
                return item.valid && item.anchorLine == lineAddress(cond_anchor);
            });
        if (cond == entry.cond.end()) {
            cond = std::find_if(entry.cond.begin(), entry.cond.end(),
                [](const auto &item) { return !item.valid; });
            if (cond == entry.cond.end()) {
                const auto oldest = std::min_element(function->lastUse.begin(),
                                                     function->lastUse.end());
                cond = entry.cond.begin() +
                    std::distance(function->lastUse.begin(), oldest);
                if (++entry.version == 0)
                    ++entry.version;
                resetCondConfidence(actual_target, entry.version);
            }
            *cond = CondFootprint{true, lineAddress(cond_anchor), 0};
        }
        cond->mask |= bit;
        const auto index = std::distance(entry.cond.begin(), cond);
        function->lastUse[index] = ++clock;
        confidence = &relation->condConfidence[index];
    }
    // One observation, including a late observation, only initializes low.
    if (*confidence == 0)
        *confidence = 1;
    else if (timely)
        *confidence = std::min<uint8_t>(3, *confidence + 1);
    relation->footprintVersion = function->entry.version;
    ++counters.trainAccepted;
    return true;
}

bool
CallRegionFootprintTable::current(const Feedback &feedback) const
{
    const auto *context = findContext(feedback.trigger);
    if (!context)
        return false;
    for (const auto &link : context->targets) {
        if (link.valid && link.actualCallTarget == feedback.actualCallTarget &&
            link.generation == feedback.generation &&
            link.footprintVersion == feedback.footprintVersion)
            return feedback.confidenceIndex == CallConfidenceIndex ||
                   feedback.confidenceIndex < ConditionalFootprints;
    }
    return false;
}

bool
CallRegionFootprintTable::penalize(const Feedback &feedback)
{
    if (!current(feedback))
        return false;
    auto *context = findContext(feedback.trigger);
    for (auto &link : context->targets) {
        if (link.actualCallTarget != feedback.actualCallTarget)
            continue;
        auto &confidence = feedback.confidenceIndex == CallConfidenceIndex ?
            link.callConfidence : link.condConfidence[feedback.confidenceIndex];
        if (confidence)
            --confidence;
        return true;
    }
    return false;
}

void
CallRegionFootprintTable::reset()
{
    for (auto &set : contexts)
        for (auto &entry : set)
            entry = ContextEntry{};
    for (auto &set : functions)
        for (auto &entry : set)
            entry = FunctionStorage{};
    counters = Stats{};
    clock = 0;
    // Generations never rewind, even when all table entries are reset.
}

} // namespace gem5::prefetch
