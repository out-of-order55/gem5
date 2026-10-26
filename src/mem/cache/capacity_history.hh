/* Bounded, secure-domain-aware eviction history. No cache state is modified. */
#ifndef __MEM_CACHE_CAPACITY_HISTORY_HH__
#define __MEM_CACHE_CAPACITY_HISTORY_HH__

#include <cstdint>
#include <list>
#include <unordered_map>
#include <optional>

namespace gem5
{
class CapacityHistory
{
  public:
    struct Key {
        uint64_t line;
        bool secure;
        bool operator==(const Key &o) const
        { return line == o.line && secure == o.secure; }
    };
    explicit CapacityHistory(size_t limit) : limit(limit) {}
    uint64_t find(Key key) const {
        auto it = entries.find(key);
        return it == entries.end() ? 0 : it->second.event;
    }
    void erase(Key key) {
        auto it = entries.find(key);
        if (it != entries.end()) {
            age.erase(it->second.age);
            entries.erase(it);
        }
    }
    std::optional<Key> remember(Key key, uint64_t event) {
        erase(key);
        age.push_back(key);
        entries.emplace(key, Entry{event, std::prev(age.end())});
        if (entries.size() <= limit) return {};
        const auto dropped = age.front();
        erase(dropped);
        return dropped;
    }
    size_t size() const { return entries.size(); }

  private:
    struct Hash {
        size_t operator()(const Key &k) const
        { return std::hash<uint64_t>{}(k.line) ^ size_t(k.secure); }
    };
    struct Entry { uint64_t event; std::list<Key>::iterator age; };
    size_t limit;
    std::list<Key> age;
    std::unordered_map<Key, Entry, Hash> entries;
};
}
#endif
