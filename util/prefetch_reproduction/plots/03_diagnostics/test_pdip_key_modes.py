#!/usr/bin/env python3
"""Unit and source-alignment checks for the seven active PDIP keys."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from analyze_insight1_trigger_context import KEY_FIELDS, key_for


ROOT = Path(__file__).resolve().parents[4]
PDIP_CC = ROOT / "src/mem/cache/prefetch/pdip.cc"
RUNNER = ROOT / "util/prefetch_reproduction/run_prefetchers.py"


class PdipKeyModeTest(unittest.TestCase):
    def test_event_history_squashes_retained_request_snapshot(self) -> None:
        """A replaced redirect still invalidates an FTQ/request holding it."""
        history = (ROOT / "src/mem/cache/prefetch/pdip_buffered_trigger.hh").read_text()
        history = history[history.index("template <class Trigger>"):
                          history.index("template <class Trigger, class Eligible")]
        code = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <deque>
#include <list>
#include <memory>
using Addr = uint64_t;
using Tick = uint64_t;
using ThreadID = unsigned;
constexpr auto MaxAddr = UINT64_MAX, MaxTick = UINT64_MAX;
struct Event { ThreadID tid; uint64_t branchSeq; bool squashed = false; };
'''
        main = r'''
int main() {
  BufferedRedirectHistory<Event> h;
  auto old = std::make_shared<Event>(Event{0, 20});
  auto current = std::make_shared<Event>(Event{0, 30});
  auto other = std::make_shared<Event>(Event{1, 40});
  bool old_admitted = false, current_admitted = false, other_admitted = false;
  assert(h.admit(old, old_admitted, 1));
  auto request_owned = old;
  assert(h.admit(current, current_admitted, 1));
  assert(!h.admit(current, current_admitted, 1));
  assert(h.admit(other, other_admitted, 1));
  assert(h.entries.size() == 1);
  // The redirect causing this squash survives; younger thread-0 events die.
  assert(h.squash(0, 20) == 1);
  assert(!request_owned->squashed && current->squashed && !other->squashed);
  assert(h.squash(0, 10) == 1);
  assert(request_owned->squashed);
  assert(h.squash(0, 10) == 0);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            cpp, binary = Path(directory) / "history.cc", Path(directory) / "history"
            cpp.write_text(code + history + main)
            subprocess.run(["g++", "-std=c++17", "-Wall", "-Werror", str(cpp),
                            "-o", str(binary)], check=True, capture_output=True)
            subprocess.run([str(binary)], check=True, capture_output=True)

    def test_compiled_production_keys_and_lookup_training(self) -> None:
        """Compile the actual C++ methods and perturb one field at a time."""
        source = PDIP_CC.read_text(encoding="utf-8")
        methods = source[source.index("Addr\nPriorityDirectedPrefetcher::predictorKey"):
                         source.index("uint8_t\nPriorityDirectedPrefetcher::triggerPosition")]
        harness = r'''
#include <cassert>
#include <cstdint>
#include <string>
#include <memory>
using Addr = uint64_t;
constexpr Addr MaxAddr = UINT64_MAX;
class PriorityDirectedPrefetcher {
 public:
 enum class TriggerCause : uint8_t {
   NoControlFlow, LastTaken, Resteer, DirectionMispredict, BtbTargetMiss
 };
 struct EventTrigger {
   Addr key = 0x1000;
   uint64_t eventTick = 10;
   bool squashed = false;
 };
 struct BufferedPdipTrigger { Addr tableKey = 0x5000; };
 struct FTQState {
   Addr tableLookupKey = 0x999;
   uint64_t insertTick = 20;
   std::shared_ptr<EventTrigger> eventTrigger;
   Addr trigger = 0x100;
   TriggerCause cause = TriggerCause::LastTaken;
   uint8_t cfiType = 1;
   Addr predictedSuccessor = 0x300, previousCfi1 = 0x400, previousCfi2 = 0x500;
 };
 bool timelyTrigger = false, eventTriggerTraining = false;
 std::string pdipKeyMode;
 Addr predictorKey(Addr, TriggerCause, uint8_t, Addr, Addr, Addr) const;
 Addr lookupKey(const FTQState&, Addr) const;
 Addr eventTrainingKey(const FTQState&) const;
 Addr trainingKey(const FTQState&, Addr, const BufferedPdipTrigger* = nullptr) const;
};
'''
        main = r'''
int main() {
  using P = PriorityDirectedPrefetcher;
  const char* modes[] = {"t0c-context", "t1a-context",
                        "t1b-context", "t1-context", "t2-context", "t3-context"};
  // Required fields: trigger, cause, CFI type, successor, previous1, previous2.
  const unsigned masks[] = {3, 5, 9, 13, 29, 61};
  for (unsigned m = 0; m < 6; ++m) {
    P p; p.pdipKeyMode = modes[m]; P::FTQState state;
    const Addr key = p.lookupKey(state, 0x999);
    assert(key == p.trainingKey(state, 0x888));
    for (unsigned f = 0; f < 6; ++f) {
      auto changed = state;
      if (f == 0) changed.trigger += 64;
      if (f == 1) changed.cause = P::TriggerCause::BtbTargetMiss;
      if (f == 2) changed.cfiType = 2;
      if (f == 3) changed.predictedSuccessor += 64;
      if (f == 4) changed.previousCfi1 += 64;
      if (f == 5) changed.previousCfi2 += 64;
      const Addr next = p.lookupKey(changed, 0xaaa);
      assert(next == p.trainingKey(changed, 0xbbb));
      assert((next != key) == bool(masks[m] & (1u << f)));
    }
    state.trigger = MaxAddr;
    assert(p.lookupKey(state, 0x777) == MaxAddr);
    assert(p.trainingKey(state, 0x777) == MaxAddr);
  }
  // Historic FTQ training remains selectable independently of event training.
  P t0; t0.pdipKeyMode = "unified-trigger"; P::FTQState ftq;
  assert(t0.lookupKey(ftq, 0x8040) == 0x8040);
  assert(t0.trainingKey(ftq, 0x1000) == ftq.tableLookupKey);
  // Train source row B, not the downstream FTQ that experienced the miss.
  t0.eventTriggerTraining = true;
  assert(t0.trainingKey(ftq, 0x8040) == MaxAddr);
  ftq.eventTrigger = std::make_shared<P::EventTrigger>();
  assert(t0.lookupKey(ftq, 0x8040) == 0x8040);
  assert(t0.trainingKey(ftq, 0x8040) == 0x1000);
  assert(t0.lookupKey(ftq, 0x1000) == t0.trainingKey(ftq, 0x8040));
  auto request_snapshot = ftq;
  ftq.eventTrigger->squashed = true;
  assert(t0.trainingKey(request_snapshot, 0x8040) == MaxAddr);
  ftq.eventTrigger->squashed = false;
  ftq.eventTrigger->eventTick = 21;
  assert(t0.trainingKey(ftq, 0x8040) == MaxAddr);
  ftq.eventTrigger->eventTick = 10;
  ftq.trigger = MaxAddr;
  assert(t0.trainingKey(ftq, 0x8040) == MaxAddr);
  P legacy; legacy.pdipKeyMode = "baseline"; P::FTQState state;
  assert(legacy.lookupKey(state, 0x123) == 0x123);
  assert(legacy.trainingKey(state, 0x456) == 0x456);
}
'''
        compiler = shutil.which("g++")
        self.assertIsNotNone(compiler, "g++ is required to test the production key code")
        with tempfile.TemporaryDirectory() as directory:
            cpp = Path(directory) / "key_test.cc"
            binary = Path(directory) / "key_test"
            cpp.write_text(harness + methods + main, encoding="utf-8")
            subprocess.run([compiler, "-std=c++17", "-Wall", "-Werror",
                            str(cpp), "-o", str(binary)], check=True,
                           capture_output=True, text=True)
            subprocess.run([str(binary)], check=True, capture_output=True)

    def test_online_field_mapping_matches_replay(self) -> None:
        self.assertEqual(KEY_FIELDS["T0"], ("trigger_addr",))
        self.assertEqual(KEY_FIELDS["T0C"], ("trigger_addr", "cause"))
        self.assertEqual(KEY_FIELDS["T1a"], ("trigger_addr", "cfi_type"))
        self.assertEqual(KEY_FIELDS["T1b"],
                         ("trigger_addr", "predicted_successor"))
        self.assertEqual(KEY_FIELDS["T1"],
                         ("trigger_addr", "cfi_type", "predicted_successor"))
        self.assertEqual(KEY_FIELDS["T2"], KEY_FIELDS["T1"] + ("previous_cfi1",))
        self.assertEqual(KEY_FIELDS["T3"], KEY_FIELDS["T2"] + ("previous_cfi2",))

    def test_each_context_field_changes_only_its_key(self) -> None:
        base = {
            "valid_trigger": 1, "trigger_addr": 0x100, "cause": "last_taken",
            "cfi_type": 1, "predicted_successor": 0x300,
            "previous_cfi1": 0x400, "previous_cfi2": 0x500,
        }
        changed = {
            "cause": "resteer", "cfi_type": 2,
            "predicted_successor": 0x340, "previous_cfi1": 0x440,
            "previous_cfi2": 0x540,
        }
        for level in ("T0", "T0C", "T1a", "T1b", "T1", "T2", "T3"):
            left = key_for(base, level)
            right = key_for({**base, **changed}, level)
            self.assertEqual(len(left), len(KEY_FIELDS[level]))
            self.assertEqual(len(right), len(KEY_FIELDS[level]))
            self.assertEqual(left == right, level == "T0")

    def test_cxx_and_runner_expose_all_modes(self) -> None:
        source = PDIP_CC.read_text(encoding="utf-8")
        runner = RUNNER.read_text(encoding="utf-8")
        for mode in ("t0c-context", "t1a-context", "t1b-context"):
            self.assertIn(mode, source)
            self.assertIn(mode, runner)
        key_body = source[source.index("PriorityDirectedPrefetcher::predictorKey"):
                           source.index("PriorityDirectedPrefetcher::lookupKey")]
        self.assertIn("state.cause", source[source.index("lookupKey"):
                                               source.index("trainingKey")])
        self.assertIn("TriggerCause cause", key_body)
        self.assertNotIn("miss.pc", key_body)
        self.assertNotIn("pathHash", key_body)


if __name__ == "__main__":
    unittest.main()
