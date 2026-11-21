/* Copyright (c) 2026 */
#include "mem/cache/prefetch/h2dv_trace.hh"

#include <fstream>
#include <stdexcept>
#include <sqlite3.h>

namespace gem5::prefetch
{
namespace
{
// The first 32 columns retain the historical window names and definitions.
const std::string WindowColumns =
    "window INTEGER PRIMARY KEY,arm INTEGER,sets INTEGER,ways INTEGER,"
    "start_tick INTEGER,end_tick INTEGER,demand_accesses INTEGER,fec_misses INTEGER,"
    "l2_misses INTEGER,l2_l3_bytes INTEGER,dram_bytes INTEGER,instructions INTEGER,"
    "fec_mpki REAL,l2_mpki REAL,l2_l3_bytes_per_tick REAL,dram_bytes_per_tick REAL,"
    "reward REAL,valid INTEGER,violation INTEGER,busy INTEGER,active_sets INTEGER,"
    "active_ways INTEGER,next_arm INTEGER,switched INTEGER,window_start_tick INTEGER,"
    "active_start_tick INTEGER,drain_accesses INTEGER,warmup_accesses INTEGER,"
    "excluded_instructions INTEGER,cpu_cycles INTEGER,ipc REAL,excluded_cpu_cycles INTEGER,"
    "fec_improvement REAL,l2_improvement REAL,bw23_improvement REAL,dram_improvement REAL,"
    "fec_contribution REAL,l2_contribution REAL,bw23_contribution REAL,dram_contribution REAL,"
    "objective_reward REAL,hard_penalty INTEGER,ipc_improvement REAL,"
    "bandwidth_deduction REAL,bw23_violation INTEGER,dram_violation INTEGER,"
    "backing_enabled INTEGER,backing_bytes INTEGER,reserved_bytes INTEGER,"
    "backing_read_hits INTEGER,backing_read_misses INTEGER,backing_writes INTEGER,"
    "training_events INTEGER,pdip_table_lookups INTEGER,local_replacements INTEGER";

std::string
placeholders(unsigned count)
{
    std::string result;
    for (unsigned i = 0; i < count; ++i) result += i ? ",?" : "?";
    return result;
}
} // anonymous namespace

void
H2dvTrace::check(int result)
{
    if (result != SQLITE_OK && result != SQLITE_DONE)
        throw std::runtime_error(std::string("H2DV SQLite: ") + sqlite3_errmsg(db));
}

void
H2dvTrace::sql(const std::string &query)
{
    check(sqlite3_exec(db, query.c_str(), nullptr, nullptr, nullptr));
}

H2dvTrace::H2dvTrace(const std::string &path)
{
    if (std::ifstream(path).good())
        throw std::runtime_error("Refusing to overwrite H2DV database: " + path);
    check(sqlite3_open(path.c_str(), &db));
    check(sqlite3_busy_timeout(db, 5000));
    // DELETE journal avoids persistent WAL/SHM files; readers see only complete
    // windows. The temporary rollback journal is removed after every commit.
    sql("PRAGMA foreign_keys=ON; PRAGMA journal_mode=DELETE; PRAGMA synchronous=NORMAL; BEGIN IMMEDIATE;"
        "CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);"
        "CREATE TABLE summary(id INTEGER PRIMARY KEY CHECK(id=1),json TEXT NOT NULL);"
        "CREATE TABLE windows(" + WindowColumns + ");"
        "CREATE TABLE arm_states(window INTEGER REFERENCES windows(window),arm INTEGER,"
        "sets INTEGER,ways INTEGER,before_count REAL,before_mean REAL,before_samples INTEGER,"
        "discounted_count REAL,mean REAL,samples INTEGER,total_count REAL,"
        "exploration_bonus REAL,ucb REAL,untried INTEGER,selected INTEGER,best_mean INTEGER,"
        "PRIMARY KEY(window,arm));"
        "CREATE VIEW decisions AS SELECT *, CASE WHEN valid=0 THEN 'invalid-retain' "
        "WHEN EXISTS(SELECT 1 FROM arm_states a WHERE a.window=w.window AND a.arm=w.next_arm AND a.untried=1) "
        "THEN 'initialization' ELSE 'ucb' END AS selection_reason FROM windows w; COMMIT;");
    check(sqlite3_prepare_v2(db, ("INSERT INTO windows VALUES(" + placeholders(55) + ")").c_str(),
                            -1, &windowInsert, nullptr));
    check(sqlite3_prepare_v2(db, ("INSERT INTO arm_states VALUES(" + placeholders(16) + ")").c_str(),
                            -1, &armInsert, nullptr));
    metadata("schema_version", "3");
    metadata("arm_state_timing", "before observation update and after update, before applying next arm");
    metadata("untried_ucb", "NULL; untried arms use ascending-index initialization before UCB");
    metadata("units", "MPKI per 1000 committed instructions; bandwidth bytes/tick; IPC instructions/CPU cycles");
}

H2dvTrace::~H2dvTrace()
{
    sqlite3_finalize(atdFeedbackInsert);
    sqlite3_finalize(atdCreditInsert);
    sqlite3_finalize(atdEventInsert);
    sqlite3_finalize(atdInsert);
    sqlite3_finalize(hierarchyInsert);
    sqlite3_finalize(policyInsert);
    sqlite3_finalize(windowInsert);
    sqlite3_finalize(armInsert);
    if (db) sqlite3_close(db);
}

void
H2dvTrace::enableAtd(bool causal)
{
    sql("CREATE TABLE atd_scores(window INTEGER REFERENCES windows(window),arm INTEGER,"
        "data_hits INTEGER,meta_hits INTEGER,score INTEGER,data_queries INTEGER,meta_queries INTEGER,"
        "PRIMARY KEY(window,arm)); CREATE TABLE atd_events(window INTEGER PRIMARY KEY REFERENCES windows(window),"
        "l1_misses INTEGER,l1_prefetch_hits INTEGER,training INTEGER,training_allocations INTEGER,prediction_no_allocate INTEGER);"
        "UPDATE metadata SET value='9' WHERE key='schema_version';");
    check(sqlite3_prepare_v2(db, "INSERT INTO atd_scores VALUES(?,?,?,?,?,?,?)", -1, &atdInsert, nullptr));
    check(sqlite3_prepare_v2(db, "INSERT INTO atd_events VALUES(?,?,?,?,?,?)", -1, &atdEventInsert, nullptr));
    if (causal) {
        std::string columns, parameters = "?";
        for (const auto *name : H2dvAtd::FeedbackNames) {
            columns += std::string(",") + name + " INTEGER";
            parameters += ",?";
        }
        const std::string schema =
            "CREATE TABLE atd_feedback(window INTEGER PRIMARY KEY REFERENCES windows(window)" +
            columns + "); CREATE TABLE atd_credits(window INTEGER,arm INTEGER,"
            "raw_hits INTEGER,fec_hits INTEGER,PRIMARY KEY(window,arm),"
            "FOREIGN KEY(window,arm) REFERENCES atd_scores(window,arm));"
            "UPDATE metadata SET value='10' WHERE key='schema_version';";
        sql(schema.c_str());
        const auto query = "INSERT INTO atd_feedback VALUES(" + parameters + ")";
        check(sqlite3_prepare_v2(db, query.c_str(), -1, &atdFeedbackInsert, nullptr));
        check(sqlite3_prepare_v2(db, "INSERT INTO atd_credits VALUES(?,?,?,?)",
              -1, &atdCreditInsert, nullptr));
    }
    sql("DROP VIEW decisions; CREATE VIEW decisions AS SELECT w.*, 'atd' AS selection_reason FROM windows w;");
}

void
H2dvTrace::enableHierarchy()
{
    sql("CREATE TABLE hierarchy_updates(window INTEGER PRIMARY KEY REFERENCES windows(window),"
        "stage INTEGER,next_stage INTEGER,stage_epochs INTEGER,next_stage_epochs INTEGER,"
        "learning_update INTEGER,reference_ready INTEGER,reference_ipc REAL,"
        "reference_bw23 REAL,reference_dram REAL,selected_set INTEGER,locked_arm INTEGER);"
        "UPDATE metadata SET value='5' WHERE key='schema_version';");
    check(sqlite3_prepare_v2(db, ("INSERT INTO hierarchy_updates VALUES(" + placeholders(12) + ")").c_str(),
                            -1, &hierarchyInsert, nullptr));
    sql("DROP VIEW decisions; CREATE VIEW decisions AS SELECT w.*,h.stage,h.next_stage,"
        "h.learning_update,h.reference_ready,h.reference_ipc,h.reference_bw23,h.reference_dram,"
        "CASE WHEN w.valid=0 THEN 'invalid-retain' WHEN h.next_stage=0 THEN 'calibration' "
        "WHEN h.next_stage=3 THEN 'locked' "
        "WHEN h.next_stage=4 THEN 'local-refine' "
        "WHEN EXISTS(SELECT 1 FROM arm_states a WHERE a.window=w.window AND a.arm=w.next_arm AND a.untried=1) "
        "THEN 'initialization' ELSE 'ucb' END AS selection_reason "
        "FROM windows w JOIN hierarchy_updates h USING(window);");
}

void
H2dvTrace::enablePolicy()
{
    sql("CREATE TABLE policy_updates(window INTEGER PRIMARY KEY REFERENCES windows(window),"
        "role INTEGER,next_reason INTEGER,updated_arm INTEGER,learning_reward REAL,"
        "local_reference_ipc REAL,left_window INTEGER,candidate_window INTEGER,"
        "right_window INTEGER,candidate_arm INTEGER,forced INTEGER,learning_update INTEGER);");
    check(sqlite3_prepare_v2(db, ("INSERT INTO policy_updates VALUES(" + placeholders(12) + ")").c_str(),
                            -1, &policyInsert, nullptr));
    sql("UPDATE metadata SET value='4' WHERE key='schema_version';"
        "DROP VIEW decisions; CREATE VIEW decisions AS SELECT w.*,p.role,p.updated_arm,"
        "p.learning_reward,p.local_reference_ipc,p.left_window,p.candidate_window,p.right_window,"
        "p.candidate_arm,p.forced,p.learning_update, CASE p.next_reason "
        "WHEN 0 THEN 'invalid-retain' WHEN 1 THEN 'initialization' WHEN 2 THEN 'ucb' "
        "WHEN 3 THEN 'forced-retest' WHEN 4 THEN 'reference' END AS selection_reason "
        "FROM windows w JOIN policy_updates p USING(window);");
}

void
H2dvTrace::metadata(const std::string &key, const std::string &value)
{
    sqlite3_stmt *stmt = nullptr;
    check(sqlite3_prepare_v2(db, "INSERT INTO metadata VALUES(?,?)", -1, &stmt, nullptr));
    check(sqlite3_bind_text(stmt, 1, key.c_str(), -1, SQLITE_TRANSIENT));
    check(sqlite3_bind_text(stmt, 2, value.c_str(), -1, SQLITE_TRANSIENT));
    const int result = sqlite3_step(stmt);
    sqlite3_finalize(stmt);
    check(result);
}

void
H2dvTrace::insert(sqlite3_stmt *stmt, const std::vector<double> &values)
{
    if (sqlite3_bind_parameter_count(stmt) != values.size())
        throw std::runtime_error("H2DV SQLite column count mismatch");
    for (unsigned i = 0; i < values.size(); ++i) {
        // Undefined UCB for unseen arms is SQL NULL, never infinity or a
        // fabricated numeric score that could be confused with a real UCB.
        if (std::isnan(values[i])) check(sqlite3_bind_null(stmt, i + 1));
        else {
            if (!std::isfinite(values[i]))
                throw std::runtime_error("Nonfinite H2DV SQLite value");
            check(sqlite3_bind_double(stmt, i + 1, values[i]));
        }
    }
    check(sqlite3_step(stmt));
    check(sqlite3_reset(stmt));
    check(sqlite3_clear_bindings(stmt));
}

void
H2dvTrace::window(const std::vector<double> &values,
                  const H2dvDucb &before, const H2dvDucb &after,
                  unsigned next, bool valid, const std::vector<double> &policy,
                  const std::vector<double> &hierarchy, const H2dvAtd *atd)
{
    if (values.size() != 55 || bool(values[17]) != valid || values[22] != next)
        throw std::runtime_error("Invalid H2DV SQLite window");
    sql("BEGIN IMMEDIATE");
    insert(windowInsert, values);
    if (policyInsert) insert(policyInsert, policy);
    else if (!policy.empty()) throw std::runtime_error("Unexpected H2DV policy row");
    if (hierarchyInsert) insert(hierarchyInsert, hierarchy);
    else if (!hierarchy.empty()) throw std::runtime_error("Unexpected H2DV hierarchy row");
    if (atdInsert) {
        if (!atd) throw std::runtime_error("Missing ATD window counters");
        std::vector<double> eventRow{values[0]};
        for (auto n : atd->events) eventRow.push_back(n);
        insert(atdEventInsert, eventRow);
        for (unsigned a = 0; a < H2dvDucb::Arms; ++a)
            insert(atdInsert, {values[0], double(a), double(atd->dataHits[a]),
                double(atd->metaHits[a]), double(atd->score(a)),
                double(atd->dataQueries), double(atd->metaQueries)});
        if (atdFeedbackInsert) {
            std::vector<double> feedbackRow{values[0]};
            for (auto n : atd->feedbackEvents) feedbackRow.push_back(n);
            insert(atdFeedbackInsert, feedbackRow);
            for (unsigned a = 0; a < H2dvDucb::Arms; ++a)
                insert(atdCreditInsert, {values[0], double(a),
                    double(atd->rawMetaHits[a]), double(atd->fecHits[a])});
        }
    }
    double total = 0;
    for (auto n : after.count) total += n;
    for (unsigned i = 0; i < after.arms; ++i) {
        const double bonus = after.samples[i] ? after.exploration * std::sqrt(
            std::log(std::max(1.0, total)) / std::max(1e-12, after.count[i])) : NAN;
        insert(armInsert, {values[0], double(i),
            double(H2dvDucb::sets(i)),
            double(H2dvDucb::ways(i)),
            before.count[i], before.mean[i], double(before.samples[i]),
            after.count[i], after.mean[i], double(after.samples[i]), total,
            bonus, after.mean[i] + bonus, double(!atd && after.enabled(i) && !after.samples[i]),
            double(i == next), double(atd ? i == next : after.samples[i] && i == after.best())});
    }
    sql("COMMIT");
}

void
H2dvTrace::finish(const std::string &summary)
{
    sqlite3_stmt *stmt = nullptr;
    check(sqlite3_prepare_v2(db, "INSERT INTO summary VALUES(1,?)", -1, &stmt, nullptr));
    check(sqlite3_bind_text(stmt, 1, summary.c_str(), -1, SQLITE_TRANSIENT));
    const int result = sqlite3_step(stmt);
    sqlite3_finalize(stmt);
    check(result);
    sqlite3_finalize(windowInsert); windowInsert = nullptr;
    sqlite3_finalize(armInsert); armInsert = nullptr;
    sqlite3_finalize(policyInsert); policyInsert = nullptr;
    sqlite3_finalize(hierarchyInsert); hierarchyInsert = nullptr;
    sqlite3_finalize(atdInsert); atdInsert = nullptr;
    sqlite3_finalize(atdFeedbackInsert); atdFeedbackInsert = nullptr;
    sqlite3_finalize(atdCreditInsert); atdCreditInsert = nullptr;
    sqlite3_finalize(atdEventInsert); atdEventInsert = nullptr;
    check(sqlite3_close(db)); db = nullptr;
}
} // namespace gem5::prefetch
