/* Copyright (c) 2026 */
#ifndef __MEM_CACHE_PREFETCH_H2DV_TRACE_HH__
#define __MEM_CACHE_PREFETCH_H2DV_TRACE_HH__

#include <string>
#include <vector>

#include "mem/cache/prefetch/h2dv_ducb.hh"
#include "mem/cache/prefetch/h2dv_atd.hh"

struct sqlite3;
struct sqlite3_stmt;

namespace gem5::prefetch
{

/** Host-only diagnostics. Each window and its arm states commit atomically. */
class H2dvTrace
{
  public:
    explicit H2dvTrace(const std::string &path);
    ~H2dvTrace();
    H2dvTrace(const H2dvTrace &) = delete;
    H2dvTrace &operator=(const H2dvTrace &) = delete;
    void metadata(const std::string &key, const std::string &value);
    void window(const std::vector<double> &values,
                const H2dvDucb &before, const H2dvDucb &after,
                unsigned next, bool valid,
                const std::vector<double> &policy = {},
                const std::vector<double> &hierarchy = {},
                const H2dvAtd *atd = nullptr);
    void enableAtd(bool causal);
    void enablePolicy();
    void enableHierarchy();
    void finish(const std::string &summary);

  private:
    sqlite3 *db = nullptr;
    sqlite3_stmt *windowInsert = nullptr, *armInsert = nullptr, *policyInsert = nullptr;
    sqlite3_stmt *hierarchyInsert = nullptr, *atdInsert = nullptr, *atdEventInsert = nullptr;
    sqlite3_stmt *atdFeedbackInsert = nullptr, *atdCreditInsert = nullptr;
    void sql(const std::string &query);
    void check(int result);
    void insert(sqlite3_stmt *stmt, const std::vector<double> &values);
};
} // namespace gem5::prefetch
#endif
